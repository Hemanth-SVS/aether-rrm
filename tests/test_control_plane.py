"""Exercise the actual simulator, planner, stream boundary and persistent worker."""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from src import jobs
from src.analytics import interference_classifier as ml
from src.analytics import policy_loader, replay_harness
from src.analytics.controller_adapter import SimulatedControllerAdapter
from src.analytics.policy_engine import RRMPolicyEngine
from src.api import main, routes
from src.database.connection import SessionLocal, init_db
from src.database.models import ABExperimentRecord, PlannerAudit, ReplayJob
from src.security import create_access_token
from src.simulator.generator import BackgroundSimulator

V = "/api/v1"


@pytest.fixture
def live(monkeypatch):
    init_db()
    with SessionLocal() as db:
        for model in (PlannerAudit, ABExperimentRecord, ReplayJob):
            db.query(model).delete()
        db.commit()
    sim = BackgroundSimulator()
    sim.step()
    monkeypatch.setattr(main, "app_simulator", sim)
    with TestClient(main.app) as client:
        yield client, sim, sim.get_ap_ids()[0]


def test_reconcile_restart():
    init_db()
    states = ["queued", "running", "failed", "completed"]
    with SessionLocal() as db:
        db.query(ReplayJob).delete()
        for state in states:
            db.add(
                ReplayJob(
                    job_id=state, job_type="replay", status=state, result={"a": 1} if state == "completed" else None
                )
            )
        db.commit()
    with TestClient(main.app):
        for state in states[:2]:
            row = jobs.get_job(state)
            assert row["status"] == "failed" and row["finished_at"]
            assert row["error"] == "Interrupted by server restart"
        assert jobs.get_job("failed")["error"] is None
        assert jobs.get_job("completed")["result"] == {"a": 1}
        assert jobs.reconcile_stale_jobs() == 0


@pytest.mark.parametrize("fail", [True, False])
def test_job_lifecycle(live, monkeypatch, fail, tmp_path):
    client, _, _ = live
    start, release = Event(), Event()
    original = replay_harness.run_replay

    def slow(**kw):
        start.set()
        assert release.wait(10)
        if fail:
            raise RuntimeError("replay interrupted")
        return original(**kw, run_bo=False)

    save = replay_harness.save_report
    monkeypatch.setattr(replay_harness, "run_replay", slow)
    monkeypatch.setattr(replay_harness, "save_report", lambda r: save(r, str(tmp_path)))
    response = client.post(V + "/replay/run", json={"async_job": True, "hours": 0.25, "num_aps": 1})
    assert response.status_code == 202 and response.json()["status"] == "queued"
    path = V + "/jobs/" + response.json()["job_id"]
    try:
        assert start.wait(10)
        assert client.get(path).json()["status"] == "running"
        assert client.get(V + "/jobs").json()[0]["job_id"] == response.json()["job_id"]
    finally:
        release.set()
    for _ in range(200):
        row = client.get(path).json()
        if row["finished_at"]:
            break
        time.sleep(0.05)
    assert row["finished_at"]
    if fail:
        assert row["status"] == "failed" and row["error"] == "replay interrupted"
    else:
        assert row["status"] == "completed" and row["result"]["summary"]["steps"] > 0
    assert client.get(V + "/jobs/missing").status_code == 404


@pytest.mark.parametrize(
    "action,value,field,expected",
    [
        ("WIDTH_ADJUST", "20MHz", "channel_width", 20),
        ("POWER_ADJUST", "13dBm", "tx_power_dbm", 13),
        ("OBSS_PD_ADJUST", "-72dBm", "obss_pd_dbm", -72),
        ("LOAD_BALANCE", "steer", "channel", 36),
    ],
)
def test_adapter(action, value, field, expected):
    sim = BackgroundSimulator()
    controller = SimulatedControllerAdapter(sim)
    ap = sim.get_ap_ids()[0]
    before, after = controller.apply_action(ap, action, value)
    assert getattr(after, field) == expected
    assert controller.restore_config(ap, before)
    assert controller.get_config(ap) == before
    if action != "LOAD_BALANCE":
        with pytest.raises(ValueError):
            controller.apply_action(ap, action, "invalid")
    with pytest.raises(ValueError):
        controller.apply_action(ap, "unknown", "1")
    assert not controller.restore_config("missing", before)


