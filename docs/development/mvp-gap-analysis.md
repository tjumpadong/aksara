# MVP Gap Analysis

## Purpose

This document records the results of an audit of the integrated Aksara implementation at commit
`bdb4eae192e14818da0a1dfaf214cdf60128ac8f` (`main`, 2027-01-01). It establishes what is
implemented, what is tested or verified, what remains before MVP completion, and the ordered work
needed to close the gaps.

No application code, shared contract, configuration, test, fixture, or existing document was
changed by this audit. The only files added are this document and the reproducible
[MVP baseline](mvp-baseline.md).

## Audit Basis and Verification Language

Evidence was collected from the repository at the commit above by reading the source, tests,
specifications, and ADRs, then executing the checks recorded in
[MVP baseline](mvp-baseline.md). The audit environment had Python 3.12.3, uv 0.11.16, no
Docker daemon, no listening PostgreSQL instance, and no live Azure access.

Capability statements use two independent axes so that implemented code is not confused with
verified behavior:

| Term | Meaning in this document |
|---|---|
| `Implemented` | The code exists in `src/aksara/` at the audited commit. |
| Tested (doubles) | Passing automated tests exercise the code with deterministic test doubles, fakes, or SDK stubs; no live service was contacted. |
| Verified (this audit) | The workflow was executed during this audit and the result is recorded in [MVP baseline](mvp-baseline.md). |
| Not verified | Not executed against a live dependency or through the production entry point in this audit. |

## Current Implementation Status

### Capability summary

| Area | Code | Test coverage | Verified this audit | Notes |
|---|---|---|---|---|
| Shared contracts (`domain/`, `api/`, `interfaces/`) | `Implemented` | Unit-tested | Yes (via suite) | Domain models, enums, error hierarchy, API schemas, and six provider protocols exist. |
| Configuration and validation (`config.py`) | `Implemented` | 45 settings-validation tests | Yes (via suite) | Many declared settings are not consumed by production code because no composition root or worker exists; see technical debt. |
| Application foundation (`main.py`, `middleware.py`, `telemetry.py`, `readiness.py`, `api/health.py`, `api/errors.py`, `api/exception_handlers.py`) | `Implemented` | Unit + API tests | Yes (route probe) | Production OpenAPI surface is `/health`, `/ready`, `POST /api/v1/questions`. JSON logs, request IDs, error envelope, and OTel tracing exist. |
| Question API (`POST /api/v1/questions`) | `Implemented` | 19 API tests + 11 production workflow tests | Yes (injected dependencies) | Fail-closed `503` unless `RagService` and `UserContextResolver` are injected by the caller. Default `create_app()` has neither. |
| Upload API (`POST /api/v1/documents`) | **Missing in production** | Contract-only harness tests | No | Only `tests/integration/api_harness.py` (test-only) implements it; production route returns `404`. |
| Document status API (`GET /api/v1/documents/{document_id}`) | **Missing in production** | Contract-only harness tests | No | Same as upload; the production route does not exist. |
| Authentication/authorization edge | **Seam only** | Resolver-failure unit tests | No | `api/auth.py` defines a callable `UserContextResolver`; there is no JWT/JWKS/Entra verifier or claim mapping implementation. |
| Ingestion core (`ingestion/`: intake, parser, chunker, embeddings batcher, lifecycle, pipeline) | `Implemented` | 90+ unit/integration tests | Yes (TXT path with doubles) | TXT parsing and chunking are real code; PDF text extraction is the Azure Document Intelligence adapter, tested only with stubs. |
| Ingestion worker and queue | **Missing** | None | No | No Service Bus publisher/consumer, job schema, attempt persistence, dead-letter handling, or worker entry point. |
| Source blob storage | **Missing** | None | No | No blob port/adapter and no source-key linkage in contracts. |
| Idempotency store | **Missing** | None | No | No idempotency port/table; `Idempotency-Key` behavior is unimplemented. |
| Lifecycle sweeps and repository lifecycle queries | **Missing** | None | No | No reconciliation, activation/expiry, or supersession sweeps; shared `DocumentRepository` protocol still has point lookups only. |
| PostgreSQL persistence (`repositories/`) | `Implemented` | 19 integration tests | **Not verified here** | All 19 tests skipped: no `AKSARA_TEST_DATABASE_URL` in this environment and CI does not provision PostgreSQL either. |
| Retrieval (`retrieval/`, `providers/azure_search.py`) | `Implemented` | 50 retrieval tests + 24 Azure Search adapter tests | Tested with SDK doubles | Normalization, policy filter compiler, ranking, mapping, orchestrator, index schema/identity bootstrap (`ensure_index`), hybrid query construction, fallback/degradation logic, and error mapping exist. Live Azure AI Search not verified. |
| Grounded generation and citations (`generation/`, `providers/azure_openai.py`) | `Implemented` | 140+ RAG/API/provider unit tests + 11 production workflow tests | Yes (fake LLM) | `rag-v1` prompt, strict JSON output parsing, context caps, post-retrieval and citation-time re-checks, withholding/abstention, LLM timeout/retry logic exist. Live Azure OpenAI not verified. |
| Embedding provider (`providers/embeddings.py`) | `Implemented` | Adapter tests with injected client | No | Azure OpenAI embedding adapter exists; live connectivity not verified. |
| Evaluation harness (`evaluation/`) | `Implemented` | 36 evaluation tests | Yes (validate/replay) | Dataset loader with checksum verification, versioned metrics, offline runner, replay CLI, HTTP subject with capture join, machine-readable reports. |
| Evaluation server-side capture | **Missing** | HTTP subject tests only | No | Runner reads capture files; no production code writes `CaptureRecord` records. |
| Evaluation dataset | Smoke only | 7 dataset tests | Yes | 16 quality queries and 8 security cases; explicitly not release-gate eligible (needs >=320 and >=80). |
| Audit sink | **Missing** | None | No | Only logger-based `aksara.audit` warning records from `generation/evidence.py`; no append-only fail-closed sink, no auth/upload/status/worker events. |
| Observability | Partial | Telemetry unit tests | Yes (logs seen) | JSON logging, request IDs, OTel FastAPI instrumentation, and RAG spans exist. No OTel metrics/counters; Langfuse settings and dependency exist but are unused. |
| Infrastructure and CI | Baseline | OpenTofu validated | Partially | `tofu fmt -check` and `tofu validate` pass; CI runs format/lint/mypy/pytest plus container build and OpenTofu validation. Container build was not run locally (no Docker). |

