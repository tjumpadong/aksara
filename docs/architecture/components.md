# Components

## Purpose

This document defines the major components of Aksara, their responsibilities, interfaces, and failure behavior. Components are logical boundaries, not deployment units; several may be packaged into one service if a later ADR justifies it.

All components are `Planned`. Nothing in this document exists in code.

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

**Design notes.** Uploads are validated for type, size, and structural integrity before storage. Each submission creates a new version rather than overwriting the previous one. Idempotency keys prevent duplicate versions from retried submissions. Malware scanning is a required gate before processing; its implementation is TBD.

**Failure behavior.** A validation failure returns a structured error and stores nothing retrievable. A queue failure leaves the version in `pending` state and is retried. A partially stored upload is cleaned up by a reconciliation job.

**Status.** Planned.

## 2. Document Storage

**Responsibility.** Persist original documents and derived artifacts with content integrity and lifecycle metadata.

**Inputs.** Validated uploads; processed text, tables, and structural metadata.

**Outputs.** Retrievable source objects; extracted content addressed by document version; checksums.

**Interfaces.** Object storage abstraction; metadata store for pointers and checksums.

**Design notes.** Source documents are immutable per version. Derived artifacts are rebuildable and can be regenerated from source plus processing version. Storage keys are opaque and never expose titles or personal names. Encryption at rest is required.

**Failure behavior.** Write failures are retried with idempotent keys. A checksum mismatch quarantines the version and raises an operational alert.

**Status.** Planned.

## 3. Processing and Chunking

**Responsibility.** Turn a stored document into well-bounded, provenance-rich chunks suitable for retrieval.

**Inputs.** Source document, content type, declared language, document metadata.

**Outputs.** Normalized text, structural outline, detected language per section, chunks with document ID, version, section path, page or offset, and token counts.

**Interfaces.** Queue consumer; processing pipeline stages; metadata writer.

**Design notes.** Processing includes text extraction, Unicode normalization, whitespace repair, language detection, Thai word segmentation where appropriate, and structure-aware chunking. Headings and procedure numbering are preserved in chunk metadata. Tables are handled explicitly rather than flattened blindly. Chunk size and overlap are TBD pending evaluation.

**Failure behavior.** Unsupported formats fail with a typed error and are excluded from the index. Extraction that yields insufficient text is flagged for administrator review. Processing is idempotent per `(document_id, version, pipeline_version)`.

**Status.** Planned.

## 4. Embedding Generation

**Responsibility.** Produce vector representations for chunks and queries using a consistent, versioned embedding model.

**Inputs.** Chunk text; query text; model identifier and version.

**Outputs.** Vectors with model metadata and normalization policy.

**Interfaces.** Embedding provider abstraction; batch endpoint for ingestion; low-latency endpoint for queries.

**Design notes.** Chunk and query embeddings must use the same model and preprocessing. Model changes require a full re-embedding plan and an ADR. Batching, retry, and rate-limit handling are mandatory. Embedding text may include a short contextual prefix if evaluation shows a benefit.

**Failure behavior.** Provider failures are retried with backoff; exhausted retries leave chunks unindexed and visible as an ingestion backlog. A model version mismatch blocks query execution rather than silently mixing vector spaces.

**Status.** Planned.

## 5. Retrieval Engine

**Responsibility.** Return a bounded, authorized candidate set for a query using lexical and dense retrieval, fused into a single ranking.

**Inputs.** Normalized query, detected language, identity and authorization context, filters (document type, date, department), candidate limits.

**Outputs.** Ranked candidates with chunk IDs, scores per retriever, fused score, and document metadata.

**Interfaces.** Query API; search index; metadata and ACL store.

**Design notes.** Lexical retrieval handles exact identifiers, procedure numbers, and Thai terms that embeddings represent poorly. Dense retrieval handles paraphrase and cross-language matching. Fusion uses a documented method such as reciprocal rank fusion. Authorization filters are applied inside the query, not after the response. The engine exposes per-retriever diagnostics for evaluation.

**Failure behavior.** If one retriever fails, the engine can return degraded results from the other and mark the response as degraded. If both fail, it returns a typed dependency error; it never falls back to an unfiltered search.

**Status.** Planned.

## 6. Reranking

**Responsibility.** Improve the ordering of a small candidate set with a query-passage relevance model.

**Inputs.** Query, candidate passages, candidate limit, latency budget.

**Outputs.** Reordered candidates with rerank scores and a cutoff decision.

**Interfaces.** Reranker abstraction; retrieval engine.

**Design notes.** Reranking is applied to a bounded candidate set to control latency and cost. Documents below a relevance threshold are excluded from generation context. The reranker must handle Thai-English mixed passages. Whether reranking is always on or conditional is TBD.

**Failure behavior.** Reranker timeout or unavailability falls back to the fused retrieval order and records a degradation flag. It does not drop authorization filtering.

**Status.** Planned.

## 7. RAG Orchestration

**Responsibility.** Turn authorized, ranked evidence into a generation request, enforce evidence sufficiency, and coordinate citation validation.

**Inputs.** Query, reranked candidates, conversation context if enabled, response policy, token and cost budgets.

