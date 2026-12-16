# ADR-0005: Reranking Approach

## Status

`Accepted`

## Date

`2026-12-16`

## Context

The retrieval design requires a bounded reranking stage and an evidence cutoff before context assembly. The MVP shared contracts expose a single `SearchProvider` with `SearchQuery(query, user_context, limit)` and `SearchResult(chunk, document_metadata, score, rank)`; there is no separate reranker interface.

ADR-0011 selected Azure AI Search, which provides a semantic ranker that reranks the top 50 results of a BM25, vector, or hybrid query and returns `@search.rerankerScore` in the range 0–4. Semantic ranking is a premium feature with capacity and region considerations.

## Problem

Which reranking mechanism and evidence cutoff should the MVP use without adding a second provider or contract, and how should it fail when unavailable?

## Decision Drivers

- Bilingual Thai-English relevance must improve over fused retrieval ordering.
- The `SearchProvider` contract must remain unchanged.
- Latency and cost must stay bounded per query.
- Reranker failure must degrade safely without bypassing authorization.
- The cutoff must be explainable and calibrated on the golden dataset.

## Options Considered

### Option 1: Azure AI Search semantic ranker inside the search adapter (chosen)

**Description.** Enable a semantic configuration on the Azure AI Search index and request semantic ranking on the hybrid query. Use `@search.rerankerScore` to order candidates and apply a configurable minimum score (`AKSARA_SEARCH_RERANK_MIN_SCORE`, initial default `2.0`) before returning authorized results up to `SearchQuery.limit`.

**Advantages.** No new provider, deployment, or interface; reranks the existing hybrid result set; can be enabled/disabled by configuration; failure can fall back to RRF order.

**Disadvantages.** Provider-specific behavior and language quality must be validated on Thai/English gold queries; score distributions can vary slightly with service updates; only the top 50 fused candidates are eligible; semantic ranking is a billed premium feature.

### Option 2: Independent cross-encoder or cloud reranking API

**Description.** Add a dedicated reranker deployment or vendor API between retrieval and RAG.

**Advantages.** Potential quality gains and independent model choice.

**Disadvantages.** Adds a provider, credentials, latency, cost, and a new internal interface beyond the shared MVP contracts; requires a separate ADR for model selection and evaluation.

### Option 3: No reranking; return RRF order

**Description.** Use hybrid RRF ordering without a second ranking stage.

**Advantages.** Lowest latency and cost; simplest.

**Disadvantages.** Leaves FR-5.1 unanswered and may rank semantically weaker passages ahead of direct answers; no relevance cutoff exists beyond candidate ranking.

### Option 4: LLM-based reranking

**Description.** Ask a chat model to score each candidate.

**Advantages.** Can use the existing LLM provider.

**Disadvantages.** Nondeterministic, costly, slow for 20–50 passages, and would consume generation context; violates the bounded latency budget.

## Decision

Adopt Option 1.

### Configuration

| Item | MVP value | Notes |
|---|---:|---|
| Semantic configuration | `aksara-semantic` over index `title` and `chunk.text` fields | Defined in index schema; index name/config recorded in run manifests |
| Candidate set reranked | Top 50 fused candidates | Provider limit for semantic ranking |
| Minimum reranker score | `2.0` | `AKSARA_SEARCH_RERANK_MIN_SCORE`; score range 0–4; calibrate on golden dataset |
| Results returned | Up to `SearchQuery.limit` | Authorization filter remains applied before/around reranking; no unauthorized candidate reaches the reranker result list |
| Ordering | Descending `@search.rerankerScore`; tie-break by `chunk_id` ascending | `SearchResult.score` carries the provider score used for ordering |
| Semantic answers/captions | Do not request semantic answers; captions optional and not returned to clients | The RAG stage uses `chunk.text` and metadata |

### Cutoff behavior

- Candidates with a reranker score below the configured threshold are excluded from the returned `SearchResult` list.
- If all candidates fall below the threshold, `search` returns an empty list and RAG abstains without a model call.
- The threshold is a ranking/evidence-cutoff control, not an authorization control. Authorization filtering is applied in the Azure AI Search query before reranking and re-checked after retrieval.

### Failure behavior

| Scenario | Behavior |
|---|---|
| Semantic ranker unavailable, times out, or returns a semantic partial response | Keep the RRF-fused order, apply the same authorization filter, return authorized results up to `limit`, and record degraded `reranker_unavailable` in internal diagnostics |
| Reranker returns a score outside the expected range or misses a candidate | Use RRF order for missing scores and record a diagnostic warning; never invent a score |
| Search service unavailable | `SearchProviderError` -> `503 dependency_unavailable` |
| Threshold is misconfigured (negative, non-numeric, or >4) | Reject configuration at startup; fail closed rather than silently disabling the cutoff |

**Contract note.** The shared `SearchProvider` interface has no degraded flag on `SearchResult`; degradation is recorded in internal traces/evaluation records. `RetrievedContext.degraded` is not set from this signal until the contract is extended (documented in the [decision summary](mvp-decision-summary.md)).

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | Reranker runs only on authorized-filtered candidates; threshold is not an auth control | Post-retrieval authorization re-check still runs; no unauthorized data enters the rerank output |
| Performance | Semantic reranking adds provider latency | Target retrieval p95 <= 2 seconds; bounded candidate pool and timeout |
| Cost | Semantic ranking is billed by usage | Avoids a second reranking deployment; cost is measured per query |
| Operability | Requires a semantic configuration and regional availability | Same Azure AI Search service; configuration is versioned |
| Quality | Thai quality is unproven until benchmarked | Explicit validation gate and reopen condition |

## Consequences

### Positive

- Reranking and evidence cutoff are available without a new interface or vendor.
- Reranker outage degrades predictably to RRF order with authorization intact.
- Threshold and ordering are configuration-controlled and recorded in evaluation provenance.

### Negative

- Only the top 50 fused candidates can be reranked.
- Reranker score threshold requires calibration and may change after model updates.
- Semantic ranking cost/latency must be monitored.

### Neutral

- Semantic answers and captions are not part of the MVP response.
- A dedicated reranker remains a future option behind a new ADR if semantic ranking fails Thai quality targets.

## Validation

- Retrieval/reranking evaluation compares RRF-only ordering with semantic-reranked ordering on the golden dataset: MRR@10 and NDCG@10 per stratum; the decision is retained only if it improves ordering without breaching the retrieval p95 target.
- Calibrate `AKSARA_SEARCH_RERANK_MIN_SCORE` from the score distribution of answerable and unanswerable gold queries; record the chosen value in the run manifest.
- Verify failure-injection tests for timeout, partial response, missing score, and misconfiguration.
- Reopen if Thai reranking fails to improve MRR/NDCG, p95 retrieval latency exceeds 2 seconds, or semantic ranking cost exceeds the approved budget.

## References

- [Retrieval engine design](../design/retrieval-engine.md)
- [Metrics](../evaluation/metrics.md)
- [ADR-0004](adr-0004-hybrid-retrieval.md)
- [ADR-0011](adr-0011-azure-technology-stack.md)