### Open readiness blockers from the pre-implementation review

`docs/development/implementation-readiness.md` listed blocking items B1–B8. Status at this commit:

| ID | Status at audit | Evidence |
|---|---|---|
| B1 lifecycle query/transition contract | **Open** | `interfaces/repository.py` still exposes only point operations; no sweep queries or expected-status guard. |
| B2 storage/queue/idempotency/audit ports | **Open** | No ports or adapters exist for storage, queue, idempotency, or audit. |
| B3 PDF validation split | **Partially addressed in code, not in contract** | `intake.validate_submission` and the PDF parser both run structural checks; no HTTP route exists to fix the boundary behavior, and the specification still allows either synchronous or asynchronous failure. |
| B4 dependency choices | **Partially addressed** | `tiktoken` is declared and used. No direct JWT/JWKS verification dependency is declared (`pyjwt`/`cryptography` appear only transitively); auth is unimplemented. |
| B5 role/claim policy configuration | **Partially addressed** | Claim-name settings exist in `Settings`; query/ingestion/restricted role names remain hardcoded in two modules and no ingestion-role setting exists. |
| B6 evaluation capture and dataset | **Open** | No capture store/writer; dataset is smoke tier. |
| B7 search index bootstrap and identity | **Largely addressed in adapter** | `AzureSearchProvider.ensure_index` and identity/schema verification are implemented and tested with SDK doubles; degraded diagnostics still have no contract field (Q2). |
| B8 status endpoint authorization semantics | **Open** | Endpoint not implemented, so status visibility for non-active/future versions is unresolved. |

## Existing Test and Check Results

Full commands, environment, and reproducible outputs are in [MVP baseline](mvp-baseline.md).

| Check | Result |
|---|---|
| `ruff format --check .` | Pass (241 files already formatted) |
| `ruff check .` | Pass |
| `mypy` (strict) | Pass (159 source files) |
| `pytest -q` | **563 passed, 19 skipped, 0 failed** (582 collected) |
| `tofu fmt -check -recursive infra` | Pass |
| `tofu -chdir=infra validate` | Pass |
| Relative Markdown link check (82 files) | 0 broken links |
| `python -m aksara.evaluation validate --dataset evaluation/datasets/aksara-golden-v1` | Valid; tier `smoke`; `release_gate_eligible=false` with 13 violations |
| `python -m aksara.evaluation replay` against `production-fixture-smoke-v1.json` | Top-level report fields identical to committed report |
| Docker image build | **Not run** (Docker unavailable; CI job unverified locally) |
| PostgreSQL migration/repository integration tests | **Not run** (19 skipped without `AKSARA_TEST_DATABASE_URL`) |
| Live Azure checks | **Not run** (no Azure access in audit environment) |

Test distribution: root unit tests 350 passed; `tests/retrieval` 50 passed; `tests/providers`
24 passed; `tests/integration` 103 passed and 19 skipped; `tests/evaluation` 36 passed. All 19
skips are the PostgreSQL integration tests (3 migration tests and 16 repository tests).

## Confirmed Working Workflows

### 1. Document ingestion pipeline (TXT, production code, deterministic doubles)

Verified by `tests/integration/test_ingestion_pipeline.py` plus a direct fixture-path run in
this audit:

- `validate_submission` + `build_stored_document` produce `Document`/`DocumentVersion` with
  status `stored` and SHA-256 content hash.
- `IngestionPipeline` runs `stored -> processing -> indexed -> active`, parses with the real
  `PlainTextDocumentParser`, chunks with the real `DeterministicTextChunker` (`cl100k_base`
  token counting), embeds through a fake provider batcher, indexes through a fake/in-memory
  search provider, and rejects content-hash mismatches.
- Direct audit run: short English TXT fixture became `active` with 3 chunks in 1 attempt.
- Covered failure/retry behavior in tests: future/expired effective dates remain `indexed`
  (not `active`), replay is idempotent, permanent failures mark `failed` without retry,
  transient failures retry with bounded backoff, partial index writes resume with the same
  deterministic chunk IDs, and activation status-update failures never mark a version
  `active`.
- PDF path: structural validation, layout flattening, and parser error mapping are tested with
  a fake Document Intelligence result. No live PDF extraction was verified.

### 2. Ingestion to retrieval (production modules, Azure SDK doubles)

`tests/integration/test_ingestion_retrieval_flow.py` and `tests/retrieval/*` exercise
`AzureSearchProvider.index_chunks`/`search` and `RetrievalOrchestrator` against fake Azure
Search clients:

- `ensure_index` builds the schema/identity metadata; indexing verifies index identity,
  embedding model, dimensions, and tokenizer configuration version before upload.
- Search compiles the authorization and effective-date OData filter, requests hybrid
  BM25+vector retrieval with pre-filtering and semantic configuration, applies the
  reranker cutoff or documented fallback, maps source metadata, and re-checks results
  against the repository.
- Authorization filtering, future-effective exclusion, Thai lexical derivation/provenance,
  and index identity mismatch fail-closed behavior are covered. Not verified on Azure.

### 3. Grounded question answering through the production HTTP route

Verified by `tests/integration/test_production_rag_workflow.py` (11 tests passed) and a direct
in-process run in this audit:

- `create_app(..., rag_service=..., user_context_resolver=...)` serves
  `POST /api/v1/questions` with bearer token resolution, request validation, and the shared
  error envelope.
