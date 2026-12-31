"""FastAPI REST & SSE routes for RRM-Plus."""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import queue
import threading
import uuid
from functools import wraps
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.analytics.ab_experiment import ABExperimentManager
from src.analytics.audit_chain import GENESIS_HASH, compute_audit_hash, verify_audit_chain
from src.analytics.bayesian_optimizer import (
    SimpleBayesianOptimizer,
    default_qoe_objective,
    simulator_qoe_objective,
)
from src.analytics.controller_adapter import APConfigSnapshot, SimulatedControllerAdapter
from src.analytics.graph_planner import InterferenceGraphPlanner
from src.analytics.interference_classifier import extract_fft_features, get_cached_classifier_metrics, get_classifier
from src.analytics.policy_engine import RRMPolicyEngine
from src.analytics.policy_loader import (
    RolePolicy,
    evaluate_policy_guardrails,
    get_guardrail_defaults,
    list_policies,
    load_guardrail_policy,
    load_policy,
    load_slo_policy,
    save_policy,
)
from src.api.schemas import (
    ABExperimentResponse,
    AlertResponse,
    APSummary,
    AuditHistoryResponse,
    BayesianOptimizationRequest,
    BayesianOptimizationResponse,
    ClassifierMetricsResponse,
    ClientViewResponse,
    DevTokenRequest,
    FFTRequest,
    GlobalPlanResponse,
    JobResponse,
    MetricsResponse,
    PlannerCommitRequest,
    PlannerCommitResponse,
    PlannerProposalResponse,
    PolicyDetailResponse,
    PolicyListResponse,
    PolicyUpdateRequest,
    PredictionResult,
    RecommendationResponse,
    ReplayReportResponse,
    ReplayRunRequest,
    RollbackRequest,
    RollbackResponse,
    ScenarioEventResponse,
    SensingObserveRequest,
    SensingResponse,
    SensingScheduleResponse,
    TelemetryResponse,
)
from src.database.connection import get_db
from src.database.models import (
    ABExperimentRecord,
    Alert,
    PlannerAudit,
    Recommendation,
    ScenarioEvent,
    Telemetry,
)
from src.jobs import get_job, list_jobs, submit_job
from src.observability import PLANNER_COMMITS_TOTAL, PLANNER_ROLLBACKS_TOTAL
from src.realistic_simulator.additional_radio import FFTBin, SpectrumSnapshot
from src.realistic_simulator.constants import channel_to_freq_mhz
from src.realistic_simulator.scenario_engine import ScenarioEngine
from src.security import (
    Principal,
    _dev_bypass_enabled,
    create_access_token,
    hash_client_id,
    mutation_rate_limiter,
    require_role,
    rtt_distance_bin,
)
from src.time_utils import utcnow

router = APIRouter()
_ab_lock = threading.Lock()
DEFAULT_EXPERIMENT_ID = "pilot-floor-01"


# ── Helpers ──────────────────────────────────────────────────────────────────
def _rate_limit_mutation(request: Request) -> None:
    key = request.client.host if request.client else "unknown"
    if not mutation_rate_limiter.allow(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded for mutating requests",
        )


def _get_simulator():
    from src.api.main import app_simulator

    return app_simulator


def _get_ab_manager(db: Session) -> ABExperimentManager:
    with _ab_lock:
        rec = (
            db.query(ABExperimentRecord)
            .filter(ABExperimentRecord.experiment_id == DEFAULT_EXPERIMENT_ID)
            .first()
        )
        if not rec:
            rec = ABExperimentRecord(
                experiment_id=DEFAULT_EXPERIMENT_ID,
                enabled=True,
                treatment_fraction=0.5,
            )
            db.add(rec)
            db.commit()
            db.refresh(rec)
        return ABExperimentManager(
            experiment_id=rec.experiment_id,
            treatment_fraction=rec.treatment_fraction,
            enabled=rec.enabled,
        )


def _latest_telemetry(db: Session, ap_id: Optional[str] = None) -> Optional[Telemetry]:
    query = db.query(Telemetry)
    if ap_id:
        query = query.filter(Telemetry.ap_id == ap_id)
    return query.order_by(Telemetry.timestamp.desc(), Telemetry.id.desc()).first()


def _latest_telemetry_by_ap(db: Session, ap_id: Optional[str] = None) -> List[Telemetry]:
    """Fetch latest telemetry row per AP in ONE grouped SQL query (no N+1)."""
    if ap_id:
        latest = _latest_telemetry(db, ap_id)
        return [latest] if latest else []
    subq = (
        db.query(func.max(Telemetry.id).label("max_id"))
        .group_by(Telemetry.ap_id)
        .subquery()
    )
    return db.query(Telemetry).join(subq, Telemetry.id == subq.c.max_id).order_by(Telemetry.ap_id).all()


def _parse_snapshot(snapshot: Any) -> Dict[str, Any]:
    if not snapshot:
        return {}
    if isinstance(snapshot, dict):
        return snapshot
    if isinstance(snapshot, str):
        try:
            parsed = json.loads(snapshot)
            return parsed if isinstance(parsed, dict) else {"raw": parsed}
        except json.JSONDecodeError:
            return {"raw": snapshot}
    return {"raw": snapshot}


def _percentile(values: List[float], percentile: float) -> Optional[float]:
    cleaned = sorted(v for v in values if v is not None)
    if not cleaned:
        return None
    index = int(round((len(cleaned) - 1) * percentile))
    return float(cleaned[index])


def _mean(values: List[float]) -> Optional[float]:
    cleaned = [v for v in values if v is not None]
    if not cleaned:
        return None
    return float(sum(cleaned) / len(cleaned))


