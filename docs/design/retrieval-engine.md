# Retrieval Engine Design

## Purpose

The retrieval engine selects the evidence that downstream generation is allowed to use. It combines lexical and dense retrieval, applies authorization before scoring is exposed, fuses rankings, and reranks a bounded candidate set.

**MVP alignment.** The implementation-ready MVP behavior is defined in [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md), [ADR-0005](../decisions/adr-0005-reranking-approach.md), [ADR-0007](../decisions/adr-0007-document-authorization.md), and the [retrieval specification](../specifications/retrieval.md). Azure AI Search executes one authorized hybrid query (BM25 over a derived Thai-segmented lexical field plus dense vector, built-in RRF `k=60`, top-50 candidates, semantic ranker cutoff default `2.0`). There are no client metadata filters in MVP; authorization uses only `UserContext` and `DocumentMetadata` fields; per-retriever diagnostics and degraded-flag propagation are limited by the current `SearchProvider`/`SearchResult` contract (recorded internally in evaluation capture; Q2).

## Responsibilities

- Analyze the query enough to choose retrieval behavior and filters.
- Generate lexical and dense candidates in parallel.
- Apply authorization predicates inside retrieval.
- Fuse candidate rankings deterministically.
- Rerank candidates and apply an evidence cutoff.
- Return diagnostics required for evaluation.
- Degrade predictably when a retriever or reranker fails.

## Inputs and Outputs

| Direction | Item | Notes |
|---|---|---|
| Input | Normalized query text | Original and segmented forms |
| Input | Detected language and script | Thai, English, mixed |
| Input | Authorization scope | Effective permissions from the policy decision point |
| Input | Optional filters | None in MVP; authorization and effective dates are implicit and mandatory (Q4) |
| Input | Limits | Candidate count, rerank count, latency budget |
| Output | Ranked evidence | Chunk ID, document ID, version, section, scores |
| Output | Internal diagnostics | Evaluation capture records stage timings/counts/final rank/score where available; per-retriever ranks are limited by the `SearchProvider` contract (Q2) |
| Output | Degradation flags | Internal only (`dense_unavailable`, `reranker_unavailable`); not exposed by `SearchResult` in the current contract |
| Output | Retrieval trace | Stage latencies and counts |

## Retrieval Stages

```mermaid
flowchart LR
    Q["Query"] --> AN["Query analysis"]
    AN --> LEX["Lexical retrieval"]
    AN --> DEN["Dense retrieval"]
    AUTH["Authorization scope"] --> LEX
    AUTH --> DEN
    LEX --> FUSE["Rank fusion"]
    DEN --> FUSE
    FUSE --> RR["Reranking"]
    RR --> CUT["Evidence cutoff"]
    CUT --> OUT["Ranked evidence"]
```

### 1. Query Analysis

The engine normalizes the query, detects language and script, and extracts signals that affect retrieval:

- Exact identifiers such as procedure numbers or equipment codes.
- Quoted phrases that should be treated lexically.
- Temporal intent such as "current" or "as of last year".
- Document-type hints such as "policy" or "maintenance manual".

Query rewriting is optional and must be evaluated. It must never introduce facts that are not in the user's question.

### 2. Lexical Retrieval

Lexical retrieval handles exact terms, identifiers, and Thai terms that embeddings represent imprecisely. Indexed text is normalized and segmented with the same configuration used for queries. The engine records the lexical rank for each candidate.

### 3. Dense Retrieval

Dense retrieval embeds the query with the same model used for chunks. It captures paraphrase and cross-language similarity. Vector search is approximate; recall at the candidate limit is measured in evaluation.

### 4. Authorization Filtering

The authorization predicate is part of every retrieval query. In the MVP it references classification, department, caller roles/groups (from `UserContext`), and effective dates; lifecycle state is enforced by post-retrieval and citation re-checks because the index contract lacks status (Q2). Filtering after retrieval is not acceptable because it leaks through counts, scores, timing, and snippets.

