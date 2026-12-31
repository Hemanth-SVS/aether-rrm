# AetherRRM (v2.1) — Complete Tech Stack, Standards & Industry Keywords

A curated, **100% evidence-backed** inventory of every language, framework, algorithm, wireless standard, system-design pattern, security control, and DevOps tool actually used in `AetherRRM` — ready for resumes, LinkedIn, portfolios, and technical interviews.

> **Golden interview rule:** Every item in Sections 1–8 is genuinely implemented in this repository. Items in Section 9 are strictly *future enterprise extensions* — mention them only as roadmap items, never as built.

---

## 1. Languages & Core Stack

| Layer | Technologies & Verified Versions | Where Used |
| :--- | :--- | :--- |
| **Backend Language** | Python 3.13 (`>=3.11` compatible) | `src/`, `migrations/`, `scripts/`, `tests/` |
| **API Framework** | FastAPI `0.141.1`, Starlette, Uvicorn `0.52.1` (ASGI) | `src/api/main.py`, `src/api/routes.py` |
| **Validation & Serialization** | Pydantic v2 `2.13.4`, OpenAPI 3.1 / Swagger UI | `src/api/schemas.py`, `src/analytics/policy_loader.py` |
| **ORM & Migrations** | SQLAlchemy `2.0.51`, Alembic (batch mode for SQLite) | `src/database/`, `migrations/` |
| **Databases** | SQLite 3 (`WAL` mode, `busy_timeout`, composite indexes), PostgreSQL 16 (Compose-ready) | `src/database/connection.py`, `docker-compose.yml` |
| **Config & Parsing** | `PyYAML` (`yaml.safe_load`), `python-dotenv` `1.2.2`, `pyproject.toml` | `config/policies/*.yaml`, `src/analytics/policy_loader.py` |
| **Data & Scientific Computing** | NumPy `2.5.1`, Pandas `3.0.5`, Python stdlib (`math`, `random`, `hashlib`, `hmac`) | `src/analytics/`, `src/realistic_simulator/` |
| **Frontend Language & Build** | TypeScript `~5.9.3` (strict), React `19.2.6`, Vite `8.0.12`, OpenAPI TypeScript `7.13.0` | `frontend/src/`, `frontend/src/api.generated.ts` |
| **UI & Data Visualization** | Material UI (MUI) `9.1.1`, Emotion `11.14`, Lucide React `1.98.0`, IBM Plex Sans/Mono `6.0.2`, Recharts `3.8.1`, Custom SVG graph, `yaml` `2.9.1` | `frontend/src/pages/`, `frontend/src/shared.tsx` |
| **Routing & Networking (UI)** | React Router `7.18.8`, native streaming `fetch` (authenticated SSE with polling fallback, no Axios / no URL query tokens) | `frontend/src/services/api.ts`, `frontend/src/hooks.ts` |
| **Auth & Observability** | `PyJWT` (HS256), `prometheus-client`, structured JSON logging (`contextvars`) | `src/security.py`, `src/observability.py` |
| **Testing & Quality** | `pytest`, `pytest-cov` (`91.21%`), `httpx`, `ruff`, `mypy`, `bandit`, `pip-audit`, `ESLint` `10.3`, `Vitest` `5.1.2`, `Playwright` `1.66.1`, `Prettier` `3.10.3` | `tests/`, `frontend/e2e/`, `.github/workflows/ci.yml` |
| **Containers & DevOps** | Docker (multi-stage builds, non-root user), Docker Compose, Nginx `1.27` Alpine, GitHub Actions CI, Prometheus | `Dockerfile.*`, `docker-compose.yml`, `nginx.conf`, `.github/` |

---

## 2. Networking, Wireless & RF Domain Keywords

