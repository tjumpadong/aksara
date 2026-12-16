# Test Fixtures and Mock Adapters

This directory holds deterministic, synthetic test data for the Aksara MVP. Nothing here requires Azure OpenAI, Azure AI Search, a database, network access, or credentials.

## Contracts and Decisions

The test foundation builds on the shared contracts in `src/aksara/domain/` and `src/aksara/interfaces/` and follows the MVP decisions in ADR-0003 (Thai-aware chunking), ADR-0004 (hybrid retrieval), ADR-0005 (reranking), ADR-0007 (document authorization), ADR-0012 (MVP scope), ADR-0013 (ingestion metadata), and ADR-0014 (RAG output and citations).

- Domain models, errors, enums, and adapter protocols are imported from the shared contract modules; no competing production interfaces are defined here.
- `tests/support/models.py` contains only fixture-container schemas that wrap contract models (catalog, embedding fixture, search case).
- `tests/fakes/protocols.py` re-exports the shared protocols for convenience in tests.
- The mock adapters implement the shared `DocumentRepository`, `DocumentParser`, `EmbeddingProvider`, `SearchProvider`, and `LLMProvider` protocols with the contract's async signatures.
- `ReferenceTextChunker` implements the shared `TextChunker` protocol as a test-only reference for chunking tests and fixture generation.

## Layout

| Path | Contents |
|---|---|
| `documents/catalog.json` | Metadata catalog for synthetic document fixtures |
| `documents/*.txt` | Thai, English, mixed, flattened-table, empty, and versioned text fixtures |
| `documents/*.pdf` | Minimal synthetic PDF fixtures; `malformed.pdf` is intentionally invalid |
| `retrieval/chunks.json` | Synthetic `DocumentChunk` records with version provenance |
| `retrieval/embeddings.json` | Deterministic `EmbeddingResult` plus matching chunk IDs |
| `retrieval/ranked_results.json` | Ranked `SearchResult` records including an irrelevant low-score result |
| `retrieval/missing_evidence.json` | Query scenario with no results |
| `retrieval/insufficient_evidence.json` | Query scenario with results below the relevance threshold |
| `../fakes/` | Mock repository, parser, embedding, search, and LLM adapters |
| `../support/` | Builders, fixture loaders, reference helpers, reference chunker, and temp data utilities |

All document and query content is fictional. The Thai policy, equipment procedure, maintenance table, and operations notices are synthetic examples for tests only.

## Using Fixtures

Shared pytest fixtures are defined in `tests/conftest.py`:

