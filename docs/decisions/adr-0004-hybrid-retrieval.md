# ADR-0004: Hybrid Retrieval Strategy

## Status

`Accepted`

## Date

`2026-12-16`

## Context

The MVP search boundary is `SearchProvider` in [`src/aksara/interfaces/search.py`](../../src/aksara/interfaces/search.py). Its `SearchQuery` contains only `query`, `user_context`, and `limit`; there is no filter parameter and no per-retriever result envelope. The search backend selected in ADR-0011 is Azure AI Search, which provides BM25 lexical search, vector search, hybrid RRF fusion, filters, and semantic ranking in one query surface.

Aksara must find exact Thai/English identifiers as well as semantically equivalent wording, enforce authorization inside retrieval, and degrade predictably without returning unauthorized content.

## Problem

Which lexical and dense retrieval configuration, fusion method, result limits, and authorization filtering rules should the MVP implement behind `SearchProvider`?

## Decision Drivers

- Thai text requires consistent segmentation between indexed chunks and queries.
- Exact procedure numbers, equipment codes, and policy IDs must remain searchable.
- Authorization must be applied inside the search query, not after results are returned.
- Deterministic ordering is required for evaluation and reproducibility.
- The MVP should not add a separate fusion or reranking service.

## Options Considered

### Option 1: Managed hybrid search in Azure AI Search with built-in RRF (chosen)

**Description.** Index a derived Thai-segmented lexical field and a dense vector field for each `IndexedChunk`. Execute a hybrid query that runs BM25 and vector search in parallel, fuses with Reciprocal Rank Fusion (RRF, fixed `k=60`), applies metadata filters in the query, and applies semantic reranking inside the same adapter. Return authorized `SearchResult` values ordered by final ranking, capped by `SearchQuery.limit`.

**Advantages.** Uses one backend and one query surface; authorization filters apply to both retrieval modes; RRF is deterministic and documented; no custom fusion code needs to be maintained; the `SearchProvider` interface stays unchanged.

**Disadvantages.** Provider-specific query and index behavior must be validated for Thai; per-retriever ranks are not exposed by the provider response; hybrid retrieval shares one availability domain, so a backend outage fails both retrievers together.

### Option 2: Separate lexical and vector queries fused in application code

**Description.** Call BM25 and vector search separately, implement RRF or weighted fusion in Aksara, and write combined results to Azure AI Search.

**Advantages.** Per-retriever diagnostics and independent fallback are explicit; fusion parameters are fully controlled.

**Disadvantages.** Adds custom ranking code and more provider calls; deviates from the managed capability selected in ADR-0011; increases latency and test surface.

### Option 3: Keyword-only or vector-only retrieval

**Description.** Use only BM25 or only embeddings.

**Advantages.** Simplest implementation.

**Disadvantages.** Keyword-only misses paraphrase and cross-language matches; vector-only misses exact identifiers and Thai terms with weak embedding coverage. Both fail the bilingual retrieval objective.

### Option 4: Defer retrieval fusion

**Description.** Leave fusion and filtering behavior to the implementation PR.

**Advantages.** No decision now.

**Disadvantages.** Independent components can implement incompatible filter, ranking, and degradation behavior.

## Decision

Adopt Option 1.

### Retrieval contract to implement inside `SearchProvider`

| Element | MVP decision |
|---|---|
| Lexical search | BM25 over a derived lexical field built from `DocumentChunk.text` |
| Thai lexical processing | PyThaiNLP `newmm` segmentation over Thai spans; ASCII lowercasing for English; identifiers keep digits and separators as tokens; same transformation applied to queries and indexed chunks |
| Dense retrieval | Azure OpenAI `text-embedding-3-large` by default (ADR-0011); pinned dimensions (`3072` default) and one model identity for chunks and queries |
| Fusion | Azure AI Search built-in RRF with the service's fixed `k=60`; no custom score normalization or learned fusion |
| Pre-rerank candidate pool | Up to `50` matches per retriever; top `50` fused candidates |
| Reranking | Azure AI Search semantic ranker (see [ADR-0005](adr-0005-reranking-approach.md)) |
| Returned results | At most `SearchQuery.limit`; question orchestration passes `20` (contract default) and context assembly later selects at most 8 passages |
| Ordering | Descending final relevance; `SearchResult.rank` starts at 1 and is sequential |
| Ties | Deterministic tie-break by `chunk_id` ascending when scores are equal |
| Authorization | Filter constructed from `UserContext` and document metadata using the policy in [ADR-0007](adr-0007-document-authorization.md); applied in the Azure AI Search query for both BM25 and vector retrieval |
| Default effective-date filter | `effective_from <= today` and (`effective_to == null` or `effective_to >= today`), evaluated in the configured business timezone (`Asia/Bangkok` by default) |
| Client filters | None in the MVP; `QuestionRequest` and `SearchQuery` have no filter fields |
| Index identity | Index name is configuration (`AZURE_SEARCH_INDEX_NAME`); an embedding-model or tokenizer mismatch with the index metadata returns `503 dependency_unavailable`, never mixed embeddings |

### Index record fields derived by the adapter

The concrete adapter stores, per `IndexedChunk`: `chunk_id` (key), `document_id`, `version_id`, `version`, `ordinal`, `title`, `owner`, `department`, `classification`, `language`, `effective_from`, `effective_to`, `source_reference`, `section_path`, `page`, `start_offset`, `end_offset`, `token_count`, `pipeline_version`, `chunk.text`, a segmented lexical field, the embedding vector, and `embedding_model_id`. These fields are derived from the shared `DocumentChunk` and `DocumentMetadata` models; no new domain fields are introduced.

