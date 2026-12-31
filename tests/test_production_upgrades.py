"""Regression tests verifying every production-grade RRM-Plus upgrade."""

from __future__ import annotations

import datetime
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.analytics.ab_experiment import bootstrap_diff_ci, welch_t_test
from src.analytics.audit_chain import verify_audit_chain
from src.analytics.bayesian_optimizer import SimpleBayesianOptimizer, default_qoe_objective
from src.analytics.graph_planner import InterferenceGraphPlanner
from src.analytics.interference_classifier import get_cached_classifier_metrics, get_classifier
from src.analytics.policy_loader import (
    evaluate_policy_guardrails,
    load_guardrail_policy,
    load_policy,
    load_privacy_policy,
)
from src.analytics.replay_harness import run_replay
from src.analytics.sensing_scheduler import MultiArmedBanditScheduler
from src.api import main as api_main
from src.database.connection import SessionLocal, init_db
from src.database.models import Alert, PlannerAudit, Recommendation, ScenarioEvent, Telemetry
from src.realistic_simulator.constants import channel_overlap_fraction, channel_to_freq_mhz
from src.security import create_access_token, mutation_rate_limiter
from src.simulator.generator import BackgroundSimulator
from src.time_utils import utcnow


@pytest.fixture()
def client_and_sim():
    """Fresh DB + attached BackgroundSimulator for closed-loop API tests."""
    init_db()
    mutation_rate_limiter.reset()
    db = SessionLocal()
    for model in (PlannerAudit, Recommendation, Alert, ScenarioEvent, Telemetry):
        db.query(model).delete()
    db.commit()
    db.close()

    sim = BackgroundSimulator()
    sim.step()
    api_main.app_simulator = sim
    with TestClient(api_main.app) as client:
        yield client, sim
    api_main.app_simulator = None


def test_channel_to_freq_disambiguates_2g_and_6g():
    assert channel_to_freq_mhz(1) == 2412.0
    assert channel_to_freq_mhz(6) == 2437.0
    assert channel_to_freq_mhz(36) == 5180.0
    assert channel_to_freq_mhz(1, band="6") == 5955.0
    # Ch 36 @ 40 MHz = [5160, 5200], Ch 40 @ 20 MHz = [5190, 5210] -> 10 MHz / min(40, 20) = 0.5
    assert channel_overlap_fraction(36, 40, 40, 20) == 0.5
    assert channel_overlap_fraction(36, 20, 149, 20) == 0.0


def test_yaml_lists_preserved_and_path_traversal_blocked():
    priv = load_privacy_policy()
    assert priv.telemetry_fields_excluded == ["raw_mac", "hostname", "user_identity"]
    gp = load_guardrail_policy()
    assert 52 in gp.regulatory.dfs_5g_channels
    with pytest.raises(FileNotFoundError):
        load_policy("../../secret")


def test_policy_guardrails_enforce_signed_power_role_peak_and_blast_radius():
    # Signed negative power must fail EIRP bounds (never stripped to +5!)
    neg_checks = {
        g["name"]: g["passed"]
        for g in evaluate_policy_guardrails(
            action="POWER_ADJUST",
            current_value="14dBm",
            recommended_value="-5dBm",
            confidence=0.95,
            recent_ap_commits_in_window=0,
            active_domain_commits_in_window=0,
        )
    }
    assert neg_checks["eirp_limit"] is False

    # Hysteresis blocks 1 dB tiny power tweak
    hyst_checks = {
        g["name"]: g["passed"]
        for g in evaluate_policy_guardrails(
            action="POWER_ADJUST",
            current_value="14dBm",
            recommended_value="15dBm",
            confidence=0.95,
            recent_ap_commits_in_window=0,
            active_domain_commits_in_window=0,
        )
    }
    assert hyst_checks["hysteresis_power_delta"] is False

    # Peak-hour blocked unless emergency
    peak_checks = {
        g["name"]: g["passed"]
        for g in evaluate_policy_guardrails(
            action="CHANNEL_CHANGE",
            current_value="36",
            recommended_value="44",
            confidence=0.95,
            recent_ap_commits_in_window=0,
            active_domain_commits_in_window=0,
            hour_utc=11,
            is_emergency=False,
        )
    }
    assert peak_checks["time_window"] is False

    # exam_hall blocks changes; voice_wlan caps width at 20 MHz
    exam_checks = {
        g["name"]: g["passed"]
        for g in evaluate_policy_guardrails(
            action="CHANNEL_CHANGE",
            current_value="36",
            recommended_value="44",
            confidence=0.95,
            recent_ap_commits_in_window=0,
            active_domain_commits_in_window=0,
            role="exam_hall",
        )
    }
    assert exam_checks["role_slo_policy"] is False

    voice_checks = {
        g["name"]: g["passed"]
        for g in evaluate_policy_guardrails(
            action="WIDTH_ADJUST",
            current_value="20MHz",
            recommended_value="40MHz",
            confidence=0.95,
            recent_ap_commits_in_window=0,
            active_domain_commits_in_window=0,
            role="voice_wlan",
        )
    }
    assert voice_checks["role_slo_policy"] is False

    # Blast radius blocks when domain already hit max APs
    blast_checks = {
        g["name"]: g["passed"]
        for g in evaluate_policy_guardrails(
            action="CHANNEL_CHANGE",
            current_value="36",
            recommended_value="44",
            confidence=0.95,
            recent_ap_commits_in_window=0,
            active_domain_commits_in_window=3,
        )
    }
    assert blast_checks["blast_radius"] is False

    # DFS channel blocked without CAC
    dfs_checks = {
        g["name"]: g["passed"]
        for g in evaluate_policy_guardrails(
            action="CHANNEL_CHANGE",
            current_value="36",
            recommended_value="52",
            confidence=0.95,
            recent_ap_commits_in_window=0,
            active_domain_commits_in_window=0,
        )
    }
    assert dfs_checks["regulatory_channel"] is False


