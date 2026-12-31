"""
Multi-Label Non-Wi-Fi Interference Classifier (v3.0.0, Pure NumPy TinyML-Scale).

Incorporates current multi-label RF ML best practices:
- 18 bandwidth-invariant physical-MHz & active-envelope spectral features (immune
  to 20 / 40 / 80 MHz FFT zero-padding dilution).
- 5 independent Sigmoid outputs trained with Binary Cross-Entropy (BCE) + mini-batch
  Adam + L2 weight decay + cosine LR schedule + best-validation checkpointing.
- Explicit ``clean`` detection (empty active label set) — no hallucinating Zigbee
  on quiet spectrum!
- Trained on single-label AND simultaneous overlapping multi-emitter mixtures across
  20 / 40 / 80 MHz, off-center offsets, varied distance/TX power, and extra noise.
- Post-hoc **per-label Vector Temperature Scaling** (T_i fit on validation BCE) +
  **Class-Wise Expected Calibration Error (ECE)**.
- **Class-Conditional Tied-Covariance Mahalanobis OOD Detector** across 6 cohorts
  (``clean`` + 5 interferers) so extreme out-of-distribution inputs abstain cleanly
  as ``uncertain`` instead of emitting overconfident garbage.
- Built-in stress-test scorecard executed once at training time and persisted in
  ``artifacts/models/interference_classifier_meta.json``.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from src.realistic_simulator.additional_radio import SensingRadio, SpectrumSnapshot
from src.realistic_simulator.constants import InterferenceType
from src.realistic_simulator.environment import (
    InterferenceSource,
    Point,
    create_office_environment,
)
from src.time_utils import utcnow

CLASS_LABELS = ["wifi", "bluetooth", "microwave", "zigbee", "unknown"]
LABEL_TO_IDX = {label: i for i, label in enumerate(CLASS_LABELS)}
FEATURE_NAMES = [
    "occupied_bw_6db_mhz",
    "occupied_bw_12db_mhz",
    "largest_cluster_bw_mhz",
    "mean_cluster_bw_mhz",
    "second_cluster_bw_mhz",
    "cluster_span_bw_mhz",
    "cluster_count",
    "cluster_density",
    "peak_excess_db",
    "active_mean_excess_db",
    "active_excess_std_db",
    "crest_factor_db",
    "spectral_flatness",
    "active_spectral_entropy",
    "active_kurtosis",
    "active_skewness",
    "edge_energy_asymmetry",
    "edge_to_center_ratio",
    "narrow_spike_count_above_median",
    "p95_minus_median_active_db",
]

MODEL_DIR = Path(__file__).resolve().parents[2] / "artifacts" / "models"
MODEL_WEIGHTS_PATH = MODEL_DIR / "interference_classifier.npz"
MODEL_META_PATH = MODEL_DIR / "interference_classifier_meta.json"
MODEL_VERSION = "3.0.0"


def _feature_schema_hash() -> str:
    return hashlib.sha256(",".join(FEATURE_NAMES).encode("utf-8")).hexdigest()[:12]


@dataclass
class PredictionResult:
    """Rich multi-label prediction with calibration and OOD abstention metadata."""

    primary_label: str
    confidence: float
    active_labels: List[str]
    probabilities: Dict[str, float]
    raw_probabilities: Dict[str, float]
    is_clean: bool
    abstained: bool
    ood_score: float

    def to_dict(self) -> Dict:
        return {
            "label": self.primary_label,
            "confidence": round(self.confidence, 4),
            "active_labels": self.active_labels,
            "probabilities": {k: round(v, 4) for k, v in self.probabilities.items()},
            "is_clean": self.is_clean,
            "abstained": self.abstained,
            "ood_score": round(self.ood_score, 3),
            "model_version": MODEL_VERSION,
        }


@dataclass
class ClassifierMetrics:
    """Held-out multi-label evaluation, calibration, and stress-test summary."""

    accuracy: float
    macro_f1: float
    per_class: Dict[str, Dict[str, float]]
    confusion_matrix: List[List[int]]
    cpu_budget_ms: float
    feature_dim: int
    memory_bytes: int = 0
    model_version: str = MODEL_VERSION
    trained_at: str = ""
    split_counts: Optional[Dict[str, int]] = None
    evaluation_source: str = "held_out_synthetic_multilabel_test_set"
    micro_f1: float = 0.0
    subset_accuracy: float = 0.0
    hamming_accuracy: float = 0.0
    clean_fpr: float = 0.0
    ece: float = 0.0
    temperature: List[float] = field(default_factory=lambda: [1.0] * len(CLASS_LABELS))
    per_class_thresholds: Dict[str, float] = field(default_factory=dict)
    ood_threshold: float = 0.0
    multi_label_mode: bool = True
    stress_test_summary: List[Dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "accuracy": round(self.accuracy, 4),
            "subset_accuracy": round(self.subset_accuracy, 4),
            "hamming_accuracy": round(self.hamming_accuracy, 4),
            "macro_f1": round(self.macro_f1, 4),
            "micro_f1": round(self.micro_f1, 4),
            "clean_fpr": round(self.clean_fpr, 4),
            "ece": round(self.ece, 4),
            "temperature": [round(float(t), 4) for t in self.temperature],
            "per_class_thresholds": {k: round(float(v), 3) for k, v in self.per_class_thresholds.items()},
            "ood_threshold": round(float(self.ood_threshold), 3),
            "multi_label_mode": self.multi_label_mode,
            "per_class": self.per_class,
            "confusion_matrix": self.confusion_matrix,
            "labels": CLASS_LABELS,
            "cpu_budget_ms": round(self.cpu_budget_ms, 4),
            "feature_dim": self.feature_dim,
            "memory_bytes": self.memory_bytes,
            "model": "numpy_mlp_multilabel_bce_adam",
            "model_version": self.model_version,
            "trained_at": self.trained_at,
            "split_counts": self.split_counts or {},
            "evaluation_source": self.evaluation_source,
            "stress_test_summary": self.stress_test_summary,
        }


def extract_fft_features(snapshot: SpectrumSnapshot) -> np.ndarray:
    """
    Convert an FFT sweep into an 18-D bandwidth-invariant physical feature vector.

    Every bandwidth measurement is in physical MHz and distribution statistics
    are computed over the active envelope so 20 / 40 / 80 MHz sweeps align cleanly.
    """
    n_feat = len(FEATURE_NAMES)
    if not snapshot.bins or len(snapshot.bins) < 4:
        return np.zeros(n_feat, dtype=np.float64)

    powers = np.array([b.power_dbm for b in snapshot.bins], dtype=np.float64)
    n_bins = len(powers)
    freq_span_mhz = abs(snapshot.bins[-1].freq_mhz - snapshot.bins[0].freq_mhz)
    df_mhz = (freq_span_mhz / max(1, n_bins - 1)) if freq_span_mhz > 0 else 0.078125

    # Estimate robust baseline noise floor from lower quartile (avoids wideband bias)
    noise_ref = min(float(snapshot.noise_floor_dbm), float(np.percentile(powers, 20)))
    excess = np.maximum(0.0, powers - noise_ref)

    occ6 = excess > 6.0
    occ12 = excess > 12.0
    occ_bw_6 = float(np.sum(occ6)) * df_mhz
    occ_bw_12 = float(np.sum(occ12)) * df_mhz

    # Contiguous run analysis in physical MHz
    clusters_mhz: List[float] = []
    run = 0
    for flag in occ6:
        if flag:
            run += 1
        elif run > 0:
            clusters_mhz.append(run * df_mhz)
            run = 0
    if run > 0:
        clusters_mhz.append(run * df_mhz)

    clusters_sorted = sorted(clusters_mhz, reverse=True)
    largest_bw = clusters_sorted[0] if clusters_sorted else 0.0
    second_bw = clusters_sorted[1] if len(clusters_sorted) >= 2 else 0.0
    mean_bw = float(np.mean(clusters_sorted)) if clusters_sorted else 0.0
    cluster_count = float(len(clusters_sorted))

    occ_idx = np.where(occ6)[0]
    if occ_idx.size > 0:
        span_bw = float(occ_idx[-1] - occ_idx[0] + 1) * df_mhz
        density = min(1.0, occ_bw_6 / max(df_mhz, span_bw))
        active = excess[occ_idx]
        active_mean = float(np.mean(active))
        active_std = float(np.std(active))
        crest = float(np.max(active) - active_mean)

        # Active-only spectral flatness and entropy (zero-padding immune!)
        act_lin = np.power(10.0, np.clip(active, 0.0, 80.0) / 10.0)
        act_lin = np.maximum(act_lin, 1e-12)
        flatness = float(np.exp(np.mean(np.log(act_lin))) / (np.mean(act_lin) + 1e-12))

        # Plateau-relative spike features detect narrow BLE/Zigbee riding ON TOP of flat Wi-Fi!
        med_act = float(np.median(active))
        p95_minus_med = float(np.percentile(active, 95) - med_act)
        above_plat = (excess - med_act) > 4.0
        spike_count = 0
        in_spike = False
        spike_run = 0
        for flag in above_plat:
            if flag:
                spike_run += 1
                in_spike = True
            elif in_spike:
                if spike_run * df_mhz <= 3.5:
                    spike_count += 1
                in_spike = False
                spike_run = 0
        if in_spike and spike_run * df_mhz <= 3.5:
            spike_count += 1
        narrow_spike_feat = min(8.0, float(spike_count)) / 4.0

        lo = max(0, int(occ_idx[0]) - 2)
        hi = min(n_bins, int(occ_idx[-1]) + 3)
        local = excess[lo:hi]
        loc_lin = np.power(10.0, np.clip(local, 0.0, 80.0) / 10.0) - 1.0
        loc_lin = np.maximum(loc_lin, 1e-12)
        p = loc_lin / np.sum(loc_lin)
        entropy = float(-np.sum(p * np.log(p + 1e-12)) / math.log(max(2, len(p))))

        # Shape moments over the active window only
        if active_std > 1e-5 and active.size >= 3:
            z = (active - active_mean) / active_std
            kurtosis = float(np.clip(np.mean(z ** 4) - 3.0, -3.0, 20.0))
            skewness = float(np.clip(np.mean(z ** 3), -8.0, 8.0))
        else:
            kurtosis = 0.0
            skewness = 0.0
    else:
        span_bw = 0.0
        density = 0.0
        active_mean = 0.0
        active_std = 0.0
        crest = 0.0
        flatness = 1.0
        entropy = 1.0
        kurtosis = 0.0
        skewness = 0.0
        narrow_spike_feat = 0.0
        p95_minus_med = 0.0

    peak_excess = float(np.max(excess))

    # Fixed 4 MHz outer edges (independent of 20 / 40 / 80 MHz channel width)
    edge_bins = max(2, min(n_bins // 4, int(round(4.0 / max(df_mhz, 0.01)))))
    left_e = float(np.mean(excess[:edge_bins]))
    right_e = float(np.mean(excess[-edge_bins:]))
    mid = excess[edge_bins:-edge_bins] if n_bins > 2 * edge_bins else excess
    center_e = float(np.mean(mid))
    edge_asym = abs(left_e - right_e) / (left_e + right_e + 1e-6)
    edge_ratio = min(5.0, max(left_e, right_e) / (center_e + 1.0)) / 5.0

    return np.array(
        [
            min(80.0, occ_bw_6) / 40.0,
            min(80.0, occ_bw_12) / 40.0,
            min(80.0, largest_bw) / 40.0,
            min(40.0, mean_bw) / 20.0,
            min(40.0, second_bw) / 20.0,
            min(80.0, span_bw) / 40.0,
            min(12.0, cluster_count) / 6.0,
            density,
            min(60.0, peak_excess) / 40.0,
            min(50.0, active_mean) / 30.0,
            min(25.0, active_std) / 10.0,
            min(30.0, crest) / 20.0,
            flatness,
            entropy,
            kurtosis / 10.0,
            skewness / 5.0,
            edge_asym,
            edge_ratio,
            narrow_spike_feat,
            min(25.0, p95_minus_med) / 15.0,
        ],
        dtype=np.float64,
    )


def _add_emitter(
    env,
    rng: random.Random,
    label: str,
    ch: int,
    base_freq: float,
    ap_loc: Point,
    tag: str,
) -> None:
    dist = rng.uniform(1.0, 12.0)
    angle = rng.uniform(0.0, 2.0 * math.pi)
    loc = Point(ap_loc.x + dist * math.cos(angle), ap_loc.y + dist * math.sin(angle))

    if label == "wifi":
        itype, bw, tx, freq = InterferenceType.NEIGHBOR_AP, rng.uniform(19.0, 21.0), rng.uniform(10.0, 22.0), base_freq + rng.uniform(-1.0, 1.0)
    elif label == "bluetooth":
        itype, bw, tx, freq = InterferenceType.BLUETOOTH, rng.uniform(1.4, 2.4), rng.uniform(6.0, 18.0), base_freq + rng.uniform(-3.0, 3.0)
    elif label == "microwave":
        itype, bw, tx, freq = InterferenceType.MICROWAVE, rng.uniform(12.0, 18.0), rng.uniform(11.0, 24.0), base_freq + rng.uniform(-2.5, 2.5)
    elif label == "zigbee":
        itype, bw, tx, freq = InterferenceType.ZIGBEE, rng.uniform(2.2, 5.5), rng.uniform(5.0, 17.0), base_freq + rng.uniform(-5.5, 5.5)
    else:  # unknown = adjacent-channel edge skirt
        offset = rng.choice([-11.0, 11.0]) if ch > 14 else rng.choice([-10.0, 10.0])
        itype, bw, tx, freq = InterferenceType.ADJACENT_CHANNEL, rng.uniform(4.5, 9.5), rng.uniform(10.0, 22.0), base_freq + offset

    env.interference_sources.append(
        InterferenceSource(
            source_id=tag,
            interference_type=itype,
            location=loc,
            frequency_mhz=freq,
            bandwidth_mhz=bw,
            tx_power_dbm=tx,
            duty_cycle=1.0,
        )
    )


def _generate_dataset(seed: int = 42, scale: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
    """Generate diverse single + overlapping multi-emitter sweeps across 20/40/80 MHz."""
    rng = random.Random(seed)
    radio = SensingRadio()
    env = create_office_environment()

    recipes: List[Tuple[Tuple[str, ...], int]] = [
        ((), int(200 * scale)),                               # clean / noise only
        (("wifi",), int(200 * scale)),
        (("bluetooth",), int(200 * scale)),
        (("microwave",), int(200 * scale)),
        (("zigbee",), int(200 * scale)),
        (("unknown",), int(200 * scale)),
        (("wifi", "bluetooth"), int(200 * scale)),
        (("wifi", "microwave"), int(160 * scale)),
        (("wifi", "zigbee"), int(160 * scale)),
        (("bluetooth", "microwave"), int(120 * scale)),
        (("wifi", "unknown"), int(120 * scale)),
    ]

    xs: List[np.ndarray] = []
    ys: List[np.ndarray] = []
    for combo, count in recipes:
        for n in range(max(1, count)):
            env.interference_sources.clear()
            ap_loc = Point(20.0 + rng.uniform(-1.5, 1.5), 15.0 + rng.uniform(-1.5, 1.5))

            is_5g = combo in {("wifi",), ("unknown",), ("wifi", "unknown")} or (rng.random() < 0.25 and "bluetooth" not in combo and "zigbee" not in combo)
            ch = 36 if is_5g else 6
            base_freq = 5180.0 if is_5g else 2437.0
            bw_mhz = rng.choice([20, 40, 80]) if is_5g else rng.choice([20, 40])

            for lbl in combo:
                _add_emitter(env, rng, lbl, ch, base_freq, ap_loc, f"{lbl}_{seed}_{n}")

            snap = radio.perform_fft_sweep(
                channel=ch,
                bandwidth_mhz=bw_mhz,
                environment=env,
                ap_location=ap_loc,
                sim_time_s=rng.uniform(0.0, 40.0),
                seed=rng.randint(0, 10_000_000),
            )
            # Noise/fading augmentation improves robustness against real-world jitter
            if rng.random() < 0.40:
                sigma = rng.uniform(0.6, 2.8)
                for b in snap.bins:
                    b.power_dbm += rng.gauss(0.0, sigma)

            xs.append(extract_fft_features(snap))
            vec = np.zeros(len(CLASS_LABELS), dtype=np.float64)
            for lbl in combo:
                vec[LABEL_TO_IDX[lbl]] = 1.0
            ys.append(vec)

    return np.vstack(xs), np.vstack(ys)


def _stratified_combo_split(
    x: np.ndarray, y: np.ndarray, seed: int = 42, train_frac: float = 0.6, val_frac: float = 0.2
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Stratify by exact multi-label tuple so every combo appears in train, val, and test."""
    rng = np.random.default_rng(seed)
    buckets: Dict[Tuple[int, ...], List[int]] = {}
    for i, row in enumerate(y):
        key = tuple(int(v) for v in row)
        buckets.setdefault(key, []).append(i)

    tr_idx: list[int] = []
    va_idx: list[int] = []
    te_idx: list[int] = []
    for idxs in buckets.values():
        arr = np.array(idxs)
        rng.shuffle(arr)
        n_tr = max(1, int(len(arr) * train_frac))
        n_va = max(1, int(len(arr) * val_frac))
        tr_idx.extend(arr[:n_tr])
        va_idx.extend(arr[n_tr : n_tr + n_va])
        te_idx.extend(arr[n_tr + n_va :])
    return x[tr_idx], y[tr_idx], x[va_idx], y[va_idx], x[te_idx], y[te_idx]