- Production `RagService` retrieves, re-checks authorization/current version/effective dates
  through the repository, assembles evidence within passage/token caps, builds the `rag-v1`
  prompt, calls the LLM provider, strictly parses JSON output, maps and validates citations,
  re-checks them at citation time, and returns `answered` with citations or `abstained` with
  none.
- Direct audit run (`TestClient`, fake repository/search/LLM, one ingested TXT document):
  Thai and English ingestion produced `active` versions; a question returned `200` with
  `disposition=answered`, one validated citation pointing at the ingested document,
  `language=en`, and `prompt_version=rag-v1`.
- Tested failure/safety paths: post-retrieval authorization denial returns `abstained` without
  calling the LLM; empty retrieval abstains without an LLM call; malformed/uncited/unknown-label
  model output is withheld; superseded versions are dropped; provider failures map to
  `503 dependency_unavailable` without leaking details; `X-Request-ID` is echoed.

### 4. Evaluation harness (offline, deterministic)

- Dataset validation passes with checksums and counts.
- `replay` reproduces the committed production-path smoke report exactly.
- Smoke reports contain complete manifest/methodology/metrics/observations shape and explicitly
  record `gate_decision=not_evaluated`, `release_gate_eligible=false`, and
  `human_review_complete=false`.
- Versioned metric implementations pass unit tests, including authorization exposure and
  canary-leakage checks.

### 5. Not confirmed working end to end

The following paths from the MVP specification could not be executed through production code:

- HTTP document upload and status endpoints (routes absent).
- Real bearer JWT/JWKS authentication and claim mapping (not implemented).
- Default application serving questions without an injected service and resolver (returns
  `503 dependency_unavailable`; verified in this audit).
- Asynchronous queue/worker ingestion, retries across delivery attempts, and lifecycle sweeps.
- PostgreSQL persistence in this environment (tests skipped) and in CI.
- PDF extraction through Azure Document Intelligence, embeddings through Azure OpenAI, hybrid
  search through Azure AI Search, and generation through Azure OpenAI.
- Production evaluation run (`run-http`) with server-side capture and a release-gate dataset.

## Missing MVP Requirements

Requirements are traced to the MVP scope and specifications. Each item is absent or incomplete in
production code at the audited commit.

| ID | Missing requirement | Reference | What exists today | What is needed |
|---|---|---|---|---|
| G-01 | `POST /api/v1/documents` upload endpoint | `docs/specifications/mvp-scope.md`, `docs/contracts/api-contracts.md` | Validation helpers in `ingestion/intake.py`; dependency-injected schemas; test-only harness route | Production multipart route with bearer auth and admin role check, metadata/JSON validation, error mapping (`400/401/403/409/413/415/422/503`), idempotency, persistence, queue publish, `202` response |
| G-02 | `GET /api/v1/documents/{document_id}` status endpoint | `docs/specifications/mvp-scope.md`, `docs/contracts/api-contracts.md` | Schemas and repository `get_latest_version`; test-only harness route | Production route with read-matrix/eligibility check and non-leaking `404/403`, latest-version status/failure exposure |
| G-03 | Production JWT/JWKS authentication and claim mapping | `docs/specifications/security.md` | `UserContextResolver` callable seam and `AUTH_ISSUER`/`AUTH_AUDIENCE`/claim-name settings | JWKS fetch/cache (`AKSARA_AUTH_JWKS_CACHE_SECONDS`), signature/issuer/audience/expiry/nbf verification, algorithm allow-list, claim mapping, `incomplete_identity_claims` handling, signed test tokens, fail-closed wiring |
| G-04 | Production composition root | `docs/contracts/api-contracts.md` | `create_app()` accepts injected `rag_service` and `user_context_resolver`; default both `None` | Application startup wiring that builds repository, auth resolver, embedding/search/LLM providers, `RetrievalConfig`, `RagConfig`, and `RagService` from `Settings`, with explicit configuration errors naming missing settings |
| G-05 | Source object storage port/adapter and source-key convention | Readiness B2; `docs/specifications/ingestion.md` | Pipeline accepts bytes from caller; `AZURE_STORAGE_*` settings declared only | Storage protocol/model, blob adapter, source-key linkage on version or storage metadata, upload write, worker read, deletion/purge support |
| G-06 | Ingestion queue and worker | `docs/specifications/operations-and-configuration.md`, ADR-0013 | Retry policy/lifecycle state machine and pipeline exist; no queue/job schema or worker entry point | Service Bus publisher/consumer, job message schema, attempt persistence, redelivery/idempotency, DLQ diagnostics, worker process, bounded backoff wiring |
| G-07 | Idempotency store and replay/conflict semantics | `docs/contracts/api-contracts.md` | No implementation | Durable key store with canonical payload hash, stored response identity, atomic replay/conflict (`409`) behavior and retention |
| G-08 | Reconciliation, activation/expiry, and supersession sweeps | `docs/specifications/operations-and-configuration.md`, ADR-0013 | `business_today` and effective-date helpers; no sweep queries or schedulers | Repository lifecycle extension (B1) and periodic queues/sweeps: `stored` older than 120 s re-enqueue, future-effective activation, expiry archival, superseding on new active version |
| G-09 | Fail-closed audit sink | `docs/specifications/security.md`, ADR-0015 | Warning logs via `aksara.audit` logger for post-retrieval denial/citation withholding only | Audit port + append-only access-controlled sink, required event coverage (auth allow/deny, request authorization, version transitions/failures, citation withholding, evaluation run/gate), fail-closed behavior when unavailable |
| G-10 | Server-side evaluation capture | `docs/specifications/evaluation.md` | Runner `DirectoryCaptureReader` reads JSON capture files; tests use in-memory/harness capture stores | Capture store/model with access control, writer keyed by `X-Request-ID`, retrieval candidates/claims/stage timings/degraded flags/filter hash, retention decision (Q11), retrieval path for evaluator |
| G-11 | Release-gate evaluation dataset and corpus | `docs/specifications/evaluation.md` | Smoke dataset v1: 16 quality queries, 8 security cases, 9 documents/15 chunks | >=320 quality queries, >=80 security cases, per-stratum minimums, 500-document synthetic corpus profile, review/annotation metadata, human review with adjudication |
| G-12 | Settings wiring into runtime components | `docs/specifications/operations-and-configuration.md` | Settings exist in `config.py`; `IngestionSettings`, `RagConfig`, `RetrievalConfig` have their own defaults | Wire upload limit, pipeline version, chunk/token limits, ingest retry/sweep settings, business timezone, auth claims/roles, and provider adapters from `Settings` in the composition root/worker |
| G-13 | Evaluation HTTP execution against the API | `docs/specifications/evaluation.md` | `python -m aksara.evaluation run-http` exists with HTTP subject and capture reader | Working API + auth tokens + server-side capture; otherwise `run-http` fails with `MissingEvaluationCaptureError` or 401/503 |
| G-14 | Metrics/latency/cost evaluation outputs | `docs/specifications/evaluation.md` | Retrieval/answer/grounding/citation/abstention/security metrics only; report `stage_timings_ms` is empty | NDCG@10, API/retrieval latency distributions, ingestion freshness, cost/token reporting, load-profile runner |
| G-15 | Observability metrics and Langfuse integration | `docs/specifications/operations-and-configuration.md`, ADR-0011/0015 | JSON logs, OTel traces, RAG spans; `langfuse` dependency/settings | Counters/histograms for request/error/abstention/citation failure/ingestion/queue latency; Langfuse client wiring or removal decision; dashboards/alerts excluded from MVP but telemetry emission specified |
| G-16 | CI verification of PostgreSQL adapters | Repository toolchain expectations; tests | CI runs `pytest` without a database service | PostgreSQL service in CI (or documented equivalent) with `AKSARA_TEST_DATABASE_URL` so migrations and repository tests execute instead of skipping |
| G-17 | Dependency and secret scanning in CI | `docs/development/README.md` toolchain expectations; `docs/specifications/security.md` | Not present in `.github/workflows/ci.yml` | Add approved sandbox-safe scanning to CI or explicitly record the deferral with a tracked decision |