def test_classifier_held_out_macro_f1_and_cached_latency():
    get_classifier()
    t0 = time.perf_counter()
    metrics = get_cached_classifier_metrics()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert metrics.multi_label_mode is True
    assert metrics.macro_f1 >= 0.84
    assert metrics.micro_f1 >= 0.86
    assert metrics.hamming_accuracy >= 0.92
    assert metrics.clean_fpr <= 0.05
    assert metrics.ece <= 0.08
    assert metrics.memory_bytes < 64_000
    assert elapsed_ms < 50.0
    assert len(metrics.stress_test_summary) >= 9
    by_name = {s["scenario"]: s for s in metrics.stress_test_summary}
    assert by_name["Clean channel (no interferer)"]["passed"] is True
    assert by_name["Microwave in 40MHz sweep"]["passed"] is True
    assert by_name["Microwave in 80MHz sweep"]["passed"] is True
    assert by_name["Simultaneous Wi-Fi + BLE"]["passed"] is True
    assert by_name["Simultaneous Wi-Fi + Microwave"]["passed"] is True
    assert by_name["Off-center wider Zigbee (5MHz)"]["passed"] is True
    assert by_name["Extreme OOD feature spike"]["passed"] is True


def test_sensing_scheduler_ducb_dfs_and_readonly_get(client_and_sim):
    client, _sim = client_and_sim
    s1 = client.get("/api/v1/sensing/schedule").json()
    s2 = client.get("/api/v1/sensing/schedule").json()
    assert s1["arm_stats"] == s2["arm_stats"]  # GET must not mutate pulls!
    assert s1["sensing_airtime_budget_percent"] < 2.0

    # DFS channel gets priority until CAC completes
    sched = MultiArmedBanditScheduler(channels=[36, 52])
    first = sched.peek_next()
    assert first.selected_channel == 52
    assert first.reason == "dfs_prescan_priority"
    sched.observe(52, 0.1, 0, dwell_ms=100, period_ms=15_000.0, dfs_cac_completed=True)
    assert sched.sensing_airtime_budget_percent() < 2.0


def test_bo_cholesky_stability_and_width_constraint():
    bo = SimpleBayesianOptimizer(max_width_mhz=20)
    res = bo.optimize(default_qoe_objective, n_iterations=10, seed=3)
    assert res.best_parameters.channel_width_mhz == 20
    # Feed duplicate point to ensure adaptive jitter Cholesky handles singularity
    bo.observe(res.best_parameters, res.best_objective)
    nxt, _ei = bo.suggest(seed=9)
    assert nxt.channel_width_mhz == 20


def test_graph_planner_reports_real_conflict_counts():
    rows = [
        {"ap_id": "AP1", "channel": 36, "channel_width": 40, "tx_power": 20.0, "x": 5.0, "y": 5.0},
        {"ap_id": "AP2", "channel": 36, "channel_width": 40, "tx_power": 20.0, "x": 12.0, "y": 5.0},
        {"ap_id": "AP3", "channel": 40, "channel_width": 40, "tx_power": 20.0, "x": 9.0, "y": 11.0},
    ]
    plan = InterferenceGraphPlanner.propose_from_telemetry(rows)
    assert plan.conflicts_before >= 2
    assert plan.conflicts_after < plan.conflicts_before
    assert plan.conflicts_resolved == plan.conflicts_before - plan.conflicts_after


