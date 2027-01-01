# Components

## Purpose

This document defines the major components of Aksara, their responsibilities, interfaces, and failure behavior. Components are logical boundaries, not deployment units; several may be packaged into one service if a later ADR justifies it.

Twelve logical components describe the target architecture. Several are implemented as production Python modules in the MVP with deterministic provider doubles and PostgreSQL adapters; the HTTP upload route, ingestion worker/queue, source blob storage, idempotency store, lifecycle sweeps, fail-closed audit sink, production evaluation capture, and live Azure verification remain `Planned`. Per-component status below reflects the current repository; where this target architecture differs from the [MVP scope](../specifications/mvp-scope.md) and [specifications](../specifications/README.md), the shared contracts and MVP specifications take precedence (see [Implementation readiness](../development/implementation-readiness.md)).

## Component Map

| Component | Primary responsibility | Scaling characteristic |
|---|---|---|
| Document ingestion | Accept, validate, and register documents | Queue-driven |
| Document storage | Persist source documents and extracted artifacts | Storage-bound |
| Processing and chunking | Normalize, segment, and chunk bilingual content | CPU-bound, bursty |
| Embedding generation | Convert text to vectors | Provider-bound |
| Retrieval engine | Produce authorized lexical and dense candidates and fuse them | Latency-sensitive, horizontally scaled |
| Reranking | Reorder candidates by relevance to the query | Latency- and model-bound |
| RAG orchestration | Compose context, coordinate generation, enforce abstention | Request-scoped |
| Answer generation | Produce grounded text from evidence | Provider-bound |
| Citation validation | Verify citations against evidence and authorization | Request-scoped |
| Identity and authorization | Authenticate subjects and enforce document policy | Latency-sensitive, cached |
| Evaluation | Measure quality against versioned datasets | Batch |
| Observability | Collect, correlate, and expose telemetry and cost | Background |

## 1. Document Ingestion

**Responsibility.** Accept document submissions from administrators and source connectors, validate them, establish identity and version, and enqueue processing work.

**Inputs.** File upload or source reference; declared metadata (title, owner, department, classification, effective date, language); identity and authorization context of the submitter.

**Outputs.** Immutable source object; document and version record; access-control metadata; processing job message; ingestion audit event.

**Interfaces.** Administrative ingestion API; connector adapters; queue producer.

**Design notes.** Uploads are validated for type, size, and structural integrity before storage. Internal repository semantics support new immutable versions via `DocumentRepository.create_version`; the MVP HTTP upload creates a new document only, with no update endpoint. Idempotency keys prevent duplicate versions from retried submissions. Malware scanning is excluded from the MVP (production blocker Q1); upload validation covers type, size, encoding, and structure only.

**Failure behavior.** A validation failure returns a structured error and stores nothing retrievable. A queue failure leaves the version in `stored` state and is retried by the reconciliation sweep. A partially stored upload is cleaned up by a reconciliation job.

**Status.** In Progress — Python intake validation, stored-document construction, and `IngestionPipeline.process` exist; the HTTP upload route, queue/worker, source blob adapter, idempotency store, and lifecycle sweeps are `Planned`.

## 2. Document Storage

**Responsibility.** Persist original documents and derived artifacts with content integrity and lifecycle metadata.

**Inputs.** Validated uploads; processed text, tables, and structural metadata.

**Outputs.** Retrievable source objects; extracted content addressed by document version; checksums.

**Interfaces.** Object storage abstraction; metadata store for pointers and checksums.

**Design notes.** Source documents are immutable per version. Derived artifacts are rebuildable and can be regenerated from source plus processing version. Storage keys are opaque and never expose titles or personal names. Encryption at rest is required.

**Failure behavior.** Write failures are retried with idempotent keys. A checksum mismatch marks the version `failed` with `content_hash_mismatch` and raises an operational alert; the MVP has no quarantine status.

**Status.** In Progress — PostgreSQL document/version/chunk repositories and migrations exist; the source blob storage adapter is `Planned`.

