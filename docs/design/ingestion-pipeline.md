# Ingestion Pipeline Design

## Purpose

The ingestion pipeline converts submitted documents into versioned, bilingual, retrievable chunks. It is asynchronous, retryable, and provenance-preserving. Its output is the only content the retrieval engine may serve.

**MVP alignment.** The implementation-ready MVP behavior is defined in [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md), [ADR-0013](../decisions/adr-0013-ingestion-lifecycle-and-metadata.md), [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md), and the [ingestion specification](../specifications/ingestion.md). In the MVP: only PDF and UTF-8 TXT are accepted (DOCX/HTML/Markdown are future); malware scanning and OCR are excluded (Q1/Q7); the parser returns flat page text without a layout tree; tables are flattened (` | `) and section paths are heuristic; Thai segmentation is applied in the search adapter, not written into chunk text; chunking uses `max_tokens=500`, `overlap_tokens=0`, deterministic `chunk_id` and `mvp-1` pipeline version; update/delete semantics are internal only with no HTTP endpoints.

## Responsibilities

- Validate submissions and reject unsafe or malformed input.
- Store source documents immutably and record metadata.
- Extract text, tables, and structural information.
- Detect language and normalize Thai and English text.
- Segment Thai text and chunk content with section-level provenance.
- Generate embeddings and write index records.
- Track lifecycle state and provide observable progress.
- Support reprocessing when pipeline or model versions change.

## Inputs and Outputs

| Direction | Item | Notes |
|---|---|---|
| Input | File upload or source reference | PDF and UTF-8 TXT in MVP; DOCX/HTML/Markdown deferred |
| Input | Declared metadata | Title, owner, department, classification, language, effective date, source |
| Input | Submitter identity and permissions | Determines whether ingestion is allowed |
| Output | Immutable source object | Checksummed and encrypted |
| Output | Document and version record | Authoritative metadata and lifecycle state |
| Output | Chunks with provenance | Document ID, version, section path, page or offset, token count |
| Output | Embeddings | Model identifier and version attached |
| Output | Index records | Authorized retrieval candidates |
| Output | Audit and processing events | Status transitions and failures |

## Processing Stages

| Stage | Function | Failure handling |
|---|---|---|
| 1. Intake | Accept upload, authenticate, authorize, enforce size and rate limits | Reject with structured error |
| 2. Validation | Verify format, encoding, structure, and required metadata | Reject; nothing retrievable is created |
| 3. Malware scan | Excluded from MVP (production blocker Q1); future production gate | Not implemented in MVP; no scanner interface/status exists |
| 4. Storage | Write immutable source object with checksum | Retry idempotently; clean partial writes |
| 5. Registration | Create document, version, ACL snapshot, and lifecycle state | Transactional with storage reference |
| 6. Extraction | Extract text, tables, headings, and page mapping | Flag low-yield extraction for review |
| 7. Normalization | Unicode normalization, whitespace repair, control-character removal | Record transformations |
| 8. Language detection | MVP assigns chunk language by deterministic Thai/Latin script inspection with fallback to declared language | Never silently loses text; per-section detection is future |
| 9. Thai segmentation | Applied in the search adapter for lexical indexing/query matching; original chunk text retained | Versioned tokenizer configuration; mismatch fails closed |
| 10. Structure parsing | MVP uses deterministic heading heuristics; parser flattens tables (` | `) | Link to [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md); rich layout/table structure deferred (Q7) |
| 11. Chunking | Split into retrieval units with page and section provenance | Deterministic per ADR-0003: `max_tokens=500`, `overlap_tokens=0` default |
| 12. Embedding | Generate vectors in batches with retry and rate limits | Leave unembedded chunks queued |
| 13. Indexing | Write lexical and vector records with ACL references | Idempotent upsert by chunk ID |
| 14. Activation | Mark version retrievable according to effective date | Excluded until indexed and effective |

## Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> Received
    Received --> Rejected: validation fails
    Received --> Stored: validation passes
    Stored --> Processing: job delivered
    Processing --> RetryPending: transient failure
    RetryPending --> Processing: retry scheduled
    Processing --> Failed: retries exhausted
    Failed --> Processing: operator retry
    Processing --> Indexed: chunks and vectors written
    Indexed --> Active: effective date reached
    Active --> Superseded: newer version effective
    Active --> Archived: administrator archives
    Superseded --> Archived
    Active --> DeletionRequested: deletion approved
    Archived --> DeletionRequested
    DeletionRequested --> Purged: all derived stores cleared
    Purged --> [*]
