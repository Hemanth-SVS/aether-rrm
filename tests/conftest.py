"""Test environment isolation so pytest never mutates the live local database."""

import os
import tempfile

_TEST_DB_DIR = tempfile.mkdtemp(prefix="rrm_plus_test_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test_rrm.db")

os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEST_DB_PATH}")
os.environ.setdefault("RRM_DISABLE_BACKGROUND_SIM", "true")
os.environ.setdefault("RRM_ENV", "development")
os.environ.setdefault("RRM_DEV_AUTH_BYPASS", "true")
os.environ.setdefault("RRM_MUTATION_RATE_LIMIT", "500")
