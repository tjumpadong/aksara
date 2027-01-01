# Design Documentation

## Purpose

This section explains how the major capabilities of Aksara are intended to work. Each design document follows the same structure: purpose, responsibilities, inputs and outputs, processing stages, design considerations, failure scenarios, security considerations, and future extension points.

The designs are conceptual. They define behavior and constraints without committing to a programming language, framework, vendor, or deployment topology. Several MVP capabilities are implemented in production modules as recorded in the [README](../../README.md) and [Known limitations](../development/mvp-limitations.md); upload/worker/queue, live provider verification, production evaluation capture, and deployment remain `Planned`.

For the MVP, the shared contracts in [`docs/contracts`](../contracts/README.md) and the implementation-ready [MVP specifications](../specifications/README.md) take precedence where a target design describes excluded or deferred behavior (for example DOCX/HTML/Markdown, malware scanning, per-document ACLs, streaming, or runtime semantic entailment). See [Implementation readiness](../development/implementation-readiness.md).

## Documents

| Document | Scope |
|---|---|
| [Ingestion pipeline](ingestion-pipeline.md) | From document submission to retrievable, versioned chunks |
| [Retrieval engine](retrieval-engine.md) | Query analysis, hybrid retrieval, fusion, filtering, and reranking |
| [RAG orchestration](rag-orchestration.md) | Context assembly, grounded generation, abstention, and citation validation |
| [Evaluation framework](evaluation-framework.md) | Datasets, runs, metrics, regression comparison, and gates |
| [Authorization model](authorization-model.md) | Subjects, policy inputs, enforcement points, and audit |
| [Observability and cost](observability-and-cost.md) | Traces, metrics, logs, audit, and cost attribution |

## Shared Design Rules

1. **Explicit contracts.** Every stage names its inputs, outputs, and error types. A stage does not reach into another stage's storage.
2. **Idempotency.** Retried work must not create duplicate documents, chunks, vectors, or audit events.
3. **Fail closed on authorization.** A dependency failure may degrade quality, never widen access.
4. **Derived data is rebuildable.** Source documents and metadata are authoritative; indexes and embeddings are reproducible.
5. **Version everything that changes behavior.** Prompts, pipelines, embedding models, rerankers, and datasets are versioned and recorded in results.
6. **Bound every expensive operation.** Candidate sets, context size, retries, and timeouts have explicit limits.
7. **Measure before optimizing.** Design changes that claim quality improvements must be evaluated against the golden dataset.
8. **No implementation code in design documents.** Interfaces are described, not written.

## Cross-Cutting Concerns

| Concern | Where it is addressed |
|---|---|
| Authorization | [Authorization model](authorization-model.md), [security architecture](../architecture/security-architecture.md) |
| Failure handling | Failure scenarios in each design document, [runbook](../operations/RUNBOOK.md) |
| Quality measurement | [Evaluation framework](evaluation-framework.md), [evaluation strategy](../evaluation/evaluation-strategy.md) |
| Cost | [Observability and cost](observability-and-cost.md), [benchmark plan](../evaluation/benchmark-plan.md) |
| Prompt injection | [RAG orchestration](rag-orchestration.md), [threat model](../security/threat-model.md) |

## Status

Design documents are `Implemented` as documentation. MVP components are implemented in code to the extent recorded in the [README](../../README.md) and [Known limitations](../development/mvp-limitations.md), with remaining target capabilities `Planned`.
