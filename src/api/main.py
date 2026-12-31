"""FastAPI application entrypoint for RRM-Plus modular monolith."""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from src.analytics.interference_classifier import get_classifier
from src.api.routes import router
from src.database.connection import engine, init_db
from src.jobs import reconcile_stale_jobs
from src.observability import (
    HTTP_REQUEST_DURATION,
    HTTP_REQUESTS_TOTAL,
    configure_logging,
    request_id_var,
)
from src.security import _jwt_secret
from src.simulator.generator import BackgroundSimulator

load_dotenv()
configure_logging(
    json_logs=os.getenv("RRM_JSON_LOGS", "false").lower() == "true",
    level=os.getenv("RRM_LOG_LEVEL", "INFO"),
)
logger = logging.getLogger("RRM.API")

API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", 8000))
MAX_BODY_BYTES = int(os.getenv("RRM_MAX_BODY_BYTES", str(1024 * 1024)))


def _cors_origins() -> list[str]:
    configured = os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    )
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


app_simulator = None
simulator_thread = None
stop_simulator_event = threading.Event()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global app_simulator, simulator_thread, stop_simulator_event
    logger.info("Initializing database, loading classifier artifact, starting simulator...")
    _jwt_secret()
    init_db()
    logger.info("Recovered %d interrupted jobs", reconcile_stale_jobs())
    # Warm persisted ML artifact once on startup (never inside GET request handlers)
    get_classifier()

    if os.getenv("RRM_DISABLE_BACKGROUND_SIM", "false").lower() != "true":
        app_simulator = BackgroundSimulator()
        stop_simulator_event.clear()
        simulator_thread = threading.Thread(
            target=app_simulator.run_loop,
            args=(stop_simulator_event,),
            daemon=True,
            name="SimulatorWorker",
        )
        simulator_thread.start()
        logger.info("Background simulator worker thread started.")

    try:
        yield
    finally:
        logger.info("Stopping background simulator thread...")
        stop_simulator_event.set()
        if simulator_thread:
            simulator_thread.join(timeout=5)
        app_simulator = simulator_thread = None
    logger.info("Shutdown lifecycle complete.")


app = FastAPI(
    title="RRM-Plus — Client-Centric Wi-Fi RRM API",
    description=(
        "Production-structured modular monolith implementing closed-loop client-aware Wi-Fi RRM "
        "(Arista H4 TechMeet14): D-UCB1 sensing, persisted TinyML-scale FFT classifier, EWMA/CUSUM "
        "change detection, GP Bayesian Optimization, spatial graph coloring, policy-enforced guardrails, "
        "SHA-256 hash-chained audit logs, auto-rollback watchdog, and dual-twin counterfactual replay."
    ),
    version="2.0.0",
    lifespan=lifespan,
)

# Explicit CORS allow-list (no wildcard methods/headers)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID"],
)


@app.middleware("http")
async def security_and_observability_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    token = request_id_var.set(req_id)
    start = time.perf_counter()

    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_BODY_BYTES:
        request_id_var.reset(token)
        return JSONResponse(
            status_code=413,
            content={"type": "about:blank", "title": "Payload Too Large", "status": 413},
        )

    try:
        response = await call_next(request)
    finally:
        elapsed = time.perf_counter() - start
        request_id_var.reset(token)

    route_path = getattr(request.scope.get("route"), "path", request.url.path)
    HTTP_REQUESTS_TOTAL.labels(request.method, route_path, str(response.status_code)).inc()
    HTTP_REQUEST_DURATION.labels(request.method, route_path).observe(elapsed)
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.exception_handler(HTTPException)
async def problem_json_handler(request: Request, exc: HTTPException):
    """Consistent RFC-7807-style error responses preserving FastAPI 'detail'."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "type": "about:blank",
            "title": f"HTTP {exc.status_code}",
            "status": exc.status_code,
            "detail": exc.detail,
            "instance": request.url.path,
            "request_id": request_id_var.get(),
        },
    )


@app.get("/", tags=["operations"])
def read_root():
    return {
        "project": "RRM-Plus Client-Aware Wi-Fi RRM",
        "version": "2.0.0",
        "api_v1_prefix": "/api/v1",
        "docs_url": "/docs",
        "ops_metrics": "/ops/metrics",
        "health": {"live": "/health/live", "ready": "/health/ready", "legacy": "/health"},
    }


@app.get("/health/live", tags=["operations"])
def liveness_check():
    return {"status": "ok"}


@app.get("/health/ready", tags=["operations"])
def readiness_check():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Readiness check DB failure")
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "database": "unavailable"},
        )
    clf = get_classifier()
    sim_state = "running" if simulator_thread and simulator_thread.is_alive() else "stopped"
    return {
        "status": "ok",
        "database": "ok",
        "simulator": sim_state,
        "classifier_loaded": clf.metrics is not None,
    }


@app.get("/health", tags=["operations"])
def health_check():
    """Backward-compatible combined liveness + readiness endpoint."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check failed while checking database connectivity")
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "database": "unavailable", "simulator": "unknown"},
        )
    simulator_state = "running" if simulator_thread and simulator_thread.is_alive() else "stopped"
    return {"status": "ok", "database": "ok", "simulator": simulator_state}


@app.get("/ops/metrics", tags=["operations"])
def prometheus_metrics():
    """Prometheus operational metrics (distinct from business KPI /api/v1/metrics)."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# Primary versioned API
app.include_router(router, prefix="/api/v1")
# Backward-compatible unversioned aliases (hidden from OpenAPI to avoid clutter)
app.include_router(router, include_in_schema=False)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("src.api.main:app", host=API_HOST, port=API_PORT, reload=True)
