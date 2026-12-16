# Retrieval Engine Implementation

## Purpose

This document describes the implemented MVP retrieval engine behind the shared `SearchProvider` contract: query normalization, query embedding integration, Azure AI Search hybrid retrieval, authorization and effective-date filtering, semantic ranking, fallback behavior, source metadata mapping, and post-retrieval orchestration. It builds on the accepted decisions in [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md), [ADR-0005](../decisions/adr-0005-reranking-approach.md), [ADR-0007](../decisions/adr-0007-document-authorization.md), and the [retrieval specification](../specifications/retrieval.md).

## Status

| Capability | Status | Notes |
|---|---|---|
| Thai-English lexical normalization | `Implemented` | NFC normalization, whitespace collapse, PyThaiNLP `newmm` Thai segmentation, English lowercasing, identifier preservation |
| Authorization and effective-date filter compilation | `Implemented` | Deny-by-default classification/department/role/group matrix; fail-closed OData predicates |
| Azure AI Search hybrid adapter | `Implemented` | BM25 over derived lexical field plus HNSW cosine vector, built-in RRF, semantic ranker cutoff, lexical fallback |
| Index schema bootstrap and identity verification | `Implemented` | Schema/identity builder and verification helpers in the adapter; live Azure provisioning is deployment work |
| Source metadata mapping and ranking | `Implemented` | Contract `DocumentChunk`/`DocumentMetadata` preservation, deterministic ordering, sequential ranks |
| Retrieval orchestration | `Implemented` | Query normalization, provider invocation, current-repository post-retrieval re-checks |
| Live Azure AI Search validation and golden-dataset evaluation | `Planned` | Tests use deterministic SDK doubles and synthetic fixtures; benchmark validation tracks open question Q9 |

## Module Layout

| Path | Responsibility |
|---|---|
| `src/aksara/retrieval/config.py` | Validated retrieval configuration derived from `Settings`; defaults match the operations specification |
| `src/aksara/retrieval/normalization.py` | Display normalization and Thai-aware lexical derivation with a pinned tokenizer identity |
| `src/aksara/retrieval/authorization.py` | Read-matrix policy oracle and effective-date evaluation |
| `src/aksara/retrieval/filters.py` | OData filter compilation for authorization and effective dates, literal escaping, filter hashes |
| `src/aksara/retrieval/mapping.py` | `IndexedChunk` to index document mapping and index record to `SearchResult` mapping |
| `src/aksara/retrieval/ranking.py` | Semantic cutoff, deterministic tie-breaking, fused-order fallback, sequential ranks |
| `src/aksara/retrieval/diagnostics.py` | Identifier-only internal diagnostics and degraded flags |
| `src/aksara/retrieval/orchestrator.py` | `RetrievalOrchestrator` for query validation, provider calls, and post-retrieval re-checks |
| `src/aksara/providers/azure_search.py` | `AzureSearchProvider` implementing `SearchProvider`, index schema/identity, SDK error mapping |

Retrieval modules depend only on shared domain/interface contracts. Azure SDK types stay inside `src/aksara/providers/azure_search.py`.

## Request Flow

```mermaid
flowchart TD
    Q["SearchQuery or orchestrator request"] --> N["Normalize query + Thai lexical analysis"]
    N --> A["Compile authorization + effective-date filter"]
    A -->|No query role| DENY["Return no results without issuing a query"]
    A --> I["Load and verify index identity"]
    I --> E["Embed normalized query with EmbeddingProvider"]
    E -->|Embedding failure| LEX["Lexical-only BM25 with same filter"]
    E -->|Model/dimension mismatch| ERR["SearchProviderError (fail closed)"]
    E --> H["Hybrid BM25 + vector query with preFilter, RRF, semantic ranking"]
    H --> R["Map records, apply local authorization/effective re-check"]
    R --> K["Apply reranker cutoff and deterministic ordering"]
    K --> O["Return SearchResult list"]
    O --> P["Orchestrator repository re-check and rank renumbering"]
```

## Query Normalization and Lexical Derivation

The same `ThaiLexicalProcessor` transforms indexed chunk text and queries:

1. Unicode NFC normalization, trim, and collapse whitespace runs to one space.
2. Segment contiguous Thai spans with PyThaiNLP using the configured engine (`newmm` by default).
3. Lowercase ASCII/English text.
4. Preserve digits, alphanumeric identifiers, and meaningful separators such as `-`, `.`, `/`, and `_` as tokens (for example `PUMP-001`, `1.2`, and `POL/2026_01`).
5. Join derived tokens for the `lexical_text` field; keep the original normalized text in `text` for display and citations.

No translation, transliteration, query rewriting, or outside facts are added. Cross-language retrieval relies on the shared multilingual embedding space: an English query can retrieve Thai chunks through the vector path and semantic ranker, while lexical matching remains exact in the query's language.

