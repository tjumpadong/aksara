# Aksara Documentation

## Purpose

This directory is the authoritative documentation set for Aksara, an enterprise knowledge intelligence platform for Thai-English document retrieval and grounded answering. It records what the system must do, how it is intended to work, how it is secured, how its quality is measured, and how it will be operated.

The documentation is written to be read by engineers, security reviewers, evaluators, and operations reviewers. It records the accepted platform stack and the decisions that remain open.

## Documentation Status

| Area | Status | Notes |
|---|---|---|
| Repository baseline | Implemented | Structure, policies, and documentation conventions |
| Requirements | Implemented | Problem, objectives, functional and non-functional requirements |
| Architecture and design | Implemented (documentation) | Conceptual architecture and design; runtime components are partially implemented |
| Security documentation | Implemented | Threat model, data protection, security testing, and [MVP security review](security/mvp-security-review.md); target controls outside MVP remain `Planned` |
| Evaluation documentation | Implemented | Strategy, metrics, benchmark plan; offline harness, smoke dataset, comparison/thresholds, and inspection implemented; release-gate dataset/capture/human review `Planned` |
| MVP release acceptance | Implemented | Final acceptance report with test, evaluation, performance, security, and operational evidence, and known limitations; see [MVP acceptance report](release/mvp-acceptance-report.md) |
| Operations documentation | Implemented (baseline) | Runbook, deployment strategy, recovery plans, observability, and performance baseline; no environment is deployed |
| Architecture decisions | Implemented | ADR-0011 platform stack and ADR-0003/0004/0005/0007/0008/0012–0015 MVP decisions accepted; see [MVP decision summary](decisions/mvp-decision-summary.md) |
| MVP implementation specifications | Implemented (documentation) | Implementation-ready behavior aligned to shared contracts; implementation is partial and gaps are tracked in the [MVP gap analysis](development/mvp-gap-analysis.md) |
| MVP implementation readiness | Implemented (historical review) | Pre-implementation review, blockers, and workstream boundaries; see [implementation readiness](development/implementation-readiness.md) |
| Application code and infrastructure | In Progress | Ingestion, retrieval, RAG, PostgreSQL adapters, JWT authentication, evaluation, observability, benchmark harness, container image, CI workflows, and OpenTofu baseline exist; upload route, composition root, worker, capture, live verification, and deployment remain `Planned`/`TBD` |

## Navigation

| Document set | Read this when you need to understand |
|---|---|
| [Architecture](architecture/README.md) | System boundaries, components, request and ingestion flows, security architecture |
| [Contracts](contracts/README.md) | MVP repository layout, shared schemas, API contracts, internal interfaces, and flow diagrams |
| [Requirements](requirements/README.md) | Why the platform exists, what it must do, and how success is measured |
| [Design](design/README.md) | How ingestion, retrieval, RAG, authorization, evaluation, and observability are intended to work |
| [Security](security/README.md) | Threats, data protection, and security verification |
| [Evaluation](evaluation/README.md) | Evaluation layers, metric definitions, and benchmark methodology |
| [Operations](operations/README.md) | Runbook, deployment strategy, disaster recovery, and performance baseline |
| [Development](development/README.md) | Coding standards, Git workflow, local setup, API usage, demo walkthrough, MVP evidence, known limitations, and implementation notes |
| [Release acceptance](release/mvp-acceptance-report.md) | Final MVP acceptance report, evidence, and remaining limitations |
| [Decisions](decisions/README.md) | ADR process, template, accepted MVP decisions, and open questions |
| [Specifications](specifications/README.md) | Implementation-ready MVP specifications for scope, ingestion, retrieval, RAG, security, evaluation, and operations |
| [Roadmap](roadmap/README.md) | Phased delivery plan and exit criteria |

## Documentation Conventions

### Status labels

Every capability, control, or process uses one of the following labels. A label describes the current repository, not an aspiration.

| Label | Meaning |
|---|---|
| `Implemented` | Present and usable in this repository |
| `In Progress` | Actively being produced, not yet complete |
| `Planned` | Designed and accepted as future work, not started |
| `Deprecated` | Retained for reference; superseded |
| `TBD` | Not yet decided; requires research or approval |

Documentation itself can be `Implemented` while the described capability is `Planned`. Read the label's subject carefully.

### Writing rules

- Technical documentation is written in English. Thai examples are included where they clarify bilingual behavior.
- Headings form a meaningful hierarchy; each document begins with a short purpose statement.
- Structured comparisons use tables. Processes and architectures use Mermaid diagrams.
- Relative links connect related documents. Links are checked before a pull request is merged.
- Status labels are used consistently and are never inflated.
- Emojis and marketing language are not used.
- Claims about performance, security, or quality are labeled as targets unless measured evidence is cited.

### Diagram conventions

Mermaid is the source format for diagrams. Conventions for node naming, layout, and accessibility are in [architecture/diagrams/README.md](architecture/diagrams/README.md).

## Ownership and Change Process

- Every change, including documentation, follows [AGENTS.md](../AGENTS.md): work happens on a non-`main` branch, a pull request targets `main`, and human review is mandatory before merge.
- Architecture documents are reviewed by the architecture owner before merge.
- Security documents require review by the security owner.
- Requirement changes that affect targets or scope require an ADR or an explicit decision record.
- Any document describing a capability must state its status. When implementation begins, the status changes in the same pull request that delivers the capability.
- Superseded content is marked `Deprecated` rather than silently deleted when it explains a past decision.

## Related Documents

- [AI agent instructions](../AGENTS.md)
- [Contributing guide](../CONTRIBUTING.md)
- [Security policy](../SECURITY.md)
- [Repository README](../README.md)