- Documents (`DocumentFixture`): `thai_document`, `english_document`, `mixed_document`, `table_document`, `empty_document`, `malformed_document`, `superseded_document`, `updated_document`.
- Retrieval: `sample_chunks`, `embedding_fixture`, `ranked_search_case`, `missing_evidence_case`, `insufficient_evidence_case`, `sample_results`.
- Temporary data: `temp_fixture_store` (backed by pytest's `tmp_path`).

Load fixtures directly when a test needs custom combinations:

```python
from tests.support.fixtures import (
    load_chunks,
    load_document_fixture,
    load_search_case,
)

fixture = load_document_fixture("thai_policy")
chunks = load_chunks()
case = load_search_case("ranked_results")
```

`load_document_fixture` returns a `DocumentFixture` with contract `document` and `version` objects plus the source bytes. It computes `size_bytes`, `content_hash`, and `media_type` from the fixture file and metadata.

Build small synthetic objects without catalog files using the factories and builders in `tests/support/builders.py`:

```python
from tests.support.builders import (
    DocumentChunkBuilder,
    DocumentVersionBuilder,
    make_document_for_version,
    make_metadata,
    make_search_result,
    make_user_context,
)

version = DocumentVersionBuilder().with_version(2).build()
document = make_document_for_version(version)
chunk = (
    DocumentChunkBuilder()
    .with_document(
        document.document_id,
        version_id=version.version_id,
        version=version.version,
    )
    .build()
)
result = make_search_result(chunk=chunk, metadata=version.metadata, score=0.9)
user_context = make_user_context(department="operations")
```

Use `TempDataSource` or `temporary_fixture_store()` to copy fixtures into an isolated directory:

```python
from tests.support.temp_data import temporary_fixture_store

with temporary_fixture_store() as store:
    copied = store.copy_fixture("documents/thai_policy.txt")
    store.write_text("nested/generated.txt", "synthetic output")
```

Paths are confined to the temporary root; traversal attempts raise `ValueError`.

## Using Mock Adapters

```python
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.chunker import ReferenceTextChunker
```

The parser, repository, embedding, search, and LLM adapters expose async methods matching the shared protocols. Tests call them through `asyncio.run(...)`.

### MockDocumentRepository

In-memory storage implementing `DocumentRepository`:

- `create_document(document, version)` atomically stores the logical document and its initial version and rejects mismatched pointers.
- `create_version(version)` appends an immutable version and advances the document's latest version pointer and metadata.
- `get_document`, `get_version`, and `get_latest_version` return `None` for missing records.
- `update_version_status` updates only lifecycle fields (`status`, `indexed_at`, `failure`).
- Duplicate documents/versions raise `DuplicateDocumentVersionError`; unknown parents or versions raise `DocumentRepositoryError`.
- Pass `fail_with=DocumentRepositoryError(...)` to simulate an outage.

### MockDocumentParser

Implements `DocumentParser` over `ParseRequest` -> `ParsedDocument`:

- Plain text is decoded as UTF-8, NFC-normalized, given normalized `\n` line endings, and returned with `pages=[]` (plain-text chunks therefore have `page=null`) and a detected language.
- Empty or whitespace-only input raises `EmptyDocumentError`.
- Invalid UTF-8 and malformed PDF headers raise `MalformedDocumentError`.
- PDF responses are not extracted by the mock; register them by filename with `parser.register("english_policy.pdf", parsed_document)`. A valid but unregistered PDF raises `DocumentParsingError`.
- Pass `fail_with=DocumentParsingError(...)` to simulate a parser outage.

### MockEmbeddingProvider

Implements `EmbeddingProvider` and returns an `EmbeddingResult`:

- Vectors are deterministic, unit-normalized Blake2b hashes of UTF-8 text.
- Defaults: `dimension=8`, `model_id="fake-embedding-v1"`.
- Dimension must be between 1 and 64.
- Pass `fail_with=EmbeddingProviderError(...)` to simulate an embedding outage.

### MockSearchProvider

Implements `SearchProvider` over a configured result set:

- `index_chunks` upserts `IndexedChunk` records by `chunk_id`, so repeated indexing is idempotent.
- `search` applies the configured authorization callback, sorts by descending score and then ascending `chunk_id` for deterministic tie-breaking, truncates to `query.limit`, and renumbers ranks from 1.
- The authorization callback receives each `SearchResult` and the query `UserContext`; it defaults to allowing all results for non-security fixture tests. Security tests must configure a production-equivalent policy oracle rather than relying on the default.
- Pass `fail_with=SearchProviderError(...)` to simulate a search outage.

### MockLLMProvider

Implements `LLMProvider` and returns an `LLMResponse` without calling a model provider:

- Default output is deterministic JSON-in-text matching ADR-0014: `disposition`, `answer` with a `[C1]` marker, `claims`, and `abstention_message`.
- `MockLLMMode.GROUNDED` returns an answered JSON response.
- `MockLLMMode.ABSTAIN` returns an abstained JSON response with an empty answer, empty claims, and a safe abstention message.
- `MockLLMMode.UNCITED` returns an answered JSON response with empty claims for validation tests.
- Pass `response_text=...` to return custom or malformed raw text.
- Usage token counts are deterministic whitespace approximations, not `cl100k_base` counts.
- Pass `fail_with=LLMProviderError(...)` to simulate a generation outage.

## Reference Helpers

`tests/support/reference.py` contains small test-only rules for initial behavior tests:

- `extract_citation_ids(text)` extracts `[C1]`-style markers in appearance order.
- `map_citations(citation_ids, results)` maps `C1..Cn` to `SearchResult` provenance, deduplicates, returns citations in citation-label order, raises `UnknownCitationError` for labels outside the supplied results, and sets `deep_link` only when `source_reference` is an absolute `http(s)` URL (ADR-0014).
- `assess_evidence(results, min_score, max_items)` returns selected `SearchResult` values or an `EvidenceDecision` with `no_evidence` / `insufficient_evidence` (ADR-0014 prep-generation abstention).

`tests/support/chunker.py` provides `ReferenceTextChunker`, a test-only `TextChunker` that follows the ingestion specification (ADR-0003) where practical without adding dependencies:

- Deterministic chunk IDs use `chk_` plus 24 hex characters of SHA-256 over the UTF-8 string `document_id|version_id|ordinal|sha256(chunk_text)`.
- Normalizes Unicode to NFC and line endings to `\n`, collapses repeated spaces/tabs, and trims text before computing offsets.
- Detects numeric headings, Thai labels (`หมวด`, `ข้อ`, `บทที่`, `ส่วนที่`), and English labels (`SECTION`, `CHAPTER`, `ANNEX`, `APPENDIX`); keeps original heading lines in chunk text, maintains section paths, and assigns language per chunk.
- Never spans documents, versions, or pages; plain text has `page=null`; PDF page attribution uses `ParsedDocument.pages` joined by blank lines.
- Splits overlong blocks at whitespace boundaries so `token_count` stays within `max_tokens`, and returns deterministic output for the same request.

Known test-chunker limitations, documented so they are not mistaken for production behavior:

- Token counts use whitespace words instead of a pinned `cl100k_base` tokenizer.
- Only `overlap_tokens=0` is supported; non-zero overlap raises `ValueError`.
- Table layout structure is not reconstructed; fixtures use flattened ` | ` table text as ADR-0003 describes.

Replace the reference chunker with the production `TextChunker` implementation in later work; use the fixtures and tests here to validate that implementation.

## Adding Fixtures

1. Add the synthetic file under `documents/` or `retrieval/`.
2. For documents, add a unique entry to `documents/catalog.json` with contract-shaped `metadata` and lifecycle fields.
3. Keep the fixture small, deterministic, and free of real data, credentials, or organization names.
4. Update schema validation or retrieval tests when the new fixture adds a new scenario.