## 3. Processing and Chunking

**Responsibility.** Turn a stored document into well-bounded, provenance-rich chunks suitable for retrieval.

**Inputs.** Source document, content type, declared language, document metadata.

**Outputs.** Normalized text, structural outline, detected language per section, chunks with document ID, version, section path, page or offset, and token counts.

**Interfaces.** Queue consumer; processing pipeline stages; metadata writer.

**Design notes.** In the MVP, processing accepts PDF and UTF-8 TXT, extracts flat page text plus optional language (Document Intelligence for PDF, local decode for TXT), and applies deterministic chunking from [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md): `max_tokens=500`, `overlap_tokens=0`, NFC normalization, page-bounded chunks, heuristic heading/`section_path` detection, and flattened table rows (` | `). Thai lexical segmentation is applied in the search adapter, not written into chunk text. Rich layout/table-header extraction is deferred (Q7).

**Failure behavior.** Unsupported formats fail with a typed error and are excluded from the index. Extraction that yields insufficient text is flagged for administrator review. Processing is idempotent per `(document_id, version, pipeline_version)`.

**Status.** Implemented — plain-text parser, Azure Document Intelligence PDF adapter (tested with doubles), deterministic Thai-aware chunker, and ingestion lifecycle pipeline exist.

## 4. Embedding Generation

**Responsibility.** Produce vector representations for chunks and queries using a consistent, versioned embedding model.

**Inputs.** Chunk text; query text; model identifier and version.

**Outputs.** Vectors with model metadata and normalization policy.

**Interfaces.** Embedding provider abstraction; batch endpoint for ingestion; low-latency endpoint for queries.

**Design notes.** Chunk and query embeddings must use the same model and preprocessing. Model changes require a full re-embedding plan and an ADR. Batching, retry, and rate-limit handling are mandatory. The MVP embeds `DocumentChunk.text` verbatim; a contextual prefix is deferred.

**Failure behavior.** Provider failures are retried with backoff; exhausted retries leave chunks unindexed and visible as an ingestion backlog. A model version mismatch blocks query execution rather than silently mixing vector spaces.

**Status.** Implemented — `AzureOpenAIEmbeddingProvider` and batched ingestion/query embedding exist and are tested with doubles; live Azure remains unverified.

## 5. Retrieval Engine

**Responsibility.** Return a bounded, authorized candidate set for a query using lexical and dense retrieval, fused into a single ranking.

**Inputs.** Normalized query, detected language, identity and authorization context, candidate limits. The MVP has no client metadata filters; only implicit authorization and effective-date filters apply.

**Outputs.** Ranked candidates with chunk IDs, final relevance score, rank, and document metadata. Per-retriever scores/ranks and degraded flags are recorded in internal evaluation diagnostics where available; the `SearchProvider` contract does not expose them (Q2).

**Interfaces.** Query API; search index; metadata and ACL store.

**Design notes.** Lexical retrieval handles exact identifiers, procedure numbers, and Thai terms that embeddings represent poorly. Dense retrieval handles paraphrase and cross-language matching. The MVP uses Azure AI Search built-in hybrid RRF (`k=60`) over a derived Thai-segmented lexical field and dense vector per [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md). Authorization and effective-date filters are applied inside the query, not after the response. Per-retriever diagnostics are limited by the current contract.

**Failure behavior.** In the MVP, a query embedding failure degrades to lexical-only BM25 with the same filters; a semantic ranker failure falls back to RRF order; a search service failure raises a typed dependency error mapped to `503`, never an unfiltered search. Degradation is recorded internally because the current contract cannot set `RetrievedContext.degraded` from `SearchResult`.

**Status.** Implemented — `RetrievalOrchestrator`, authorization/effective-date filters, lexical normalization, and `AzureSearchProvider` exist; `RagService` currently calls `SearchProvider.search` directly (T-01), and live Azure is unverified.

## 6. Reranking

**Responsibility.** Improve the ordering of a small candidate set with a query-passage relevance model.

