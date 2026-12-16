# Retrieval Specification

## Purpose

This specification defines implementation-ready MVP retrieval behavior behind `SearchProvider`: lexical and dense retrieval, fusion, reranking, result limits, authorization and effective-date filtering, diagnostics, and failure behavior. It aligns with [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md), [ADR-0005](../decisions/adr-0005-reranking-approach.md), and [ADR-0007](../decisions/adr-0007-document-authorization.md).

## Boundary and contract

- Entry point: `SearchProvider` (`src/aksara/interfaces/search.py`):
  - `index_chunks(chunks: Sequence[IndexedChunk]) -> None` — idempotent upsert keyed by `chunk_id`.
  - `search(query: SearchQuery) -> list[SearchResult]` — returns at most `query.limit` authorized, ranked results.
- `SearchQuery` fields: `query` (1–2000 chars), `user_context` (`UserContext`), `limit` (default 20, 1–100). There is no filter field.
- `SearchResult` fields: `chunk` (`DocumentChunk`), `document_metadata` (`DocumentMetadata`), `score` (provider relevance score, float), `rank` (one-based sequential).
- Vendor SDK types MUST NOT cross this boundary; the concrete Azure AI Search adapter lives under `providers/` and receives an `EmbeddingProvider` for query embeddings.

## Query normalization and Thai processing

The search adapter MUST apply the same preprocessing to indexed chunk text and queries:

1. Unicode NFC normalization; trim; collapse whitespace.
2. Thai spans: segment words with PyThaiNLP using configured engine `AKSARA_THAI_TOKENIZER_ENGINE=newmm` and the pinned dictionary/package version.
3. ASCII/English: lowercase for lexical indexing/search.
4. Preserve digits, alphanumeric identifiers, and meaningful separators as tokens; do not strip procedure numbers, policy IDs, or equipment codes.
5. Build the derived lexical field from `DocumentChunk.text`; store the original normalized text separately for display/citations. Never translate or rewrite the user's question with outside facts.

## Index fields

The adapter derives these fields from `IndexedChunk` and stores them in Azure AI Search:

| Field | Source / purpose |
|---|---|
| `chunk_id` | Key; `IndexedChunk.chunk.chunk_id` |
| `document_id`, `version_id`, `version` | `DocumentChunk` / `DocumentMetadata` provenance |
| `ordinal`, `section_path`, `page`, `start_offset`, `end_offset`, `token_count`, `pipeline_version` | `DocumentChunk` provenance |
| `title`, `owner`, `department`, `classification`, `language`, `effective_from`, `effective_to`, `source_reference` | `DocumentMetadata`; `department` and `classification` used by authorization filter; effective dates used by date filter |
| `text` | `DocumentChunk.text`, retrievable for result/citation content |
| `lexical_text` | Derived Thai-segmented, English-lowercased text for BM25 |
| `content_vector` | Dense embedding from `IndexedChunk.embedding`; dimensions configured (`AKSARA_EMBEDDING_DIMENSIONS`, default 3072); HNSW cosine |
| `embedding_model_id` | Must match query embedding model; index identity includes model/dimensions |
| `tokenizer_config_version` | Index metadata for Thai tokenizer/segmenter config; mismatch fails closed |

**Contract gap:** `IndexedChunk` has no lifecycle `status` field and `SearchProvider` has no delete or update-status operation. The index cannot currently filter `superseded`, `archived`, `deletion_requested`, or `purged` chunks or remove them from results. Effective dates are filterable via `DocumentMetadata`. Post-retrieval/citation re-checks enforce current state during a request; lifecycle gating requires a shared-contract extension (see [open questions](../decisions/open-questions.md) Q2).

## Retrieval pipeline

### 1. Validate and embed query

1. Orchestration validates `QuestionRequest` (1–2000 chars; unknown fields rejected with `422`).
2. The adapter embeds the query with the same configured embedding model/version/dimensions as chunks (`EmbeddingProvider.embed([query])`).
3. Verify the embedding model ID and dimensions match the index metadata. Mismatch -> raise `SearchProviderError` with a configuration/version error; API maps to `503 dependency_unavailable`. Never mix embedding spaces.
4. If the query embedding call fails transiently, the adapter **degrades to lexical-only BM25** using the same authorization and date filters, records internal degraded flag `dense_unavailable`, and returns authorized lexical results. If lexical search also fails -> `SearchProviderError` -> `503 dependency_unavailable`.

### 2. Build query predicates (inside the query)

Both lexical and vector executions MUST carry the same authorization and effective-date filters:

- **Authorization predicate:** compiled from `UserContext` (roles, groups, department) and policy configuration per [security specification](security.md) and [ADR-0007](../decisions/adr-0007-document-authorization.md). It filters on indexed `classification` and `department`. Deny-by-default; missing role/department -> no allow branch for affected classifications.
- **Effective-date predicate:** `effective_from <= today` AND (`effective_to == null` OR `effective_to >= today`), where today is the current date in `AKSARA_BUSINESS_TIMEZONE` (default `Asia/Bangkok`).
- **Tenant:** no tenant field exists in MVP contracts (single enterprise).
- **Client metadata filters:** none; `SearchQuery` has no filter field. Callers cannot request superseded/archived versions or broaden authorization.
- The adapter MUST reject/avoid issuing an unrestricted query if predicate compilation fails. Filters MUST be parameterized/escaped, never built from raw user input without escaping.

### 3. Hybrid query

