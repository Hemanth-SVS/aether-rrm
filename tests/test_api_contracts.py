import datetime
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.api.routes import commit_plan, get_client_view, get_metrics, get_sensing, propose_plan
from src.api.schemas import PlannerCommitRequest
from src.database.connection import SessionLocal, init_db
from src.database.models import Alert, PlannerAudit, Recommendation, ScenarioEvent, Telemetry
from src.time_utils import utcnow


class TestProblemStatementAPIContracts(unittest.TestCase):
    """Checks the PDF-named API contracts against simulator-backed data."""

    @classmethod
    def setUpClass(cls):
        init_db()

    def setUp(self):
        self.db = SessionLocal()
        for model in (PlannerAudit, Recommendation, Alert, ScenarioEvent, Telemetry):
            self.db.query(model).delete()
        self.db.commit()

        now = utcnow()
        sensing_report = {
            "spectrum": {
                "channel": 36,
                "center_freq_mhz": 5180.0,
                "bandwidth_mhz": 40,
                "noise_floor_dbm": -93.0,
                "channel_busy_fraction": 0.31,
            },
            "detected_interferers": [
                {
                    "classification": "microwave",
                    "center_freq_mhz": 5180.0,
                    "bandwidth_mhz": 18.0,
                    "power_dbm": -66.0,
                    "duty_cycle": 0.42,
                    "confidence": 0.88,
                }
            ],
            "channel_quality_score": 58.5,
        }

        self.db.add_all(
            [
                Telemetry(
                    timestamp=now,
                    ap_id="AP_CONTRACT_01",
                    channel=36,
                    rssi=-72.0,
                    snr=18.0,
                    noise_floor=-84.0,
                    airtime_utilization=0.72,
                    retry_rate=0.11,
                    client_count=18,
                    qoe_score=71.0,
                    qoe_category="Fair",
                    interference_type="MICROWAVE",
                    scenario_name="Microwave Burst",
                    spectrum_snapshot=json.dumps(sensing_report),
                    sinr_db=16.5,
                    mcs_index=5,
                    latency_ms=37.0,
                    throughput_mbps=82.0,
                ),
                Telemetry(
                    timestamp=now,
                    ap_id="AP_CONTRACT_02",
                    channel=149,
                    rssi=-58.0,
                    snr=31.0,
                    noise_floor=-94.0,
                    airtime_utilization=0.21,
                    retry_rate=0.02,
                    client_count=7,
                    qoe_score=92.0,
                    qoe_category="Excellent",
                    interference_type="None",
                    scenario_name="Normal Office",
                    sinr_db=29.5,
                    mcs_index=9,
                    latency_ms=14.0,
                    throughput_mbps=140.0,
                ),
                Recommendation(
                    timestamp=now,
                    ap_id="AP_CONTRACT_01",
                    action="CHANNEL_CHANGE",
                    current_value="36",
                    recommended_value="149",
                    confidence=0.92,
                    root_cause="Microwave Interference",
                    reason="High non-Wi-Fi noise and retry rate; move to a cleaner non-DFS channel.",
                    expected_qoe_gain=12.0,
                    expected_retry_reduction=8.0,
                ),
            ]
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_sensing_endpoint_returns_interferer_details(self):
        records = get_sensing(ap_id="AP_CONTRACT_01", limit=5, db=self.db)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].source, "simulated_additional_radio")
        self.assertEqual(records[0].detected_interferers[0]["classification"], "microwave")
        self.assertLess(records[0].sensing_airtime_cost_percent, 2.0)

    def test_client_view_endpoint_returns_neighbor_and_passive_inference(self):
        records = get_client_view(ap_id="AP_CONTRACT_01", db=self.db)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].client_count, 18)
        self.assertEqual(records[0].neighbor_rankings[0]["ap_id"], "AP_CONTRACT_02")
        self.assertIn("bss_tm_acceptance_rate", records[0].steering)
        self.assertFalse(records[0].privacy["pii"])

    def test_planner_propose_and_commit_dry_run(self):
        proposals = propose_plan(ap_id="AP_CONTRACT_01", limit=5, db=self.db)

        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0].action, "CHANNEL_CHANGE")
        self.assertEqual(proposals[0].status, "ready")

        result = commit_plan(
            PlannerCommitRequest(proposal_id=proposals[0].proposal_id, operator="unit-test", dry_run=True),
            db=self.db,
        )

        self.assertEqual(result.status, "dry_run_passed")
        self.assertTrue(result.rollback_token.startswith("rb-"))
        self.assertEqual(result.applied_action["recommended_value"], "149")

    def test_metrics_endpoint_returns_fleet_kpis(self):
        metrics = get_metrics(limit=50, db=self.db)

        self.assertEqual(metrics.sample_count, 2)
        self.assertEqual(metrics.ap_count, 2)
        self.assertIn("p95_retry_rate", metrics.fleet)
        self.assertIn("sensing_airtime_below_2_percent", metrics.slo_attainment)


if __name__ == "__main__":
    unittest.main()
