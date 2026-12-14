# ADR-0011: Azure-Centered Platform Technology Stack

## Status

`Accepted`

Settles the platform-level choices previously tracked by the [decision backlog](README.md) (ADR-0001, ADR-0002, ADR-0006, ADR-0009, and ADR-0010). It does not settle chunking, fusion, reranking, document authorization policy, or the evaluation harness.

## Date

`2026-12-14`

## Context

Aksara is a bilingual Thai-English enterprise knowledge platform. Its requirements combine multilingual retrieval, document-level authorization, grounded generation with citations, reproducible evaluation, and production observability. The repository completed its documentation baseline with no technology selected; the decision backlog in [docs/decisions/README.md](README.md) reserved ten ADRs for Phase 1 research.

The platform must be built and operated by a small engineering team without a large platform organization. It must demonstrate backend and distributed-systems design, multilingual information retrieval, relevance engineering, LLM application development, evaluation-driven development, observability, and infrastructure automation in one coherent system. Every additional integration point between unrelated providers adds operational surface without improving the product.

The existing design intentionally keeps vendor-specific types behind internal contracts: retrieval behind a search abstraction, generation and embeddings behind provider abstractions, storage behind an object-storage interface, and telemetry behind OpenTelemetry. That keeps a platform-level commitment from becoming an irreversible commitment in every module.

## Problem

Which integrated technology stack should Aksara implement first, so that retrieval quality, authorization, generation, evaluation, and operations can be built and measured without spending the project's effort on integration plumbing?

## Decision Drivers

- Thai, English, and mixed-language retrieval quality, including Thai segmentation and cross-language matching.
- Document-level authorization enforced inside retrieval, with auditable identity and least-privilege service access.
- Managed services where they remove undifferentiated operational work, without hiding the architecture.
- A production-shaped deployment and delivery path that can be exercised with infrastructure as code and CI.
- Reproducible evaluation of retrieval, grounding, citations, cost, and latency.
- Observability that correlates request traces with infrastructure health and LLM behavior.
- Cost visibility and the ability to start small.
- Portability at module boundaries, so individual components can be replaced after measurement.

## Options Considered

### Option 1: Azure-centered managed platform (chosen)

**Description.** Build on Azure managed services: Azure OpenAI for generation and embeddings, Azure AI Search for hybrid retrieval, Document Intelligence for extraction, Blob Storage and Service Bus for the data path, PostgreSQL Flexible Server for metadata, Entra ID and Key Vault for identity and secrets, AKS for orchestration, Azure Monitor for operations, and OpenTelemetry plus Langfuse for telemetry.

**Advantages.** One identity plane (Entra ID and managed identity) spans compute, storage, search, and models. Azure AI Search provides lexical, vector, hybrid, filtering, and semantic ranking in one query surface, which matches the retrieval design. Azure OpenAI supplies multilingual embeddings and generation under one data-handling agreement. Document Intelligence handles layout, tables, and OCR for the document types in scope. Service Bus provides durable queues with dead-lettering. The stack is deployable with one provider and one IaC toolchain.

**Disadvantages.** Provider concentration and lock-in at the platform layer. Azure AI Search's lexical behavior and Thai analysis need measurement. Azure OpenAI model availability, quota, and API versions vary by region. AKS has a real operational cost compared with a simpler container runtime. Costs are consumption-based and can grow without budgets and alerts.

**Evidence.** Capability fit is established from service documentation and the design requirements. Retrieval quality, latency, and cost are not yet measured; ADR-0001 and ADR-0002 remain the evidence gates for search and embedding fit.

### Option 2: AWS-centered managed platform

**Description.** Amazon Bedrock for generation and embeddings, OpenSearch Service for hybrid retrieval, Textract for extraction, S3 and SQS for storage and queueing, RDS PostgreSQL, Cognito/IAM, Secrets Manager, EKS, CloudWatch, and Terraform.

**Advantages.** Mature managed services, broad regional coverage, and strong operational tooling. OpenSearch offers fine-grained index control.

**Disadvantages.** Identity and permission modeling spans IAM, Cognito, and service roles, which adds integration complexity for the same outcome. Bedrock model choice and Thai embedding quality would need separate evaluation. Hybrid retrieval and reranking require more assembly than a single search surface.

**Evidence.** Not prototyped. Rejected on integration coherence and the added evaluation surface, not on individual service quality.

