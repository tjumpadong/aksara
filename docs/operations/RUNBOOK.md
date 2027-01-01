# Runbook

## Purpose

This runbook defines the planned operational procedures for Aksara. It is written for an on-call engineer who needs to diagnose and contain an incident without guessing.

No environment is deployed, so deployed commands, dashboard links, alerts, and thresholds remain `Planned`/`TBD`. The local MVP baseline implements the signals these procedures will use: anonymous `GET /health` liveness, authenticated `GET /ready` readiness (PostgreSQL ping), redacted structured JSON logs correlated by `X-Request-ID`, OpenTelemetry traces/metrics (optional console export), token/cost usage records, and content-free `aksara.audit` log events. See [Observability](observability.md) and the [MVP acceptance report](../release/mvp-acceptance-report.md).

**MVP alignment.** The shared API contract exposes only anonymous `GET /health`; the application adds an interim authenticated `GET /ready` probe outside the contract (Q12) that pings PostgreSQL. Malware quarantine and purge procedures reference excluded or internal-only capabilities (Q1/Q2/Q3); the MVP status endpoint exposes `stored`/`processing`/`retry_pending`/`failed`/`indexed`/`active` and safe `VersionFailure` details only.

## Scope

Covered: service health, incident triage, API failures, search failures, model provider failures, ingestion failures, queue backlogs, index inconsistency, credential rotation, document deletion, and recovery or rollback.

Not covered: application feature support, evaluation methodology, and security incident forensics beyond initial containment. Those are referenced elsewhere.

## Severity Levels

| Severity | Definition | Response target |
|---|---|---|
| SEV-1 | Confirmed or suspected unauthorized data access, or complete query outage | Immediate; page on-call and security |
| SEV-2 | Major degradation: high error rate, generation unavailable, ingestion stalled | 30 minutes |
| SEV-3 | Partial degradation or single-component failure with workaround | 2 hours |
| SEV-4 | Minor issue, no user impact, or routine maintenance | Next business day |

## First Actions for Any Incident

1. Acknowledge the alert and record the start time.
2. Open an incident record with a correlation ID.
3. Identify the affected path: query, ingestion, administration, or evaluation.
4. Check dashboards for the last known good deployment or configuration change.
5. Contain the impact before diagnosing root cause. Prefer rollback over speculative fixes.
6. If unauthorized access is suspected, preserve logs and audit records and notify the security owner before remediation.
7. Communicate status at a fixed cadence until resolved.

## Health Checks

| Check | What it proves | Expected | Command or endpoint |
|---|---|---|---|
| Query liveness | Process is running | HTTP 200 | `GET /health` (anonymous) |
| Query readiness | PostgreSQL is reachable (search/embedding/LLM not checked) | HTTP 200 | `GET /ready` (bearer token) |
| Embedding provider reachability | Query embedding can be generated | Success within timeout | `TBD` |
| Search backend health | Index is reachable and searchable | Healthy cluster status | `TBD` |
| Metadata store health | Authoritative metadata is reachable | Healthy connection | `TBD` |
| Queue health | Workers can consume and acknowledge | Depth stable, consumers active | `TBD` |
| Index freshness | Recent documents are retrievable | Within objective | `TBD` |
| Audit sink health | Security events are being written | Recent writes present | `TBD` |

Health endpoints must not require authentication in a way that prevents infrastructure probes, but must expose no sensitive detail.

## Incident Triage

```mermaid
flowchart TD
    ALERT["Alert or user report"] --> SCOPE{"User impact?"}
    SCOPE -->|"No"| LOW["SEV-4: record and schedule"]
    SCOPE -->|"Yes"| SEC{"Suspected unauthorized access?"}
    SEC -->|"Yes"| S1["SEV-1: contain, preserve evidence, notify security"]
    SEC -->|"No"| OUT{"Complete outage?"}
    OUT -->|"Yes"| S2["SEV-1: restore service or roll back"]
    OUT -->|"No"| DEG["SEV-2 or SEV-3: identify failing dependency"]
    DEG --> Q["Query path"]
    DEG --> I["Ingestion path"]
    DEG --> D["Data layer"]
    Q --> RUN1["Use path-specific procedure"]
    I --> RUN2["Use path-specific procedure"]
    D --> RUN3["Use path-specific procedure"]
```

