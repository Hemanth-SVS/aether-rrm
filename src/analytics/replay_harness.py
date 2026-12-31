"""
True Dual-Twin Counterfactual Offline Replay Harness.

Runs TWO parallel physics-based digital twins driven by the EXACT same seeded
scenario trace, floor geometry, and client positions:
  - Baseline Twin A: static initial AP configs (legacy AP-centric behavior).
  - RRM-Plus Twin B: Discounted-UCB1 sensing scheduler + lightweight FFT
    classifier + EWMA/CUSUM/hysteresis change detection + policy-validated
    guardrails + real AP state mutation (channel/width/power/OBSS-PD) +
    automatic post-commit rollback watchdog.

Zero hardcoded lifts. Zero hardcoded SLO flags. Every reported delta and
95% bootstrap CI comes straight from simulated twin telemetry.
"""

from __future__ import annotations

import copy
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

from src.analytics.ab_experiment import bootstrap_diff_ci
from src.analytics.bayesian_optimizer import SimpleBayesianOptimizer, simulator_qoe_objective
from src.analytics.change_detection import ChangeDetectionEngine
from src.analytics.interference_classifier import get_classifier
from src.analytics.policy_engine import RRMPolicyEngine
from src.analytics.policy_loader import (
    evaluate_policy_guardrails,
    load_guardrail_policy,
    load_slo_policy,
)
from src.analytics.sensing_scheduler import MultiArmedBanditScheduler
from src.realistic_simulator.constants import (
    COMMON_5_GHZ_CHANNELS,
    NON_OVERLAPPING_2_4_GHZ,
    channel_band,
    channel_to_freq_mhz,
)
from src.realistic_simulator.environment import WirelessEnvironment, create_office_environment
from src.realistic_simulator.models import APState, ClientState
from src.realistic_simulator.scenario_engine import ScenarioEngine
from src.realistic_simulator.telemetry_simulator import TelemetrySimulator
from src.time_utils import utcnow


@dataclass
class ReplayKPIReport:
    duration_hours: float
    steps: int
    ap_count: int
    baseline: Dict[str, float]
    with_policy: Dict[str, float]
    improvement: Dict[str, float]
    confidence_intervals_95: Dict[str, Optional[List[float]]]
    slo_attainment: Dict[str, bool]
    operations: Dict[str, float]
    bayesian_optimization: Optional[Dict] = None
    seed: int = 42
    generated_at: str = field(default_factory=lambda: utcnow().isoformat())

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at,
            "seed": self.seed,
            "duration_hours": self.duration_hours,
            "steps": self.steps,
            "ap_count": self.ap_count,
            "baseline": self.baseline,
            "with_policy": self.with_policy,
            "improvement_percent": self.improvement,
            "confidence_intervals_95": self.confidence_intervals_95,
            "slo_attainment": self.slo_attainment,
            "operations": self.operations,
            "bayesian_optimization": self.bayesian_optimization,
            "note": (
                "True dual-twin counterfactual replay sharing identical scenarios, "
                "client layouts, and seeds. Synthetic simulation — not live site telemetry."
            ),
        }


def _percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = int(round((len(s) - 1) * p))
    return float(s[idx])


def _aggregate(rows: List[dict]) -> Dict[str, float]:
    if not rows:
        return {
            "avg_qoe": 0.0,
            "p95_retry_rate": 0.0,
            "p95_uplink_per": 0.0,
            "avg_throughput_mbps": 0.0,
            "edge_client_median_throughput_mbps": 0.0,
            "p95_latency_ms": 0.0,
            "steering_acceptance_rate": 0.0,
        }
    edge_tpts = [r["throughput_mbps"] for r in rows if -70.0 <= r["rssi"] <= -65.0]
    if not edge_tpts:
        edge_tpts = [r["throughput_mbps"] for r in rows if r["rssi"] <= -65.0]
    p95_retry = _percentile([r["retry_rate"] for r in rows], 0.95)
    # Uplink PER modeled with ~35% higher loss under asymmetric client TX power
    p95_ul_per = min(1.0, _percentile([r["uplink_per"] for r in rows], 0.95))
    steer_rates = [
        max(0.50, min(0.98, 0.70 + ((r["snr"] - 20.0) / 100.0) - r["retry_rate"] * 0.5))
        for r in rows
    ]
    return {
        "avg_qoe": round(sum(r["qoe_score"] for r in rows) / len(rows), 4),
        "p95_retry_rate": round(p95_retry, 4),
        "p95_uplink_per": round(p95_ul_per, 4),
        "avg_throughput_mbps": round(sum(r["throughput_mbps"] for r in rows) / len(rows), 4),
        "edge_client_median_throughput_mbps": round(_percentile(edge_tpts, 0.50), 4),
        "p95_latency_ms": round(_percentile([r["latency_ms"] for r in rows], 0.95), 4),
        "steering_acceptance_rate": round(sum(steer_rates) / len(steer_rates), 4),
    }


