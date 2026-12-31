import unittest

from src.api.main import health_check


class TestOperationalContracts(unittest.TestCase):
    def test_health_check_reports_database_readiness(self):
        payload = health_check()

        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["database"], "ok")
        self.assertIn(payload["simulator"], {"running", "stopped"})


if __name__ == "__main__":
    unittest.main()
