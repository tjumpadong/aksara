# Ingestion Specification

## Purpose

This specification defines implementation-ready MVP ingestion behavior: upload validation, metadata, parsing, Thai-aware chunking, lifecycle statuses, document update/deletion semantics, and failure/retry handling. It aligns with [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md), [ADR-0013](../decisions/adr-0013-ingestion-lifecycle-and-metadata.md), and the shared [contracts](../contracts/README.md).

## Endpoints and boundaries

Only these HTTP operations are in the MVP contract:

- `POST /api/v1/documents` — multipart upload with `file`, `metadata`, optional `Idempotency-Key`; returns `202 Accepted` `DocumentUploadResponse`.
- `GET /api/v1/documents/{document_id}` — returns `200 OK` `DocumentStatusResponse`; errors `401`, `403`, `404`, `422`, `503`.

No update, archive, delete, reindex, or malware-scan endpoint exists in the MVP contract. Internal repository/service semantics below must not be exposed by inventing HTTP routes.

## Upload validation

1. **Authentication/authorization.** Require a valid bearer token. Upload requires role `knowledge_admin` (or configured ingestion role); unauthorized callers return `401`/`403`.
2. **Request shape.** Multipart must include exactly one `file` part and one `metadata` JSON part; unknown/missing parts return `422 validation_failed` with `details[].field` paths.
3. **Metadata.** Parse into `DocumentMetadata` (`extra="forbid"`):
   - `title`: required, 1–500 characters.
   - `owner`: required, 1–200 characters.
   - `department`: required, 1–200 characters.
   - `classification`: required, exactly `Internal`, `Confidential`, or `Restricted`.
   - `language`: required, exactly `th`, `en`, or `mixed`.
   - `effective_from`: required ISO date `YYYY-MM-DD`.
   - `effective_to`: optional ISO date `YYYY-MM-DD`; MUST be `>= effective_from`.
   - `source_reference`: required, 1–1000 characters.
   Any missing, extra, malformed, or out-of-range field -> `422 validation_failed` with one `FieldError` per failure and dotted paths (for example `metadata.effective_from`).
4. **File identity.** Require non-empty filename and file bytes. Determine format from validated media type: `application/pdf` -> `pdf`; `text/plain` -> `txt`. Unsupported media type -> `415 unsupported_media_type`.
5. **Size.** If `size_bytes > AKSARA_MAX_UPLOAD_BYTES` (default `26214400`, 25 MiB) -> `413 payload_too_large`; no persistence.
6. **Pre-storage content validation.**
   - TXT: decode strict UTF-8 (optional BOM); reject `UnicodeDecodeError`; reject whitespace-only content -> `422 validation_failed`.
   - PDF: verify `%PDF-` header, readable/valid PDF trailer/EOF, at least one page, and not encrypted/password-protected -> `422 validation_failed` if invalid. No OCR is attempted.
   - Do not execute embedded scripts/actions or fetch external resources.
7. **Content hash.** Compute lowercase SHA-256 hex (`content_hash`) over the uploaded bytes and record `size_bytes`.

## Idempotency and persistence

- If `Idempotency-Key` is present (1–128 chars matching `[A-Za-z0-9._-]`):
  - Store the key with the request payload hash (`metadata` canonical JSON + file `content_hash`) and the created response identity.
  - Same key + identical payload -> return `202 Accepted` with the original `document_id`, `version_id`, `version`, status, and `created_at`; do not create a new version.
  - Same key + different payload -> return `409 conflict`.
- If `Idempotency-Key` is absent, each submission creates a new document/version (no hidden content dedupe).
- Persist ordering:
  1. Write immutable source bytes to Blob Storage under an opaque key (no document title in key).
  2. Create `Document` and `DocumentVersion` (`version=1`, `status=stored`, `failure=null`, `created_at=now UTC`) atomically via `DocumentRepository.create_document`.
  3. Publish a Service Bus message containing only `document_id`, `version_id`, and `pipeline_version`.
  4. Return `202 Accepted`.
- If the queue publish fails, return `503 dependency_unavailable`; leave the version `stored`; the reconciliation sweep re-enqueues `stored` versions older than 120 seconds. Retrying with the same `Idempotency-Key` returns the existing record. No duplicate processing results from re-delivery.

## Metadata and date semantics

- `DocumentMetadata` is immutable per version and strict; no document type, ACL, site, tenant, or other fields may be added or accepted.
- Effective dates are inclusive calendar dates in `AKSARA_BUSINESS_TIMEZONE` (default `Asia/Bangkok`): effective when `effective_from <= today <= effective_to` (or `effective_to` is null). "Today" is computed from the configured timezone.
- A version's `copyright`/owner metadata is informational; authorization uses `classification`, `department`, and `UserContext` per [security specification](security.md).

