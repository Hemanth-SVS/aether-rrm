# Verification & Deployment Notes

This document summarizes the verified engineering checks for the **AetherRRM** modular monolith, how schema generation and browser E2E testing work, and the operational boundaries of the embedded simulator.

> All metrics and screenshots come from local runs against the physics-based digital twin. No live Arista AP hardware or real field IQ captures are represented.

---

## Verified Local Checks

| Check | Command | Observed Result |
| --- | --- | --- |
| **Backend tests & coverage** | `pytest --cov=src --cov-report=term-missing --cov-fail-under=90` | **103 passed** in `17.33s` · **91.21%** total coverage (`src/jobs.py` at 100%, threshold 90% met) |
| **Static typing (`mypy`)** | `mypy src/analytics src/api src/database src/security.py src/jobs.py src/observability.py` | `Success: no issues found in 22 source files` |
| **Alembic migration** | `alembic upgrade head` (isolated SQLite, no `PYTHONPATH`) | `0001_initial_schema` applies cleanly (`prepend_sys_path = .` in `alembic.ini`) |
| **Backend Docker image** | `docker build -f Dockerfile.backend -t aether-rrm-api .` | Built cleanly (`aether-rrm-api:latest`) |
| **Frontend Docker image** | `docker build -f Dockerfile.frontend -t aether-rrm-ui .` | Built cleanly (`aether-rrm-ui:latest`) |
| **Frontend checks** | `npx tsc --noEmit && npm run lint && npm test && npm run build && npm run e2e` | Type-check, lint, 6 Vitest tests, Vite build, and Playwright suite passed across `1440px`, `1280px`, and `375px` viewports |
| **Classifier warm API latency** | `timeit.repeat(get_classifier_metrics, number=1000, repeat=5)` | **0.034 ms** mean per call (median of 5 batches) |
| **24h dual-twin replay (`seed=42`, 3 APs, 720 steps)** | `run_replay(hours=24, num_aps=3, seed=42, apply_policy=True, run_bo=False)` | Avg QoE `47.01 → 61.66`, P95 retry `0.631 → 0.4635`, P95 UL PER `0.7887 → 0.5794`, sensing airtime `0.0333%` (`<2%` PASS), `24` commits, `69` blocked, `19` auto-rollbacks |

### Honest Replay SLO Caveats

In the synthetic 24-hour stress trace (continuous scenario cycling every 30 minutes):

- `sensing_airtime_below_2_percent`: **PASS** (`0.0333%`)
- `p95_retries_below_8_percent`: **FAIL** (`46.35%`)
- `p95_uplink_per_below_12_percent`: **FAIL** (`57.94%`)
- `config_churn_lte_0_2_per_ap_day`: **FAIL** (`8.0` changes/AP/day due to the 2-hour emergency cooldown on repeating synthetic incidents)

---

## OpenAPI Schema Generation

Frontend API types (`frontend/src/api.generated.ts`) are generated directly from the FastAPI OpenAPI schema so backend/frontend drift fails CI:

```bash
python -m scripts.export_openapi
npm --prefix frontend run schema
git diff --exit-code -- frontend/src/api.generated.ts
```

---

## Isolated Playwright Browser Suite

The E2E suite (`frontend/e2e/`) starts an isolated FastAPI simulator instance and exercises all six routes across desktop (`1440px`), laptop (`1280px`), and mobile (`375px`) viewports, checking layout, overflow, interactive planner dry-run/commit/rollback ledger refresh, rendered HTML text contrast, and SSE/polling updates.

Screenshots copied to `docs/images/` are captured from the `1440px` desktop run (plus `mobile-inspector.png` from `375px`). Raw capture directories (`frontend/captures/`, `frontend/playwright-report/`, `frontend/test-results/`) are ignored in Git and uploaded as a 7-day CI artifact.

---

## Lockfiles & Dependency Audits

- **Python:** `requirements.txt` (runtime), `requirements-dev.txt` (dev/test/lint/security), and `requirements.lock.txt` (pinned snapshot verified against `pip-audit` in a clean install — keeping unrelated host-venv packages like `pypdf` out of project audits).
- **Frontend:** `frontend/package-lock.json` updated to `react-router-dom` `7.18.8` with `axios` removed; CI enforces `npm audit --omit=dev --audit-level=high`.

---

## Single-Worker Deployment Boundary

Run a **single API worker process per database** for the embedded simulator and DB-backed background job pool:

- Controller mutations, auto-rollback watchdog checks, and rollbacks share an in-process `RLock` and serialize through `APControllerAdapter`.
- Startup recovery reconciles interrupted background jobs persisted in the database.
- Authenticated SSE streams (`/api/v1/stream`) validate credentials on connect using in-memory tokens (never URL query strings); configure bounded stream lifetimes at ingress when rapid token revocation is required.
- For multi-worker or multi-site production deployments, move the simulator/controller loop into a dedicated worker service backed by PostgreSQL/TimescaleDB and distributed locking.
