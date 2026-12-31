"""
Bayesian Optimization for RRM parameter co-tuning (channel width, TX power, OBSS-PD).

Uses a Gaussian Process surrogate with an RBF kernel, Cholesky decomposition
with adaptive jitter fallback (numerically stable on duplicate/near-duplicate
samples), target standardization, Expected Improvement acquisition, and role/
regulatory constraints.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np


@dataclass
class RRMParameters:
    """Bounded tunable parameter vector for one AP-cell."""

    channel_width_mhz: int  # 20, 40, or 80 (clamped to role max_width)
    tx_power_dbm: float     # regulatory EIRP bounds (default 8-23 dBm)
    obss_pd_dbm: float      # 802.11ax spatial reuse [-82, -62] dBm

    def to_vector(self) -> np.ndarray:
        return np.array(
            [
                (self.channel_width_mhz - 20.0) / 60.0,
                (self.tx_power_dbm - 8.0) / 15.0,
                (self.obss_pd_dbm + 82.0) / 20.0,
            ],
            dtype=np.float64,
        )

    @classmethod
    def from_vector(
        cls,
        v: np.ndarray,
        max_width_mhz: int = 80,
        eirp_min_dbm: float = 8.0,
        eirp_max_dbm: float = 23.0,
    ) -> "RRMParameters":
        raw_w = 20.0 + float(np.clip(v[0], 0.0, 1.0)) * 60.0
        allowed_widths = [w for w in (20, 40, 80) if w <= max_width_mhz] or [20]
        width = min(allowed_widths, key=lambda w: abs(w - raw_w))
        power = float(np.clip(8.0 + float(v[1]) * 15.0, eirp_min_dbm, eirp_max_dbm))
        obss = float(np.clip(-82.0 + float(v[2]) * 20.0, -82.0, -62.0))
        return cls(channel_width_mhz=width, tx_power_dbm=power, obss_pd_dbm=obss)


@dataclass
class BOIteration:
    parameters: RRMParameters
    objective: float
    acquisition: float


@dataclass
class BOResult:
    best_parameters: RRMParameters
    best_objective: float
    history: List[BOIteration] = field(default_factory=list)
    iterations: int = 0
    objective_source: str = "unknown"

    def to_dict(self) -> dict:
        return {
            "best_parameters": {
                "channel_width_mhz": self.best_parameters.channel_width_mhz,
                "tx_power_dbm": round(self.best_parameters.tx_power_dbm, 1),
                "obss_pd_dbm": round(self.best_parameters.obss_pd_dbm, 1),
            },
            "best_objective": round(self.best_objective, 4),
            "iterations": self.iterations,
            "objective_source": self.objective_source,
            "history": [
                {
                    "width_mhz": it.parameters.channel_width_mhz,
                    "tx_power_dbm": round(it.parameters.tx_power_dbm, 1),
                    "obss_pd_dbm": round(it.parameters.obss_pd_dbm, 1),
                    "objective": round(it.objective, 4),
                    "acquisition": round(it.acquisition, 4),
                }
                for it in self.history
            ],
        }


def _rbf_kernel_matrix(X1: np.ndarray, X2: np.ndarray, length_scale: float = 0.35) -> np.ndarray:
    diff = X1[:, None, :] - X2[None, :, :]
    sq_dist = np.sum(diff * diff, axis=-1)
    return np.exp(-0.5 * sq_dist / (length_scale ** 2))


def _cholesky_with_jitter(K: np.ndarray, max_tries: int = 6) -> np.ndarray:
    n = K.shape[0]
    jitter = 1e-6
    for _ in range(max_tries):
        try:
            return np.linalg.cholesky(K + np.eye(n) * jitter)
        except np.linalg.LinAlgError:
            jitter *= 10.0
    # Final fallback: eigenvalue floor
    eigvals, eigvecs = np.linalg.eigh(K)
    eigvals = np.maximum(eigvals, 1e-5)
    return np.linalg.cholesky((eigvecs * eigvals) @ eigvecs.T)


class SimpleBayesianOptimizer:
    """
    Numerically stable GP + Expected Improvement optimizer over bounded RRM space.
    """

    def __init__(
        self,
        noise: float = 0.05,
        length_scale: float = 0.35,
        exploration_xi: float = 0.01,
        max_width_mhz: int = 80,
        eirp_min_dbm: float = 8.0,
        eirp_max_dbm: float = 23.0,
    ):
        self.noise = noise
        self.length_scale = length_scale
        self.exploration_xi = exploration_xi
        self.max_width_mhz = max_width_mhz
        self.eirp_min_dbm = eirp_min_dbm
        self.eirp_max_dbm = eirp_max_dbm
        self._X: List[np.ndarray] = []
        self._y: List[float] = []

    def _fit_cache(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
        X = np.vstack(self._X)
        y_raw = np.array(self._y, dtype=np.float64)
        y_mean = float(np.mean(y_raw))
        y_std = float(np.std(y_raw))
        if y_std < 1e-8:
            y_std = 1.0
        y_norm = (y_raw - y_mean) / y_std
        K = _rbf_kernel_matrix(X, X, self.length_scale) + np.eye(len(X)) * (self.noise ** 2)
        L = _cholesky_with_jitter(K)
        alpha = np.linalg.solve(L.T, np.linalg.solve(L, y_norm))
        return X, L, alpha, y_mean, y_std

    def _predict_batch(self, X_cand: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        if not self._X:
            return np.zeros(len(X_cand)), np.ones(len(X_cand))
        X, L, alpha, y_mean, y_std = self._fit_cache()
        K_star = _rbf_kernel_matrix(X, X_cand, self.length_scale)
        mu_norm = K_star.T @ alpha
        v = np.linalg.solve(L, K_star)
        var_norm = np.maximum(1e-9, 1.0 - np.sum(v * v, axis=0))
        return y_mean + y_std * mu_norm, y_std * np.sqrt(var_norm)

    def _ei_batch(self, X_cand: np.ndarray, best_y: float) -> np.ndarray:
        mu, sigma = self._predict_batch(X_cand)
        imp = mu - best_y - self.exploration_xi
        safe_sigma = np.maximum(sigma, 1e-9)
        z = imp / safe_sigma
        # Vectorized standard normal PDF and CDF via erf
        inv_sqrt2 = 1.0 / math.sqrt(2.0)
        inv_sqrt2pi = 1.0 / math.sqrt(2.0 * math.pi)
        erf_vec = np.vectorize(math.erf)
        cdf = 0.5 * (1.0 + erf_vec(z * inv_sqrt2))
        pdf = inv_sqrt2pi * np.exp(-0.5 * np.clip(z * z, 0.0, 700.0))
        ei = imp * cdf + sigma * pdf
        return np.where(sigma < 1e-9, 0.0, np.maximum(0.0, ei))

    def suggest(self, n_candidates: int = 256, seed: int = 0) -> Tuple[RRMParameters, float]:
        rng = np.random.default_rng(seed + len(self._X) * 31)
        cands = rng.random((n_candidates, 3))
        if not self._X:
            params = RRMParameters.from_vector(
                cands[0], self.max_width_mhz, self.eirp_min_dbm, self.eirp_max_dbm
            )
            return params, 0.0
        best_y = float(max(self._y))
        eis = self._ei_batch(cands, best_y)
        best_idx = int(np.argmax(eis))
        params = RRMParameters.from_vector(
            cands[best_idx], self.max_width_mhz, self.eirp_min_dbm, self.eirp_max_dbm
        )
        return params, float(eis[best_idx])

    def observe(self, params: RRMParameters, objective: float) -> None:
        self._X.append(params.to_vector())
        self._y.append(float(objective))

    def optimize(
        self,
        objective_fn: Callable[[RRMParameters], float],
        n_iterations: int = 15,
        seed: int = 42,
        objective_source: str = "custom",
    ) -> BOResult:
        rng = np.random.default_rng(seed)
        history: List[BOIteration] = []
        n_init = min(4, n_iterations)

        # Stratified Latin-hypercube-style initial design
        lhs = np.zeros((n_init, 3))
        for d in range(3):
            perm = rng.permutation(n_init)
            lhs[:, d] = (perm + rng.random(n_init)) / max(1, n_init)

        for i in range(n_init):
            params = RRMParameters.from_vector(
                lhs[i], self.max_width_mhz, self.eirp_min_dbm, self.eirp_max_dbm
            )
            obj = float(objective_fn(params))
            self.observe(params, obj)
            history.append(BOIteration(params, obj, acquisition=0.0))

        for step in range(max(0, n_iterations - n_init)):
            params, ei = self.suggest(seed=seed + step)
            obj = float(objective_fn(params))
            self.observe(params, obj)
            history.append(BOIteration(params, obj, acquisition=ei))

        best_idx = int(np.argmax(self._y))
        best_params = RRMParameters.from_vector(
            self._X[best_idx], self.max_width_mhz, self.eirp_min_dbm, self.eirp_max_dbm
        )
        return BOResult(
            best_parameters=best_params,
            best_objective=self._y[best_idx],
            history=history,
            iterations=len(history),
            objective_source=objective_source,
        )


def simulator_qoe_objective(
    params: RRMParameters,
    channel: int = 36,
    scenario_name: str = "Normal Office",
    client_count: int = 14,
    seed: int = 42,
) -> float:
    """
    Evaluate candidate parameters directly against the physics-based TelemetrySimulator
    (mean QoE minus P95 retry penalty across multiple deterministic seeds).
    """
    import random

    from src.realistic_simulator.environment import create_office_environment
    from src.realistic_simulator.models import APState, ClientState
    from src.realistic_simulator.scenario_engine import ScenarioEngine
    from src.realistic_simulator.telemetry_simulator import TelemetrySimulator

    scenario = ScenarioEngine.get_scenario(scenario_name)
    env = create_office_environment()
    scores: List[float] = []
    for k in range(3):
        rng = random.Random(seed + k * 101)
        random.seed(seed + k * 101)
        ap = APState(
            ap_id="BO_EVAL_AP",
            channel=channel,
            channel_width=params.channel_width_mhz,
            tx_power_dbm=params.tx_power_dbm,
            obss_pd_dbm=params.obss_pd_dbm,
            x=18.0,
            y=15.0,
        )
        peer = APState(
            ap_id="BO_PEER_AP",
            channel=channel,
            channel_width=40,
            tx_power_dbm=18.0,
            x=30.0,
            y=15.0,
        )
        clients = [
            ClientState(
                client_id=f"BO_C{i}",
                x=max(1.0, min(39.0, 18.0 + rng.uniform(-12.0, 12.0))),
                y=max(1.0, min(29.0, 15.0 + rng.uniform(-10.0, 10.0))),
                demand_mbps=rng.uniform(3.0, 14.0),
            )
            for i in range(client_count)
        ]
        sim = TelemetrySimulator(ap, environment=env, peer_aps=[peer])
        rec = sim.generate_telemetry(clients, scenario=scenario)
        # Penalize high retry rates and excessive transmit power coupling
        coupling_penalty = max(0.0, params.tx_power_dbm - 17.0) * 0.45
        retry_penalty = rec.retry_rate * 40.0
        scores.append(float(rec.qoe_score or 0.0) - retry_penalty - coupling_penalty)
    return float(sum(scores) / len(scores))


def default_qoe_objective(params: RRMParameters, baseline: Optional[Dict] = None) -> float:
    """Deterministic analytical objective retained strictly for fast unit tests."""
    baseline = baseline or {"interference": 0.3, "edge_clients": 0.4}
    intf = baseline.get("interference", 0.3)
    edge = baseline.get("edge_clients", 0.4)
    width_score = (params.channel_width_mhz / 80.0) * (1.0 - 0.6 * intf)
    power_score = (
        (params.tx_power_dbm - 8.0) / 15.0 * (0.5 + 0.5 * edge)
        - 0.2 * (params.tx_power_dbm - 15.0) ** 2 / 100.0
    )
    obss_score = (params.obss_pd_dbm + 82.0) / 20.0 * (1.0 - intf) - 0.1 * intf
    retry_penalty = 0.15 * intf * (params.channel_width_mhz / 80.0)
    return width_score + power_score + obss_score - retry_penalty
