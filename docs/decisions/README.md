# Architecture Decisions

## Purpose

This section records architecture decisions that materially affect Aksara's structure, security, cost, or operations. It explains the process, the ADR format, and the accepted decisions for the MVP.

The platform technology stack is recorded in [ADR-0011](adr-0011-azure-technology-stack.md). The MVP decisions are summarized in [MVP Decision Summary](mvp-decision-summary.md); open items are tracked in [Open Questions](open-questions.md) and the implementation-ready behavior is specified in [docs/specifications](../specifications/README.md).

## Decision Process

1. **Propose.** Create an ADR from the [template](adr-template.md) with a clear problem statement and at least two viable options.
2. **Research.** Gather evidence: documentation, prototypes, benchmarks, security review, cost estimates.
3. **Consult.** Review with the owners of affected areas: architecture, security, evaluation, operations.
4. **Decide.** Record the chosen option, trade-offs, and consequences. Mark the ADR `Accepted`.
5. **Implement.** Reference the ADR in the implementing pull request.
6. **Supersede.** When a decision changes, create a new ADR and mark the old one `Superseded` with a link.

### ADR statuses

| Status | Meaning |
|---|---|
| `Proposed` | Under discussion; not binding |
| `Accepted` | Chosen and binding until superseded |
| `Rejected` | Considered and declined; retained for context |
| `Superseded` | Replaced by a newer ADR |
| `Deprecated` | No longer relevant; retained for history |

### When an ADR is required

- Selecting a language, framework, database, search backend, queue, cloud service, or model provider.
- Changing the authorization model or an enforcement point.
- Changing chunking, embedding, fusion, reranking, or prompt strategy in a way that affects quality.
- Introducing multi-tenancy, a new data class, or a new external data flow.
- Changing evaluation gates, targets, or benchmark methodology.
- Changing deployment topology, recovery objectives, or observability architecture.

Documentation-only edits, typo fixes, and reversible implementation details do not require an ADR.

## Proposed Decision Backlog

The following ADRs are reserved. Their numbers are stable. Platform choices are recorded in ADR-0011; decisions that remain open keep their reserved numbers.

| ADR | Decision | Core question | Key criteria | Depends on | Status |
|---|---|---|---|---|---|
| ADR-0001 | Search backend selection | Which backend serves lexical and vector retrieval at the target corpus size and latency? | Thai lexical quality, hybrid support, filtering, operability, cost | Corpus benchmark | Accepted (ADR-0011) |
| ADR-0002 | Embedding model selection | Which embedding model best represents Thai-English content at acceptable cost? | Retrieval quality by language, dimensions, latency, hosting, privacy | ADR-0001 | Accepted at platform level (ADR-0011); model validation open |
| ADR-0003 | Thai-aware chunking strategy | How should Thai procedure documents be segmented and chunked? | Recall, citation precision, table handling, token cost | ADR-0002 | Accepted ([ADR-0003](adr-0003-thai-aware-chunking.md)) |
| ADR-0004 | Hybrid retrieval strategy | How are lexical and dense results combined and filtered? | Recall, determinism, explainability, latency | ADR-0001, ADR-0002 | Accepted ([ADR-0004](adr-0004-hybrid-retrieval.md)) |
| ADR-0005 | Reranking approach | Which reranker and cutoff policy justify their latency and cost? | MRR/NDCG gain, Thai quality, p95 latency, cost | ADR-0004 | Accepted ([ADR-0005](adr-0005-reranking-approach.md)) |
| ADR-0006 | Background processing architecture | Which queue and worker model supports retryable ingestion and evaluation? | Durability, idempotency, operability, cost | ADR-0001 | Accepted (ADR-0011) |
| ADR-0007 | Document authorization model | Which policy model and enforcement implementation satisfy document-level access? | Deny-by-default, leakage resistance, audit, complexity | None | Accepted ([ADR-0007](adr-0007-document-authorization.md)) |
| ADR-0008 | Evaluation framework | Which harness and metric implementation produce reproducible gates? | Reproducibility, provenance, human review, CI integration | ADR-0002 to ADR-0005 | Accepted ([ADR-0008](adr-0008-evaluation-framework.md)) |
| ADR-0009 | Observability architecture | Which telemetry backend and instrumentation support traces, metrics, audit, and cost? | Correlation, privacy, cost, OpenTelemetry compatibility | ADR-0001, ADR-0006 | Accepted (ADR-0011) |
| ADR-0010 | Deployment architecture | Which cloud, compute, and environment topology meets security, residency, and recovery needs? | Isolation, residency, RTO/RPO, cost, operational burden | ADR-0001, ADR-0006, ADR-0007 | Accepted (ADR-0011) |
| ADR-0011 | Azure-centered platform technology stack | Which integrated stack should Aksara implement first? | Thai-English retrieval fit, identity and authorization, operability, cost, delivery path | None | Accepted |
| ADR-0012 | MVP scope and document support | Which formats, languages, workflows, and exclusions define the MVP? | Contract alignment, vertical slice, explicit gaps | ADR-0011 | Accepted ([ADR-0012](adr-0012-mvp-scope-and-document-support.md)) |
| ADR-0013 | Ingestion lifecycle and metadata | How are submissions validated, versioned, processed, retried, and purged? | Idempotency, lineage, failure handling, contract alignment | ADR-0011, ADR-0003 | Accepted ([ADR-0013](adr-0013-ingestion-lifecycle-and-metadata.md)) |
| ADR-0014 | RAG output and citation contract | How are context, prompt, output, citations, and abstention handled? | Grounding, traceability, fail-closed validation | ADR-0004, ADR-0005, ADR-0007 | Accepted ([ADR-0014](adr-0014-rag-output-and-citation-contract.md)) |
| ADR-0015 | MVP security baseline | How are identity, secrets, logs, and audit protected? | Deny-by-default, least privilege, content-free telemetry | ADR-0007, ADR-0011 | Accepted ([ADR-0015](adr-0015-mvp-security-baseline.md)) |

