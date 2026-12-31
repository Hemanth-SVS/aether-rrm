# AetherRRM System Design

> **Note (v2.1):** This document originated as the v1 design overview. For the latest implemented architecture — including JWT/API-key RBAC, authenticated streaming `fetch` SSE, Alembic migrations, SQLite WAL + composite indexes, SHA-256 hash-chained audit logs, `APControllerAdapter`, startup job recovery, OpenAPI TypeScript codegen, and verified CI metrics — see [ARCHITECTURE_PIPELINE.md](ARCHITECTURE_PIPELINE.md), [SECURITY_AUDIT.md](SECURITY_AUDIT.md), and [VERIFICATION.md](VERIFICATION.md).

## 1. Problem and Design Goal

RRM-Plus is a client-aware Wi-Fi Radio Resource Management prototype. It observes simulated AP, client, and spectrum conditions; explains degradation; and creates guarded RRM proposals for channel, channel-width, power, or steering changes.

The central design decision is to keep the operational loop safe:

1. Collect telemetry and spectrum evidence.
2. Detect meaningful changes rather than react to every noisy sample.
3. Diagnose the likely root cause and rank an action.
4. Create a reviewable proposal with guardrails.
5. Audit a dry run or demo commit with a rollback token.

The local project deliberately stops before live AP configuration. It is a simulator-backed prototype, not a production AP controller.

## 2. Requirements

### Functional requirements

- Simulate indoor Wi-Fi conditions, client mobility, interference, and QoE.
- Surface time-series telemetry, alerts, recommendations, spectrum snapshots, and client-view data through a REST API.
- Detect retry, airtime, and noise-floor anomalies using EWMA and CUSUM.
- Provide explainable, ranked RRM actions.
- Block unsafe or high-churn changes through confidence, cooldown, regulatory-channel, EIRP, and channel-width checks.
- Persist telemetry and planner decisions for dashboarding and later analysis.

### Non-functional requirements

- Repeatable demonstrations: fixed scenarios and deterministic proposed values.
- Clear ownership boundaries: simulation, analytics, persistence, API, and visualisation are separate modules.
- Local operability: one-command setup, health check, API documentation, tests, and cleanup scripts.
- Safety over automation: a recommendation must never alter AP state simply because it was generated.

## 3. Current Architecture

```mermaid
flowchart LR
    React["React NOC dashboard"] --> API["FastAPI API"]
    API --> DB[("SQLite / SQLAlchemy")]
    API --> Planner["Safe-change planner"]
    Planner --> Audit["Planner audit and rollback token"]
    Audit --> DB

    API --> Worker["Background simulator thread"]
    Worker --> Twin["Wi-Fi digital twin"]
    Twin --> Physics["Propagation, PHY, MAC, QoE"]
    Physics --> Detection["EWMA, CUSUM, hysteresis"]
    Detection --> Diagnosis["Diagnostic and policy engines"]
    Diagnosis --> DB

    API --> Health["/health readiness check"]
    Health --> DB
```

This is a modular monolith. All modules run locally in one Python application process, while the React dashboard uses a separate Vite development process. The split is intentional: it gives clean boundaries without introducing deployment and distributed-consistency complexity that a local prototype cannot validate.

## 4. Closed-Loop Data Flow

```mermaid
sequenceDiagram
    participant Worker as Simulator worker
    participant Twin as Digital twin
    participant DB as SQLite database
    participant API as FastAPI
    participant Planner as Safe-change planner
    participant User as Operator/dashboard

    Worker->>Twin: Advance scenario and client state
    Twin-->>Worker: Telemetry, sensing report, diagnoses
    Worker->>DB: Transactionally persist telemetry, alerts, recommendations
    User->>API: Read telemetry, alerts, sensing, client view, metrics
    API->>DB: Query persisted records
    DB-->>API: Typed data
    API-->>User: JSON response
    User->>API: Request proposal or dry-run commit
    API->>Planner: Apply confidence, cooldown, regulatory, EIRP checks
    Planner->>DB: Persist audit entry and rollback token
    Planner-->>User: Ready, blocked, or dry-run result
```

The recommendation value mapping is deterministic for replayability. For example, a channel-change diagnosis proposes the next valid same-band demo channel. A production controller would replace this with a channel scoring service based on live neighbouring AP, DFS, and regulatory information.

## 5. Component Responsibilities

| Component | Responsibility | Main code |
| --- | --- | --- |
| Digital twin | Models APs, clients, interference scenarios, propagation, PHY, MAC and QoE. | `src/realistic_simulator/` |
| Simulator worker | Advances the simulation, persists a cycle, invokes change detection, and records recommendations. | `src/simulator/generator.py` |
| Analytics | Detects abnormal retry, airtime, and noise behaviour with smoothing and hysteresis. | `src/analytics/change_detection.py` |
| Diagnosis and policy | Assigns root causes, expected impact, and a ranked action; offers policy fallback for API-driven planning. | `src/realistic_simulator/recommendation_engine.py`, `src/analytics/policy_engine.py` |
| Extended analytics | Prototype endpoints expose UCB1 sensing scheduling, a synthetic-feature classifier, Bayesian optimization, greedy graph planning, A/B assignment, and offline replay. These are callable experiments, not a learned or live AP-control loop. | `src/analytics/`, `/sensing/schedule`, `/classifier/metrics`, `/optimizer/bo`, `/planner/global`, `/experiments/ab`, `/replay/run` |
| Persistence | Owns SQLAlchemy sessions and relational models. | `src/database/` |
| API | Exposes typed REST contracts and planner guardrails. | `src/api/` |
| React dashboard | Renders network health, telemetry, causal chains, alerts, and recommendations. | `frontend/src/` |

