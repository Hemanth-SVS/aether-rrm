# AetherRRM — Client-Centric Closed-Loop Wi-Fi RRM

[![CI](https://github.com/Hemanth-SVS/aether-rrm/actions/workflows/ci.yml/badge.svg)](https://github.com/Hemanth-SVS/aether-rrm/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19](https://img.shields.io/badge/react-19-61dafb)
![Tests](https://img.shields.io/badge/pytest-103%20passed%20%7C%2091.21%25%20cov-brightgreen)
![Classifier](https://img.shields.io/badge/classifier%20v3.0-9%2F9%20stress%20tests%20%7C%20ECE%200.022-success)
![Lint](https://img.shields.io/badge/ruff%20%26%20eslint-0%20errors-success)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

**AetherRRM** *(built for the Arista Networks Inter-IIT Tech Meet 14.0 `RRM-Plus` problem statement)* is a production-structured **modular monolith** implementing a closed-loop, client-aware enterprise Wi-Fi Radio Resource Management control plane.

> **Engineering honesty:** Every metric below comes directly from real local execution in this repository. Telemetry comes from a physics-based digital twin — this is **not** a live hardware AP controller. Items requiring physical AP hardware or multi-site field data (GNN on recorded graphs, Safe RL/CQL, hardware 802.11mc RTT, live 7-day two-site A/B) are explicitly separated as future work.

---

## Operator console

The console uses strict TypeScript, React 19 and Vite 8 in a light engineering-paper layout (`IBM Plex Sans` + `IBM Plex Mono`, hairline grid, zero gradient/card-soup styling). Every capture below comes from the FastAPI digital twin — no physical AP pilot or recorded IQ data is represented.

![Overview with the sampled FFT, time series and radio inspector](docs/images/overview.png)

| BO & Spatial Graph | Client View & Fleet |
| :---: | :---: |
| ![Bayesian optimization convergence and AP spatial coupling graph](docs/images/bo_graph_plan.png) | ![Client view, 802.11k/v neighbor rankings, control loops and jobs](docs/images/fleet.png) |

| Sensing & Multi-Label ML (`v3.0.0`) | Planner & SHA-256 Audit |
| :---: | :---: |
| ![D-UCB1 scheduling, confusion matrix and 9/9 stress-test scorecard](docs/images/sensing_classifier.png) | ![PR-style diffs, guardrail checklist, commit and rollback ledger](docs/images/commit.png) |

<details>
<summary><strong>More screenshots (A/B & Replay, Causal Chain, Dry Run, Rollback, Mobile)</strong></summary>

| A/B Holdout, Dual-Twin Replay & YAML Policies | Mobile Radio Inspector (`375px`) |
| :---: | :---: |
| ![A/B holdout, counterfactual replay and YAML policy editor](docs/images/experiments.png) | ![Mobile inspector sheet](docs/images/mobile-inspector.png) |

Additional workflow captures: [Causal metric chain](docs/images/chain.png) · [Dry run](docs/images/dry-run.png) · [Rollback and chain verification](docs/images/rollback.png)

</details>

[Verification and deployment notes](docs/VERIFICATION.md) cover the isolated browser suite, schema generation, single-worker deployment and lockfile updates.

---

## Closed-Loop Architecture

Traditional AP-centric RRM relies on sparse ceiling-side scans and static thresholds. It misses short-burst non-Wi-Fi interferers (microwaves, BLE FHSS, Zigbee), ignores the client's hidden-node view, and risks destabilizing networks with unguarded configuration churn.

**AetherRRM** decouples sensing, ML, optimization, policy guardrails, and execution inside a clean modular monolith:

```mermaid
flowchart LR
    Env["Shared-Floor RF Digital Twin"]
    S["1. Sensing Radio (D-UCB1, <2% SLA)"]
    C["2. Multi-Label MLP v3.0 + EWMA/CUSUM"]
    D["3. Root-Cause Engine & Proposals"]
    O["Slow Loop: Graph Coloring + GP-BO"]
    G["4. YAML Policy Guardrails + A/B Gate"]
    A["5. APControllerAdapter (RLock)"]
    L["SHA-256 Hash-Chained Audit Log"]
    W["Auto-Rollback Watchdog"]

    Env --> S --> C --> D --> G
    O --> G
    G -- "Pass" --> A --> L --> W
    G -- "Block" --> L
    W -- "QoE degrades >10%" --> A
    W -- "Healthy" --> Env
```

Full visual system architecture, sequence diagrams, ER schema, and enterprise scaling map live in **[docs/ARCHITECTURE_PIPELINE.md](docs/ARCHITECTURE_PIPELINE.md)**.

---

## Verified Metrics (Measured on This Repo)

| Check | Result | Command / Source |
| :--- | :--- | :--- |
| **Backend tests & coverage** | **103 passed, 0 failed** · **91.21% total coverage** | `pytest --cov=src` |
| **Backend lint** | **0 errors** | `ruff check` |
| **Frontend lint & build** | **0 errors, 0 warnings** · six Vitest tests · three Playwright viewports | `npx tsc --noEmit && npm run lint && npm test && npm run build && npm run e2e` |
| **Alembic migration** | `0001_initial_schema` applies cleanly on isolated SQLite | `alembic upgrade head` |
| **Non-Wi-Fi classifier (`v3.0.0`, multi-label BCE)** | **9/9 stress tests PASS** (clean FPR **0.0%**, 40/80 MHz MW **100%**, Wi-Fi+BLE **100%**, OOD abstention **100%**) · **85.0% macro-F1 · 88.0% micro-F1 · 94.3% Hamming acc · ECE 0.0216** · **0.0015 ms/sample · 17.9 KB** | `artifacts/models/interference_classifier_meta.json` |
| **24h dual-twin replay (seed 42, 3 APs, 720 steps)** | Avg QoE **47.01 → 61.66 (+31.17%)**, 95% CI `[+13.48, +15.80]` · P95 retry **0.631 → 0.464 (-26.55%)** · Avg throughput **4.03 → 6.09 Mbps (+51.30%)** · Sensing airtime **0.033% (<2% PASS)** · **24 commits, 69 blocked by guardrails, 19 auto-rollbacks** | `artifacts/replay/replay_24h_2026-12-31T20-38-55.174038.json` |

### Honest SLO Notes from the 24h Replay
- `sensing_airtime_below_2_percent`: **PASS** (`0.0333%` measured vs `2.0%` SLA)
- `p95_retries_below_8_percent`: **FAIL** (`46.35%`) and `p95_uplink_per_below_12_percent`: **FAIL** (`57.94%`) because the synthetic stress trace injects severe microwave/congestion scenarios continuously every 30 minutes.
- `config_churn_lte_0_2_per_ap_day`: **FAIL** (`8.0` changes/AP/day vs `0.2` steady-state SLA) because emergency noise-floor incidents trigger a 2-hour emergency cooldown rather than the 4-hour normal budget.
- `p95_latency_ms`: **47.1 s → 24.1 s (-48.84%)** — extreme queueing delay reflects M/M/1 overload under synthetic saturated conference/microwave bursts.

---

## Core Engineering Highlights

- **Validated Policy-as-Code (`PyYAML` + Pydantic v2)**: `config/policies/{default_slo,change_guardrails,privacy_retention}.yaml` are strictly validated and directly enforced across confidence floor, per-AP change budget, RF-domain blast radius, peak-hour window (with emergency bypass), per-role constraints (`voice_wlan` max 20 MHz, `exam_hall` read-only), regulatory/DFS checks, signed EIRP parsing (rejects `-5dBm`), and hysteresis deltas.
- **Band-Accurate Shared-Floor RF Digital Twin**: Fixed 2.4/5/6 GHz frequency mapping (ch 1 = `2412 MHz`, ch 6 = `2437 MHz`, 6 GHz ch 1 = `5955 MHz`), shared `WirelessEnvironment` with cross-AP co-channel & adjacent-channel overlap coupling, OBSS-PD spatial reuse, and burst-shaped FFT signatures (OFDM plateau, sweeping microwave magnetron, hopped BLE FHSS, DSSS Zigbee lobe, adjacent-channel edge skirt).
- **Multi-Label TinyML-Scale Non-Wi-Fi Classifier (`v3.0.0`)**: 20 bandwidth-invariant physical-MHz & plateau-relative spike features (immune to 20/40/80 MHz FFT padding and catches BLE/Zigbee riding on top of flat Wi-Fi), 5 sigmoid heads trained with Binary Cross-Entropy + mini-batch Adam + L2 + cosine LR + best-val checkpointing on 1,960 stratified single + overlapping multi-emitter sweeps (`1176/392/392`). Includes explicit `clean` detection (`0.0%` FPR), **per-label Vector Temperature Scaling** (`ECE = 0.0216`), **tied-covariance Mahalanobis OOD abstention** (`uncertain`), and a persisted **9/9 stress-test scorecard** (`17.9 KB`, `<1 ms` cached API).
- **Discounted-UCB1 Sensing Scheduler**: Exponentially discounts stale interference history for non-stationary RF bursts, prioritizes DFS pre-scan/CAC channels, clamps dwell to stay `<2%` airtime, tracks *measured* airtime %, and keeps `GET /sensing/schedule` strictly read-only.
- **Numerically Stable Bayesian Optimization**: GP surrogate with RBF kernel, **Cholesky decomposition + adaptive jitter fallback**, target standardization, constrained role max width, evaluating candidates directly against the real `TelemetrySimulator`.
- **Spatial Graph Coloring Planner**: Builds coupling edges from physical AP `(x, y)` coordinates, path loss, TX power, and 20/40/80 MHz channel overlap; reports exact `conflicts_before`, `conflicts_after`, and `conflicts_resolved`.
- **Closed-Loop Controller Adapter + Hash-Chained Audit**: Mutations flow through `APControllerAdapter` (`SimulatedControllerAdapter` today; swap in CV-CUE/NETCONF later), gated by persisted **A/B experiment holdout**, protected by **SHA-256 hash-chained `PlannerAudit`** (`prev_hash`, `entry_hash`), idempotent rollback (`404`/`409` guards), and an **automatic post-commit rollback watchdog**.
- **Production Operations & Security**: Alembic migrations, SQLite WAL mode (+ Postgres 16 compose profile), grouped SQL queries (no N+1), DB-backed async job queue (`202 Accepted` for long replays), **SSE live stream** (`/api/v1/stream`) with polling fallback, JWT/API-key **RBAC** (`viewer` / `operator` / `admin`, dev bypass strictly disabled when `RRM_ENV=production`), rate limiting, security headers, RFC-7807 error format, `X-Request-ID` correlation IDs, structured JSON logging, `/health/live`, `/health/ready`, and Prometheus **`/ops/metrics`**.

---

## Project Layout

```text
aether-rrm/
├── .github/workflows/ci.yml        # GitHub Actions: ruff, pytest+cov, alembic, eslint, build, npm audit
├── config/
│   ├── policies/                   # default_slo.yaml, change_guardrails.yaml, privacy_retention.yaml
│   └── prometheus.yml              # Optional Prometheus scrape config for /ops/metrics
├── migrations/                     # Alembic env.py + 0001_initial_schema.py
├── src/
│   ├── analytics/                  # D-UCB1, MLP v3.0, GP-BO, graph coloring, policy loader,
│   │                               # EWMA/CUSUM+hysteresis, A/B stats, audit chain, controller adapter, replay
│   ├── api/                        # FastAPI app (main.py), /api/v1 routes, Pydantic v2 schemas
│   ├── database/                   # SQLAlchemy WAL engine/session + ORM models
│   ├── realistic_simulator/        # Shared-floor physics, 802.11ax PHY/MAC, sensing radio, QoE, scenarios
│   ├── simulator/                  # Thread-safe BackgroundSimulator + auto-rollback watchdog + SSE pub/sub
│   ├── jobs.py                     # Bounded thread-pool async job queue persisted in DB
│   ├── observability.py            # Structured JSON logs + request IDs + Prometheus metrics
│   └── security.py                 # JWT/API-key RBAC, rate limiter, HMAC pseudonymization, RTT bins
├── frontend/                       # Strict TypeScript + React 19 + Vite 8 NOC console (6 pages)
├── scripts/                        # setup.ps1, start-core.ps1, start-frontend.ps1, replay_24h.py, test-all.ps1
├── tests/                          # Isolated temp-DB conftest + 103 unit/integration/contract/concurrency tests
├── artifacts/
│   ├── models/                     # Persisted MLP v3.0 weights (.npz) & held-out metadata JSON
│   └── replay/                     # Verified dual-twin 24h replay JSON report
├── docs/                           # Architecture, tech stack, walkthrough, audits, ADRs & screenshots
├── Dockerfile.backend              # Multi-stage non-root Python 3.13 image
├── Dockerfile.frontend             # Node 22 build -> Nginx 1.27 Alpine with unbuffered SSE proxy
├── docker-compose.yml              # API + Postgres 16 + Frontend + optional Prometheus profile
├── LICENSE                         # MIT License
├── pyproject.toml                  # Single config for metadata, pytest, and ruff
├── requirements.txt                # Runtime-only Python dependencies
├── requirements-dev.txt            # Dev/test/lint dependencies
└── requirements.lock.txt           # Pinned snapshot of verified Python environment
```

---

## Quick Start

### Clone & Local Run (Windows PowerShell)

```powershell
git clone https://github.com/Hemanth-SVS/aether-rrm.git
cd aether-rrm

# 1. Install dependencies (one time)
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 2. Apply Alembic database migrations
.\.venv\Scripts\python.exe -m alembic upgrade head

# 3. Terminal 1 — FastAPI + Background Simulator (http://127.0.0.1:8000/docs)
powershell -ExecutionPolicy Bypass -File scripts\start-core.ps1

# 4. Terminal 2 — React NOC Dashboard (http://127.0.0.1:5173)
powershell -ExecutionPolicy Bypass -File scripts\start-frontend.ps1
```

### Docker Compose

```bash
docker compose up --build
# Frontend: http://localhost:8080  |  API Docs: http://localhost:8000/docs
# Optional Prometheus: docker compose --profile observability up --build (http://localhost:9090)
```

### Verify Everything

```powershell
powershell -ExecutionPolicy Bypass -File scripts\test-all.ps1
.\.venv\Scripts\python.exe scripts\replay_24h.py --hours 24 --policy --aps 3 --seed 42
```

---

## Key API Endpoints (`/api/v1/*`, Swagger at `/docs`)

| Group | Method & Path | Purpose | Min Role |
| :--- | :--- | :--- | :--- |
| Operations | `GET /health/live`, `GET /health/ready`, `GET /ops/metrics` | K8s probes & Prometheus operational metrics | Public |
| Stream | `GET /api/v1/stream` | Server-Sent Events live telemetry & rollback push | `viewer` |
| Telemetry | `GET /api/v1/telemetry`, `/alerts`, `/ap-status`, `/recommendations` | Paginated feeds & grouped fleet scorecard | `viewer` |
| Sensing & ML | `GET /api/v1/sensing`, `/sensing/schedule`, `POST /sensing/observe` | FFT snapshots, read-only D-UCB1 schedule, feedback | `viewer` / `operator` |
| Classifier | `GET /api/v1/classifier/metrics`, `POST /classifier/predict`, `POST /classifier/retrain` | Cached metrics, bounded FFT inference, admin retraining | `viewer` / `admin` |
| Client View | `GET /api/v1/client_view` | 802.11k/v neighbors, BSS-TM, RTT bins, HMAC privacy | `viewer` |
| Planner | `GET /api/v1/planner/propose`, `POST /commit`, `POST /rollback`, `GET /audit` | Guardrailed closed-loop control + SHA-256 chain check | `viewer` / `operator` |
| Optimization | `POST /api/v1/optimizer/bo`, `GET /planner/global` | Physics-backed GP-BO & spatial graph coloring | `operator` / `viewer` |
| Experiments | `GET /api/v1/experiments/ab`, `POST /experiments/ab/toggle` | Persisted A/B bucketing + Welch t-test & 95% CI | `viewer` / `operator` |
| Policies | `GET /api/v1/policies`, `GET/PUT /policies/{name}` | Validated YAML SLO/guardrail/privacy templates | `viewer` / `admin` |
| Replay & Jobs | `POST /api/v1/replay/run`, `GET /jobs`, `GET /jobs/{job_id}` | Sync/async dual-twin replay (`202 Accepted`) | `operator` / `viewer` |
| Simulator | `POST /api/v1/simulator/trigger`, `POST /scenario/set`, `GET /simulator/loops` | Manual step, validated incident injection, loop health | `operator` / `viewer` |

*(Unversioned aliases are mounted silently for backward compatibility.)*

---

## Security & Production Mode

Copy `.env.example` to `.env` for custom local settings. When `RRM_ENV=production`:
- `RRM_DEV_AUTH_BYPASS` is **always ignored**.
- `RRM_JWT_SECRET` is **mandatory** (startup fails fast if missing).
- Versioned control-plane endpoints, including SSE, require a valid `Authorization: Bearer <jwt>` or `X-API-Key` header matching the minimum RBAC role.
- Mutating endpoints apply per-IP sliding-window rate limiting; body size is capped at 1 MB; CORS uses explicit allow-lists; responses attach `X-Request-ID`, `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy`.

---

## Deep Documentation

- **[docs/ARCHITECTURE_PIPELINE.md](docs/ARCHITECTURE_PIPELINE.md)** — full visual system architecture, Mermaid pipeline diagrams, sequence diagrams, ER schema, deployment topology, and enterprise scaling map.
- **[docs/TECH_STACK_AND_KEYWORDS.md](docs/TECH_STACK_AND_KEYWORDS.md)** — complete evidence-backed tech stack, RF/ML/system-design/security glossary, and resume keyword bank.
- **[docs/END_TO_END_WALKTHROUGH.md](docs/END_TO_END_WALKTHROUGH.md)** — complete file-by-file, algorithm-by-algorithm walkthrough, live demo script, and interview Q&A.
- **[docs/COMPLIANCE_AUDIT.md](docs/COMPLIANCE_AUDIT.md)** — honest requirement-by-requirement traceability vs `Arista_H4_TechMeet14 (1).pdf`.
- **[docs/SYSTEM_DESIGN.md](docs/SYSTEM_DESIGN.md)** — architecture trade-offs, failure modes, and path to real AP fleets.
- **[docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md)** — threat posture, RBAC model, dependency status, and production boundaries.
- **[docs/DEVICE_SUCCESS_MATRIX.md](docs/DEVICE_SUCCESS_MATRIX.md)** — 802.11k/v device class steering matrix.
- **[NETWORK_MODEL.md](NETWORK_MODEL.md)** — RF propagation, fading, PHY/MAC, and QoE equations.

---

## Roadmap (Requires Physical Hardware / Field Data)

- Swap `SimulatedControllerAdapter` for Arista CV-CUE / gNMI / NETCONF controller execution
- Fine-tune the interference classifier on real AP IQ / SigMF captures
- Train a Graph Neural Network (GNN) on multi-site coupling graphs and benchmark offline Safe RL (CQL / RCPO) against GP-BO
- Add hardware 802.11mc FTM RTT measurements and run a live 7-day two-site A/B pilot

---

## License

Released under the [MIT License](LICENSE).