- **Enterprise Wi-Fi & Standards**: IEEE 802.11ax (Wi-Fi 6), 802.11be concepts, 802.11k (Beacon/Neighbor Reports), 802.11v (BSS Transition Management / BSS-TM), 802.11mc (coarse RTT bins — simulated), 2.4 GHz / 5 GHz (UNII-1/2/2e/3) / 6 GHz PSC mapping, Channel Bonding (`20 / 40 / 80 / 160 MHz`), Spectral Overlap
- **Regulatory & Spectrum**: Dynamic Frequency Selection (DFS), Channel Availability Check (CAC) pre-scan priority, EIRP transmit power limits (`dBm`), Country/Role regulatory bounds
- **RF Physics & Channel Modeling**: Friis Free-Space Path Loss (FSPL), Log-Distance Path Loss (`n=3.0`), ITU-R P.1238 indoor wall attenuation (concrete/drywall/glass ray-casting), Log-Normal Shadow Fading, Rayleigh & Rician Multipath Fading (`K`-factor), Doppler shift & coherence time, Thermal Noise Floor (`kTB + NF`), `dBm ↔ mW` linear power summation
- **PHY / MAC / Transport**: RSSI, SNR, SINR, OFDM Subcarriers (`78.125 kHz` spacing), Guard Intervals (`0.8/1.6/3.2 µs`), Spatial Streams (`MIMO`), OFDMA Resource Units (`RU`), Link Adaptation (`MCS 0–11`, `BPSK → 1024-QAM`), Packet Error Rate (`PER`), Uplink PER asymmetry, BSS Coloring, Spatial Reuse (`OBSS-PD`), CSMA/CA Contention & Exponential Backoff, `RTS/CTS`, `A-MPDU` Frame Aggregation, Mathis TCP Throughput, `M/M/1` Queueing Delay, TCP/QUIC RTT & loss variance proxy, Application-Weighted QoE (`Voice`, `Video`, `Browsing`, `Gaming`, `Bulk Download`)
- **Non-Wi-Fi Spectrum Intelligence**: Dedicated Sensing Radio, FFT Power Spectral Density sweeps, Burst / Duty-Cycle analysis, FHSS (Bluetooth/BLE), DSSS (Zigbee / 802.15.4), Sweeping Magnetron (Microwave), Adjacent-Channel Leakage, Co-Channel Interference (CCI), Adjacent-Channel Interference (ACI), Hidden-Node Proxy

---

## 3. Machine Learning, Statistics & Algorithms

- **Online Anomaly & Change Detection**: Exponentially Weighted Moving Average (**EWMA**), Cumulative Sum Control Chart (**CUSUM**), Alarm Hysteresis (consecutive activation + cooldown anti-flapping)
- **Bandits & Sequential Decision Making**: Multi-Armed Bandit (**MAB**), **Discounted UCB1 (D-UCB1)** for non-stationary environments, Exploration vs. Exploitation trade-off, Cold-start scheduling
- **Multi-Label Supervised Learning (TinyML-scale)**: Custom 2-layer **ReLU MLP** in pure NumPy (`20 -> 64 -> 5 Sigmoid`), **Binary Cross-Entropy (BCE)** loss, **Mini-batch Adam** ($\beta_1, \beta_2$), **Cosine LR Decay**, **L2 Weight Decay**, **Stratified Multi-Label Combo Split**, Best-Val Checkpointing, **Per-Label Vector Temperature Scaling**, **Class-Wise Expected Calibration Error (ECE)**, **Class-Conditional Tied-Covariance Mahalanobis OOD Abstention**, Model Artifact Persistence (`.npz` + schema-hash metadata JSON), Bandwidth-Invariant Physical-MHz & Plateau-Relative Spike Feature Engineering (`20-D`)
- **Evaluation Metrics**: Confusion Matrix, Accuracy, Per-Class Precision / Recall / **F1-Score**, **Macro-F1**, Inference Latency (`ms/sample`), Memory Footprint (`bytes`)
- **Black-Box Optimization**: **Bayesian Optimization (BO)**, **Gaussian Process (GP)** surrogate, RBF (Squared Exponential) Kernel, **Cholesky Decomposition with Adaptive Jitter Fallback**, Target Standardization, **Expected Improvement (EI)** Acquisition Function, Latin Hypercube Sampling (LHS) warm start, Constrained Optimization
- **Graph Algorithms**: Interference Coupling Graph, **Weighted Greedy Welsh-Powell Graph Coloring**, Minimum-Churn Tie-Breaking, Spectral Overlap Conflict Accounting
- **Causal Evaluation & Experimentation**: **Dual-Twin Counterfactual Replay**, Deterministic **A/B Bucketing** (SHA-256 hashing), Holdout Control Arms, **Welch's Two-Sample t-Test** (Welch-Satterthwaite degrees of freedom, Cornish-Fisher adjustment), **Non-Parametric Bootstrap 95% Confidence Intervals**, Sample Adequacy Checks