## 6. Data Model and Ownership

| Entity | Purpose | Important access pattern |
| --- | --- | --- |
| `Telemetry` | One time-series observation per AP and simulation cycle. | Query latest records and bounded history by `ap_id` and `timestamp`. |
| `Alert` | A detected anomaly with its metric, value, threshold, and explanation. | Query recent alerts for a specific AP. |
| `Recommendation` | A ranked, explainable candidate RRM action. | Read by dashboard and planner proposal endpoint. |
| `ScenarioEvent` | Records scenario duration, root cause, and client-topology snapshot. | Used for replay context and scenario history. |
| `PlannerAudit` | Immutable-style record of dry runs, accepted demo commits, guardrails, operator, and rollback token. | Used to enforce a per-AP cooldown and calculate configuration churn. |

SQLAlchemy creates indexed identifiers and time fields used by the current query paths. A production design should add an AP inventory table, foreign keys, retention jobs, composite indexes such as `(ap_id, timestamp)`, and a time-series store once the telemetry volume requires it.

## 7. API Boundary

The FastAPI OpenAPI page at `/docs` is the live contract reference. The primary API groups are:

| API group | Main routes | Reason it exists |
| --- | --- | --- |
| Observability | `/telemetry`, `/alerts`, `/ap-status`, `/metrics`, `/health` | Enables dashboards, readiness checks, and KPI inspection. |
| Client-aware sensing | `/sensing`, `/client_view` | Represents additional-radio observations and client-side/passive link evidence. |
| Safe control | `/recommendations`, `/planner/propose`, `/planner/commit` | Separates diagnosis from an auditable action decision. |
| Scenario control | `/simulator/trigger`, `/scenario/set`, `/scenario/history` | Supports repeatable demonstrations and offline testing. |
| Prototype analytics | `/sensing/schedule`, `/classifier/metrics`, `/optimizer/bo`, `/planner/global`, `/experiments/ab`, `/replay/run`, `/policies` | Makes algorithm demonstrations and synthetic evaluation inspectable through the API; results are not field validation. |

The browser API allows only the explicit local dashboard origins listed in `CORS_ALLOWED_ORIGINS`; it does not use wildcard origins or browser credentials. In `v2.1`, HS256 JWT / `X-API-Key` RBAC (`viewer` / `operator` / `admin`) protects all versioned control-plane routes including SSE streaming, with `RRM_DEV_AUTH_BYPASS` unconditionally disabled when `RRM_ENV=production`.

## 8. Concurrency and Transaction Boundaries

- FastAPI starts one daemon simulator thread in its lifespan handler.
- Each simulation step opens its own SQLAlchemy session, writes a consistent cycle of telemetry, alerts, recommendations, and scenario state, then commits once.
- Each HTTP request receives an independent SQLAlchemy session through `get_db` and closes it after the response.
- SQLite uses `check_same_thread=False` to support the worker and request threads in local development.

This is appropriate for the demo workload, but it is not a horizontal-scaling design. Multiple application replicas would each start a simulator and could write competing records. A deployment version must elect one simulator owner or move simulation/ingestion to an external worker service and queue.

## 9. Safety, Failure Handling, and Observability

| Risk | Current control | Production improvement |
| --- | --- | --- |
| Noisy transient telemetry | EWMA/CUSUM plus activation-count and cooldown hysteresis. | Tune thresholds against recorded site data. |
| Unsafe configuration suggestion | Confidence floor, per-AP cooldown, allowed demo channels, EIRP and width validation. | Regulatory service, approval workflow, controller read-back and rollback execution. |
| Recommendation silently changes a network | Recommendation values are persisted only; no generated recommendation mutates AP state. | Add a controller adapter that executes only a signed, approved command. |
| Database unavailable | `/health` reports unavailable; worker logs and rolls back its failed step. | Connection alerts, backups, replicas, and durable queues. |
| Simulation worker stops | API lifespan joins the worker on shutdown; scenario trigger returns `503` if unavailable. | Supervisor, liveness probes, restart policy, and worker metrics. |
| Sensitive client data | Prototype does not collect real MAC addresses or PII. | Hashing, retention policy, opt-out, encryption, and access audit trails. |

## 10. Production Evolution Path

These are planned scaling steps, not claims about the current codebase:

1. Replace SQLite with PostgreSQL/TimescaleDB and add migration-managed schemas, AP inventory, retention, and composite indexes.
2. Move ingestion and long-running analytics to a durable queue plus worker pool; retain idempotency keys and a dead-letter path.
3. Add an AP/controller adapter behind the planner, with config read-back, canary rollout, approval, and real rollback.
4. Add JWT/OIDC authentication, RBAC, tenant boundaries, rate limiting, and secret management before exposing it beyond localhost.
5. Add OpenTelemetry traces, Prometheus metrics, central logs, and deployment health probes.
6. Train and evaluate learned interference/impact models only after collecting labelled replay data; preserve the rule-based policy as a transparent safety baseline.

## 11. Architecture Decisions

The reasoning behind the most important choices is recorded in:

- `docs/adr/0001-modular-monolith-and-simulation-first.md`
- `docs/adr/0002-audited-safe-change-control-loop.md`
- `docs/adr/0003-local-sqlite-with-a-postgresql-path.md`

For a concise map of the CS concepts this project genuinely demonstrates, read `docs/CS_CONCEPTS.md`.
