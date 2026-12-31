# AetherRRM architectural and design plan

**Phase 1 · Approved for implementation**

Reviewed `main` at `5c23b7d`. The README and compliance audit report 82 tests passing and 85% coverage. Phase 2 reproduced that baseline. See [verification notes](docs/VERIFICATION.md) for the implemented checks.

## Design system

Use one light engineering-paper theme. Keep the selected AP, observation time and **Digital twin** source visible during every decision. A single working surface uses whitespace, underlined tabs and 1 px dividers. No gradients, elevation, decorative badges or emoji.

| Token | Value and use |
| --- | --- |
| Canvas / surface / hover | `#FAFAF9` / `#FFFFFF` / `#F1F2EF` |
| Divider / control outline | `#E5E5E0` for decoration only / `#626861` for controls and secondary chart lines |
| Ink / muted / plot | `#141413` / `#525852` / `#36454F` |
| Accent | `#1E3A5F` for primary action, active rail marker and 2 px focus outline with 2 px offset |
| Pass / fail / caution | `#246041` / `#983E36` / `#7A500F` with text and symbols |
| Type | Self-host IBM Plex Sans and IBM Plex Mono. Use size/line height pairs in px of 28/34 for KPIs, 24/32 for pages, 18/26 for sections, 14/21 for body, 13/20 for tables and 12/18 for captions. Headings 600 with −0.02em tracking, body 400, controls 500. |
| Numbers | Tabular numerals. Mono for readings, radio tuples, AP IDs, timestamps, YAML, tokens and hashes. |
| Spacing / radius | 4, 8, 12, 16, 24, 32, 48 px. Square sections, 4 px controls, 8 px dialogs. Controls 36 px tall on desktop, 44 px touch targets. |

Calculated WCAG contrast on white / canvas is **18.43 / 17.65** for ink and **7.30 / 6.99** for muted text. White on accent is **11.50**. The weakest semantic text on hover is **6.07**. Verify ≥4.5:1 for rendered text, including ticks, tooltips, heatmap counts and interaction states. Use ink on neutral heatmap fills through `#CAD2CB` (minimum 11.93:1). Pair series with line patterns and labels.

## Strict TypeScript shell

React 19 and Vite 8 stay. Use CSS Grid for layout, MUI 9 for accessible controls and dialogs, Recharts for synchronized plots and SVG for coupling. Keep the six URLs and lazy-load route modules.

```text
main.tsx → App → ErrorBoundary → BrowserRouter → SessionProvider → ApProvider
  AppShell
    NavigationRail / MobileDrawer
    Workspace → ContextBar + ConnectionBanner + Outlet
    RadioInspector / InspectorSheet
    CausalChainSheet · ConfirmDialog
```

- **Rail** · 232 px with wordmark, six routes and utilities for SSE Live / Polling, server mode, AP count and API docs. Below 900 px use a hamburger drawer.
- **Workspace** · `minmax(0,1fr)` with 24 px gutters, 16 px on mobile. AP selector, mono radio tuple, scenario trigger and last sample time wrap independently. Collapse tables to labeled rows on narrow screens. Keep complete charts in document flow.
- **Inspector** · Toggleable 320 px column at ≥1280 px, overlay below that and full-width sheet on phones. Show current/proposed values, role cap, A/B arm, remaining policy-window budget, audit hash prefix, Trigger Step and Explain Chain. Restore focus on dismissal and support Escape.

| Route | Operator workflow |
| --- | --- |
| Overview · `/` | QoE, P95 retry, noise floor, active alerts and sensing airtime with sample scope. FFT power vs MHz, classifier result, synchronized RSSI/noise/SNR/PER/QoE plots, alerts, recommendations and five-step causal ledger. |
| Sensing & ML · `/sensing` | D-UCB1 dwell/reward axes with a separate percentage track for the <2% airtime target. Single-label confusion heatmap, per-class P/R/F1/threshold/temperature, clean FPR, ECE and synthetic stress results. Derive the pass count from v3.0.0 metadata, currently 9/9. |
| Planner & Audit · `/planner` | Inline −/+ field diffs. Expand eight gate groups including action-specific checks and A/B. Mark unevaluated gates pending. Dry Run, confirm Commit (Twin) or Rollback, then refresh chain validity and chronological history. Distinguish audited requests from applied changes. |
| BO & Graph · `/optimization` | Scenario, role width and iterations beside convergence and optimal tuple diff. Keyboard-selectable SVG nodes reveal weighted neighbors and before → after channels. Stack the split view when space is tight. |
| A/B & Replay · `/experiments` | Persisted arms, Welch test, bootstrap 95% CI and insufficient-sample state. Follow 202 jobs through queue, execution and terminal state. Compare twin KPIs in table and chart with actual SLO pass/fail. Syntax-highlight YAML and validate admin edits through existing policy PUT. |
| Client View & Fleet · `/system-status` | Fleet ledger with 802.11k/v neighbors, BSS-TM acceptance, coarse RTT bins, passive TCP/QUIC proxy, classifier, HMAC privacy statement, loop timestamps and job queue. |

