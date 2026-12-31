"""Database engine/session setup supporting SQLite (WAL) and PostgreSQL 16."""

import logging
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

logger = logging.getLogger("RRM.Database")
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    sqlite_db_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "../../rrm_database.db")
    )
    DATABASE_URL = f"sqlite:///{sqlite_db_path}"
    logger.info("DATABASE_URL not set; using local SQLite at %s", sqlite_db_path)
else:
    logger.info("Connecting to configured DATABASE_URL")

IS_SQLITE = DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False, "timeout": 15} if IS_SQLITE else {}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
    future=True,
)

if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _configure_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=10000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_additive_columns() -> None:
    """Safely add newly introduced nullable columns on existing local SQLite DBs."""
    if not IS_SQLITE:
        return
    additive = {
        "telemetry": [
            ("ssid_role", "VARCHAR(50) DEFAULT 'default'"),
            ("rf_domain", "VARCHAR(50) DEFAULT 'floor-1'"),
            ("channel_width", "INTEGER"),
            ("obss_pd_dbm", "REAL"),
            ("uplink_per", "REAL"),
            ("rtt_bin_m", "VARCHAR(32)"),
            ("sensing_airtime_percent", "REAL"),
        ],
        "planner_audit": [
            ("rf_domain", "VARCHAR(50) DEFAULT 'floor-1'"),
            ("prev_snapshot", "JSON"),
            ("new_snapshot", "JSON"),
            ("prev_hash", "VARCHAR(64)"),
            ("entry_hash", "VARCHAR(64)"),
            ("rolled_back_by_token", "VARCHAR(100)"),
            ("is_emergency", "INTEGER DEFAULT 0"),
        ],
    }
    with engine.begin() as conn:
        for table, cols in additive.items():
            exists = conn.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not exists:
                continue
            existing_cols = {
                row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
            }
            for col_name, col_ddl in cols:
                if col_name not in existing_cols:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_ddl}")


def init_db() -> None:
    """Create missing tables and ensure backward-compatible additive columns."""
    # Ensure ORM models are registered on Base.metadata
    from src.database import models  # noqa: F401

    try:
        Base.metadata.create_all(bind=engine)
        _ensure_additive_columns()
        logger.info("Database schemas initialized successfully.")
    except Exception:
        logger.exception("Error initializing database schemas")
        raise