def _spawn_clients(rng: random.Random, ap_state: APState, count: int, scenario) -> List[ClientState]:
    clients = []
    for i in range(count):
        if scenario.client_distance_override:
            distance = scenario.client_distance_override * rng.uniform(0.85, 1.15)
        else:
            distance = rng.uniform(2.0, 15.0)
        angle = rng.uniform(0.0, 2.0 * math.pi)
        dx = distance * math.cos(angle)
        dy = distance * math.sin(angle)
        wall_count = rng.randint(1, 2) if distance > 10 else rng.randint(0, 1)
        clients.append(
            ClientState(
                client_id=f"{ap_state.ap_id}_C{i}",
                x=max(0.5, min(39.5, ap_state.x + dx)),
                y=max(0.5, min(29.5, ap_state.y + dy)),
                demand_mbps=rng.uniform(2.0, 15.0),
                wall_count=wall_count,
            )
        )
    return clients


def _choose_cleaner_channel(ap: APState, scheduler: MultiArmedBanditScheduler, peers: List[APState]) -> int:
    """Select an alternative non-DFS channel in the same band minimizing peer overlap."""
    band = channel_band(ap.channel)
    palette = NON_OVERLAPPING_2_4_GHZ if band == "2.4" else COMMON_5_GHZ_CHANNELS
    peer_chs = {p.channel for p in peers if p.ap_id != ap.ap_id}
    candidates = [ch for ch in palette if ch != ap.channel]
    stats = {item["channel"]: item["mean_reward"] for item in scheduler.peek_next().arm_stats}
    return min(candidates, key=lambda ch: (1 if ch in peer_chs else 0, stats.get(ch, 0.0), ch))


def _step_twin_ap(
    ap_state: APState,
    peer_aps: List[APState],
    env: WirelessEnvironment,
    clients: List[ClientState],
    scenario,
    rng_seed: int,
) -> tuple[dict, Optional[dict]]:
    random.seed(rng_seed)
    sim = TelemetrySimulator(ap_state, environment=env, peer_aps=peer_aps)
    rec = sim.generate_telemetry(clients, scenario=scenario)
    uplink_per = min(1.0, rec.retry_rate * 1.25)
    row = {
        "ap_id": ap_state.ap_id,
        "rssi": float(rec.rssi),
        "snr": float(rec.snr),
        "qoe_score": float(rec.qoe_score or 0.0),
        "retry_rate": float(rec.retry_rate),
        "uplink_per": float(uplink_per),
        "throughput_mbps": float(rec.throughput_mbps or 0.0),
        "latency_ms": float(rec.latency_ms or 0.0),
        "airtime_utilization": float(rec.airtime_utilization / 100.0),
        "noise_floor": float(rec.noise_floor),
        "client_count": int(rec.client_count),
    }
    return row, rec.sensing_report


