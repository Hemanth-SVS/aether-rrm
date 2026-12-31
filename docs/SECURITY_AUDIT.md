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
- Container vulnerability scanning in addition to the dependency and source scans.

## Verification and remaining limits

Both the versioned and legacy stream routes check the viewer role before creating subscriptions. The console shares in-memory credentials across fetch requests and stream reconnects. Secrets stay out of URLs. Production startup explicitly checks the signing secret before database initialization. The dev-token endpoint returns 404 in production. An authenticated stream checks credentials on connection, so use bounded stream lifetimes at ingress for revocation-sensitive deployments.

The frontend lockfile includes React Router DOM 7.18.8. Axios was removed. CI enforces the production npm audit, pip-audit, Bandit at medium severity and higher, mypy, and container builds. See [verification notes](VERIFICATION.md) for scope. Public health, documentation and metrics paths should be restricted at ingress where appropriate.

Run a single API process per database for this embedded simulator and job pool. Controller writes and rollback are serialized against the watchdog. Failed audit writes attempt to restore the prior radio configuration. A process crash still requires operator reconciliation of radio state. The persisted audit chain is tamper-evident, and an independently stored head is needed to detect deletion of a suffix.
