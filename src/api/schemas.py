"""Pydantic v2 request and response schemas for RRM-Plus API."""

from datetime import datetime
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


class TelemetryBase(BaseModel):
    ap_id: str
    channel: int
    rssi: float
    snr: float
    noise_floor: float
    airtime_utilization: float
    retry_rate: float
    client_count: int
    qoe_score: Optional[float] = None
    qoe_category: Optional[str] = None
    interference_type: Optional[str] = None
    distance: Optional[float] = None
    max_distance: Optional[float] = None
    closest_client: Optional[float] = None
    furthest_client: Optional[float] = None
    freq_mhz: Optional[float] = None
    tx_power: Optional[float] = None
    wall_count: Optional[int] = None
    wall_loss: Optional[float] = None
    scenario_name: Optional[str] = None
    spectrum_snapshot: Optional[Union[Dict[str, Any], str]] = None

    path_loss_db: Optional[float] = None
    estimated_rx_power_dbm: Optional[float] = None
    sinr_db: Optional[float] = None
    mcs_index: Optional[float] = None
    phy_rate_mbps: Optional[float] = None
    latency_ms: Optional[float] = None
    throughput_mbps: Optional[float] = None

    ssid_role: Optional[str] = "default"
    rf_domain: Optional[str] = "floor-1"
    channel_width: Optional[int] = None
    obss_pd_dbm: Optional[float] = None
    uplink_per: Optional[float] = None
    rtt_bin_m: Optional[str] = None
    sensing_airtime_percent: Optional[float] = None


class ScenarioEventResponse(BaseModel):
    id: int
    ap_id: str
    scenario_name: str
    root_cause: Optional[str] = None
    recommendation_triggered: Optional[str] = None
    client_topology_snapshot: Optional[str] = None
    start_time: datetime
    end_time: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TelemetryResponse(TelemetryBase):
    id: int
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)


class AlertResponse(BaseModel):
    id: int
    ap_id: str
    alert_type: str
    metric: str
    value: float
    threshold: float
    description: str
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)


class RecommendationResponse(BaseModel):
    id: int
    ap_id: str
    action: str
    current_value: str
    recommended_value: str
    confidence: float
    root_cause: Optional[str] = None
    reason: str
    expected_qoe_gain: Optional[float] = None
    expected_retry_reduction: Optional[float] = None
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)


class FFTRequest(BaseModel):
    channel: int = Field(ge=1, le=165)
    bandwidth_mhz: Literal[20, 40, 80]
    noise_floor_dbm: float = Field(ge=-200, le=0, allow_inf_nan=False)
    bins: list[Annotated[float, Field(strict=True, ge=-200, le=60, allow_inf_nan=False)]] = Field(min_length=4, max_length=4096)


class PredictionResult(BaseModel):
    label: str
    confidence: float
    active_labels: list[str]
    probabilities: dict[str, float]
    is_clean: bool
    abstained: bool
    ood_score: float
    model_version: str


class APSummary(BaseModel):
    obss_pd_dbm: Optional[float] = None
    max_width_mhz: int
    changes_allowed: bool
    remaining_changes: int
    window_hours: float
    ab_enabled: bool
    ap_id: str
    channel: int
    channel_width: Optional[int] = None
    tx_power: Optional[float] = None
    ssid_role: Optional[str] = "default"
    rf_domain: Optional[str] = "floor-1"
    client_count: int
    status: str
    active_alert_count: int
    recent_recommendation: Optional[str] = None
    ab_arm: Optional[str] = None


class SensingResponse(BaseModel):
    ap_id: str
    timestamp: datetime
    channel: int
    spectrum: Optional[Dict[str, Any]] = None
    detected_interferers: List[Dict[str, Any]] = Field(default_factory=list)
    ml_classification: Optional[Dict[str, Any]] = None
    channel_quality_score: Optional[float] = None
    sensing_airtime_cost_percent: float
    source: str


class SensingObserveRequest(BaseModel):
    channel: int = Field(..., ge=1, le=165)
    busy_fraction: float = Field(..., ge=0.0, le=1.0)
    interferer_count: int = Field(0, ge=0, le=20)
    dwell_ms: Optional[int] = Field(None, ge=10, le=500)
    dfs_cac_completed: bool = False


class ClientViewResponse(BaseModel):
    ml_classification: Optional[Dict[str, Any]] = None
    ap_id: str
    timestamp: datetime
    client_count: int
    avg_rssi: float
    avg_snr: float
    retry_rate: float
    uplink_per: Optional[float] = None
    rtt_bin_m: Optional[str] = None
    throughput_mbps: Optional[float] = None
    latency_ms: Optional[float] = None
    mcs_index: Optional[float] = None
    neighbor_rankings: List[Dict[str, Any]] = Field(default_factory=list)
    steering: Dict[str, Any]
    passive_inference: Dict[str, Any]
    privacy: Dict[str, Any]
    source: str


class PlannerProposalResponse(BaseModel):
    proposal_id: str
    ap_id: str
    generated_at: datetime
    source_recommendation_id: Optional[int] = None
    action: str
    current_value: Optional[str] = None
    recommended_value: Optional[str] = None
    confidence: float
    root_cause: Optional[str] = None
    reason: str
    expected_qoe_gain: Optional[float] = None
    expected_retry_reduction: Optional[float] = None
    guardrails: List[Dict[str, Any]] = Field(default_factory=list)
    status: str