## Research Standards

Every accepted ADR must include:

- The problem and the constraints that make it a decision.
- At least two credible options, including the option of not changing.
- Evidence, not vendor claims alone: prototype results, benchmarks, or documented limits.
- Security and privacy implications.
- Cost and operational implications.
- A validation plan and the conditions that would reopen the decision.

## Decision Log

| ADR | Title | Status | Date |
|---|---|---|---|
| ADR-0001 | Search backend selection | Accepted — see [ADR-0011](adr-0011-azure-technology-stack.md) | 2026-12-14 |
| ADR-0002 | Embedding model selection | Accepted at platform level — see [ADR-0011](adr-0011-azure-technology-stack.md) | 2026-12-14 |
| ADR-0003 | Thai-aware chunking strategy | Accepted ([ADR-0003](adr-0003-thai-aware-chunking.md)) | 2026-12-16 |
| ADR-0004 | Hybrid retrieval strategy | Accepted ([ADR-0004](adr-0004-hybrid-retrieval.md)) | 2026-12-16 |
| ADR-0005 | Reranking approach | Accepted ([ADR-0005](adr-0005-reranking-approach.md)) | 2026-12-16 |
| ADR-0006 | Background processing architecture | Accepted — see [ADR-0011](adr-0011-azure-technology-stack.md) | 2026-12-14 |
| ADR-0007 | Document authorization model | Accepted ([ADR-0007](adr-0007-document-authorization.md)) | 2026-12-16 |
| ADR-0008 | Evaluation framework | Accepted ([ADR-0008](adr-0008-evaluation-framework.md)) | 2026-12-16 |
| ADR-0009 | Observability architecture | Accepted — see [ADR-0011](adr-0011-azure-technology-stack.md) | 2026-12-14 |
| ADR-0010 | Deployment architecture | Accepted — see [ADR-0011](adr-0011-azure-technology-stack.md) | 2026-12-14 |
| ADR-0011 | Azure-centered platform technology stack | Accepted | 2026-12-14 |
| ADR-0012 | MVP scope and document support | Accepted ([ADR-0012](adr-0012-mvp-scope-and-document-support.md)) | 2026-12-16 |
| ADR-0013 | Ingestion lifecycle and metadata | Accepted ([ADR-0013](adr-0013-ingestion-lifecycle-and-metadata.md)) | 2026-12-16 |
| ADR-0014 | RAG output and citation contract | Accepted ([ADR-0014](adr-0014-rag-output-and-citation-contract.md)) | 2026-12-16 |
| ADR-0015 | Security baseline | Accepted ([ADR-0015](adr-0015-mvp-security-baseline.md)) | 2026-12-16 |

## Related Documents

- [MVP decision summary](mvp-decision-summary.md)
- [Open questions](open-questions.md)
- [Implementation specifications](../specifications/README.md)
- [ADR template](adr-template.md)
- [System overview](../architecture/system-overview.md)
- [Technology stack in the README](../../README.md#technology-stack)
- [ADR-0011](adr-0011-azure-technology-stack.md)
- [Roadmap](../roadmap/README.md)
