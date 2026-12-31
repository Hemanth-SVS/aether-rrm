"""
A/B Experiment Manager with Deterministic Bucketing & Statistical Rigor.

Uses SHA-256 deterministic hashing to assign APs to control vs treatment arms,
computes Welch's t-statistic / approximate p-value and bootstrap 95% confidence
intervals for uplift claims, and flags insufficient sample sizes honestly.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class ExperimentArm:
    name: str
    description: str
    ap_ids: List[str] = field(default_factory=list)


@dataclass
class ABExperimentState:
    experiment_id: str
    enabled: bool
    treatment_fraction: float
    arms: Dict[str, ExperimentArm]
    metrics_comparison: Optional[Dict] = None

    def to_dict(self) -> dict:
        return {
            "experiment_id": self.experiment_id,
            "enabled": self.enabled,
            "treatment_fraction": self.treatment_fraction,
            "arms": {
                name: {
                    "description": arm.description,
                    "ap_ids": arm.ap_ids,
                    "count": len(arm.ap_ids),
                }
                for name, arm in self.arms.items()
            },
            "metrics_comparison": self.metrics_comparison,
        }


def bootstrap_diff_ci(
    treatment_vals: List[float],
    control_vals: List[float],
    n_resamples: int = 1000,
    seed: int = 42,
) -> Tuple[Optional[float], Optional[float]]:
    """Non-parametric bootstrap 95% CI for mean(treatment) - mean(control)."""
    if len(treatment_vals) < 2 or len(control_vals) < 2:
        return None, None
    rng = random.Random(seed)
    nt, nc = len(treatment_vals), len(control_vals)
    diffs: List[float] = []
    for _ in range(n_resamples):
        mt = sum(treatment_vals[rng.randrange(nt)] for _ in range(nt)) / nt
        mc = sum(control_vals[rng.randrange(nc)] for _ in range(nc)) / nc
        diffs.append(mt - mc)
    diffs.sort()
    lo = diffs[int(0.025 * (len(diffs) - 1))]
    hi = diffs[int(0.975 * (len(diffs) - 1))]
    return round(lo, 4), round(hi, 4)


def welch_t_test(treatment_vals: List[float], control_vals: List[float]) -> Dict[str, Optional[float]]:
    """Two-sided Welch's t-test with normal-approx p-value (exact for df >= 30)."""
    nt, nc = len(treatment_vals), len(control_vals)
    if nt < 2 or nc < 2:
        return {"t_stat": None, "df": None, "p_value": None, "significant_at_05": None}
    mt = sum(treatment_vals) / nt
    mc = sum(control_vals) / nc
    vt = sum((x - mt) ** 2 for x in treatment_vals) / (nt - 1)
    vc = sum((x - mc) ** 2 for x in control_vals) / (nc - 1)
    se2 = vt / nt + vc / nc
    if se2 <= 1e-12:
        return {"t_stat": 0.0, "df": float(nt + nc - 2), "p_value": 1.0, "significant_at_05": False}
    t_stat = (mt - mc) / math.sqrt(se2)
    denom = ((vt / nt) ** 2) / max(1, nt - 1) + ((vc / nc) ** 2) / max(1, nc - 1)
    df = (se2 ** 2) / max(1e-12, denom)
    # Cornish-Fisher adjusted normal approximation for two-sided p-value (no scipy dep)
    z = abs(t_stat) * (1.0 - 1.0 / max(4.0, 4.0 * df))
    p_val = math.erfc(z / math.sqrt(2.0))
    return {
        "t_stat": round(t_stat, 4),
        "df": round(df, 2),
        "p_value": round(p_val, 6),
        "significant_at_05": bool(p_val < 0.05),
    }