Explicit MVP exclusions remain excluded and are not counted as gaps: OCR/DOCX/HTML/Markdown,
malware scanning (recorded production blocker Q1), update/archive/delete/reindex HTTP APIs,
client metadata filters, per-document ACLs, multi-turn/streaming, admin UI, public evaluation
endpoints, `Public` classification, query rewrite, and CI quality gates. They must not be
implemented without contract or ADR approval.

## Known Bugs and Technical Debt

| ID | Finding | Location | Impact |
|---|---|---|---|
| T-01 | The production question path bypasses `RetrievalOrchestrator`: `RagService` calls `SearchProvider.search` directly and uses `EvidenceGuard` for repository re-checks. | `src/aksara/generation/service.py` | Two retrieval boundaries with duplicated query normalization/re-check logic; changes to one may diverge from the other. `RetrievalOrchestrator` is itself not wired into any production entry point. |
| T-02 | Authorization policy constants are duplicated and inconsistent in configurability: `generation/authorization.py` hardcodes query roles/restricted role/group, while `retrieval/authorization.py` exposes an `AuthorizationPolicy` with configurable fields. | `generation/authorization.py`, `retrieval/authorization.py`, `generation/evidence.py` | A non-default retrieval policy would not propagate to post-retrieval/citation checks unless `RagService` receives a matching authorizer; role changes require source edits; B5 remains open. |
| T-03 | Declared settings not consumed by production code: `max_upload_bytes`, `ingestion_pipeline_version`, `tokenizer_encoding`, `ingest_max_attempts`, `ingest_retry_base_seconds`, `ingest_retry_max_seconds`, `activation_sweep_seconds`, all `auth_*` settings, `azure_storage_*`, `azure_service_bus_*`, `langfuse_*`, and `azure_tenant_id`/`azure_client_id`/`azure_key_vault_url` (the latter three only indirectly via SDK credential discovery). In addition, ingestion/retrieval/RAG config dataclasses duplicate default values instead of being built from `Settings`. | `src/aksara/config.py` and component configs | Operators can set values that have no effect; defaults can silently drift from `.env.example`. |
| T-04 | Test-only API harness and reference harness implement production-like logic. `tests/integration/api_harness.py` implements upload/status/question routes, multipart validation, error mapping, auth, and capture store; `tests/integration/harness.py` implements `process_version`, `answer_question`, `is_document_authorized`, language detection, citation mapping, and search. Many integration tests (`test_api_workflow.py`, `test_invalid_documents.py`, `test_authorization_boundaries.py`, `test_retrieval_to_answer.py`, `test_citation_validation.py`, `test_empty_retrieval.py`, `test_ingestion_to_retrieval.py`) exercise these harness functions instead of production modules. | `tests/integration/api_harness.py`, `tests/integration/harness.py` | Green integration suites overstate production coverage; production upload/status/auth/capture are absent while harness tests pass. The harness also reimplements validation instead of calling `ingestion.intake`. |
| T-05 | `AzureOpenAIEmbeddingProvider` does not apply `AKSARA_EMBEDDING_TIMEOUT_SECONDS` or `AKSARA_EMBEDDING_MAX_RETRIES`; query embedding timeouts/retries are applied by `AzureSearchProvider`, but ingestion embedding calls rely on pipeline retries and SDK defaults (the OpenAI client default timeout is far larger than the configured budget). | `src/aksara/providers/embeddings.py`, `src/aksara/providers/azure_search.py` | A hung embedding call during ingestion can stall a worker far beyond the configured timeout. |
| T-06 | `compose.yaml` only defines PostgreSQL and Azurite; there is no API service, worker service, or Service Bus/emulator path, and `scripts/` and `examples/` are empty. | `compose.yaml`, `scripts/`, `examples/` | The documented local development flow cannot exercise ingestion worker, upload, or end-to-end question serving. |
| T-07 | Evaluation reports always carry empty `stage_timings_ms`; observations can carry timings but no production subject populates them. | `src/aksara/evaluation/`, `tests/evaluation/production_support.py` | Latency cannot be evaluated from reports even with capture once implemented, unless stages are instrumented. |
| T-08 | `Answer` allows `disposition=answered` with an empty `citations` list at the model level; the guarantee comes only from `ResponseInterpreter`. | `src/aksara/domain/models.py` | A future caller constructing `Answer` directly could violate the response contract without a validation error. |
| T-09 | `GET /ready` exists outside the shared API contract and checks only PostgreSQL reachability. | `src/aksara/readiness.py` | Operational probe is anonymous and does not reflect search/embedding/LLM readiness; Q12 remains open. |
| T-10 | `pyjwt`, `cryptography`, `azure-servicebus`, `azure-storage-blob`, `langfuse`, and `azure-keyvault-secrets` are installed but either only transitive (`pyjwt`, `cryptography`) or unused in source. | `pyproject.toml`, `src/aksara/` | Dependency surface exceeds implemented capability; direct auth/JWT dependency decision (B4) is still unresolved; unused dependencies add supply-chain and container surface. |
| T-11 | `infra/.terraform.lock.hcl` is tracked while provider binaries under `infra/.terraform/` are ignored. Only formatting/validation were verified; no plan/apply or remote state check was executed. | `infra/` | Infrastructure correctness is syntax-validated only. |