If policy evaluation is unavailable, retrieval fails closed.

### 5. Rank Fusion

Fused ranking combines lexical and dense results. Candidate methods include reciprocal rank fusion, weighted score normalization, and learned fusion. The initial design preference is a simple, deterministic method whose behavior is easy to explain and evaluate; the final choice is an ADR.

Fusion must be stable: identical inputs and configuration produce identical ordering.

### 6. Reranking

The MVP uses the Azure AI Search semantic ranker over the top 50 fused candidates with semantic configuration `aksara-semantic` and `@search.rerankerScore`; a configurable minimum score (default `2.0`, range 0–4) removes weak evidence before context assembly. Fallback keeps RRF order with internal `reranker_unavailable` degradation (ADR-0005).

### 7. Evidence Cutoff

The final evidence set is limited by:

- A minimum relevance score.
- A maximum passage count.
- A token budget for context assembly.
- Diversity rules that avoid near-duplicate passages from the same section.

## Ranking and Evaluation Hooks

Every response records enough information to reproduce the ranking decision:

- Query normalization and segmentation version.
- Lexical and dense model or index versions.
- Fusion parameters.
- Reranker version and threshold.
- Candidate counts at each stage.
- Per-candidate scores.

This supports Recall@5, MRR@10, and NDCG@10 computation without re-running retrieval blindly.

## Design Considerations

- **Recall versus latency.** Candidate limits are a direct trade-off. The benchmark plan defines the corpus size and load profile at which the limit is tested.
- **Thai lexical quality.** Segmentation errors reduce recall. The tokenizer version is part of the index configuration and must match query processing.
- **Cross-language matching.** An English query may legitimately retrieve Thai evidence. The evaluation set includes cross-language cases.
- **Filters and authorization.** The MVP has no client-selected filters; authorization and effective-date filters are mandatory and cannot be overridden by the client (Q4).
- **Staleness.** Retrieval reads index records that reference document versions. A version that becomes non-effective must stop being returned without requiring a full reindex.
- **Explaining results.** Reviewers need to see why a passage was retrieved. Diagnostics are stored with the query trace, not exposed raw to end users.

## Failure Scenarios

| Scenario | Behavior |
|---|---|
| Query embedding unavailable | Run lexical-only BM25 with the same authorization/date filters; record internal `dense_unavailable` |
| Azure AI Search unavailable/5xx/timeout | Return typed `SearchProviderError` mapped to `503 dependency_unavailable`; no unfiltered fallback |
| Semantic ranker timeout/partial | Keep RRF order with no rerank threshold; record internal `reranker_unavailable` |
| Authorization service unavailable | Fail closed with an error |
| Reranker timeout | Return fused order marked degraded |
| Empty candidate set | Return `no_evidence` so RAG can abstain deterministically |
| Index version mismatch | Reject the query with an operational error |
| Query too long | Truncate with a recorded warning or reject per policy |

## Security Considerations

- Every retrieval call carries an authenticated principal and a resolved authorization scope.
- The index never returns a document the principal cannot read, regardless of score.
- Error messages do not reveal restricted document titles or counts.
- Query text is sensitive. It is not logged by default and is retained only in the request trace identifier.
- Cross-tenant filters are mandatory if multi-tenancy is introduced.
- Retrieved content is treated as untrusted data downstream.

## Future Extension Points

- Learned sparse retrieval for Thai technical vocabulary.
- Query classification to route policy questions versus procedural questions.
- Per-document-type retrieval profiles.
- Caching of authorized result sets with short TTLs and strict keying.
- Multi-vector or late-interaction retrieval, if evaluation justifies the cost.
- Graph-aware retrieval for cross-document procedure dependencies.

## Related Documents

- [Ingestion pipeline](ingestion-pipeline.md)
- [RAG orchestration](rag-orchestration.md)
- [Authorization model](authorization-model.md)
- [Evaluation metrics](../evaluation/metrics.md)
- [Observability and cost](observability-and-cost.md)