**Inputs.** Query, candidate passages, candidate limit, latency budget.

**Outputs.** Reordered candidates with rerank scores and a cutoff decision.

**Interfaces.** Reranker abstraction; retrieval engine.

**Design notes.** The MVP uses the Azure AI Search semantic ranker over the top 50 fused candidates with semantic configuration `aksara-semantic` and a configurable cutoff (`AKSARA_SEARCH_RERANK_MIN_SCORE`, default `2.0`), per [ADR-0005](../decisions/adr-0005-reranking-approach.md). The reranker must handle Thai-English mixed passages.

**Failure behavior.** Reranker timeout, unavailability, or partial response falls back to RRF order, applies no rerank threshold, and records internal degradation (`reranker_unavailable`); it does not drop authorization filtering.

**Status.** Implemented — semantic reranker configuration, cutoff, and RRF fallback live in `AzureSearchProvider`; live Azure semantic ranking is unverified.

## 7. RAG Orchestration

**Responsibility.** Turn authorized, ranked evidence into a generation request, enforce evidence sufficiency, and coordinate citation validation.

**Inputs.** Query, reranked candidates, conversation context if enabled, response policy, token and cost budgets.

**Outputs.** Generated answer or abstention; citation set; usage and cost record; trace spans.

**Interfaces.** Retrieval engine; answer generation; citation validation; observability.

**Design notes.** Context assembly respects a token budget and prefers diverse, non-duplicated passages. The prompt instructs the model to use only supplied evidence, to state when evidence is insufficient, and to cite passages by stable identifiers. Conversation history, if supported, is summarized and never treated as evidence. Streaming is optional and must preserve citation validation before completion is signaled.

**Failure behavior.** Insufficient evidence produces an abstention with a safe explanation, not a speculative answer. Generation provider failure produces a typed error mapped to `503 dependency_unavailable`; no ungrounded fallback is allowed. Citation validation failure withholds the entire answer and returns an abstained `Answer` with no citations per [ADR-0014](../decisions/adr-0014-rag-output-and-citation-contract.md).

**Status.** Implemented — `RagService` provides evidence checks, context assembly, generation, abstention, citation validation, and usage accounting; the default app requires an injected service until the production composition root is `Planned`.

## 8. Answer Generation

**Responsibility.** Invoke the selected language model with a controlled prompt and return text plus usage metadata.

**Inputs.** System policy, assembled context, user question, generation parameters, request correlation ID.

**Outputs.** Answer text or structured refusal; token usage; model identifier; finish reason.

**Interfaces.** Provider abstraction with a stable internal contract.

**Design notes.** Providers are interchangeable behind the abstraction. The prompt is versioned and evaluated. Temperature and maximum output tokens are set by policy, not by clients. Provider-side retention and training settings must be contractually addressed before production use.

**Failure behavior.** Timeouts, rate limits, and provider errors are retried within a bounded budget, then surfaced as a typed failure. The platform never substitutes an ungrounded model call to fill the gap.

**Status.** Implemented — the versioned `rag-v1` prompt and `AzureOpenAILLMProvider` adapter exist; live Azure model behavior is unverified.

## 9. Citation Validation

**Responsibility.** Ensure every citation in an answer refers to an authorized, retrieved chunk and that the cited passage supports the associated claim.

**Inputs.** Answer text, citation markers, retrieved evidence, authorization context.

**Outputs.** Validated citations with document title, version, section, and deep link; validation findings; final answer disposition.

**Interfaces.** RAG orchestration; metadata store; document storage.

**Design notes.** The MVP validates citation existence, membership in the supplied context, current authorization/state at response time, and structural claim-citation completeness deterministically. Runtime semantic entailment is deferred; support accuracy is measured by human review in evaluation per [ADR-0014](../decisions/adr-0014-rag-output-and-citation-contract.md) (Q10). Citations to deleted or superseded versions are withheld by the re-check; index-side lifecycle filtering is a contract gap (Q2).

