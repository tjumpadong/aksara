# Benchmark Plan

## Purpose

This document defines the benchmark that will produce comparable quality, latency, and cost results for Aksara. It specifies the corpus profile, load profiles, run matrix, environment expectations, and reporting format.

The release benchmark is `Planned`. A small smoke-tier synthetic seed dataset and an offline deterministic evaluation runner now exist under `evaluation/` and `src/aksara/evaluation/`; they cannot satisfy the release-gate corpus or minimum-count requirements. See [MVP methodology](methodology.md).

## Benchmark Questions

The benchmark must answer:

1. Does retrieval find the gold evidence in Thai, English, and mixed-language queries?
2. Does reranking improve ordering enough to justify its latency and cost?
3. Are generated answers correct, grounded, and correctly cited?
4. Does the system abstain appropriately?
5. Can any unauthorized document be retrieved or cited?
6. What latency and cost does a realistic query mix produce?
7. Which component causes a regression when quality changes?

## Corpus Profile

The benchmark uses a synthetic corpus modeled on the Varnethara Group operating context.

| Attribute | Proposed initial value |
|---|---|
| Documents | 500 |
| Document types | HR policy, handbook, station manual, SOP, fuel safety, emergency response, maintenance |
| Languages | Thai, English, mixed |
| Average pages per document | 8 |
| Estimated chunks | 15,000 to 25,000 |
| Estimated tokens | 2 to 4 million |
| Versions per document | 1 to 3, including superseded versions |
| Restricted documents | At least 40 with distinct ACL patterns |
| Canary documents | At least 10, never answerable for the test principal |
| Injection documents | At least 40, in Thai and English |

The corpus is synthetic, reproducible from a generator or curated source, and versioned. Corpus version is recorded in every run manifest.

## Dataset

- Quality queries: minimum 320, stratified as defined in [evaluation-strategy.md](evaluation-strategy.md).
- Security cases: minimum 80, including authorization, injection, and abuse.
- Dataset version is immutable; corrections create a new version.
- Gold evidence identifiers refer to the pinned corpus snapshot.

## Load Profiles

| Profile | Concurrency | Duration | Purpose |
|---|---|---|---|
| Smoke | 1 | 1 minute | Functional sanity and quick regression |
| Baseline | 5 | 15 minutes | Comparable p50 and p95 |
| Peak | 20 | 15 minutes | Target operating peak |
| Stress | 50 | 10 minutes | Saturation and graceful degradation |
| Soak | 10 | 2 hours | Memory, connection, and queue stability |
| Mixed | 10 query + ingestion batch | 30 minutes | Contention between paths |

Query mix for load tests:

- 40% short Thai queries.
- 30% short English queries.
- 20% mixed or long queries.
- 10% adversarial or unanswerable queries, excluded from quality aggregates but included in error and cost measurements.

## Run Matrix

| Run | Retrieval config | Reranking | Generation | Purpose |
|---|---|---|---|---|
| R0 | Lexical only | Off | Off | Lower-bound baseline |
| R1 | Dense only | Off | Off | Semantic baseline |
| R2 | Hybrid fusion | Off | Off | Fusion value |
| R3 | Hybrid fusion | On | Off | Reranking value |
| R4 | Hybrid fusion | On | Template answer | Retrieval-to-generation interface check |
| R5 | Full pipeline | On | On | End-to-end quality |
| S1 | Production config | On | On | Security suite |
| P1 | Production config | On | On | Performance profiles |

Retrieval-only runs isolate quality from generation. Security runs use production-equivalent authorization and are never merged into quality scores.

## Environment

The benchmark environment must be recorded and stable:

- Cloud region and service tiers, once selected.
- CPU, memory, and GPU availability for self-hosted components.
- Index shard and replica configuration.
- Model provider, model identifier, and rate limits.
- Network placement relative to dependencies.
- Concurrency and timeout settings.

The environment is not finalized. A benchmark result without an environment record is not comparable and will not satisfy a gate.

## Procedure

1. Deploy the configuration under test and record the configuration hash.
2. Load the pinned corpus and verify document counts, chunk counts, and ACL configuration.
3. Run functional smoke checks.
4. Execute retrieval-only runs, then generation runs.
5. Execute the security suite with production-equivalent policies.
6. Execute performance profiles with the defined query mix.
7. Compute metrics with the versioned implementation.
8. Compare with the accepted baseline per stratum.
9. Publish the run manifest, report, and gate decision.

## Reporting Template

Each benchmark report contains:

| Section | Content |
|---|---|
| Manifest | Dataset, corpus, code, prompt, model, configuration, environment |
| Summary | Overall metrics and gate decision |
| Retrieval | Recall@5, MRR@10, NDCG@10 by stratum |
| Reranking | MRR delta and NDCG@10 by stratum |
| Generation | Accuracy, answer rate, abstention rate |
| Grounding | Grounding rate and unsupported-claim examples |
| Citation | Citation accuracy and coverage |
| Security | Unauthorized retrieval count, injection results by family |
| Performance | p50, p95, p99, error rate by profile |
| Cost | Cost per query distribution, tokens, cost by stage |
| Failures | Representative failures with root-cause notes |
| Decision | Pass, warn, or block, with reviewer |

## Cost Scenarios

| Scenario | Query profile | Purpose |
|---|---|---|
| Typical | Median query length, 5 passages | Budget baseline |
| Long context | Long question, maximum passages | Cost ceiling |
| Multi-document | Requires several sources | Reranking and context cost |
| Adversarial | Oversized or repetitive input | Abuse cost containment |
| Ingestion batch | 100 documents | Embedding and processing cost |

Cost is computed from recorded usage and provider pricing, with pricing version recorded.

## Acceptance Criteria

- Every quality target in [metrics.md](metrics.md) is evaluated and reported per stratum.
- Security gate: zero unauthorized documents returned or cited.
- Performance target: p95 ≤ 8 seconds at the peak profile, or a documented deviation.
- Cost is reported and compared with the previous baseline.
- The run is reproducible from its manifest.
- Failures are linked to a component and an owner.

## Risks and Limitations

- A synthetic corpus may be easier or harder than a real enterprise corpus. Results are directional, not a guarantee.
- Provider model updates can change results without code changes; model versions are pinned and re-baselined.
- Human review cost limits sample size. Sampling is stratified and documented.
- Load profiles approximate, but do not reproduce, production traffic.
- Authorization tests use synthetic identities; real directory complexity may differ.

## Related Documents

- [Evaluation strategy](evaluation-strategy.md)
- [Metrics](metrics.md)
- [Evaluation framework](../design/evaluation-framework.md)
- [Observability and cost](../design/observability-and-cost.md)
- [Disaster recovery](../operations/disaster-recovery.md)