### Option 3: Google Cloud-centered managed platform

**Description.** Vertex AI for generation and embeddings, Vertex AI Search or Discovery Engine for retrieval, Document AI for extraction, Cloud Storage and Pub/Sub, Cloud SQL PostgreSQL, Cloud Identity, Secret Manager, GKE, Cloud Monitoring, and Terraform.

**Advantages.** Strong document AI and search products, integrated Vertex AI evaluation, and a coherent identity model.

**Disadvantages.** Retrieval customization and per-stage diagnostics are less transparent for the relevance-engineering work this project needs to demonstrate. Thai-specific retrieval behavior would still require a benchmark. The team's existing operational familiarity is lower.

**Evidence.** Not prototyped. Rejected for the same integration and evaluation reasons as Option 2.

### Option 4: Self-hosted open-source platform on Kubernetes

**Description.** OpenSearch for retrieval, a self-hosted embedding and generation stack (for example vLLM), Keycloak for identity, Kafka or RabbitMQ for queueing, MinIO for object storage, PostgreSQL, Prometheus/Grafana/Tempo, and Terraform or OpenTofu on any cloud.

**Advantages.** Maximum control, portability, and no model-provider data flow. Good for demonstrating low-level operations.

**Disadvantages.** Model hosting, GPU capacity, search operations, identity hardening, and telemetry storage become the project. Thai model quality and retrieval tuning would compete with platform maintenance for the same effort. The operational and cost risk is disproportionate for a first production-oriented release.

**Evidence.** Not prototyped. Retained as the fallback if data-handling constraints later prohibit managed model providers.

### Option 5: Defer the decision

**Description.** Continue with documentation and defer implementation until every component is benchmarked independently.

**Advantages.** Avoids premature commitment.

**Disadvantages.** No runnable system, no measured baseline, and no evidence to evaluate. The documentation already defines the contracts; further deferral produces no new information.

## Decision

Adopt the Azure-centered stack. The layer choices are:

| Layer | Choice |
|---|---|
| Language | Python 3.12 |
| API | FastAPI |
| LLM | Azure OpenAI |
| Embeddings | Azure OpenAI multilingual embedding model (`text-embedding-3-large` by default, configurable and versioned) |
| Search | Azure AI Search |
| Thai NLP | PyThaiNLP |
| Database | PostgreSQL (Azure Database for PostgreSQL Flexible Server) |
| Object storage | Azure Blob Storage |
| Message queue | Azure Service Bus |
| Document extraction | Azure Document Intelligence |
| Authentication | Microsoft Entra ID |
| Secret management | Azure Key Vault |
| Containerization | Docker |
| Orchestration | Azure Kubernetes Service (AKS) |
| Infrastructure as Code | OpenTofu |
| CI/CD | GitHub Actions |
| Tracing and telemetry | OpenTelemetry |
| Infrastructure monitoring | Azure Monitor (Log Analytics and Application Insights) |
| LLM monitoring and evaluation | Langfuse |

The decisive factor is not the quality of any single service. It is that the combined stack supports the whole engineering story with one identity plane, one data-handling boundary, one deployment toolchain, and one telemetry path. That coherence is what lets the project spend its effort on retrieval quality, grounding, authorization, and evaluation rather than on integration glue.

What this decision does **not** settle:

- Chunking strategy, hybrid fusion method, reranking approach, and evidence cutoffs (ADR-0003, ADR-0004, ADR-0005).
- The document authorization policy model and enforcement implementation (ADR-0007).
- The evaluation harness, metric implementation, and CI quality gates (ADR-0008).
- Whether Langfuse is self-hosted in AKS or consumed as a managed service.
- Exact model versions, capacities, and regional deployment choices.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | Azure-specific identity and network controls; public endpoints remain on several services until private endpoints are added | Entra ID, managed identity, RBAC, and Key Vault provide a coherent least-privilege baseline; private endpoints are a tracked follow-up |
| Performance | AKS control-plane and node overhead; search and model latency depend on region and tier | The design already budgets latency per stage and requires measurement; AKS is the chosen orchestration target |
| Cost | Consumption-based model, search, queue, and observability costs; AKS nodes run continuously | Start on low tiers and small node counts; add budgets and alerts before production |
| Operability | One provider's incidents affect multiple layers | One control plane and one telemetry path reduce the number of runbooks and credentials |
| Complexity | Azure AI Search query construction and Thai analysis need tuning | One search surface replaces separate lexical, vector, and reranking integrations |
| Portability | Platform-level lock-in | Module boundaries keep search, model, storage, queue, and telemetry replaceable; exit costs are documented per module |