The tokenizer identity is `{engine}:pythainlp-{package_version}:nfc-collapse-v1`. It is stored on every indexed record and in index metadata; a mismatch with the configured processor raises `SearchProviderError` instead of mixing tokenization configurations.

## Index Schema and Identity

`build_index_schema` constructs the Azure AI Search index with:

- Key field `chunk_id` plus document, version, chunk provenance, and citation metadata fields.
- Filterable `classification`, `department`, `effective_from`, and `effective_to` fields for authorization and date predicates.
- Filterable `embedding_model_id`, `tokenizer_config_version`, and `pipeline_version` provenance fields.
- Searchable `title` and `text` fields for semantic ranking, and a dedicated `lexical_text` field for BM25 over Thai-segmented tokens.
- A `content_vector` field configured for HNSW cosine search with the configured dimensions and profile.
- Semantic configuration `aksara-semantic` over title and text fields.

Index identity (embedding model ID, dimensions, tokenizer configuration version, and schema version) is stored in the index description. Before indexing or querying, the adapter loads the index definition and verifies the identity, required fields, vector dimensions/profile, and semantic configuration. Missing metadata or any mismatch fails closed with `SearchProviderError`.

`AzureSearchProvider.ensure_index(embedding_model_id=...)` creates or updates the schema. Changing embedding model/dimensions or tokenizer configuration requires reindexing; existing records with mismatched provenance are rejected rather than returned.

## Authorization and Effective-Date Filtering

`SearchFilterCompiler` compiles one filter expression applied to both lexical and vector retrieval:

- `Internal`: allowed for callers with a query role (`employee`, `knowledge_admin`, `security_admin`, or `evaluator` by default).
- `Confidential`: query role plus non-empty, trimmed department matching indexed `department`.
- `Restricted`: query role plus matching department plus `restricted_reader` role or `restricted-readers` group.
- Effective dates: `effective_from <= today` and (`effective_to == null` or `effective_to >= today`), where `today` is the calendar date in `AKSARA_BUSINESS_TIMEZONE`.

Values are OData-escaped; control characters are rejected. Callers without a query role receive no results and no query is issued. Policy compilation errors fail closed before any provider call. Vector queries use `vectorFilterMode=preFilter` so unauthorized chunks are not scored, counted, or returned. The adapter also re-checks mapped records locally after retrieval, and `RetrievalOrchestrator` re-checks current repository metadata/version state when a repository is supplied.

## Ranking and Degradation

Azure AI Search executes the hybrid query with a bounded candidate pool (`AKSARA_SEARCH_CANDIDATE_LIMIT`, default 50), built-in RRF (`k=60`), and the semantic ranker configured with `aksara-semantic`. The adapter requests `@search.reranker_score`.

- With valid reranker scores, results with score `< AKSARA_SEARCH_RERANK_MIN_SCORE` (default 2.0) are excluded, ordered by descending score then ascending `chunk_id`, and assigned sequential ranks from 1. `SearchResult.score` is the reranker score.
- Missing, out-of-range, or partial reranker scores fall back to fused provider order without applying the threshold, never invent a score, and record internal `reranker_unavailable`.
- Query embedding failure or a vector-query rejection retries lexical-only BM25 with the identical authorization/effective-date filter, records internal `dense_unavailable`, and returns authorized results. Embedding model/dimension mismatches never fall back; they raise `SearchProviderError`.
- Search service timeouts and 5xx/429 failures use bounded retries (`AKSARA_SEARCH_MAX_RETRIES`), then raise `SearchProviderError`; there is no unfiltered fallback.
- Empty authorized candidate sets return `[]`.

Degraded flags and per-query diagnostics (policy version, filter hash, business date, counts, timings, final opaque chunk IDs/scores/ranks) are delivered to an optional internal diagnostics sink. Query text and document content are never recorded in diagnostics. The shared `SearchResult` contract has no degraded field, so degradation is not propagated into response models (Q2 contract gap).

## Orchestration and Post-Retrieval Re-Check

`RetrievalOrchestrator` provides a thin retrieval boundary for callers:

1. Validate query length and normalize display text; reject blank queries before provider calls.
2. Refuse to call the provider for callers without a query role.
3. Build a contract `SearchQuery` with the configured default result limit unless overridden.
4. Call the configured `SearchProvider` and re-check each result against the policy and effective dates.
5. When a `DocumentRepository` is supplied, load each candidate's current version, drop missing/inactive/mismatched versions, evaluate authorization and effective dates against current repository metadata, and use that authoritative metadata in the returned result.
6. Drop denied candidates, preserve order and scores, truncate to the requested limit, and renumber ranks from 1.

Repository failures propagate so the API layer can fail closed with `503 dependency_unavailable`.

