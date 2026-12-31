# Team Onboarding

This project is a local prototype for client-aware Wi-Fi Radio Resource Management. It is written to be understandable by a software engineer who may not already know wireless networking.

## Mental Model

The system runs a synthetic enterprise Wi-Fi site. Each simulation step:

1. Chooses a scenario for each AP.
2. Generates client positions and traffic demand.
3. Runs RF and protocol models.
4. Stores telemetry in SQLite.
5. Runs EWMA/CUSUM change detection.
6. Produces ranked RRM recommendations.
7. Serves the results through FastAPI and dashboards.

## Key Files To Read

| File | Why it matters |
| --- | --- |
| `scripts/` | One-command setup, run, test, and cleanup helpers. |
| `src/api/main.py` | FastAPI app lifecycle, background simulator startup. |
| `src/api/routes.py` | Public API endpoints used by dashboards. |
| `src/database/models.py` | Persistent telemetry, alert, recommendation, and scenario tables. |
| `src/simulator/generator.py` | Main background simulation loop and DB writes. |
| `src/realistic_simulator/telemetry_simulator.py` | RF, PHY, MAC, traffic, and QoE pipeline. |
| `src/realistic_simulator/additional_radio.py` | Additional-radio spectrum sensing model. |
| `src/realistic_simulator/scenario_engine.py` | Repeatable demo scenarios. |
| `src/realistic_simulator/recommendation_engine.py` | Root-cause-aware recommendation ranking. |
| `src/analytics/change_detection.py` | EWMA/CUSUM anomaly detection. |
| `frontend/src/pages/Overview.jsx` | Main React dashboard page. |

## Development Rules

- Keep generated files out of source: `.venv/`, `node_modules/`, `frontend/dist/`, `.pytest_cache/`, and `rrm_database.db`.
- If database columns change, update `src/database/models.py`, `src/api/schemas.py`, tests, and migration notes together.
- If telemetry ordering changes, update both API docs and frontend assumptions. Current API behavior is chronological: oldest record first, newest record last.
- If recommendation logic changes, add or update tests in `tests/test_diagnostic_engine.py` and `tests/test_e2e_pipeline.py`.
- Keep dashboard calculations thin. The simulator/API should own physics and diagnosis; UI should present and explain returned values.

## Verification Before Handoff

```powershell
powershell -ExecutionPolicy Bypass -File scripts\test-all.ps1
```

The backend test suite should pass, and the frontend lint and production build should complete without errors.

## Daily Run Commands

One-time setup:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

Start the backend and simulator in terminal 1:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-core.ps1
```

Start React in terminal 2:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-frontend.ps1
```

## Useful Wi-Fi Terms

- RRM: Radio Resource Management, such as channel, power, width, OBSS-PD, and steering decisions.
- RSSI: Received signal strength in dBm.
- SNR/SINR: Signal quality compared with noise and interference.
- Airtime utilization: how busy the channel is.
- PER/retry rate: packet error or retransmission pressure.
- 802.11k/v: standards used for radio measurements, neighbor reports, and BSS transition management.
- QoE: user-visible quality such as throughput, latency, stability, and steering success.
