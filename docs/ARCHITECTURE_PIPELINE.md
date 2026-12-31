# AetherRRM (v2.1) — Architecture Design & Pipeline Blueprint

This document provides the complete visual and structural architecture of **AetherRRM**, a production-structured **modular monolith** for closed-loop, client-centric enterprise Wi-Fi Radio Resource Management (Arista H4 TechMeet14).

> Every diagram maps 1:1 to real modules in this repository. No hypothetical microservices or unimplemented Kafka/Kubernetes boxes are drawn inside the current runtime boundary — future production swaps are isolated in Section 9.

---

## 1. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Client["Presentation Tier (Strict TypeScript + React 19 + Vite 8 + Recharts 3)"]
        UI1["NOC Overview"]
        UI2["Sensing & Classifier"]
        UI3["Planner & Audit"]
        UI4["BO & Graph Plan"]
        UI5["A/B, Replay & Policies"]
        UI6["Client View & Fleet Health"]
    end

    Proxy["Reverse Proxy (Vite Dev / Nginx Prod) - Unbuffered SSE"]

    subgraph API["Control Plane API (FastAPI Modular Monolith - /api/v1)"]
        MW["Middleware: X-Request-ID, 1MB Cap, Security Headers, Prometheus"]
        Auth["Auth & RBAC (JWT / X-API-Key: viewer / operator / admin) + Rate Limit"]
        Routes["REST Routers + Auth SSE (/stream) + OpenAPI Schema + RFC-7807 Errors"]
        Jobs["DB-Backed Async Job Runner (ThreadPoolExecutor + Startup Recovery)"]
    end

    subgraph Brain["Analytics, ML & Policy Tier (src/analytics/)"]
        DUC["Discounted UCB1 Sensing Scheduler (DFS Priority, <2% SLA)"]
        MLP["Persisted Multi-Label NumPy Adam MLP v3.0.0 (20 FFT Features, 17.9 KB)"]
        CD["EWMA + CUSUM + Hysteresis (3-tick / 5-tick cooldown)"]
        Diag["Root-Cause Diagnostic & Policy Engine"]
        BO["Cholesky GP Bayesian Optimizer (Real Simulator Objective)"]
        Graph["Weighted Welsh-Powell Spatial Graph Coloring"]
        Policy["Validated Policy Loader (PyYAML + Pydantic v2)"]
        AB["A/B Experiment Manager (SHA-256 Buckets, Welch t-test, Bootstrap CI)"]
        Chain["SHA-256 Audit Hash Chain Verifier"]
    end

    subgraph Control["Execution Boundary (Ports & Adapters)"]
        Port["APControllerAdapter (ABC Port)"]
        SimAdp["SimulatedControllerAdapter (RLock Protected)"]
        FutureAdp["Future: Arista CV-CUE / gNMI Adapter"]
    end

    subgraph Twin["Simulation & Data Plane"]
        BgSim["BackgroundSimulator + Auto-Rollback Watchdog + SSE Pub/Sub"]
        RF["Shared-Floor RF Digital Twin (src/realistic_simulator/)"]
        DB[("SQLite WAL / PostgreSQL 16 (Alembic Migrations)")]
        Art[("Artifacts: MLP .npz/.json + Replay JSON")]
        Prom["Prometheus Scraper (/ops/metrics)"]
    end

    UI1 & UI2 & UI3 & UI4 & UI5 & UI6 --> Proxy
    Proxy --> MW --> Auth --> Routes
    Routes --> Jobs
    Jobs --> Art
    Routes --> DUC & MLP & BO & Graph & Policy & AB & Chain
    Routes --> Port
    Port --> SimAdp
    Port -.-> FutureAdp
    SimAdp --> BgSim
    BgSim --> RF
    BgSim --> DUC & MLP & CD & Diag
    BgSim --> DB
    Routes --> DB
    Jobs --> DB
    MLP --> Art
    Prom --> MW
