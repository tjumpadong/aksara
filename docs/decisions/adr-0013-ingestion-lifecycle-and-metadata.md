# ADR-0013: Ingestion Lifecycle and Metadata

## Status

`Accepted`

## Date

`2026-12-16`

## Context

The shared contracts define:

- `POST /api/v1/documents` (multipart `file` + JSON `metadata`, optional `Idempotency-Key`) returning `202 Accepted` with `document_id`, `version_id`, `version`, `status`, and `created_at`.
- Strict `DocumentMetadata` (title, owner, department, classification, language, effective_from, effective_to, source_reference), immutable `DocumentVersion`, and `DocumentStatus` values from `received` through `purged`.
- `DocumentRepository` methods `create_document`, `create_version`, `get_*`, and `update_version_status`.
- Service Bus for durable ingestion queueing (ADR-0011) and Blob Storage for source objects.

There is no HTTP endpoint for update, archive, delete, reindex, or malware scanning in the MVP contract, and `SearchProvider` has no deletion or status-update operation.

## Problem

How should the MVP validate submissions, version documents, process them asynchronously, handle retries/failures, and define update/deletion semantics while remaining faithful to the shared contracts?

## Decision Drivers

- Source and metadata must be durable before queueing; retrieval availability follows asynchronously.
- Upload results must be idempotent and retry-safe.
- A version must never become retrievable if validation, parsing, embedding, or indexing fails.
- Lifecycle transitions must be explicit and auditable.
- Behaviors not representable in the contracts must be documented as gaps, not invented.

## Options Considered

### Option 1: Asynchronous Service Bus pipeline with immutable versions and contract-aligned statuses (chosen)

**Description.** Validate at the API boundary, persist immutable source + version as `stored`, publish a processing job; a worker parses, chunks, embeds, and indexes idempotently, then advances statuses. Retry transient errors with bounded backoff; fail permanent errors; define internal update/deletion semantics and record contract gaps.

**Advantages.** Matches ADR-0011 and the shared flows; decouples upload from processing; supports retry, idempotency, and provenance; keeps API fast.

**Disadvantages.** Eventual consistency; requires a worker/queue; update/delete/reindex are not externally exercisable until contracts are extended.

### Option 2: Synchronous ingestion in the upload request

**Description.** Parse, chunk, embed, and index during `POST /api/v1/documents`.

**Advantages.** Immediate availability.

**Disadvantages.** Violates the design's asynchronous ingestion, risks request timeouts, and makes retry/idempotency harder.

### Option 3: Defer lifecycle decisions to implementation

**Description.** Let each component choose status transitions and failure retries.

**Advantages.** No upfront decision.

**Disadvantages.** Incompatible status handling, duplicate chunks, inconsistent failure reporting, and unsafe activation.

## Decision

Adopt Option 1.

### Upload validation (synchronous)

At `POST /api/v1/documents`:

1. Authenticate the bearer token and require the `knowledge_admin` role (or equivalent configured ingestion role); unauthorized callers receive `401`/`403`.
2. Validate `metadata` against `DocumentMetadata` (`extra="forbid"`): all fields required except `effective_to`; `title` 1–500 chars, `owner` 1–200, `department` 1–200, `classification` in `Internal|Confidential|Restricted`, `language` in `th|en|mixed`, `effective_from` valid ISO date, `effective_to` null or `>= effective_from`, `source_reference` 1–1000. Metadata must never be empty or contain secrets; validation failures return `422 validation_failed` with dotted field paths.
3. Validate `file`: required filename and binary part; media type must be `application/pdf` or `text/plain`; unsupported types return `415 unsupported_media_type`; size above `AKSARA_MAX_UPLOAD_BYTES` (`26214400`, 25 MiB) returns `413 payload_too_large`.
4. Validate content integrity before storage: PDF must have a valid PDF signature/trailer and be unencrypted/readable; TXT must decode as UTF-8 and contain at least one non-whitespace character. Invalid content returns `422 validation_failed`; nothing is persisted as retrievable.
5. Compute lowercase SHA-256 `content_hash` of the uploaded bytes and `size_bytes`.
6. Apply `Idempotency-Key` (1–128 chars `[A-Za-z0-9._-]`): same key + identical payload returns the original accepted document/version (same IDs, `202`); same key + different payload returns `409 conflict`. Without a key, each upload creates a new document (no content-hash dedupe).
7. Persist the immutable source object in Blob Storage with an opaque key, then create `Document` + `DocumentVersion` (`version=1`, `status=stored`, `failure=null`) in PostgreSQL via `DocumentRepository.create_document`.
8. Publish a processing message containing only identifiers (`document_id`, `version_id`, `pipeline_version`) to the ingestion Service Bus queue.
9. Return `202 Accepted` with `DocumentUploadResponse` (`status=stored`).

