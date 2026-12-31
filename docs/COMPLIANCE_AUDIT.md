# Problem Statement Compliance Audit (v2.0)

Source reviewed: `Arista_H4_TechMeet14 (1).pdf`

Every status below reflects **actual executed code and measured outputs**, never overstated claims.

## Verification Summary

- `pytest --cov=src`: **103 passed, 0 failed**, **91.21% total coverage**
- `ruff check` (core backend & new tests): **0 errors**
- `frontend`: Strict TypeScript, ESLint, Vite build, six Vitest tests and three Playwright viewport runs passed
- Alembic migration `0001_initial_schema`: **passed**
- Classifier v3.0 multi-label synthetic test (`1176/392/392`): **84.95% macro-F1, 88.03% micro-F1, 94.29% Hamming acc, 74.74% subset acc, 0.0% clean FPR, ECE 0.0216, 9/9 stress tests PASS, 0.0015 ms/sample, 17.9 KB**
- True 24h dual-twin replay (`replay_24h_2026-12-31T20-38-55.174038.json`): QoE `47.01 → 61.66 (+31.17%)`, P95 retry `0.631 → 0.464 (-26.55%)`, sensing airtime `0.0333% (<2% PASS)`, `24 commits / 69 guardrail-blocked / 19 auto-rollbacks`

## Multi-emitter power balance

The v3.0.0 metadata reports held-out synthetic recall of **0.6058 for Bluetooth** (104 positives) and **0.5694 for Zigbee** (72 positives). Those are aggregate label metrics. The single-emitter confusion matrix and nine curated stress scenarios answer different questions. In particular the Wi-Fi + BLE stress case places BLE much closer to the receiver.

Run `python -m scripts.emitter_balance` to reproduce the paired diagnostic. Both emitters sit 3 m from the simulated receiver on channel 6, centered at 2437 MHz. The Wi-Fi source uses 14 dBm and 20 MHz. BLE uses 2 MHz and Zigbee uses 3 MHz. Keep receiver noise settings and the same 60 sweep times and seeds per condition. Change only narrow-emitter transmit power. Count abstentions as misses.

| Narrow emitter minus Wi-Fi transmit power | BLE detections | Zigbee detections |
| --- | --- | --- |
| −20 dB | 0/60 | 0/60 |
| −10 dB | 0/60 | 0/60 |
| 0 dB | 0/60 | 0/60 |
| +10 dB | 20/60 | 51/60 |

With fixed geometry and noise, reducing relative power can bury a narrow spike in the wider Wi-Fi plateau. The table measures detection under a controlled power offset. It does not directly measure per-bin received SNR or attribute every test-set miss to masking. These are synthetic sweeps with no hardware accuracy claim. The shipped weights, calibration and thresholds are unchanged.

## Mid-Term Requirements

| PDF requirement | Status | Evidence | Remaining gap |
| --- | --- | --- | --- |
| Additional-radio sensing pipeline | Prototype | `additional_radio.py`, `/api/v1/sensing` | Simulated RF, not real AP radio |
| MAB adaptive dwell scheduling | Implemented | Discounted UCB1 + DFS priority (`sensing_scheduler.py`), wired to live loop, read-only GET | Real hardware dwell timing |
| Non-Wi-Fi classifier + metrics | Prototype (verified) | Multi-label BCE NumPy Adam MLP (`v3.0.0`), 20 physical-MHz + plateau features, vector T-scaling, Mahalanobis OOD gate, 9/9 stress tests PASS, cached `/classifier/metrics` | Real AP IQ captures needed |
| EWMA/CUSUM change detection | Implemented | `change_detection.py` + hysteresis (3-tick/5-tick) | Simulated stream |
| Sensing airtime `<2%` | Implemented (measured) | Measured rolling airtime `0.0333%` in 24h replay | Simulated sweep schedule |
| Client-view telemetry schema | Prototype | `/api/v1/client_view` (802.11k/v, HMAC IDs, coarse RTT bins, TCP/QUIC proxy) | No real management frames |
| SLO-driven safe-change planner | Implemented | `PyYAML` + Pydantic v2 policies enforced for budget, blast radius, peak hours, role caps, DFS, signed EIRP, hysteresis | Real AP controller push |
| A/B toggle & rollback | Implemented | DB-persisted A/B holdout + Welch t-test/bootstrap CI; idempotent rollback (`404`/`409`) + auto-rollback watchdog + SHA-256 chain | Live two-site pilot |
| Bayesian optimizer | Implemented | Cholesky GP + EI evaluating real `TelemetrySimulator` (`POST /optimizer/bo`) | Live site reward loop |
| Offline 24h replay report | Implemented | True dual-twin counterfactual replay (`scripts/replay_24h.py`, async `202` jobs) | Real recorded site logs |
| Dashboards | Implemented | 6 full React NOC pages wired to `/api/v1/*` + SSE stream | — |
| Mid-term KPIs | Partial (honest) | Replay beats baseline significantly (+31.2% QoE, -26.6% P95 retry, <2% airtime), but stress trace still exceeds 8% P95 retry & 0.2 churn SLAs | Real pilot calibration |

## End-Term Requirements

| PDF requirement | Status | Evidence | Remaining gap |
| --- | --- | --- | --- |
| Fast / Slow / Event multi-timescale loops | Prototype | `generator.py`, `/simulator/loops`, `/planner/global`, `/scenario/set` | Hardware orchestration |
| Slow global planner / graph coloring | Implemented | Spatial coordinate + path-loss + width-overlap Welsh-Powell coloring (`graph_planner.py`) | Real coupling measurements |
| GNN interference graph learning | Not implemented | — | Needs labeled multi-site graph dataset |
| Safe RL / CQL | Not implemented | — | Needs offline field replay + safety proofs |
| Causal inference / uplift | Partial | Dual-twin counterfactual replay + bootstrap 95% CI + Welch's t-test + causal chain UI | Quasi-experimental live holdout |
| Explainability reason codes | Implemented | Proposals, graph planner reason codes, causal metric chain modal | — |
| 802.11mc RTT bins | Simulated | Coarse distance bins (`0-5m`, `5-12m`, `12-22m`, `22m+`) in `client_view` | Real FTM hardware |
| TCP/QUIC RTT & loss variance | Simulated proxy | Derived passive proxy in `/client_view` | Packet capture / eBPF |
| SLO catalog per SSID/role | Implemented & enforced | `voice_wlan` max 20 MHz, `exam_hall` read-only, `guest` max 40 MHz | Live SSID mapping |
| Regulatory / DFS / EIRP | Implemented | DFS pre-scan priority & non-DFS channel gate, signed EIRP regex bounds | Live FCC/ETSI AFC API |
| Privacy & retention | Implemented | HMAC-SHA256 client IDs, `raw_mac`/`hostname`/`user_identity` excluded, periodic retention purge | Production KMS salt rotation |
| 7-day replay + live two-site A/B | Partial | CLI/async job supports up to 168h replay | No live two-site telemetry |
| Exportable policy templates | Implemented | `GET/PUT /api/v1/policies/{name}` validated YAML templates | — |