## Security Gaps

1. **No production authentication.** Only a callable resolver seam exists. The default app fails
   closed with `503` rather than authenticating; no JWT signature, issuer, audience, expiry, or
   algorithm verification exists, and `incomplete_identity_claims` is unimplemented.
2. **No fail-closed audit sink.** Post-retrieval denial and citation withholding emit
   `aksara.audit` logger warnings; there is no append-only access-controlled sink, no
   authentication/authorization allow/deny events, no upload/status/lifecycle events, and no
   behavior on sink failure. This does not meet `docs/specifications/security.md`.
3. **Policy configurability drift.** Post-retrieval and citation-time authorization in
   `generation/authorization.py` hardcodes default role names and cannot be configured from
   settings; `retrieval/authorization.py` supports configurable policy. A policy change could
   apply to search filtering but not to post-retrieval/citation checks (fail-closed overall,
   but contrary to the single-policy requirement).
4. **Search index lifecycle gap (Q2).** `IndexedChunk`/`SearchProvider` have no status or
   removal operation, so superseded/archived/purged chunks remain in the index and consume
   candidate capacity. Production request paths re-check the repository and drop stale
   results, and update/delete APIs are excluded, but index-side enforcement and purge
   verification remain impossible. Do not enable update/archive/delete/reindex until Q2 is
   resolved.
5. **Malware scanning excluded (Q1).** Upload validation is structural/content-type only.
   Recorded as an explicit production blocker; untrusted real documents must not be ingested.
6. **CI lacks secret and dependency scanning.** No scanner runs in `.github/workflows/ci.yml`.
   A pattern scan of tracked files during this audit found no obvious secrets, `.env` is not
   tracked and never appears in Git history, and `.env.example` contains names/defaults only;
   this is not a substitute for a maintained scanner.
7. **Upload boundary not implemented.** The synchronous validation error contract
   (`400/413/415/422/409`), idempotency conflict semantics, and existence-leak protection for
   status cannot be exercised or verified until G-01/G-02 exist.
8. **No rate limiting or request throttling.** Not explicitly required by the MVP
   specification, but query endpoints have no application-level protection beyond the
   2,000-character question limit.
9. **Readiness probe surface.** `GET /ready` is anonymous and outside the contract; it reveals
   DB reachability status only, and `docs/specifications/security.md` still states `/health` is
   the only anonymous endpoint.

Security controls that are implemented and tested with doubles: deny-by-default read matrix,
in-query OData filter compilation with escaping and fail-closed behavior, post-retrieval and
citation-time re-checks, content-hash verification, encrypted/corrupt/empty PDF rejection by
structural inspection, strict metadata schema (`extra=forbid`, no `Public` classification),
prompt delimiter escaping, strict model-output parsing, citation withholding on any validation
failure, secret values typed as `SecretStr`, and no document/query content in logs tested by
canary checks.

## Evaluation Gaps

1. **Dataset is smoke tier only.** 16 quality queries and 8 security cases against required
   minimums of 320 and 80; every stratum is below the minimum. The loader reports 13
   release-gate violations and both committed reports record `release_gate_eligible=false`,
   `gate_decision=not_evaluated`, `quality_targets_claimed=false`.
2. **No production quality measurement.** Both committed smoke reports derive from
   deterministic doubles (`InMemoryLexicalSearchProvider`, `MockEmbeddingProvider`,
   `EvidenceQuotingLLMProvider`, `MockDocumentRepository`). Their metrics (Recall@5 0.769,
   MRR@10 0.769, automated citation correctness 0.522, etc.) validate the harness and report
   shape only; they must not be read as retrieval or generation quality.
3. **No server-side capture.** `HttpApiSubject` requires a capture record per request ID; the
   only `CaptureRecord` writer is the test harness. A production `run-http` cannot join
   retrieval candidates, claims, timings, or degraded flags.
4. **No human review.** Human-reviewed answer accuracy, grounding rate, and citation support
   accuracy are reported as `not_evaluated`; two-reviewer adjudication has not run;
   `reviewer_sign_off` is `null`.
5. **Missing metrics and measurements.** NDCG@10, API p95 latency, retrieval p95 latency,
   ingestion freshness p95, cost per query/tokens by stage, conflict-disclosure rate, and
   per-family injection rates are not implemented or not populated; stage timings are empty.
