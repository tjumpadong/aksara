# Operations Documentation

## Purpose

This section defines how Aksara will be operated: health checks, incident response, deployment, recovery, and routine maintenance. The platform stack is recorded in [ADR-0011](../decisions/adr-0011-azure-technology-stack.md); commands that depend on a deployed environment remain `TBD`.

## Documents

| Document | Purpose |
|---|---|
| [Runbook](RUNBOOK.md) | Health checks and incident procedures |
| [Deployment strategy](deployment-strategy.md) | Environments, promotion, rollout, and rollback |
| [Disaster recovery](disaster-recovery.md) | Recovery objectives, scenarios, and drills |
| [Performance baseline](performance-baseline.md) | Reproducible MVP performance measurements, bottlenecks, and before/after results |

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

Operational procedures remain `Planned`. The MVP performance baseline is `Implemented` as a reproducible mock-provider measurement; production-scale and real-provider benchmarks remain `Planned`. CI, packaging, and the infrastructure baseline exist, but no environment is deployed, so implementation-specific commands, dashboards, and thresholds remain `TBD`.