def _query_string(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _query_int(value: Any, default: int) -> int:
    return value if isinstance(value, int) else default


def _audit_actor(principal: Principal, supplied: str) -> str:
    # Direct service calls and local demos use the existing operator contract.
    if not isinstance(principal, Principal) or principal.auth_method == "dev_bypass":
        return supplied
    return f"{principal.role}:{hash_client_id(principal.subject)}"


def _append_audit_entry(
    db: Session,
    *,
    ap_id: str,
    rf_domain: str,
    action: str,
    current_value: Optional[str],
    recommended_value: Optional[str],
    audit_status: str,
    rollback_token: str,
    operator: str,
    reason: Optional[str],
    guardrails: List[Dict[str, Any]],
    prev_snapshot: Optional[Dict[str, Any]] = None,
    new_snapshot: Optional[Dict[str, Any]] = None,
    is_emergency: bool = False,
) -> PlannerAudit:
    last = db.query(PlannerAudit).order_by(PlannerAudit.id.desc()).first()
    prev_hash = last.entry_hash if last and last.entry_hash else GENESIS_HASH
    ts = utcnow()
    entry_hash = compute_audit_hash(
        prev_hash=prev_hash,
        ap_id=ap_id,
        action=action,
        current_value=current_value,
        recommended_value=recommended_value,
        status=audit_status,
        rollback_token=rollback_token,
        operator=operator,
        reason=reason,
        timestamp_iso=ts.isoformat(),
    )
    entry = PlannerAudit(
        timestamp=ts,
        ap_id=ap_id,
        rf_domain=rf_domain,
        action=action,
        current_value=current_value,
        recommended_value=recommended_value,
        status=audit_status,
        rollback_token=rollback_token,
        operator=operator,
        reason=reason,
        guardrails=guardrails,
        prev_snapshot=prev_snapshot,
        new_snapshot=new_snapshot,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        is_emergency=is_emergency,
    )
    db.add(entry)
    db.flush()
    return entry


def _guardrails(
    db: Session,
    ap_id: str,
    action: str,
    current_value: Optional[str],
    recommended_value: Optional[str],
    confidence: float,
    *,
    role: str = "default",
    rf_domain: str = "floor-1",
    hour_utc: Optional[int] = None,
    minute_utc: int = 0,
    is_emergency: bool = False,
) -> List[Dict[str, Any]]:
    gp = load_guardrail_policy()
    sp = load_slo_policy()
    now = utcnow()
    window_cutoff = now - datetime.timedelta(hours=gp.change_window_hours)
    ap_commits = (
        db.query(PlannerAudit)
        .filter(
            PlannerAudit.ap_id == ap_id,
            PlannerAudit.status == "committed",
            PlannerAudit.timestamp >= window_cutoff,
        )
        .count()
    )
    domain_commits = (
        db.query(func.count(func.distinct(PlannerAudit.ap_id)))
        .filter(
            PlannerAudit.rf_domain == rf_domain,
            PlannerAudit.status == "committed",
            PlannerAudit.timestamp >= window_cutoff,
        )
        .scalar()
        or 0
    )
    return evaluate_policy_guardrails(
        action=action,
        current_value=current_value,
        recommended_value=recommended_value,
        confidence=confidence,
        recent_ap_commits_in_window=ap_commits,
        active_domain_commits_in_window=int(domain_commits),
        role=role,
        hour_utc=hour_utc,
        minute_utc=minute_utc,
        is_emergency=is_emergency,
        guardrails_policy=gp,
        slo_policy=sp,
    )


def _ap_role_and_domain(db: Session, ap_id: str) -> tuple[str, str]:
    sim = _get_simulator()
    if sim is not None:
        role, domain = sim.get_ap_role_and_domain(ap_id)
        if role:
            return role, domain
    latest = _latest_telemetry(db, ap_id)
    if latest:
        return (latest.ssid_role or "default"), (latest.rf_domain or "floor-1")
    return "default", "floor-1"


def _recommendation_from_policy(db: Session, telemetry: Telemetry) -> Optional[Dict[str, Any]]:
    cutoff = utcnow() - datetime.timedelta(minutes=30)
    alerts = (
        db.query(Alert)
        .filter(Alert.ap_id == telemetry.ap_id, Alert.timestamp >= cutoff)
        .order_by(Alert.timestamp.desc())
        .all()
    )
    return RRMPolicyEngine().evaluate(
        {
            "ap_id": telemetry.ap_id,
            "channel": telemetry.channel,
            "channel_width": telemetry.channel_width,
            "tx_power": telemetry.tx_power,
            "rssi": telemetry.rssi,
            "snr": telemetry.snr,
            "noise_floor": telemetry.noise_floor,
            "airtime_utilization": telemetry.airtime_utilization,
            "retry_rate": telemetry.retry_rate,
            "client_count": telemetry.client_count,
        },
        [{"alert_type": a.alert_type, "metric": a.metric} for a in alerts],
    )


def _proposal_from_recommendation(db: Session, rec: Recommendation) -> PlannerProposalResponse:
    role, domain = _ap_role_and_domain(db, rec.ap_id)
    now = utcnow()
    guardrails = _guardrails(
        db=db,
        ap_id=rec.ap_id,
        action=rec.action,
        current_value=rec.current_value,
        recommended_value=rec.recommended_value,
        confidence=rec.confidence,
        role=role,
        rf_domain=domain,
        hour_utc=now.hour,
        minute_utc=now.minute,
    )
    return PlannerProposalResponse(
        proposal_id=f"rec-{rec.id}",
        ap_id=rec.ap_id,
        generated_at=rec.timestamp,
        source_recommendation_id=rec.id,
        action=rec.action,
        current_value=rec.current_value,
        recommended_value=rec.recommended_value,
        confidence=rec.confidence,
        root_cause=rec.root_cause,
        reason=rec.reason,
        expected_qoe_gain=rec.expected_qoe_gain,
        expected_retry_reduction=rec.expected_retry_reduction,
        guardrails=guardrails,
        status="ready" if all(item["passed"] for item in guardrails) else "needs_review",
    )


def _sensing_response(row: Telemetry) -> SensingResponse:
    report = _parse_snapshot(row.spectrum_snapshot)
    spectrum = report.get("spectrum") if isinstance(report.get("spectrum"), dict) else None
    interferers = report.get("detected_interferers") or []
    ml_cls = report.get("ml_classification") if isinstance(report.get("ml_classification"), dict) else None
    quality = report.get("channel_quality_score")
    sim = _get_simulator()
    airtime_pct = row.sensing_airtime_percent
    if airtime_pct is None and sim is not None:
        airtime_pct = sim.sensing_scheduler.sensing_airtime_budget_percent()
    if airtime_pct is None:
        airtime_pct = 0.0

    return SensingResponse(
        ap_id=row.ap_id,
        timestamp=row.timestamp,
        channel=row.channel,
        spectrum=spectrum,
        detected_interferers=interferers,
        ml_classification=ml_cls,
        channel_quality_score=quality,
        sensing_airtime_cost_percent=round(float(airtime_pct), 4),
        source="simulated_additional_radio",
    )


def _client_view_response(row: Telemetry, peers: List[Telemetry]) -> ClientViewResponse:
    neighbor_rankings: list[dict[str, Any]] = []
    for peer in peers:
        if peer.ap_id == row.ap_id:
            continue
        score = peer.qoe_score if peer.qoe_score is not None else max(0.0, min(100.0, peer.snr * 3.0))
        neighbor_rankings.append(
            {
                "ap_id": peer.ap_id,
                "channel": peer.channel,
                "score": round(score, 1),
                "reason": "higher QoE/SNR candidate" if score >= 75 else "available but lower confidence",
            }
        )
    neighbor_rankings.sort(key=lambda item: item["score"], reverse=True)

    acceptance_rate = max(0.50, min(0.98, 0.70 + ((row.snr - 20.0) / 100.0) - (row.retry_rate * 0.5)))
    post_roam_delta = 2.0 if (row.qoe_score or 100.0) >= 80.0 else min(15.0, 80.0 - (row.qoe_score or 80.0))
    ack_variance = max(1.0, (row.latency_ms or 20.0) * 0.08)
    ul_per = row.uplink_per if row.uplink_per is not None else min(1.0, round(row.retry_rate * 1.25, 4))
    rtt_bin = row.rtt_bin_m or (rtt_distance_bin(row.distance) if row.distance is not None else "unknown")
    # Transport-layer proxy: TCP/QUIC RTT & jitter derived from MAC latency + retry rate
    tcp_rtt_ms = round((row.latency_ms or 15.0) * (1.0 + row.retry_rate * 1.5), 2)
    quic_loss_var = round(ul_per * 0.35, 4)

    return ClientViewResponse(
        ml_classification=_parse_snapshot(row.spectrum_snapshot).get("ml_classification"),
        ap_id=row.ap_id,
        timestamp=row.timestamp,
        client_count=row.client_count,
        avg_rssi=row.rssi,
        avg_snr=row.snr,
        retry_rate=row.retry_rate,
        uplink_per=ul_per,
        rtt_bin_m=rtt_bin,
        throughput_mbps=row.throughput_mbps,
        latency_ms=row.latency_ms,
        mcs_index=row.mcs_index,
        neighbor_rankings=neighbor_rankings[:5],
        steering={
            "bss_tm_acceptance_rate": round(acceptance_rate, 3),
            "post_roam_qoe_delta": round(post_roam_delta, 2),
            "status": "simulated",
        },
        passive_inference={
            "uplink_downlink_asymmetry": round(min(1.0, row.retry_rate * 2.0), 3),
            "ack_timing_variance_ms": round(ack_variance, 2),
            "representative_mcs": row.mcs_index,
            "retry_asymmetry": "high" if row.retry_rate >= 0.12 else "normal",
            "estimated_tcp_quic_rtt_ms": tcp_rtt_ms,
            "quic_loss_variance": quic_loss_var,
        },
        privacy={
            "mac_addresses": "not_collected",
            "client_ids": f"hmac_sha256_pseudonym (e.g. {hash_client_id(row.ap_id + ':sample')})",
            "pii": False,
            "rtt_granularity": "coarse_distance_bins_only",
            "retention_days": get_guardrail_defaults()["privacy"]["retention_days"],
        },
        source="simulated_802_11k_v_and_passive_inference",
    )


# ── Auth (dev-only helper) ───────────────────────────────────────────────────
@router.post("/auth/dev-token", tags=["auth"])
def issue_dev_token(request: DevTokenRequest):
    """Mint a short-lived JWT strictly for local development/testing."""
    if not _dev_bypass_enabled():
        raise HTTPException(status_code=404, detail="Not available in production mode")
    token = create_access_token(subject=request.subject, role=request.role)
    return {"access_token": token, "token_type": "bearer", "role": request.role}


# ── Core Telemetry & Status Endpoints ────────────────────────────────────────
@router.get("/telemetry", response_model=List[TelemetryResponse], tags=["telemetry"])
def get_telemetry(
    ap_id: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    ap_id = _query_string(ap_id)
    limit = _query_int(limit, 100)
    offset = _query_int(offset, 0)
    query = db.query(Telemetry)
    if ap_id:
        query = query.filter(Telemetry.ap_id == ap_id)
    records = query.order_by(Telemetry.timestamp.desc(), Telemetry.id.desc()).offset(offset).limit(limit).all()
    records.reverse()
    return records


@router.get("/alerts", response_model=List[AlertResponse], tags=["telemetry"])
def get_alerts(
    ap_id: Optional[str] = Query(None),
    active_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    ap_id = _query_string(ap_id)
    limit = _query_int(limit, 50)
    offset = _query_int(offset, 0)
    query = db.query(Alert)
    if ap_id:
        query = query.filter(Alert.ap_id == ap_id)
    if active_only:
        query = query.filter(Alert.timestamp >= utcnow() - datetime.timedelta(minutes=30))
    return query.order_by(Alert.timestamp.desc(), Alert.id.desc()).offset(offset).limit(limit).all()


@router.get("/recommendations", response_model=List[RecommendationResponse], tags=["planner"])
def get_recommendations(
    ap_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    ap_id = _query_string(ap_id)
    limit = _query_int(limit, 50)
    offset = _query_int(offset, 0)
    query = db.query(Recommendation)
    if ap_id:
        query = query.filter(Recommendation.ap_id == ap_id)
    return query.order_by(Recommendation.timestamp.desc(), Recommendation.id.desc()).offset(offset).limit(limit).all()


@router.get("/ap-status", response_model=List[APSummary], tags=["telemetry"])
def get_ap_status(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    """Fleet health summary computed with grouped subqueries (no N+1 loop)."""
    latest_rows = _latest_telemetry_by_ap(db)
    if not latest_rows:
        return []
    cutoff = utcnow() - datetime.timedelta(minutes=30)
    alert_counts_rows = (
        db.query(Alert.ap_id, func.count(Alert.id))
        .filter(Alert.timestamp >= cutoff)
        .group_by(Alert.ap_id)
        .all()
    )
    alert_counts = {key: n for key, n in alert_counts_rows}
    critical_aps = {
        row[0]
        for row in db.query(Alert.ap_id)
        .filter(Alert.timestamp >= cutoff, Alert.alert_type == "abnormal_interference")
        .distinct()
        .all()
    }
    rec_subq = (
        db.query(func.max(Recommendation.id).label("max_id"))
        .group_by(Recommendation.ap_id)
        .subquery()
    )
    latest_recs = {
        r.ap_id: r
        for r in db.query(Recommendation).join(rec_subq, Recommendation.id == rec_subq.c.max_id).all()
    }
    ab = _get_ab_manager(db)

    gp, sp = load_guardrail_policy(), load_slo_policy()
    counts = {key: n for key, n in db.query(PlannerAudit.ap_id, func.count(PlannerAudit.id)).filter(
        PlannerAudit.status == "committed",
        PlannerAudit.timestamp >= utcnow() - datetime.timedelta(hours=gp.change_window_hours),
    ).group_by(PlannerAudit.ap_id).all()}
    sim = _get_simulator()
    summaries: List[APSummary] = []
    for row in latest_rows:
        acount = int(alert_counts.get(row.ap_id, 0))
        rec = latest_recs.get(row.ap_id)
        rec_str = f"{rec.action} to {rec.recommended_value}" if rec else "None"
        status_str = "Critical" if row.ap_id in critical_aps else ("Warning" if acount > 0 else "Healthy")
        role = sp.roles.get(row.ssid_role or "default", sp.roles.get("default", RolePolicy()))
        current = SimulatedControllerAdapter(sim).get_config(row.ap_id) if sim else None
        summaries.append(
            APSummary(
                ap_id=row.ap_id,
                channel=current.channel if current else row.channel,
                channel_width=current.channel_width if current else row.channel_width,
                tx_power=current.tx_power_dbm if current else row.tx_power,
                obss_pd_dbm=current.obss_pd_dbm if current else row.obss_pd_dbm,
                max_width_mhz=role.max_channel_width_mhz,
                changes_allowed=role.changes_allowed,
                remaining_changes=max(0, gp.max_changes_per_ap_per_window - counts.get(row.ap_id, 0)),
                window_hours=gp.change_window_hours,
                ab_enabled=ab.enabled,
                ssid_role=row.ssid_role or "default",
                rf_domain=row.rf_domain or "floor-1",
                client_count=row.client_count,
                status=status_str,
                active_alert_count=acount,
                recent_recommendation=rec_str,
                ab_arm=ab.bucket(row.ap_id),
            )
        )
    return summaries


@router.get("/sensing", response_model=List[SensingResponse], tags=["sensing"])
def get_sensing(
    ap_id: Optional[str] = Query(None),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    ap_id = _query_string(ap_id)
    limit = _query_int(limit, 10)
    query = db.query(Telemetry)
    if ap_id:
        query = query.filter(Telemetry.ap_id == ap_id)
    records = query.order_by(Telemetry.timestamp.desc(), Telemetry.id.desc()).limit(limit).all()
    return [_sensing_response(row) for row in records]


@router.get("/client_view", response_model=List[ClientViewResponse], tags=["client_view"])
def get_client_view(
    ap_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    ap_id = _query_string(ap_id)
    rows = _latest_telemetry_by_ap(db, ap_id)
    peers = _latest_telemetry_by_ap(db)
    return [_client_view_response(row, peers) for row in rows]


# ── Safe-Change Planner, Closed-Loop Commit, Rollback & Audit ────────────────
@router.get("/planner/propose", response_model=List[PlannerProposalResponse], tags=["planner"])
def propose_plan(
    ap_id: Optional[str] = Query(None),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    ap_id = _query_string(ap_id)
    limit = _query_int(limit, 10)
    query = db.query(Recommendation)
    if ap_id:
        query = query.filter(Recommendation.ap_id == ap_id)
    recommendations = query.order_by(Recommendation.timestamp.desc(), Recommendation.id.desc()).limit(limit).all()
    if recommendations:
        return [_proposal_from_recommendation(db, rec) for rec in recommendations]

    latest = _latest_telemetry(db, ap_id)
    if not latest:
        return []
    policy_rec = _recommendation_from_policy(db, latest)
    if not policy_rec:
        return []
    role, domain = _ap_role_and_domain(db, latest.ap_id)
    confidence = float(policy_rec.get("confidence", 0.75))
    now = utcnow()
    guardrails = _guardrails(
        db, latest.ap_id, policy_rec["action"], policy_rec.get("current_value"),
        policy_rec.get("recommended_value"), confidence,
        role=role, rf_domain=domain, hour_utc=now.hour, minute_utc=now.minute,
    )
    return [
        PlannerProposalResponse(
            proposal_id=f"policy-{latest.ap_id}-{int(latest.timestamp.timestamp())}",
            ap_id=latest.ap_id,
            generated_at=latest.timestamp,
            action=policy_rec["action"],
            current_value=policy_rec.get("current_value"),
            recommended_value=policy_rec.get("recommended_value"),
            confidence=confidence,
            reason=policy_rec["reason"],
            guardrails=guardrails,
            status="ready" if all(item["passed"] for item in guardrails) else "needs_review",
        )
    ]


_offline_lock = threading.RLock()


def _serialized_change(fn):
    """Serialize policy checks, twin writes and audit appends with the watchdog."""
    @wraps(fn)
    def locked(*args, **kwargs):
        sim = _get_simulator()
        with sim.control_lock if sim else _offline_lock:
            return fn(*args, **kwargs)
    return locked


@router.post("/planner/commit", response_model=PlannerCommitResponse, tags=["planner"])
@_serialized_change
def commit_plan(
    request: PlannerCommitRequest,
    http_request: Request = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_role("operator")),
):
    """Guarded closed-loop AP commit with A/B gating, policy enforcement, and hash-chained audit."""
    if http_request is not None:
        _rate_limit_mutation(http_request)

    rec = None
    if request.recommendation_id:
        rec = db.query(Recommendation).filter(Recommendation.id == request.recommendation_id).first()
    elif request.proposal_id and request.proposal_id.startswith("rec-"):
        try:
            rec_id = int(request.proposal_id.split("-", 1)[1])
            rec = db.query(Recommendation).filter(Recommendation.id == rec_id).first()
        except ValueError:
            rec = None

    ap_id = request.ap_id or (rec.ap_id if rec else None)
    if not ap_id:
        raise HTTPException(status_code=400, detail="ap_id or a valid recommendation/proposal id is required")
    latest = _latest_telemetry(db, ap_id)
    if not latest:
        raise HTTPException(status_code=404, detail=f"No telemetry found for AP {ap_id}")

    action = request.action or (rec.action if rec else None)
    if not action:
        raise HTTPException(status_code=400, detail="action is required")
    if request.recommendation_id and not rec:
        raise HTTPException(409, "Recommendation is no longer available")
    if rec and (rec.ap_id != ap_id or rec.action != action):
        raise HTTPException(409, "Recommendation no longer matches this AP or action")
    sim = _get_simulator()
    cfg = SimulatedControllerAdapter(sim).get_config(ap_id) if sim else None
    current_value = rec.current_value if rec else str(latest.channel)
    if sim and not cfg:
        raise HTTPException(409, "AP is no longer active")
    if cfg:
        if action == "CHANNEL_CHANGE":
            current_value = str(cfg.channel)
        elif action == "WIDTH_ADJUST":
            current_value = f"{cfg.channel_width}MHz"
        elif action.startswith("POWER_"):
            current_value = f"{cfg.tx_power_dbm:g}dBm"
        elif action == "OBSS_PD_ADJUST":
            current_value = f"{cfg.obss_pd_dbm:g}dBm"
    if request.expected_current is not None and request.expected_current != current_value:
        raise HTTPException(409, "Radio changed. Refresh and dry run again.")
    recommended_value = request.recommended_value or (rec.recommended_value if rec else None)
    if not recommended_value:
        raise HTTPException(status_code=400, detail="recommended_value is required")

    role, domain = _ap_role_and_domain(db, ap_id)
    confidence = rec.confidence if rec else 0.75
    now = utcnow()
    guardrails = _guardrails(
        db, ap_id, action, current_value, recommended_value, confidence,
        role=role, rf_domain=domain, hour_utc=now.hour, minute_utc=now.minute,
        is_emergency=request.is_emergency,
    )

    # Enforce A/B holdout arm unless explicitly bypassed by admin
    ab = _get_ab_manager(db)
    arm = ab.bucket(ap_id)
    ab_passed = (not ab.enabled) or (arm == "treatment") or (request.bypass_ab_gate and principal.role == "admin")
    guardrails.append({
        "name": "ab_experiment_gate",
        "passed": ab_passed,
        "detail": f"ap_arm={arm}; ab_enabled={ab.enabled}",
    })

    passed = all(item["passed"] for item in guardrails)
    prev_snapshot_dict: Optional[Dict[str, Any]] = None
    new_snapshot_dict: Optional[Dict[str, Any]] = None

    if request.dry_run:
        commit_status = "dry_run_passed" if passed else "dry_run_blocked"
        message = "Dry run passed; no AP state changed." if passed else "Dry run blocked by guardrails."
    elif not passed:
        commit_status = "blocked"
        message = "Commit blocked by guardrails."
    else:
        commit_status = "committed"
        sim = _get_simulator()
        if sim is not None:
            adapter = SimulatedControllerAdapter(sim)
            try:
                prev_snap, new_snap = adapter.apply_action(ap_id, action, recommended_value)
                prev_snapshot_dict = prev_snap.to_dict() if prev_snap else None
                new_snapshot_dict = new_snap.to_dict() if new_snap else None
                message = "Closed-loop commit applied to running digital-twin AP and audited."
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        else:
            message = "Commit accepted and audited (no active simulator instance)."

    rollback_token = f"rb-{uuid.uuid4().hex[:16]}"
    try:
        audit = _append_audit_entry(
            db,
            ap_id=ap_id,
            rf_domain=domain,
            action=action,
            current_value=current_value,
            recommended_value=recommended_value,
            audit_status=commit_status,
            rollback_token=rollback_token,
            operator=_audit_actor(principal, request.operator),
            reason=rec.reason if rec else "Manual planner commit request",
            guardrails=guardrails,
            prev_snapshot=prev_snapshot_dict,
            new_snapshot=new_snapshot_dict,
            is_emergency=request.is_emergency,
        )
        db.commit()
    except Exception:
        db.rollback()
        if sim is not None and prev_snapshot_dict is not None:
            SimulatedControllerAdapter(sim).restore_config(ap_id, APConfigSnapshot(**prev_snapshot_dict))
        raise
    db.refresh(audit)
    PLANNER_COMMITS_TOTAL.labels(status=commit_status).inc()

    return PlannerCommitResponse(
        commit_id=audit.id,
        rollback_token=rollback_token,
        status=commit_status,
        message=message,
        applied_action={
            "ap_id": ap_id,
            "action": action,
            "current_value": current_value,
            "recommended_value": recommended_value,
            "dry_run": request.dry_run,
            "applied_to_twin": new_snapshot_dict is not None,
        },
        guardrails=guardrails,
        audit={
            "operator": audit.operator,
            "timestamp": audit.timestamp,
            "source_recommendation_id": rec.id if rec else None,
            "prev_hash": audit.prev_hash,
            "entry_hash": audit.entry_hash,
            "ab_arm": arm,
        },
    )


@router.post("/planner/rollback", response_model=RollbackResponse, tags=["planner"])
@_serialized_change
def rollback_plan(
    request: RollbackRequest,
    http_request: Request = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("operator")),
):
    """Idempotent rollback restoring prior AP config snapshot with 404/409 guards."""
    if http_request is not None:
        _rate_limit_mutation(http_request)

    audit = (
        db.query(PlannerAudit)
        .filter(PlannerAudit.rollback_token == request.rollback_token)
        .order_by(PlannerAudit.timestamp.desc())
        .first()
    )
    if not audit:
        raise HTTPException(status_code=404, detail="Rollback token not found in audit log")
    if audit.status != "committed":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot rollback entry with status '{audit.status}' (only 'committed' entries are reversible)",
        )
    if audit.rolled_back_by_token:
        raise HTTPException(
            status_code=409,
            detail=f"Token already rolled back by '{audit.rolled_back_by_token}'",
        )

    restored_to_twin = False
    sim = _get_simulator()
    if sim is not None and audit.prev_snapshot:
        current = SimulatedControllerAdapter(sim).get_config(audit.ap_id)
        if audit.new_snapshot and (not current or current.to_dict() != audit.new_snapshot):
            raise HTTPException(409, "Radio has changed since this commit. Review the latest audit entry.")
        snap = APConfigSnapshot(**audit.prev_snapshot)
        restored_to_twin = SimulatedControllerAdapter(sim).restore_config(audit.ap_id, snap)
        if not restored_to_twin:
            raise HTTPException(409, "AP unavailable for restoration")

    rb_token = f"rb-{uuid.uuid4().hex[:16]}"
    try:
        rb_entry = _append_audit_entry(
            db,
            ap_id=audit.ap_id,
            rf_domain=audit.rf_domain or "floor-1",
            action=f"ROLLBACK_{audit.action}",
            current_value=audit.recommended_value,
            recommended_value=audit.current_value,
            audit_status="rolled_back",
            rollback_token=rb_token,
            operator=_audit_actor(_principal, request.operator),
            reason=f"Rollback of commit {audit.id} via token {request.rollback_token}",
            guardrails=audit.guardrails or [],
            prev_snapshot=audit.new_snapshot,
            new_snapshot=audit.prev_snapshot,
        )
        audit.rolled_back_by_token = rb_token
        db.commit()
    except Exception:
        db.rollback()
        if restored_to_twin and current:
            SimulatedControllerAdapter(sim).restore_config(current.ap_id, current)
        raise
    PLANNER_ROLLBACKS_TOTAL.labels(source="operator").inc()

    return RollbackResponse(
        status="rolled_back",
        message="Rollback executed and audited." if restored_to_twin else "Rollback recorded in audit log.",
        rollback_token=rb_entry.rollback_token,
        restored_config={
            "ap_id": audit.ap_id,
            "restored_value": audit.current_value,
            "previous_applied_value": audit.recommended_value,
            "restored_to_twin": restored_to_twin,
        },
    )


@router.get("/planner/audit", response_model=AuditHistoryResponse, tags=["planner"])
def get_planner_audit(
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    """Return tamper-evident audit timeline and SHA-256 chain verification status."""
    all_entries = db.query(PlannerAudit).order_by(PlannerAudit.id.asc()).all()
    valid, broken_id, detail = verify_audit_chain(all_entries)
    latest = list(reversed(all_entries))[:limit]
    return AuditHistoryResponse(
        chain_valid=valid,
        broken_entry_id=broken_id,
        detail=detail,
        entries=latest,
    )


# ── Metrics (Appendix A KPIs) ────────────────────────────────────────────────
@router.get("/metrics", response_model=MetricsResponse, tags=["metrics"])
def get_metrics(
    ap_id: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=5000),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    ap_id = _query_string(ap_id)
    limit = _query_int(limit, 500)
    query = db.query(Telemetry)
    if ap_id:
        query = query.filter(Telemetry.ap_id == ap_id)
    rows = query.order_by(Telemetry.timestamp.desc(), Telemetry.id.desc()).limit(limit).all()

    ap_ids = sorted({row.ap_id for row in rows})
    retry_values = [row.retry_rate for row in rows]
    ul_per_values = [
        row.uplink_per if row.uplink_per is not None else min(1.0, row.retry_rate * 1.25)
        for row in rows
    ]
    edge_tpts = [row.throughput_mbps for row in rows if row.throughput_mbps is not None and -70.0 <= row.rssi <= -65.0]
    latency_values = [row.latency_ms for row in rows if row.latency_ms is not None]
    throughput_values = [row.throughput_mbps for row in rows if row.throughput_mbps is not None]
    qoe_values = [row.qoe_score for row in rows if row.qoe_score is not None]
    sinr_values = [row.sinr_db for row in rows if row.sinr_db is not None]
    airtime_costs = [row.sensing_airtime_percent for row in rows if row.sensing_airtime_percent is not None]

    day_cutoff = utcnow() - datetime.timedelta(hours=24)
    churn_count = (
        db.query(PlannerAudit)
        .filter(PlannerAudit.status == "committed", PlannerAudit.timestamp >= day_cutoff)
        .count()
    )
    total_ap_count = max(1, db.query(func.count(func.distinct(Telemetry.ap_id))).scalar() or len(ap_ids) or 1)
    config_churn = churn_count / total_ap_count

    sim = _get_simulator()
    if airtime_costs:
        sensing_airtime = float(_mean(airtime_costs) or 0.0)
    elif sim is not None:
        sensing_airtime = sim.sensing_scheduler.sensing_airtime_budget_percent()
    else:
        sensing_airtime = 0.0

    sp = load_slo_policy()
    by_ap = []
    for current_ap_id in ap_ids:
        ap_rows = [row for row in rows if row.ap_id == current_ap_id]
        by_ap.append(
            {
                "ap_id": current_ap_id,
                "ssid_role": ap_rows[0].ssid_role if ap_rows else "default",
                "samples": len(ap_rows),
                "avg_qoe": round(_mean([r.qoe_score for r in ap_rows if r.qoe_score is not None]) or 0.0, 2),
                "p95_retry_rate": round(_percentile([r.retry_rate for r in ap_rows], 0.95) or 0.0, 4),
                "p95_latency_ms": round(_percentile([r.latency_ms for r in ap_rows if r.latency_ms is not None], 0.95) or 0.0, 2),
                "avg_throughput_mbps": round(_mean([r.throughput_mbps for r in ap_rows if r.throughput_mbps is not None]) or 0.0, 2),
                "latest_channel": ap_rows[0].channel if ap_rows else None,
            }
        )

    by_role: Dict[str, Any] = {}
    roles = sorted({row.ssid_role or "default" for row in rows})
    for role in roles:
        role_rows = [r for r in rows if (r.ssid_role or "default") == role]
        by_role[role] = {
            "samples": len(role_rows),
            "p95_retry_rate": round(_percentile([r.retry_rate for r in role_rows], 0.95) or 0.0, 4),
            "p95_latency_ms": round(_percentile([r.latency_ms for r in role_rows if r.latency_ms is not None], 0.95) or 0.0, 2),
            "avg_qoe": round(_mean([r.qoe_score for r in role_rows if r.qoe_score is not None]) or 0.0, 2),
        }

    p95_retry = _percentile(retry_values, 0.95) or 0.0
    p95_ul_per = _percentile(ul_per_values, 0.95) or 0.0
    fleet = {
        "avg_qoe": round(_mean(qoe_values) or 0.0, 2),
        "p95_retry_rate": round(p95_retry, 4),
        "p95_uplink_per": round(p95_ul_per, 4),
        "p95_latency_ms": round(_percentile(latency_values, 0.95) or 0.0, 2),
        "avg_throughput_mbps": round(_mean(throughput_values) or 0.0, 2),
        "edge_client_median_throughput_mbps": round(_percentile(edge_tpts, 0.50) or 0.0, 2),
        "p90_sinr_db": round(_percentile(sinr_values, 0.90) or 0.0, 2),
        "config_churn_per_ap_day": round(config_churn, 4),
        "sensing_airtime_cost_percent": round(sensing_airtime, 4),
    }

    return MetricsResponse(
        generated_at=utcnow(),
        sample_count=len(rows),
        ap_count=len(ap_ids),
        fleet=fleet,
        by_ap=by_ap,
        by_role=by_role,
        slo_attainment={
            "p95_retries_below_8_percent": p95_retry <= sp.fleet.p95_retry_rate_max,
            "p95_uplink_per_below_12_percent": p95_ul_per <= sp.fleet.p95_uplink_per_max,
            "sensing_airtime_below_2_percent": sensing_airtime < sp.fleet.sensing_airtime_max_percent,
            "config_churn_lte_0_2_per_ap_day": config_churn <= sp.fleet.config_churn_max_per_ap_day,
        },
    )


# ── Simulator & Event Loop Controls ──────────────────────────────────────────
@router.post("/simulator/trigger", tags=["simulator"])
def trigger_simulator(
    http_request: Request,
    _principal: Principal = Depends(require_role("operator")),
):
    _rate_limit_mutation(http_request)
    sim = _get_simulator()
    if not sim:
        raise HTTPException(status_code=503, detail="Simulator is not active or initialized.")
    sim.step()
    return {"status": "Success", "message": "Simulation step triggered successfully."}


@router.get("/simulator/loops", tags=["simulator"])
def get_multi_timescale_loops(
    _principal: Principal = Depends(require_role("viewer")),
):
    """Inspect fast/slow/event loop timestamps and live AP states."""
    sim = _get_simulator()
    if not sim:
        raise HTTPException(status_code=503, detail="Simulator is not active.")
    return {**sim.loop_status(), "environment": os.getenv("RRM_ENV", "development"),
            "role": _principal.role, "scenarios": ScenarioEngine.SCENARIO_NAMES}


@router.get("/scenario/history", response_model=List[ScenarioEventResponse], tags=["simulator"])
def get_scenario_history(
    ap_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    query = db.query(ScenarioEvent)
    if ap_id:
        query = query.filter(ScenarioEvent.ap_id == ap_id)
    return query.order_by(ScenarioEvent.start_time.desc(), ScenarioEvent.id.desc()).limit(limit).all()


@router.post("/scenario/set", tags=["simulator"])
def set_scenario(
    http_request: Request,
    ap_id: str = Query(...),
    scenario_name: str = Query(...),
    duration_seconds: int = Query(120, ge=15, le=1800),
    _principal: Principal = Depends(require_role("operator")),
):
    _rate_limit_mutation(http_request)
    sim = _get_simulator()
    if not sim:
        raise HTTPException(status_code=503, detail="Simulator is not active.")
    try:
        sim.force_scenario(ap_id, scenario_name, duration_seconds=duration_seconds)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    sim.step()
    return {
        "status": "Success",
        "message": f"Scenario '{scenario_name}' forced on {ap_id} for {duration_seconds}s",
    }


# ── Sensing Scheduler (Read-Only GET + Explicit POST observe) ────────────────
@router.get("/sensing/schedule", response_model=SensingScheduleResponse, tags=["sensing"])
def get_sensing_schedule(
    _principal: Principal = Depends(require_role("viewer")),
):
    """Pure read-only D-UCB1 channel dwell schedule (never mutates state on GET)."""
    from src.analytics.sensing_scheduler import MultiArmedBanditScheduler

    sim = _get_simulator()
    scheduler = sim.sensing_scheduler if sim is not None else MultiArmedBanditScheduler()
    decision = scheduler.peek_next()
    return SensingScheduleResponse(
        selected_channel=decision.selected_channel,
        dwell_ms=decision.dwell_ms,
        ucb_score=decision.ucb_score,
        reason=decision.reason,
        arm_stats=decision.arm_stats,
        sensing_airtime_budget_percent=decision.sensing_airtime_budget_percent,
    )


@router.post("/sensing/observe", response_model=SensingScheduleResponse, tags=["sensing"])
def observe_sensing_scan(
    body: SensingObserveRequest,
    _principal: Principal = Depends(require_role("operator")),
):
    """Record a scan outcome into the live D-UCB1 sensing scheduler."""
    sim = _get_simulator()
    if sim is None:
        raise HTTPException(status_code=503, detail="Simulator is not active.")
    sim.sensing_scheduler.observe(
        body.channel,
        body.busy_fraction,
        body.interferer_count,
        dwell_ms=body.dwell_ms,
        dfs_cac_completed=body.dfs_cac_completed,
    )
    decision = sim.sensing_scheduler.peek_next()
    return SensingScheduleResponse(
        selected_channel=decision.selected_channel,
        dwell_ms=decision.dwell_ms,
        ucb_score=decision.ucb_score,
        reason=decision.reason,
        arm_stats=decision.arm_stats,
        sensing_airtime_budget_percent=decision.sensing_airtime_budget_percent,
    )


# ── ML Classifier (Cached Read + Admin Retrain) ──────────────────────────────
@router.get("/classifier/metrics", response_model=ClassifierMetricsResponse, tags=["ml"])
def get_classifier_metrics(
    _principal: Principal = Depends(require_role("viewer")),
):
    """Return cached held-out test metrics from the persisted TinyML-scale MLP (<1 ms)."""
    try:
        return ClassifierMetricsResponse(**get_cached_classifier_metrics().to_dict())
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/classifier/predict", response_model=PredictionResult, tags=["ml"])
def predict_snapshot(body: FFTRequest, request: Request, _principal: Principal = Depends(require_role("viewer"))):
    """Power samples in ascending frequency order over a half-open MHz interval."""
    _rate_limit_mutation(request)
    center = channel_to_freq_mhz(body.channel)
    start = center - body.bandwidth_mhz / 2
    spacing = body.bandwidth_mhz / len(body.bins)
    snapshot = SpectrumSnapshot(
        channel=body.channel, center_freq_mhz=center, bandwidth_mhz=body.bandwidth_mhz,
        bins=[FFTBin(start + i * spacing, power) for i, power in enumerate(body.bins)],
        noise_floor_dbm=body.noise_floor_dbm,
    )
    return get_classifier().predict_detailed(extract_fft_features(snapshot)).to_dict()


@router.post("/classifier/retrain", response_model=ClassifierMetricsResponse, tags=["ml"])
def retrain_classifier(
    _principal: Principal = Depends(require_role("admin")),
):
    model = get_classifier(force_retrain=True)
    assert model.metrics is not None
    return ClassifierMetricsResponse(**model.metrics.to_dict())


# ── Bayesian Optimization (Real Physics Simulator Objective) ─────────────────
@router.post("/optimizer/bo", response_model=BayesianOptimizationResponse, tags=["ml"])
def run_bayesian_optimizer(
    body: Optional[BayesianOptimizationRequest] = Body(default=None),
    iterations: Optional[int] = Query(None, ge=4, le=40),
    _principal: Principal = Depends(require_role("operator")),
):
    """Run stable Cholesky GP + EI Bayesian Optimization over AP parameters."""
    req = body or BayesianOptimizationRequest()
    n_iter = iterations if iterations is not None else req.iterations
    bo = SimpleBayesianOptimizer(max_width_mhz=req.max_width_mhz)
    if req.use_simulator:
        result = bo.optimize(
            lambda p: simulator_qoe_objective(
                p,
                channel=req.channel,
                scenario_name=req.scenario_name,
                seed=req.seed,
            ),
            n_iterations=n_iter,
            seed=req.seed,
            objective_source="physics_telemetry_simulator",
        )
    else:
        result = bo.optimize(
            default_qoe_objective,
            n_iterations=n_iter,
            seed=req.seed,
            objective_source="analytical_fixture",
        )
    d = result.to_dict()
    return BayesianOptimizationResponse(**d)


# ── Global Graph Coloring Planner ────────────────────────────────────────────
@router.get("/planner/global", response_model=GlobalPlanResponse, tags=["planner"])
def global_channel_plan(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    rows = _latest_telemetry_by_ap(db)
    if not rows:
        raise HTTPException(status_code=404, detail="No telemetry available for global planning")
    sim = _get_simulator()
    positions = sim.get_ap_positions() if sim is not None else {}
    gp = load_guardrail_policy()
    telemetry_dicts = []
    adapter = SimulatedControllerAdapter(sim) if sim else None
    for row in rows:
        cfg = adapter.get_config(row.ap_id) if adapter else None
        telemetry_dicts.append({
            "ap_id": row.ap_id,
            "channel": cfg.channel if cfg else row.channel,
            "freq_mhz": cfg.freq_mhz if cfg else row.freq_mhz,
            "channel_width": cfg.channel_width if cfg else row.channel_width or 20,
            "tx_power": cfg.tx_power_dbm if cfg else row.tx_power or 18.0,
        })
    proposal = InterferenceGraphPlanner.propose_from_telemetry(
        telemetry_dicts,
        ap_positions=positions,
        allowed_5g=gp.regulatory.allowed_5g_channels,
    )
    return GlobalPlanResponse(**proposal.to_dict())


# ── Persisted A/B Experiments with Statistical Testing ───────────────────────
@router.get("/experiments/ab", response_model=ABExperimentResponse, tags=["experiments"])
def get_ab_experiment(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("viewer")),
):
    mgr = _get_ab_manager(db)
    ap_ids = [row[0] for row in db.query(Telemetry.ap_id).distinct().all()]
    state = mgr.assign(ap_ids)
    metrics = get_metrics(db=db, _principal=_principal)
    ctrl_set = set(state.arms["control"].ap_ids)
    treat_set = set(state.arms["treatment"].ap_ids)
    raw_rows = db.query(Telemetry.ap_id, Telemetry.qoe_score).order_by(Telemetry.id.desc()).limit(500).all()
    raw_by_arm = {
        "control": [float(q) for aid, q in raw_rows if aid in ctrl_set and q is not None],
        "treatment": [float(q) for aid, q in raw_rows if aid in treat_set and q is not None],
    }
    state = mgr.compare_metrics(state, metrics.by_ap, raw_samples_by_arm=raw_by_arm)
    return ABExperimentResponse(**state.to_dict())


@router.post("/experiments/ab/toggle", tags=["experiments"])
@_serialized_change
def toggle_ab_experiment(
    http_request: Request,
    enabled: bool = Query(...),
    treatment_fraction: float = Query(0.5, ge=0.0, le=1.0),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role("operator")),
):
    _rate_limit_mutation(http_request)
    with _ab_lock:
        rec = (
            db.query(ABExperimentRecord)
            .filter(ABExperimentRecord.experiment_id == DEFAULT_EXPERIMENT_ID)
            .first()
        )
        if not rec:
            rec = ABExperimentRecord(
                experiment_id=DEFAULT_EXPERIMENT_ID,
                enabled=enabled,
                treatment_fraction=treatment_fraction,
            )
            db.add(rec)
        else:
            rec.enabled = enabled
            rec.treatment_fraction = treatment_fraction
            rec.updated_at = utcnow()
        db.commit()
    return {"experiment_id": DEFAULT_EXPERIMENT_ID, "enabled": enabled, "treatment_fraction": treatment_fraction}


# ── Policies ─────────────────────────────────────────────────────────────────
@router.get("/policies/merged/guardrails", tags=["policies"])
def get_merged_guardrails(
    _principal: Principal = Depends(require_role("viewer")),
):
    return get_guardrail_defaults()


@router.get("/policies", response_model=PolicyListResponse, tags=["policies"])
def get_policies(
    _principal: Principal = Depends(require_role("viewer")),
):
    return PolicyListResponse(policies=list_policies())


@router.get("/policies/{name}", response_model=PolicyDetailResponse, tags=["policies"])
def get_policy(
    name: str,
    _principal: Principal = Depends(require_role("viewer")),
):
    try:
        content = load_policy(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return PolicyDetailResponse(name=name, content=content)


@router.put("/policies/{name}", response_model=PolicyDetailResponse, tags=["policies"])
@_serialized_change
def update_policy(
    name: str,
    body: PolicyUpdateRequest,
    _principal: Principal = Depends(require_role("admin")),
):
    try:
        save_policy(name, body.content)
        content = load_policy(name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return PolicyDetailResponse(name=name, content=content)


# ── Offline Replay & Background Jobs ─────────────────────────────────────────
@router.post("/replay/run", response_model=ReplayReportResponse, tags=["replay"])
def run_offline_replay(
    body: Optional[ReplayRunRequest] = Body(default=None),
    hours: Optional[float] = Query(None, ge=0.25, le=168.0),
    apply_policy: Optional[bool] = Query(None),
    num_aps: Optional[int] = Query(None, ge=1, le=10),
    async_job: Optional[bool] = Query(None),
    _principal: Principal = Depends(require_role("operator")),
):
    """Run true dual-twin counterfactual replay (sync or async 202 job)."""
    from src.analytics.replay_harness import run_replay, save_report

    req = body or ReplayRunRequest()
    eff_hours = hours if hours is not None else req.hours
    eff_policy = apply_policy if apply_policy is not None else req.apply_policy
    eff_aps = num_aps if num_aps is not None else req.num_aps
    eff_async = async_job if async_job is not None else req.async_job

    def _exec() -> Dict[str, Any]:
        report = run_replay(hours=eff_hours, num_aps=eff_aps, apply_policy=eff_policy, seed=req.seed)
        path = save_report(report)
        return {"report_path": str(path), "summary": report.to_dict()}

    if eff_async or eff_hours > 24.0:
        job_id = submit_job(
            "replay",
            {"hours": eff_hours, "apply_policy": eff_policy, "num_aps": eff_aps, "seed": req.seed},
            _exec,
        )
        return JSONResponse(
            status_code=202,
            content={"job_id": job_id, "status": "queued", "report_path": None, "summary": None},
        )

    out = _exec()
    return ReplayReportResponse(report_path=out["report_path"], status="completed", summary=out["summary"])


@router.get("/jobs", response_model=List[JobResponse], tags=["jobs"])
def get_jobs_list(
    limit: int = Query(20, ge=1, le=100),
    _principal: Principal = Depends(require_role("viewer")),
):
    return [JobResponse(**j) for j in list_jobs(limit=limit)]


@router.get("/jobs/{job_id}", response_model=JobResponse, tags=["jobs"])
def get_job_status(
    job_id: str,
    _principal: Principal = Depends(require_role("viewer")),
):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return JobResponse(**job)


# ── Server-Sent Events Live Stream ───────────────────────────────────────────
@router.get("/stream", tags=["stream"])
async def sse_stream(request: Request, _principal: Principal = Depends(require_role("viewer"))):
    """Push live telemetry & rollback events to the React dashboard via SSE."""
    sim = _get_simulator()
    if sim is None:
        raise HTTPException(status_code=503, detail="Simulator is not active.")
    sub_queue = sim.subscribe()

    async def event_generator():
        try:
            yield "event: connected\ndata: {\"status\":\"ok\"}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = sub_queue.get_nowait()
                    yield f"event: {msg['event']}\ndata: {json.dumps(msg['data'])}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
                    await asyncio.sleep(1.0)
        finally:
            sim.unsubscribe(sub_queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
