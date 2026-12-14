# Disaster Recovery

## Purpose

This document defines recovery objectives, failure scenarios, backup expectations, and drill requirements for Aksara. It is a plan, not evidence of a working recovery capability.

## Recovery Objectives

| Objective | Proposed target | Notes |
|---|---|---|
| Recovery Time Objective (RTO) for query API | 4 hours | Restore service with core retrieval and answering |
| Recovery Time Objective for ingestion | 24 hours | Ingestion can resume after query service is stable |
| Recovery Point Objective (RPO) for metadata and ACLs | 15 minutes | Authoritative data; loss is a security risk |
| Recovery Point Objective for source documents | 1 hour | Depends on storage durability |
| Recovery Point Objective for indexes | Rebuildable | Reconstructed from source and metadata |
| Audit log RPO | 0 for acknowledged events | Security evidence must not be lost silently |

Targets are proposals. They will be re-baselined with the selected platform and enterprise requirements.

## Criticality Order

1. Identity and authorization metadata.
2. Document metadata and ACLs.
3. Audit log integrity.
4. Source documents.
5. Query serving capability.
6. Indexes, embeddings, and caches.
7. Evaluation data and reports.
8. Telemetry.

Indexes are last because they are derived and rebuildable. Authorization metadata is first because serving without it is unsafe.

## Failure Scenarios

| Scenario | Impact | Recovery approach |
|---|---|---|
| Single service instance failure | Partial capacity loss | Restart or replace; traffic shifts to healthy instances |
| Query tier outage | No answers | Redeploy from artifact; restore dependency connectivity |
| Search cluster corruption | Retrieval failure or stale results | Restore snapshot or rebuild index; verify ACL filters before traffic |
| Metadata store loss | Cannot authorize or resolve documents | Restore latest backup; reconcile with source; audit all changes |
| Document storage loss | Content unavailable | Restore from backup or re-sync from source systems |
| Region outage | Full service loss | Fail over to secondary region if provisioned; otherwise rebuild per RTO |
| Accidental mass deletion | Content and citations missing | Restore from backup; verify deletion intent; audit |
| Credential compromise | Unauthorized access risk | Revoke, rotate, isolate affected components, preserve evidence |
| Ransomware or destructive attack | Broad loss | Isolate, restore from immutable backups, involve security |
| Model provider outage | Degraded answering | Degrade or abstain; do not substitute ungrounded output |
| Audit sink loss | Missing security evidence | Fail closed for security-relevant operations; restore sink before resuming |

## Backup Strategy

| Data | Method | Frequency | Retention | Verification |
|---|---|---|---|---|
| Metadata and ACLs | Managed database backups plus point-in-time recovery | Continuous or 15 minutes | Per policy | Restore test monthly |
| Source documents | Versioned object storage with replication | Continuous | Per policy | Checksum audit |
| Search index | Snapshots where supported; otherwise rebuild | Daily | 14 days | Restore or rebuild test |
| Audit log | Append-only storage with immutability | Continuous | Compliance-defined | Integrity check |
| Configuration and secrets references | Version control and secrets manager backups | Per change | Per policy | Recovery drill |
| Evaluation datasets and results | Versioned storage | Per version | Long-lived | Checksum verification |

Backups are encrypted, access-controlled, and stored in a separate failure domain from production. Backup access is audited.

## Restore Procedure

1. Declare the incident and assign a recovery lead.
2. Identify the recovery point and confirm its integrity.
3. Restore metadata and ACLs first.
4. Restore source documents or re-sync from authoritative systems.
5. Rebuild or restore indexes, embeddings, and caches.
6. Validate authorization with the adversarial suite before serving traffic.
7. Restore query service and run smoke queries in Thai, English, and mixed language.
8. Verify audit writes and citation validation.
9. Resume ingestion after query stability.
10. Reconcile documents and versions created after the recovery point; record any loss.
11. Publish a recovery report with timeline, data-loss assessment, and corrective actions.

Commands and platform-specific steps are `TBD`.

## Restore Safety

- A restored environment must not silently broaden access. Validate ACLs before traffic.
- Deleted documents must not reappear because of a backup restore. Reconcile deletion records.
- Audit records from before and after recovery must remain distinguishable.
- Credentials restored from backup are treated as potentially compromised and rotated.
- Partial restores are marked incomplete and are not announced as recovered.

## Drills

| Drill | Frequency | Success criteria |
|---|---|---|
| Metadata restore | Quarterly | RTO and RPO met; ACLs verified |
| Index rebuild | Quarterly | Retrieval quality restored within target |
| Document deletion verification | Monthly | No residual retrievable content |
| Credential rotation | Quarterly | No consumer outage; audit clean |
| Region failover | Semiannual, if provisioned | Query service restored within RTO |
| Tabletop incident | Quarterly | Roles, communication, and decisions exercised |

Drills use synthetic data and are scheduled to avoid production impact. Results are recorded with timings and defects.

## Communication During Recovery

- Status updates state impact, recovery stage, data-loss risk, and next update time.
- Security incidents follow the confidential reporting process.
- Post-recovery review is mandatory for any event that required restore.

## Dependencies and Assumptions

- The cloud platform provides durable storage and managed backups.
- The identity provider remains available or has a documented degraded mode.
- Source systems can re-supply documents if storage is lost.
- The team has documented access to restore procedures and credentials.

These assumptions are unverified until the platform is selected and drills are executed.

## Status

All recovery capabilities are `Planned`. No backup, restore, or failover mechanism exists in this repository.