## Configuration

Retrieval settings are validated in `Settings` and mapped into `RetrievalConfig`:

| Setting | Default | Purpose |
|---|---:|---|
| `AKSARA_BUSINESS_TIMEZONE` | `Asia/Bangkok` | Inclusive effective-date business date |
| `AKSARA_THAI_TOKENIZER_ENGINE` | `newmm` | PyThaiNLP segmentation engine |
| `AKSARA_EMBEDDING_DIMENSIONS` | `3072` | Pinned vector dimensions verified against index identity |
| `AKSARA_SEARCH_CANDIDATE_LIMIT` | `50` | Hybrid candidate pool / vector `k` |
| `AKSARA_SEARCH_RERANK_MIN_SCORE` | `2.0` | Inclusive semantic reranker cutoff (0–4) |
| `AKSARA_RETRIEVAL_RESULT_LIMIT` | `20` | Default `SearchQuery.limit` used by orchestration |
| `AKSARA_SEARCH_TIMEOUT_SECONDS` | `5` | Per-attempt search and index metadata timeout |
| `AKSARA_SEARCH_MAX_RETRIES` | `1` | Bounded retries for transient search failures |
| `AKSARA_EMBEDDING_TIMEOUT_SECONDS` | `10` | Query embedding timeout |
| `AKSARA_EMBEDDING_MAX_RETRIES` | `2` | Bounded retries for transient query embedding failures |

Invalid timezone names, non-positive dimensions/timeouts, negative retry counts, out-of-range cutoffs, and invalid limits fail configuration validation with the setting name.

## Known Limitations

- **Lifecycle state in the index (Q2):** `IndexedChunk` has no lifecycle status and `SearchProvider` has no removal operation, so the index query cannot filter superseded, archived, or purged chunks. Effective dates are filtered in-query; post-retrieval and citation re-checks compensate during a request. Document update/archive/deletion must remain disabled until the shared contract is extended.
- **No client metadata filters (Q4):** `SearchQuery` has no filter field; only implicit authorization and effective-date predicates apply.
- **Degraded flag propagation:** `SearchResult` carries no diagnostics; degradation is recorded only in internal diagnostics until the contract is extended.
- **Embedding provider composition:** The search adapter consumes an injected `EmbeddingProvider`; the Azure OpenAI implementation is provided by `AzureOpenAIEmbeddingProvider`, and live connectivity validation remains deployment work.
- **Candidate and reranker diagnostics:** Per-retriever ranks are not returned by the Azure AI Search response and are not fabricated.
- **Live validation:** Unit and integration tests use synthetic Thai/English fixtures and deterministic SDK doubles. Retrieval quality, Thai reranker calibration, latency, and cost targets require golden-dataset evaluation.

## Validation

The retrieval test suite covers:

- `tests/retrieval/test_normalization.py`: Thai segmentation, English lowercasing, identifier preservation, shared chunk/query transformation, tokenizer identity.
- `tests/retrieval/test_authorization.py`: policy matrix, department trimming/case sensitivity, inclusive dates, business timezone, OData escaping, filter hash determinism.
- `tests/retrieval/test_mapping.py`: full index field mapping, derived lexical/vector fields, contract round-trip, source metadata preservation, malformed records.
- `tests/retrieval/test_ranking.py`: reranker cutoff and ordering, tie-breaking, limit, fallback order, degradation flags.
- `tests/retrieval/test_orchestrator.py`: normalization, blank/overlong queries, policy denial, repository current-state re-checks, rank renumbering, fail-closed repository errors.
- `tests/retrieval/test_config.py`: environment setting parsing and invalid configuration rejection.
- `tests/integration/test_ingestion_retrieval_flow.py`: end-to-end ingestion of plain text through the real parser, chunker, embedder, `AzureSearchProvider`, and `RetrievalOrchestrator` with deterministic Azure SDK doubles, covering index bootstrap, authorization, provenance, and future-effective filtering.
- `tests/providers/test_azure_search.py`: schema/identity bootstrap, idempotent indexing, hybrid/semantic query construction, query embedding integration, lexical fallback, model/dimension mismatch fail-closed behavior, vector rejection fallback, semantic/RRF fallback, service failure retries, empty results, backend leakage defense, cross-language path, and diagnostics redaction.

## Related Documents

- [Retrieval specification](../specifications/retrieval.md)
- [Retrieval engine design](../design/retrieval-engine.md)
- [ADR-0004: Hybrid retrieval](../decisions/adr-0004-hybrid-retrieval.md)
- [ADR-0005: Reranking approach](../decisions/adr-0005-reranking-approach.md)
- [ADR-0007: Document authorization](../decisions/adr-0007-document-authorization.md)
- [Operations and configuration](../specifications/operations-and-configuration.md)