## Parsing

`DocumentParser.parse(ParseRequest)` receives `content` bytes, `format` (`pdf`/`txt`), and optional `filename`; it returns `ParsedDocument`.

### PDF parsing adapter

- Use Azure Document Intelligence `prebuilt-layout` (ADR-0011) to extract text in reading order, page numbers, and table cell text.
- Flatten layout to text per page:
  - Preserve reading order; separate paragraphs with `\n\n`; separate table rows with `\n`; separate cells within a row with ` | `; strip control characters except `\n` and spaces.
  - Do not invent headings or alter Thai/English wording; table cells remain in reading order.
  - `ParsedDocument.pages` contains one `ParsedPage` per page in ascending `page_number` order with the page's normalized text.
  - `ParsedDocument.text` MUST equal the page texts joined by `\n\n` in page order. This makes page/offset mapping deterministic.
- Detection: `ParsedDocument.detected_language` MAY be set from page text; chunk language detection uses deterministic script inspection with fallback to declared language.
- Errors:
  - Parser unavailable/timeout/5xx -> transient (`retry_pending`).
  - Unsupported or encrypted PDF -> `failed` code `unsupported_document_format` or `malformed_document`.
  - Malformed PDF -> `failed` code `malformed_document`.
  - No extractable text / empty result -> `failed` code `empty_document`.

### Plain-text adapter

- Decode UTF-8 (optional BOM stripped), normalize line endings to `\n`, trim. Reject undecodable/empty text with `malformed_document` / `empty_document`.
- `ParsedDocument.pages` is empty; `ParsedDocument.text` is the normalized text; `DocumentChunk.page` is `null`.

## Chunking

`TextChunker.chunk(ChunkingRequest)` is deterministic and synchronous. Inputs include `document_id`, `version_id`, `version`, `parsed`, `declared_language`, `pipeline_version`, `max_tokens`, and `overlap_tokens`.

### MVP parameters

| Parameter | Default | Rule |
|---|---:|---|
| `AKSARA_CHUNK_MAX_TOKENS` / `ChunkingRequest.max_tokens` | `500` | A chunk's `token_count` MUST NOT exceed `max_tokens` |
| `AKSARA_CHUNK_OVERLAP_TOKENS` / `ChunkingRequest.overlap_tokens` | `0` | No overlap between chunks by default; continuation splits from one overlong block may use the given value |
| Token counter | `cl100k_base` | Pinned `AKSARA_TOKENIZER_ENCODING`; counts text tokens for `token_count` and budgets |
| Thai segmentation (lexical only) | PyThaiNLP `newmm` | Applied in the search adapter to both indexed chunks and queries; not written into `DocumentChunk.text` |
| `pipeline_version` | `mvp-1` | Recorded on every `DocumentChunk`; changing it requires reindex/evaluation |

### Deterministic algorithm

1. Normalize Unicode to NFC, line endings to `\n`, collapse repeated spaces/tabs, trim. Preserve paragraph blank lines.
2. If `parsed.pages` is present, process pages in ascending `page_number` order and never let a chunk cross a page boundary; `DocumentChunk.page` is that page. If `pages` is empty, process the full `parsed.text` and set `page=null`.
3. Split page/full text into blocks separated by one or more blank lines; split oversized blocks further at line boundaries.
4. Heading/section detection (deterministic, case-sensitive except noted):
   - Numeric heading lines matching `^[0-9]+(?:\.[0-9]+){0,4}\b`
   - Thai labels starting with `หมวด`, `ข้อ`, `บทที่`, or `ส่วนที่`
   - English labels matching `^(SECTION|CHAPTER|ANNEX|APPENDIX)\b` (case-insensitive)
   - Only lines at most 120 characters are candidates. Maintain a heading stack and record labels in `section_path`; heading lines remain in the chunk text verbatim and in reading order.
   - `section_path` is the list of active heading labels, outermost first; it may be empty.