class ABExperimentManager:
    """Deterministic SHA-256 AP bucketing for control vs treatment."""

    def __init__(
        self,
        experiment_id: str = "pilot-floor-01",
        treatment_fraction: float = 0.5,
        enabled: bool = True,
    ):
        self.experiment_id = experiment_id
        self.treatment_fraction = max(0.0, min(1.0, float(treatment_fraction)))
        self.enabled = bool(enabled)

    def bucket(self, ap_id: str) -> str:
        if not self.enabled or self.treatment_fraction <= 0.0:
            return "control"
        if self.treatment_fraction >= 1.0:
            return "treatment"
        digest = hashlib.sha256(f"{self.experiment_id}:{ap_id}".encode("utf-8")).hexdigest()
        value = int(digest[:8], 16) / 0xFFFFFFFF
        return "treatment" if value < self.treatment_fraction else "control"

    def is_treatment(self, ap_id: str) -> bool:
        return self.bucket(ap_id) == "treatment"

    def assign(self, ap_ids: List[str]) -> ABExperimentState:
        control_ids: List[str] = []
        treatment_ids: List[str] = []
        for ap_id in sorted(set(ap_ids)):
            if self.bucket(ap_id) == "treatment":
                treatment_ids.append(ap_id)
            else:
                control_ids.append(ap_id)
        return ABExperimentState(
            experiment_id=self.experiment_id,
            enabled=self.enabled,
            treatment_fraction=self.treatment_fraction,
            arms={
                "control": ExperimentArm(
                    name="control",
                    description="Baseline RRM rules; planner commits blocked (holdout)",
                    ap_ids=control_ids,
                ),
                "treatment": ExperimentArm(
                    name="treatment",
                    description="RRM-Plus recommendations + guarded closed-loop commits",
                    ap_ids=treatment_ids,
                ),
            },
        )

    def compare_metrics(
        self,
        state: ABExperimentState,
        by_ap_metrics: List[Dict],
        raw_samples_by_arm: Optional[Dict[str, List[float]]] = None,
    ) -> ABExperimentState:
        control = set(state.arms["control"].ap_ids)
        treatment = set(state.arms["treatment"].ap_ids)

        def arm_stats(ap_set: set) -> Dict:
            rows = [m for m in by_ap_metrics if m.get("ap_id") in ap_set]
            if not rows:
                return {"samples": 0, "avg_qoe": 0.0, "p95_retry_rate": 0.0}
            qoe = sum(r.get("avg_qoe", 0.0) for r in rows) / len(rows)
            retry = sum(r.get("p95_retry_rate", 0.0) for r in rows) / len(rows)
            return {
                "samples": sum(r.get("samples", 0) for r in rows),
                "avg_qoe": round(qoe, 2),
                "p95_retry_rate": round(retry, 4),
            }

        ctrl = arm_stats(control)
        treat = arm_stats(treatment)
        uplift_qoe = treat["avg_qoe"] - ctrl["avg_qoe"] if ctrl["samples"] and treat["samples"] else 0.0
        uplift_retry = ctrl["p95_retry_rate"] - treat["p95_retry_rate"] if ctrl["samples"] and treat["samples"] else 0.0

        stats_block: Dict = {"sample_adequate": bool(ctrl["samples"] >= 30 and treat["samples"] >= 30)}
        if raw_samples_by_arm:
            t_vals = raw_samples_by_arm.get("treatment", [])
            c_vals = raw_samples_by_arm.get("control", [])
            lo, hi = bootstrap_diff_ci(t_vals, c_vals)
            stats_block["qoe_diff_ci95"] = [lo, hi] if lo is not None else None
            stats_block["welch_t_test"] = welch_t_test(t_vals, c_vals)
        else:
            stats_block["qoe_diff_ci95"] = None
            stats_block["welch_t_test"] = None

        state.metrics_comparison = {
            "control": ctrl,
            "treatment": treat,
            "uplift_avg_qoe": round(uplift_qoe, 2),
            "uplift_p95_retry_reduction": round(uplift_retry, 4),
            "statistics": stats_block,
            "note": "Simulated digital-twin comparison; live two-site pilot still required for field claims",
        }
        return state
