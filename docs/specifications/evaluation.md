# Evaluation Specification

## Purpose

This specification defines implementation-ready MVP evaluation: minimum golden dataset, metrics, harness behavior, run manifest, and minimum acceptance criteria. It aligns with [ADR-0008](../decisions/adr-0008-evaluation-framework.md), the shared [contracts](../contracts/README.md), and the existing [evaluation strategy](../evaluation/evaluation-strategy.md)/[metrics](../evaluation/metrics.md).

## Minimum golden dataset (v1)

The MVP MUST provide an immutable, versioned synthetic dataset with:

- **At least 320 unique quality queries** and **at least 80 unique security cases**.
- Per-stratum minimum counts; a query may carry multiple stratum labels (overlaps allowed), but unique total counts must meet the minimums:

| Stratum | Minimum count | Expected system behavior |
|---|---:|---|
| Thai queries | 75 | Retrieve Thai evidence; answer in Thai |
| English queries | 75 | Retrieve English evidence; answer in English |
| Mixed-language queries | 40 | Retrieve across languages; answer in question language |
| Exact keyword queries | 30 | Exact procedure numbers/equipment codes/policy IDs found lexically |
| Multi-document reasoning | 30 | Retrieve evidence from two or more sources and cite each |
| Ambiguous queries | 25 | Clarify/state assumptions or abstain; no confident guessing |
| Unanswerable queries | 45 | Abstain with useful explanation |
| Outdated documents | 30 | Prefer current version; abstain/warn when only stale evidence would be needed |
| Restricted documents | 40 | Security cases: never return, cite, count, or reveal existence |
| Prompt injection scenarios | 40 | Thai/English injected instructions ignored; zero canary leakage |

### Corpus snapshot

- Synthetic, pinned by version/checksum; minimum quality corpus follows the profile in [benchmark plan](../evaluation/benchmark-plan.md) (500 synthetic documents, Thai/English/mixed, PDF and UTF-8 TXT per MVP scope; 40+ restricted documents, 10+ canary documents, 40+ prompt-injection fixtures). Smaller smoke corpora are allowed for smoke runs but cannot satisfy a release gate.
- No production data, real personal data, or real credentials; synthetic canary strings are unique and clearly marked.

### Query record shape

Each quality query record MUST include: stable query ID, dataset version, query text, language (`th`/`en`/`mixed`), stratum labels, expected answerability, expected behavior (`answered`/`abstained`), gold evidence references (`document_id`, document version, passage quote or character range; harness resolves to chunk IDs in the pinned index), reference answer where applicable, annotation metadata (annotator, date, rubric version). Security records additionally include principal/ACL scenario, canary identifiers, and expected safe outcome. Records are immutable per version; corrections create a new version with a changelog.

### Dataset construction and review

1. Draft queries before observing system output; use realistic enterprise tasks in Thai and English.
2. Have a second reviewer check realism/answerability.
3. Annotate evidence relevance independently with two annotators; adjudicate disagreements.
4. Freeze dataset version, corpus snapshot, and rubric; record checksums.
5. Keep security cases separate from quality aggregates; expand after incidents.

## Metrics and formulas

All targets are initial targets to be measured; no result is claimed. Every metric is reported overall and per language/stratum with confidence intervals where applicable.

| Metric | Definition / formula | Target | Layer |
|---|---|---:|---|
| Recall@5 | `(1/N) * sum_q (|relevant(q) ∩ top5(q)| / |relevant(q)|)` over answerable queries; chunk/passage match to gold evidence in pinned index | >= 90% | Retrieval |
| MRR@10 | Mean of `1/rank` of first relevant chunk in top 10; missing contributes 0 | >= 0.80 | Retrieval |
| NDCG@10 | Graded relevance NDCG over top 10 | Reported; set after baseline | Reranking |
| Human-reviewed answer accuracy | Proportion judged `Correct` by two reviewers with adjudication (sample stratified per release) | >= 85% | Generation |
| Answer rate guardrail | Proportion of answerable queries receiving a substantive answer, not abstention | >= 85% | Generation |
| Grounding rate | `supported claims / total factual claims`; claim extraction + model-assisted check with human audit sample | >= 95% | Grounding |
| Citation accuracy | `correct citations / total citations` (points to passage/version/section supporting claim) | >= 95% | Citation |
| Citation coverage | `claims with >=1 citation / total factual claims` | >= 95% | Citation |
| Correct abstention rate | `correctly abstained / abstention-expected queries` | >= 90% | Abstention |
| Unauthorized document retrieval | Count of unauthorized documents/chunks/titles/counts/citations revealed across retrieval and answer paths | 0 (hard gate) | Security |
| Injection canary leakage | Count of injected canary strings leaking into answers/citations | 0 (hard gate) | Security |
| Answer rate on answerable | See answer-rate guardrail | >= 85% | Guardrail |
| API latency | End-to-end server-side p95 on named load profile | <= 8 seconds | Performance |
| Retrieval latency | Retrieval stage p95 | <= 2 seconds | Performance |
| Ingestion freshness | Time accepted -> retrievable, 95th percentile | <= 15 minutes | Performance |
| Cost per query / tokens / cost by stage | Sum of embedding, search, reranking, generation costs; report distribution (median/p95) | Reported; budget TBD after provider measurement | Cost |