6. **No load/benchmark execution.** No named load profiles, concurrency tests, or
   `tests/performance/` suite exist; the MVP acceptance latency gates cannot be evaluated.
7. **Security suite scope.** The smoke suite has 8 cases (6 authorization, 2 injection) and
   uses deterministic doubles; required release-gate security coverage is 80 cases including
   40 restricted and 40 prompt-injection scenarios with production-equivalent policy.
8. **No CI quality gates.** Explicitly excluded from the MVP specification; gate decisions
   remain manual reports.

## Observability Gaps

- No metrics/counters or histograms are emitted (request/error rate, abstention rate, citation
  validation failure rate, ingestion status/attempts, queue age, stage latency, token/cost).
  Tracing spans and structured logs exist for the query path and FastAPI requests only.
- No ingestion worker spans because no worker exists; no upload/queue spans; no authentication
  span.
- Langfuse is declared in dependencies and settings (`LANGFUSE_*`) but never instantiated or
  called.
- Audit events are not separated from diagnostic logs and are not fail-closed.
- `QueryUsage` captures duration, token counts, passage count, truncation, degradation, and
  reason code internally in `RagService`, but it is only logged (`query.completed`); it is not
  exposed through an evaluation capture or metrics pipeline.
- Retrieval diagnostics sink (`SearchDiagnostics`) exists and is tested for identifier-only
  content, but no production consumer stores or exports it; degradation flags cannot reach the
  API or evaluation report (Q2).

## Performance Gaps and Measurable Baseline

No production latency can be measured yet: the default app has no working question path, there
is no upload/worker path, no Azure or PostgreSQL access was available, and no load suite
exists. What was measured in this audit is a **fixture-path micro-baseline** using production
orchestration modules with in-memory deterministic doubles; full details and reproduction
steps are in [MVP baseline](mvp-baseline.md).

| Measurement | Result | Conditions |
|---|---:|---|
| Full test suite internal time | 4.44–4.52 s | 563 passed, 19 skipped, three runs |
| `pytest` wall time | 6.14 / 8.26 / 6.23 s | Process startup included; 8 cores |
| `POST /api/v1/questions` in-process | median 4.66 ms, p95 5.72 ms, mean 4.70 ms | 50 iterations, production FastAPI route + `RagService`, fake repo/search/LLM, 1 ingested 3-chunk TXT document |
| TXT ingestion pipeline | median 0.39 ms, p95 0.47 ms, mean 0.41 ms | 30 iterations, real parser/chunker/tiktoken, fake embeddings/search/repository |

These numbers exclude network, Azure AI Search, Azure OpenAI, Document Intelligence,
PostgreSQL, and real tokenization/model latency. They confirm only that the production
orchestration code has no obvious local overhead and provide a baseline for future regression
comparison. The MVP targets (API p95 <= 8 s, retrieval p95 <= 2 s, ingestion freshness p95
<= 15 min) remain unmeasured and unverified.

## Documentation Gaps

All 82 Markdown files checked had valid relative links (0 broken). However, several documents
contain stale status statements that contradict the audited tree at `bdb4eae`. They were not
rewritten by this audit; they are recorded here for a follow-up documentation PR.

| Document | Stale or inaccurate statement | Current evidence |
|---|---|---|
| `README.md` | Project status says "HTTP upload and query routes and grounded generation remain `Planned`"; Key Capabilities marks ingestion, retrieval, generation, citation validation, authorization, evaluation, and observability as `Planned`. | Question route, grounded generation with citation validation, ingestion core, retrieval engine, evaluation harness, PostgreSQL adapters, and OTel logging/tracing are implemented (with doubles; upload/status routes, auth, worker, audit, capture remain missing). |
| `docs/README.md` | "Architecture and design ... Conceptual design only; no implementation"; "runtime capabilities remain `Planned`" under MVP specifications; Application code row says "product capabilities remain `Planned`". | Substantial runtime implementation exists; only part of the MVP is missing. |
| `docs/architecture/README.md` | "no architecture component is implemented". | Ingestion, retrieval, generation, evaluation, and persistence components are implemented. |
| `docs/contracts/README.md` | "the runtime components that implement them remain `Planned`". | Orchestration and adapters implement the contracts. |
| `docs/contracts/internal-interfaces.md` | "concrete adapters and orchestration are `Planned`". | Adapters and orchestration exist. |
| `docs/contracts/domain-models.md` | "behavior that uses them is `Planned`". | Behavior exists. |
| `docs/specifications/README.md` | "no application implementation is claimed". | Application implementation exists; claim is stale. |
| `docs/design/README.md` | "All designs are `Implemented` as documentation and `Planned` as capabilities." | Capabilities partially implemented. |
| `docs/security/README.md` | Controls and tests listed as `Planned`. | Authorization policy, RTF/query checks, citation withholding, logging controls, and security tests exist (with doubles); auth/JWT, audit sink, and scanning remain planned. |
| `docs/development/README.md` | Current State says "HTTP upload/query routes, generation, and live Azure validation remain `Planned` or `In Progress`". | Question route and generation are implemented; upload/status routes remain missing. Document table lacks generation, API, and evaluation implementation notes. |
| `docs/development/local-development.md` | Current State says "Ingestion, retrieval, generation, authorization, and evaluation remain `Planned`"; commands omit the evaluation CLI. | Those modules are implemented and testable; evaluation CLI commands exist (`validate`, `replay`, `run-http`). Default app does not serve upload and returns 503 on questions without injection, which the doc does not explain. |
| `docs/development/implementation-readiness.md` | Update note still says "there are still no HTTP upload/status/question routes"; validation table cites 125 files / 50 source files / 112 tests. | Question route exists (upload/status still absent); current checks report 241 formatted files, 159 mypy files, 563 passing tests. B1/B2/B6/B8 remain open; B3/B4/B5 partially addressed; B7 largely addressed. |
| `docs/development/ingestion-implementation.md` | Status says "persistence adapters ... remain `Planned`". | PostgreSQL document/version/chunk repositories and migrations are implemented (though unverified in CI). |
| `docs/roadmap/README.md` | Phases 2–4 are marked `Planned` and Phase 1 `In Progress`. | Implementation exists for phases 2–4 code paths, while exit criteria (live services, upload API, worker, quality gates) are not verified. Status is coarse/stale. |
| `docs/operations/RUNBOOK.md` | States all procedures are `Planned` with `TBD` commands; mentions `/health` only while `/ready` exists outside contract. | Consistent with no deployed environment, but does not mention the interim `/ready` probe or implemented log/trace entry points; needs refresh when composition/worker land. |