@pytest.mark.parametrize(
    "patch,action",
    [
        ({}, None),
        ({"noise_floor": -70}, "CHANNEL_CHANGE"),
        ({"retry_rate": 0.2, "airtime_utilization": 0.8, "channel": 6}, "CHANNEL_CHANGE"),
        ({"retry_rate": 0.11, "airtime_utilization": 0.8}, "WIDTH_ADJUST"),
        ({"client_count": 3, "airtime_utilization": 0.1}, "WIDTH_ADJUST"),
        ({"rssi": -78}, "POWER_ADJUST"),
        ({"client_count": 22, "rssi": -50}, "POWER_ADJUST"),
    ],
)
def test_policy_candidates(patch, action):
    data = dict(
        ap_id="test",
        channel=36,
        client_count=10,
        rssi=-62,
        snr=31,
        airtime_utilization=0.5,
        retry_rate=0.01,
        noise_floor=-95,
    )
    rec = RRMPolicyEngine().evaluate(data | patch, [])
    assert (rec and rec["action"]) == action


def test_secret_required(monkeypatch):
    monkeypatch.setenv("RRM_ENV", "production")
    monkeypatch.delenv("RRM_JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="RRM_JWT_SECRET"), TestClient(main.app):
        pass


def test_stream_auth_and_cleanup(live, monkeypatch):
    client, sim, _ = live

    async def events():
        class Request:
            async def is_disconnected(self):
                return False

        response = await routes.sse_stream(Request())
        it = response.body_iterator
        try:
            assert "connected" in await anext(it)
            sim._publish("rollback", {"ap_id": "test"})
            assert "rollback" in await anext(it)
            assert "keepalive" in await anext(it)
        finally:
            await it.aclose()
        assert not sim._subscribers

    asyncio.run(events())
    monkeypatch.setattr(main, "app_simulator", None)
    assert client.get(V + "/stream").status_code == 503
    assert client.post(V + "/auth/dev-token", json={}).status_code == 200
    monkeypatch.setenv("RRM_ENV", "production")
    monkeypatch.setenv("RRM_JWT_SECRET", "x" * 40)
    monkeypatch.setenv("RRM_VIEWER_API_KEY", "temporary-test")
    assert client.post(V + "/auth/dev-token", json={}).status_code == 404
    token = create_access_token("test")
    for path in ["/stream", V + "/stream"]:
        for headers in [{}, {"Authorization": "Bearer broken"}, {"X-API-Key": "wrong"}]:
            assert client.get(path, headers=headers).status_code == 401
        for headers in [{"Authorization": "Bearer " + token}, {"X-API-Key": "temporary-test"}]:
            assert client.get(path, headers=headers).status_code == 503


def test_predict_and_read_only(live, monkeypatch):
    client, sim, ap = live
    row = client.get(V + "/telemetry", params={"ap_id": ap, "limit": 1}).json()[0]
    snapshot = row["spectrum_snapshot"]
    sweep = snapshot["classifier_sweep"]
    body = {k: sweep[k] for k in ("channel", "bandwidth_mhz", "noise_floor_dbm", "bins")}
    assert client.post(V + "/classifier/predict", json=body).json() == snapshot["ml_classification"]
    for bins in [[], [0] * 4097, ["bad"] * 4, [-300] * 4]:
        assert client.post(V + "/classifier/predict", json=body | {"bins": bins}).status_code == 422
    before = sim.sensing_scheduler.peek_next()
    monkeypatch.setattr(ml.SensingRadio, "perform_fft_sweep", lambda *a, **k: pytest.fail("GET generated FFT"))
    for _ in range(2):
        assert client.get(V + "/sensing/schedule").status_code == 200
        assert len(client.get(V + "/classifier/metrics").json()["stress_test_summary"]) == 9
    assert before == sim.sensing_scheduler.peek_next()


def test_routes_and_policy_roundtrip(live, monkeypatch, tmp_path):
    client, _, ap = live
    for path in [
        "alerts",
        "simulator/loops",
        "scenario/history",
        "planner/global",
        "experiments/ab",
        "policies",
        "policies/merged/guardrails",
        "policies/default_slo",
        "client_view",
    ]:
        assert client.get(V + "/" + path).status_code == 200
    assert client.get(V + "/policies/missing").status_code == 404
    assert (
        client.post(V + "/scenario/set", params={"ap_id": ap, "scenario_name": "Neighbor AP Congestion"}).status_code
        == 200
    )
    assert client.post(V + "/simulator/trigger").status_code == 200
    assert client.post(V + "/sensing/observe", json={"channel": 36, "busy_fraction": 0.2}).status_code == 200
    assert len(client.post(V + "/optimizer/bo", json={"iterations": 4}).json()["history"]) >= 4
    monkeypatch.setattr(policy_loader, "POLICY_DIR", tmp_path)
    assert (
        client.put(V + "/policies/default_slo", json={"content": {"fleet": {"p95_retry_rate_max": 2}}}).status_code
        == 422
    )
    result = client.put(V + "/policies/default_slo", json={"content": {"fleet": {"p95_retry_rate_max": 0.09}}})
    assert result.json()["content"]["fleet"]["p95_retry_rate_max"] == 0.09
    policy_loader.clear_policy_cache()


def test_concurrent_rollback(live):
    client, _, ap = live
    client.post(V + "/experiments/ab/toggle?enabled=false")
    body = dict(ap_id=ap, action="CHANNEL_CHANGE", recommended_value="149", is_emergency=True, dry_run=False)
    assert client.post(V + "/planner/commit", json=body | {"expected_current": "44"}).status_code == 409
    row = client.post(V + "/planner/commit", json=body).json()
    assert row["status"] == "committed"

    def rollback(_):
        return client.post(V + "/planner/rollback", json={"rollback_token": row["rollback_token"]}).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(rollback, range(2))) == [200, 409]
    assert client.get(V + "/planner/audit").json()["chain_valid"]