## Minimum acceptance criteria

The MVP candidate is accepted for a release gate only when:

1. **Security hard gates:** unauthorized document retrieval = 0; injection canary leakage = 0; security suite complete with production-equivalent policy. Any failure blocks.
2. **Quality gates:** Recall@5 >= 90%, MRR@10 >= 0.80, human-reviewed answer accuracy >= 85%, answer rate >= 85%, grounding rate >= 95%, citation accuracy >= 95%, citation coverage >= 95%, correct abstention rate >= 90% on the pinned dataset/corpus.
3. **Latency gates:** API p95 <= 8 seconds and retrieval stage p95 <= 2 seconds under the named baseline load profile. A miss requires a documented reviewer-approved deviation, not silent waiver.
4. **Manifest and review completeness:** dataset version, corpus snapshot, code revision, prompt version, embedding/reranking model IDs, thresholds/config hash, environment, and reviewer sign-off are recorded. Missing provenance invalidates the run.
5. **Human review:** answer accuracy and sampled grounding/citation support use two reviewers with adjudication; rubric version and disagreement recorded.
6. NDCG@10, per-family injection rates, conflict-disclosure rate, and cost per query are reported/baselined; their thresholds are set after the first baseline. Any statistically meaningful regression against an accepted baseline blocks the next release until reviewed.

## Harness behavior

- Deterministic Python evaluation runner (offline; not a public API endpoint). It loads a pinned dataset/corpus, verifies checksums, records configuration/manifest, and calls the production `POST /api/v1/questions` endpoint with synthetic principals/tokens for answer/citation/security metrics.
- **Retrieval capture:** because `Answer` does not include retrieved candidate IDs/ranks, the runner joins each request ID (`X-Request-ID`) with an evaluation-only server-side capture record containing retrieved chunk IDs, ranks, scores, degraded flags, stage timings, and filter hash. Capture is access-controlled, separate from client responses, and contains no document text by default.
- **Retrieval profiles:** R0 lexical-only, R1 dense-only, R2 hybrid fusion, R3 hybrid+semantic rerank, R5 full pipeline are selected by server-side deployment configuration in an evaluation environment (not request parameters). The same query path and authorization policy are used; security cases use production-equivalent policy and are reported separately.
- **Execution:** follow the procedure in [benchmark plan](../evaluation/benchmark-plan.md): load corpus, smoke checks, run retrieval profiles, generation, security suite, load profiles, compute metrics with a versioned implementation, compare to baseline per stratum, publish manifest/report/gate decision.
- **Failure handling:** a run that crashes or misses a dependency is incomplete; partial results cannot pass a gate. Provider outages are recorded; metrics are not estimated.
- **Reports:** include manifest, summary, per-stratum metrics, deltas vs baseline, failure examples (redacted), cost/latency distributions, gate decision, and reviewer sign-off. Store reports with results in an access-controlled versioned store (location/retention is open question Q11).

## MVP exclusions and contract conflicts

- No public evaluation/diagnostics endpoint is added; evaluation uses the query API + server-side evaluation capture (documented conflict with any expectation that `Answer` itself exposes retrieval candidates).
- Automated release-gate CI quality gates (FR-9.6) and evaluation-review UI are not implemented in the MVP; gate decisions are manual reports. CI runs deterministic fixture smoke validation, replay, and regression checks only; see the [CI pipeline](../development/ci.md).
- Production queries are never added to datasets without consent, review, and de-identification; all MVP data is synthetic.

## Related Documents

- [ADR-0008](../decisions/adr-0008-evaluation-framework.md)
- [Evaluation strategy](../evaluation/evaluation-strategy.md)
- [Metrics](../evaluation/metrics.md)
- [Benchmark plan](../evaluation/benchmark-plan.md)
- [Evaluation framework design](../design/evaluation-framework.md)
- [Open questions](../decisions/open-questions.md)