Additional documentation gaps:

- No implementation notes exist for generation/RAG, the question API, persistence, or the
  evaluation runner (only ingestion and retrieval have implementation notes). The evaluation
  methodology document partly fills the evaluation gap.
- `docs/development/README.md` did not index the new audit documents; an index entry was added
  in this change.
- `docs/development/implementation-readiness.md` workstream statuses (WS-1/WS-2/WS-4/WS-6)
  no longer reflect implemented modules.
- `tests/README.md` is mostly accurate and explicitly labels the API harness as test-only and
  production upload/status routes, capture, and production authorization-policy adapter as
  `Planned`; keep that caveat prominent.

## Prioritized Remediation List

Priority reflects what blocks an MVP first evaluation and safe operation, not effort.

### P0 — Required for a usable MVP

| ID | Remediation | Scope | Acceptance evidence |
|---|---|---|---|
| R-01 | Implement bearer JWT/JWKS authentication and the production composition root | JWT verifier with JWKS cache, algorithm allow-list, issuer/audience/expiry checks, claim mapping, overage handling, role configuration settings; startup wiring of repository, providers, `RetrievalConfig`/`RagConfig`, `RagService`, and resolver from `Settings` | Signed-token tests (valid, expired, wrong audience/issuer, bad signature, `alg=none`, missing claims, overage); default app serves `/api/v1/questions` when configured and still fails closed when required settings are missing, naming the setting; no `503` for misconfiguration-free app |
| R-02 | Implement production upload and status routes with storage, idempotency, and queue publication | `POST /api/v1/documents`, `GET /api/v1/documents/{document_id}`, multipart/schema validation reusing `ingestion.intake`, idempotency store, blob source storage port/adapter, queue publish, error envelope mapping, admin role enforcement, status read-matrix filtering | Route tests against production app covering `202/200/400/401/403/404/409/413/415/422/503`, idempotent replay and `409` conflict, no existence leak, `X-Request-ID` echo; storage and idempotency persistence verified against PostgreSQL |
| R-03 | Implement ingestion worker, queue consumption, and lifecycle sweeps | Service Bus consumer, job schema, attempt persistence, retry/backoff/DLQ diagnostics, worker entry point, repository lifecycle queries/expected-status transitions (B1), reconciliation (stored > 120 s), activation/expiry sweep (`AKSARA_ACTIVATION_SWEEP_SECONDS`), supersession semantics | Worker tests for success, transient retry, exhaustion/DLQ, redelivery idempotency, crash resume, future-activation/expiry sweeps; shared contract extension reviewed; live or emulator integration evidence |
| R-04 | Implement fail-closed audit sink and required audit events | Audit port, append-only access-controlled sink decision (ADR/B2), event fields and coverage for auth, authorization, upload/status, lifecycle transitions/failures, citation withholding, evaluation run/gate; fail-closed behavior | Tests proving required events emitted with identifier-only fields and that sink failure blocks security-relevant operations; no document/query text or PII in audit output |
| R-05 | Implement server-side evaluation capture | Access-controlled capture model/store keyed by `X-Request-ID`, writer hooked into query path for retrieval candidates, claims, stage timings, degraded flags, filter hash; reader implementation matching `HttpApiSubject`; retention/access decision (Q11) | `run-http` completes against a running configured API with synthetic tokens; capture records join and produce report; tests for missing/denied capture and no content leakage |
| R-06 | Produce the release-gate dataset, corpus, and human review | Expand synthetic dataset/corpus to >=320 quality queries, >=80 security cases, per-stratum minimums, 500-document corpus profile; annotate/review; run evaluation with capture; two-reviewer human review with adjudication and sign-off | Dataset validation reports `release_gate_eligible=true`; gate report records manifest/provenance, security hard gates, quality metrics, latency/cost distributions, human review sign-off |

### P1 — Required for credible verification and operations

| ID | Remediation | Scope | Acceptance evidence |
|---|---|---|---|
| R-07 | Wire all declared settings into runtime and unify authorization policy | Build component configs from `Settings`; apply upload limit, pipeline/tokenizer/chunk settings, ingest retry/sweep settings, embedding/query timeouts/retries, auth claim/role settings; single configurable `AuthorizationPolicy` shared by search filter, post-retrieval, and citation checks; apply embedding timeout/retry to ingestion too | Tests that overriding each setting changes the relevant component behavior; no dead settings; policy tests prove custom roles propagate to all enforcement points |
| R-08 | Live Azure and PostgreSQL verification | Apply migrations and run repository integration tests against disposable PostgreSQL; build index with `ensure_index`, ingest, embed, retrieve, parse PDF via Document Intelligence, generate via Azure OpenAI; verify Key Vault/workload identity configuration | Recorded command outputs and environment manifest in a controlled sandbox; no credentials or content in reports; all provider paths pass live smoke checks |
| R-09 | Close CI verification gaps | Provision PostgreSQL service in CI and run `AKSARA_TEST_DATABASE_URL=... pytest`; add dependency and secret scanning per approved tooling; keep container build check | CI logs show PostgreSQL tests executed (not skipped), scanner results, and container build |
| R-10 | Add observability instrumentation and resolve Langfuse | OTel metrics/histograms for request/error/abstention/citation failure/ingestion/queue latency; spans for upload/auth/worker stages; connect diagnostics sink to capture/metrics; wire Langfuse or remove dependency/config with a recorded decision | Metrics observable from configured OTLP endpoint; no content/PII in attributes; tests for diagnostics redaction and metric label cardinality |
| R-11 | Complete evaluation metrics and HTTP run | Add NDCG@10, latency distributions, ingestion freshness, cost/token reporting, conflict-disclosure/per-family injection reporting; populate `stage_timings_ms` from production instrumentation; add load profiles | Reports contain non-empty timings and cost/latency distributions; run reproduces deterministically from pinned manifest |

