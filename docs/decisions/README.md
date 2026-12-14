# Architecture Decisions

## Purpose

This section records architecture decisions that materially affect Aksara's structure, security, cost, or operations. It explains the process, the ADR format, and the decisions that remain open after repository initialization.

No technology decision has been made. The repository deliberately contains a decision backlog rather than premature selections.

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

The following ADRs are reserved. Their numbers are stable; content will be written during Phase 1 research.

| ADR | Decision | Core question | Key criteria | Depends on |
|---|---|---|---|---|
| ADR-0001 | Search backend selection | Which backend serves lexical and vector retrieval at the target corpus size and latency? | Thai lexical quality, hybrid support, filtering, operability, cost | Corpus benchmark |
| ADR-0002 | Embedding model selection | Which embedding model best represents Thai-English content at acceptable cost? | Retrieval quality by language, dimensions, latency, hosting, privacy | ADR-0001 |
| ADR-0003 | Thai-aware chunking strategy | How should Thai procedure documents be segmented and chunked? | Recall, citation precision, table handling, token cost | ADR-0002 |
| ADR-0004 | Hybrid retrieval strategy | How are lexical and dense results combined and filtered? | Recall, determinism, explainability, latency | ADR-0001, ADR-0002 |
| ADR-0005 | Reranking approach | Which reranker and cutoff policy justify their latency and cost? | MRR/NDCG gain, Thai quality, p95 latency, cost | ADR-0004 |
| ADR-0006 | Background processing architecture | Which queue and worker model supports retryable ingestion and evaluation? | Durability, idempotency, operability, cost | ADR-0001 |
| ADR-0007 | Document authorization model | Which policy model and enforcement implementation satisfy document-level access? | Deny-by-default, leakage resistance, audit, complexity | None |
| ADR-0008 | Evaluation framework | Which harness and metric implementation produce reproducible gates? | Reproducibility, provenance, human review, CI integration | ADR-0002 to ADR-0005 |
| ADR-0009 | Observability architecture | Which telemetry backend and instrumentation support traces, metrics, audit, and cost? | Correlation, privacy, cost, OpenTelemetry compatibility | ADR-0001, ADR-0006 |
| ADR-0010 | Deployment architecture | Which cloud, compute, and environment topology meets security, residency, and recovery needs? | Isolation, residency, RTO/RPO, cost, operational burden | ADR-0001, ADR-0006, ADR-0007 |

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
| ADR-0001 | Search backend selection | Proposed | TBD |
| ADR-0002 | Embedding model selection | Proposed | TBD |
| ADR-0003 | Thai-aware chunking strategy | Proposed | TBD |
| ADR-0004 | Hybrid retrieval strategy | Proposed | TBD |
| ADR-0005 | Reranking approach | Proposed | TBD |
| ADR-0006 | Background processing architecture | Proposed | TBD |
| ADR-0007 | Document authorization model | Proposed | TBD |
| ADR-0008 | Evaluation framework | Proposed | TBD |
| ADR-0009 | Observability architecture | Proposed | TBD |
| ADR-0010 | Deployment architecture | Proposed | TBD |

## Related Documents

- [ADR template](adr-template.md)
- [System overview](../architecture/system-overview.md)
- [Technology categories in the README](../../README.md#proposed-technology-categories)
- [Roadmap](../roadmap/README.md)
