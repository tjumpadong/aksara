# Ingestion Implementation Notes

## Status

The core MVP ingestion modules and tests are `Implemented`. PostgreSQL document/version/chunk persistence adapters and versioned migrations are also `Implemented` (`src/aksara/repositories/`, exercised when `AKSARA_TEST_DATABASE_URL` is set). The HTTP upload surface, source blob storage, queue delivery, idempotency store, lifecycle sweep queries, and ingestion worker remain `Planned` because their shared interfaces are not yet defined (see [implementation readiness](implementation-readiness.md), [Known limitations](mvp-limitations.md), and the [MVP gap analysis](mvp-gap-analysis.md)). Retrieval, generation, and API schemas are documented separately.

## Modules

| Module | Status | Purpose |
|---|---|---|
| `src/aksara/ingestion/language.py` | `Implemented` | Deterministic Thai/Latin script language detection with declared-language fallback |
| `src/aksara/ingestion/tokenizer.py` | `Implemented` | Pinned `cl100k_base` token counting via `tiktoken` |
| `src/aksara/ingestion/chunker.py` | `Implemented` | Deterministic block-accumulation chunker per ADR-0003: NFC normalization, page boundaries, heuristic heading stack, sentence/line/whitespace splitting, overlap on oversized continuations, exact offsets, deterministic `chunk_id` |
| `src/aksara/ingestion/parser.py` | `Implemented` | Strict UTF-8 plain-text parser, PDF structural validation, Azure Document Intelligence `prebuilt-layout` parser adapter, layout flattening to per-page text, format dispatcher |
| `src/aksara/ingestion/embeddings.py` | `Implemented` | Batch embedding integration, model/dimension verification, `IndexedChunk` pairing |
| `src/aksara/providers/embeddings.py` | `Implemented` | Azure OpenAI embedding adapter using Entra identity, with injectable client for tests |
| `src/aksara/ingestion/intake.py` | `Implemented` | Upload filename/media-type/size/content validation, content hash, stored document/version construction |
| `src/aksara/ingestion/lifecycle.py` | `Implemented` | Allowed status transitions, inclusive business-timezone effective dates, transient vs permanent classification, safe failure mapping, bounded retry policy |
| `src/aksara/ingestion/pipeline.py` | `Implemented` | Orchestration across parser, chunker, embedder, search indexing, status updates, idempotent replay/resume, and failure handling |

## Design Decisions

- **Dependency addition.** `tiktoken` was added to `pyproject.toml` and `uv.lock` because accepted ADR-0003 and the ingestion specification pin `cl100k_base` for token budgets and `token_count`. A whitespace approximation would violate the chunk ceiling in Thai and English text; alternatives without a pinned tokenizer would make offsets and budgets non-deterministic.
- **PDF extraction boundary.** PDF structure is validated locally before any provider call. Text extraction uses Azure Document Intelligence `prebuilt-layout`, flattened into page-ordered paragraphs and table rows (` | ` between cells, newline between rows). The parser accepts an injected client so unit tests do not require credentials or network access.
- **No competing ports.** The pipeline takes source bytes supplied by the caller because no source-storage port or source-key convention exists in shared contracts (readiness B2). It uses only the existing `DocumentParser`, `TextChunker`, `EmbeddingProvider`, `DocumentRepository`, and `SearchProvider` protocols.
- **Idempotency.** Chunk IDs are deterministic, search indexing upserts by `chunk_id`, active/indexed redelivery is acknowledged without reprocessing, and transient retries preserve the same identifiers.
- **Failure safety.** Permanent failures mark the version `failed` with a fixed safe `VersionFailure` message; transient failures use bounded exponential backoff and `retry_pending`, then `failed` with `retries_exhausted`. A version is never marked `active` unless indexing and the `indexed` status update both succeed; activation failures leave it `indexed`.

## Contract Dependencies Not Implemented Here

- **Source storage port and source-key convention (B2).** The worker that loads bytes by `version_id` and the blob adapter are not defined in shared contracts.
- **Ingestion queue and job schema (B2).** Service Bus publication/consumption, attempt-count persistence, DLQ diagnostics, and reconciliation of stored versions older than 120 seconds require an agreed queue/job contract.
- **Idempotency store (B2).** `Idempotency-Key` replay/conflict behavior belongs to the upload API and persistence layer.
- **Lifecycle enumeration and expected-status transitions (B1).** Activation/expiry/supersession sweeps, deletion verification/purge, and atomic claim guards need repository query/transition extensions. Supersession and purge are also blocked by the missing search removal capability.
- **API upload route (WS-1).** Multipart parsing, idempotency handling, request schema validation, and HTTP error mapping for `POST /api/v1/documents` are not implemented. The document status route exists separately and enforces the read matrix.
- **Configuration wiring (WS-7).** `AKSARA_*` settings and `.env.example` entries exist, but `IngestionSettings` is not built automatically from `Settings`; the manual ingestion wiring must map fields as shown in the [API usage guide](api-usage.md).

## Validation

- Unit tests cover language detection, tokenizer/chunker determinism, page and section provenance, offset slices, overlap, PDF validation, Azure layout flattening, parser error mapping, embedding batching/model checks, lifecycle transitions, retry policy, failure mapping, and upload validation.
- Integration tests run the real parser, chunker, and orchestration against the existing contract fakes for repository, embeddings, and search, covering success, future/expired dates, replay idempotency, content-hash mismatch, malformed/empty documents, transient retries, model mismatch, partial index writes, status-update failures, explicit retries, and processing redelivery.
- The ingestion-to-retrieval flow test runs intake validation, parsing, chunking, embedding, `AzureSearchProvider.index_chunks`, and `RetrievalOrchestrator.search` across the real modules with deterministic Azure SDK doubles, covering authorization, provenance, future-effective documents, and index identity.