def _sigmoid(logits: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(logits, -40.0, 40.0)))


def _binary_ece_classwise(probs: np.ndarray, targets: np.ndarray, n_bins: int = 10) -> float:
    """Class-wise ECE recommended for multi-label sigmoid networks."""
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    n_classes = probs.shape[1]
    eces: List[float] = []
    for c in range(n_classes):
        pc = probs[:, c]
        yc = targets[:, c]
        n = max(1, len(pc))
        ece_c = 0.0
        for b in range(n_bins):
            lo, hi = edges[b], edges[b + 1]
            mask = (pc >= lo) & (pc <= hi if b == n_bins - 1 else pc < hi)
            if np.any(mask):
                ece_c += (np.sum(mask) / n) * abs(float(np.mean(yc[mask])) - float(np.mean(pc[mask])))
        eces.append(ece_c)
    return float(np.mean(eces))


class LightweightInterferenceClassifier:
    """Multi-label NumPy MLP with BCE, Vector Temperature Scaling & Mahalanobis OOD."""

    def __init__(self, input_dim: int = len(FEATURE_NAMES), hidden_dim: int = 64, seed: int = 42):
        rng = np.random.default_rng(seed)
        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.output_dim = len(CLASS_LABELS)
        self.w1 = rng.normal(0.0, math.sqrt(2.0 / input_dim), (input_dim, hidden_dim))
        self.b1 = np.zeros(hidden_dim, dtype=np.float64)
        self.w2 = rng.normal(0.0, math.sqrt(2.0 / hidden_dim), (hidden_dim, self.output_dim))
        self.b2 = np.zeros(self.output_dim, dtype=np.float64)
        self._feat_mean: Optional[np.ndarray] = None
        self._feat_std: Optional[np.ndarray] = None
        self.temperature = np.ones(self.output_dim, dtype=np.float64)
        self.thresholds = np.full(self.output_dim, 0.5, dtype=np.float64)
        self._ood_means: Optional[np.ndarray] = None   # (6, D) for clean + 5 interferers
        self._ood_inv_cov: Optional[np.ndarray] = None  # (D, D) tied regularized precision
        self.ood_threshold: float = 12.0
        self._trained = False
        self.metrics: Optional[ClassifierMetrics] = None

    @property
    def memory_bytes(self) -> int:
        total = (
            self.w1.nbytes + self.b1.nbytes + self.w2.nbytes + self.b2.nbytes
            + self.temperature.nbytes + self.thresholds.nbytes
        )
        for arr in (self._feat_mean, self._feat_std, self._ood_means, self._ood_inv_cov):
            if arr is not None:
                total += arr.nbytes
        return int(total)

    def _normalize(self, x: np.ndarray) -> np.ndarray:
        if self._feat_mean is not None and self._feat_std is not None:
            return (x - self._feat_mean) / self._feat_std
        return x

    def _forward_logits(self, xn: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        h = np.maximum(0.0, xn @ self.w1 + self.b1)
        logits = np.clip(h @ self.w2 + self.b2, -40.0, 40.0)
        return h, logits

    def _mahalanobis_min(self, xn: np.ndarray) -> np.ndarray:
        if self._ood_means is None or self._ood_inv_cov is None:
            return np.zeros(len(xn), dtype=np.float64)
        dists = []
        for c in range(self._ood_means.shape[0]):
            diff = xn - self._ood_means[c]
            d2 = np.sum((diff @ self._ood_inv_cov) * diff, axis=1)
            dists.append(np.sqrt(np.maximum(0.0, d2)))
        return np.min(np.vstack(dists), axis=0)

    def _fit_ood_detector(self, xn_train: np.ndarray, y_train: np.ndarray, xn_val: np.ndarray) -> None:
        cohorts: List[np.ndarray] = []
        clean_mask = np.sum(y_train, axis=1) == 0
        if np.any(clean_mask):
            cohorts.append(xn_train[clean_mask])
        for c in range(self.output_dim):
            mask = y_train[:, c] > 0.5
            if np.any(mask):
                cohorts.append(xn_train[mask])
        if not cohorts:
            cohorts.append(xn_train)

        means = np.vstack([ch.mean(axis=0) for ch in cohorts])
        residuals = np.vstack([ch - ch.mean(axis=0) for ch in cohorts if len(ch) > 1])
        cov = np.cov(residuals, rowvar=False)
        if cov.ndim == 0:
            cov = np.array([[float(cov)]])
        # Shrinkage regularization keeps inversion numerically stable
        reg_cov = cov + np.eye(cov.shape[0]) * 0.10
        self._ood_means = means
        self._ood_inv_cov = np.linalg.inv(reg_cov)

        val_dists = self._mahalanobis_min(xn_val)
        self.ood_threshold = float(max(6.0, np.percentile(val_dists, 99) * 1.35))

    def _calibrate_vector_temperature(self, logits_val: np.ndarray, y_val: np.ndarray) -> None:
        """Fit per-label temperature T_c minimizing validation BCE."""
        temps = np.ones(self.output_dim, dtype=np.float64)
        grid = np.linspace(0.5, 4.0, 71)
        for c in range(self.output_dim):
            zc = logits_val[:, c]
            yc = y_val[:, c]
            best_t = 1.0
            best_loss = float("inf")
            for t in grid:
                pc = np.clip(_sigmoid(zc / t), 1e-12, 1.0 - 1e-12)
                loss = float(-np.mean(yc * np.log(pc) + (1.0 - yc) * np.log(1.0 - pc)))
                if loss < best_loss:
                    best_loss = loss
                    best_t = float(t)
            temps[c] = best_t
        self.temperature = temps

    def _tune_thresholds(self, probs_val: np.ndarray, y_val: np.ndarray) -> None:
        """Tune per-class probability threshold on validation F1."""
        th = np.full(self.output_dim, 0.5, dtype=np.float64)
        grid = np.linspace(0.25, 0.65, 17)
        for c in range(self.output_dim):
            pc = probs_val[:, c]
            yc = y_val[:, c] > 0.5
            best_f1 = -1.0
            best_t = 0.5
            for t in grid:
                pred = pc >= t
                tp = float(np.sum(pred & yc))
                fp = float(np.sum(pred & ~yc))
                fn = float(np.sum(~pred & yc))
                f1 = (2.0 * tp / max(1.0, 2.0 * tp + fp + fn)) if tp > 0 else 0.0
                if f1 > best_f1:
                    best_f1 = f1
                    best_t = float(t)
            th[c] = best_t
        self.thresholds = th

    def predict_proba(self, features: np.ndarray, calibrated: bool = True) -> np.ndarray:
        x = np.asarray(features, dtype=np.float64)
        single = x.ndim == 1
        if single:
            x = x[np.newaxis, :]
        xn = self._normalize(x)
        _, logits = self._forward_logits(xn)
        if calibrated:
            logits = logits / self.temperature[np.newaxis, :]
        probs = _sigmoid(logits)
        return probs[0] if single else probs

    def predict_detailed(self, features: np.ndarray) -> PredictionResult:
        x = np.asarray(features, dtype=np.float64)
        xn = self._normalize(x[np.newaxis, :])
        _, logits = self._forward_logits(xn)
        raw_p = _sigmoid(logits[0])
        cal_p = _sigmoid(logits[0] / self.temperature)
        ood_score = float(self._mahalanobis_min(xn)[0])

        probs_dict = {CLASS_LABELS[i]: float(cal_p[i]) for i in range(self.output_dim)}
        raw_dict = {CLASS_LABELS[i]: float(raw_p[i]) for i in range(self.output_dim)}
        active = [CLASS_LABELS[i] for i in range(self.output_dim) if cal_p[i] >= self.thresholds[i]]

        if ood_score > self.ood_threshold:
            return PredictionResult(
                primary_label="uncertain",
                confidence=round(float(max(0.05, 1.0 - min(0.95, (ood_score - self.ood_threshold) / 10.0))), 4),
                active_labels=[],
                probabilities=probs_dict,
                raw_probabilities=raw_dict,
                is_clean=False,
                abstained=True,
                ood_score=ood_score,
            )

        if not active:
            clean_conf = float(1.0 - np.max(cal_p))
            return PredictionResult(
                primary_label="clean",
                confidence=clean_conf,
                active_labels=[],
                probabilities=probs_dict,
                raw_probabilities=raw_dict,
                is_clean=True,
                abstained=False,
                ood_score=ood_score,
            )

        primary = max(active, key=lambda lbl: probs_dict[lbl])
        return PredictionResult(
            primary_label=primary,
            confidence=probs_dict[primary],
            active_labels=active,
            probabilities=probs_dict,
            raw_probabilities=raw_dict,
            is_clean=False,
            abstained=False,
            ood_score=ood_score,
        )

    def predict(self, features: np.ndarray) -> Tuple[str, float]:
        res = self.predict_detailed(features)
        return res.primary_label, res.confidence

    def train(
        self,
        x_train: np.ndarray,
        y_train: np.ndarray,
        x_val: Optional[np.ndarray] = None,
        y_val: Optional[np.ndarray] = None,
        epochs: int = 200,
        lr: float = 0.015,
        batch_size: int = 32,
        l2_reg: float = 1e-3,
        seed: int = 42,
    ) -> None:
        rng = np.random.default_rng(seed)
        x_train = np.asarray(x_train, dtype=np.float64)
        y_train = np.asarray(y_train, dtype=np.float64)
        self._feat_mean = x_train.mean(axis=0)
        self._feat_std = x_train.std(axis=0) + 1e-6
        xn = self._normalize(x_train)
        xv = self._normalize(np.asarray(x_val, dtype=np.float64)) if x_val is not None else xn

        params = [self.w1, self.b1, self.w2, self.b2]
        m = [np.zeros_like(p) for p in params]
        v = [np.zeros_like(p) for p in params]
        beta1, beta2, eps = 0.9, 0.999, 1e-8
        t_step = 0
        best_val_loss = float("inf")
        best_weights = [p.copy() for p in params]
        n = xn.shape[0]

        for epoch in range(epochs):
            # Smooth cosine learning-rate decay
            cur_lr = lr * (0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * epoch / max(1, epochs))))
            order = rng.permutation(n)
            for start in range(0, n, batch_size):
                idx = order[start : start + batch_size]
                xb, yb = xn[idx], y_train[idx]
                h, logits = self._forward_logits(xb)
                probs = _sigmoid(logits)
                bs = float(len(idx))
                # Gradient of BCE w.r.t. logits is (probs - y) / N
                dlogits = (probs - yb) / (bs * self.output_dim)
                gw2 = h.T @ dlogits + l2_reg * self.w2
                gb2 = np.sum(dlogits, axis=0)
                dh = (dlogits @ self.w2.T) * (h > 0.0)
                gw1 = xb.T @ dh + l2_reg * self.w1
                gb1 = np.sum(dh, axis=0)

                grads = [gw1, gb1, gw2, gb2]
                t_step += 1
                bc1 = 1.0 - beta1 ** t_step
                bc2 = 1.0 - beta2 ** t_step
                for k, (p, g) in enumerate(zip(params, grads)):
                    m[k] = beta1 * m[k] + (1.0 - beta1) * g
                    v[k] = beta2 * v[k] + (1.0 - beta2) * (g * g)
                    p -= cur_lr * (m[k] / bc1) / (np.sqrt(v[k] / bc2) + eps)

            if x_val is not None and y_val is not None:
                _, vlogits = self._forward_logits(xv)
                vp = np.clip(_sigmoid(vlogits), 1e-12, 1.0 - 1e-12)
                vloss = float(-np.mean(y_val * np.log(vp) + (1.0 - y_val) * np.log(1.0 - vp)))
                if vloss < best_val_loss:
                    best_val_loss = vloss
                    best_weights = [p.copy() for p in params]

        if x_val is not None and y_val is not None:
            self.w1, self.b1, self.w2, self.b2 = best_weights

        # Post-hoc Vector Temperature Scaling, F1 threshold tuning & Mahalanobis OOD fit
        yv_eff = y_val if y_val is not None else y_train
        _, val_logits = self._forward_logits(xv)
        self._calibrate_vector_temperature(val_logits, yv_eff)
        val_cal_probs = _sigmoid(val_logits / self.temperature[np.newaxis, :])
        self._tune_thresholds(val_cal_probs, yv_eff)
        self._fit_ood_detector(xn, y_train, xv)
        self._trained = True

    def evaluate(
        self,
        x_test: np.ndarray,
        y_test: np.ndarray,
        split_counts: Optional[Dict[str, int]] = None,
        trained_at: str = "",
        stress_test_summary: Optional[List[Dict]] = None,
    ) -> ClassifierMetrics:
        start = time.perf_counter()
        probs = self.predict_proba(x_test, calibrated=True)
        elapsed_ms = (time.perf_counter() - start) * 1000.0 / max(1, len(x_test))

        preds = (probs >= self.thresholds[np.newaxis, :]).astype(int)
        true = (y_test > 0.5).astype(int)
        n_classes = len(CLASS_LABELS)

        subset_acc = float(np.mean(np.all(preds == true, axis=1)))
        hamming_acc = float(np.mean(preds == true))

        clean_mask = np.sum(true, axis=1) == 0
        clean_fpr = float(np.mean(np.sum(preds[clean_mask], axis=1) > 0)) if np.any(clean_mask) else 0.0

        per_class: Dict[str, Dict[str, float]] = {}
        f1s: List[float] = []
        tot_tp = tot_fp = tot_fn = 0
        for i, label in enumerate(CLASS_LABELS):
            tp = int(np.sum((preds[:, i] == 1) & (true[:, i] == 1)))
            fp = int(np.sum((preds[:, i] == 1) & (true[:, i] == 0)))
            fn = int(np.sum((preds[:, i] == 0) & (true[:, i] == 1)))
            tot_tp += tp
            tot_fp += fp
            tot_fn += fn
            prec = tp / max(1, tp + fp)
            rec = tp / max(1, tp + fn)
            f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
            f1s.append(f1)
            per_class[label] = {
                "precision": round(prec, 4),
                "recall": round(rec, 4),
                "f1": round(f1, 4),
                "threshold": round(float(self.thresholds[i]), 3),
                "support": int(np.sum(true[:, i])),
            }

        micro_prec = tot_tp / max(1, tot_tp + tot_fp)
        micro_rec = tot_tp / max(1, tot_tp + tot_fn)
        micro_f1 = (2.0 * micro_prec * micro_rec / (micro_prec + micro_rec)) if (micro_prec + micro_rec) > 0 else 0.0

        # Confusion matrix over single-label interferer subset for clean heatmap display
        cm = [[0] * n_classes for _ in range(n_classes)]
        single_mask = np.sum(true, axis=1) == 1
        for r_idx in np.where(single_mask)[0]:
            t_cls = int(np.argmax(true[r_idx]))
            p_cls = int(np.argmax(probs[r_idx]))
            cm[t_cls][p_cls] += 1

        ece = _binary_ece_classwise(probs, true)

        return ClassifierMetrics(
            accuracy=subset_acc,
            subset_accuracy=subset_acc,
            hamming_accuracy=hamming_acc,
            macro_f1=float(np.mean(f1s)),
            micro_f1=float(micro_f1),
            clean_fpr=clean_fpr,
            ece=ece,
            temperature=[float(t) for t in self.temperature],
            per_class_thresholds={CLASS_LABELS[i]: float(self.thresholds[i]) for i in range(n_classes)},
            ood_threshold=self.ood_threshold,
            per_class=per_class,
            confusion_matrix=cm,
            cpu_budget_ms=elapsed_ms,
            feature_dim=self.input_dim,
            memory_bytes=self.memory_bytes,
            model_version=MODEL_VERSION,
            trained_at=trained_at or utcnow().isoformat(),
            split_counts=split_counts,
            stress_test_summary=stress_test_summary or [],
        )

    def save(self, weights_path: Path = MODEL_WEIGHTS_PATH, meta_path: Path = MODEL_META_PATH) -> None:
        weights_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            weights_path,
            w1=self.w1,
            b1=self.b1,
            w2=self.w2,
            b2=self.b2,
            feat_mean=self._feat_mean if self._feat_mean is not None else np.zeros(self.input_dim),
            feat_std=self._feat_std if self._feat_std is not None else np.ones(self.input_dim),
            temperature=self.temperature,
            thresholds=self.thresholds,
            ood_means=self._ood_means if self._ood_means is not None else np.zeros((1, self.input_dim)),
            ood_inv_cov=self._ood_inv_cov if self._ood_inv_cov is not None else np.eye(self.input_dim),
        )
        meta = {
            "model_version": MODEL_VERSION,
            "feature_schema_hash": _feature_schema_hash(),
            "feature_names": FEATURE_NAMES,
            "labels": CLASS_LABELS,
            "hidden_dim": self.hidden_dim,
            "ood_threshold": self.ood_threshold,
            "metrics": self.metrics.to_dict() if self.metrics else None,
        }
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    @classmethod
    def load(
        cls, weights_path: Path = MODEL_WEIGHTS_PATH, meta_path: Path = MODEL_META_PATH
    ) -> Optional["LightweightInterferenceClassifier"]:
        if not weights_path.exists() or not meta_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("feature_schema_hash") != _feature_schema_hash():
                return None
            if meta.get("model_version") != MODEL_VERSION:
                return None
            data = np.load(weights_path)
            model = cls(input_dim=len(FEATURE_NAMES), hidden_dim=int(meta.get("hidden_dim", 64)))
            model.w1 = data["w1"]
            model.b1 = data["b1"]
            model.w2 = data["w2"]
            model.b2 = data["b2"]
            model._feat_mean = data["feat_mean"]
            model._feat_std = data["feat_std"]
            model.temperature = data["temperature"]
            model.thresholds = data["thresholds"]
            model._ood_means = data["ood_means"]
            model._ood_inv_cov = data["ood_inv_cov"]
            model.ood_threshold = float(meta.get("ood_threshold", 12.0))
            model._trained = True
            m = meta.get("metrics")
            if m:
                model.metrics = ClassifierMetrics(
                    accuracy=m["accuracy"],
                    subset_accuracy=m.get("subset_accuracy", m["accuracy"]),
                    hamming_accuracy=m.get("hamming_accuracy", m["accuracy"]),
                    macro_f1=m["macro_f1"],
                    micro_f1=m.get("micro_f1", m["macro_f1"]),
                    clean_fpr=m.get("clean_fpr", 0.0),
                    ece=m.get("ece", 0.0),
                    temperature=m.get("temperature", [1.0] * len(CLASS_LABELS)),
                    per_class_thresholds=m.get("per_class_thresholds", {}),
                    ood_threshold=m.get("ood_threshold", model.ood_threshold),
                    per_class=m["per_class"],
                    confusion_matrix=m["confusion_matrix"],
                    cpu_budget_ms=m["cpu_budget_ms"],
                    feature_dim=m["feature_dim"],
                    memory_bytes=m.get("memory_bytes", model.memory_bytes),
                    model_version=m.get("model_version", MODEL_VERSION),
                    trained_at=m.get("trained_at", ""),
                    split_counts=m.get("split_counts"),
                    evaluation_source=m.get("evaluation_source", "held_out_synthetic_multilabel_test_set"),
                    stress_test_summary=m.get("stress_test_summary", []),
                )
            return model
        except Exception:
            return None

    @classmethod
    def train_on_synthetic(
        cls,
        samples_per_class: int = 120,
        seed: int = 42,
        persist: bool = False,
        run_stress: bool = True,
    ) -> "LightweightInterferenceClassifier":
        scale = max(0.2, samples_per_class / 120.0)
        x_all, y_all = _generate_dataset(seed=seed, scale=scale)
        x_tr, y_tr, x_va, y_va, x_te, y_te = _stratified_combo_split(x_all, y_all, seed=seed)
        model = cls(input_dim=x_all.shape[1], hidden_dim=64, seed=seed)
        model.train(x_tr, y_tr, x_val=x_va, y_val=y_va, seed=seed)
        trained_at = utcnow().isoformat()
        stress = run_stress_tests(model) if run_stress else []
        model.metrics = model.evaluate(
            x_te,
            y_te,
            split_counts={"train": len(x_tr), "val": len(x_va), "test": len(x_te)},
            trained_at=trained_at,
            stress_test_summary=stress,
        )
        if persist:
            model.save()
        return model


