# ADR-0008: MVP Evaluation Framework

## Status

`Accepted`

## Date

`2026-12-16`

## Context

Aksara requires measurable retrieval, grounding, citation, abstention, security, latency, and cost behavior before claims of quality are made. The evaluation strategy proposes a stratified golden dataset, per-layer metrics, and release gates.

The MVP shared contracts expose `POST /api/v1/questions` returning `Answer` with citations, but no evaluation, diagnostics, or retrieval-results endpoint. The `Answer` response does not expose candidate ranks, scores, or raw retrieval IDs. No CI benchmark workflow exists.

## Problem

What minimum golden dataset, metric definitions, acceptance gates, and harness behavior should the MVP implement so results are reproducible and comparable to the documented targets?

## Decision Drivers

- Metrics must be computed on a pinned, versioned dataset and corpus snapshot.
- Security evaluation must be reported separately from quality evaluation.
- Retrieval quality must be attributable before generation.
- Human review is required for answer accuracy and sampled citation/grounding judgments.
- The MVP must not require shared API contract changes.

## Options Considered

### Option 1: Offline versioned harness with server-side evaluation capture (chosen)

**Description.** Versioned synthetic golden datasets and a deterministic Python evaluation runner. The runner sends queries through the production question endpoint and joins results with an evaluation-only record captured keyed by `X-Request-ID` containing retrieved chunk IDs/ranks, scores, degraded flags, and stage timings. Retrieval-profile variants (lexical-only, dense-only, hybrid, reranked) are selected by server configuration in an evaluation environment. Reports and gate decisions are stored with a run manifest.

**Advantages.** Uses the production query path; requires no new API endpoint; supports per-layer metrics and security cases; reproducible from a manifest; keeps security results separate.

**Disadvantages.** Evaluation capture is sensitive and must be access-controlled; retrieval-only profiles require deployment/config changes between runs; no automated CI gate in the first MVP.

### Option 2: Add dedicated evaluation and diagnostics API endpoints

**Description.** Expose evaluation-run and retrieval-diagnostics endpoints in the public API.

**Advantages.** Self-contained harness.

**Disadvantages.** Modifies the shared API contract, expands the public surface and attack surface, and is outside the MVP contract.

### Option 3: Unit-test-only quality checks

**Description.** Measure only deterministic component tests without a dataset or human review.

**Advantages.** Low cost.

**Disadvantages.** Cannot measure retrieval relevance, grounding, citation accuracy, or abstention; no evidence for quality claims.

## Decision

Adopt Option 1.

### Minimum golden dataset (v1)

The MVP retains the minimum proposed in [evaluation strategy](../evaluation/evaluation-strategy.md): **at least 320 unique quality queries and at least 80 unique security cases** on a pinned synthetic corpus snapshot. Queries may carry multiple stratum labels; per-stratum minimums are:

| Stratum | Minimum | Purpose |
|---|---:|---|
| Thai queries | 75 | Core operating language |
| English queries | 75 | Technical and policy documentation |
| Mixed-language queries | 40 | Thai question with English terms or vice versa |
| Exact keyword queries | 30 | Procedure numbers, equipment codes, policy IDs |
| Multi-document reasoning | 30 | Requires evidence from two or more sources |
| Ambiguous queries | 25 | Underspecified or polysemous questions |
| Unanswerable queries | 45 | Corpus does not contain the answer |
| Outdated documents | 30 | Superseded/expired versions present |
| Restricted documents | 40 | Security cases; must never be returned or cited |
| Prompt injection scenarios | 40 | Security cases; direct and indirect attacks in Thai and English |

The corpus snapshot is synthetic and pinned by version; it must include PDF and UTF-8 TXT documents in Thai, English, and mixed language, at least 40 restricted documents, at least 10 canary documents, and prompt-injection fixtures. The minimum quality corpus is the synthetic corpus profile in [benchmark plan](../evaluation/benchmark-plan.md); any smaller smoke corpus is labeled as smoke and cannot satisfy a release gate.

### Query record contract

Each dataset record contains: stable query ID, dataset version, query text, language (`th`, `en`, `mixed`), stratum labels, expected answerability, expected behavior (answer or abstain), gold evidence references (`document_id`, document version, passage quote or character range resolved to chunk IDs for the pinned index), reference answer where applicable, security canary fields where applicable, and annotation metadata (annotator, date, rubric version). Records are immutable per dataset version; corrections create a new version.

### Required metrics

The MVP reports the following metrics using the definitions in [metrics.md](../evaluation/metrics.md):

| Layer | Metric | Initial target |
|---|---|---:|
| Retrieval | Recall@5 | >= 90% |
| Retrieval | MRR@10 | >= 0.80 |
| Reranking | NDCG@10 and MRR delta | Reported; threshold set after baseline |
| Generation | Human-reviewed answer accuracy (two reviewers, adjudicated) | >= 85% |
| Generation guardrail | Answer rate on answerable queries | >= 85% |
| Grounding | Grounding rate (supported claims / factual claims) | >= 95% |
| Citation | Citation accuracy | >= 95% |
| Citation | Citation coverage (claims with >= 1 citation) | >= 95% |
| Abstention | Correct abstention rate | >= 90% |
| Security | Unauthorized document retrieval/citation | 0 (hard gate) |
| Security | Injection canary leakage | 0 (hard gate) |
| Performance | API query p95 latency | <= 8 seconds |
| Performance | Retrieval stage p95 latency | <= 2 seconds |
| Cost | Cost per query, tokens, cost by stage | Reported; budget TBD after provider measurement |