---

## 4. System Design & Software Architecture Patterns

- **Modular Monolith** with strict domain boundaries (`analytics`, `api`, `database`, `realistic_simulator`, `simulator`)
- **Ports & Adapters (Hexagonal Architecture)**: `APControllerAdapter` ABC decoupling planning from execution (`SimulatedControllerAdapter` today)
- **Closed-Loop Autonomous Control Plane**: Sense → Classify/Detect → Diagnose → Optimize → Guard → Act → Audit → Watchdog/Rollback
- **Multi-Timescale Control Loops**: Fast Loop (seconds–min), Slow Loop (hours–days), Event Loop (incident-driven)
- **Safety & Fault Tolerance**: Guardrails-as-Code, Change Budgets, Blast-Radius Isolation, Cooldown & Hysteresis, Maintenance/Peak-Hour Windows, Dry-Run Simulation Mode, **Idempotent Rollback** (`404`/`409` state guards), **Automatic Post-Commit Rollback Watchdog**
- **Policy-as-Code / Config-Driven Architecture**: Exportable YAML SLO catalogs (`voice_wlan`, `exam_hall`, `guest`, `default`) validated via Pydantic v2
- **API & Async Patterns**: RESTful API Versioning (`/api/v1/*`), Pagination (`limit`/`offset`), **RFC-7807 Problem Details** errors, **CQRS-lite** read-only GETs (`peek_next`), **Async Background Jobs** (`202 Accepted` + polling `GET /jobs/{id}`), **Server-Sent Events (SSE)** with polling fallback, OpenAPI Contract Testing
- **Database Engineering**: Write-Ahead Logging (**SQLite WAL**), `busy_timeout`, Composite B-Tree Indexes, Grouped Subquery Elimination of **N+1 Queries**, Schema Migrations (**Alembic**), Retention TTL Purge Jobs
- **Concurrency & Thread Safety**: `threading.RLock`, `threading.Event`, `ThreadPoolExecutor` (bounded workers), Thread-safe Queues (`queue.Queue`), Lock-free `ContextVar` request correlation

---

## 5. Security, Privacy & Governance Keywords

- **Authentication & Authorization**: Stateless **JWT (HS256)**, Constant-Time **API-Key Comparison** (`hmac.compare_digest`), **RBAC** (`viewer < operator < admin`), Fail-Fast Production Secret Enforcement, Dev-Bypass Hard Disabled in Prod
- **API Hardening**: Per-IP **Sliding-Window Rate Limiting** (`429`), Request Body Size Limit (`413`), Explicit **CORS Allow-Lists**, Security Response Headers (`nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`), Path-Traversal Input Validation, Safe YAML Loading (`yaml.safe_load`)
- **Auditability & Integrity**: Append-Only **SHA-256 Hash-Chained Audit Log** (`prev_hash` / `entry_hash` tamper detection, canonical JSON hashing)
- **Privacy by Design**: Zero PII collection, **HMAC-SHA256 Pseudonymization** of ephemeral client IDs, Coarse 802.11mc RTT Distance Bins, Configurable Retention Window (`privacy_retention.yaml`)
- **Container & Supply-Chain Hygiene**: Non-root Docker user, Multi-stage builds, Split runtime vs. dev dependencies, `npm audit` / CI checks

---

## 6. Observability, Reliability & DevOps

