# RRM-Plus Interview Guide

## Positioning

RRM-Plus is a simulation-first networking and systems project, not a live controller. It models how an enterprise Wi-Fi RRM system could combine AP, client, and spectrum evidence to explain service degradation and propose conservative actions.

## Problem Statement

Enterprise Wi-Fi management is often AP-centric: an access point can report channel utilization and retries, but those measurements may miss short-lived non-Wi-Fi interference and may not explain why one client has poor service while others are fine. The brief proposes an additional sensing radio, client-view measurements, safe optimization, and a closed-loop response. The hard part is not simply picking a quiet channel; it is making a useful change from incomplete, noisy evidence without causing roaming disruption, regulatory violations, or configuration churn.

This project models that problem with synthetic data. It demonstrates the telemetry and decision workflow, but it does not read a physical sensing radio or configure real APs.

## Resume Bullet

Designed and built RRM-Plus, a simulation-first client-aware Wi-Fi RRM prototype that models RF/MAC/QoE telemetry, detects changes with EWMA/CUSUM, and exposes explainable, guardrailed recommendations through FastAPI and React; added SQLAlchemy persistence, API contracts, replay analytics, and 67 automated tests.

## 60-Second Explanation

Enterprise Wi-Fi is hard to optimize from AP-side counters alone: transient interference and different client conditions can be hidden in aggregate measurements. I built a simulation-first RRM prototype around that problem. A digital twin models indoor propagation, Wi-Fi PHY/MAC behavior, clients, interference, and QoE. The simulator persists telemetry; EWMA/CUSUM plus hysteresis detect changes; diagnosis ranks likely causes and explainable actions. A separate planner checks confidence, cooldown, channel, width, and power guardrails, then records a dry-run/demo decision for audit and rollback. FastAPI exposes the contracts and a React dashboard shows the causal chain. The data and radio are simulated, and no real AP configuration is changed.

## How I Built It

1. **Started with a causal model.** Modeled propagation and client movement, then derived RSSI/SNR, PHY rate, retries, airtime, throughput, latency, and QoE. Scenario inputs make weak coverage, congestion, and interference repeatable.
2. **Added a telemetry pipeline.** A background simulator advances AP/client state and stores each cycle through SQLAlchemy. Unit and end-to-end tests check the physics and persistence path.
3. **Added detection and diagnosis.** EWMA catches abrupt deviations, CUSUM catches sustained shifts, and hysteresis/cooldowns reduce alarm flapping. A diagnostic engine ranks likely causes and explainable actions.
4. **Separated advice from control.** FastAPI exposes proposals; guardrails validate them before an audited dry-run/demo commit. This boundary prevents recommendations from silently changing an AP.
5. **Added the operator interface and experiments.** React displays telemetry, alerts, QoE, and recommendations. Separate prototype endpoints demonstrate sensing scheduling, synthetic classification, optimization, graph planning, A/B assignment, and replay.
6. **Verified the workflow.** The test script runs Python tests, frontend lint, and a production build. Local API and dashboard smoke checks verify the services start and return data.

The sensing scheduler, classifier, optimizer, graph planner, and A/B manager are prototype analytics, not a trained or live AP control loop. Explain each as a demonstrable algorithm, not a production deployment.

The current seeded 24-hour replay (3 simulated APs, 720 steps) moves mean QoE from 72.94 to 73.07 (+0.18%). P95 retries remain about 30.7%, above the 8% SLO. Present this as an evaluation result and a limitation, not a claimed KPI win.

## Four-Minute Demo

1. Set up once with `scripts/setup.ps1`; run `scripts/start-core.ps1` and `scripts/start-frontend.ps1` in separate terminals.
2. Open the dashboard and identify AP health, alerts, QoE, and recommendations.
3. Trigger `Microwave Burst` or `Weak Signal Corner` through `/scenario/set`; follow the change in telemetry and diagnosis.
4. Inspect `/sensing`, `/client_view`, `/classifier/metrics`, and `/sensing/schedule` in FastAPI docs.
5. Call `/planner/propose`, explain passed/blocked guardrails, and use a dry-run `/planner/commit`. Finish with `/metrics` and `/health`.

Be clear that commit/rollback are audit demonstrations, and the next step is recorded controller data plus a read-only AP adapter, not immediate autonomous changes.

## Likely Questions

**Why start with simulation?** Real AP telemetry and safe access to a live WLAN are not available in this project. A deterministic digital twin makes the causal pipeline testable before hardware integration. Simulated gains do not prove field gains.

**Why EWMA and CUSUM?** EWMA responds to recent movement, while CUSUM accumulates smaller persistent shifts. Hysteresis requires repeated evidence and applies cooldowns to reduce alert/action flapping.

**Why keep proposal and execution separate?** Diagnosis can be wrong. A separate planner creates a reviewable safety boundary where policy, confidence, cooldown, and regulatory checks can block an action. Here, commit/rollback are audit demonstrations, not AP writes.

**What does the additional radio do here?** The simulator produces spectrum snapshots and interferer features. The project demonstrates the data contract and a UCB1 dwell-scheduling prototype; it does not drive an actual second radio.

**What is the ML?** The classifier is a small NumPy MLP evaluated on synthetic spectrum-derived features; the optimizer uses a Gaussian-process-style surrogate and expected improvement on a demo objective. Neither is a deployed or field-trained model. GNN and safe RL are not implemented.

**Why a modular monolith and SQLite?** The project is local, single-user, and simulation-driven. A modular monolith and SQLite keep setup simple while preserving clear boundaries and relational persistence. PostgreSQL, a durable queue, and worker separation make sense when live volume and deployment needs justify them.

**How would you take it toward production?** Add authenticated read-only controller ingestion and recorded baselines first; validate models offline; then add an approval-gated controller adapter with idempotency, canary rollout, read-back verification, and real rollback. Add retention, observability, and multi-tenant controls before exposing it to operators.

## Technical Topics to Review

- RSSI vs SNR/SINR; how interference affects retries, airtime, and user throughput.
- EWMA, CUSUM, thresholds, hysteresis, and false-positive trade-offs.
- UCB1 exploration vs exploitation; why a sensing schedule is a resource-allocation problem.
- API schemas, SQLAlchemy sessions/transactions, indexes, and why SQLite is local-only here.
- Modular monolith vs services; feedback loops, idempotency, audit records, and controller safety.
- Test pyramid: physics/unit tests, pipeline/API contract tests, then service smoke checks.

## Repository Guide

- `README.md`: setup, run, test, and cleanup commands.
- `docs/SYSTEM_DESIGN.md`: architecture, data flow, concurrency, and production evolution.
- `docs/CS_CONCEPTS.md`: evidence-based map of implemented concepts and gaps.
- `docs/COMPLIANCE_AUDIT.md`: requirement-by-requirement status against the brief.
- `docs/adr/`: key architecture decisions and trade-offs.

The strongest presentation is precise: a tested local prototype demonstrating networking and systems engineering concepts, not a deployed multi-site controller, real AP radio integration, or field-validated ML platform.