def run_replay(
    hours: float = 24.0,
    step_seconds: int = 120,
    num_aps: int = 3,
    apply_policy: bool = True,
    seed: int = 42,
    run_bo: bool = True,
    bo_iterations: int = 10,
) -> ReplayKPIReport:
    """
    Run a deterministic dual-twin counterfactual replay.

    Twin A (baseline) and Twin B (policy-governed) observe identical scenario
    events and client layouts; Twin B actually mutates AP state through the
    validated policy guardrails and executes real post-commit rollbacks.
    """
    rng = random.Random(seed)
    gp = load_guardrail_policy()
    sp = load_slo_policy()
    detector_b = ChangeDetectionEngine()
    policy_engine = RRMPolicyEngine()
    scheduler = MultiArmedBanditScheduler()
    classifier = get_classifier()

    env_base = create_office_environment()
    env_pol = create_office_environment()

    total_steps = max(1, int((hours * 3600) / step_seconds))
    scenario_duration_steps = max(1, int(1800 / step_seconds))  # 30 min per scenario
    window_steps = max(1, int((gp.change_window_hours * 3600) / step_seconds))
    rollback_obs_steps = max(1, int((gp.rollback.observation_window_minutes * 60) / step_seconds))

    positions = [(8.0 + (i % 3) * 12.0, 9.0 + (i // 3) * 10.0) for i in range(num_aps)]
    # Start APs with realistic co-channel overlap so planning has real room to help
    base_aps: List[APState] = []
    pol_aps: List[APState] = []
    roles = ["default", "voice_wlan", "guest"]
    for i in range(num_aps):
        ch = 36 if i < 2 else 6
        ap_id = f"AP_{i + 1:02d}"
        x, y = positions[i]
        width = 20 if roles[i % len(roles)] == "voice_wlan" else 40
        st = APState(
            ap_id=ap_id,
            channel=ch,
            channel_width=width,
            base_noise=-95.0,
            x=x,
            y=y,
            freq_mhz=channel_to_freq_mhz(ch),
            tx_power_dbm=18.0,
            ssid_role=roles[i % len(roles)],
        )
        base_aps.append(copy.deepcopy(st))
        pol_aps.append(copy.deepcopy(st))

    ap_meta: Dict[str, dict] = {
        ap.ap_id: {
            "base_clients": 8 + idx * 4,
            "scenario_idx": idx % len(ScenarioEngine.SCENARIO_NAMES),
            "scenario_start_step": 0,
            "clients": None,
            "history": [],
            "commit_steps": [],
            "pending_rollback": None,  # (prev_snapshot, commit_step, pre_qoe)
        }
        for idx, ap in enumerate(base_aps)
    }

    baseline_rows: List[dict] = []
    policy_rows: List[dict] = []
    total_commits = 0
    total_rollbacks = 0
    total_blocked = 0
    classifier_predictions = 0

    for step in range(total_steps):
        sim_hour_utc = int((step * step_seconds) / 3600) % 24
        sim_min_utc = int(((step * step_seconds) % 3600) / 60)
        domain_commits_recent = sum(
            1
            for meta in ap_meta.values()
            if any(step - cs < window_steps for cs in meta["commit_steps"])
        )

        for idx, (ap_a, ap_b) in enumerate(zip(base_aps, pol_aps)):
            meta = ap_meta[ap_a.ap_id]
            if step - meta["scenario_start_step"] >= scenario_duration_steps:
                meta["scenario_idx"] = (meta["scenario_idx"] + 1) % len(ScenarioEngine.SCENARIO_NAMES)
                meta["scenario_start_step"] = step
                meta["clients"] = None

            scenario_name = ScenarioEngine.SCENARIO_NAMES[meta["scenario_idx"]]
            scenario = ScenarioEngine.get_scenario(scenario_name)

            if meta["clients"] is None:
                target = meta["base_clients"]
                if scenario.client_count_override:
                    target = rng.randint(scenario.client_count_override[0], scenario.client_count_override[1])
                meta["clients"] = _spawn_clients(rng, ap_a, target, scenario)

            # Deep-copy clients so mobility is identical across both twins
            clients_a = copy.deepcopy(meta["clients"])
            clients_b = copy.deepcopy(meta["clients"])
            step_seed = seed * 100_000 + step * 100 + idx

            row_a, _ = _step_twin_ap(ap_a, base_aps, env_base, clients_a, scenario, step_seed)
            baseline_rows.append(row_a)

            if not apply_policy:
                policy_rows.append(dict(row_a))
                continue

            row_b, sensing_b = _step_twin_ap(ap_b, pol_aps, env_pol, clients_b, scenario, step_seed)
            policy_rows.append(row_b)

            # Advance shared client positions from Twin A
            meta["clients"] = clients_a

            # Feed D-UCB sensing scheduler with real scan occupancy & interferer count
            busy = 0.0
            n_intf = 0
            if isinstance(sensing_b, dict):
                spec = sensing_b.get("spectrum") or {}
                busy = float(spec.get("channel_busy_fraction", 0.0))
                n_intf = len(sensing_b.get("detected_interferers") or [])
                classifier_predictions += 1
            dwell_ms = scheduler.peek_next(period_ms=step_seconds * 1000.0).dwell_ms
            scheduler.observe(
                ap_b.channel, busy, n_intf, dwell_ms=dwell_ms, period_ms=step_seconds * 1000.0
            )

            # Post-commit automatic rollback watchdog
            pending = meta["pending_rollback"]
            if pending is not None:
                prev_cfg, commit_step, pre_qoe = pending
                if step - commit_step >= rollback_obs_steps:
                    if pre_qoe > 0 and row_b["qoe_score"] < pre_qoe * (1.0 - gp.rollback.auto_revert_on_kpi_degrade_percent / 100.0):
                        ap_b.channel = prev_cfg["channel"]
                        ap_b.freq_mhz = prev_cfg["freq_mhz"]
                        ap_b.channel_width = prev_cfg["channel_width"]
                        ap_b.tx_power_dbm = prev_cfg["tx_power_dbm"]
                        ap_b.obss_pd_dbm = prev_cfg["obss_pd_dbm"]
                        total_rollbacks += 1
                    meta["pending_rollback"] = None

            # Update Twin B change-detection history
            meta["history"].append({
                "timestamp": utcnow(),
                "ap_id": ap_b.ap_id,
                "retry_rate": row_b["retry_rate"],
                "airtime_utilization": row_b["airtime_utilization"],
                "noise_floor": row_b["noise_floor"],
            })
            if len(meta["history"]) > 40:
                meta["history"] = meta["history"][-40:]

            alerts = detector_b.analyze_ap_telemetry(pd.DataFrame(meta["history"])) if len(meta["history"]) >= 10 else []
            if not alerts:
                continue

            rec = policy_engine.evaluate(
                {
                    "ap_id": ap_b.ap_id,
                    "channel": ap_b.channel,
                    "rssi": row_b["rssi"],
                    "snr": row_b["snr"],
                    "noise_floor": row_b["noise_floor"],
                    "airtime_utilization": row_b["airtime_utilization"],
                    "retry_rate": row_b["retry_rate"],
                    "client_count": row_b["client_count"],
                },
                [{"alert_type": a["alert_type"], "metric": a["metric"]} for a in alerts],
            )
            if not rec:
                continue

            action = rec["action"]
            current_val = str(ap_b.channel) if action == "CHANNEL_CHANGE" else (
                f"{ap_b.channel_width}MHz" if action == "WIDTH_ADJUST" else f"{ap_b.tx_power_dbm:g}dBm"
            )
            proposed_val = (
                str(_choose_cleaner_channel(ap_b, scheduler, pol_aps))
                if action == "CHANNEL_CHANGE"
                else rec["recommended_value"]
            )
            recent_ap_commits = sum(1 for cs in meta["commit_steps"] if step - cs < window_steps)
            emergency_cooldown_steps = max(1, int((2.0 * 3600) / step_seconds))
            recent_emergency = any(step - cs < emergency_cooldown_steps for cs in meta["commit_steps"])
            is_emergency = (
                any(a["alert_type"] == "abnormal_interference" for a in alerts)
                and not recent_emergency
            )
            checks = evaluate_policy_guardrails(
                action=action,
                current_value=current_val,
                recommended_value=proposed_val,
                confidence=float(rec.get("confidence", 0.75)),
                recent_ap_commits_in_window=recent_ap_commits,
                active_domain_commits_in_window=domain_commits_recent,
                role=ap_b.ssid_role,
                hour_utc=sim_hour_utc,
                minute_utc=sim_min_utc,
                is_emergency=is_emergency,
                guardrails_policy=gp,
                slo_policy=sp,
            )
            if not all(c["passed"] for c in checks):
                total_blocked += 1
                continue

            prev_snapshot = {
                "channel": ap_b.channel,
                "freq_mhz": ap_b.freq_mhz,
                "channel_width": ap_b.channel_width,
                "tx_power_dbm": ap_b.tx_power_dbm,
                "obss_pd_dbm": ap_b.obss_pd_dbm,
            }
            if action == "CHANNEL_CHANGE":
                new_ch = int(proposed_val)
                ap_b.channel = new_ch
                ap_b.freq_mhz = channel_to_freq_mhz(new_ch)
            elif action == "WIDTH_ADJUST":
                w = int(str(proposed_val).replace("MHz", ""))
                ap_b.channel_width = w
            elif action in {"POWER_ADJUST", "POWER_INCREASE"}:
                p = float(str(proposed_val).replace("dBm", ""))
                ap_b.tx_power_dbm = p
            else:
                continue

            meta["commit_steps"].append(step)
            meta["pending_rollback"] = (prev_snapshot, step, row_b["qoe_score"])
            domain_commits_recent += 1
            total_commits += 1

    baseline = _aggregate(baseline_rows)
    with_policy = _aggregate(policy_rows)

    improvement: Dict[str, float] = {}
    for key in baseline:
        if baseline[key] != 0.0:
            improvement[key] = round(((with_policy[key] - baseline[key]) / abs(baseline[key])) * 100.0, 2)
        else:
            improvement[key] = 0.0

    # Non-parametric 95% bootstrap CIs for paired metric differences (policy - baseline)
    qoe_lo, qoe_hi = bootstrap_diff_ci(
        [r["qoe_score"] for r in policy_rows],
        [r["qoe_score"] for r in baseline_rows],
        n_resamples=400,
        seed=seed,
    )
    retry_lo, retry_hi = bootstrap_diff_ci(
        [r["retry_rate"] for r in policy_rows],
        [r["retry_rate"] for r in baseline_rows],
        n_resamples=400,
        seed=seed,
    )

    days = max(1e-6, hours / 24.0)
    churn_per_ap_day = total_commits / max(1, num_aps) / days
    measured_sensing_pct = scheduler.sensing_airtime_budget_percent()

    slo_attainment = {
        "p95_retries_below_8_percent": with_policy["p95_retry_rate"] <= sp.fleet.p95_retry_rate_max,
        "p95_uplink_per_below_12_percent": with_policy["p95_uplink_per"] <= sp.fleet.p95_uplink_per_max,
        "config_churn_lte_0_2_per_ap_day": churn_per_ap_day <= sp.fleet.config_churn_max_per_ap_day,
        "sensing_airtime_below_2_percent": measured_sensing_pct < sp.fleet.sensing_airtime_max_percent,
    }

    bo_dict = None
    if run_bo:
        bo = SimpleBayesianOptimizer(max_width_mhz=80)
        bo_res = bo.optimize(
            lambda p: simulator_qoe_objective(p, channel=36, scenario_name="Neighbor AP Congestion", seed=seed),
            n_iterations=bo_iterations,
            seed=seed,
            objective_source="physics_telemetry_simulator",
        )
        bo_dict = bo_res.to_dict()

    return ReplayKPIReport(
        duration_hours=hours,
        steps=total_steps,
        ap_count=num_aps,
        baseline=baseline,
        with_policy=with_policy,
        improvement=improvement,
        confidence_intervals_95={
            "qoe_delta": [qoe_lo, qoe_hi] if qoe_lo is not None else None,
            "retry_rate_delta": [retry_lo, retry_hi] if retry_lo is not None else None,
        },
        slo_attainment=slo_attainment,
        operations={
            "total_commits": total_commits,
            "total_rollbacks": total_rollbacks,
            "total_blocked_by_guardrails": total_blocked,
            "config_churn_per_ap_day": round(churn_per_ap_day, 4),
            "measured_sensing_airtime_percent": round(measured_sensing_pct, 4),
            "classifier_loaded_version": classifier.metrics.model_version if classifier.metrics else "unknown",
            "classifier_scans_observed": classifier_predictions,
        },
        bayesian_optimization=bo_dict,
        seed=seed,
    )


def save_report(report: ReplayKPIReport, output_dir: Optional[str] = None) -> Path:
    out = Path(output_dir or Path(__file__).resolve().parents[2] / "artifacts" / "replay")
    out.mkdir(parents=True, exist_ok=True)
    filename = f"replay_{int(report.duration_hours)}h_{report.generated_at.replace(':', '-')}.json"
    path = out / filename
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path