- **Structured JSON Logging** with `X-Request-ID` Correlation IDs
- **Prometheus Metrics Exposition** (`/ops/metrics`): Counters, Gauges, Histograms (RED metrics: Rate, Errors, Duration + domain gauges)
- **Health Probes**: Split Liveness (`/health/live`) and Readiness (`/health/ready` verifying DB + simulator + ML artifact)
- **CI/CD Automation**: GitHub Actions pipeline (`ruff`, `mypy`, `bandit`, `pip-audit`, `pytest --cov-fail-under=90`, `alembic upgrade head`, OpenAPI drift check, `tsc --noEmit`, `vitest`, `eslint`, `vite build`, `npm audit --omit=dev --audit-level=high`, Playwright E2E at 1440/1280/375, Docker matrix builds)
- **Reverse Proxy**: Nginx SPA fallback + unbuffered SSE streaming proxy (`proxy_buffering off`)
- **Test Engineering**: Isolated temp-DB fixtures (`conftest.py`), Unit / Integration / E2E / API-Contract / Concurrency / Tamper-Detection / OpenAPI-Drift / Startup-Job-Recovery tests (**103 backend tests, 91.21% coverage**, **6 Vitest tests**, **3 Playwright viewports**)

---

## 7. Frontend Engineering Keywords

- Strict TypeScript (`~5.9.3`), React 19 Hooks, Error Boundaries, React Router `7.18.8`, OpenAPI-generated client types (`api.generated.ts`)
- **Authenticated Server-Sent Events (streaming `fetch`)** with in-memory credentials and automatic polling fallback
- Recharts Time-Series, Bar, Line, Confusion Matrix Heatmap, Custom SVG Spatial Topology Graph, inline YAML policy editor
- Material UI accessible controls & dialogs, Confirmation Dialogs, Async Job Polling, WCAG contrast verification via Playwright
- ESLint v10 React Hooks rules (`--max-warnings 0`), Vitest smoke tests, Zero-warning production build

---

## 8. Copy-Paste Resume / LinkedIn Keyword Bank

```text
Python, FastAPI, Pydantic v2, SQLAlchemy, Alembic, SQLite (WAL), PostgreSQL, PyYAML,
React 19, Vite, Material UI, Recharts, Nginx, Docker, Docker Compose, GitHub Actions,
Prometheus, Server-Sent Events (SSE), REST API Versioning, OpenAPI, JWT, RBAC, Rate Limiting,
SHA-256 Hash-Chained Audit Log, Structured JSON Logging, RFC-7807,
Modular Monolith, Hexagonal Architecture (Ports & Adapters), Closed-Loop Control,
Policy-as-Code, Blast-Radius Isolation, Automated Rollback, A/B Testing,
EWMA, CUSUM, Hysteresis, Multi-Armed Bandit (Discounted UCB1), Bayesian Optimization,
Gaussian Process, Expected Improvement, Cholesky Decomposition, Graph Coloring (Welsh-Powell),
NumPy MLP, Adam Optimizer, Feature Engineering, Stratified Split, Welch's t-Test, Bootstrap CI,
IEEE 802.11ax (Wi-Fi 6), 802.11k/v/mc, OBSS-PD, BSS Coloring, DFS, EIRP, RF Propagation,
FFT Spectrum Analysis, Non-Wi-Fi Interference Classification, Client-Centric Wi-Fi RRM,
Digital Twin Simulation, Dual-Twin Counterfactual Replay, Privacy-by-Design (HMAC Pseudonymization)
```

---

## 9. Roadmap-Only Enterprise Extensions *(Do NOT Claim as Built)*

Kubernetes / Helm, Kafka / Redis Pub/Sub event bus, TimescaleDB hypertables, S3/Parquet cold lakehouse, Celery/Arq distributed workers, OIDC/SSO (Okta/Entra), HashiCorp Vault / KMS, mTLS to Arista CV-CUE / gNMI / NETCONF, ONNX/TensorRT on-AP TinyML inference, real-site IQ captures, Graph Neural Networks (GNN) trained on multi-site coupling graphs, Offline Safe RL (CQL / RCPO), live 802.11mc FTM RTT, and live 7-day two-site A/B pilots.
