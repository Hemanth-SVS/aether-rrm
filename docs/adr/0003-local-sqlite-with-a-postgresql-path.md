# ADR 0003: Use SQLite Locally, Preserve a PostgreSQL Migration Path

- Status: Accepted
- Date: 2026-08-07

## Context

The prototype needs zero-infrastructure startup while supporting time-series telemetry, planner audits, and concurrent local API/simulator access.

## Decision

Use SQLAlchemy with a local SQLite fallback when `DATABASE_URL` is unset. Support a configured database URL so PostgreSQL can replace SQLite without rewriting application query code.

## Consequences

- Positive: the project starts locally without Docker or a database server.
- Positive: ORM models, transaction handling, and query paths transfer to PostgreSQL.
- Negative: SQLite has limited concurrent-write and multi-node characteristics.
- Negative: the current schema needs migrations, retention, inventory relationships, and time-series indexing before production use.

## Production Trigger

Migrate when telemetry comes from real devices, multiple users need access, or retention/query volume exceeds local-development needs.