### Authorization filter construction

The filter must be present on the query itself so unauthorized chunks are not scored, counted, or returned. The concrete policy-to-filter compiler is part of the search adapter and uses only contract fields:

- `classification` in `{Internal, Confidential, Restricted}`
- `department` equal to the caller's department where required
- `effective_from` / `effective_to` compared with the current business date

`UserContext` roles and groups are evaluated in the filter compiler according to the matrix in ADR-0007. The adapter must reject a query when the caller lacks the minimum query role or has an invalid `UserContext`. It must never fall back to an unfiltered query.

**Contract gap.** `IndexedChunk` has no lifecycle `status` field and `SearchProvider` has no delete/update-status operation. Therefore the current contract can filter effective dates from `DocumentMetadata` but cannot filter superseded, archived, deletion-requested, or purged versions inside the index query. The post-retrieval and citation re-checks in ADR-0007 compensate for current state, but the index contract must be extended before update/archive/delete behavior is enabled. This gap is recorded in the [decision summary](mvp-decision-summary.md) and [open questions](open-questions.md).

### Diagnostics and limits

- `SearchProvider.search` returns only authorized `SearchResult` values; diagnostics are not exposed to API clients.
- The adapter records internal diagnostics for evaluation: stage durations, candidate counts, degraded flags, score/rank, and filter hash. Per-retriever ranks require a contract extension or an evaluation-only query; the MVP records final rank and score and derives recall metrics from the evaluation trace.
- The question path requests `limit=20`; context assembly applies the 8-passage and 6,000-token caps from [RAG specification](../specifications/rag-and-citations.md). Retrieval evaluation uses the same path and records top-10 candidate IDs.

### Failure behavior

| Scenario | Behavior |
|---|---|
| Query embedding provider fails | Adapter runs lexical-only BM25 with the same authorization filter and effective-date filter; records degraded `dense_unavailable` in internal diagnostics |
| Azure AI Search returns a semantic partial response or reranker timeout | Adapter keeps RRF order, records degraded `reranker_unavailable`, and returns authorized results |
| Azure AI Search unavailable or returns a 5xx/timeout | Search raises `SearchProviderError`; API maps to `503 dependency_unavailable`; no unfiltered fallback |
| Authorization filter cannot be built or policy configuration is missing | Adapter raises/returns no results without querying; consumers fail closed |
| No authorized candidates | `search` returns an empty list; RAG abstains deterministically without calling the model |
| Index embedding model or tokenizer version mismatch | Raise `SearchProviderError` with an explicit configuration/version error; API returns `503 dependency_unavailable` |
| Query too long or malformed | API validates `QuestionRequest` (1–2000 chars) before retrieval; invalid input returns `422 validation_failed` |

**Degraded-state contract gap.** `RetrievedContext.degraded` exists, but `SearchResult` has no degradation field and `SearchProvider` has no diagnostics return. The adapter records degradation in internal evaluation/telemetry records; propagation into `RetrievedContext.degraded` requires a shared-contract extension and must not be simulated by mutating the result list.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | Filter compiler is security-critical code in the adapter | Tested against adversarial principals and production-equivalent policy; deny by default |
| Performance | Hybrid + semantic rerank adds backend latency | Target retrieval p95 <= 2 seconds; candidate pool and timeout are bounded |
| Cost | Hybrid and semantic ranking incur search query units | One managed query surface without a second reranker service; measure per query |
| Operability | Provider-specific index schema must be maintained | Existing ADR-0011 stack; index version and configuration are recorded |
| Portability | RRF behavior and semantic ranking are Azure-specific | `SearchProvider` keeps vendor types out of domain code; replacement requires a new ADR |
| Complexity | Provider does fusion and reranking; per-retriever diagnostics are limited | No custom ranking service in MVP |

## Consequences

### Positive

- Exact identifiers, Thai terms, and semantic paraphrases are searched in one authorized hybrid query.
- Query ordering is deterministic for identical inputs, index records, and configuration.
- Unauthorized chunks are excluded at the filter stage and re-checked after retrieval.

### Negative

- A backend outage fails both retrievers; there is no cross-provider fallback.
- Current contracts cannot represent index lifecycle status or return per-retriever diagnostics; updates/deletions and detailed diagnostics require contract changes.
- Thai segmentation and index analyzer behavior require validation on the golden dataset.

### Neutral

- Retrieval candidate limits are configuration values; changing them requires re-evaluation.
- Query rewriting, translation, learned sparse retrieval, and synonym maps are excluded from the MVP.

## Validation

- Retrieval evaluation on the versioned golden dataset reports Recall@5 >= 90% and MRR@10 >= 0.80 overall and per language stratum, with a pinned tokenizer, embedding model, and index configuration.
- Authorization tests verify the filter is present in every search query and that adversarial principals receive zero unauthorized chunks, counts, or existence signals.
- Failure-injection tests verify lexical-only degradation when query embedding fails, RRF fallback on semantic ranker failure, and `503 dependency_unavailable` when the search service is unavailable.
- Reopen if Thai retrieval targets miss, p95 retrieval latency exceeds 2 seconds, or the index contract is extended for lifecycle/status filtering.

## References

- [Shared contracts: internal interfaces](../contracts/internal-interfaces.md)
- [Retrieval engine design](../design/retrieval-engine.md)
- [Authorization model design](../design/authorization-model.md)
- [ADR-0003](adr-0003-thai-aware-chunking.md)
- [ADR-0005](adr-0005-reranking-approach.md)
- [ADR-0007](adr-0007-document-authorization.md)
- [ADR-0011](adr-0011-azure-technology-stack.md)