**Outputs.** Generated answer or abstention; citation set; usage and cost record; trace spans.

**Interfaces.** Retrieval engine; answer generation; citation validation; observability.

**Design notes.** Context assembly respects a token budget and prefers diverse, non-duplicated passages. The prompt instructs the model to use only supplied evidence, to state when evidence is insufficient, and to cite passages by stable identifiers. Conversation history, if supported, is summarized and never treated as evidence. Streaming is optional and must preserve citation validation before completion is signaled.

**Failure behavior.** Insufficient evidence produces an abstention with suggested next steps, not a speculative answer. Generation failure produces a typed error and a degraded response path. Citation validation failure withholds the answer or returns it with an explicit validation warning, per policy to be decided.

**Status.** Planned.

## 8. Answer Generation

**Responsibility.** Invoke the selected language model with a controlled prompt and return text plus usage metadata.

**Inputs.** System policy, assembled context, user question, generation parameters, request correlation ID.

**Outputs.** Answer text or structured refusal; token usage; model identifier; finish reason.

**Interfaces.** Provider abstraction with a stable internal contract.

**Design notes.** Providers are interchangeable behind the abstraction. The prompt is versioned and evaluated. Temperature and maximum output tokens are set by policy, not by clients. Provider-side retention and training settings must be contractually addressed before production use.

**Failure behavior.** Timeouts, rate limits, and provider errors are retried within a bounded budget, then surfaced as a typed failure. The platform never substitutes an ungrounded model call to fill the gap.

**Status.** Planned.

## 9. Citation Validation

**Responsibility.** Ensure every citation in an answer refers to an authorized, retrieved chunk and that the cited passage supports the associated claim.

**Inputs.** Answer text, citation markers, retrieved evidence, authorization context.

**Outputs.** Validated citations with document title, version, section, and deep link; validation findings; final answer disposition.

**Interfaces.** RAG orchestration; metadata store; document storage.

**Design notes.** Validation checks citation existence, membership in the retrieved set, authorization at response time, and claim-level support. Claim support may use a deterministic check, a model-assisted check, or a hybrid; the choice is TBD and must be evaluated. Citations to deleted or superseded versions are flagged.

**Failure behavior.** Invalid citations are removed or the answer is withheld according to policy. A citation that fails authorization is treated as a security event, not a formatting error.

**Status.** Planned.

## 10. Identity and Authorization

**Responsibility.** Establish who is asking, what they may access, and whether each document operation is permitted.

**Inputs.** Identity token, requested action, resource identifiers, document ACL metadata, policy configuration.

**Outputs.** Authenticated principal, effective permissions, allow or deny decision, audit event.

**Interfaces.** OIDC-compatible identity provider; policy decision point; metadata store; retrieval and citation components.

**Design notes.** Authorization is deny-by-default. Document ACLs combine classification, department, role, and site scope. Group membership is resolved from the identity provider and cached with a short TTL. Policy decisions are made at query time against current metadata, with a post-retrieval re-check. Administrative actions require separate privileges. Details are in [../design/authorization-model.md](../design/authorization-model.md).

**Failure behavior.** If policy evaluation is unavailable, requests fail closed. If identity claims are incomplete, the request is rejected rather than treated as public.

**Status.** Planned.

## 11. Evaluation

**Responsibility.** Measure retrieval, reranking, generation, grounding, citation, security, performance, and cost behavior against versioned datasets.

**Inputs.** Golden dataset, corpus snapshot, configuration under test, model and prompt versions.

**Outputs.** Per-query results, aggregate metrics, regression comparison, benchmark report, quality-gate decision.

**Interfaces.** Same public query interface used by clients; evaluation dataset store; CI integration point.

**Design notes.** Evaluation runs against a pinned corpus and configuration. Results record dataset version, corpus version, prompt version, model versions, and code revision. Security cases are part of the same harness but reported separately. Details are in [../design/evaluation-framework.md](../design/evaluation-framework.md).

**Failure behavior.** A failed evaluation run is a release blocker, not a warning. Missing dataset versions invalidate comparison.

**Status.** Planned.

## 12. Observability

**Responsibility.** Collect traces, metrics, structured logs, audit events, and cost data, and make them correlatable.

**Inputs.** Instrumentation from every component; audit events; provider usage records.

**Outputs.** Traces by query ID; service and quality metrics; dashboards; alerts; cost attribution.

**Interfaces.** OpenTelemetry-compatible instrumentation; log pipeline; metrics backend; audit sink.

**Design notes.** Telemetry excludes document content, query text, and personal data by default. Audit events are separate, access-controlled, and retained per policy. Cost is attributed per query, stage, and model. Details are in [../design/observability-and-cost.md](../design/observability-and-cost.md).

**Failure behavior.** Telemetry loss must not fail user requests; instrumentation is non-blocking and sampled. Audit loss is treated as a security incident.

**Status.** Planned.

## Related Documents

- [System overview](system-overview.md)
- [Data flow](data-flow.md)
- [Design documents](../design/README.md)
- [Functional requirements](../requirements/functional-requirements.md)
