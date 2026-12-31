# ADR 0001: Use a Modular Monolith and Simulation-First Development

- Status: Accepted
- Date: 2026-08-07

## Context

The project needs to demonstrate a client-aware Wi-Fi RRM feedback loop without access to production AP telemetry or controller APIs. Premature microservices, queues, and cloud infrastructure would add moving parts without a source of real distributed load.

## Decision

Run the simulator, analytics, API, and persistence as a modular Python application. Keep module boundaries explicit and expose all external access through FastAPI. Use one React dashboard as the presentation process.

## Consequences

- Positive: local development is fast, testable, repeatable, and easy to demonstrate.
- Positive: business boundaries are visible, so components can later be extracted if justified.
- Negative: the application cannot horizontally scale as-is; each replica would start its own simulator.
- Negative: SQLite and in-process scheduling are only suitable for the local prototype.

## Production Trigger

Move to independently deployed ingestion/analytics workers only after real AP events, required throughput, and failure-isolation needs are measured.