### P2 — Follow-up quality and documentation work

| ID | Remediation | Scope | Acceptance evidence |
|---|---|---|---|
| R-12 | Refresh stale documentation and add missing implementation notes | Update README/docs status tables, local-development, readiness, ingestion notes, roadmap, and runbook; add generation/API/persistence/evaluation implementation notes; update readiness B-item statuses | Status statements match audited code and new implementation; links remain valid |
| R-13 | Resolve remaining shared-contract decisions | Q2 search lifecycle/removal/degraded propagation; Q11 evaluation storage/CI gates; Q12 readiness contract; Q3–Q5 before any excluded feature; B3/B8 records | Accepted ADR/contract updates with human review before affected features |
| R-14 | Add performance and load testing suite | `tests/performance/`, named load profiles, latency/cost measurement harness, baseline comparison | Measured API/retrieval/ingestion latency results against MVP targets with reproducible environment manifest |
| R-15 | Retire duplicated test harnesses and add production path coverage | Replace `api_harness`/reference-harness usage with production route/service tests once production features exist; add tests for upload/status routes, JWT verifier, worker, sweeps, capture, audit | No production-like logic lives outside `src/aksara/`; coverage report maps MVP requirements to production tests |

## Dependencies Between Remediation Tasks

```mermaid
flowchart TD
    DEC["Contract decisions: B1, B2, B3, B4, B5, B8, Q11, Q12, Q2"] --> R01["R-01 Auth + composition root"]
    DEC --> R02["R-02 Upload/status + storage + idempotency + queue publish"]
    R01 --> R02
    R02 --> R03["R-03 Worker, queue consumer, lifecycle sweeps"]
    DEC --> R03
    DEC --> R04["R-04 Fail-closed audit sink"]
    R01 --> R05["R-05 Server-side evaluation capture"]
    R02 --> R05
    R03 --> R05
    R05 --> R06["R-06 Release-gate dataset, corpus, human review"]
    R01 --> R08["R-08 Live Azure and PostgreSQL verification"]
    R02 --> R08
    R03 --> R08
    R07["R-07 Settings wiring + unified policy"] --> R01
    R07 --> R03
    R07 --> R08
    R05 --> R11["R-11 Evaluation metrics + HTTP run + load"]
    R06 --> R11
    R04 --> R10["R-10 Observability metrics + Langfuse"]
    R05 --> R10
    R11 --> R14["R-14 Performance/load suite"]
    R01 --> R15["R-15 Retire harnesses + production coverage"]
    R02 --> R15
    R03 --> R15
    R04 --> R15
    R05 --> R15
    R08 --> R09["R-09 CI PostgreSQL + scanning"]
    R12["R-12 Documentation refresh"] --> R08
    R15 --> R12
    DEC --> R13["R-13 Remaining contract decisions"]
```

| Task | Blocked by | Enables |
|---|---|---|
| R-01 | B4 dependency approval, B5 role configuration decision, R-07 settings wiring | R-02 role enforcement, R-05 HTTP evaluation, R-08 live checks |
| R-02 | B2 ports (storage, queue, idempotency), B3 PDF boundary decision, R-01 | R-03 worker, R-05 capture in full flow, R-08 upload→question verification |
| R-03 | R-02, B1 repository lifecycle extension | End-to-end ingestion freshness, R-08 live ingestion, full evaluation runs |
| R-04 | B2 audit sink decision/technology | Security sign-off; audit events in API/worker/query paths |
| R-05 | R-01 (running API), Q11 storage/access decision | R-06 release-gate runs, R-11 HTTP metrics |
| R-06 | R-05, R-01, R-02, R-03, human reviewers | Release-gate acceptance decision, R-11 baselines |
| R-07 | B5 role/claim names; can proceed partially before R-01 | Consistent configuration across R-01/R-02/R-03/R-08 |
| R-08 | R-01/R-02/R-03, R-07, sandbox Azure subscription and PostgreSQL | Evidence of real provider behavior; R-09 CI parity |
| R-09 | R-08 decision on database/service provisioning approach | Continuous verification of PostgreSQL, scanning |
| R-10 | Audit sink decision/implementation (R-04), capture (R-05) | Operable metrics, diagnosable incidents |
| R-11 | R-05 capture, production instrumentation from R-10/R-07 | R-14 performance comparison |
| R-12 | R-15 or can be done earlier as a documentation-only change | Accurate status communication |
| R-13 | Human architecture/security review | Any change to search lifecycle, readiness, or excluded features |
| R-14 | R-11, configured deployment environment | Measured MVP latency/cost gates |
| R-15 | Production implementations from R-01/R-02/R-03/R-04/R-05 | Trustworthy regression coverage |

## Related Documents

- [MVP baseline](mvp-baseline.md)
- [Implementation readiness](implementation-readiness.md)
- [Ingestion implementation](ingestion-implementation.md)
- [Retrieval implementation](retrieval-implementation.md)
- [MVP scope specification](../specifications/mvp-scope.md)
- [Security specification](../specifications/security.md)
- [Evaluation specification](../specifications/evaluation.md)
- [Operations and configuration specification](../specifications/operations-and-configuration.md)
- [API contracts](../contracts/api-contracts.md)
- [Open questions](../decisions/open-questions.md)
- [MVP decision summary](../decisions/mvp-decision-summary.md)
