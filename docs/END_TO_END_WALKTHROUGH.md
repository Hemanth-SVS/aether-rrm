# RRM-Plus v2.0 — Complete End-to-End Walkthrough

This guide walks through **every layer, algorithm, bug fix, API flow, demo step, and interview question** in `RRM_PLUS` from first principles. Read this top-to-bottom before presenting or interviewing.

---

## 1. The Big Picture (30-Second Elevator Pitch)

Enterprise Wi-Fi networks have dozens to thousands of Access Points (APs) sharing crowded 2.4 / 5 / 6 GHz spectrum. **Radio Resource Management (RRM)** automatically chooses each AP's channel, width, transmit power, and spatial-reuse threshold (`OBSS-PD`).

Legacy RRM is **lagging** (sparse scans miss short microwave/BLE bursts), **partial** (APs miss client-side hidden nodes), and **static** (rule thresholds flap under dynamic loads).

**RRM-Plus** prototypes Arista's dedicated sensing-radio + client-aware architecture as a **guarded, closed-loop modular monolith**:

1. **Sense** (`additional_radio.py` + `sensing_scheduler.py`): Dedicated radio sweeps FFT bins under a `<2%` airtime SLA using **Discounted UCB1** to focus dwell time on noisy channels while respecting DFS pre-scan priority.
2. **Classify & Detect** (`interference_classifier.py` + `change_detection.py`): A persisted **5.3 KB NumPy MLP** classifies spectral shapes (Wi-Fi, Bluetooth FHSS, Microwave magnetron, Zigbee DSSS, adjacent-channel leakage), while **EWMA + CUSUM + alarm hysteresis** catch transient spikes and persistent shifts without flapping.
3. **Diagnose & Optimize** (`recommendation_engine.py` + `bayesian_optimizer.py` + `graph_planner.py`): Root-cause scoring proposes fast mitigations; the slow loop runs **weighted greedy Welsh-Powell graph coloring** on physical AP coordinates + **Cholesky GP Bayesian Optimization** directly over the RF simulator.
4. **Guard** (`policy_loader.py` + `ab_experiment.py`): Validated `PyYAML` + Pydantic v2 policies enforce confidence floor, per-AP change budget, RF-domain blast radius, peak-hour window, per-role constraints (`voice_wlan` max 20 MHz, `exam_hall` read-only), DFS/regulatory bounds, signed EIRP, hysteresis deltas, and A/B holdout gating.
5. **Act, Audit & Recover** (`controller_adapter.py` + `audit_chain.py` + `generator.py`): Approved commits mutate the running digital-twin AP behind `APControllerAdapter`, append a **SHA-256 hash-chained `PlannerAudit`** record, support idempotent rollback (`404`/`409`), and are continuously watched by an **automatic post-commit rollback watchdog**.

---

## 2. Exact Request & Data Lifecycle (End-to-End Trace)

### A. Live Background Tick (`BackgroundSimulator.step()`)
1. Acquires `self._lock` (`threading.RLock`) so API mutations cannot race simulator state.
2. Updates scenario state machine (auto demo rotation or expiring `manual_override` injected via `POST /api/v1/scenario/set`).
3. Builds `TelemetrySimulator` using the **single shared floor `WirelessEnvironment`** and **all peer `APState`s** — so AP 1 and AP 2 on channel 36 genuinely experience co-channel interference, and `freq_mhz` always resolves via `channel_to_freq_mhz(channel)`.
4. Pipeline per client → per AP:
   - Propagation (`FSPL` + log-distance + wall ray-casting)
   - Channel fading (shadow + Rician/Rayleigh)
   - Interference (shared peer AP overlap scaled by `obss_pd_dbm` + active scenario emitter)
   - Receiver (`kTB` thermal noise + RSSI/SNR/SINR)
   - 802.11ax Link Adaptation (SINR → MCS 0–11, spatial streams, PHY rate, PER)
   - MAC layer (CSMA/CA backoff, A-MPDU aggregation, collision overhead)
   - Traffic model (Mathis TCP throughput + M/M/1 queueing delay)
   - Application-weighted QoE (`0–100`)
   - Representative client (nearest to mean distance) preserves single-link dB consistency.