def test_closed_loop_commit_rollback_guards_and_hash_chain(client_and_sim):
    client, sim = client_and_sim
    ap_id = sim.get_ap_ids()[0]
    before = sim.get_ap_config(ap_id)
    assert before is not None

    # Disable A/B gate so test AP is deterministically writable
    r_ab = client.post("/api/v1/experiments/ab/toggle?enabled=false&treatment_fraction=1.0")
    assert r_ab.status_code == 200

    # Dry run first
    dry = client.post(
        "/api/v1/planner/commit",
        json={
            "ap_id": ap_id,
            "action": "CHANNEL_CHANGE",
            "recommended_value": "149",
            "operator": "pytest",
            "dry_run": True,
            "is_emergency": True,
        },
    ).json()
    assert dry["status"] == "dry_run_passed"
    assert sim.get_ap_config(ap_id).channel == before.channel

    # Rolling back a dry-run must return 409 Conflict
    r_dry_rb = client.post("/api/v1/planner/rollback", json={"rollback_token": dry["rollback_token"]})
    assert r_dry_rb.status_code == 409

    # Real commit mutates running digital twin AP state
    commit = client.post(
        "/api/v1/planner/commit",
        json={
            "ap_id": ap_id,
            "action": "CHANNEL_CHANGE",
            "recommended_value": "149",
            "operator": "pytest",
            "dry_run": False,
            "is_emergency": True,
        },
    ).json()
    assert commit["status"] == "committed"
    assert sim.get_ap_config(ap_id).channel == 149

    # Unknown rollback token -> 404
    assert client.post("/api/v1/planner/rollback", json={"rollback_token": "rb-missing"}).status_code == 404

    # Real rollback restores prior channel
    rb = client.post("/api/v1/planner/rollback", json={"rollback_token": commit["rollback_token"]})
    assert rb.status_code == 200
    assert sim.get_ap_config(ap_id).channel == before.channel

    # Double rollback -> 409
    assert client.post("/api/v1/planner/rollback", json={"rollback_token": commit["rollback_token"]}).status_code == 409

    # Verify tamper-evident SHA-256 chain
    audit_res = client.get("/api/v1/planner/audit").json()
    assert audit_res["chain_valid"] is True

    # Simulate DB tampering and confirm verifier catches it
    db = SessionLocal()
    entries = db.query(PlannerAudit).order_by(PlannerAudit.id.asc()).all()
    entries[0].operator = "attacker"
    ok, broken_id, _ = verify_audit_chain(entries)
    assert ok is False
    assert broken_id == entries[0].id
    db.rollback()
    db.close()


def test_auto_rollback_watchdog_reverts_degraded_qoe(client_and_sim):
    _client, sim = client_and_sim
    ap_id = sim.get_ap_ids()[0]
    prev_cfg = sim.get_ap_config(ap_id)
    now = utcnow()
    db = SessionLocal()
    db.add(Telemetry(
        timestamp=now - datetime.timedelta(seconds=30), ap_id=ap_id, channel=prev_cfg.channel,
        rssi=-60, snr=30, noise_floor=-95, airtime_utilization=0.2, retry_rate=0.02,
        client_count=5, qoe_score=90.0,
    ))
    commit_ts = now - datetime.timedelta(seconds=20)
    db.add(PlannerAudit(
        timestamp=commit_ts, ap_id=ap_id, rf_domain="floor-1", action="CHANNEL_CHANGE",
        current_value=str(prev_cfg.channel), recommended_value="149", status="committed",
        rollback_token="rb-watch-test", operator="pytest",
        prev_snapshot=prev_cfg.to_dict(),
        new_snapshot={**prev_cfg.to_dict(), "channel": 149, "freq_mhz": 5745.0},
    ))
    sim.apply_ap_config(ap_id, channel=149)
    for k in range(3):
        db.add(Telemetry(
            timestamp=commit_ts + datetime.timedelta(seconds=k + 1), ap_id=ap_id, channel=149,
            rssi=-75, snr=10, noise_floor=-80, airtime_utilization=0.8, retry_rate=0.4,
            client_count=5, qoe_score=40.0,
        ))
    db.commit()
    sim._run_auto_rollback_watchdog(db, now)
    assert sim.get_ap_config(ap_id).channel == prev_cfg.channel
    db.close()


