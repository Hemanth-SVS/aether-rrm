"""SQLAlchemy ORM models for RRM-Plus."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.database.connection import Base
from src.time_utils import utcnow


class Telemetry(Base):
    """Raw & physics-derived Wi-Fi Access Point telemetry record."""

    __tablename__ = "telemetry"
    __table_args__ = (Index("ix_telemetry_ap_ts", "ap_id", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True, nullable=False)
    ap_id: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    channel: Mapped[int] = mapped_column(Integer, nullable=False)
    rssi: Mapped[float] = mapped_column(Float, nullable=False)
    snr: Mapped[float] = mapped_column(Float, nullable=False)
    noise_floor: Mapped[float] = mapped_column(Float, nullable=False)
    airtime_utilization: Mapped[float] = mapped_column(Float, nullable=False)
    retry_rate: Mapped[float] = mapped_column(Float, nullable=False)
    client_count: Mapped[int] = mapped_column(Integer, nullable=False)

    # Realistic simulator fields
    qoe_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    qoe_category: Mapped[str | None] = mapped_column(String(50), nullable=True)
    interference_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    distance: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_distance: Mapped[float | None] = mapped_column(Float, nullable=True)
    closest_client: Mapped[float | None] = mapped_column(Float, nullable=True)
    furthest_client: Mapped[float | None] = mapped_column(Float, nullable=True)
    freq_mhz: Mapped[float | None] = mapped_column(Float, nullable=True)
    tx_power: Mapped[float | None] = mapped_column(Float, nullable=True)
    wall_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wall_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    scenario_name: Mapped[str | None] = mapped_column(String(100), default="Normal Office")

    # Representative-client per-link fields
    path_loss_db: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_rx_power_dbm: Mapped[float | None] = mapped_column(Float, nullable=True)
    sinr_db: Mapped[float | None] = mapped_column(Float, nullable=True)
    mcs_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    phy_rate_mbps: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    throughput_mbps: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Proper JSON dict for sensing radio snapshot (no double json.dumps!)
    spectrum_snapshot: Mapped[Any | None] = mapped_column(JSON, nullable=True)

    # Production metadata & Appendix A KPI extensions
    ssid_role: Mapped[str | None] = mapped_column(String(50), nullable=True, default="default")
    rf_domain: Mapped[str | None] = mapped_column(String(50), nullable=True, default="floor-1")
    channel_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    obss_pd_dbm: Mapped[float | None] = mapped_column(Float, nullable=True)
    uplink_per: Mapped[float | None] = mapped_column(Float, nullable=True)
    rtt_bin_m: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sensing_airtime_percent: Mapped[float | None] = mapped_column(Float, nullable=True)

    def __repr__(self):
        return f"<Telemetry ap_id={self.ap_id} timestamp={self.timestamp} channel={self.channel}>"


class ScenarioEvent(Base):
    """Explicit network scenario window and topology snapshot."""

    __tablename__ = "scenario_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    ap_id: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True, nullable=False)
    end_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    scenario_name: Mapped[str] = mapped_column(String(100), nullable=False)
    root_cause: Mapped[str | None] = mapped_column(String(100), nullable=True)
    recommendation_triggered: Mapped[str | None] = mapped_column(String(50), nullable=True)
    client_topology_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self):
        return (
            f"<ScenarioEvent id={self.id} ap_id={self.ap_id} "
            f"scenario={self.scenario_name} start={self.start_time}>"
        )


class Alert(Base):
    """Anomalous network behavior alert emitted by EWMA/CUSUM + hysteresis."""

    __tablename__ = "alerts"
    __table_args__ = (Index("ix_alerts_ap_ts", "ap_id", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True, nullable=False)
    ap_id: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    alert_type: Mapped[str] = mapped_column(String(50), nullable=False)
    metric: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)

    def __repr__(self):
        return f"<Alert ap_id={self.ap_id} type={self.alert_type} metric={self.metric}>"


class Recommendation(Base):
    """Ranked RRM action proposal generated by diagnostics/policy."""

    __tablename__ = "recommendations"
    __table_args__ = (Index("ix_recs_ap_ts", "ap_id", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True, nullable=False)
    ap_id: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    current_value: Mapped[str] = mapped_column(String(50), nullable=False)
    recommended_value: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    root_cause: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    expected_qoe_gain: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_retry_reduction: Mapped[float | None] = mapped_column(Float, nullable=True)

    def __repr__(self):
        return f"<Recommendation ap_id={self.ap_id} action={self.action} recommended_value={self.recommended_value}>"


class PlannerAudit(Base):
    """Tamper-evident hash-chained audit log for planner commits and rollbacks."""

    __tablename__ = "planner_audit"
    __table_args__ = (Index("ix_audit_ap_ts", "ap_id", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True, nullable=False)
    ap_id: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    rf_domain: Mapped[str | None] = mapped_column(String(50), nullable=True, default="floor-1")
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    current_value: Mapped[str | None] = mapped_column(String(50), nullable=True)
    recommended_value: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    rollback_token: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    rolled_back_by_token: Mapped[str | None] = mapped_column(String(100), nullable=True)
    operator: Mapped[str] = mapped_column(String(100), nullable=False, default="demo")
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    guardrails: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    prev_snapshot: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    new_snapshot: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_emergency: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=False)

    def __repr__(self):
        return f"<PlannerAudit id={self.id} ap_id={self.ap_id} action={self.action} status={self.status}>"


class ABExperimentRecord(Base):
    """Persisted A/B experiment configuration."""

    __tablename__ = "ab_experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    treatment_fraction: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class ReplayJob(Base):
    """Background job state for long-running replay / BO tasks."""

    __tablename__ = "replay_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    job_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    params: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    result: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
