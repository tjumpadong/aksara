# Known Limitations

## Status

Aksara is an MVP repository baseline, **not production-ready and not deployed**. This document lists unsupported functionality, known gaps, and explicit MVP exclusions. The detailed audit and remediation plan are in the [MVP gap analysis](mvp-gap-analysis.md); accepted scope is in [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md) and the [MVP scope specification](../specifications/mvp-scope.md).

Status language follows `docs/README.md`: `Implemented`, `In Progress`, `Planned`, `Deprecated`, `TBD`.

## API and Application Composition

| Limitation | Status | Impact / current behavior |
|---|---|---|
| HTTP document upload `POST /api/v1/documents` | `Planned` | No route exists; unsupported paths on `/api/v1/` are still authenticated first, then return `404` when auth is configured (without an auth resolver any token returns `503`). Ingestion is only reachable through Python modules. |
| Production composition root | `Planned` | `create_app()` accepts injected dependencies but does not construct `RagService`, embedding/search/LLM providers, or repository from `Settings`. Default `create_app()` has no auth resolver or `RagService`; a question request with a token returns `503 dependency_unavailable`. |
| Identity configuration in default app | `Implemented` but fail-closed | Without `AUTH_ISSUER`/`AUTH_AUDIENCE` the JWT resolver is `None`; protected routes return `401` without a token and `503` with any bearer token. There is no development bypass. |
| OpenAPI HTTP documentation | Disabled in app | `/docs`, `/redoc`, and `/openapi.json` are disabled (`docs_url=None`). Use Markdown contracts and examples. |
| `GET /ready` readiness probe | `Implemented` (partial) | Authenticated probe outside the MVP API contract; checks only PostgreSQL reachability, not search/embedding/LLM readiness. Open question Q12 remains unresolved. |
| Rate limiting / throttling | Not implemented | Only question length/character validation exists. Not required by the MVP specification, but no application-level protection exists. |
| Multi-turn conversation, streaming | Out of MVP scope | Single synchronous JSON request/response only. |
| Admin console, document update/archive/delete/reindex APIs, public evaluation endpoints | Out of MVP scope | `Planned` at roadmap level; not implemented. |

## Ingestion, Storage, and Lifecycle

| Limitation | Status | Impact / current behavior |
|---|---|---|
| Ingestion queue and worker | `Planned` | No Service Bus publisher/consumer, job schema, attempt persistence, dead-letter handling, or worker entry point. Callers invoke `IngestionPipeline.process` directly with bytes. |
| Source blob storage and source-key linkage | `Planned` | No blob port/adapter; `AZURE_STORAGE_*` settings are declared but unused. Pipeline requires caller-supplied bytes. |
| Idempotency store | `Planned` | `Idempotency-Key` replay/conflict behavior (`409`) is not implemented; no durable key store. |
| Reconciliation, activation/expiry, supersession sweeps | `Planned` | No periodic sweeps or repository lifecycle enumeration; a version that becomes effective later remains `indexed` rather than auto-activated, and expired versions are not archived/superseded automatically. |
| Search index lifecycle / removal | Open question Q2 | No status/removal operation in `SearchProvider`; superseded/archived chunks can remain in the index and consume candidate capacity. Query-time repository re-checks drop stale results, but index-side purge is impossible. |
| Deletion and purge verification | `Planned` | No deletion API or residual-content verification. |
| Malware scanning and quarantine | Excluded from MVP / `Planned` production blocker (Q1) | Upload validation is structural/content-type only. Do not ingest untrusted real documents. |
| Supported formats | PDF and UTF-8 TXT only | OCR, DOCX, HTML, Markdown, images, and scanned PDFs are excluded. PDF extraction depends on Azure Document Intelligence and is tested only with doubles. |
| File size and validation | Implemented at boundary | `AKSARA_MAX_UPLOAD_BYTES` default 26,214,400 bytes; encrypted/malformed PDFs and invalid UTF-8 rejected. No HTTP multipart parsing exists yet. |
| `DocumentMetadata` constraints | Implemented | Only `Internal`, `Confidential`, `Restricted`; `Public` is not representable. Extra fields rejected. |

## Running and Deployment

| Limitation | Status | Impact / current behavior |
|---|---|---|
| Live Azure verification | Not performed | Azure OpenAI (embeddings/chat), Azure AI Search (hybrid/semantic), Azure Document Intelligence, Service Bus, and Key Vault adapters exist in code but no live call was verified in this repository environment. |
| Managed PostgreSQL verification | Partial | Migrations and repositories are verified against a disposable local PostgreSQL 16 server in the final acceptance run and a PostgreSQL 17 service in CI; managed Azure PostgreSQL is not deployed or verified. |
| Docker image build | Verified in CI, not locally | The Dockerfile and Compose stack are implemented; local Docker was unavailable in the acceptance environment, while CI validates Compose configuration, builds the image, and passes the container `/health` startup check. |
| Local compose stack | Partial | `compose.yaml` defines the API, PostgreSQL, and Azurite services; no worker service or Service Bus emulator, and Azurite has no blob adapter yet. |
| OpenTofu infrastructure | Syntax/format only | `tofu fmt -check` and `tofu validate` pass; no `plan`/`apply`, remote state, or deployed environment exists. |
| CI pipeline | Implemented (partial) | Runs code quality, tests with a disposable PostgreSQL 17 service, deterministic RAG evaluation, container configuration/build/startup, and OpenTofu validation on PRs and `main`. No dependency/secret/image scanning, live/sandbox tests, or deployment. |
| Readiness/liveness in containers | Basic | Container `HEALTHCHECK` uses anonymous `GET /health`; `/ready` requires authentication and a database. |