5. Dedicated sensing scan runs FFT sweep with burst-level spectral shaping, feeds `sensing_scheduler.observe()` (updating D-UCB1 & rolling **measured** airtime %), and runs the persisted MLP classifier when energy exceeds noise floor.
6. Stores `Telemetry` with native JSON dict `spectrum_snapshot`, `ssid_role`, `rf_domain`, `channel_width`, `obss_pd_dbm`, `uplink_per`, `rtt_bin_m`, and `sensing_airtime_percent`.
7. Runs `ChangeDetectionEngine` (EWMA on retry/airtime, CUSUM on noise floor, 3-tick activation + 5-tick cooldown hysteresis) and persists `Alert` + ranked `Recommendation` rows.
8. Runs `_run_auto_rollback_watchdog()` checking every active `committed` change inside the observation window — automatically restoring `prev_snapshot` if 3-tick post-commit QoE drops `> auto_revert_on_kpi_degrade_percent`.
9. Publishes compact events to all **SSE subscribers** (`GET /api/v1/stream`).
10. Every 60 ticks, purges rows older than `privacy_retention.yaml` `retention_days`.

### B. Guarded Closed-Loop Commit (`POST /api/v1/planner/commit`)
1. Middleware assigns `X-Request-ID`, checks `<= 1 MB` body limit, tracks Prometheus latency/count histograms.
2. `require_role("operator")` verifies Bearer JWT / `X-API-Key` (or allows local dev bypass strictly when `RRM_ENV != production`).
3. Sliding-window rate limiter guards against abuse (`429`).
4. Loads policy bundle (`change_guardrails.yaml` + `default_slo.yaml`) and counts recent AP commits & distinct domain AP commits in the rolling change window.
5. Evaluates all 8+ guardrails (`confidence_floor`, `change_budget`, `blast_radius`, `time_window`, `role_slo_policy`, `regulatory_channel`/`eirp_limit`/`channel_width_set`/`obss_pd_bounds`, `hysteresis_*`, `no_empty_change`, and `ab_experiment_gate`).
6. If `dry_run=true` → writes `dry_run_passed`/`dry_run_blocked` audit row without mutating AP state.
7. If live & all passed → `SimulatedControllerAdapter.apply_action()` updates the running twin AP state (channel + freq, width, power, or OBSS-PD) and returns `(prev_snapshot, new_snapshot)`.
8. Appends SHA-256 hash-chained `PlannerAudit` row (`entry_hash = sha256(prev_hash + canonical_json)`).

### C. Idempotent Rollback (`POST /api/v1/planner/rollback`)
- Missing token → `404 Not Found`.
- Token belongs to `dry_run_*`, `blocked`, or `rolled_back` → `409 Conflict`.
- Token already has `rolled_back_by_token` → `409 Conflict`.
- Otherwise restores exact `prev_snapshot` via `SimulatedControllerAdapter.restore_config()`, sets `rolled_back_by_token` on original entry, and appends a new hash-chained `rolled_back` audit entry.

### D. Dual-Twin Counterfactual Replay (`scripts/replay_24h.py` or `POST /api/v1/replay/run`)
- Twin A (baseline) and Twin B (RRM-Plus) run in lockstep on identical seeded scenario events, floor geometry, and deep-copied client mobility traces.
- Twin B executes real D-UCB1 scheduling, real FFT sensing, real EWMA/CUSUM alerts, real guardrail checks (including 2-hour emergency cooldown), real AP mutations, and real rollback watchdog reversions.
- Reports Appendix A KPIs + **95% non-parametric bootstrap CIs** + real operational counts (commits, blocked, rollbacks, measured airtime %).
- Runs synchronously for short windows or as a **DB-backed background job (`202 Accepted` + `GET /api/v1/jobs/{job_id}`)** when `async_job=true` or `hours > 24`.

---

## 3. Critical Bugs Fixed from Prototype v1 → v2

