import unittest

from src.realistic_simulator.models import APState
from src.simulator.recommendation_values import build_recommendation_values


class TestRecommendationValues(unittest.TestCase):
    def setUp(self):
        self.ap = APState(
            ap_id="AP_TEST_01",
            channel=36,
            channel_width=40,
            tx_power_dbm=20.0,
        )

    def test_channel_change_has_a_distinct_allowed_target(self):
        current, proposed = build_recommendation_values(
            self.ap, "CHANNEL_CHANGE", "Microwave Interference"
        )

        self.assertEqual(current, "36")
        self.assertEqual(proposed, "40")
        self.assertNotEqual(current, proposed)

    def test_width_adjustment_is_a_real_configuration_delta(self):
        current, proposed = build_recommendation_values(
            self.ap, "WIDTH_ADJUST", "Client Congestion"
        )

        self.assertEqual(current, "40MHz")
        self.assertEqual(proposed, "20MHz")

    def test_building_values_does_not_change_ap_state(self):
        build_recommendation_values(self.ap, "POWER_INCREASE", "Coverage Problem")

        self.assertEqual(self.ap.tx_power_dbm, 20.0)
        self.assertEqual(self.ap.channel, 36)


if __name__ == "__main__":
    unittest.main()