## Retrieval and Generation

| Limitation | Status | Impact / current behavior |
|---|---|---|
| Live cross-language retrieval | Unverified | Production design uses bilingual metadata, Thai lexical normalization, and a multilingual embedding deployment with hybrid Azure AI Search. The offline lexical double cannot match Thai queries to English sources (`q-007`/`q-008` miss gold); live behavior is unmeasured. |
| Search adapter live behavior | Unverified | `AzureSearchProvider` query construction, filtering, ranking, and schema/identity checks are exercised only with SDK doubles. Real index capacity, semantic reranker availability, and rate limits are untested. |
| Two retrieval boundaries | Technical debt (T-01) | `RagService` calls `SearchProvider.search` directly; `RetrievalOrchestrator` exists and is tested but is not wired into the production question path. Both must be kept consistent. |
| Authorization configurability drift | Technical debt (T-02) | `generation/authorization.py` hardcodes query roles, `restricted_reader`, and `restricted-readers`; `retrieval/authorization.py` exposes a configurable policy. Custom role changes require source edits and may not propagate everywhere. |
| Per-document ACL, explicit deny, site scope, tenant isolation | Excluded from MVP (Q5) | Not representable in `UserContext`/`DocumentMetadata`; read policy is classification/department/role/group only. |
| Client metadata filters and query rewrite | Out of MVP scope | Only the submitted question string is used. No query expansion, translation, or metadata filters from clients. |
| Live generation quality | Unmeasured | `rag-v1` prompt, strict JSON parsing, citation validation, withholding, and abstention are implemented and tested with deterministic fakes. Azure OpenAI model behavior, answer accuracy, grounding, and citation support require human-reviewed live evaluation. |
| Evidence semantic verification | Partial | Output is checked for structure, labels, provenance, authorization, effective dates, and obvious secrets/instructions. Each answer sentence is not semantically verified against source text; human evaluation is `Planned`. |
| Prompt injection residual risk | Mitigated, not eliminated | Evidence is treated as untrusted/delimited, injection is detected, output/citations are validated, and unauthorized evidence is excluded before generation. An LLM can still be influenced within authorized evidence. |
| Model output robustness | Strict by design | Malformed/non-JSON/uncited output is withheld or abstains. Some valid-but-low-quality answers remain possible. |
| Answer model validation gap | Technical debt (T-08) | `Answer` validates that abstentions have no citations, but `disposition=answered` with empty citations is prevented only by `ResponseInterpreter`, not by the model itself. |

## Security, Identity, and Observability

| Limitation | Status | Impact / current behavior |
|---|---|---|
| Live Entra ID / JWKS verification | Not performed | RS256 verification, JWKS caching/rotation, issuer/audience/expiry checks, claim mapping, and overage rejection are tested with generated keys and a fake JWKS fetcher; no live tenant was used. |
| Fail-closed append-only audit sink | `Planned` (gap G-09) | Structured content-free `aksara.audit` events (authentication, authorization, status, retrieval denial, citation withholding, injection signal) are emitted to logs, but there is no durable append-only sink and no fail-closed behavior on sink failure. |
| Upload boundary via HTTP | `Planned` | Validation helpers exist and are tested, but the multipart error contract (`400/409/413/415/422`) and idempotency conflict semantics are not reachable through HTTP yet. |
| Secret and dependency scanning in CI | `Planned` | No scanner runs in CI. Manual checks and leak tests exist; `.env` remains untracked. |
| Service API keys | Disabled by design | Application uses `DefaultAzureCredential`/managed identity; Key Vault adapter is not wired. |
| Logging/telemetry privacy | Implemented with tests | Allow-listed JSON fields, central redaction, sanitized spans, and canary tests; diagnostic telemetry is best-effort. Audit sink durability remains missing. |
| Langfuse | Declared but not wired | `LANGFUSE_*` settings and dependency exist from ADR-0011; no client is instantiated and no data is sent. |
| Readiness probe contract | Open (Q12/T-09) | `/ready` is outside the shared API contract and checks only database reachability. |

## Configuration Wiring Gaps

Some settings declared in `Settings` and `.env.example` are not consumed by every runtime component because the composition root and worker are `Planned`:

