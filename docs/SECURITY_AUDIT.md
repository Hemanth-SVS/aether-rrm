# Security Audit Notes (v2.0)

- Reviewed: 2026-12-31
- Scope: backend API, authentication/RBAC, policy loader, audit integrity, frontend dependencies, and Docker config.

## Implemented Controls

| Control | Implementation | Evidence |
| --- | --- | --- |
| Authentication & RBAC | HS256 JWT + constant-time `X-API-Key` comparison; roles `viewer < operator < admin`. `RRM_DEV_AUTH_BYPASS` is **always ignored** when `RRM_ENV=production`. | `src/security.py`, `tests/test_production_upgrades.py` |
| Fail-fast secret handling | Production startup raises if `RRM_JWT_SECRET` is unset. | `src/security.py` |
| Rate limiting & payload cap | Per-IP sliding-window rate limiter on mutating endpoints; 1 MB body limit (`413`). | `src/security.py`, `src/api/main.py` |
| Browser & HTTP hardening | Explicit CORS origins, methods (`GET/POST/PUT/OPTIONS`), and headers; `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `X-Request-ID`. | `src/api/main.py` |
| Safe YAML & path-traversal guard | `yaml.safe_load` + Pydantic v2 schema validation; regex policy-name allow-list. | `src/analytics/policy_loader.py` |
| Tamper-evident audit log | SHA-256 hash chain (`prev_hash`, `entry_hash`) across `PlannerAudit` with automated verifier exposed at `GET /api/v1/planner/audit`. | `src/analytics/audit_chain.py` |
| Privacy by design | No raw MACs/hostnames/identities; HMAC-SHA256 pseudonymized IDs; coarse RTT bins; automated retention purge. | `config/policies/privacy_retention.yaml`, `src/security.py`, `src/simulator/generator.py` |
| Non-root container | Backend Dockerfile runs as unprivileged user `rrm`. | `Dockerfile.backend` |
| Dependency hygiene | Runtime deps separated (`requirements.txt`) from dev/test deps (`requirements-dev.txt`); CI runs `npm audit --omit=dev --audit-level=high`. | `requirements*.txt`, `.github/workflows/ci.yml` |

## Deliberate Prototype Boundaries (Before Internet-Facing / Hardware Deployment)

- External OIDC/SSO IdP (Okta/Entra/Keycloak) instead of local HS256 JWT issuance.
- Distributed rate limiter (Redis) instead of per-process sliding window.
- External secret manager / KMS (Vault, AWS Secrets Manager) with automated JWT & privacy-salt rotation.
- TLS termination at ingress / load balancer and mutual TLS to AP controllers.
- Write-once external audit sink (SIEM / S3 Object Lock) backing the SHA-256 DB chain.
- Automated `pip-audit` / `bandit` / Trivy container scans in CI.

## Known Frontend Advisory Status

Earlier audit noted a `react-router-dom` advisory affecting only React Server Components (RSC). This app is a pure client-rendered SPA (`BrowserRouter` + `Routes`) and never uses RSC/SSR APIs.
