# Data Protection

## Purpose

This document defines how Aksara classifies, handles, retains, and deletes data. It translates confidentiality requirements into concrete rules for storage, retrieval, prompts, telemetry, and backups.

This specification defines target controls; the MVP implements the controls recorded in the [MVP security review](mvp-security-review.md), with remaining target controls `Planned`.

**MVP alignment.** The shared MVP contract accepts classifications `Internal`, `Confidential`, and `Restricted` only; `Public` in the target table below is not accepted in the MVP ([ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md)). MVP authorization uses the classification/department/role-group matrix in [ADR-0007](../decisions/adr-0007-document-authorization.md), not per-document ACL fields, site scope, or tenant isolation (Q5). Malware scanning and OCR are excluded (Q1/Q7); deletion semantics remain internal with no HTTP endpoint (Q3).

## Data Classification

| Classification | Description | Typical examples | Handling intent |
|---|---|---|---|
| `Public` | Approved for external release | Public schedules, published notices | Target design only; not in the MVP contract or accepted metadata |
| `Internal` | Available to all employees | General HR guidance, station directories | Authenticated access; no external sharing |
| `Confidential` | Restricted to a department, role, or site | Operational procedures, maintenance records | Explicit ACL; minimized retrieval; restricted telemetry |
| `Restricted` | Highly sensitive, need-to-know | Investigation reports, safety incidents, personal data | Explicit grants, audit review, exclusion from broad evaluation |

Classification is mandatory metadata. A document without classification cannot be activated. Classification is an input to authorization, not a substitute for it.

## Data Lifecycle

| Stage | Rule |
|---|---|
| Collection | Ingest only from approved sources; record provenance and submitter |
| Storage | Encrypt source documents, derived text, metadata, and indexes |
| Use | Retrieve the minimum evidence required; authorize before and after retrieval |
| Sharing | Return only to authorized principals; citations re-authorized |
| Retention | Follow enterprise policy per classification and document type |
| Deletion | Remove source and all derived copies; verify completion |
| Archival | Exclude from default retrieval; retain according to policy |

## Encryption

- TLS protects all external and internal traffic.
- Encryption at rest covers document storage, metadata, index data, backups, and audit logs.
- Keys are managed by the cloud key service or an approved secrets manager; keys are never stored with data.
- Key rotation is scheduled and tested.
- Encryption keys and key material never appear in logs, prompts, or repository files.

Specific algorithms and key lengths are deployment decisions recorded in an ADR once the cloud platform is selected.

## Minimization

- Retrieval returns passages, not entire documents, unless the user explicitly opens a source they may read.
- Prompts contain only evidence needed for the question and minimal metadata.
- Logs and traces exclude document content, query text, prompts, completions, and personal data.
- Evaluation datasets are synthetic and reviewed before use.
- Administrative exports require approval, are time-bound, and are audited.
- Embeddings are treated as sensitive derived data because they can leak information.

## Personal Data

Personal data may appear in HR policies, incident reports, and employee records. The platform does not attempt to be an HR system of record. Rules:

- Do not ingest documents containing personal data unless the source and purpose are approved.
- Prefer documents that describe policy rather than individual cases.
- Redact personal data from evaluation fixtures.
- Restrict answers that would expose individual employee information.
- Support deletion requests by removing the source and all derived artifacts.
- Record the lawful basis and retention period in the document metadata where required.

## Retention and Deletion

| Data type | Retention intent |
|---|---|
| Source documents | Per enterprise records policy and document classification |
| Extracted text and chunks | Follow source retention; deleted with source |
| Embeddings and index records | Deleted with source; rebuildable |
| Audit events | Per compliance policy; typically longer than telemetry |
| Traces, metrics, logs | Short and bounded; diagnostic only |
| Evaluation datasets and results | Versioned, long-lived, synthetic |

Deletion is a workflow, not a single write. It marks the document, purges index records, removes cached content, invalidates citations, and confirms completion. Partial deletion remains open and is alerted. Backups follow a documented expiry so that deleted data does not persist indefinitely.

## Backups and Disaster Recovery

- Backups are encrypted and access-controlled.
- Restore tests verify both integrity and authorization behavior.
- A restored environment must not resurrect documents deleted after the backup point without an explicit, audited decision.
- Recovery objectives are defined in [../operations/disaster-recovery.md](../operations/disaster-recovery.md).

## Third-Party Processing

Using an external model provider means document passages leave the platform boundary. Before production use:

- A data-processing agreement must cover retention, training use, subprocessors, and breach notification.
- Provider regions must satisfy residency requirements.
- The provider must not train on submitted content by contract and configuration.
- Prompts must contain only authorized, minimized evidence.
- Provider access logs and retention settings must be reviewed.
- A self-hosted model option remains a future extension for deployments that cannot accept external processing.

## Cross-Border and Residency

Document residency requirements are `TBD` until the enterprise's legal constraints are documented. The architecture must allow storage, index, and model processing to be pinned to an approved region. This is a constraint on the cloud and provider ADRs, not a decision made in this document.

## Telemetry and Privacy

Telemetry is designed to be content-free. If debugging requires content capture:

- It is disabled by default.
- It requires explicit, time-bound authorization.
- It is limited to a defined scope and environment.
- It produces an audit event.
- Captured data is deleted at the end of the window.

## Data Subject Requests

The platform must support locating and deleting a person's data when it appears in ingested documents or logs. Because documents are owned by source systems, the operational procedure is:

1. Identify affected documents and versions.
2. Coordinate with the document owner and records management.
3. Delete or redact at the source where appropriate.
4. Propagate deletion through derived stores.
5. Confirm completion and record the action in audit.

## Verification

| Control | Verification method |
|---|---|
| Encryption in transit and at rest | Configuration evidence and restore tests |
| Minimization in telemetry | Synthetic canary scans |
| Deletion completeness | Retrieval and storage checks after purge |
| Classification enforcement | Authorization suite with misclassified fixtures |
| Provider data handling | Contract review and configuration evidence |
| Retention expiry | Timed deletion tests in a non-production environment |

## Related Documents

- [Threat model](threat-model.md)
- [Security architecture](../architecture/security-architecture.md)
- [Authorization model](../design/authorization-model.md)
- [Observability and cost](../design/observability-and-cost.md)
- [Disaster recovery](../operations/disaster-recovery.md)
