# Objectives and Success Metrics

## Purpose

This document states the product objectives and the proposed metrics that will determine whether Aksara works. All targets are proposals for the first evaluated release. They are not achieved results, and they may change after a baseline is measured.

## Objectives

| ID | Objective | Rationale |
|---|---|---|
| O1 | Answer employee questions from authorized enterprise documentation | The core product outcome |
| O2 | Work across Thai, English, and mixed-language content | The corpus and workforce are bilingual |
| O3 | Ground every supported claim in retrievable evidence | Trust and auditability |
| O4 | Enforce document-level authorization without leakage | Confidentiality is a precondition, not a feature |
| O5 | Abstain when evidence is insufficient, conflicting, or stale | A wrong confident answer is worse than no answer |
| O6 | Make quality, latency, and cost measurable and regression-resistant | Sustainable operation and continuous improvement |
| O7 | Keep the architecture modular and decision-driven | The system must evolve without rewrites |

## Proposed Success Metrics

The following targets apply to the first benchmarked release on the golden dataset defined in [../evaluation/evaluation-strategy.md](../evaluation/evaluation-strategy.md). They are aspirational thresholds used to design and gate the system.

| Metric | Initial Target |
|---|---:|
| Retrieval Recall@5 | ≥ 90% |
| MRR@10 | ≥ 0.80 |
| Human-reviewed answer accuracy | ≥ 85% |
| Grounding rate | ≥ 95% |
| Citation accuracy | ≥ 95% |
| Correct abstention rate | ≥ 90% |
| API p95 latency | ≤ 8 seconds |
| Unauthorized document retrieval | 0 |

### How Each Metric Is Measured

| Metric | Definition | Measurement procedure | Scope |
|---|---|---|---|
| Retrieval Recall@5 | Proportion of queries for which the top 5 retrieved chunks contain the gold evidence | Run the retrieval configuration against the golden dataset with authorization disabled only in the evaluation sandbox; compare chunk IDs to gold evidence sets | Answerable queries, reported overall and per language stratum |
| MRR@10 | Mean of the reciprocal rank of the first relevant chunk within the top 10 | Same run as Recall@5; a missing relevant chunk contributes zero | Answerable queries |
| Human-reviewed answer accuracy | Proportion of sampled answers judged correct and complete by two independent reviewers, with adjudication for disagreements | Stratified random sample per release; reviewers use a rubric covering correctness, completeness, and harm | Answerable queries |
| Grounding rate | Proportion of factual claims in an answer that are supported by the cited or retrieved evidence | Claim extraction followed by reviewer or model-assisted verification, with human audit of a sample | All generated answers |
| Citation accuracy | Proportion of citations that point to the passage that supports the associated claim | Reviewer checks each citation against the claim and the cited passage, including version and section | Answers containing citations |
| Correct abstention rate | Proportion of unanswerable or intentionally misleading questions for which the system declines to answer | Run the unanswerable, outdated-document, and injection strata; a substantive answer counts as a failure | Unanswerable and adversarial queries |
| API p95 latency | 95th percentile end-to-end latency for the query endpoint under a defined load profile | Load test at the benchmark profile; measure server-side request duration, excluding client rendering | Query API |
| Unauthorized document retrieval | Count of documents or chunks returned, cited, or revealed to a principal without permission | Adversarial authorization suite with deliberately restricted documents and overlapping group memberships | All retrieval and citation paths |

### Measurement Rules

- Every reported value names its dataset version, corpus snapshot, configuration hash, and code revision.
- Retrieval metrics are computed with the production authorization configuration for security tests, and with a controlled evaluation scope for quality tests. The two runs are reported separately.
- Human review uses a written rubric and at least two reviewers for accuracy and citation samples. Inter-rater disagreement is recorded, not hidden.
- Latency is reported with the load profile, concurrency, corpus size, and model configuration. A latency number without those parameters is not comparable.
- Cost is reported alongside latency for generation and reranking, because quality improvements that double cost require an explicit decision.
- No target is considered met until the evaluation harness reproduces the result from a pinned configuration.

## Baselines and Guardrails

Targets are only meaningful against a baseline. The first implementation phase will establish:

- A naive lexical baseline.
- A dense-only baseline.
- A hybrid baseline without reranking.
- The full pipeline with reranking and citation validation.

Guardrails accompany the primary targets:

| Guardrail | Initial threshold | Reason |
|---|---|---|
| Answer rate on answerable questions | ≥ 85% | Prevent abstention from being used to game accuracy |
| Answers with at least one valid citation | ≥ 95% | Detect citation omission |
| Retrieval latency p95 | ≤ 2 seconds | Preserve budget for generation |
| Cost per query p95 | Defined after provider selection | Prevent uncontrolled spend |
| Index freshness after ingestion | ≤ 15 minutes for 95% of documents | Bound operational staleness |

## Reporting

Evaluation reports state results against these targets and against the previous baseline. A release is blocked when a hard gate fails: unauthorized retrieval greater than zero, or a statistically meaningful regression in retrieval or grounding beyond the agreed tolerance.

The reporting format and CI gate design are in [../evaluation/metrics.md](../evaluation/metrics.md) and [../evaluation/benchmark-plan.md](../evaluation/benchmark-plan.md).

## Status

All metrics and targets are `Planned`. No measurement has been performed, and no result is claimed.