5. Accumulate blocks in reading order until adding the next block would exceed `max_tokens`; flush before exceeding. Do not merge across page boundaries, documents, or versions.
6. If one block exceeds `max_tokens`, split at sentence punctuation (`.`, `!`, `?`), newlines, or Thai whitespace clauses; if still over, split at whitespace/token boundary. Apply `overlap_tokens` only to continuation pieces of that overlong block, never across sections/pages.
7. Merge a trailing chunk into the previous chunk only when both are on the same page/section and the combined `token_count <= max_tokens`.
8. `start_offset`/`end_offset` are zero-based character offsets into normalized `ParsedDocument.text`; `end_offset` is exclusive and MUST be greater than `start_offset`.
9. `ordinal` starts at 0 in reading order. `chunk_id` = `chk_` + first 24 hex characters of SHA-256 over UTF-8 string `f"{document_id}|{version_id}|{ordinal}|{sha256(chunk_text)}"`; deterministic and opaque.
10. `language` per chunk: Thai code points (`U+0E00`–`U+0E7F`) present and Latin letters present -> `mixed`; only Thai -> `th`; only Latin -> `en`; neither -> declared language.
11. `token_count` computed with the pinned tokenizer; never zero for non-empty chunk text.
12. Return chunks in `ordinal` order; each must pass the shared `DocumentChunk` model validation.

### Limitations from shared contracts

- `ParsedDocument` has no layout tree; `section_path` is heuristic and tables are flattened (cells separated by ` | `). Table-header-aware chunking is deferred.
- `DocumentChunk.page` is single-valued, so PDF chunks never span pages.
- `chunk_id` depends on ordinal and chunk text; any chunking change creates new IDs and requires reindexing/evaluation.

## Embedding and indexing

1. Worker calls `EmbeddingProvider.embed(texts)` for chunk texts in batches of `AKSARA_EMBEDDING_BATCH_SIZE` (default 32); each batch returns vectors in input order plus shared `model_id` and `dimensions`.
2. Verify returned `model_id` and `dimensions` equal the pinned configuration (`text-embedding-3-large`, `3072` default); mismatch is a configuration error -> `failed` (`embedding_model_mismatch`) or retry if transient; never mix model spaces.
3. For each chunk construct `IndexedChunk(chunk, document_metadata, embedding, embedding_model_id)` and call `SearchProvider.index_chunks(chunks)`; upsert is idempotent by `chunk_id`.
4. Partial index writes are retried with the same `chunk_id`s; activation waits until the indexing call succeeds for all chunks.
5. After successful indexing:
   - Update version status to `indexed` with `indexed_at=now UTC` (`DocumentRepository.update_version_status`).
   - If the version is effective today, update status to `active`. Otherwise it remains `indexed` until the activation sweep sets it `active`.
6. If the version's `effective_to` has passed while active and no newer version superseded it, the activation sweep sets status `archived`.

## Lifecycle statuses

Authoritative status values come from `DocumentStatus`: `received`, `rejected`, `stored`, `processing`, `retry_pending`, `failed`, `indexed`, `active`, `superseded`, `archived`, `deletion_requested`, `purged`.

| Status | Meaning | Retrievable by default? |
|---|---|---|
| `received` | Internal record before validation/storage completes | No |
| `rejected` | Validation rejected after a version record existed; terminal | No |
| `stored` | Source + metadata persisted, processing queued | No |
| `processing` | Worker actively processing | No |
| `retry_pending` | Transient failure; retry scheduled | No |
| `failed` | Permanent failure or retries exhausted; `failure` populated | No |
| `indexed` | Chunks indexed; awaiting effective date/activation | No (until active) |
| `active` | Effective and currently served | Yes (subject to authorization) |
| `superseded` | Replaced by a newer active version | No (unless a future explicit reviewer query is added) |
| `archived` | Archived or expired; retained | No |
| `deletion_requested` | Purge requested, not complete | No |
| `purged` | All derived artifacts removed; tombstone retained | No |

**Allowed transitions:** `received -> rejected|stored`; `stored -> processing`; `processing -> retry_pending|failed|indexed`; `indexed -> active`; `active -> archived|superseded|deletion_requested`; `archived|superseded -> deletion_requested`; `failed|retry_pending -> processing` on explicit operator retry/redelivery (same identifiers); `deletion_requested -> purged`. Direct jumps outside these transitions are invalid and must fail/alert, not silently overwrite state.

**Activation sweep:** a background/in-worker periodic task runs at least every `AKSARA_ACTIVATION_SWEEP_SECONDS=60`, is idempotent, and:
- promotes `indexed` versions whose `effective_from <= today` (business timezone) to `active`;
- marks `active` versions whose `effective_to < today` as `archived`;
- marks older active versions `superseded` when a higher version is active for the same document.

Retrieval also applies the effective-date filter, so a sweep delay cannot make future/expired documents answerable.

## Update behavior

