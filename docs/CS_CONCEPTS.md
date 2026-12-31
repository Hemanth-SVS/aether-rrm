# CS Concepts: What RRM-Plus Uses and What It Does Not Yet Use

This document is intentionally evidence-based. It separates concepts implemented in the repository from production ideas that are only future work. That distinction makes the project much stronger in an internship interview.

## Implemented or Demonstrated

| CS area | Concept | How RRM-Plus demonstrates it | Evidence |
| --- | --- | --- | --- |
| Computer networks | Wi-Fi link budget and RF propagation | Calculates path loss, wall attenuation, RSSI, noise, SNR/SINR, MCS, PHY rate, retries, airtime, and QoE. | `src/realistic_simulator/propagation.py`, `wifi6_phy.py`, `mac_layer.py`, `qoe.py` |
| Computer networks | Layered networking reasoning | Connects PHY conditions to MAC retries and airtime, then application-level latency, throughput, and QoE. | `src/realistic_simulator/telemetry_simulator.py` |
| Computer networks | REST, HTTP, CORS, API contracts | FastAPI exposes typed JSON endpoints; browser origins are explicitly configured. | `src/api/main.py`, `src/api/routes.py`, `src/api/schemas.py` |
| Probability and statistics | Time-series change detection | Uses EWMA for spikes, high-side CUSUM for persistent shifts, and hysteresis to reduce alert flapping. | `src/analytics/change_detection.py` |
| AI / ML | Multi-armed bandit (UCB1) | Additional-radio channel dwell scheduling focuses scans on noisy channels while exploring others. | `src/analytics/sensing_scheduler.py`, `/sensing/schedule` |
| AI / ML | Lightweight feature classifier | A small NumPy MLP classifies synthetic spectrum-derived features for BLE/Zigbee/microwave/WiFi and reports synthetic precision/recall. | `src/analytics/interference_classifier.py`, `/classifier/metrics` |
| AI / ML | Bayesian optimization | GP surrogate + Expected Improvement tunes channel width, TX power, OBSS-PD offline. | `src/analytics/bayesian_optimizer.py`, `/optimizer/bo` |
| Algorithms | Graph coloring | Greedy Welsh-Powell-style coloring assigns non-conflicting channels across AP cells. | `src/analytics/graph_planner.py`, `/planner/global` |
| Algorithms | A/B experiment design | Deterministic AP bucketing for control vs treatment with uplift comparison. | `src/analytics/ab_experiment.py`, `/experiments/ab` |
| DSA | Ranking and bounded selection | Diagnoses are sorted by confidence; API queries use bounded history and percentile calculations. | `recommendation_engine.py`, `routes.py` |
| DSA | Hash maps and set membership | Per-AP state, detector state, AP grouping, and alert type lookups use dictionaries and sets. | `generator.py`, `change_detection.py`, `routes.py` |
| Operating systems | Threading and process lifecycle | FastAPI lifespan starts/stops a daemon simulation worker; start scripts run the API/dashboard and cleanup can stop project processes. | `src/api/main.py`, `scripts/` |
| DBMS | Relational persistence and ORM | SQLAlchemy models persist telemetry, alerts, recommendations, scenarios, and audit records. | `src/database/models.py`, `src/database/connection.py` |
| DBMS | Transactions and connection lifecycle | One simulation cycle is committed as a transaction; failed cycles roll back; requests receive scoped sessions. | `generator.py`, `connection.py` |
| DBMS | Indexing and time-series access | AP identifiers and timestamps are indexed for dashboard/API query paths. | `src/database/models.py` |
| Software engineering | Layered, modular architecture | Simulation, analytics, API, database, and presentation code are separated by responsibility. | `src/`, `frontend/src/` |
| Software engineering | Contracts and verification | Unit tests, end-to-end pipeline checks, and API contract tests cover the critical flow. | `tests/` |
| System design | Closed-loop controller pattern | Sense -> detect -> diagnose -> propose -> guarded audit is an explicit prototype feedback flow. | `docs/SYSTEM_DESIGN.md`, `src/api/routes.py` |
| System design | Safety and rate-of-change limits | Confidence floor, action cooldown, regulatory channel, width, and EIRP checks limit potentially harmful changes. | `_guardrails` in `src/api/routes.py` |
| Security and privacy | Least exposure for local API | Explicit CORS allow-list; no collection of real MAC addresses or PII in simulated client view. | `src/api/main.py`, `/client_view` response |
| DevOps and operability | Repeatable setup and operational checks | PowerShell setup, start, test, cleanup scripts, API docs, and health endpoint. | `scripts/`, `src/api/main.py` |