## Procedure: API Failures

**Symptoms.** Elevated 5xx rate, timeouts, sudden latency increase, readiness failures.

**Diagnosis.**
1. Confirm whether the failure is at the gateway, query orchestration, or a dependency.
2. Check error codes and the most recent deployment or configuration change.
3. Check dependency health: identity provider, metadata store, search backend, model provider, audit sink.
4. Compare affected endpoints and regions.

**Actions.**
- If a recent deployment is the likely cause, roll back using the deployment procedure.
- If a dependency is failing, follow the dependency-specific procedure.
- If only one instance is unhealthy, remove it from rotation.
- If load is the cause, apply rate limits or scale the query tier within approved capacity.

**Verification.** Error rate returns to baseline for 15 minutes; smoke query succeeds for Thai, English, and mixed inputs.

**Commands.** `TBD`.

## Procedure: Search Service Failures

**Symptoms.** Retrieval errors, empty candidate sets, high retrieval latency, cluster health alerts.

**Diagnosis.**
1. Check cluster health, shard status, disk watermark, and node availability.
2. Confirm whether lexical, dense, or both retrievers are affected.
3. Check for recent index writes, reindex jobs, or mapping changes.
4. Verify that authorization filters are still applied.

**Actions.**
- If a single retriever is down, allow degraded mode and mark responses as degraded.
- If the cluster is unhealthy, pause ingestion writes and follow the search backend's recovery procedure.
- If disk pressure is the cause, archive or delete according to policy; do not delete audit data.
- Never disable authorization filtering to restore availability.

**Verification.** Retrieval returns authorized results for a smoke query; degraded flag is cleared; index freshness recovers.

**Commands.** `TBD`.

## Procedure: LLM Provider Failures

**Symptoms.** Generation timeouts, 429 responses, provider errors, sudden cost spikes, quality shifts after a provider model update.

**Diagnosis.**
1. Distinguish rate limiting, quota exhaustion, provider outage, and model regression.
2. Check provider status and current usage against quota.
3. Confirm whether embeddings are also affected.
4. Check whether a model version changed.

**Actions.**
- Apply bounded retries with backoff; do not retry indefinitely.
- If quota is exhausted, reduce concurrency or fail requests with a clear message.
- If the provider is down, return a typed degradation; do not substitute an ungrounded answer.
- If a model update caused a quality regression, pin the prior version or roll back the configuration.
- Preserve the request and response metadata, not the content, for post-incident analysis.

**Verification.** Generation succeeds within the latency budget; abstention and citation validation still function; cost returns to baseline.

**Commands.** `TBD`.

## Procedure: Ingestion Failures

**Symptoms.** Documents stuck in processing, repeated job failures, low extraction yield, quarantine alerts.

**Diagnosis.**
1. Identify the failing stage from job diagnostics.
2. Check for a single document, a format family, or a systemic dependency failure.
3. Check embedding provider and queue health.
4. Confirm whether metadata or ACL validation failed.

**Actions.**
- Retry transient failures after the dependency recovers.
- Quarantine documents that fail validation or malware scanning.
- Flag low-yield extraction for manual review rather than indexing empty content.
- If a pipeline version caused the failure, pause the rollout and reprocess with the prior version.
- Never activate a document with missing ACL metadata.

**Verification.** A test document completes all stages; backlog decreases; no empty or unauthorized chunks are retrievable.

**Commands.** `TBD`.

## Procedure: Queue Backlogs

**Symptoms.** Growing queue depth, increasing job age, ingestion freshness breach, dead-letter growth.

