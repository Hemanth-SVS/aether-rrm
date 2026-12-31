"""Tests for new analytics modules (MAB, classifier, BO, graph planner, A/B, replay)."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.analytics.ab_experiment import ABExperimentManager
from src.analytics.bayesian_optimizer import SimpleBayesianOptimizer, default_qoe_objective
from src.analytics.graph_planner import InterferenceGraphPlanner
from src.analytics.interference_classifier import (
    LightweightInterferenceClassifier,
    extract_fft_features,
    get_classifier,
)
from src.analytics.policy_loader import get_guardrail_defaults, list_policies, load_policy
from src.analytics.sensing_scheduler import MultiArmedBanditScheduler
from src.realistic_simulator.additional_radio import FFTBin, SpectrumSnapshot


class TestSensingScheduler(unittest.TestCase):
    def test_ucb1_selects_channel(self):
        sched = MultiArmedBanditScheduler(channels=[1, 6, 11])
        sched.observe(6, 0.8, 2)
        sched.observe(1, 0.1, 0)
        decision = sched.select_next()
        self.assertIn(decision.selected_channel, [1, 6, 11])
        self.assertLess(sched.sensing_airtime_budget_percent(), 2.0)


class TestInterferenceClassifier(unittest.TestCase):
    def test_feature_extraction(self):
        snap = SpectrumSnapshot(channel=36, center_freq_mhz=5180.0, bandwidth_mhz=20, bins=[
            FFTBin(5180.0, -90.0) for _ in range(10)
        ])
        feat = extract_fft_features(snap)
        self.assertEqual(len(feat), 20)

    def test_classifier_trains_and_predicts(self):
        model = LightweightInterferenceClassifier.train_on_synthetic(samples_per_class=25, run_stress=False)
        feat = np.random.random(20)
        label, conf = model.predict(feat)
        self.assertIn(label, ["clean", "uncertain", "wifi", "bluetooth", "microwave", "zigbee", "unknown"])
        self.assertGreater(conf, 0.0)

    def test_singleton_classifier(self):
        model = get_classifier()
        self.assertIsNotNone(model)


class TestBayesianOptimizer(unittest.TestCase):
    def test_bo_finds_reasonable_params(self):
        bo = SimpleBayesianOptimizer()
        result = bo.optimize(default_qoe_objective, n_iterations=8, seed=1)
        self.assertIn(result.best_parameters.channel_width_mhz, [20, 40, 80])
        self.assertGreater(result.best_objective, 0.0)


class TestGraphPlanner(unittest.TestCase):
    def test_graph_coloring_avoids_co_channel(self):
        rows = [
            {"ap_id": "AP1", "channel": 36, "snr": 25, "retry_rate": 0.05},
            {"ap_id": "AP2", "channel": 36, "snr": 22, "retry_rate": 0.08},
            {"ap_id": "AP3", "channel": 40, "snr": 30, "retry_rate": 0.03},
        ]
        proposal = InterferenceGraphPlanner.propose_from_telemetry(rows)
        self.assertEqual(len(proposal.assignments), 3)
        # AP1 and AP2 were co-channel; planner should differentiate at least one
        self.assertNotEqual(proposal.assignments["AP1"], proposal.assignments["AP2"])


class TestABExperiment(unittest.TestCase):
    def test_deterministic_assignment(self):
        mgr = ABExperimentManager(experiment_id="test", treatment_fraction=0.5)
        state1 = mgr.assign(["AP_A", "AP_B", "AP_C", "AP_D"])
        state2 = mgr.assign(["AP_A", "AP_B", "AP_C", "AP_D"])
        self.assertEqual(
            state1.arms["treatment"].ap_ids,
            state2.arms["treatment"].ap_ids,
        )


class TestPolicyLoader(unittest.TestCase):
    def test_policies_exist(self):
        policies = list_policies()
        names = {p["name"] for p in policies}
        self.assertIn("default_slo", names)
        self.assertIn("change_guardrails", names)

    def test_load_default_slo(self):
        slo = load_policy("default_slo")
        self.assertIn("fleet", slo)

    def test_merged_guardrails(self):
        merged = get_guardrail_defaults()
        self.assertIn("slo", merged)


class TestReplayHarness(unittest.TestCase):
    def test_short_replay(self):
        from src.analytics.replay_harness import run_replay

        report = run_replay(hours=0.5, step_seconds=300, num_aps=2, apply_policy=True, seed=7)
        self.assertGreater(report.steps, 0)
        self.assertIn("avg_qoe", report.baseline)
        self.assertIsNotNone(report.bayesian_optimization)


if __name__ == "__main__":
    unittest.main()