## AI and ML: Accurate Positioning

RRM-Plus is AI-assisted in the sense that it makes evidence-based diagnostic and optimisation recommendations. The current intelligence is explainable and rule/statistics based, not a trained neural model and not an LLM application.

| Capability | Status | Honest explanation |
| --- | --- | --- |
| Root-cause diagnosis | Implemented | Scores coverage, congestion, microwave, Bluetooth, and co-channel conditions from telemetry. |
| Recommendation ranking | Implemented | Sorts proposed actions by confidence and reports expected QoE/retry impact. |
| Explainability | Implemented | Stores root cause, reason, confidence, expected impact, guardrails, and audit outcome. |
| MAB sensing scheduler | Implemented | UCB1 channel dwell allocation with airtime budget under 2%. |
| Lightweight interference classifier | Implemented (prototype) | Numpy MLP on FFT features; metrics at `/classifier/metrics`. Not AP TinyML deployment. |
| Bayesian optimisation | Implemented (prototype) | Gaussian-process-style surrogate + expected improvement over width/power/OBSS-PD; demo objective, not a field-trained model. |
| Graph coloring global planner | Implemented (prototype) | Greedy channel assignment on estimated interference graph. |
| GNN or Safe RL | Not implemented | Requires labelled offline dataset, constraints, training, and evaluation. |
| LLM, RAG, agents | Not used | They are not required for this networking problem and should not be added merely for a portfolio label. |

## Important Gaps to Explain, Not Hide

| Area | What is missing today | Why it matters | Sensible next step |
| --- | --- | --- | --- |
| Production control plane | No real AP/controller integration or applied rollback. | The current planner cannot change a live network. | Add a controller adapter with read-back, approvals, idempotency keys, canary rollout, and rollback. |
| Distributed systems | No message broker, worker fleet, or distributed scheduler. | The modular monolith cannot scale independent workloads. | Move telemetry ingestion/analytics to a durable queue only when a real source and load justify it. |
| Database scale | SQLite is local and single-node. | It is unsuitable for multi-user/high-volume telemetry. | Migrate to PostgreSQL/TimescaleDB with schema migrations and retention. |
| Auth and multi-tenancy | No JWT/OIDC, RBAC, tenancy, or rate limits. | Needed before external users or live network access. | Add OIDC-backed identity, operator roles, and audit policy. |
| Observability stack | Logs and `/health` exist, but no traces, metrics exporter, or alerting system. | Production incidents need end-to-end diagnosis. | Add OpenTelemetry, Prometheus, Grafana, and structured logs. |
| Real client telemetry | No actual 802.11k/v/mc frames, packet capture, or device compatibility data. | Simulator output is not proof of field behaviour. | Integrate a controller feed and create a device success matrix. |
| Evaluation | Partial | 24h replay harness + JSON artifacts exist; no real-site baseline report. | Run replay on recorded controller exports when available. |
| Security operations | No secret manager, encryption policy, retention enforcement, or security scanning pipeline. | Required for customer telemetry. | Add environment-managed secrets, dependency scanning, retention jobs, and threat model. |

## System-Design Questions You Can Answer

1. Why not use microservices now? The prototype has a real modular boundary but no proven distributed load. A modular monolith gives lower operational complexity and faster iteration; queues and independent workers are the next step after live ingestion exists.
2. Why is SQLite acceptable? It supports a local repeatable demonstration and preserves relational/query/transaction behaviour. It is not proposed for multi-node production telemetry.
3. How do you prevent RRM oscillation? The detector requires consecutive evidence, enforces cooldown, and the planner blocks a recent change on the same AP.
4. How does data remain consistent? A simulator step uses one database session and one commit for the telemetry/alert/recommendation cycle. Failed work is rolled back.
5. Why is the planner separate from diagnosis? The diagnostic engine can be wrong. Separating proposal from commit makes policy checks, human review, audit, and rollback possible.
6. What would you scale first? Persist telemetry in PostgreSQL/TimescaleDB, isolate ingestion into a durable worker, and add a controller adapter with idempotency and read-back verification.

## Claims to Avoid

Do not claim that the project currently has microservices, Kubernetes, RabbitMQ/Kafka, Redis, real AP control, a trained ML model, GNN, Safe RL, production authentication, or measured pilot gains. The project is already technically interesting without imaginary components.