**Enqueue failure.** If publication fails, return `503 dependency_unavailable`; the version remains `stored` and a reconciliation sweep re-enqueues `stored` versions older than two minutes. Idempotent worker handling prevents duplicate processing.

### Metadata and activation semantics

- `DocumentMetadata` is required and strict; there are no document-type, ACL, site, tenant, or description fields in the MVP contract and none may be passed as unknown fields.
- Metadata is immutable per version. Corrections require a new version (or a future contract extension for mutable metadata).
- Effective dates are inclusive calendar dates in the configured business timezone (`AKSARA_BUSINESS_TIMEZONE=Asia/Bangkok` default): a version is effective when `effective_from <= today` and (`effective_to` is null or `today <= effective_to`).
- The shared contracts do not carry a document type or owner department ACL beyond `department` and `classification`; retrieval authorization uses those fields per [ADR-0007](adr-0007-document-authorization.md).

### Worker processing and statuses

| Step | Action | Failure behavior |
|---|---|---|
| 1 | Claim job; load version; if already `active`/`indexed`, acknowledge duplicate | Mark `processing` only from `stored`/`retry_pending` |
| 2 | Read source bytes; verify `content_hash` | Mismatch -> `failed` code `content_hash_mismatch` |
| 3 | `DocumentParser.parse(ParseRequest)` -> `ParsedDocument` | `UnsupportedDocumentFormatError` -> `failed` `unsupported_document_format`; `MalformedDocumentError` -> `failed` `malformed_document`; `EmptyDocumentError` -> `failed` `empty_document` |
| 4 | `TextChunker.chunk(ChunkingRequest)` with `max_tokens=500`, `overlap_tokens=0`, `pipeline_version=mvp-1` | Unexpected deterministic error -> `failed` `chunking_failed`; never partial activation |
| 5 | `EmbeddingProvider.embed(texts)` in batches of 32; verify model/dimensions match pinned configuration | `EmbeddingProviderError`/transient timeout -> `retry_pending` |
| 6 | Build `IndexedChunk` per chunk (`chunk`, metadata, embedding, `embedding_model_id`); `SearchProvider.index_chunks` upserts by `chunk_id` | `SearchProviderError`/partial write -> `retry_pending`; partial upserts are idempotent on retry |
| 7 | `update_version_status(version_id, indexed, indexed_at=now)`; if effective today also set `active` | Repository error -> `retry_pending` until status is persisted |

### Status transition rules

| From | To | Trigger |
|---|---|---|
| (new) | `received` | Internal pre-storage validation record, if the implementation creates one; not persisted for rejected API requests |
| `received` | `rejected` | Validation failure recorded on an existing version; terminal, never retrievable |
| `received` | `stored` | Source + metadata persisted and version created |
| `stored` | `processing` | Worker claims job |
| `processing` | `retry_pending` | Transient provider/repository/storage failure with attempts remaining |
| `processing` | `failed` | Permanent validation/parse/content error, or retries exhausted; `failure` carries safe code/message |
| `processing` | `indexed` | Chunks indexed; awaiting effective date or activation |
| `indexed` | `active` | `effective_from <= today` and not expired (immediate or activation sweep) |
| `active` | `archived` | `effective_to` has passed without a newer version, or an authorized lifecycle action archives it |
| `active` | `superseded` | A newer version of the same document becomes active |
| `active`/`archived`/`superseded` | `deletion_requested` | Internal/operator deletion approved; no HTTP endpoint in MVP contract |
| `deletion_requested` | `purged` | All derived copies confirmed removed |
| `failed`/`retry_pending` | `processing` | Explicit operator retry/re-delivery of same version; identifiers unchanged |

The activation/lifecycle sweep runs at least every 60 seconds (`AKSARA_ACTIVATION_SWEEP_SECONDS`) and is idempotent. Retrieval also applies an effective-date filter, so a delayed status sweep cannot make a future or expired document answerable.

### Update behavior (internal contract)

`DocumentRepository.create_version` supports creating version `N+1` for an existing `document_id` with `version = latest_version + 1`, same document identity, immutable new metadata/content, and `status=stored`. The ingestion job runs the same pipeline. When version `N+1` becomes effective and active, every older active version of the document transitions to `superseded` and must be excluded from default retrieval.