**Diagnosis.**
1. Determine whether producers are outpacing consumers or consumers are failing.
2. Check worker health, error rate, and resource saturation.
3. Check for poison messages and retry storms.
4. Check provider rate limits for embeddings.

**Actions.**
- Scale consumers within approved limits.
- Pause non-critical batch ingestion to protect interactive submissions.
- Move repeatedly failing jobs to a dead-letter queue with diagnostics.
- Apply backpressure to producers rather than dropping accepted work.
- Do not delete queue messages to reduce depth without recording and reprocessing the work.

**Verification.** Queue age returns below objective; dead-letter count stable; accepted jobs are accounted for.

**Commands.** `TBD`.

## Procedure: Index Inconsistency

**Symptoms.** Deleted documents still retrievable, updated documents show old content, chunk counts mismatch metadata, citations point to missing passages.

**Diagnosis.**
1. Compare a sample of documents in metadata with index records.
2. Check for partial reindex, failed purge, or version activation errors.
3. Identify the time window and affected document versions.
4. Check whether a schema or mapping change was applied without a rebuild.

**Actions.**
- Stop serving the affected index alias or version if stale content is unauthorized or unsafe.
- Reprocess affected documents idempotently.
- Complete pending purges before re-enabling the alias.
- Rebuild the index from source and metadata if the inconsistency is widespread.
- Record every affected document and version for audit.

**Verification.** Sampled documents match metadata; deletion checks return no results; citation links resolve; retrieval metrics return to baseline.

**Commands.** `TBD`.

## Procedure: Credential Rotation

**Trigger.** Scheduled rotation, suspected exposure, staff departure, or provider requirement.

**Actions.**
1. Identify every consumer of the credential.
2. Create the new credential with least privilege.
3. Deploy the new credential to the secrets manager and workloads.
4. Verify successful use in a non-production environment first where possible.
5. Revoke the old credential after all consumers are confirmed.
6. Review audit logs for use of the old credential during the overlap.
7. Record the rotation and update the inventory.

**Emergency exposure.** Revoke first, then rotate. Preserve evidence and follow the security incident process. Removing a secret from Git history does not revoke it.

**Commands.** `TBD`. Destructive actions require approval.

## Procedure: Document Deletion

**Trigger.** Approved deletion request, retention expiry, or data-subject request.

**Actions.**
1. Verify authorization and approval for the deletion.
2. Mark the document version for deletion.
3. Purge index records, vectors, caches, and derived citations.
4. Remove or schedule removal of the source object according to retention policy.
5. Confirm that retrieval returns nothing for the deleted document.
6. Record an audit event with actor, document, version, and completion.
7. Confirm backup expiry behavior with the records owner.

**Safety.** Do not delete audit records. Do not bulk delete without a scoped list and a second reviewer. A partial purge remains open and is alerted.

**Commands.** `TBD`.

## Procedure: Recovery and Rollback

**Triggers.** Failed deployment, data corruption, index corruption, region outage, or a security incident requiring isolation.

**Rollback.**
1. Identify the last known good release and configuration.
2. Stop traffic to the unhealthy version.
3. Deploy the prior version and configuration.
4. Verify health, smoke queries, authorization, and citation validation.
5. Record the rollback and preserve logs from the failed version.

**Recovery.**
Follow [disaster-recovery.md](disaster-recovery.md). Restore data before restoring traffic. Validate authorization and audit behavior after restore.

**Commands.** `TBD`.

## Communication

- SEV-1 and SEV-2 incidents receive an initial status update within the response target and updates at a fixed cadence.
- Updates state impact, current mitigation, next action, and next update time.
- Post-incident review is required for SEV-1 and SEV-2, with corrective actions tracked to completion.
- Security incidents follow the confidential reporting process in [SECURITY.md](../../SECURITY.md).

## Related Documents

- [Deployment strategy](deployment-strategy.md)
- [Disaster recovery](disaster-recovery.md)
- [Observability and cost](../design/observability-and-cost.md)
- [Security testing](../security/security-testing.md)
- [Data protection](../security/data-protection.md)