class PlannerCommitRequest(BaseModel):
    expected_current: Optional[str] = None
    proposal_id: Optional[str] = None
    recommendation_id: Optional[int] = None
    ap_id: Optional[str] = None
    action: Optional[str] = None
    recommended_value: Optional[str] = None
    operator: str = Field("demo", min_length=1, max_length=100)
    dry_run: bool = True
    is_emergency: bool = False
    bypass_ab_gate: bool = False


class PlannerCommitResponse(BaseModel):
    commit_id: Optional[int] = None
    rollback_token: str
    status: str
    message: str
    applied_action: Dict[str, Any]
    guardrails: List[Dict[str, Any]]
    audit: Dict[str, Any]


class AuditEntryResponse(BaseModel):
    id: int
    timestamp: datetime
    ap_id: str
    rf_domain: Optional[str] = None
    action: str
    current_value: Optional[str] = None
    recommended_value: Optional[str] = None
    status: str
    rollback_token: str
    rolled_back_by_token: Optional[str] = None
    operator: str
    reason: Optional[str] = None
    guardrails: Optional[List[Dict[str, Any]]] = None
    prev_hash: Optional[str] = None
    entry_hash: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class AuditHistoryResponse(BaseModel):
    chain_valid: bool
    broken_entry_id: Optional[int] = None
    detail: str
    entries: List[AuditEntryResponse] = Field(default_factory=list)


class MetricsResponse(BaseModel):
    generated_at: datetime
    sample_count: int
    ap_count: int
    fleet: Dict[str, Any]
    by_ap: List[Dict[str, Any]]
    by_role: Dict[str, Any] = Field(default_factory=dict)
    slo_attainment: Dict[str, Any]


class SensingScheduleResponse(BaseModel):
    selected_channel: int
    dwell_ms: int
    ucb_score: Optional[float] = None
    reason: str
    arm_stats: List[Dict[str, Any]] = Field(default_factory=list)
    sensing_airtime_budget_percent: float


class ClassifierMetricsResponse(BaseModel):
    accuracy: float
    subset_accuracy: float = 0.0
    hamming_accuracy: float = 0.0
    macro_f1: float
    micro_f1: float = 0.0
    clean_fpr: float = 0.0
    ece: float = 0.0
    temperature: List[float] = Field(default_factory=list)
    per_class_thresholds: Dict[str, float] = Field(default_factory=dict)
    ood_threshold: float = 0.0
    multi_label_mode: bool = True
    per_class: Dict[str, Any]
    confusion_matrix: List[List[int]]
    labels: List[str]
    cpu_budget_ms: float
    feature_dim: int
    memory_bytes: int
    model: str
    model_version: str
    trained_at: str
    split_counts: Dict[str, int] = Field(default_factory=dict)
    evaluation_source: str
    stress_test_summary: List[Dict[str, Any]] = Field(default_factory=list)


class BayesianOptimizationRequest(BaseModel):
    iterations: int = Field(12, ge=4, le=40)
    channel: int = Field(36, ge=1, le=165)
    scenario_name: str = "Neighbor AP Congestion"
    max_width_mhz: int = Field(80, ge=20, le=80)
    use_simulator: bool = True
    seed: int = 42


class BayesianOptimizationResponse(BaseModel):
    best_parameters: Dict[str, Any]
    best_objective: float
    iterations: int
    objective_source: str = "physics_telemetry_simulator"
    history: List[Dict[str, Any]]


class GlobalPlanResponse(BaseModel):
    assignments: Dict[str, int]
    conflicts_before: int
    conflicts_after: int
    conflicts_resolved: int
    algorithm: str
    reason_codes: Dict[str, str]
    edges: List[Dict[str, Any]] = Field(default_factory=list)


class ABExperimentResponse(BaseModel):
    experiment_id: str
    enabled: bool
    treatment_fraction: float
    arms: Dict[str, Any]
    metrics_comparison: Optional[Dict[str, Any]] = None


class PolicyListResponse(BaseModel):
    policies: List[Dict[str, str]]


class PolicyDetailResponse(BaseModel):
    name: str
    content: Dict[str, Any]


class PolicyUpdateRequest(BaseModel):
    content: Dict[str, Any]


class RollbackRequest(BaseModel):
    rollback_token: str = Field(..., min_length=3, max_length=100)
    operator: str = Field("demo", min_length=1, max_length=100)


class RollbackResponse(BaseModel):
    status: str
    message: str
    rollback_token: str
    restored_config: Optional[Dict[str, Any]] = None


class ReplayRunRequest(BaseModel):
    hours: float = Field(24.0, ge=0.25, le=168.0)
    apply_policy: bool = True
    num_aps: int = Field(3, ge=1, le=10)
    seed: int = 42
    async_job: bool = False


class ReplayReportResponse(BaseModel):
    report_path: Optional[str] = None
    job_id: Optional[str] = None
    status: str = "completed"
    summary: Optional[Dict[str, Any]] = None


class JobResponse(BaseModel):
    job_id: str
    job_type: str
    status: str
    params: Optional[Dict[str, Any]] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: Optional[str] = None
    finished_at: Optional[str] = None


class DevTokenRequest(BaseModel):
    subject: str = "operator-demo"
    role: str = Field("operator", pattern="^(viewer|operator|admin)$")