def test_rbac_blocks_unauthenticated_and_viewer_mutations_in_prod(client_and_sim, monkeypatch):
    client, sim = client_and_sim
    ap_id = sim.get_ap_ids()[0]
    monkeypatch.setenv("RRM_ENV", "production")
    monkeypatch.setenv("RRM_JWT_SECRET", "test-prod-secret-key-with-sufficient-length-32")

    assert client.get("/api/v1/telemetry").status_code == 401
    viewer_tok = create_access_token("u1", role="viewer")
    assert client.get("/api/v1/telemetry", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 200
    assert client.post(
        "/api/v1/planner/commit",
        headers={"Authorization": f"Bearer {viewer_tok}"},
        json={"ap_id": ap_id, "action": "NONE", "recommended_value": "none", "dry_run": True},
    ).status_code == 403


def test_scenario_validation_health_and_prometheus(client_and_sim):
    client, sim = client_and_sim
    ap_id = sim.get_ap_ids()[0]
    assert client.post("/api/v1/scenario/set", params={"ap_id": "NO_SUCH_AP", "scenario_name": "Normal Office"}).status_code == 404
    assert client.post("/api/v1/scenario/set", params={"ap_id": ap_id, "scenario_name": "Fake Storm"}).status_code == 400
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    ops = client.get("/ops/metrics")
    assert ops.status_code == 200
    assert "rrm_http_requests_total" in ops.text

    # ScenarioEvent.__repr__ must not crash
    ev = ScenarioEvent(ap_id=ap_id, scenario_name="Normal Office", start_time=utcnow())
    assert ap_id in repr(ev)


def test_dual_twin_replay_is_deterministic_and_real():
    r1 = run_replay(hours=1.0, step_seconds=300, num_aps=2, apply_policy=True, seed=7, run_bo=False)
    r2 = run_replay(hours=1.0, step_seconds=300, num_aps=2, apply_policy=True, seed=7, run_bo=False)
    assert r1.baseline == r2.baseline
    assert r1.with_policy == r2.with_policy
    assert r1.operations["measured_sensing_airtime_percent"] < 2.0


def test_ab_statistics_helpers():
    t_vals = [82.0, 84.0, 85.0, 83.0, 86.0, 84.5]
    c_vals = [70.0, 72.0, 71.0, 69.5, 73.0, 71.5]
    lo, hi = bootstrap_diff_ci(t_vals, c_vals, n_resamples=300, seed=1)
    assert lo is not None and hi is not None and lo > 0
    stats = welch_t_test(t_vals, c_vals)
    assert stats["p_value"] is not None and stats["significant_at_05"] is True


def test_frontend_api_js_matches_fastapi_openapi():
    """Verify HTTP method + path pairs in frontend api.ts exist in FastAPI OpenAPI."""
    api_js = Path(__file__).resolve().parents[1] / "frontend" / "src" / "services" / "api.ts"
    text = api_js.read_text(encoding="utf-8")
    calls = re.findall(r"apiClient\.(get|post|put|delete)\(\s*['\"`]([^'\"`$]+)", text)
    assert len(calls) >= 15

    openapi_paths = api_main.app.openapi()["paths"]
    for method, raw_path in calls:
        full_path = f"/api/v1{raw_path}"
        if full_path.endswith("/"):
            # Template-literal path like `/jobs/${jobId}` matches `/api/v1/jobs/{job_id}`
            matched = [p for p in openapi_paths if p.startswith(full_path) and "{" in p[len(full_path):]]
            assert matched, f"Missing backend route prefix for frontend call: {method.upper()} {full_path}"
            assert any(method in openapi_paths[p] for p in matched)
            continue
        assert full_path in openapi_paths, f"Missing backend route for frontend call: {method.upper()} {full_path}"
        assert method in openapi_paths[full_path], (
            f"HTTP method mismatch for {full_path}: frontend uses {method.upper()}, "
            f"backend allows {list(openapi_paths[full_path].keys())}"
        )


def test_concurrent_simulator_and_api_reads(client_and_sim):
    client, sim = client_and_sim
    errors = []

    def reader():
        for _ in range(5):
            try:
                r = client.get("/api/v1/ap-status")
                if r.status_code != 200:
                    errors.append(f"status={r.status_code}")
            except Exception as exc:
                errors.append(str(exc))

    def writer():
        for _ in range(3):
            try:
                sim.step()
            except Exception as exc:
                errors.append(str(exc))

    threads = [threading.Thread(target=reader), threading.Thread(target=reader), threading.Thread(target=writer)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
