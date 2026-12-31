# Device Success Matrix — 802.11k/v Client Compatibility (Simulated Assumptions)

This document summarizes expected client-view acquisition success by device class for the RRM-Plus prototype. Values are **model-derived assumptions** for demo and design defense — not measured from a live pilot.

## Measurement Types

| Standard | Capability | Prototype source |
| --- | --- | --- |
| 802.11k | Beacon / Link / Neighbor reports | `/client_view` neighbor rankings from AP telemetry |
| 802.11v | BSS Transition Management | `/client_view` steering acceptance rate (model-derived) |
| Passive | Uplink/downlink asymmetry, ACK variance | `/client_view` passive_inference block |

## Success Matrix by Device Class

| OUI prefix | OS / class | 802.11k support | BSS-TM acceptance | Notes |
| --- | --- | --- | --- | --- |
| Apple (00:03:93) | iOS / macOS | High | 88–92% | Strong k/v; FT roam capable |
| Intel (00:AA:00) | Windows laptop | High | 82–88% | Good neighbor reports |
| Samsung (00:12:FB) | Android phone | Medium | 75–85% | Vendor roam policies vary |
| Broadcom (00:10:18) | Mixed IoT/laptop | Medium | 70–80% | Power-save affects scan cadence |
| Qualcomm (00:0A:F5) | Android phone | Medium–High | 78–86% | Good SNR reporting |
| Generic IoT | Embedded | Low | 50–65% | Often no k/v; passive only |
| Legacy 802.11n | Older clients | Low | N/A | Passive inference only |

## Privacy Posture

- No raw MAC addresses collected in prototype API responses
- Client IDs are synthetic or ephemeral
- Retention: see `config/policies/privacy_retention.yaml`
- MDM: no agent mandated — standards-first + optional synthetic probes

## Pilot KPI Targets (Mid-Term PDF)

| KPI | Target | Prototype measurement path |
| --- | --- | --- |
| Edge-client throughput lift | +15–20% | 24h replay report (`scripts/replay_24h.py`) |
| P95 retry reduction | ≥20% | `/metrics` + replay harness |
| BSS-TM acceptance | >85% | `/client_view` steering block |
| Config churn | ≤0.2/AP/day | `/metrics` slo_attainment |
| Sensing airtime | <2% | `/sensing` + MAB scheduler budget |

## How to Regenerate Metrics

```powershell
python scripts\replay_24h.py --hours 24 --policy --aps 3
```

Report artifacts are written to `artifacts/replay/`.