## Phase 2 implementation order

### P0 · Protect contracts and operator actions

1. Require viewer authentication before subscribing to both stream paths. Use streaming fetch with the same in-memory Bearer JWT or `X-API-Key` headers as REST. Avoid credentials in URLs. Validate the production secret explicitly at lifespan entry, since secret lookup is currently lazy. Test missing/invalid credentials, production bypass denial, dev-token 404, local bypass and subscriber cleanup.
2. After database initialization and before serving, call `src/jobs.py::reconcile_stale_jobs()` once for the existing single-process runner. Mark queued/running rows failed with `Interrupted by server restart` and a finish time. Preserve terminal rows. Multiple runners would need ownership tracking first.
3. Keep YAML and persisted holdout checks authoritative at commit. Recheck the target field against current state and reject stale changes with 409. Route watchdog restores and isolated replay writes through controller adapters. Preserve replay physics, canonical SHA-256 payloads and rollback 404/409 semantics. Test simultaneous rollback attempts and verify the full chain.
4. Upgrade the pinned router and lockfile against the actual audit. Convert all source JS/JSX to strict TS/TSX. Generate types from FastAPI OpenAPI, explicitly model loose dictionaries, legacy snapshot strings, SSE events and 202 responses. Check schema drift. Remove mock/demo data substitution. Use MUI `size`, `slotProps` and filtered DOM props.

### P1 · Evidence, coverage and recovery

- Add optional server fields for environment, effective role limits and budget from the same committed-row query as enforcement. Never infer budget from a truncated audit page. Record observed per-channel dwell alongside reward during scheduler updates.
- `SpectrumSnapshot.to_dict()` omits bins. Save bounded frequency/power samples from the existing classifier sweep in `generator.py`. Keep legacy summaries separate and label missing bins. Show `ml_classification` for the matching AP and timestamp in Overview and Client View.
- Add viewer `POST /api/v1/classifier/predict` with bounded finite bins, ordered frequencies and validated bandwidth. Reuse feature extraction and cached inference for labels, probabilities, clean, abstention and OOD score. Keep schedule and metrics GETs read-only, including cache misses. Test zero sweeps and measure warm metrics latency against the <1 ms target.
- Document synthetic Bluetooth recall 0.6058 and Zigbee recall 0.5694 in the compliance audit. Vary relative emitter power at fixed noise and bandwidth to test masking by stronger Wi-Fi. Separate measured results from hypotheses and hardware claims.
- Test 202 submission, polling, failures, recovery, adapter actions and restoration. Replay still calls `RRMPolicyEngine`. Cover its proposal rules and retain `policy_loader` as the shared enforcement layer. Use coverage reports to close remaining gaps without exclusions.
- Use one cancellable stream with backoff and polling fallback. Label stale data. Offer sign-in on 401, explain 403, refresh conflicting state on 409 and retry reads on 503. Never automatically repeat a mutation.

### P2 · Verification and release

1. Reproduce the original test IDs in an isolated database. Run them after each backend change and migrate one route at a time. Compare seeded replay behavior and verify unchanged v3.0.0 weights and metadata against Git. Keep test policies and reports temporary.
2. Extend CI and `scripts/test-all.ps1` with type checks. Require `ruff check src tests scripts`, `mypy src/analytics src/api src/database src/security.py src/jobs.py src/observability.py`, `pytest --cov=src --cov-report=term-missing --cov-fail-under=90`, Alembic upgrade, `pip-audit` and `bandit -r src -ll`.
3. In `frontend/` require `npm ci`, `npx tsc --noEmit`, lint with zero warnings, Vitest API/component tests, production build and `npm audit --omit=dev --audit-level=high` without error suppression. Build both Dockerfiles from the repository root. Verify `frontend/dist`, deep links, docs and unbuffered SSE through Vite and Nginx.
4. Run `frontend/e2e/` against FastAPI and an isolated running twin. Capture all six routes at 1440×900, 1280×800 and 375×812 plus the sheet, scorecard, guarded commit/rollback, graph selection, completed replay, policies and fleet drill-down. Fail on console errors, React warnings, uncaught errors or horizontal overflow. Inspect every capture for contrast, clipping and usability, fix and repeat.
5. Document the superseded SQLite migration and lockfile regeneration. Refresh README images and measured results. Review the diff for secrets, databases, PII and artifact drift. Push to `origin main` only after approval and successful verification.