**Contract conflict.** The MVP API contract exposes only `POST /api/v1/documents` and `GET /api/v1/documents/{document_id}`; it has no update endpoint or document ID in the upload path. The `SearchProvider` contract has no status/delete operation to remove superseded chunks from the index. Therefore version updates are specified for the repository/service layer but are **not available through the MVP HTTP surface**, and supersession cannot be enforced in index retrieval until the shared search contract and API contract are extended. This conflict is tracked in the [decision summary](mvp-decision-summary.md#contract-conflicts-and-gaps) and [open questions](open-questions.md).

### Deletion behavior (internal contract)

When a deletion is requested (currently only via an internal/operator workflow; no HTTP endpoint in the MVP contract):

1. Set status `deletion_requested`; exclude the version from retrieval; audit the request.
2. Remove all derived chunks/vectors from the search index, delete source and extracted objects from Blob Storage, and confirm no retrievable records remain. The current `SearchProvider` contract lacks a delete operation; this step is a documented blocker and requires a contract extension.
3. Verify deletion by querying the index/metadata for residual chunks; a partial purge remains `deletion_requested`, is retried, and is alerted rather than marked complete.
4. Set status `purged`. Keep only the contract-required version tombstone and audit records; never return purged content. Citations referring to a purged or deletion-requested version fail the citation re-check and are withheld.

### Retry and failure handling

- Retry only transient failures: repository unavailable, queue publication failure (reconciliation), storage/service timeouts, embedding provider unavailable/rate-limited, search indexing unavailable, transient 5xx.
- Do not retry permanent failures: invalid metadata/file, unsupported content, encrypted/corrupt PDF, empty text, content-hash mismatch, canonical authorization failure.
- Bounded retries: `AKSARA_INGEST_MAX_ATTEMPTS=5`, exponential backoff starting at 30 seconds, max 1800 seconds, +/-20% jitter. After exhaustion (or on permanent failure), set status `failed` with a safe `VersionFailure` code/message and move the Service Bus message to the dead-letter queue with diagnostics (identifiers, stage, error code, attempt count; never content).
- A redelivered message is idempotent: repeating processing for the same `version_id` and `pipeline_version` upserts the same deterministic chunk IDs and embeddings.
- No partial version is ever active: activation requires all chunks indexed and status update to succeed.

### Malware scanning and OCR

- **Malware scanning is excluded from the MVP** (no scanner interface, status, or state in shared contracts). Upload validation covers file type, size, encoding, and structural validity only. Requirement FR-1.4 is not met; tracked as a production blocker/open question.
- **OCR is excluded**; PDFs that yield no usable text fail with `empty_document` (or parser `malformed_document`). Scanned documents are out of scope until a parser contract/capability is added.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | No malware scan, no per-document ACL fields, no purge API | Contract-aligned baseline; gaps explicitly block production readiness |
| Reliability | Eventual consistency and worker retries | Queue decouples upload; idempotent processing makes retries safe |
| Performance | Upload returns before parsing/indexing | Meets asynchronous ingestion requirement; status endpoint shows progress |
| Operability | Reconciliation/activation sweeps and DLQ monitoring required | Bounded freshness and failure visibility |
| Complexity | Documented contract gaps require follow-up work | Avoids silently changing shared contracts |

## Consequences

### Positive

- One deterministic ingestion pipeline aligned with `DocumentParser`, `TextChunker`, `EmbeddingProvider`, `DocumentRepository`, and `SearchProvider`.
- Upload validation rejects bad input before storage; failures never become retrievable.
- Idempotent retries and deterministic chunk IDs prevent duplicate vectors.

### Negative

- Users cannot update, archive, or delete documents through the MVP HTTP API.
- Superseded/archived/purged content cannot be safely enforced in index queries until `SearchProvider` is extended.
- Malware scanning and OCR are absent and must be added before production.

### Neutral

- Pipeline configuration and version are recorded for reindexing/evaluation.
- Service statuses are visible through `GET /api/v1/documents/{document_id}`.

## Validation

- Unit/integration tests: strict metadata validation (unknown fields rejected), file type/size/UTF-8/PDF validation, idempotency key behavior (same/different payload), enqueue failure reconciliation, deterministic chunk IDs, retry classification/backoff, DLQ diagnostics, and no partial activation.
- Failure-injection tests: parser errors, embedding outage, search outage, repository outage, worker redelivery, crash mid-job.
- Deletion tests once the search contract supports removal: zero residual retrievable chunks/vectors; partial purge stays open.
- Reopen this ADR when update/delete/reindex endpoints, malware scanning, OCR, or index lifecycle status are added to shared contracts.

## References

- [API contracts](../contracts/api-contracts.md)
- [Domain models](../contracts/domain-models.md)
- [Internal interfaces](../contracts/internal-interfaces.md)
- [Flows](../contracts/flows.md)
- [Ingestion pipeline design](../design/ingestion-pipeline.md)
- [Ingestion specification](../specifications/ingestion.md)
- [ADR-0003](adr-0003-thai-aware-chunking.md)
- [ADR-0007](adr-0007-document-authorization.md)
- [ADR-0011](adr-0011-azure-technology-stack.md)
