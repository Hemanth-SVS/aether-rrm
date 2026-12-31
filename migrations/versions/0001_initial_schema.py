"""Initial production schema including hash-chained audit, A/B config, and jobs.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-31
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "telemetry" not in existing:
        op.create_table(
            "telemetry",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("timestamp", sa.DateTime(), nullable=False, index=True),
            sa.Column("ap_id", sa.String(50), nullable=False, index=True),
            sa.Column("channel", sa.Integer(), nullable=False),
            sa.Column("rssi", sa.Float(), nullable=False),
            sa.Column("snr", sa.Float(), nullable=False),
            sa.Column("noise_floor", sa.Float(), nullable=False),
            sa.Column("airtime_utilization", sa.Float(), nullable=False),
            sa.Column("retry_rate", sa.Float(), nullable=False),
            sa.Column("client_count", sa.Integer(), nullable=False),
            sa.Column("qoe_score", sa.Float()),
            sa.Column("qoe_category", sa.String(50)),
            sa.Column("interference_type", sa.String(50)),
            sa.Column("distance", sa.Float()),
            sa.Column("max_distance", sa.Float()),
            sa.Column("closest_client", sa.Float()),
            sa.Column("furthest_client", sa.Float()),
            sa.Column("freq_mhz", sa.Float()),
            sa.Column("tx_power", sa.Float()),
            sa.Column("wall_count", sa.Integer()),
            sa.Column("wall_loss", sa.Float()),
            sa.Column("scenario_name", sa.String(100)),
            sa.Column("path_loss_db", sa.Float()),
            sa.Column("estimated_rx_power_dbm", sa.Float()),
            sa.Column("sinr_db", sa.Float()),
            sa.Column("mcs_index", sa.Float()),
            sa.Column("phy_rate_mbps", sa.Float()),
            sa.Column("latency_ms", sa.Float()),
            sa.Column("throughput_mbps", sa.Float()),
            sa.Column("spectrum_snapshot", sa.JSON()),
            sa.Column("ssid_role", sa.String(50)),
            sa.Column("rf_domain", sa.String(50)),
            sa.Column("channel_width", sa.Integer()),
            sa.Column("obss_pd_dbm", sa.Float()),
            sa.Column("uplink_per", sa.Float()),
            sa.Column("rtt_bin_m", sa.String(32)),
            sa.Column("sensing_airtime_percent", sa.Float()),
        )
        op.create_index("ix_telemetry_ap_ts", "telemetry", ["ap_id", "timestamp"])

    if "scenario_events" not in existing:
        op.create_table(
            "scenario_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("ap_id", sa.String(50), nullable=False, index=True),
            sa.Column("start_time", sa.DateTime(), nullable=False, index=True),
            sa.Column("end_time", sa.DateTime()),
            sa.Column("scenario_name", sa.String(100), nullable=False),
            sa.Column("root_cause", sa.String(100)),
            sa.Column("recommendation_triggered", sa.String(50)),
            sa.Column("client_topology_snapshot", sa.Text()),
        )

    if "alerts" not in existing:
        op.create_table(
            "alerts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("timestamp", sa.DateTime(), nullable=False, index=True),
            sa.Column("ap_id", sa.String(50), nullable=False, index=True),
            sa.Column("alert_type", sa.String(50), nullable=False),
            sa.Column("metric", sa.String(50), nullable=False),
            sa.Column("value", sa.Float(), nullable=False),
            sa.Column("threshold", sa.Float(), nullable=False),
            sa.Column("description", sa.String(255), nullable=False),
        )
        op.create_index("ix_alerts_ap_ts", "alerts", ["ap_id", "timestamp"])

    if "recommendations" not in existing:
        op.create_table(
            "recommendations",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("timestamp", sa.DateTime(), nullable=False, index=True),
            sa.Column("ap_id", sa.String(50), nullable=False, index=True),
            sa.Column("action", sa.String(50), nullable=False),
            sa.Column("current_value", sa.String(50), nullable=False),
            sa.Column("recommended_value", sa.String(50), nullable=False),
            sa.Column("confidence", sa.Float(), nullable=False),
            sa.Column("root_cause", sa.String(100)),
            sa.Column("reason", sa.String(1000), nullable=False),
            sa.Column("expected_qoe_gain", sa.Float()),
            sa.Column("expected_retry_reduction", sa.Float()),
        )
        op.create_index("ix_recs_ap_ts", "recommendations", ["ap_id", "timestamp"])

    if "planner_audit" not in existing:
        op.create_table(
            "planner_audit",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("timestamp", sa.DateTime(), nullable=False, index=True),
            sa.Column("ap_id", sa.String(50), nullable=False, index=True),
            sa.Column("rf_domain", sa.String(50)),
            sa.Column("action", sa.String(50), nullable=False),
            sa.Column("current_value", sa.String(50)),
            sa.Column("recommended_value", sa.String(50)),
            sa.Column("status", sa.String(50), nullable=False),
            sa.Column("rollback_token", sa.String(100), nullable=False, index=True),
            sa.Column("rolled_back_by_token", sa.String(100)),
            sa.Column("operator", sa.String(100), nullable=False),
            sa.Column("reason", sa.String(1000)),
            sa.Column("guardrails", sa.JSON()),
            sa.Column("prev_snapshot", sa.JSON()),
            sa.Column("new_snapshot", sa.JSON()),
            sa.Column("prev_hash", sa.String(64)),
            sa.Column("entry_hash", sa.String(64)),
            sa.Column("is_emergency", sa.Boolean()),
        )
        op.create_index("ix_audit_ap_ts", "planner_audit", ["ap_id", "timestamp"])

    if "ab_experiments" not in existing:
        op.create_table(
            "ab_experiments",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("experiment_id", sa.String(100), nullable=False, unique=True, index=True),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("treatment_fraction", sa.Float(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )

    if "replay_jobs" not in existing:
        op.create_table(
            "replay_jobs",
            sa.Column("job_id", sa.String(64), primary_key=True),
            sa.Column("job_type", sa.String(50), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, index=True),
            sa.Column("params", sa.JSON()),
            sa.Column("result", sa.JSON()),
            sa.Column("error", sa.Text()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("finished_at", sa.DateTime()),
        )


def downgrade() -> None:
    for table in (
        "replay_jobs",
        "ab_experiments",
        "planner_audit",
        "recommendations",
        "alerts",
        "scenario_events",
        "telemetry",
    ):
        op.drop_table(table)
