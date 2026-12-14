# Operations Documentation

## Purpose

This section defines how Aksara will be operated: health checks, incident response, deployment, recovery, and routine maintenance. It is an initial operational baseline written before implementation, so commands that depend on the chosen technology stack are marked `TBD`.

## Documents

| Document | Purpose |
|---|---|
| [Runbook](RUNBOOK.md) | Health checks and incident procedures |
| [Deployment strategy](deployment-strategy.md) | Environments, promotion, rollout, and rollback |
| [Disaster recovery](disaster-recovery.md) | Recovery objectives, scenarios, and drills |

## Operating Principles

- Detect problems from symptoms, not from guesses. Every alert has a cause and a runbook entry.
- Fail closed on authorization and open on diagnostics. Never restore service by disabling a security control.
- Prefer reversible actions. Record every change with a correlation ID.
- Preserve evidence before remediation when a security event is suspected.
- Automate repeated procedures, then keep the manual fallback documented.
- Do not run destructive commands without explicit authorization.

## Ownership

| Area | Owner |
|---|---|
| Query API and retrieval | Platform engineering |
| Ingestion and indexing | Data engineering |
| Identity and authorization | Security engineering |
| Model providers and cost | AI engineering |
| Infrastructure and deployment | Platform operations |

Owners are placeholders until the team is formed.

## Status

All procedures are `Planned`. No service exists to operate. Implementation-specific commands, dashboards, and thresholds are `TBD`.