```

**State rules.**

- `Active` is the only state served by default retrieval.
- `Superseded` and `Archived` remain stored for audit but are excluded unless explicitly requested by an authorized reviewer.
- `DeletionRequested` is visible to operators; `Purged` is recorded only after every derived store confirms removal.
- A version can move from `Failed` to `Processing` only through an explicit retry that preserves the same version identity.

## Chunking Design

Chunking determines retrieval quality more than any other ingestion decision. The MVP strategy is accepted in [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md) (deterministic block accumulation, `max_tokens=500`, `overlap_tokens=0`, NFC, page-bounded, heuristic section paths, deterministic `chunk_id`); the design constraints below remain target goals where attainable within the current `ParsedDocument` contract:

- Chunks preserve section context: heading path and procedure number travel with the chunk.
- Chunk boundaries respect paragraphs, list items, and table rows rather than cutting mid-sentence.
- Overlap is used only where it improves recall without duplicating evidence in citations.
- Tables are flattened in the MVP (`cells separated by " | "`); header-context preservation is deferred until the parser carries layout structure (Q7).
- Thai segmentation affects lexical indexing; the original text is retained for display and embeddings.
- Chunk size is expressed in tokens, not characters, and is evaluated per document type.
- A chunk never spans two documents or two versions.

Candidate strategies to evaluate include fixed-size token windows with heading context, structure-aware recursive splitting, and semantic boundary detection. The choice will be recorded in an ADR.

## Design Considerations

- **Throughput and backpressure.** Ingestion is bursty. Workers pull at a bounded rate, and the queue absorbs peaks. A large batch must not starve interactive ingestion.
- **Idempotency.** Job keys combine document ID, version, and pipeline version. Reprocessing replaces derived records rather than appending duplicates.
- **Reprocessing.** A pipeline or embedding change triggers a scoped reindex. Old and new index records must not be mixed in a single query.
- **Metadata authority.** ACL metadata is written before indexing. The index stores references, not independent permission copies.
- **Language handling.** Mixed-language documents are detected per section where possible, not only per file.
- **Extraction quality.** OCR is excluded from the MVP; image-only/scanned PDFs without extractable text fail as `empty_document`/malformed content rather than producing empty chunks (Q7).
- **Observability.** Each stage emits duration, outcome, and retry count with the document version and job ID.

## Failure Scenarios

| Scenario | Behavior |
|---|---|
| Unsupported file type | Rejected at validation with a typed error |
| Corrupted or encrypted PDF | Rejected or flagged for manual review |
| Extraction yields no usable text | Version marked `Failed` with a review reason; never indexed |
| Embedding provider unavailable | Job returns to `RetryPending`; chunks remain unindexed |
| Index write partially succeeds | Idempotent retry upserts missing records; activation waits |
| Duplicate submission | Idempotency key returns the existing version |
| Worker crash mid-job | Queue redelivers after visibility timeout; idempotency prevents duplicates |
| Poison message | Retry limit reached, moved to dead-letter queue with diagnostics |
| Permission metadata missing | Document cannot activate; ingestion fails closed |

## Security Considerations

- Uploads are untrusted input. Validation occurs before extraction; malware scanning is excluded from the MVP (Q1, production blocker).
- Document content may contain prompt injection text. Ingestion preserves content but marks it as data; the generation stage never treats it as instructions.
- ACL metadata is mandatory for activation. A document without a resolvable owner and classification is not retrievable.
- Temporary files and extracted text are stored in access-controlled locations and cleaned up after processing.
- Logs record document identifiers, not content.
- Pipeline credentials are scoped to storage, queue, index, and embedding operations only.

## Future Extension Points

- Additional source connectors with incremental synchronization.
- OCR for scanned documents.
- Table-aware and figure-aware extraction.
- Multilingual segmentation beyond Thai and English.
- Document classification assistance, with human approval.
- Near-duplicate detection to reduce corpus redundancy.

## Related Documents

- [Architecture components](../architecture/components.md)
- [Data flow](../architecture/data-flow.md)
- [Retrieval engine](retrieval-engine.md)
- [Authorization model](authorization-model.md)
- [ADR template](../decisions/adr-template.md)
