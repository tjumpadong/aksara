# Evaluation Documentation

## Purpose

This section defines how Aksara's quality, safety, performance, and cost will be measured. It separates the evaluation layers, specifies the golden dataset, defines each metric, and describes the benchmark that will produce comparable results.

No evaluation has been run. All targets are proposals.

## Documents

| Document | Purpose |
|---|---|
| [Evaluation strategy](evaluation-strategy.md) | Layers, dataset stratification, annotation, and CI gates |
| [Metrics](metrics.md) | Metric definitions, formulas, targets, and measurement rules |
| [Benchmark plan](benchmark-plan.md) | Corpus, load profiles, run matrix, and reporting |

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
| Evaluation strategy | Implemented | Planned |
| Metric definitions | Implemented | Planned |
| Golden dataset | Specification only | Planned |
| Benchmark harness | Specification only | Planned |
| CI quality gates | Specification only | Planned |

## Related Documents

- [Design: evaluation framework](../design/evaluation-framework.md)
- [Requirements: objectives and success metrics](../requirements/objectives-and-success-metrics.md)
- [Security testing](../security/security-testing.md)
- [Observability and cost](../design/observability-and-cost.md)