**Failure behavior.** Any citation validation failure withholds the entire answer as `abstained` with no citations; a citation that fails authorization or state is treated as a security/audit event, not a formatting warning.

**Status.** Implemented — deterministic citation existence, provenance, authorization, state, and claim-label validation with withholding/abstention exist; semantic entailment and human review are `Planned`.

## 10. Identity and Authorization

**Responsibility.** Establish who is asking, what they may access, and whether each document operation is permitted.

**Inputs.** Identity token, requested action, resource identifiers, document ACL metadata, policy configuration.

**Outputs.** Authenticated principal, effective permissions, allow or deny decision, audit event.

**Interfaces.** OIDC-compatible identity provider; policy decision point; metadata store; retrieval and citation components.

**Design notes.** Authorization is deny-by-default. The MVP policy uses only contract fields: classifications `Internal`/`Confidential`/`Restricted`, `department`, and `roles`/`groups` derived from the validated token, per [ADR-0007](../decisions/adr-0007-document-authorization.md). There is no per-document ACL, explicit deny, site scope, tenant field, Graph lookup, or per-request permission cache in the MVP; site/ACL extensions are tracked in Q5. Policy decisions are made at query time against current metadata, with post-retrieval and citation-time re-checks. Administrative actions require separate privileges.

**Failure behavior.** If policy evaluation is unavailable, requests fail closed. If identity claims are incomplete, the request is rejected rather than treated as public.

**Status.** Implemented — RS256 JWT/JWKS resolver, route protection, deny-by-default read matrix, effective-date checks, and audit log events exist; live Entra ID verification and a fail-closed audit sink are `Planned`.

## 11. Evaluation

**Responsibility.** Measure retrieval, reranking, generation, grounding, citation, security, performance, and cost behavior against versioned datasets.

**Inputs.** Golden dataset, corpus snapshot, configuration under test, model and prompt versions.

**Outputs.** Per-query results, aggregate metrics, regression comparison, benchmark report, quality-gate decision.

**Interfaces.** Same public query interface used by clients plus server-side evaluation capture keyed by request ID; evaluation dataset store. The MVP has no public evaluation endpoint and no CI quality gate (ADR-0008).

**Design notes.** Evaluation runs against a pinned corpus and configuration. Results record dataset version, corpus version, prompt version, model versions, and code revision. Security cases are part of the same harness but reported separately. Details are in [../design/evaluation-framework.md](../design/evaluation-framework.md).

**Failure behavior.** A failed evaluation run is a release blocker, not a warning. Missing dataset versions invalidate comparison.

**Status.** In Progress — the offline harness, smoke dataset, metrics, replay, comparison, thresholds, inspection, and production-path fixture tests exist; release-gate dataset/corpus, production capture, human review, and automated release gates are `Planned`.

## 12. Observability

**Responsibility.** Collect traces, metrics, structured logs, audit events, and cost data, and make them correlatable.

**Inputs.** Instrumentation from every component; audit events; provider usage records.

**Outputs.** Traces by query ID; service and quality metrics; dashboards; alerts; cost attribution.

**Interfaces.** OpenTelemetry-compatible instrumentation; log pipeline; metrics backend; audit sink.

**Design notes.** Telemetry excludes document content, query text, and personal data by default. Audit events are separate, access-controlled, and retained per policy. Cost is attributed per query, stage, and model. Details are in [../design/observability-and-cost.md](../design/observability-and-cost.md).

**Failure behavior.** Telemetry loss must not fail user requests; instrumentation is non-blocking and sampled. Audit loss is treated as a security incident.

**Status.** In Progress — structured JSON logs with redaction, OpenTelemetry traces/metrics, token/cost tracking, and content-free audit events exist; dashboards, alerting, a fail-closed audit sink, and Langfuse wiring are `Planned`.

## Related Documents

- [System overview](system-overview.md)
- [Data flow](data-flow.md)
- [Design documents](../design/README.md)
- [Functional requirements](../requirements/functional-requirements.md)