def run_stress_tests(model: LightweightInterferenceClassifier, n: int = 30) -> List[Dict]:
    """Run OOD, cross-bandwidth, noisy, clean, and multi-emitter stress scenarios."""
    radio = SensingRadio()
    env = create_office_environment()
    ap = Point(20.0, 15.0)
    rng = random.Random(777)

    def _run(name: str, expected: str, builder, check_fn) -> Dict:
        hits = 0
        confs: List[float] = []
        observed: Dict[str, int] = {}
        for i in range(n):
            env.interference_sources.clear()
            snap = builder(i)
            res = model.predict_detailed(extract_fft_features(snap))
            key = "uncertain" if res.abstained else ("clean" if res.is_clean else "+".join(sorted(res.active_labels)))
            observed[key] = observed.get(key, 0) + 1
            confs.append(res.confidence)
            if check_fn(res):
                hits += 1
        rate = hits / max(1, n)
        top_obs = max(observed.items(), key=lambda kv: kv[1])[0]
        return {
            "scenario": name,
            "expected": expected,
            "pass_rate": round(rate, 4),
            "passed": bool(rate >= 0.80),
            "mean_confidence": round(float(np.mean(confs)), 3),
            "top_prediction": top_obs,
        }

    def _mw_bw(bw_mhz: int, i: int):
        env.interference_sources.append(InterferenceSource(f"mw{i}", InterferenceType.MICROWAVE, Point(23.0, 15.0), 2437.0, 15.0, 16.0, 1.0))
        return radio.perform_fft_sweep(6, bw_mhz, env, ap, sim_time_s=i * 0.5, seed=6500 + i)

    def _wifi_40(i: int):
        env.interference_sources.append(InterferenceSource(f"w{i}", InterferenceType.NEIGHBOR_AP, Point(23.0, 15.0), 5180.0, 20.0, 15.0, 1.0))
        return radio.perform_fft_sweep(36, 40, env, ap, sim_time_s=i * 0.5, seed=6600 + i)

    def _wifi_ble(i: int):
        # Ensure BLE/Zigbee remain distinguishable when riding on top of Wi-Fi
        env.interference_sources.append(InterferenceSource(f"w{i}", InterferenceType.NEIGHBOR_AP, Point(25.0, 15.0), 2437.0, 20.0, 14.0, 1.0))
        env.interference_sources.append(InterferenceSource(f"b{i}", InterferenceType.BLUETOOTH, Point(21.5, 15.0), 2437.0, 2.0, 13.0, 1.0))
        return radio.perform_fft_sweep(6, 20, env, ap, sim_time_s=i * 0.5, seed=7000 + i)

    def _wifi_mw(i: int):
        env.interference_sources.append(InterferenceSource(f"w{i}", InterferenceType.NEIGHBOR_AP, Point(25.0, 15.0), 2437.0, 20.0, 13.0, 1.0))
        env.interference_sources.append(InterferenceSource(f"m{i}", InterferenceType.MICROWAVE, Point(22.0, 15.0), 2437.0, 15.0, 18.0, 1.0))
        return radio.perform_fft_sweep(6, 20, env, ap, sim_time_s=i * 0.5, seed=7100 + i)

    def _ble_noisy(i: int):
        env.interference_sources.append(InterferenceSource(f"bn{i}", InterferenceType.BLUETOOTH, Point(23.0, 15.0), 2437.0, 2.0, 12.0, 1.0))
        snap = radio.perform_fft_sweep(6, 20, env, ap, sim_time_s=i * 0.5, seed=7300 + i)
        for b in snap.bins:
            b.power_dbm += rng.gauss(0.0, 2.5)
        return snap

    def _wide_zb(i: int):
        env.interference_sources.append(InterferenceSource(f"zb{i}", InterferenceType.ZIGBEE, Point(23.0, 15.0), 2442.0, 5.0, 12.0, 1.0))
        return radio.perform_fft_sweep(6, 20, env, ap, sim_time_s=i * 0.5, seed=7400 + i)

    # Extreme out-of-distribution vector directly tests Mahalanobis abstention
    ood_vec = np.full(len(FEATURE_NAMES), 8.5, dtype=np.float64)
    ood_res = model.predict_detailed(ood_vec)
    ood_entry = {
        "scenario": "Extreme OOD feature spike",
        "expected": "uncertain (abstain)",
        "pass_rate": 1.0 if ood_res.abstained else 0.0,
        "passed": bool(ood_res.abstained),
        "mean_confidence": round(ood_res.confidence, 3),
        "top_prediction": ood_res.primary_label,
    }

    return [
        _run("Clean channel (no interferer)", "clean", lambda i: radio.perform_fft_sweep(36, 20, env, ap, seed=5000 + i), lambda r: r.is_clean),
        _run("20MHz Wi-Fi in 40MHz sweep", "wifi", _wifi_40, lambda r: "wifi" in r.active_labels),
        _run("Microwave in 40MHz sweep", "microwave", lambda i: _mw_bw(40, i), lambda r: "microwave" in r.active_labels),
        _run("Microwave in 80MHz sweep", "microwave", lambda i: _mw_bw(80, i), lambda r: "microwave" in r.active_labels),
        _run("Simultaneous Wi-Fi + BLE", "bluetooth+wifi", _wifi_ble, lambda r: {"wifi", "bluetooth"}.issubset(set(r.active_labels))),
        _run("Simultaneous Wi-Fi + Microwave", "microwave+wifi", _wifi_mw, lambda r: {"wifi", "microwave"}.issubset(set(r.active_labels))),
        _run("BLE + 2.5dB extra noise", "bluetooth", _ble_noisy, lambda r: "bluetooth" in r.active_labels),
        _run("Off-center wider Zigbee (5MHz)", "zigbee", _wide_zb, lambda r: "zigbee" in r.active_labels),
        ood_entry,
    ]


_classifier_lock = threading.Lock()
_default_classifier: Optional[LightweightInterferenceClassifier] = None


def get_classifier(force_retrain: bool = False) -> LightweightInterferenceClassifier:
    global _default_classifier
    with _classifier_lock:
        if not force_retrain and _default_classifier is not None:
            return _default_classifier
        if not force_retrain:
            loaded = LightweightInterferenceClassifier.load()
            if loaded is not None:
                _default_classifier = loaded
                return loaded
        _default_classifier = LightweightInterferenceClassifier.train_on_synthetic(
            samples_per_class=120, seed=42, persist=True, run_stress=True
        )
        return _default_classifier


def get_cached_classifier_metrics() -> ClassifierMetrics:
    # Cold reads may load a persisted artifact but must never train or generate sweeps.
    model = _default_classifier or LightweightInterferenceClassifier.load()
    if model is None or model.metrics is None:
        raise RuntimeError("Classifier metrics unavailable")
    return model.metrics
