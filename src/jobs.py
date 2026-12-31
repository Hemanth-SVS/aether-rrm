"""Lightweight DB-backed background job runner for replays and heavy BO runs."""

from __future__ import annotations

import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from src.database.connection import SessionLocal
from src.database.models import ReplayJob
from src.observability import JOB_QUEUE_DEPTH
from src.time_utils import utcnow

logger = logging.getLogger("RRM.Jobs")

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rrm-job")
_active_lock = threading.Lock()
_active_count = 0


def _update_gauge(delta: int) -> None:
    global _active_count
    with _active_lock:
        _active_count = max(0, _active_count + delta)
        JOB_QUEUE_DEPTH.set(_active_count)


def reconcile_stale_jobs() -> int:
    """Recover interrupted jobs before the single simulator process accepts work."""
    with SessionLocal() as db:
        count = db.query(ReplayJob).filter(ReplayJob.status.in_(("queued", "running"))).update(
            {"status": "failed", "error": "Interrupted by server restart", "finished_at": utcnow()},
            synchronize_session=False,
        )
        db.commit()
        return count


def submit_job(
    job_type: str,
    params: Dict[str, Any],
    fn: Callable[[], Dict[str, Any]],
) -> str:
    """Persist a queued job row and execute ``fn`` on the bounded thread pool."""
    job_id = f"job-{uuid.uuid4().hex[:12]}"
    db = SessionLocal()
    try:
        db.add(
            ReplayJob(
                job_id=job_id,
                job_type=job_type,
                status="queued",
                params=params,
                created_at=utcnow(),
            )
        )
        db.commit()
    finally:
        db.close()

    _update_gauge(1)

    def _runner() -> None:
        session = SessionLocal()
        try:
            row = session.query(ReplayJob).filter(ReplayJob.job_id == job_id).first()
            if row:
                row.status = "running"
                session.commit()
            result = fn()
            row = session.query(ReplayJob).filter(ReplayJob.job_id == job_id).first()
            if row:
                row.status = "completed"
                row.result = result
                row.finished_at = utcnow()
                session.commit()
        except Exception as exc:
            session.rollback()
            logger.exception("Background job %s failed", job_id)
            row = session.query(ReplayJob).filter(ReplayJob.job_id == job_id).first()
            if row:
                row.status = "failed"
                row.error = str(exc)
                row.finished_at = utcnow()
                session.commit()
        finally:
            session.close()
            _update_gauge(-1)

    _executor.submit(_runner)
    return job_id


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        row = db.query(ReplayJob).filter(ReplayJob.job_id == job_id).first()
        if not row:
            return None
        return {
            "job_id": row.job_id,
            "job_type": row.job_type,
            "status": row.status,
            "params": row.params,
            "result": row.result,
            "error": row.error,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        }
    finally:
        db.close()


def list_jobs(limit: int = 20) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        rows = db.query(ReplayJob).order_by(ReplayJob.created_at.desc()).limit(limit).all()
        return [
            {
                "job_id": row.job_id,
                "job_type": row.job_type,
                "status": row.status,
                "params": row.params,
                "error": row.error,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "finished_at": row.finished_at.isoformat() if row.finished_at else None,
            }
            for row in rows
        ]
    finally:
        db.close()
