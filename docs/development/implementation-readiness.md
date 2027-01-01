# MVP Implementation Readiness

## Purpose

This document records the pre-implementation review of the merged Aksara repository at commit `dff8e81` (decisions/specifications) including the contract, test-foundation, and platform commits merged before it. It states the confirmed MVP boundary, accepted technology decisions, existing and missing interfaces, component dependencies, conflicts, workstream boundaries, and the readiness verdict.

No application code, shared contract, existing test, or fixture is changed by this review. Documentation-only corrections were made where non-authoritative documents contradicted the accepted ADRs, contracts, or specifications.

## Readiness Status

**Blocked**

The shared contracts, domain models, API schemas, existing interface protocols, fixtures, and mock adapters are internally consistent and the baseline quality checks pass. However, several interfaces and decisions required by the accepted MVP specifications are absent or ambiguous, and at least one requires a shared-contract extension. The affected implementation workstreams must not start until the items in [Blocking open items](#blocking-open-items) are reviewed and resolved by a human owner.

What is verified today:

| Check | Command | Result |
|---|---|---|
| Formatting | `uv run ruff format --check .` | Pass (125 files already formatted) |
| Lint | `uv run ruff check .` | Pass |
| Type checking | `uv run mypy` | Pass (50 source files) |
| Tests | `uv run pytest -q` | Pass (112 tests) |

The source tree contains only the baseline FastAPI health application, shared contracts, and test foundation. Ingestion, retrieval, generation, authorization, evaluation, and persistence adapters remain `Planned`.

> **Implementation update after this review.** Subsequent PRs implemented work inside these boundaries without expanding shared contracts: the `AKSARA_*` settings with startup validation (WS-7), common API error envelopes and an interim application-level `GET /ready` probe outside the shared API contract (Q12), the ingestion pipeline and retrieval engine, the offline evaluation harness with comparison/thresholds/inspection, grounded generation, PostgreSQL `DocumentRepository`/`DocumentChunkRepository` adapters with versioned migrations (part of WS-5), RS256 JWT/JWKS authentication with route protection, the production `POST /api/v1/questions` route, the `GET /api/v1/documents/{document_id}` status route, observability metrics/traces, and the mock-provider benchmark harness. B1, B2, and B6 remain open: the repository adapter adds no lifecycle sweep queries, storage, queue, idempotency, audit, or evaluation capture ports; there is still no HTTP upload route (`POST /api/v1/documents`) and no production composition root for the RAG service/providers (authenticated questions return `503` in the default app); live Azure, Entra, PostgreSQL, and Docker verification were not performed in the documentation environment. The historical readiness verdict stays **Blocked** for the affected workstreams until the blocking items are resolved; for current status and evidence see [Known limitations](mvp-limitations.md) and [MVP evidence](mvp-evidence.md).

## Confirmed MVP Scope

Authority order for implementation: shared contracts in [`docs/contracts`](../contracts/README.md) and `src/aksara/domain/` + `src/aksara/api/` first; accepted ADRs next; [`docs/specifications`](../specifications/README.md) next; broader architecture and design documents describe the target platform where they differ.

### Supported inputs and metadata

| Area | Confirmed MVP behavior |
|---|---|
| Formats | `pdf` (text-extractable PDF only) and `txt` (strict UTF-8 with optional BOM). DOCX, HTML, Markdown, images, and scanned/OCR PDFs are excluded. |
| Languages | `th`, `en`, `mixed` for documents, chunks, queries, and answers. No automatic translation, transliteration, or query rewriting. |
| Classifications | `Internal`, `Confidential`, `Restricted`. `Public` is not part of the MVP contract and must be rejected. |
| Metadata | Strict `DocumentMetadata`: `title`, `owner`, `department`, `classification`, `language`, `effective_from`, optional `effective_to`, `source_reference`. Unknown fields rejected. Immutable per version. |
| Upload limits | Maximum `26,214,400` bytes (25 MiB). Required multipart `file` and `metadata`; optional `Idempotency-Key` of 1–128 chars matching `[A-Za-z0-9._-]`. |
| File validation | Media type `application/pdf` or `text/plain`; invalid uploads return synchronous `4xx` errors and never become retrievable. |
| Effective dates | Inclusive calendar dates in `AKSARA_BUSINESS_TIMEZONE` (default `Asia/Bangkok`): effective when `effective_from <= today <= effective_to` or `effective_to` is null. |

### Included workflows

| Operation | Contract | Behavior |
|---|---|---|
| Liveness | `GET /health` | Existing anonymous `HealthResponse`; unchanged. |
| Upload | `POST /api/v1/documents` | Bearer token with `knowledge_admin` (or configured ingestion role); validate metadata/file/idempotency; persist source and `stored` version; publish queue message; return `202 Accepted` `DocumentUploadResponse`. |
| Status | `GET /api/v1/documents/{document_id}` | Bearer token and read-matrix eligibility; return `200 OK` `DocumentStatusResponse` for the latest version; no existence leakage. |
| Question | `POST /api/v1/questions` | Bearer token with a query role; synchronous retrieval, authorization, context assembly, grounded generation, citation validation; return `200 OK` `Answer` (`answered` or `abstained`). |
| Evaluation | Offline only | Versioned synthetic golden dataset and deterministic Python harness through the question API; server-side evaluation capture keyed by `X-Request-ID`; no public evaluation endpoint. |

### Explicitly excluded from the MVP

DOCX/HTML/Markdown; OCR/scanned PDFs; malware scanning and quarantine; update/archive/restore/delete/reindex HTTP APIs (internal semantics only); bulk ingestion/source connectors; client query metadata filters and document type; per-document ACL fields, explicit deny, site scope, and tenant isolation; multi-turn conversation and streaming; admin/evaluation UI; automated CI quality/security gates; `/ready`; `Public` classification; deep-link document viewer (only absolute `http(s)` `source_reference` becomes `Citation.deep_link`); query rewrite/translation/synonym maps; dashboards, alerting, and feedback capture. These exclusions are recorded in [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md), [MVP scope specification](../specifications/mvp-scope.md), and [open questions](../decisions/open-questions.md).

## Confirmed Technology Decisions

Only decisions recorded in accepted ADRs are listed. No new technology choice is made by this review.

| Layer | Accepted decision | Source |
|---|---|---|
| Language and API | Python 3.12, FastAPI, uv, Ruff, mypy strict, pytest; Docker; GitHub Actions CI; AKS; OpenTofu; Azure Container Registry | [ADR-0011](../decisions/adr-0011-azure-technology-stack.md), [coding standards](coding-standards.md) |
| LLM | Azure OpenAI chat; prompt version `rag-v1`; `temperature=0`; `max_output_tokens=800` default; JSON-in-text output contract | ADR-0011, [ADR-0014](../decisions/adr-0014-rag-output-and-citation-contract.md) |
| Embeddings | Azure OpenAI `text-embedding-3-large` default; `3072` dimensions pinned by configuration; same model/preprocessing for chunks and queries; ingestion batch default `32` | ADR-0011, ADR-0004, [ingestion specification](../specifications/ingestion.md) |
| Search | Azure AI Search hybrid retrieval: BM25 over derived Thai-segmented lexical field plus dense HNSW cosine vector, built-in RRF (`k=60`), top-50 candidates, semantic configuration `aksara-semantic`, semantic reranker cutoff default `2.0` | [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md), [ADR-0005](../decisions/adr-0005-reranking-approach.md), [retrieval specification](../specifications/retrieval.md) |
| Thai NLP and tokenization | PyThaiNLP `newmm` for lexical indexing/query normalization; `cl100k_base` token counter; Unicode NFC | [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md) |
| Chunking | Deterministic block accumulation; `max_tokens=500`, `overlap_tokens=0`; never spans documents, versions, or pages; heuristic heading/`section_path` detection; deterministic `chunk_id`; `pipeline_version=mvp-1` | ADR-0003, ingestion specification |
| Parsing | Azure Document Intelligence `prebuilt-layout` for PDFs flattened to page text in reading order; local strict UTF-8 decode/normalization for TXT; no OCR | ADR-0011, ADR-0013, ingestion specification |
| Persistence | PostgreSQL Flexible Server for documents/versions/metadata; Azure Blob Storage for immutable source objects | ADR-0011, [ADR-0013](../decisions/adr-0013-ingestion-lifecycle-and-metadata.md) |
| Queue and workers | Azure Service Bus ingestion queue with bounded retries, exponential backoff/jitter, dead-lettering, and reconciliation/activation sweeps | ADR-0011, ADR-0013, ingestion specification |
| Identity and authorization | Microsoft Entra ID bearer JWTs validated via JWKS/issuer/audience/expiry; deny-by-default classification + department + role/group policy; no permission cache; post-retrieval and citation re-checks; no Graph overage lookup (`403 incomplete_identity_claims`) | [ADR-0007](../decisions/adr-0007-document-authorization.md), [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md), [security specification](../specifications/security.md) |
| Secrets and telemetry | Workload identity + Azure Key Vault; no application API keys; structured JSON logs and OpenTelemetry to Azure Monitor; Langfuse for LLM monitoring; separate fail-closed audit sink | ADR-0011, ADR-0015, [operations specification](../specifications/operations-and-configuration.md) |
| RAG and citations | Evidence-only `rag-v1` prompt; max 8 passages / 6,000 context tokens; deterministic citation existence, membership, authorization/state, and claim-citation completeness; any validation failure withholds the whole answer as `abstained` with no citations; semantic support measured by human evaluation | ADR-0014, [RAG specification](../specifications/rag-and-citations.md) |
| Evaluation | Offline Python harness; synthetic dataset v1 with at least 320 quality queries and 80 security cases; metrics and hard gates defined; retrieval profiles selected by server config; no CI gate automation in MVP | [ADR-0008](../decisions/adr-0008-evaluation-framework.md), [evaluation specification](../specifications/evaluation.md) |

## Required Interfaces and Locations

### Existing shared contracts

| Location | Contract surface |
|---|---|
| `src/aksara/domain/enums.py` | `DocumentFormat`, `DocumentLanguage`, `Classification`, `DocumentStatus`, `AnswerDisposition` |
| `src/aksara/domain/models.py` | `VersionFailure`, `DocumentMetadata`, `Document`, `DocumentVersion`, `DocumentChunk`, `UserContext`, `SearchResult`, `RetrievedContext`, `Citation`, `Answer` and validation invariants |
| `src/aksara/domain/errors.py` | `AksaraError` hierarchy with stable codes for parser, repository, embedding, search, LLM, and citation failures |
| `src/aksara/api/schemas.py` | `DocumentUploadResponse`, `DocumentStatusResponse`, `QuestionRequest` |
| `src/aksara/api/errors.py` | `ErrorCode`, `FieldError`, `ErrorDetail`, `ErrorResponse` |
| `src/aksara/interfaces/parser.py` | `DocumentParser.parse(ParseRequest) -> ParsedDocument`; `ParseRequest`, `ParsedPage`, `ParsedDocument` |
| `src/aksara/interfaces/chunker.py` | `TextChunker.chunk(ChunkingRequest) -> list[DocumentChunk]`; `ChunkingRequest` |
| `src/aksara/interfaces/embeddings.py` | `EmbeddingProvider.embed(Sequence[str]) -> EmbeddingResult`; `EmbeddingResult` |
| `src/aksara/interfaces/repository.py` | `DocumentRepository`: `create_document`, `get_document`, `create_version`, `get_version`, `get_latest_version`, `update_version_status` |
| `src/aksara/interfaces/search.py` | `SearchProvider`: `index_chunks`, `search`; `SearchQuery`, `IndexedChunk` |
| `src/aksara/interfaces/llm.py` | `LLMProvider.generate(LLMRequest) -> LLMResponse`; `LLMMessage`, `FinishReason`, `LLMRequest`, `LLMResponse` |
| `src/aksara/config.py`, `main.py`, `middleware.py`, `telemetry.py` | Existing settings, app factory, request-ID middleware, JSON logging/OTel bootstrap |
| `docs/contracts/*.md` | Normative explanations of the above plus API, flows, and repository layout |

### Missing interfaces and models required by the specifications

These do not exist in the shared contracts today. They are needed by multiple workstreams and must be agreed before parallel implementation proceeds. Locations under `src/aksara/interfaces/` are proposed placements consistent with the existing layout; adding a shared protocol or model is a contract change requiring human review.

| Missing interface/model | Needed by | Proposed location | Readiness impact |
|---|---|---|---|
| Document source storage port (write/read/delete immutable source bytes) plus source-key convention and linkage to a version | API upload, ingestion worker, deletion semantics | New protocol in `src/aksara/interfaces/`; adapter in `providers/` or `repositories/` | **Blocking.** `DocumentVersion` has no source key field and no key convention is specified; the queue message carries only IDs, so the worker cannot locate bytes by contract. |
| Ingestion queue port and job message schema (publish, consume, ack/abandon, dead-letter, retry attempt persistence, reconciliation) | API upload, worker, sweeps | New protocol/model in `src/aksara/interfaces/`; Service Bus adapter in `providers/`/`repositories/` | **Blocking.** The spec fixes only three message fields and says attempts persist with the job; no port, message model, or attempt storage is defined. |
| Idempotency store port and record shape (key, canonical payload hash, stored response identity, atomic replay/conflict check) | Upload API | New protocol in `src/aksara/interfaces/`; PostgreSQL adapter in `repositories/` | **Blocking.** Required for `Idempotency-Key` `202` replay and `409 conflict`; not represented in `DocumentRepository`. |
| Lifecycle repository query and transition operations (claim/transition with expected status; list stored older than threshold; list indexed due for activation; list active expired or superseded) | Ingestion worker, reconciliation sweep, activation sweep | Extension to `DocumentRepository` (or separately approved lifecycle port) in `src/aksara/interfaces/` | **Blocking shared-contract extension.** Existing protocol has only point lookups by ID. Future-effective activation, expiry archival, and reconciliation cannot be implemented through the contract. Also clarifies `update_version_status` `None` field semantics and atomic transition validation. |
| Audit sink port and audit event model (append-only, fail-closed, required fields/events, access control) | Auth edge, API authorization, upload/status transitions, retrieval/post-check/citation, evaluation | New protocol in `src/aksara/interfaces/`; concrete sink location is undecided | **Blocking decision and interface.** ADR-0015 requires a separate fail-closed audit sink but selects no storage technology, retention, or interface. |
| Authentication/JWKS verifier, claim-mapping configuration, and authorization policy compiler/oracle | API edge, retrieval filter, post-retrieval check, citation check, security tests | New internal module (for example `src/aksara/security/` or `src/aksara/auth/`); policy compiler shared with search adapter | **Blocking interface/config.** No such modules exist; role/group policy names, JWKS fetch/cache configuration, signing-algorithm setting, and policy version/hash representation are unspecified. |
| Evaluation capture store/model and evaluation-only access path (request ID, retrieved candidate IDs/ranks/scores, degraded flags, stage timings, filter hash; retention/access) | Query orchestration, search adapter, evaluation harness | New module/interface and access-controlled store; package location not reserved in `docs/contracts/README.md` | **Blocking for evaluation.** `SearchProvider` returns only `list[SearchResult]`; degraded flags and per-stage diagnostics have no interface path (Q2 gap), and storage/retention is open question Q11. |
| Search index administration and identity metadata (index creation/schema/semantic configuration, embedding model/dimensions and tokenizer config version verification) | Search adapter, ingestion indexing, evaluation provenance | Concrete adapter-owned schema/bootstrap in `providers/`; identity metadata check interface | **Blocking decision.** `IndexedChunk` carries `embedding_model_id` but no tokenizer config version or lifecycle status; no contract operation ensures an index with the required semantic/vector schema exists. |

Existing contracts remain sufficient for pure domain logic, API schema validation, error envelopes, citation mapping helpers, and the parser/chunker/embedding/LLM boundaries against fakes. Search lifecycle status/removal and degraded-flag propagation remain contract gaps (Q2); they do not block the upload-only MVP core path, but they prevent index-side lifecycle filtering and full evaluation diagnostics.

## Dependency Relationships

```mermaid
flowchart TD
    CFG["Config, telemetry, identity settings"] --> API["API edge: auth, upload/status/question routes"]
    CFG --> WORKER["Ingestion worker and sweeps"]
    CFG --> QUERY["Query orchestration"]
    CFG --> EVAL["Offline evaluation harness"]
    AUDIT["Audit sink (missing interface)"] --> API
    AUDIT --> WORKER
    AUDIT --> QUERY
    PORTS["Storage, queue, idempotency, lifecycle ports (missing/blocked)"] --> API
    PORTS --> WORKER
    API --> POLICY["Policy compiler + JWT verifier"]
    API --> REPO["DocumentRepository (PostgreSQL adapter)"]
    API --> SEARCH["SearchProvider (Azure AI Search adapter)"]
    WORKER --> REPO
    WORKER --> PARSER["DocumentParser (Document Intelligence/TXT)"]
    WORKER --> CHUNKER["TextChunker (production implementation)"]
    WORKER --> EMBED["EmbeddingProvider (Azure OpenAI)"]
    WORKER --> SEARCH
    QUERY --> SEARCH
    QUERY --> REPO
    QUERY --> POLICY
    QUERY --> RAG["Context assembly, prompt, citation validation"]
    RAG --> LLM["LLMProvider (Azure OpenAI)"]
    RAG --> REPO
    EVAL --> API
    EVAL --> CAPTURE["Evaluation capture store (missing interface)"]
    SEARCH --> EMBED
    SEARCH --> POLICY
    SEARCH --> INDEX["Azure AI Search index schema/metadata"]
```

Key dependency rules:

- **Frozen contracts first.** Every workstream reads `src/aksara/domain/` and `src/aksara/interfaces/`; vendor SDK types stay behind adapters and out of domain/API contract modules.
- **API upload depends on** authentication/authorization, upload validation, idempotency store, blob storage, `DocumentRepository.create_document`, and queue publication. It does not call the parser/chunker/embedder synchronously.
- **Ingestion worker depends on** queue delivery, storage read/hash verification, `DocumentRepository` reads and lifecycle transitions, `DocumentParser`, `TextChunker`, `EmbeddingProvider`, and `SearchProvider.index_chunks`. Sweeps depend on the missing lifecycle query operations.
- **Query path depends on** authentication/authorization, `SearchProvider.search` (which internally depends on embedding provider and policy compiler), `DocumentRepository` post-retrieval and citation re-checks, context assembly/citation validation, and `LLMProvider.generate`. Search failure maps to `503 dependency_unavailable`; no unfiltered or ungrounded fallback exists.
- **Retrieval adapter depends on** the policy compiler and index identity metadata; it must reject mismatched embedding/tokenizer configuration and fail closed when the authorization predicate cannot be built.
- **Search/retrieval behavior is coupled to ingestion output:** index fields, chunk IDs, pipeline version, embedding model/dimensions, and tokenizer config must be shared configuration and provenance, not duplicated constants.
- **Evaluation depends on** the production question API, `X-Request-ID` correlation, server-side capture, pinned synthetic dataset/corpus, and versioned metric code. It must not depend on private implementation shortcuts or change the public API.
- **Platform/config workstream is a shared prerequisite:** existing settings are preserved; the new `AKSARA_*` settings listed in [operations specification](../specifications/operations-and-configuration.md#required-mvp-settings-to-add-implementation-pr) must be added by the implementing PRs, with startup validation and no insecure fallbacks.

## Missing or Conflicting Decisions

### Blocking open items

| ID | Issue | Why it blocks / affected workstream | Required action before implementation |
|---|---|---|---|
| B1 | `DocumentRepository` has no lifecycle query/enumeration methods for reconciliation and activation/expiry/supersession sweeps; `update_version_status` cannot distinguish “leave unchanged” from “clear” for `indexed_at`/`failure` and has no atomic expected-status guard. The in-memory fake also permits arbitrary transitions while [ingestion specification](../specifications/ingestion.md#lifecycle-statuses) requires allowed-transition enforcement. | Ingestion worker/sweeps and repository adapter cannot implement specified lifecycle behavior against the contract; race/redelivery safety is not expressible. | Approve a shared-contract extension (or separate lifecycle port) defining sweep queries and transition semantics; decide whether transition validation belongs in repository or orchestration. |
| B2 | Missing shared ports/models for source storage (including source-key convention), ingestion queue/job payload and retry metadata, idempotency store, and fail-closed audit sink. | API upload, ingestion worker, persistence, and security workstreams cannot implement independently without inventing cross-boundary interfaces; audit technology/storage is not selected in any accepted ADR. | Approve interface definitions and locations; choose audit sink implementation/retention or explicitly narrow the MVP requirement before coding. |
| B3 | PDF validation split between synchronous API boundary and asynchronous parser is ambiguous: the scope document allows `422 validation_failed` at the boundary or async `malformed_document`/`empty_document`, while the ingestion spec also requires pre-storage structural checks and the parser spec lists encrypted/malformed/empty errors as asynchronous failures. | API/parser implementations can disagree on status code, whether a version is persisted, and duplicate validation logic. | Decide the exact synchronous structural check set and the exact async failure set (encrypted, corrupt, image-only, no extractable text), and record it in the contracts/specification. |
| B4 | Required dependencies are not declared: `tiktoken` (or another pinned `cl100k_base` token counter) is absent from `pyproject.toml`/`uv.lock`; JWT/JWKS verification has no direct declared library (PyJWT appears only transitively) and no JWKS HTTP/cache dependency decision; OpenAI/Azure SDK usage and Langfuse wiring are not yet encapsulated behind adapters. | Chunker, token budgets, and auth edge cannot implement the accepted tokenizer/JWT decisions without adding dependencies; AGENTS §7 requires dependency justification/approval. | Approve dependency additions/selection and record them in the implementing PR/ADR as required; do not silently rely on transitive packages. |
| B5 | Role/group policy names and configurable claim/policy settings are unspecified in `Settings`/operations spec: configured ingestion role, query roles, restricted reader role/group, and policy version/hash are only default logical names in prose. | Authorization compiler, API edge, search filter, and security tests may diverge; token claims are contract fields but role semantics are not centralized. | Define configuration names/defaults and a single policy module contract shared by API and retrieval. |
| B6 | Evaluation capture storage and retention is open question Q11; no capture model/interface or access-control mechanism exists. The minimum golden dataset/corpus (320 quality queries, 80 security cases, 500-document corpus) is not present yet. | Evaluation workstream cannot finalize metrics/gates or capture joins; security/quality gate evidence is blocked. | Decide capture/report storage and retention (Q11) and approve the capture interface/model; then create dataset/corpus as implementation work. |
| B7 | Search index bootstrap and identity verification are undefined: no contract/operation creates the index with semantic/vector configuration, stores/verifies tokenizer config version, or verifies `embedding_model_id`/dimensions before serving; `SearchProvider` has no diagnostics/degraded return and `IndexedChunk` has no lifecycle status (Q2). | Search adapter, ingestion indexing, and evaluation provenance cannot agree on index schema/initialization or capture degraded flags. | Approve adapter-owned index bootstrap/metadata convention or a contract extension; decide how evaluation capture obtains degraded flags without changing `SearchResult`. |
| B8 | Status endpoint authorization for non-active/future-dated versions is ambiguous: `mvp-scope` says caller allowed to read the document, while security/ADR-0007 matrix emphasizes “effective/current record” and read eligibility. | API/status implementation could leak non-active metadata or deny uploaders/operators incorrectly. | Specify status visibility for `stored`/`processing`/`failed`/`indexed`/future-effective versions for read-matrix and uploader roles. |

### Non-blocking documented gaps and exclusions

The following are already recorded in [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md), [MVP decision summary](../decisions/mvp-decision-summary.md#contract-conflicts-and-gaps), and [open questions](../decisions/open-questions.md). They are not permission to expand MVP scope or alter contracts during implementation:

- Q1 malware scanning; Q2 search lifecycle status/removal/degraded contract; Q3 update/archive/delete/reindex HTTP APIs; Q4 metadata filters/document type; Q5 per-document ACL/explicit deny/site/tenant; Q6 Entra overage/production app registrations and exact role/group claims (MVP denies incomplete claims); Q7 OCR/additional formats/layout tree; Q8 exact model versions/capacities/region/cost budgets; Q9 reranker cutoff calibration; Q10 runtime semantic entailment and conflict verification; Q11 evaluation storage/CI gates (capture portion is blocking above); Q12 readiness endpoint.
- Accepted contract conflicts that remain unchanged: formats narrowed to PDF/TXT, no malware scan, no update/delete/reindex API, search contract lacks lifecycle status/removal and degradation propagation, no client filters/document type, limited ACL fields, `ParsedDocument` lacks layout tree, no public evaluation/diagnostics API, no readiness endpoint, no warning/abstention-reason fields, semantic support human-evaluated, no multi-turn/streaming.
- `DocumentVersion`/`Document` have no source object key; `Citation.deep_link` is populated only from an absolute `http(s)` `source_reference`; effective dates are inclusive in business timezone; single-tenant models have no tenant field.

### Existing test, fixture, and fake observations

The test foundation is useful and contracts-consistent, but these limitations must be accounted for by implementation PRs without modifying existing tests/fixtures:

- `tests/fakes/repository.py` stores lifecycle updates mechanically and does not enforce the allowed transition table; `tests/test_retrieval.py` exercises `stored -> failed` and `failed -> active` directly against the fake. Production transition enforcement must be added in the chosen layer and covered by new tests; existing tests stay untouched.
- `MockDocumentParser` validates only a non-empty PDF `%PDF-` header and requires registered PDF output; it does not validate trailer/EOF, encryption, page count, or extractable text. Production parser/API structural checks need new fixtures/tests (do not alter existing fixtures).
- `ReferenceTextChunker` is a provisional test implementation: whitespace token counts instead of `cl100k_base`, `overlap_tokens=0` only, no sentence-boundary or trailing-merge parity, and flattened table text. Production `TextChunker` needs new tests against the ADR-0003 rules rather than changing the reference or existing assertions.
- `MockSearchProvider` defaults to allow-all and applies an in-memory callback; security tests must supply a production-equivalent policy oracle as documented in `tests/fixtures/README.md`. It does not model Azure AI Search indexing/semantic ranker/metadata.
- `MockEmbeddingProvider` defaults to 8 dimensions and `fake-embedding-v1`; fixtures use 4-dimensional vectors. Production config/defaults are 3072 dimensions/`text-embedding-3-large`; fakes are intentionally test-only.
- Reference helpers are provisional (`assess_evidence` default max 5 vs production 8 passages/6,000 tokens; fixture relevance threshold 0–1 vs production reranker score 0–4). They are not production contracts.
- No tests exist yet for API upload/status/question routes, JWT/JWKS/policy matrix, ingestion worker/retries/idempotency/sweeps, PostgreSQL/blob/queue adapters, Azure Search adapter, full RAG orchestration/citation withholding, or evaluation harness/gates. Planned suites are listed in [tests/README.md](../../tests/README.md).

### Documentation inconsistencies resolved in this change

Target/architecture and stale baseline documents contained statements superseded by accepted ADRs or the contract. The following documentation-only corrections were made; shared contracts, specifications' decisions/scope, tests, and fixtures were not changed:

- Root `README.md`, `SECURITY.md`, `scripts/README.md`, `examples/README.md`, and `docs/README.md` updated where they still claimed decisions were open, no toolchain was selected, or no runnable skeleton existed.
- `docs/architecture/README.md`, `system-overview.md`, `components.md`, `data-flow.md`, and `security-architecture.md` aligned to accepted ADRs and MVP scope: no `Public` classification in MVP policy, no `pending` status (use `stored`), chunking/reranking/citation/ACL decisions referenced, no malware gate in MVP, no per-request permission cache/site scope/tenant in MVP, no client metadata filters, diagnostics/degradation captured internally, update/delete flow marked outside MVP HTTP contract.
- `docs/design/ingestion-pipeline.md`, `retrieval-engine.md`, `rag-orchestration.md`, `authorization-model.md`, `evaluation-framework.md`, and `observability-and-cost.md` marked target-vs-MVP boundaries and corrected stale TBD/withholding/cache/response-usage statements.
- `docs/security/data-protection.md`, `security-testing.md`, and `threat-model.md` mark `Public`, explicit deny, site scope, cross-tenant, additional formats, quarantine/malware cases as target/deferred rather than MVP-executable tests.
- `docs/roadmap/README.md` records accepted MVP decisions while retaining open validation items; `docs/development/README.md` links this readiness document and `docs/operations/RUNBOOK.md` notes `/health`-only readiness in MVP.

## Workstream Ownership and Boundaries

Owners are workstream roles, not named people; the repository has no team roster yet. One owner must be assigned per path before implementation. Any change to `src/aksara/domain/`, `src/aksara/interfaces/`, `docs/contracts/`, or existing tests/fixtures requires the contracts/governance owner and human review.

| Workstream | Owned paths (primary) | Responsibilities | Dependencies and boundaries | Current status |
|---|---|---|---|---|
| WS-0 Contracts and architecture governance | `src/aksara/domain/`, `src/aksara/interfaces/`, `src/aksara/api/schemas.py`, `src/aksara/api/errors.py`, `docs/contracts/`, `docs/decisions/` | Freeze/publish shared contracts; review any contract extension; resolve B1–B8 decisions with human owner; no runtime implementation | All workstreams consume these; shared contract edits are not made inside feature workstreams | Human review required on B1–B8 contract/interface decisions |
| WS-1 API and security edge | `src/aksara/api/` routes (not frozen schemas/errors), `src/aksara/main.py`, `src/aksara/middleware.py`, new auth/policy module | Upload/status/question routes, JWT/JWKS validation and `UserContext` mapping, upload validation/error mapping, idempotency orchestration, request IDs, post-response error envelope | Depends on WS-0 contracts, WS-5 persistence/storage/queue/audit adapters, policy configuration (B4/B5); blocked by B2/B3/B5/B8 | Blocked pending ports/decisions |
| WS-2 Ingestion pipeline and worker | `src/aksara/ingestion/`, local `TextChunker` implementation, parser/chunker worker orchestration | Async processing, status transitions/retries/DLQ metadata, reconciliation and activation sweeps, idempotent chunk indexing, failure mapping | Depends on WS-0 interfaces, WS-3 provider adapters, WS-5 repository/storage/queue/audit; blocked by B1/B2/B3/B4 | Blocked pending repository/queue/storage contract and PDF split |
| WS-3 Retrieval, search, and embedding adapters | `src/aksara/retrieval/`, `src/aksara/providers/` search/embedding adapter files, policy-filter compilation integration | Azure AI Search index schema/bootstrap, Thai lexical derivation/query normalization, hybrid/RRF/semantic ranker, effective-date/authorization filters, degraded behavior, post-retrieval re-check orchestration hooks | Depends on WS-0 `SearchProvider`/`EmbeddingProvider`/`UserContext`, WS-1 policy compiler, WS-5 config/adapters; blocked by B5/B7 (and B2 if capture uses shared port) | Partially blocked; pure query/filter logic can proceed only once policy/index decisions are approved |
| WS-4 RAG generation and citation validation | `src/aksara/generation/`, LLM provider adapter file | Context assembly/caps/dedupe, `rag-v1` prompt, strict JSON-in-text parsing, citation mapping/validation, abstention/withholding, safe failure mapping | Depends on WS-0 `RetrievedContext`/`Answer`/`Citation`/`LLMProvider` and `DocumentRepository`; no dependency on search internals; can use fakes for contract-level logic | Ready for pure logic against existing contracts/fakes; integration waits on B1/B5 for repository/policy checks |
| WS-5 Persistence, storage, queue, and audit adapters | `src/aksara/repositories/`, storage/queue/audit adapter files, new port implementations | PostgreSQL `DocumentRepository` and lifecycle queries, idempotency table/port, Blob source storage/key convention, Service Bus publisher/consumer, audit sink, evaluation capture store if assigned | Depends on WS-0 approved ports/models and WS-7 config; blocked by B1/B2/B6 | Blocked pending interfaces/decisions |
| WS-6 Evaluation harness and datasets | New evaluation module (location to be confirmed; not a reserved layout package), `tests/evaluation/` additions, synthetic dataset/corpus artifacts | Pinned dataset/corpus, manifest/checksum validation, query-runner through production API, capture join, metric implementations, gate reports | Depends on WS-0/1/3 API and capture interface; blocked by B6/B7 (and Q11) | Blocked pending capture/storage decision and dataset creation |
| WS-7 Platform, configuration, CI, and observability | `src/aksara/config.py`, `src/aksara/telemetry.py`, `.env.example`, `infra/`, `.github/workflows/`, `compose.yaml` | Add all specified `AKSARA_*` settings and startup validation; dependency/secret/scanning/CI decisions; Azure Monitor/Langfuse/OTel integration; deployment baseline | Owns shared config files; must coordinate with WS-0 on dependency/security changes and WS-1/2/3 for setting names; B4/B5 affect names/deps | Partially ready; can add non-controversial settings validation, but blocked on B4/B5 dependency/role settings before code consuming them |

Boundary rules for parallel work:

1. No workstream edits frozen contracts (`src/aksara/domain/`, `src/aksara/interfaces/`, `docs/contracts/`) or existing tests/fixtures; propose changes to WS-0 and stop affected work until human review.
2. Shared files (`config.py`, `.env.example`, `pyproject.toml`, `uv.lock`, `telemetry.py`, `main.py`, `README`/docs indexes) require a single designated owner per PR or an explicit coordination commit; avoid simultaneous edits.
3. Adapters may be developed independently only against an agreed interface and fixture contract; no vendor SDK types leak into orchestration/domain/API or cross the protocols.
4. Tests are added in new files/directories by the owning workstream; never weaken or rewrite existing tests/fixtures to make a new implementation pass.
5. Security enforcement is layered: API edge authentication/authorization, retrieval in-query filter, post-retrieval re-check, citation-time re-check; no workstream may substitute post-filtering or bypasses.
6. Evaluation uses the public question API and server-side capture only; no workstream adds public diagnostics/evaluation endpoints or modifies `Answer`/`Citation` contracts.

## Unblock Criteria

Before marking implementation ready, humans must approve:

1. A contract decision for B1 (lifecycle queries/transition semantics) and B2/B5/B7 interfaces and configuration (storage/key convention, queue/job schema, idempotency, audit sink, policy config, search index bootstrap/identity), with placements in the repository layout recorded in `docs/contracts` or an approved ADR.
2. Decisions for B3 (synchronous vs asynchronous PDF validation split), B4 (tokenizer/JWT/dependency selection), B6 (evaluation capture storage/retention, Q11), and B8 (status endpoint visibility).
3. Assignment of workstream owners and coordination for shared files/dependencies.
4. No contract expansion beyond what the decisions above require; all non-blocking Q1–Q12 items remain future/production workstreams or exclusions.

Until those decisions are approved, the affected workstreams are **stopped pending human review**; only review-safe work that does not invent contracts or behavior (for example, pure RAG/prompt/citation logic against existing models and fakes) may be prepared, and it must not be merged as an end-to-end capability claim.