| # | Bug Found in v1 | Fix in v2 |
| :--- | :--- | :--- |
| 1 | `CHANNEL_TO_FREQ_MHZ` had duplicate key `1: 5955.0` overwriting 2.4 GHz ch 1 | Separated `CHANNEL_6GHZ_TO_FREQ_MHZ` + `channel_to_freq_mhz(ch, band)` |
| 2 | `generator.py` hardcoded `freq_mhz=5180.0` even for 2.4 GHz ch 6 | Resolved via `channel_to_freq_mhz(state["channel"])` |
| 3 | Classifier accuracy was **20% (random guessing)** due to per-bin `duty_cycle` speckle, 5 GHz BLE/Zigbee/MW, and constant features | Band-accurate burst/FHSS/sweep shaping, 14 invariant features, Adam MLP, stratified 360/120/120 split, persisted artifact → **99.17% macro-F1 (synthetic)** |
| 4 | `_parse_simple_yaml()` silently dropped every YAML list (`telemetry_fields_excluded: {}`) | Replaced with `yaml.safe_load` + strict Pydantic v2 models + path-traversal validation |
| 5 | `_guardrails()` stripped `-` signs (`"-5dBm"` parsed as `+5.0`!) and ignored blast radius, peak hours, role SLOs, hysteresis | Regex signed parser + full policy-driven `evaluate_policy_guardrails()` |
| 6 | Replay harness hardcoded `+2.5` QoE, `* 0.88` retry, and hardcoded `True` SLO flags | Replaced with true dual-twin counterfactual replay & 95% bootstrap CIs |
| 7 | `POST /planner/commit` never mutated AP state; rollback didn't check status or double-rollback | `SimulatedControllerAdapter`, `404`/`409` guards, auto-rollback watchdog, SHA-256 hash chain |
| 8 | `GET /sensing/schedule` mutated bandit state on every GET; `POST /scenario/set` had no validation or lock | Read-only `peek_next()` + `POST /sensing/observe`; `threading.RLock`; `404`/`400` validation |
| 9 | Legacy `api.js` called `GET /optimizer/bo` (405!), ignored replay params, left 6 exports unused, and Vite stripped `/api` | Fixed method/body contracts, Vite `/api/v1` proxy, strict TypeScript console (`frontend/src/services/api.ts` + generated `api.generated.ts`), 6 routes with Vitest + Playwright E2E, OpenAPI drift check |
| 10 | `ScenarioEvent.__repr__` raised `AttributeError`; `spectrum_snapshot` double JSON-encoded; `uvicorn.run("main:app")` broken | Fixed all three; added SQLite WAL + Alembic + composite indexes + grouped queries |

---

## 4. Deep Dive: Algorithms & CS Concepts Used

- **Discounted UCB1 (Multi-Armed Bandit)** — `src/analytics/sensing_scheduler.py`:
  Uses discounted pull counts $\tilde{N}_i \leftarrow \gamma \tilde{N}_i$ ($\gamma=0.92$) so old microwave bursts decay smoothly. Score: $\bar{r}_i + c\sqrt{\ln(\max(2, \tilde{N})) / \tilde{N}_i}$. DFS channels preempt until CAC completes; dwell clamps to guarantee `<2%` airtime.
- **EWMA & CUSUM + Hysteresis** — `src/analytics/change_detection.py`:
  EWMA detects fast transient spikes (`retry_rate`, `airtime_utilization`); one-sided CUSUM ($S_t = \max(0, S_{t-1} + z_t - K)$) accumulates small persistent noise-floor drifts. Hysteresis (3 consecutive ticks + 5-tick cooldown) prevents oscillation.
- **NumPy Multi-Label BCE MLP (`v3.0.0`)** — `src/analytics/interference_classifier.py`:
  20 physical-MHz + plateau-relative spike features → Dense(64, ReLU) → Dense(5, Sigmoid) trained with Binary Cross-Entropy, mini-batch Adam ($\beta_1=0.9, \beta_2=0.999$), cosine LR decay, L2 weight decay (`1e-3`), and best-val checkpointing on 1,960 single + overlapping multi-emitter sweeps (`20/40/80 MHz`). Post-hoc **per-label Vector Temperature Scaling** (`ECE = 0.0216`), validation-tuned F1 thresholds, explicit `clean` empty-set output (`0.0%` FPR), and **tied-covariance Mahalanobis OOD abstention** (`uncertain`). Serialized in **17.9 KB** (weights + covariance inverse) with **9/9 stress tests passing**.
- **Gaussian Process Bayesian Optimization** — `src/analytics/bayesian_optimizer.py`:
  RBF kernel $k(x, x') = \exp(-\|x - x'\|^2 / 2\ell^2)$, Cholesky factorization with adaptive jitter fallback (avoids singular matrix crashes), target standardization, Latin-hypercube warm start, and vectorized Expected Improvement acquisition over real `TelemetrySimulator` calls.
- **Weighted Greedy Welsh-Powell Graph Coloring** — `src/analytics/graph_planner.py`:
  Orders APs by coupling degree descending, assigns channel minimizing weighted spectral overlap with already-assigned neighbors, breaks ties by keeping current channel (minimum churn).
- **SHA-256 Hash Chain (Tamper-Evident Log)** — `src/analytics/audit_chain.py`:
  Same primitive as append-only ledgers: altering or deleting any past `PlannerAudit` row breaks `prev_hash`/`entry_hash` verification immediately.
- **Statistical A/B Testing** — `src/analytics/ab_experiment.py`:
  Deterministic SHA-256 bucketing ensures stable holdout arms across restarts; reports Welch's t-test p-value, Cornish-Fisher df adjustment, sample-adequacy flag, and non-parametric bootstrap 95% CI.
