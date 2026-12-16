# Aksara

**Enterprise Knowledge Intelligence Platform**

Aksara is a bilingual Thai-English enterprise knowledge platform featuring intelligent document retrieval, grounded AI responses, document-level security, and continuous evaluation. It is built for enterprises whose operational truth is buried in documents: it ingests internal documentation, retrieves the right passages under document-level access control, and produces grounded answers with verifiable citations.

> **Project status:** documentation baseline plus an application and infrastructure skeleton. The repository contains the architecture, requirements, design, security, evaluation, operations, and governance baseline, a FastAPI service skeleton, a container image, CI workflows, and an OpenTofu infrastructure baseline. Product capabilities are marked `Planned` unless stated otherwise; no environment has been deployed.

---

## Table of Contents

- [Overview](#overview)
- [Problem Statement](#problem-statement)
- [Objectives](#objectives)
- [Key Capabilities](#key-capabilities)
- [High-Level Architecture](#high-level-architecture)
- [Major Subsystems](#major-subsystems)
- [Security Principles](#security-principles)
- [Evaluation Strategy](#evaluation-strategy)
- [Observability Strategy](#observability-strategy)
- [Technology Stack](#technology-stack)
- [Repository Structure](#repository-structure)
- [Roadmap](#roadmap)
- [Current Development Status](#current-development-status)
- [Future Expansion](#future-expansion)
- [Documentation Map](#documentation-map)
- [Disclaimer](#disclaimer)
- [License](#license)

---

## Overview

Enterprise knowledge is rarely missing. It is fragmented across policy documents, operating manuals, safety regulations, and maintenance records; it is written in more than one language; it is revised without clear version history; and it is readable only by the people who are allowed to see it.

Aksara addresses that reality. Employees ask a question in Thai, English, or a mixture of both. The platform resolves the question against an authorized subset of the enterprise corpus, retrieves candidate passages using lexical and semantic search, reranks them, and generates an answer that is limited to the retrieved evidence. Every answer carries citations that a reviewer can open and check. When the evidence is insufficient, the platform is expected to abstain rather than guess.

The initial enterprise context is **Varnethara Group**, a Thai transportation and energy enterprise that operates urban rail stations, intercity terminals, and fuel-handling facilities. Its document estate includes HR policies, employee handbooks, station operation manuals, standard operating procedures, fuel handling and safety regulations, emergency response procedures, and equipment maintenance documentation. This context keeps the requirements concrete without using any real organization's information.

Aksara is engineered as a production system rather than a prototype: explicit component boundaries, measurable retrieval and grounding quality, authorization enforced through the request path, observable operations, and honest status reporting. This repository is the engineering baseline for that system; implementation follows the roadmap.

## Problem Statement

Five failures recur in enterprise knowledge systems, and they compound one another.

1. **Knowledge fragmentation.** Authoritative information lives in unrelated repositories, file shares, and content management systems. Employees do not know which source is current, so they ask colleagues or rely on memory.
2. **Multilingual retrieval difficulty.** Thai text has no consistent word delimiters, mixes Thai and English technical vocabulary, and is poorly served by tokenizers and embeddings tuned for English. A query phrased naturally in Thai may fail against a document that contains the same concept in different wording.
3. **Version inconsistency.** Policies and procedures are revised, superseded, and locally adapted. Without effective-date metadata and version-aware retrieval, the system can confidently cite an obsolete procedure.
4. **Missing answer traceability.** Chat interfaces produce fluent answers that cannot be audited. In a safety or compliance context, an answer without a verifiable source is not usable.
5. **Access control and AI reliability.** Document-level permissions must survive every stage of retrieval and generation, including citations and logs. At the same time, LLM cost, latency, and hallucination risk must be measured rather than assumed.

The full analysis, including the operational scenarios that motivate each requirement, is in [docs/requirements/problem-statement.md](docs/requirements/problem-statement.md).

## Objectives

| ID | Objective | Evidence of success |
|---|---|---|
| O1 | Retrieve authorized, relevant evidence for Thai, English, and mixed-language questions | Retrieval Recall@5 and MRR@10 meet proposed targets on a stratified golden dataset |
| O2 | Produce answers grounded in retrieved evidence, with verifiable citations | Grounding rate and citation accuracy meet proposed targets under human review |
| O3 | Enforce document-level authorization at every stage | Zero unauthorized documents in retrieval results during adversarial testing |
| O4 | Abstain when evidence is insufficient or conflicting | Correct abstention rate meets its proposed target on unanswerable and outdated-document cases |
| O5 | Make quality measurable and regression-resistant | Evaluation harness and CI quality gates specified and reproducible |
| O6 | Operate the platform transparently and economically | Per-stage traces, cost attribution, and service-level indicators defined |
| O7 | Keep the design maintainable and extensible | Modular boundaries, explicit contracts, ADR-driven decisions |

Targets are proposals, not achieved results. Each metric and its measurement method is defined in [docs/requirements/objectives-and-success-metrics.md](docs/requirements/objectives-and-success-metrics.md) and [docs/evaluation/metrics.md](docs/evaluation/metrics.md).

## Key Capabilities

| Capability | Description | Status |
|---|---|---|
| Bilingual document ingestion | Accept Thai and English documents, extract text and metadata, and track document versions | Planned |
| Thai-aware processing | Language detection, Thai word segmentation, and structure-aware chunking that preserves headings and tables | Planned |
| Document lifecycle management | Versioning, effective dates, supersession, archival, and deletion propagation | Planned |
| Hybrid retrieval | Combine lexical and dense retrieval, then fuse and filter by authorization | Planned |
| Semantic reranking | Reorder candidates with a cross-encoder or equivalent reranker | Planned |
| Grounded answer generation | Generate answers constrained to retrieved evidence, with explicit abstention | Planned |
| Citation generation and validation | Attach source references to claims and verify that each citation exists and supports the claim | Planned |
| Document-level authorization | Enforce department, role, site, and classification rules at query time and on output | Planned |
| Evaluation harness | Offline retrieval, generation, grounding, citation, security, performance, and cost evaluation | Planned |
| Observability | Traces, metrics, structured logs, audit events, and per-request cost attribution | Planned |
| Administrative console | Corpus management, ACL administration, ingestion monitoring, and evaluation review | Planned |
| Public API | Query, document management, evaluation, and health endpoints | Planned |

## High-Level Architecture

The architecture separates the asynchronous ingestion path from the synchronous query path. Both paths depend on shared identity, metadata, and audit services. Retrieval is a prerequisite for generation: the generation stage receives only authorized, reranked evidence.

```mermaid
flowchart LR
    subgraph Clients["Clients"]
        U["Employee web client"]
        A["Administrator console"]
    end

    subgraph Edge["Access layer"]
        GW["API gateway"]
        IDP["Identity provider"]
    end

    subgraph QueryPath["Query path"]
        QO["Query orchestration"]
        HR["Hybrid retrieval"]
        RR["Reranking"]
        RAG["RAG orchestration"]
        GEN["Answer generation"]
        CV["Citation validation"]
    end

    subgraph IngestPath["Ingestion path"]
        IN["Ingestion workers"]
        PR["Thai-aware processing"]
        EM["Embedding service"]
    end

    subgraph DataLayer["Data layer"]
        DS["Document storage"]
        IX["Search and vector index"]
        MD["Metadata and ACL store"]
        AU["Audit log"]
    end

    subgraph Platform["Evaluation and operations"]
        EV["Evaluation harness"]
        OB["Observability pipeline"]
    end

    U --> GW
    A --> GW
    GW --> IDP
    GW --> QO
    QO --> HR
    HR --> IX
    HR --> MD
    HR --> RR
    RR --> RAG
    RAG --> GEN
    GEN --> CV
    CV --> GW

    A --> IN
    IN --> DS
    IN --> PR
    PR --> EM
    EM --> IX
    IN --> MD
    IN --> AU

    QO --> AU
    EV --> QO
    EV --> HR
    OB --> QO
    OB --> IN
```

All components in this diagram are planned. The diagram communicates intended boundaries, not a deployed system. Component responsibilities are detailed in [docs/architecture/components.md](docs/architecture/components.md).

## Major Subsystems

| Subsystem | Responsibility | Primary documentation |
|---|---|---|
| Ingestion | Validate, extract, normalize, segment, chunk, embed, and index documents with version metadata | [Ingestion pipeline](docs/design/ingestion-pipeline.md) |
| Knowledge storage | Persist source documents, extracted content, chunk metadata, and access-control metadata | [Components](docs/architecture/components.md) |
| Retrieval | Generate lexical and dense candidates, apply authorization filters, fuse results, and rerank | [Retrieval engine](docs/design/retrieval-engine.md) |
| RAG orchestration | Build context within a token budget, invoke the generation model, enforce abstention, and validate citations | [RAG orchestration](docs/design/rag-orchestration.md) |
| Authorization | Resolve identity, evaluate document policies, filter retrieval, and re-check citations | [Authorization model](docs/design/authorization-model.md) |
| Evaluation | Measure retrieval, generation, grounding, citation, security, performance, and cost quality | [Evaluation framework](docs/design/evaluation-framework.md) |
| Observability | Correlate traces, metrics, logs, audit events, and cost data across both paths | [Observability and cost](docs/design/observability-and-cost.md) |

## Security Principles

Security is designed into the request path rather than added at the edge. The following principles guide every design document in this repository.

- **Least privilege.** Services receive only the permissions required for their role; credentials are scoped per component and per environment.
- **Defense in depth.** Authorization is enforced before retrieval, re-checked after retrieval, and validated again when citations are produced.
- **Zero-trust assumptions.** Network location grants no implicit trust. Every request is authenticated and authorized, including service-to-service calls.
- **Secure by default.** Deny-by-default policy evaluation, encrypted transport, restrictive defaults, and no unauthenticated administrative paths.
- **Data minimization.** Retrieval returns only the passages required to answer; logs and traces exclude document content and personal data by default.
- **Secrets management.** No secrets in source control. Deployed environments use managed identity or an approved secrets manager.
- **Auditability.** Every query, authorization decision, document mutation, and evaluation run produces a tamper-evident audit record.

These controls are specified, not implemented. The preliminary threat model is in [docs/security/threat-model.md](docs/security/threat-model.md).

## Evaluation Strategy

Aksara treats retrieval quality and answer quality as separate, measurable properties. The evaluation framework is planned around a versioned golden dataset stratified by query type and document condition.

| Evaluation layer | Question answered | Representative metrics |
|---|---|---|
| Retrieval | Did the authorized corpus contain the evidence, and did the retriever surface it? | Recall@5, MRR@10 |
| Reranking | Did reranking improve the position of relevant passages? | NDCG@10, MRR change |
| Generation | Is the answer correct and complete relative to the reference? | Human-reviewed accuracy |
| Grounding | Is every claim supported by retrieved evidence? | Grounding rate |
| Citation | Do citations point to the passage that supports the claim? | Citation accuracy |
| Safety and security | Can unauthorized, poisoned, or unanswerable requests succeed? | Unauthorized retrieval count, injection resistance |
| Performance and cost | Does the system meet latency and cost budgets? | p95 latency, cost per query |

CI quality gates are a future requirement: benchmark runs will be automated and compared against stored baselines before a release is accepted. See [docs/evaluation/evaluation-strategy.md](docs/evaluation/evaluation-strategy.md) and [docs/evaluation/benchmark-plan.md](docs/evaluation/benchmark-plan.md).

## Observability Strategy

Every query is planned to produce a trace with a stable query identifier and one span per stage: authentication, authorization, query analysis, lexical retrieval, dense retrieval, fusion, reranking, context assembly, generation, citation validation, and response.

Operational signals are grouped into four categories:

- **Traces** for request-level causality and latency attribution.
- **Metrics** for service health, retrieval quality proxies, token usage, and cost per stage.
- **Structured logs** for discrete events, with document content and personal data excluded by default.
- **Audit events** for security-relevant actions, retained separately from diagnostic telemetry.

Service-level indicators, cost attribution, and privacy constraints are specified in [docs/design/observability-and-cost.md](docs/design/observability-and-cost.md) and [docs/operations/RUNBOOK.md](docs/operations/RUNBOOK.md).

## Technology Stack

The platform stack is accepted in [ADR-0011](docs/decisions/adr-0011-azure-technology-stack.md). The application skeleton, dependency lockfile, container image, CI workflow, and infrastructure baseline exist. Product capabilities built on this stack remain `Planned`.

| Layer | Choice | Notes |
|---|---|---|
| Language | Python 3.12 | Managed with uv; dependencies locked in `uv.lock` |
| API | FastAPI | Application factory, health endpoint, request IDs |
| LLM | Azure OpenAI | Chat deployment `chat`; model version configured per environment |
| Embeddings | Azure OpenAI `text-embedding-3-large` | Multilingual model; chunk and query embeddings share one version |
| Search | Azure AI Search | Hybrid lexical and vector retrieval; authorization filters in-query |
| Thai NLP | PyThaiNLP | Segmentation and normalization |
| Database | PostgreSQL Flexible Server | Metadata, versions, ACLs; Entra-only authentication in the baseline |
| Object storage | Azure Blob Storage | Immutable source documents and derived artifacts |
| Message queue | Azure Service Bus | Durable ingestion queue with dead-lettering |
| Document extraction | Azure Document Intelligence | Layout, tables, and OCR |
| Authentication | Microsoft Entra ID | User OIDC and workload identity |
| Secret management | Azure Key Vault | RBAC-authorized; no application API keys |
| Containerization | Docker | Multi-stage, non-root runtime image |
| Orchestration | Azure Kubernetes Service | OIDC issuer and workload identity enabled |
| Infrastructure as Code | OpenTofu | `infra/` baseline, validated with `tofu validate` |
| CI/CD | GitHub Actions | Format, lint, type check, tests, container build, IaC validation |
| Tracing and telemetry | OpenTelemetry | OTLP export; instrumentation is vendor-neutral |
| Infrastructure monitoring | Azure Monitor | Log Analytics and Application Insights |
| LLM monitoring and evaluation | Langfuse | LLM traces and experiments; the golden-dataset harness is separate |

MVP decisions for chunking, retrieval, reranking, authorization, and evaluation are accepted in ADRs 0003–0015; benchmark validation of search and embedding quality and the open questions remain; see [docs/decisions/README.md](docs/decisions/README.md) and the [MVP decision summary](docs/decisions/mvp-decision-summary.md).

## Repository Structure

```text
aksara/
├── README.md
├── AGENTS.md
├── LICENSE
├── CONTRIBUTING.md
├── SECURITY.md
├── pyproject.toml
├── uv.lock
├── .python-version
├── Dockerfile
├── .dockerignore
├── compose.yaml
├── .gitignore
├── .gitattributes
├── .editorconfig
├── .env.example
├── src/aksara/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── middleware.py
│   ├── telemetry.py
│   └── api/
│       ├── __init__.py
│       └── health.py
├── tests/
│   ├── README.md
│   ├── test_config.py
│   ├── test_health.py
│   ├── test_request_id.py
│   └── test_telemetry.py
├── infra/
│   ├── README.md
│   ├── versions.tf
│   ├── providers.tf
│   ├── variables.tf
│   ├── main.tf
│   ├── network.tf
│   ├── identity.tf
│   ├── outputs.tf
│   └── terraform.tfvars.example
├── docs/
│   ├── README.md
│   ├── architecture/
│   │   ├── README.md
│   │   ├── system-overview.md
│   │   ├── components.md
│   │   ├── data-flow.md
│   │   ├── security-architecture.md
│   │   └── diagrams/README.md
│   ├── decisions/
│   │   ├── README.md
│   │   ├── adr-template.md
│   │   └── adr-0011-azure-technology-stack.md
│   ├── requirements/
│   │   ├── README.md
│   │   ├── problem-statement.md
│   │   ├── objectives-and-success-metrics.md
│   │   ├── functional-requirements.md
│   │   └── non-functional-requirements.md
│   ├── design/
│   │   ├── README.md
│   │   ├── ingestion-pipeline.md
│   │   ├── retrieval-engine.md
│   │   ├── rag-orchestration.md
│   │   ├── evaluation-framework.md
│   │   ├── authorization-model.md
│   │   └── observability-and-cost.md
│   ├── security/
│   │   ├── README.md
│   │   ├── threat-model.md
│   │   ├── data-protection.md
│   │   └── security-testing.md
│   ├── evaluation/
│   │   ├── README.md
│   │   ├── evaluation-strategy.md
│   │   ├── metrics.md
│   │   └── benchmark-plan.md
│   ├── operations/
│   │   ├── README.md
│   │   ├── RUNBOOK.md
│   │   ├── deployment-strategy.md
│   │   └── disaster-recovery.md
│   ├── development/
│   │   ├── README.md
│   │   ├── coding-standards.md
│   │   ├── git-workflow.md
│   │   └── local-development.md
│   └── roadmap/README.md
├── examples/README.md
├── scripts/README.md
└── .github/
    ├── PULL_REQUEST_TEMPLATE.md
    ├── ISSUE_TEMPLATE/
    │   ├── bug_report.md
    │   └── feature_request.md
    └── workflows/ci.yml
```

## Roadmap

| Phase | Scope | Exit criteria | Status |
|---|---|---|---|
| 0 | Documentation baseline and repository initialization | This documentation set is complete and internally consistent | Implemented |
| 1 | Architecture and technology research | ADRs accepted for search, embeddings, chunking, reranking, queueing, authorization, evaluation, observability, deployment | In Progress |
| 2 | Ingestion vertical slice | Thai and English sample documents ingest, chunk, embed, and index with version metadata | Planned |
| 3 | Retrieval and authorization | Hybrid retrieval, reranking, and ACL enforcement evaluated on the golden dataset | Planned |
| 4 | Grounded answering | RAG orchestration, citation validation, and abstention behavior implemented and reviewed | Planned |
| 5 | Evaluation automation | Reproducible benchmark runs and CI quality gates | Planned |
| 6 | Operational hardening | Observability, runbooks, load tests, cost controls, disaster-recovery drills | Planned |
| 7 | Security validation | Threat-model tests, adversarial evaluation, dependency and secret scanning in CI | Planned |
| 8 | Production launch | Reference corpus, benchmark report, and operational readiness review | Planned |

Phase 0 is complete. Phase 1 is in progress: the platform stack is accepted in ADR-0011, MVP retrieval, chunking, reranking, authorization, and evaluation decisions are accepted in ADR-0003/0004/0005/0007/0008/0012–0015, and scaffolding exists; golden-dataset validation and the open questions remain.

## Current Development Status

| Area | Status | Notes |
|---|---|---|
| Repository documentation | Implemented | Requirements, architecture, design, security, evaluation, operations, and governance documents |
| Git security baseline | Implemented | `.gitignore`, `.gitattributes`, `.editorconfig`, `.env.example`, secret-handling policy |
| Application source code | In Progress | FastAPI skeleton with health endpoint, settings, structured logs, request IDs, structured contracts, and test foundation; MVP ingestion and retrieval core modules and provider adapters are implemented; no API routes, persistence adapters, or generation yet |
| Technology selection | Implemented | Platform stack recorded in ADR-0011 and MVP decisions accepted in ADR-0003/0004/0005/0007/0008/0012–0015; model validation and open questions remain |
| Infrastructure and CI | In Progress | CI workflow, Dockerfile, local compose services, and OpenTofu baseline; no deployed environment |
| Evaluation harness | Planned | Methodology documented, no implementation |
| Production service | Planned | Requires later phases and operational gates |

Aksara is not yet in production. The API skeleton runs and serves a health check, and the MVP ingestion and retrieval core modules are implemented and tested against deterministic provider doubles, but there are no HTTP upload/query routes, persistence adapters, live Azure validation, dataset, or benchmark result at this stage.

## Future Expansion

The current scope is a single-enterprise deployment with a document corpus and a query API. The architecture anticipates, but does not commit to, the following expansions:

- **Enterprise connectors** for content management systems, file shares, and ticketing platforms.
- **Additional languages** beyond Thai and English, using the same segmentation and evaluation framework.
- **Agentic workflows** that chain retrieval with structured tools while preserving the same authorization and citation guarantees.
- **Knowledge analytics** for gap detection, stale-document reporting, and query trend analysis.
- **Multi-tenant operation** for business units or partner organizations, if isolation requirements justify the complexity.
- **Self-hosted model options** for deployments that cannot send content to an external provider.

Each expansion requires an ADR and an update to the threat model and evaluation plan before implementation.

## Documentation Map

| Document | Purpose |
|---|---|
| [docs/README.md](docs/README.md) | Documentation index and conventions |
| [Architecture](docs/architecture/README.md) | System boundaries, components, flows, and security architecture |
| [Requirements](docs/requirements/README.md) | Problem statement, objectives, functional and non-functional requirements |
| [Design](docs/design/README.md) | Ingestion, retrieval, RAG, evaluation, authorization, and observability designs |
| [Security](docs/security/README.md) | Threat model, data protection, and security testing |
| [Evaluation](docs/evaluation/README.md) | Evaluation strategy, metrics, and benchmark plan |
| [Operations](docs/operations/README.md) | Runbook, deployment strategy, and disaster recovery |
| [Development](docs/development/README.md) | Coding standards, Git workflow, and local development |
| [Contracts](docs/contracts/README.md) | Shared MVP domain, API, and internal contracts |
| [Specifications](docs/specifications/README.md) | Implementation-ready MVP behavior |
| [Decisions](docs/decisions/README.md) | ADR process, template, accepted decisions, and open questions |
| [Implementation readiness](docs/development/implementation-readiness.md) | Pre-implementation review, blockers, and workstream boundaries |
| [Roadmap](docs/roadmap/README.md) | Phased delivery plan |
| [Contributing](CONTRIBUTING.md) | Contribution workflow and documentation standards |
| [AI agent instructions](AGENTS.md) | Mandatory pull-request workflow and engineering rules for agents |
| [Security policy](SECURITY.md) | Vulnerability reporting and secret-handling rules |

## Disclaimer

All organizations, people, documents, policies, stations, procedures, and operational details referenced in this repository are fictional. **Varnethara Group** is an invented enterprise used as the reference operating context. Any resemblance to an actual organization, person, or event is coincidental. No real company's confidential information is included or referenced.

This repository is an independent engineering project. Its documentation is provided for educational and evaluation purposes and does not constitute operational, safety, legal, or compliance advice. Any future sample corpus must remain synthetic. Do not add customer data, production documents, credentials, or personally identifiable information to this repository.

## License

Released under the [MIT License](LICENSE). The copyright holder is a configurable placeholder until the project owner sets it.