```

---

## 2. Closed-Loop RRM Control Pipeline

```mermaid
flowchart LR
    S["1. SENSE: Dedicated Radio FFT Sweep via D-UCB1 (<2% Airtime)"]
    C["2. CLASSIFY & DETECT: TinyML MLP + EWMA/CUSUM + Hysteresis"]
    D["3. DIAGNOSE: Root-Cause Scoring + Ranked Action Proposals"]
    O["4. OPTIMIZE (Slow Loop): Spatial Graph Coloring + GP-BO"]
    G["5. GUARD: YAML Policy Checks + A/B Holdout Gate + Dry Run"]
    A["6. ACT: APControllerAdapter Mutates Radio Config"]
    L["7. AUDIT: Append SHA-256 Hash-Chained PlannerAudit Row"]
    W["8. WATCHDOG: Monitor Post-Commit QoE (Auto-Revert on Drop)"]

    S --> C --> D --> G
    O --> G
    G -- "Pass" --> A --> L --> W
    G -- "Block" --> L
    W -- "QoE degrades >10%" --> A
    W -- "Healthy" --> S
```

### Policy Guardrail Gates (`evaluate_policy_guardrails`)

Every proposed mutation must pass **all** active checks loaded from `config/policies/*.yaml`:

1. `confidence_floor` (`>= 0.70`)
2. `change_budget` (`<= 1` change per AP per `4h` window, unless incident bypass)
3. `blast_radius` (`<= 3` distinct APs mutated per RF domain per window)
4. `time_window` (blocks changes during peak `09:00-17:00` UTC, unless emergency)
5. `role_slo_policy` (`voice_wlan` max `20 MHz`; `exam_hall` read-only; `guest` max `40 MHz`)
6. Action-specific regulatory check:
   - `CHANNEL_CHANGE`: non-DFS allowed channel set (DFS blocked unless CAC completed)
   - `POWER_ADJUST`: regex-parsed signed EIRP `[1, 30] dBm` + min delta `>= 2 dB` hysteresis
   - `WIDTH_ADJUST`: `{20, 40, 80} MHz` + role cap + `>= 1` step hysteresis
   - `OBSS_PD_ADJUST`: `[-82, -62] dBm`
7. `no_empty_change` (target value must differ from current value)
8. `ab_experiment_gate` (control-arm APs stay frozen as holdout)

---

## 3. Sequence Diagram — Guarded Commit, Audit Chain & Rollback

```mermaid
sequenceDiagram
    actor Op as Operator / UI
    participant API as FastAPI /api/v1/planner
    participant Sec as RBAC + Rate Limiter
    participant Pol as Policy Loader (YAML)
    participant AB as A/B Manager (DB)
    participant Adp as SimulatedControllerAdapter
    participant Twin as BackgroundSimulator (RLock)
    participant DB as SQLite WAL / Postgres

    Op->>API: POST /planner/commit (ap_id, action, recommended_value, dry_run=false)
    API->>Sec: Verify Bearer JWT / X-API-Key (min role: operator) & rate limit
    Sec-->>API: Principal OK
    API->>Pol: Evaluate 7 policy guardrails against DB commit counts
    API->>AB: Check AP deterministic SHA-256 arm
    alt Any guardrail or A/B gate fails
        API->>DB: Append PlannerAudit (status=blocked, prev_hash, entry_hash)
        API-->>Op: 200 OK (status=blocked, failed guardrail details)
    else All checks pass (live commit)
        API->>Adp: apply_action(ap_id, action, recommended_value)
        Adp->>Twin: Lock + mutate APState (channel/freq, width, power, OBSS-PD)
        Twin-->>Adp: (prev_snapshot, new_snapshot)
        API->>DB: Append PlannerAudit (status=committed, snapshots, SHA-256 hash chain)
        API-->>Op: 200 OK (rollback_token, applied_action, entry_hash)
    end

    Note over Twin,DB: Next ticks: Auto-Rollback Watchdog checks 3-tick post-commit QoE
    alt Post-commit QoE drops >10% vs pre-commit baseline
        Twin->>Twin: Restore prev_snapshot automatically
        Twin->>DB: Append AUTO_ROLLBACK audit row + mark rolled_back_by_token
        Twin-->>Op: SSE event "rollback"
    else Manual operator rollback
        Op->>API: POST /planner/rollback (rollback_token)
        API->>DB: Verify exists (404), status=="committed" (409), not reverted (409)
        API->>Adp: restore_config(ap_id, prev_snapshot)
        API->>DB: Append ROLLBACK audit row + link token
        API-->>Op: 200 OK (status=rolled_back)
    end
```

---

## 4. Multi-Timescale Control Loop Design

| Loop | Timescale | Trigger | Primary Modules | Action Scope |
| :--- | :--- | :--- | :--- | :--- |
| **Fast Loop** | Seconds – Minutes | Background tick (`SIMULATOR_INTERVAL_SECONDS`) + EWMA/CUSUM alerts | `additional_radio.py`, `interference_classifier.py`, `change_detection.py`, `recommendation_engine.py` | Reactive channel move, width tightening, OBSS-PD tweak, auto-rollback watchdog |
| **Slow Loop** | Hours – Days (or On-Demand) | Scheduled window / operator API trigger | `graph_planner.py`, `bayesian_optimizer.py` | Site-wide Welsh-Powell channel plan + GP-BO co-tuning of width, TX power, OBSS-PD |
| **Event Loop** | Incident-Driven | `POST /api/v1/scenario/set` / quiet-hours policy | `scenario_engine.py`, `policy_loader.py` | Time-bounded microwave/BLE bursts, `exam_hall` change freeze, emergency cooldown |

---

## 5. Physics-Based RF Simulation Pipeline

Each tick steps **every AP inside one shared floor `WirelessEnvironment`** so APs experience true co-channel and adjacent-channel overlap:

```mermaid
flowchart LR
    Env["Shared Floor Geometry (40x30 m, Concrete/Drywall/Glass Walls)"]
    Prop["Propagation: FSPL + Log-Distance (n=3.0) + Wall Ray-Casting"]
    Chan["Channel Model: Log-Normal Shadowing + Rician/Rayleigh Fading"]
    Intf["Interference: Peer AP Overlap (scaled by OBSS-PD) + Active Emitter"]
    Rx["Receiver: kTB Thermal Floor + RSSI / SNR / SINR"]
    PHY["802.11ax PHY: SINR -> MCS 0-11, Streams, Rate, PER"]
    MAC["MAC Layer: CSMA/CA Backoff, A-MPDU Aggregation, Collisions"]
    Traf["Traffic Model: Mathis TCP Throughput + M/M/1 Queueing Delay"]
    QoE["App-Weighted QoE (0-100) + Rep-Client Single-Link Snapshot"]
    Scan["Dedicated Sensing Radio: Band-Accurate Burst/FHSS/Sweep FFT"]

    Env --> Prop --> Chan --> Intf --> Rx --> PHY --> MAC --> Traf --> QoE
    Env --> Scan
```

**Why a representative client is chosen:** Averaging log-scale `dB` quantities (`path_loss_db`, `sinr_db`, `estimated_rx_power_dbm`) across clients is physically invalid. Selecting the single client closest to mean distance preserves an internally consistent causal link chain end-to-end.

---

## 6. Offline Dual-Twin Counterfactual Replay Pipeline

```mermaid
flowchart TB
    Seed["Fixed Seed + Scenario Trace + Shared Client Mobility"]
    Seed --> TwinA["Twin A (Baseline): Static AP Configs"]
    Seed --> TwinB["Twin B (RRM-Plus): D-UCB1 + MLP + EWMA/CUSUM + Policy Guardrails + Mutations + Watchdog"]
    TwinA --> Agg["Aggregate Appendix A KPIs (QoE, P95 Retry, P95 UL PER, Edge Mbps, Latency, Steer %)"]
    TwinB --> Agg
    TwinA --> Boot["Paired Non-Parametric Bootstrap (95% CI) + Operational Counts"]
    TwinB --> Boot
    Agg --> BO["Optional GP-BO Run Over Real Simulator"]
    Boot --> Out["Persisted JSON Report (artifacts/replay/replay_24h_*.json)"]
    BO --> Out
```

For runs `> 24h` or `async_job=true`, `POST /api/v1/replay/run` immediately returns **`202 Accepted`** with a `job_id`, executes on the bounded `ThreadPoolExecutor`, persists progress in `replay_jobs`, and surfaces completion via `GET /api/v1/jobs/{job_id}`.

---

## 7. Database Schema (Entity-Relationship Overview)

```mermaid
erDiagram
    TELEMETRY {
        int id PK
        datetime timestamp "indexed (ap_id, timestamp)"
        string ap_id
        int channel
        int channel_width
        float tx_power
        float obss_pd_dbm
        float rssi
        float snr
        float sinr_db
        float noise_floor
        float airtime_utilization
        float retry_rate
        float uplink_per
        float qoe_score
        json spectrum_snapshot
        string ssid_role
        string rf_domain
        string rtt_bin_m
        float sensing_airtime_percent
    }
    ALERT {
        int id PK
        datetime timestamp "indexed (ap_id, timestamp)"
        string ap_id
        string alert_type
        string metric
        float value
        float threshold
    }
    RECOMMENDATION {
        int id PK
        datetime timestamp "indexed (ap_id, timestamp)"
        string ap_id
        string action
        string current_value
        string recommended_value
        float confidence
        string root_cause
        float expected_qoe_gain
    }
    PLANNER_AUDIT {
        int id PK
        datetime timestamp "indexed (ap_id, timestamp)"
        string ap_id
        string rf_domain
        string action
        string status
        string rollback_token "indexed"
        string rolled_back_by_token
        json prev_snapshot
        json new_snapshot
        string prev_hash
        string entry_hash
    }
    SCENARIO_EVENT {
        int id PK
        string ap_id
        datetime start_time
        datetime end_time
        string scenario_name
        string root_cause
    }
    AB_EXPERIMENTS {
        int id PK
        string experiment_id UK
        bool enabled
        float treatment_fraction
        datetime updated_at
    }
    REPLAY_JOBS {
        string job_id PK
        string job_type
        string status "indexed"
        json params
        json result
        text error
    }
```

SQLite runs with **`journal_mode=WAL`**, `synchronous=NORMAL`, and `busy_timeout=10000` so concurrent simulator writes and API reads never lock each other out. Alembic (`migrations/versions/0001_initial_schema.py`) manages schema evolution for both SQLite and PostgreSQL 16.

---

## 8. Deployment & Security Topology

```mermaid
flowchart LR
    User["Browser / API Client"] -->|HTTP :8080| Nginx["Nginx Container (SPA + Unbuffered SSE Proxy)"]
    Nginx -->|/api/v1 & /health| API["FastAPI Container (non-root user 'rrm', :8000)"]
    API --> Vol[("Persistent Volume (/app/data SQLite WAL)")]
    API -.->|Optional Profile| PG[("PostgreSQL 16 Container (:5432)")]
    Prom["Prometheus Container (:9090)"] -->|Scrape /ops/metrics| API
```

- **Auth boundary**: When `RRM_ENV=production`, `RRM_DEV_AUTH_BYPASS` is unconditionally disabled, the dev-token endpoint returns `404`, and `RRM_JWT_SECRET` is required before DB initialization. Authenticated SSE streams (`/api/v1/stream`) validate in-memory Bearer JWT / `X-API-Key` credentials on connect (no credentials in URLs).
- **Role hierarchy**: `viewer` (read feeds/metrics/audit/`POST /classifier/predict`/SSE) < `operator` (commit/rollback/BO/replay/A/B toggle/scenarios) < `admin` (retrain MLP, edit policy YAML, A/B bypass).
- **Single-worker deployment boundary**: Run one API process per database for the embedded simulator and job runner. Watchdog restores and isolated replay writes route through `APControllerAdapter` under an `RLock`, and `reconcile_stale_jobs()` marks interrupted queued/running jobs on startup.
- **Observability split**: Business KPIs live at `GET /api/v1/metrics`; operational Prometheus telemetry lives at `GET /ops/metrics`; probes split into `/health/live` and `/health/ready`.

---

## 9. Path from Modular Monolith → Enterprise Fleet Scale

| Component Today (Modular Monolith) | Enterprise Scale Replacement (Zero Rewrite of Core Logic) |
| :--- | :--- |
| `SimulatedControllerAdapter` | Arista CV-CUE REST / gNMI / NETCONF adapter behind `APControllerAdapter` |
| SQLite WAL (`rrm_database.db`) | PostgreSQL 16 + TimescaleDB hypertables + S3 Parquet cold archive |
| `ThreadPoolExecutor` + `replay_jobs` | Celery / Arq worker pool backed by Redis or SQS |
| In-process SSE pub/sub queues | Redis Pub/Sub / Kafka fan-out across stateless API replicas |
| In-process sliding-window rate limiter | Redis-backed rate limiting at API gateway / Envoy |
| Local HS256 JWT / env API keys | OIDC/SSO (Okta/Entra) + Vault/KMS secret & privacy-salt rotation |
| Synthetic FFT NumPy MLP (`v3.0.0`) | ONNX/TensorRT TinyML model trained on real AP IQ captures |
| Greedy spatial coloring + GP-BO | GNN coupling predictor + offline Safe RL (CQL/RCPO) gated by identical guardrails |
