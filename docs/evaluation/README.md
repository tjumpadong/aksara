# Evaluation Documentation

## Purpose

This section defines how Aksara's quality, safety, performance, and cost will be measured. It separates the evaluation layers, specifies the golden dataset, defines each metric, and describes the benchmark that will produce comparable results.

No production evaluation has been run. All targets are proposals. The offline runner, versioned metric implementations, smoke-tier contract and production-path fixture reports, regression comparison with configurable thresholds, retrieval result inspection, and production-question-API integration coverage are `Implemented`; release-gate dataset/corpus runs, production capture, human review, and automated release-gate CI quality gates remain `Planned` (deterministic fixture smoke checks run in CI; see [CI pipeline](../development/ci.md)).

## Documents

| Document | Purpose |
|---|---|
| [Evaluation strategy](evaluation-strategy.md) | Layers, dataset stratification, annotation, and CI gates |
| [Metrics](metrics.md) | Metric definitions, formulas, targets, and measurement rules |
| [Benchmark plan](benchmark-plan.md) | Corpus, load profiles, run matrix, and reporting |
| [MVP methodology](methodology.md) | Implemented smoke dataset, versioned metrics, automated vs human-review boundaries, runner, reports, comparison, inspection, and integration tests |
| [MVP RAG evaluation report](mvp-evaluation-report.md) | Consolidated dataset coverage, metric definitions, fixture smoke results, execution commands, thresholds/regression workflow, and limitations |

## Evaluation Principles

- Retrieval and generation are evaluated separately before they are evaluated together.
- Every result carries full provenance: dataset, corpus, code, prompt, and model versions.
- Security evaluation is not optional and cannot be traded against quality.
- Human judgment is required for answer accuracy and citation support.
- Targets are compared against a baseline, not against zero.
- Evaluation data is synthetic and versioned.
- A failed hard gate blocks release regardless of aggregate scores.

## Status

| Area | Documentation | Implementation |
|---|---|---|
| Evaluation strategy | Implemented | Planned for production benchmark |
| Metric definitions | Implemented | Implemented for prioritized offline metrics (`metrics-v1`); NDCG/latency/cost `Planned` |
| Golden dataset | Implemented | Implemented smoke v1 seed; release-gate dataset/corpus `Planned` |
| Benchmark harness | Implemented | Implemented offline runner/validation/replay, regression comparison, configurable thresholds, and retrieval inspection; production API capture and human review `Planned` |
| CI quality gates | Specification only | Deterministic fixture smoke validation, replay, and baseline regression checks run in CI; configurable thresholds/comparison implemented as offline CLI; production release-gate integration `Planned` (see [CI pipeline](../development/ci.md)) |

## Related Documents

- [Design: evaluation framework](../design/evaluation-framework.md)
- [Requirements: objectives and success metrics](../requirements/objectives-and-success-metrics.md)
- [Security testing](../security/security-testing.md)
- [Observability and cost](../design/observability-and-cost.md)
