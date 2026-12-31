"""Structured JSON logging, request correlation IDs, and Prometheus metrics."""

from __future__ import annotations

import contextvars
import json
import logging
from datetime import datetime, timezone

from prometheus_client import Counter, Gauge, Histogram

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

# Operational Prometheus metrics (served on /ops/metrics; distinct from business KPI /api/v1/metrics)
HTTP_REQUESTS_TOTAL = Counter(
    "rrm_http_requests_total",
    "Total HTTP requests handled by FastAPI",
    ["method", "path", "status"],
)
HTTP_REQUEST_DURATION = Histogram(
    "rrm_http_request_duration_seconds",
    "HTTP request latency histogram",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
SIMULATOR_TICK_DURATION = Histogram(
    "rrm_simulator_tick_duration_seconds",
    "Background simulator step execution time",
)
SIMULATOR_LAST_TICK_TS = Gauge(
    "rrm_simulator_last_tick_timestamp_seconds",
    "Unix timestamp of the last completed simulator tick",
)
ALERTS_FIRED_TOTAL = Counter(
    "rrm_alerts_fired_total",
    "Alerts emitted by EWMA/CUSUM change detection",
    ["alert_type"],
)
PLANNER_COMMITS_TOTAL = Counter(
    "rrm_planner_commits_total",
    "Planner commit decisions grouped by status",
    ["status"],
)
PLANNER_ROLLBACKS_TOTAL = Counter(
    "rrm_planner_rollbacks_total",
    "Planner rollbacks grouped by trigger source",
    ["source"],
)
JOB_QUEUE_DEPTH = Gauge(
    "rrm_background_jobs_active",
    "Number of queued or running background jobs",
)


class StructuredJSONFormatter(logging.Formatter):
    """Compact JSON log formatter with request correlation ID."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get(),
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, separators=(",", ":"))


def configure_logging(json_logs: bool = False, level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler()
        root.addHandler(handler)
    formatter = (
        StructuredJSONFormatter()
        if json_logs
        else logging.Formatter("%(asctime)s [%(levelname)s] %(name)s [req=%(request_id)s]: %(message)s")
    )
    for handler in root.handlers:
        handler.setFormatter(formatter)

        class _ReqIdFilter(logging.Filter):
            def filter(self, record: logging.LogRecord) -> bool:
                record.request_id = request_id_var.get()
                return True

        handler.filters = [f for f in handler.filters if not isinstance(f, _ReqIdFilter)]
        handler.addFilter(_ReqIdFilter())