- **Lexical:** BM25 over `lexical_text` using the normalized/segmented query string; search mode includes any term (`searchMode=any` equivalent) to preserve recall for multi-term bilingual queries.
- **Dense:** vector search over `content_vector` using the query embedding; cosine HNSW; `k=50`.
- **Fusion:** Azure AI Search built-in hybrid RRF with fixed `k=60`; candidate pool top 50 per retriever/fused top 50. Do not implement custom score normalization in the MVP.
- **Reranking:** apply Azure AI Search semantic ranker (`semanticConfiguration=aksara-semantic`) over the top 50 fused candidates, using the normalized original query for semantic relevance. Request `@search.rerankerScore`; do NOT request semantic answers; captions are optional and not returned to clients.
- **Cutoff:** exclude candidates with reranker score `< AKSARA_SEARCH_RERANK_MIN_SCORE` (default `2.0`, range 0–4). If the reranker is unavailable/partial, skip the threshold and keep RRF order with internal degraded flag `reranker_unavailable`.
- **Ordering:** final order by descending reranker score (or RRF score on fallback); ties broken by `chunk_id` ascending. Assign sequential `rank` starting at 1 to returned results.
- **Limit:** return at most `SearchQuery.limit` results. Question orchestration passes `limit=20`; context assembly later caps to 8 passages/6000 tokens.

### Result limits summary

| Setting | Default | Behavior |
|---|---:|---|
| `AKSARA_SEARCH_CANDIDATE_LIMIT` | 50 | Per-retriever/fused candidate pool inside adapter |
| `SearchQuery.limit` | 20 (contract default) | Maximum `SearchResult` values returned |
| `AKSARA_SEARCH_RERANK_MIN_SCORE` | 2.0 | Minimum `@search.rerankerScore` for inclusion |
| `AKSARA_MAX_EVIDENCE_PASSAGES` | 8 | Maximum passages selected into `RetrievedContext` |
| `AKSARA_MAX_CONTEXT_TOKENS` | 6000 | Maximum sum of evidence `token_count` in context |

## Authorization filtering inside retrieval

The adapter compiles the policy predicate from `UserContext` using the matrix in [security specification](security.md):

- `Internal`: allowed for query roles (`employee`, `knowledge_admin`, `security_admin`, `evaluator`).
- `Confidential`: allowed when caller has a query role AND `UserContext.department` is non-empty and equals indexed `department`.
- `Restricted`: allowed when caller has a query role AND department matches AND (`UserContext.roles` contains `restricted_reader` OR `UserContext.groups` contains `restricted-readers`).

The predicate MUST be applied to both BM25 and vector queries (e.g., Azure AI Search `filter` on the hybrid request) before scoring/counting; unauthorized chunks are not scored, counted, or returned. Do not filter only after response construction. The adapter records the filter hash/policy version in internal evaluation diagnostics, not in response fields.

## Diagnostics and evaluation capture

- `search` returns only `SearchResult` values; no diagnostics are exposed in the public API.
- Internal trace/evaluation capture records per query: request ID, policy/config version, stage timings, candidate counts before/after filter, degraded flags (`dense_unavailable`, `reranker_unavailable`), score/rank for returned candidates, and filter hash. It MUST NOT record raw query text or document content in default telemetry.
- Evaluation retrieval metrics use the server-side evaluation capture keyed by `X-Request-ID`; a diagnostics-only contract extension may add per-retriever ranks later. In the MVP final result `score`/`rank` are recorded.

## Failure behavior

| Scenario | Required behavior |
|---|---|
| Query embedding provider transient failure | Lexical-only BM25 with the same filters; internal degraded `dense_unavailable`; return authorized results |
| Query embedding model/dimensions mismatch with index | Raise `SearchProviderError`; API returns `503 dependency_unavailable`; do not fall back across a mismatched embedding/index identity |
| Azure AI Search query rejected due to a vector/index issue | Adapter may retry lexical-only with the same authorization/effective-date filters and record `dense_unavailable`; if the search service itself fails, raise `SearchProviderError` |
| Semantic ranker timeout/partial response/missing scores | Keep RRF ordering, apply no rerank threshold, record degraded `reranker_unavailable`, return authorized results |
| Azure AI Search unavailable/timeout/5xx | Raise `SearchProviderError`; API maps to `503 dependency_unavailable`; no unfiltered fallback |
| Authorization filter cannot be built / missing policy config | Fail closed: do not query; raise/return no results with an auditable configuration error |
| Empty authorized candidate set | Return `[]`; RAG abstains deterministically without a model call |
| Invalid/missing `UserContext` | API rejects unauthorized request before search; adapter never queries with an empty scope |
| Index/tokenizer/embedding configuration mismatch | Raise `SearchProviderError` with a configuration/version code; API returns `503 dependency_unavailable` |

**Contract gaps:** `SearchResult` has no degraded field, so `RetrievedContext.degraded` cannot be set from adapter degradation without a contract change; the adapter records degradation internally. Per-retriever ranks and index lifecycle status are not representable in current contracts. Do not fabricate these fields; track in [open questions](../decisions/open-questions.md) Q2.

## Related Documents

- [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md)
- [ADR-0005](../decisions/adr-0005-reranking-approach.md)
- [ADR-0007](../decisions/adr-0007-document-authorization.md)
- [Internal interfaces](../contracts/internal-interfaces.md)
- [Domain models](../contracts/domain-models.md)
- [RAG and citations specification](rag-and-citations.md)
- [Security specification](security.md)