- Updates create a new immutable version, never overwrite. Internal callers use `DocumentRepository.create_version` with `version = latest_version + 1`, same `document_id`, new `version_id`, new metadata/content, status `stored`. The worker runs the same pipeline.
- `effective_from` of a new version SHOULD be `>=` the previous version's `effective_from`; when versions overlap in effective dates, the highest version number wins after activation.
- When version `N+1` becomes `active`, older active versions of the same document MUST become `superseded` and MUST be excluded from default retrieval.
- **Contract conflict:** the MVP API has no update/version endpoint (upload always creates a new document), and `SearchProvider`/`IndexedChunk` have no lifecycle status or removal operation, so superseded chunks cannot currently be filtered or removed from the Azure AI Search index. Do not expose update behavior over HTTP or enable supersession until the shared contracts are extended. See [open questions](../decisions/open-questions.md) Q2/Q3.

## Deletion behavior

Deletion is a workflow, not a single write. No HTTP deletion endpoint exists in the MVP contract; the following internal semantics must be implemented when triggered by an authorized operator workflow after contract extension.

1. Authorize the deletion, mark the version(s) `deletion_requested`, and audit the actor, document/version IDs, and timestamp.
2. Remove all derived artifacts:
   - Delete all search index records for the document's versions/chunks (requires a `SearchProvider` removal capability not present in the MVP contract; tracked blocker Q2).
   - Delete source blobs and any extracted/temporary objects from Blob Storage.
   - Invalidate/delete any cached derived content; none is permitted for MVP.
3. Verify removal: query the index and metadata for residual chunk records; require zero matches. A partial failure leaves status `deletion_requested`, retries, and raises an alert; never mark `purged` prematurely.
4. Set status `purged`. Retain only the contract-required version tombstone and audit records; never serve purged content.
5. Citations to `deletion_requested` or `purged` versions MUST be withheld by the citation-time re-check (`Abstained` answer with no citations, security-relevant audit event when unauthorized/deleted).

## Failure handling and retries

- At the API boundary, validation failures are synchronous `4xx` responses with stable error codes; invalid files must never be stored as retrievable.
- Async processing: distinguish transient vs permanent failures.

| Failure class | Examples | Handling |
|---|---|---|
| Transient | Blob/queue/repository timeout; parser service timeout/5xx; embedding 429/5xx/timeout; search indexing timeout/5xx; lock/replay conflicts | Set `retry_pending`, schedule retry with exponential backoff and jitter; worker redelivery is idempotent |
| Permanent | Invalid/unsupported file content, encrypted PDF, empty text, content-hash mismatch, chunking deterministic error, embedding model mismatch | Set `failed` with a safe `VersionFailure` code/message; do not retry automatically; move message to DLQ |
| Exhausted | `AKSARA_INGEST_MAX_ATTEMPTS=5` reached | Set `failed` (`retries_exhausted`), move message to DLQ with diagnostics; operator retry may re-queue same version |

- Retry delays: base `AKSARA_INGEST_RETRY_BASE_SECONDS=30`, exponential factor 2, cap `AKSARA_INGEST_RETRY_MAX_SECONDS=1800`, +/-20% jitter. Attempt counts persist with the job so redelivery does not reset the budget.
- Service Bus configuration: queue `AZURE_SERVICE_BUS_INGESTION_QUEUE` (default `ingestion`), max delivery count 5, dead-letter on exhaustion. DLQ diagnostics contain identifiers, stage, stable error code, attempt count, and timestamp only; never document content or query text.
- Worker crash/redelivery: re-run from safe boundaries; deterministic `chunk_id` upserts prevent duplicate vectors/chunks; activation occurs only after all indexing/status writes succeed.
- Failure messages shown to clients come from `VersionFailure` (max 500 chars) and MUST NOT contain stack traces, internal hosts, credentials, or document text.
- `DocumentRepository.update_version_status` failures leave the version in its prior state and are retried; when retry budget is exhausted, fail/alert without marking active.

## Malware scanning and OCR (excluded)

- No malware scan stage, status, or interface exists in the MVP. Upload validation is not malware scanning; FR-1.4 remains unmet and tracked as a production blocker ([open questions](../decisions/open-questions.md) Q1).
- No OCR; image-only PDFs fail as `empty_document`/`malformed_document`. Scanned-document support is an open question (Q7).

## Related Documents

- [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md)
- [ADR-0013](../decisions/adr-0013-ingestion-lifecycle-and-metadata.md)
- [Domain models](../contracts/domain-models.md)
- [Internal interfaces](../contracts/internal-interfaces.md)
- [Operations and configuration](operations-and-configuration.md)
- [Security specification](security.md)
