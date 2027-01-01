# Architecture Documentation

## Purpose

This section describes the intended structure of Aksara: its boundaries, external actors, components, data flows, and security architecture. It describes the conceptual architecture and keeps vendor-specific commitments in [ADR-0011](../decisions/adr-0011-azure-technology-stack.md). Component boundaries remain provider-neutral.

## Scope

The architecture covers:

- The asynchronous document ingestion path.
- The synchronous query and answering path.
- Shared identity, authorization, metadata, and audit services.
- Evaluation and observability as first-class platform capabilities.

It does not cover implementation details, deployment topology, or infrastructure configuration. Those follow from accepted ADRs; the platform stack is recorded in ADR-0011 and the infrastructure baseline in [infra/README.md](../../infra/README.md).

**MVP alignment.** The architecture documents describe the broader target platform. The MVP scope is narrowed by [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md), [ADR-0013](../decisions/adr-0013-ingestion-lifecycle-and-metadata.md), and the [MVP specifications](../specifications/README.md); where a document in this section describes excluded features (for example DOCX/HTML/Markdown, malware scanning, update/delete APIs, per-document ACLs, site scope, or multi-tenancy), the shared contracts and MVP specifications take precedence. See [Implementation readiness](../development/implementation-readiness.md).

## Documents

| Document | Purpose |
|---|---|
| [System overview](system-overview.md) | Boundaries, actors, responsibilities, and the high-level view |
| [Components](components.md) | Responsibility, interfaces, and failure behavior of each major component |
| [Data flow](data-flow.md) | Ingestion, query, authorization, evaluation, and deletion flows |
| [Security architecture](security-architecture.md) | Authentication, authorization, isolation, protection, and auditability |
| [Diagram conventions](diagrams/README.md) | How diagrams are written and maintained |

## Architecture Principles

1. **Separation of concerns.** Ingestion, retrieval, generation, authorization, and evaluation have distinct responsibilities and contracts.
2. **Modular architecture.** Components communicate through explicit interfaces so that a backend, model, or provider can be replaced without redesigning the system.
3. **Stateless query API where practical.** Request state lives in the request, the identity token, and durable stores, allowing horizontal scaling.
4. **Asynchronous ingestion.** Document processing is queued, retryable, and idempotent; query latency is never coupled to ingestion work.
5. **Explicit authorization boundaries.** Every access to documents or derived content passes through a policy enforcement point.
6. **Retrieval before generation.** The generation stage receives only evidence that has passed authorization and relevance checks.
7. **Grounded responses with verifiable citations.** Answers are limited to retrieved evidence, and citations are validated before the response is released.
8. **Measurable quality.** Retrieval, grounding, citation, security, latency, and cost are evaluated against versioned datasets and targets.
9. **Observable operations.** Every request is traceable across stages, and cost is attributable to a query and a component.
10. **Secure by default.** Deny-by-default policies, encrypted transport, least-privilege identities, and no secrets in source control.

## Architectural Style

Aksara is organized as a modular service architecture rather than a single application:

- A **query API** coordinates synchronous retrieval and generation.
- **Ingestion workers** process documents asynchronously from a queue.
- A **metadata and ACL store** is the system of record for document identity and permissions.
- A **search and vector index** serves candidate retrieval and is treated as a derived, rebuildable store.
- An **evaluation harness** exercises the same interfaces as production clients.

This style supports independent scaling of ingestion and query traffic, isolates failure domains, and allows technology choices to differ per component. It also introduces distributed-systems obligations: idempotency, eventual consistency, retry policy, and observable message flow. Those obligations are documented in the design and operations sections.

## Quality Attributes

| Attribute | Architectural response |
|---|---|
| Security | Policy enforcement at retrieval and citation, document-level authorization (single-tenant MVP), audit trail, secret isolation |
| Reliability | Asynchronous ingestion with retries and dead-letter handling; graceful degradation when the generation provider fails |
| Scalability | Stateless query tier; independently scaled ingestion workers; index partitioning strategy to be decided |
| Performance | Parallel lexical and dense retrieval; bounded candidate sets; reranking within a latency budget |
| Maintainability | Explicit component contracts; ADR-backed decisions; provider abstractions at model boundaries |
| Testability | Deterministic evaluation harness; fixtures for bilingual documents and adversarial queries |
| Cost efficiency | Token and reranking budgets; caching where semantically safe; per-stage cost metrics |
| Data consistency | Versioned documents; index rebuild from source; deletion propagated through a durable workflow |

## Status

The architecture documentation is `Implemented` as a baseline, and the MVP implements a subset of these components in production modules: FastAPI routes and fail-closed JWT/JWKS authentication, the ingestion core (intake, parsing adapters, Thai-aware chunking, embedding batching, lifecycle pipeline), PostgreSQL adapters and migrations, retrieval orchestration and the Azure AI Search adapter, grounded `RagService` with citation validation and abstention, the offline evaluation harness, observability, the mock-provider benchmark, and local container/CI configuration. These are verified with deterministic provider doubles and a disposable PostgreSQL database, not live Azure services.

Still `Planned`: the HTTP upload route (`POST /api/v1/documents`), the production composition root wiring providers into `create_app()`, the ingestion worker/queue, source blob storage, idempotency store, lifecycle sweeps, fail-closed audit sink, production evaluation capture, and deployed infrastructure. See [Known limitations](../development/mvp-limitations.md) and the [MVP acceptance report](../release/mvp-acceptance-report.md).
