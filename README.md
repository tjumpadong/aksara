# Aksara

**Enterprise Knowledge Intelligence Platform**

Aksara is a bilingual Thai-English enterprise knowledge intelligence platform for document ingestion, intelligent retrieval, grounded AI responses, document-level authorization, evaluation, and observability.

> **Project status:** documentation baseline plus an application and infrastructure skeleton. The repository contains the architecture, requirements, design, security, evaluation, operations, and governance documentation, a FastAPI application with `/health` and an interim application-level `/ready` probe, the MVP ingestion, retrieval, and evaluation core modules, PostgreSQL persistence adapters with migrations, a container image, CI workflows, and an OpenTofu infrastructure baseline. HTTP upload and query routes and grounded generation remain `Planned`; no environment has been deployed.

## Overview

Enterprise knowledge is fragmented across policy documents, operating manuals, safety regulations, and maintenance records; it is written in Thai, English, or both; and it is readable only by the people allowed to see it. Aksara ingests that corpus, retrieves authorized evidence using hybrid lexical and semantic search with reranking, and produces grounded answers with verifiable citations, or abstains when the evidence is insufficient.

The reference context is **Varnethara Group**, a fictional Thai transportation and energy enterprise. All organizations, documents, and operational details in this repository are invented.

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

## Architecture

The architecture separates asynchronous document ingestion from the synchronous query path. Both paths share identity, metadata, and audit services. Retrieval runs before generation and applies authorization filters inside the search query; generation receives only authorized, reranked evidence. See [docs/architecture](docs/architecture/README.md) for system boundaries, components, data flows, and security architecture.

## Technology Stack

- **Runtime and API:** Python 3.12, FastAPI, Docker, OpenTofu, GitHub Actions
- **AI and retrieval:** Azure OpenAI, Azure AI Search, Azure Document Intelligence, PyThaiNLP, Langfuse
- **Data and messaging:** PostgreSQL Flexible Server, Azure Blob Storage, Azure Service Bus
- **Identity and operations:** Microsoft Entra ID, Azure Key Vault, Azure Kubernetes Service, OpenTelemetry, Azure Monitor

The stack is accepted in [ADR-0011](docs/decisions/adr-0011-azure-technology-stack.md), with MVP decisions summarized in the [MVP decision summary](docs/decisions/mvp-decision-summary.md).

## Documentation

Start with [docs/README.md](docs/README.md) for the documentation index and conventions.

| Document | Purpose |
|---|---|
| [Architecture](docs/architecture/README.md) | System boundaries, components, flows, and security architecture |
| [Requirements](docs/requirements/README.md) | Problem statement, objectives, functional and non-functional requirements |
| [Design](docs/design/README.md) | Ingestion, retrieval, RAG, evaluation, authorization, and observability designs |
| [Contracts](docs/contracts/README.md) | Shared MVP domain, API, and internal contracts |
| [Specifications](docs/specifications/README.md) | Implementation-ready MVP behavior |
| [Security](docs/security/README.md) | Threat model, data protection, and security testing |
| [Evaluation](docs/evaluation/README.md) | Evaluation strategy, metrics, and benchmark plan |
| [Operations](docs/operations/README.md) | Runbook, deployment strategy, and disaster recovery |
| [Development](docs/development/README.md) | Coding standards, Git workflow, and local development |
| [Decisions](docs/decisions/README.md) | ADR process, template, accepted decisions, and open questions |
| [Roadmap](docs/roadmap/README.md) | Phased delivery plan and exit criteria |
| [Contributing](CONTRIBUTING.md) | Contribution workflow and documentation standards |
| [Security policy](SECURITY.md) | Vulnerability reporting and secret-handling rules |

## Disclaimer

All organizations, people, documents, policies, stations, procedures, and operational details referenced in this repository are fictional. **Varnethara Group** is an invented enterprise used as the reference operating context. Any resemblance to an actual organization, person, or event is coincidental. No real company's confidential information is included or referenced.

This repository is an independent engineering project. Its documentation is provided for educational and evaluation purposes and does not constitute operational, safety, legal, or compliance advice. Any future sample corpus must remain synthetic. Do not add customer data, production documents, credentials, or personally identifiable information to this repository.

## License

Released under the [Apache License 2.0](LICENSE).