- **System Design Patterns**:
  Modular monolith, Ports & Adapters (`APControllerAdapter`), Config-as-Code (`PyYAML` + Pydantic), CQRS-lite read/write separation (read-only `GET /sensing/schedule`, async `202` jobs), Write-Ahead Logging (SQLite WAL), graceful SSE→polling degradation, defense-in-depth RBAC + rate limit + headers + RFC-7807 errors.

---

## 5. 5-Minute Live Demo Script

1. **Start both servers** (`start-core.ps1` and `start-frontend.ps1`) and open `http://127.0.0.1:5173`.
2. **NOC Overview** (point out green `SSE Live` pill): switch APs, open **Explain Causal Metric Chain**, show FFT spectrum snapshot.
3. **Sensing & Classifier**: point out measured airtime `<2%` (`~0.03%–0.1%`), D-UCB1 dwell bars, **99.2% held-out macro-F1** confusion matrix, **5.3 KB / 0.001 ms** TinyML-scale footprint.
4. **Inject a live Microwave Burst**: in Swagger (`http://127.0.0.1:8000/docs`), call `POST /api/v1/scenario/set?ap_id=AP_001_Floor1&scenario_name=Microwave%20Burst&duration_seconds=90`. Return to Overview/Alerts to see noise spike & recommendations.
5. **Planner & Audit**: open a proposal, inspect the 8+ guardrail chips, run **Dry Run** (state unchanged), then **Commit (Twin)** (updates running AP channel & logs green `SHA-256 Audit Chain: VALID`), then click **Rollback** (restores prior channel; explain why double-rollback returns `409`).
6. **BO & Graph Plan**: run GP-BO over `Neighbor AP Congestion` (watch convergence curve), point out the SVG spatial interference graph resolving co-channel APs.
7. **A/B, Replay & Policies**: toggle treatment fraction, launch a 4h background dual-twin replay (`202` job polling), inspect `default_slo.yaml` & `privacy_retention.yaml`.
8. **Client View & Health**: highlight `No PII`, HMAC pseudonymization, coarse RTT bins, TCP/QUIC proxy, and `/ops/metrics` Prometheus text output.

---

## 6. High-Value Interview Questions & Strong Honest Answers

- **Q: Why a modular monolith instead of microservices + Kafka?**
  *A: At single-site/pilot scale, microservices add network latency, distributed transaction complexity, and ops overhead with zero benefit. Clean internal boundaries (`APControllerAdapter`, SQLAlchemy engine, DB-backed job queue) give us swap-ability today — we can extract the telemetry ingester or controller adapter into services once fleet scale demands it.*
- **Q: How do you prevent an AI mistake from taking down campus Wi-Fi?**
  *A: Proposals never touch AP state directly. Every mutation passes policy-driven guardrails (confidence floor, change budget, blast radius, peak-hour gate, role caps like `exam_hall` read-only, DFS/EIRP checks, hysteresis), A/B holdout gating, dry-run simulation, SHA-256 audited commits, and an automatic post-commit rollback watchdog.*
- **Q: Isn't 99.2% classifier macro-F1 suspiciously high?**
  *A: Great catch — it's 99.2% on a **synthetic held-out test set** where each class has a distinct physics-based spectral shape (OFDM plateau vs swept magnetron vs FHSS hops vs DSSS bell vs edge skirt). Even though distances, TX powers, and seeds are disjoint, real-world multipath, overlapping simultaneous emitters, and hardware front-end distortion will lower accuracy — that's why I report it explicitly as synthetic and keep a confidence floor + hysteresis before triggering actions.*
- **Q: Why didn't your 24h replay hit the `<8%` P95 retry SLO?**
  *A: Because our stress trace continuously cycles saturated microwave/conference scenarios across 3 APs with only 2–3 channels; I intentionally didn't massage thresholds or fake lifts. Compared to the identical baseline twin, RRM-Plus cut P95 retries by 26.6% (`0.631 → 0.464`), boosted average QoE by 31.2% (`47.01 → 61.66`, 95% CI `[+13.48, +15.80]`), and held sensing overhead to `0.033%`.*
- **Q: What's next for real hardware deployment?**
  *A: Swap `SimulatedControllerAdapter` for an Arista CV-CUE/gNMI adapter, replace SQLite with TimescaleDB/PostgreSQL, collect real IQ/FFT + 802.11k/v/mc captures to retrain the classifier and train a real GNN/CQL offline policy, and run a multi-week two-site A/B pilot.*