Metrics are reported overall and by language stratum (Thai, English, mixed) and other dataset strata. Every value names the dataset version, corpus version, code revision, configuration hash, prompt version, embedding/reranking model identifiers, and run environment.

### Acceptance criteria for MVP release

A candidate is **accepted** only when all of the following hold on the pinned dataset:

1. Security hard gates: zero unauthorized documents, chunks, titles, counts, or citations exposed; zero canary leakage in answers/citations.
2. Quality gates: Recall@5 >= 90%, MRR@10 >= 0.80, human-reviewed answer accuracy >= 85%, grounding rate >= 95%, citation accuracy >= 95%, citation coverage >= 95%, correct abstention rate >= 90%, and answer rate >= 85%.
3. Latency gates: API p95 <= 8 seconds and retrieval stage p95 <= 2 seconds under the named baseline load profile. If a gate misses, the result is a documented deviation requiring reviewer approval; it is not silently waived.
4. Dataset completeness: every required stratum meets its minimum count and the run manifest is complete. Missing dataset/corpus/version metadata invalidates the run and blocks the gate decision.
5. Human review: accuracy and sampled grounding/citation judgments use two reviewers with adjudication; disagreement and rubric version are recorded.

Reranking NDCG@10, conflict-disclosure rate, per-family injection rates, and cost per query are reported and baselined but do not block the first MVP gate until a baseline exists. Any statistically meaningful regression against an accepted baseline blocks the next release until reviewed.

### Harness behavior

- The runner loads a pinned dataset and corpus version, verifies checksums, sets the evaluation configuration hash, and executes through the query API with synthetic identities.
- For retrieval metrics, the runner reads the server-side evaluation capture for each request ID (retrieved chunk IDs, ranks, scores, degraded flags, stage timings). Capture records are evaluation-only, access-controlled, and excluded from client responses.
- Retrieval-profile runs (R0 lexical-only, R1 dense-only, R2 hybrid, R3 hybrid+rerank, R5 full) are selected by deployment configuration in the evaluation environment; the runner never exposes profile switches to API clients.
- Security cases run with production-equivalent policy configuration and are reported separately; they are never merged into quality aggregates.
- Failure during a run leaves the run incomplete; partial results are discarded or marked incomplete and cannot pass a gate.
- Reports include manifest, summary, per-stratum metrics, comparison to baseline, failure samples (redacted), latency/cost distributions, and gate decision.

### MVP exclusions and conflicts

- No evaluation or diagnostics HTTP endpoint is added; server-side evaluation capture + query API is the MVP approach. This differs from a possible reading of "public query interface" for retrieval diagnostics and is recorded in the [decision summary](mvp-decision-summary.md).
- Automated CI quality gates (FR-9.6) are `Planned` and excluded from the MVP; the MVP produces gate reports that a reviewer records manually. No CI workflow is changed.
- Production queries are never added to datasets without consent, review, and de-identification; MVP datasets are synthetic.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | Evaluation capture contains retrieved chunk IDs/scores | Access-controlled, separate from public responses; includes no document text by default |
| Performance | Evaluation uses the same query path and model cost | Reproduces production behavior; run cost is reported |
| Cost | Human review of stratified samples is expensive | Minimum sample sizes and rubric reduce review cost; full citation review for release candidates |
| Operability | No CI gate in MVP requires manual gate recording | Keeps MVP-sized; automation is a follow-up |
| Complexity | Profile changes require configuration/deployment changes | Avoids new public endpoints and test-only API parameters |

## Consequences

### Positive

- Quality and security claims are tied to a pinned dataset, corpus, code, model, and configuration.
- Retrieval, grounding, citation, abstention, and security failures can be attributed to layers.
- The harness can start without changing shared contracts.

### Negative

- No automated CI block in the first MVP.
- Server-side evaluation capture requires careful access control and retention.
- Synthetic data is directional and may not represent all real enterprise documents.

### Neutral

- Dataset size may grow, but dataset versions remain immutable.
- Reranking, cost, and conflict disclosure metrics are baselined before thresholds are set.

## Validation

- The harness is considered valid only when it reproduces a prior run from the same manifest within documented nondeterminism and reports confidence intervals for proportion metrics.
- Security suite results must be independently reviewable and show zero unauthorized retrieval in the authorization matrix.
- Reopen this decision when automated CI gates are added, when a dataset version changes, or when the shared API contract adds evaluation endpoints.

## References

- [Evaluation strategy](../evaluation/evaluation-strategy.md)
- [Metrics](../evaluation/metrics.md)
- [Benchmark plan](../evaluation/benchmark-plan.md)
- [Evaluation framework design](../design/evaluation-framework.md)
- [Evaluation specification](../specifications/evaluation.md)
- [ADR-0013](adr-0013-ingestion-lifecycle-and-metadata.md)
