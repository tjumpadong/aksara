# MVP Implementation Specifications

## Purpose

This directory contains implementation-ready specifications for the Aksara MVP. They define exact MVP behavior for independent implementation workstreams and are aligned with the shared contracts in [`docs/contracts`](../contracts/README.md) and the accepted decisions in [`docs/decisions`](../decisions/README.md).

These specifications are `Implemented` as documentation. The MVP runtime implements the ingestion core, retrieval, RAG orchestration, authentication/authorization, PostgreSQL persistence, evaluation harness, observability, and container/CI baseline; the HTTP upload route, ingestion worker/queue, production composition root, live Azure verification, and deployment remain `Planned` as recorded in [Known limitations](../development/mvp-limitations.md).

## Documents

| Specification | Scope |
|---|---|
| [MVP scope](mvp-scope.md) | Supported document types, languages, workflows, exclusions, and success outcomes |
| [Ingestion](ingestion.md) | Upload validation, metadata, parsing, chunking, metadata/lifecycle rules, update/deletion behavior, failures/retries |
| [Retrieval](retrieval.md) | Keyword/vector search, fusion, reranking, limits, filtering, authorization filter, degradation |
| [RAG and citations](rag-and-citations.md) | Context assembly, prompt, output format, citation validation, abstention, error behavior |
| [Security](security.md) | Authentication, document access rules, enforcement, secrets, logging/telemetry restrictions, audit |
| [Evaluation](evaluation.md) | Minimum golden dataset, metric definitions, harness behavior, acceptance criteria |
| [Operations and configuration](operations-and-configuration.md) | Async/sync behavior, retries, timeouts, configuration settings, health/readiness, telemetry |

## Normative language

- **MUST** / **MUST NOT** identify required MVP behavior.
- **SHOULD** identifies a recommended default that may be changed by documented configuration.
- **MAY** identifies optional behavior.
- Field names, enum values, endpoints, and schema shapes in [docs/contracts](../contracts/README.md) are authoritative. If a specification conflicts with a contract, the contract wins and the conflict is recorded in the [decision summary](../decisions/mvp-decision-summary.md#contract-conflicts-and-gaps) and [open questions](../decisions/open-questions.md).
- No file in `docs/contracts/`, `src/`, `tests/`, or fixtures is modified by these specifications.

## Configuration and defaults

Values in these specifications are MVP defaults and should be externalized as configuration per [operations and configuration](operations-and-configuration.md). Changing a retrieval, prompt, chunking, tokenizer, or model setting requires recording the change in the run manifest and re-evaluating affected quality gates.

## Related Documents

- [Decisions](../decisions/README.md)
- [MVP decision summary](../decisions/mvp-decision-summary.md)
- [Open questions](../decisions/open-questions.md)
- [Shared contracts](../contracts/README.md)
- [Requirements](../requirements/README.md)
- [Design](../design/README.md)
