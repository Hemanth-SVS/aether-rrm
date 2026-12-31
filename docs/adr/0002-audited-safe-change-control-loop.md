# ADR 0002: Separate Diagnosis from Configuration Execution

- Status: Accepted
- Date: 2026-08-07

## Context

RRM changes can degrade coverage, increase interference, or cause churn when made too frequently. A diagnostic result is evidence, not authority to configure an AP.

## Decision

Persist a concrete recommendation first. The planner then evaluates confidence, cooldown, channel, power, and width guardrails. A dry run or demo commit creates a `PlannerAudit` row and rollback token. The prototype does not send a configuration command to a real AP.

## Consequences

- Positive: dashboard users can inspect the reason, expected impact, and guardrail outcome before a change.
- Positive: every decision has an operator and audit record.
- Positive: recommendation generation does not silently mutate simulator AP state.
- Negative: a production controller adapter is still required for actual change execution and read-back verification.

## Production Trigger

Add a controller adapter only with approval policy, idempotency keys, AP configuration read-back, canary rollout, real rollback, and device/regulatory validation.