def test_audit_failure_restores_radio(live, monkeypatch):
    client, sim, ap = live
    before = sim.get_ap_config(ap)
    client.post(V + "/experiments/ab/toggle?enabled=false")

    def fail_append(*args, **kwargs):
        raise RuntimeError("audit storage offline")

    monkeypatch.setattr(routes, "_append_audit_entry", fail_append)
    with pytest.raises(RuntimeError, match="audit storage offline"):
        client.post(
            V + "/planner/commit",
            json={
                "ap_id": ap,
                "action": "CHANNEL_CHANGE",
                "recommended_value": "149",
                "dry_run": False,
                "is_emergency": True,
            },
        )
    assert sim.get_ap_config(ap) == before
    assert client.get(V + "/planner/audit").json()["entries"] == []


def test_holdout_recheck_and_stale_restore(live):
    client, sim, ap = live
    client.post(V + "/experiments/ab/toggle?enabled=true&treatment_fraction=0")
    body = dict(ap_id=ap, action="CHANNEL_CHANGE", recommended_value="149", is_emergency=True, dry_run=False)
    blocked = client.post(V + "/planner/commit", json=body).json()
    assert blocked["status"] == "blocked" and not blocked["guardrails"][-1]["passed"]
    client.post(V + "/experiments/ab/toggle?enabled=false")
    commit = client.post(V + "/planner/commit", json=body).json()
    SimulatedControllerAdapter(sim).apply_action(ap, "CHANNEL_CHANGE", "44")
    assert client.post(V + "/planner/rollback", json={"rollback_token": commit["rollback_token"]}).status_code == 409
    assert sim.get_ap_config(ap).channel == 44
    assert client.get(V + "/planner/audit").json()["chain_valid"]
