# Deployment Strategy

## Purpose

This document defines how Aksara will move from a code change to a production deployment with controlled risk. It covers environments, artifact promotion, configuration, migrations, progressive delivery, rollback, and release gates.

Deployment technology is not selected. Commands, pipelines, and platform-specific controls are `TBD`.

## Environments

| Environment | Purpose | Data | Access |
|---|---|---|---|
| Local | Individual development and documentation work | Synthetic fixtures | Developer |
| Development | Integration of merged changes | Synthetic corpus | Engineering |
| Staging | Release candidate validation and evaluation | Synthetic corpus at benchmark scale | Engineering, security, evaluation |
| Production | Enterprise use | Enterprise corpus | Restricted operations |

Production data is never copied to lower environments. Staging uses a synthetic corpus sized to expose performance and retrieval issues.

## Environment Promotion

1. Merge to the main branch after review and required checks.
2. Build an immutable artifact and record its digest.
3. Deploy to development automatically.
4. Promote the same artifact to staging after smoke tests.
5. Run the benchmark and security suites in staging.
6. Approve production promotion through the release gate.
7. Deploy to production with progressive rollout.
8. Verify health, quality proxies, and authorization before full traffic.

Artifacts are promoted, not rebuilt. A rebuild invalidates the evidence gathered in staging.

## Configuration

- Configuration is externalized and environment-specific.
- Secrets come from managed identity or an approved secrets manager.
- Configuration changes are versioned and reviewed like code.
- A configuration hash is recorded with every deployment and evaluation run.
- Model identifiers, prompt versions, and thresholds are configuration, not hidden defaults.
- Environment variables follow the provisional names in [.env.example](../../.env.example); final names are TBD.

## Database and Index Migrations

- Migrations are backward compatible for at least one release to allow rollback.
- Destructive migrations require a separate, approved change with a backup and a rollback plan.
- Index mapping changes require a new index version and a rebuild, then an alias switch.
- Reindexing runs with progress reporting and does not mix old and new index versions in one query.
- Embedding model changes require a full re-embedding plan, not an in-place mix.

## Progressive Delivery

The rollout mechanism is `TBD` and will be chosen with the platform. Requirements:

- Route a small percentage of traffic to the new version first.
- Compare error rate, latency, abstention rate, and citation validation failures against the baseline.
- Automatically halt rollout on error or security signal thresholds.
- Keep the previous version available for immediate rollback.
- Never canary by exposing restricted content to a broader audience.

Blue/green and canary are both acceptable if the above holds.

## Release Gates

| Gate | Evidence |
|---|---|
| Build and unit tests | CI report |
| Integration tests | CI report |
| Retrieval and generation benchmark | Staging evaluation report |
| Security suite | Zero unauthorized retrieval; injection results reviewed |
| Secret and dependency scans | Clean reports |
| Documentation status | Updated labels and links |
| Operational readiness | Runbook and dashboards updated |

A failed hard gate blocks production deployment regardless of schedule pressure.

## Rollback

- Rollback is a first-class action, rehearsed before the first production release.
- The prior artifact and configuration remain deployable for a defined window.
- Data migrations must not make rollback impossible.
- Rollback triggers include error-rate breach, latency breach, authorization anomaly, and citation validation failure spike.
- After rollback, the failed release is analyzed and its gate evidence reviewed before another attempt.

## Access and Change Management

- Production access is limited to the platform operations role.
- Administrative changes require a second reviewer.
- Break-glass access is time-bound, justified, and audited.
- Emergency changes are permitted for SEV-1 incidents but must be reviewed afterward.
- Deployment events are recorded with actor, artifact digest, configuration hash, and timestamp.

## Observability During Deployment

Before full traffic:

- Health and readiness checks pass.
- A smoke query succeeds in Thai, English, and mixed language.
- Authorization filters are verified with a restricted test document.
- Citation validation returns valid references.
- Cost and token usage are within the expected range.
- Audit events are being written.

## Status

All deployment practices are `Planned`. No pipeline, environment, or infrastructure exists in this repository.