## Consequences

### Positive

- A single identity and secret model: workload identity for the API, RBAC for data services, no keys in configuration.
- Hybrid retrieval, filtering, and semantic ranking are available without assembling three systems.
- Multilingual embeddings and generation share one provider contract and one data-handling boundary.
- Ingestion queueing, document extraction, and object storage fit the asynchronous pipeline design.
- OpenTofu and GitHub Actions give a reviewable infrastructure and CI baseline before application features grow.
- OpenTelemetry instrumentation stays vendor-neutral, with Azure Monitor and Langfuse consuming the same traces and usage data.

### Negative

- The platform layer is concentrated in Azure; a full migration would be a program, not a configuration change.
- Several services still use public endpoints with key authentication disabled; private networking must be completed before production.
- AKS is more operational surface than a managed container runtime. The project accepts that cost to demonstrate deployment engineering.
- Model and API version churn requires pinned configuration and re-evaluation on change.
- Langfuse and the evaluation harness serve different purposes; neither replaces the other.

### Neutral

- Local development uses PostgreSQL and Azurite in containers. Cloud-only services use fakes or sandbox subscriptions; they are not emulated locally.
- Search index schemas and embedding model versions become part of the evaluation provenance.
- Thai segmentation configuration becomes part of both indexing and query processing.

## Validation

- **Search:** ADR-0001 must show acceptable Thai, English, and cross-language Recall@5 and MRR@10 on the golden dataset, with authorization filtering inside the query.
- **Embeddings:** ADR-0002 must compare the multilingual model against at least one alternative on the same dataset, including dimension, latency, and cost.
- **Generation and grounding:** the evaluation harness must measure grounding, citation accuracy, and abstention on synthetic Thai and English cases.
- **Security:** adversarial tests must show zero unauthorized documents in retrieval results and citation paths, and no credentials in configuration, logs, or state.
- **Operations:** load tests must show the query path meets its latency objective at the target corpus size, and traces must correlate every stage.
- **Cost:** a cost model must show cost per query and per ingestion batch at the target volume, with budget alerts configured.

Reopen this decision if:

- Retrieval or embedding quality misses the accepted targets after tuning.
- Regional model availability or quota cannot meet the workload.
- Cost per query exceeds the approved budget without a viable tier change.
- A compliance or data-residency requirement prohibits a managed model provider.
- A module abstraction repeatedly leaks Azure-specific behavior into domain logic.

## Implementation Notes

- The repository baseline is a FastAPI service skeleton with configuration, structured logging, request IDs, health checks, Docker packaging, CI, and the OpenTofu infrastructure baseline. Product capabilities remain `Planned`.
- Follow-ups: ADR-0003 through ADR-0005 and ADR-0007 through ADR-0008; private endpoints for all data services; an Entra app registration for user authentication; remote OpenTofu state; budget alerts; a telemetry collector decision if Azure Monitor OTLP ingestion is not sufficient.
- Migration or rollback: each module keeps a provider-neutral interface. Replacing search, embeddings, generation, storage, or queueing requires a new ADR, a data migration plan, and a re-baselined evaluation.

## Related Decisions

- ADR-0001 Search backend selection — settled by this ADR (Azure AI Search).
- ADR-0002 Embedding model selection — platform settled (Azure OpenAI); model-specific validation remains open.
- ADR-0006 Background processing architecture — settled by this ADR (Azure Service Bus).
- ADR-0009 Observability architecture — settled by this ADR (OpenTelemetry, Azure Monitor, Langfuse).
- ADR-0010 Deployment architecture — settled by this ADR (AKS, OpenTofu, GitHub Actions, ACR).

## References

- [Technology stack in the README](../../README.md#technology-stack)
- [Decision backlog](README.md)
- [Retrieval engine design](../design/retrieval-engine.md)
- [RAG orchestration](../design/rag-orchestration.md)
- [Observability and cost](../design/observability-and-cost.md)
- [Security architecture](../architecture/security-architecture.md)
- [Infrastructure baseline](../../infra/README.md)