- `IngestionSettings` has its own defaults; the manual ingestion wiring must map settings fields (as shown in the [API usage guide](api-usage.md)). `AKSARA_INGESTION_PIPELINE_VERSION`, `AKSARA_TOKENIZER_ENCODING`, ingest retry/sweep settings, and upload maximum are not automatically applied to all paths.
- `AzureOpenAIEmbeddingProvider` does not apply `AKSARA_EMBEDDING_TIMEOUT_SECONDS` or `AKSARA_EMBEDDING_MAX_RETRIES`; query embedding timeouts/retries are applied by the search adapter, while ingestion relies on pipeline retries and SDK defaults.
- RAG role names are hardcoded in `generation/authorization.py`; claim names and identity settings are wired, but authorization roles are not configurable from `Settings`.
- Storage, Service Bus, Key Vault, and Langfuse settings are declared without production consumers.
- `Answer`/response contract has no degraded-diagnostics field; retrieval degradation flags are internal.

## Evaluation and Quality Measurement

| Limitation | Status | Impact / current behavior |
|---|---|---|
| Release-gate dataset and corpus | `Planned` | Smoke dataset has 16 quality queries and 8 security cases; release gate requires at least 320 and 80 with stratum minimums and a larger synthetic corpus. Reports record `release_gate_eligible=false`. |
| Production evaluation capture | `Planned` (gap G-10) | Runner can read capture files; no production component writes `CaptureRecord` records keyed by `X-Request-ID`. `run-http` cannot complete end-to-end. |
| Committed smoke metrics | Simulated fixtures only | Generated with deterministic doubles; do not read recall/citation values as production quality. See [MVP evaluation report](../evaluation/mvp-evaluation-report.md). |
| Human review metrics | `not_evaluated` | Two-reviewer adjudication for answer accuracy, grounding, and citation support has not run; `reviewer_sign_off` is null. |
| Missing evaluation metrics | `Planned` | No NDCG@10, latency distributions, ingestion freshness, cost/token reporting per stage, conflict-disclosure rate, or per-family injection rates; `stage_timings_ms` is empty. |
| CI quality gates | Implemented (partial) | CI validates the golden dataset, reproduces the fixture smoke report, checks replay determinism, and blocks regressions; the `mvp-v1` threshold comparison is advisory and coverage has no fail-under threshold. Release-gate automation and live/provider evaluation remain `Planned`. |
| Security suite size | Smoke only | 8 cases versus 80 required for release gate; authorization cases include authorized controls. |

## Performance and Scalability

| Limitation | Status | Impact / current behavior |
|---|---|---|
| Benchmark provider boundary | Mock only | All benchmark scenarios use deterministic providers; real Azure OpenAI/AI Search/Document Intelligence, PostgreSQL, and Entra latency are unmeasured. |
| NFR-4 latency targets | Unmeasured | API p95 ≤ 8 s, retrieval p95 ≤ 2 s, ingestion freshness p95 ≤ 15 min cannot be evaluated without a deployed, real-provider benchmark. |
| Load, stress, and soak profiles | `Planned` | Only baseline concurrent scenarios exist over a 12-document synthetic dataset; no peak/stress/soak profiles or larger corpus runs. |
| PostgreSQL connection strategy | Known risk (B5) | `PostgresDatabase.connection` opens a connection per repository operation; no pooling/connection reuse, and PostgreSQL round trips were not measured. |
| Search index identity verification | Open (B3) | Index identity/schema is fetched and verified on each search/index call (one management request per query/job); caching policy is undecided. |
| Chunking CPU cost | Open (B4) | `tiktoken` chunking dominates ingestion CPU in the mock baseline; optimization would require byte-for-byte boundary/token-count equivalence tests. |
| Single-process CPU saturation | Observed | CPU-bound chunking and query normalization saturate one event loop under concurrency; horizontal scaling is the intended mitigation, not in-process tuning. |
| `tests/performance/` load suite | `Planned` | No pytest performance suite; benchmark harness tests are under `tests/benchmark/`. |

## Documentation Drift Outside This Change

Some architecture, contract, design, roadmap, and operations documents still carry pre-implementation status text (for example `docs/architecture/README.md`, `docs/contracts/README.md`, `docs/design/README.md`, `docs/specifications/README.md`, `docs/roadmap/README.md`, and `docs/operations/RUNBOOK.md`). The exact list and observed contradictions are recorded in [MVP evidence](mvp-evidence.md#documentation-inconsistencies-observed-outside-this-change) for a follow-up documentation refresh.

## Related Documents

- [MVP acceptance report](../release/mvp-acceptance-report.md)
- [MVP gap analysis](mvp-gap-analysis.md)
- [MVP evidence](mvp-evidence.md)
- [MVP evaluation report](../evaluation/mvp-evaluation-report.md)
- [MVP security review](../security/mvp-security-review.md)
- [Performance baseline](../operations/performance-baseline.md)
- [Benchmarks](../../benchmarks/README.md)
- [Open questions](../decisions/open-questions.md)
- [Implementation readiness](implementation-readiness.md)
