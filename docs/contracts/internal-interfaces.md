# Internal Interfaces

## Purpose

This document defines the provider-agnostic boundaries between orchestration code and concrete adapters. The protocols are `Implemented` in `src/aksara/interfaces/`; MVP adapters and orchestration are `Implemented` in `src/aksara/{ingestion,retrieval,generation,providers,repositories}/` and verified with deterministic doubles and a disposable PostgreSQL database; worker/queue, source blob storage, and production composition wiring remain `Planned`. Vendor SDK types must not cross these boundaries.

## Common Rules

- **Async I/O.** Parser, embedding, repository, search, and LLM protocol methods are asynchronous. The text chunker is synchronous because it is a deterministic local operation.
- **Opaque identifiers.** Models use the identifier strings defined in [domain models](domain-models.md); adapters own storage key formats.
- **No vendor leakage.** Protocol inputs and outputs are domain or contract models only.
- **Typed failures.** Adapters raise subclasses of `AksaraError` from `src/aksara/domain/errors.py` with stable codes. Orchestration maps them to `DocumentStatus.failed` or API error codes. Adapters never return misleading defaults.
- **Authorization.** Search providers receive `UserContext` and enforce authorization filters inside retrieval. No unauthorized chunk is scored, counted, or returned.
- **Sensitive data.** Adapters and orchestration do not log document content, question text, prompts, completions, or personal data.

## Interface Summary

| Protocol | Module | Purpose |
|---|---|---|
| `DocumentParser` | `src/aksara/interfaces/parser.py` | Extract text and page mapping from PDF or plain text |
| `TextChunker` | `src/aksara/interfaces/chunker.py` | Split parsed content into provenance-preserving chunks |
| `EmbeddingProvider` | `src/aksara/interfaces/embeddings.py` | Embed chunks and queries with one model identity |
| `DocumentRepository` | `src/aksara/interfaces/repository.py` | Persist documents, versions, and lifecycle status |
| `SearchProvider` | `src/aksara/interfaces/search.py` | Index chunks and run authorized search |
| `LLMProvider` | `src/aksara/interfaces/llm.py` | Generate text from role-tagged messages |

## Shared Typed Errors

Defined in `src/aksara/domain/errors.py`. Every error inherits from `AksaraError` and exposes a stable `code` class attribute.

| Error | `code` | Typical API mapping |
|---|---|---|
| `DocumentParsingError` | `parser_error` | `422 validation_failed` or version failure |
| `UnsupportedDocumentFormatError` | `unsupported_document_format` | `415 unsupported_media_type` |
| `MalformedDocumentError` | `malformed_document` | `422 validation_failed` or version failure |
| `EmptyDocumentError` | `empty_document` | Version failure `failed` |
| `DocumentRepositoryError` | `repository_unavailable` | `503 dependency_unavailable` |
| `DuplicateDocumentVersionError` | `duplicate_document_version` | `409 conflict` |
| `EmbeddingProviderError` | `embedding_provider_unavailable` | `503 dependency_unavailable` or `retry_pending` |
| `SearchProviderError` | `search_provider_unavailable` | `503 dependency_unavailable` |
| `LLMProviderError` | `llm_provider_unavailable` | `503 dependency_unavailable` |
| `UnknownCitationError` | `unknown_citation` | Withhold answer or record validation failure |
| `UnauthorizedCitationError` | `unauthorized_citation` | Withhold answer and raise security event |

## DocumentParser

```python
async def parse(self, request: ParseRequest) -> ParsedDocument: ...
```

`ParseRequest` carries source `content` bytes, `format` (`pdf` or `txt`), and optional `filename`. `ParsedDocument` returns extracted `text`, optional `pages` with one-based page numbers, and optional detected language. Unsupported, corrupt, or empty input raises a typed parser error.

## TextChunker

```python
def chunk(self, request: ChunkingRequest) -> list[DocumentChunk]: ...
```

`ChunkingRequest` carries document and version identity, `ParsedDocument`, declared language, `pipeline_version`, `max_tokens`, and `overlap_tokens`. The returned chunks are ordered by `ordinal`, preserve section/page/offset provenance, and never span versions. The same request must produce the same chunking.

## EmbeddingProvider

```python
async def embed(self, texts: Sequence[str]) -> EmbeddingResult: ...
```

`EmbeddingResult` contains one vector per input text in input order, the shared `model_id`, and `dimensions`. Chunk and query embeddings must use the same model and preprocessing; query calls pass a single-item sequence. Provider failures raise a typed error.

## DocumentRepository

```python
async def create_document(self, document: Document, version: DocumentVersion) -> None: ...
async def get_document(self, document_id: str) -> Document | None: ...
async def create_version(self, version: DocumentVersion) -> None: ...
async def get_version(self, version_id: str) -> DocumentVersion | None: ...
async def get_latest_version(self, document_id: str) -> DocumentVersion | None: ...
async def update_version_status(
    self,
    version_id: str,
    status: DocumentStatus,
    *,
    indexed_at: datetime | None = None,
    failure: VersionFailure | None = None,
) -> None: ...
```

- `create_document` atomically persists a new document and its first version.
- `create_version` persists a new immutable version and updates the document's latest version pointer.
- Read methods return `None` when the requested record does not exist.
- `update_version_status` changes lifecycle fields only; content, metadata, hash, and identifiers are immutable.
- Retries must be idempotent; callers use stable identifiers and idempotency at the orchestration boundary.

## SearchProvider

```python
async def index_chunks(self, chunks: Sequence[IndexedChunk]) -> None: ...
async def search(self, query: SearchQuery) -> list[SearchResult]: ...
```

- `IndexedChunk` combines a `DocumentChunk`, its `DocumentMetadata`, its embedding vector, and `embedding_model_id`.
- `index_chunks` upserts idempotently keyed by `chunk_id`; reprocessing replaces derived records without duplicates.
- `SearchQuery` carries `query` text, `UserContext`, and `limit` (default 20, range 1 to 100).
- `search` applies authorization filters inside the query and returns at most `limit` authorized `SearchResult` values with descending relevance and sequential ranks starting at 1.
- Provider failures raise a typed error; orchestration decides degradation or a mapped API error. Search never falls back to unfiltered results.

## LLMProvider

```python
async def generate(self, request: LLMRequest) -> LLMResponse: ...
```

`LLMRequest` carries role-tagged `messages` (`system`, `user`, or `assistant`), `max_output_tokens`, and `temperature`. `LLMResponse` returns `text`, `model_id`, `input_tokens`, `output_tokens`, and a normalized `FinishReason` (`stop`, `length`, `content_filter`, or `other`). Prompt construction, context limits, retry budgets, and citation validation belong to orchestration, not the provider adapter.

## Related Documents

- [Domain models](domain-models.md)
- [API contracts](api-contracts.md)
- [Flows](flows.md)
- [Architecture components](../architecture/components.md)
