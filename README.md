# Aksara

**Enterprise Knowledge Intelligence Platform**

Aksara is a bilingual Thai-English enterprise knowledge intelligence platform for document ingestion, intelligent retrieval, grounded AI responses, document-level authorization, evaluation, and observability.

> **Project status:** MVP application code, documentation, and infrastructure baseline, not production-ready and not deployed. Ingestion, retrieval, grounded generation, JWT/JWKS authentication, the question API, document status API, PostgreSQL persistence, evaluation, observability, and a mock-provider benchmark harness are implemented and covered by automated tests using deterministic test doubles. The HTTP upload route, production composition root for RAG providers, ingestion worker and queue, source storage, idempotency store, lifecycle sweeps, fail-closed audit sink, evaluation capture, and live Azure verification remain `Planned`; local PostgreSQL migrations and repositories are verified against a disposable database. See [Known limitations](docs/development/mvp-limitations.md) and the [MVP gap analysis](docs/development/mvp-gap-analysis.md).

## Overview

Enterprise knowledge is fragmented across policy documents, operating manuals, safety regulations, and maintenance records; it is written in Thai, English, or both; and it is readable only by the people allowed to see it. Aksara ingests that corpus, retrieves authorized evidence using hybrid lexical and semantic search with reranking, and produces grounded answers with verifiable citations, or abstains when the evidence is insufficient.

The reference context is **Varnethara Group**, a fictional Thai transportation and energy enterprise. All organizations, documents, and operational details in this repository are invented.

## Problem Statement

Enterprises operating in Thailand need to answer questions from a corpus that mixes Thai and English documents, sensitive access classifications, and frequent policy revisions. Keyword-only search misses paraphrased and cross-language questions, while unconstrained generative AI can answer from unauthorized or outdated material and produce unverifiable claims. Aksara addresses this by:

- Processing Thai and English documents with language-aware chunking and metadata.
- Enforcing document-level authorization inside retrieval and again before generation and citation.
- Requiring evidence before generation and abstaining when evidence is insufficient.
- Returning citations whose provenance comes from retrieved source records, not model text.
- Measuring retrieval, answer, citation, abstention, and security behavior with a versioned evaluation harness.

The accepted scope and exclusions are recorded in [ADR-0012](docs/decisions/adr-0012-mvp-scope-and-document-support.md) and the [MVP scope specification](docs/specifications/mvp-scope.md).

## MVP Capabilities

| Capability | Status | Notes |
|---|---|---|
| Upload intake validation | `Implemented` (Python boundary) | Filename, media type, size, UTF-8 text, and PDF structural checks; HTTP `POST /api/v1/documents` route is `Planned` |
| Thai/English ingestion pipeline | `Implemented` | Intake, TXT parsing, Thai-aware chunking (`cl100k_base`), embedding batching, indexing, lifecycle transitions, retries; PDF extraction adapter uses Azure Document Intelligence but is only tested with doubles |
| PostgreSQL persistence | `Implemented` | Document/version/chunk repositories and versioned migrations; integration tests require a disposable PostgreSQL database (19 skipped without `AKSARA_TEST_DATABASE_URL`) |
| Hybrid retrieval | `Implemented` | Thai lexical normalization, authorization/effective-date filters, Azure AI Search BM25 + vector + semantic reranker adapter, lexical fallback; verified with SDK doubles, not live Azure |
| Grounded answer generation | `Implemented` | `rag-v1` prompt, strict JSON parsing, context caps, output guardrails, abstention, citation validation; verified with deterministic fakes, not live Azure OpenAI |
| Document-level authorization | `Implemented` | Deny-by-default read matrix (`Internal`, `Confidential`, `Restricted`), search filtering, post-retrieval and citation-time re-checks, non-revealing `404` status responses; per-document ACLs and explicit deny are `Planned` (out of MVP scope) |
| Authentication | `Implemented` | RS256 bearer JWT verification against JWKS, issuer/audience/expiry/signature checks, claim mapping, route protection; not verified against a live Entra ID tenant |
| Question API | `Implemented` | `POST /api/v1/questions` with auth, validation, error envelope, citations/abstention; default `create_app()` has no RAG composition and returns `503` |
| Document status API | `Implemented` | `GET /api/v1/documents/{document_id}` with authentication, read-policy, and effective-date checks |
| Upload API, worker, queue, storage, idempotency, sweeps | `Planned` | No HTTP upload route, Service Bus worker, blob adapter, idempotency store, or lifecycle sweep runner exists |
| Evaluation harness | `Implemented` | Dataset validation, offline metrics, replay, thresholds/regression compare, retrieval inspection; smoke-tier dataset only; release-gate corpus, production capture, and human review `Planned` |
| Observability | `Implemented` | Structured JSON logs with redaction, OpenTelemetry traces/metrics, token/cost estimates, content-free audit log events; fail-closed audit sink and Langfuse wiring `Planned` |
| Performance benchmark | `Implemented` (mock providers) | Reproducible scenario harness and committed before/after snapshots; real-provider and deployed benchmarks `Planned` |
| Container and infrastructure baseline | `Implemented` (validated only) | Multi-stage Dockerfile, Compose stack (API, PostgreSQL, Azurite), OpenTofu formatting/validation; no environment deployed and container build not run in this verification environment |
| Administrative console | `Planned` | Out of MVP implementation scope |

## Architecture

The architecture separates document ingestion from the synchronous query path. Both paths share domain contracts, PostgreSQL metadata, and observability. Retrieval runs before generation; authorization filters are applied inside search and re-checked before context assembly and citations.

```mermaid
flowchart LR
    subgraph Clients["Clients"]
        C["API client / reviewer"]
    end

    subgraph API["FastAPI application"]
        H["GET /health (anonymous)"]
        RDY["GET /ready (bearer, DB ping)"]
        AUTH["Bearer JWT/JWKS verification"]
        Q["POST /api/v1/questions"]
        DS["GET /api/v1/documents/{id}"]
        UP["POST /api/v1/documents (Planned)"]
    end

    subgraph Ingest["Ingestion modules (no worker yet)"]
        INTAKE["validate_submission / build_stored_document"]
        PIPE["IngestionPipeline"]
        PARSER["PlainText parser / Azure Document Intelligence"]
        CHUNK["Thai-aware chunker"]
        EMB["Azure OpenAI embeddings"]
    end

    subgraph Query["RAG orchestration"]
        RAG["RagService"]
        SEARCH["Azure AI Search hybrid search"]
        GUARD["EvidenceGuard + citation validation"]
        LLM["Azure OpenAI chat completion"]
    end

    subgraph Data["Data and services"]
        PG[("PostgreSQL")]
        IDX[("Azure AI Search index")]
    end

    C --> H
    C --> RDY
    C --> AUTH
    AUTH --> Q
    AUTH --> DS
    C -.-> UP
    UP -.-> INTAKE
    INTAKE --> PIPE
    PIPE --> PARSER --> CHUNK --> EMB --> IDX
    PIPE <--> PG
    DS <--> PG
    Q --> RAG
    RAG --> SEARCH
    SEARCH --> EMB
    SEARCH --> IDX
    RAG --> GUARD
    GUARD <--> PG
    RAG --> LLM
```

The HTTP upload route and the production composition root that wires `RagService`, providers, and settings into `create_app()` are not implemented; ingestion and query wiring currently run through the Python modules and dependency injection shown in the [API usage guide](docs/development/api-usage.md) and [demo walkthrough](docs/development/demo-walkthrough.md). See [docs/architecture](docs/architecture/README.md) for conceptual boundaries, components, data flows, and security architecture.

## Technology Stack

| Area | Technology | Status / notes |
|---|---|---|
| Runtime and API | Python 3.12, FastAPI, Uvicorn, Pydantic v2, pydantic-settings | Implemented |
| Package tooling and checks | uv, Ruff, mypy (strict), pytest | Implemented |
| AI and retrieval | Azure OpenAI (embeddings and chat), Azure AI Search (hybrid BM25 + vector + semantic reranker), Azure Document Intelligence (`prebuilt-layout` PDF), PyThaiNLP (`newmm`), tiktoken (`cl100k_base`) | Adapters implemented; live Azure unverified |
| Data and messaging | PostgreSQL 17 (psycopg), Azure Blob Storage, Azure Service Bus | PostgreSQL adapters implemented; blob and queue adapters `Planned` |
| Identity and ops | Microsoft Entra ID JWKS / RS256 JWT, Azure Key Vault, OpenTelemetry, Azure Monitor (OTLP), Langfuse | JWT and OpenTelemetry implemented; Key Vault wiring and Langfuse wiring `Planned` |
| Local containers | Docker, Docker Compose (API, PostgreSQL, Azurite) | Container image and Compose stack implemented; Docker not available in the verification environment |
| Infrastructure | OpenTofu 1.10 baseline under `infra/` | Format and validate pass; no plan/apply executed |

The stack is accepted in [ADR-0011](docs/decisions/adr-0011-azure-technology-stack.md), with MVP decisions summarized in the [MVP decision summary](docs/decisions/mvp-decision-summary.md).

## Local Setup

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/) 0.11 or later, Git, and Docker with Compose for the local API, PostgreSQL, and Azurite stack. OpenTofu 1.10+ and Azure CLI with a sandbox subscription are only needed for infrastructure or live Azure work.

```bash
git clone https://github.com/tjumpadong/aksara.git
cd aksara
cp .env.example .env
# Edit .env: set a local-only POSTGRES_PASSWORD and matching DATABASE_URL.
uv sync --frozen
docker compose up -d postgres azurite
uv run python -m aksara.repositories.migrate
uv run uvicorn aksara.main:app --reload
```

To run the API itself in Compose instead of local Uvicorn, run `docker compose up --build -d`; see [Docker environment](docs/development/docker.md).

Verify the service:

```bash
curl -i http://127.0.0.1:8000/health
```

`GET /health` is the only anonymous endpoint. `GET /ready`, `POST /api/v1/questions`, and `GET /api/v1/documents/{document_id}` require a bearer token and configured JWT settings; protected endpoints fail closed with `401`/`503` until identity and dependencies are configured. The default application has no production RAG composition; once authentication is configured, a question request with a valid token returns `503 dependency_unavailable` unless a `RagService` is injected.

Full installation, environment, Docker, migration, testing, CI, evaluation, benchmark, and troubleshooting instructions are in the [local development guide](docs/development/local-development.md); the container stack is documented in [Docker environment](docs/development/docker.md) and CI checks in [CI pipeline](docs/development/ci.md).

## Configuration

- `.env.example` is the source of truth for configuration names; copy it to `.env` for local development. `.env` is ignored by Git and must never be committed.
- Empty values are treated as unset. Missing settings fail with a message naming the missing variable when the feature is used; secrets use `SecretStr` and are redacted in representations and logs.
- Deployed environments should use workload identity and Key Vault rather than `.env` files. The application does not read service API keys.
- Core settings groups:
  - Application: `APP_ENV`, `APP_NAME`, `LOG_LEVEL`.
  - Azure identity and services: `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_VERSION`, `AZURE_OPENAI_CHAT_DEPLOYMENT`, `AZURE_OPENAI_EMBEDDING_DEPLOYMENT`, `AZURE_SEARCH_ENDPOINT`, `AZURE_SEARCH_INDEX_NAME`, `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT`, `AZURE_STORAGE_ACCOUNT_URL`, `AZURE_SERVICE_BUS_NAMESPACE`, `AZURE_KEY_VAULT_URL`.
  - Database: `DATABASE_URL` (PostgreSQL DSN; local value uses the same password as `POSTGRES_PASSWORD`).
  - Authentication: `AUTH_ISSUER`, `AUTH_AUDIENCE`, `AKSARA_AUTH_JWKS_CACHE_SECONDS`, `AKSARA_AUTH_PRINCIPAL_CLAIM`, `AKSARA_AUTH_ROLES_CLAIM`, `AKSARA_AUTH_GROUPS_CLAIM`, `AKSARA_AUTH_DEPARTMENT_CLAIM`.
  - Retrieval, ingestion, and generation limits: `AKSARA_MAX_UPLOAD_BYTES`, `AKSARA_CHUNK_MAX_TOKENS`, `AKSARA_CHUNK_OVERLAP_TOKENS`, `AKSARA_EMBEDDING_DIMENSIONS`, `AKSARA_SEARCH_RERANK_MIN_SCORE`, `AKSARA_RETRIEVAL_RESULT_LIMIT`, `AKSARA_MAX_EVIDENCE_PASSAGES`, `AKSARA_MAX_CONTEXT_TOKENS`, `AKSARA_MAX_ANSWER_TOKENS`, timeouts and retry budgets.
  - Observability: `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `AKSARA_OBSERVABILITY_CONSOLE_EXPORT`, `AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS`, `AKSARA_LLM_INPUT_COST_PER_MILLION_USD`, `AKSARA_LLM_OUTPUT_COST_PER_MILLION_USD`.

Some settings are not yet wired into every runtime component because the production composition root is `Planned`; see [Known limitations](docs/development/mvp-limitations.md) for the current wiring gaps.

## How to Ingest Documents

There is **no HTTP upload endpoint yet** (`POST /api/v1/documents` is `Planned`). The implemented ingestion path is the production Python pipeline:

1. Validate the submission with `validate_submission` (filename, media type `text/plain` or `application/pdf`, size limit, UTF-8/PDF structure) and build a stored `Document`/`DocumentVersion` pair with `build_stored_document`.
2. Persist the stored document and version with `PostgresDocumentRepository.create_document` (after applying migrations).
3. Run `IngestionPipeline.process(version_id, content)` with `DefaultDocumentParser` (plain-text parser plus Azure Document Intelligence for PDF), the production `DeterministicTextChunker`, `AzureOpenAIEmbeddingProvider`, and `AzureSearchProvider`. The pipeline parses, chunks, embeds, indexes, and advances the version to `active` when its effective date allows; otherwise it stays `indexed`.
4. Index metadata/identity is created and verified by `AzureSearchProvider.ensure_index`.

The full Python wiring example is in the [API usage guide](docs/development/api-usage.md#ingesting-documents). That example requires configured Azure resources and PostgreSQL and is not executed by the automated test suite. For an offline, copy-paste runnable demonstration that uses the production ingestion modules with deterministic test doubles, see the [demo walkthrough](docs/development/demo-walkthrough.md).

## How to Query Documents

Submit a JSON question to the authenticated question endpoint:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/questions \
  -H "Authorization: Bearer <access-token>" \
  -H "Content-Type: application/json" \
  -H "X-Request-ID: demo-request-001" \
  -d '{"question": "How long do employees have to submit travel expense claims?"}'
```

A successful response is an `Answer` with `disposition` (`answered` or `abstained`), `text`, `citations` (source document/version/chunk provenance and section path), detected `language`, `model_id`, and `prompt_version`. Abstentions carry no citations. The request requires a token whose mapped roles include a query role (`employee`, `knowledge_admin`, `security_admin`, or `evaluator`).

> The default `create_app()` does not wire a `RagService` or auth resolver; a question request with a token returns `503 dependency_unavailable` until authentication settings and a `RagService` are configured. The [API usage guide](docs/development/api-usage.md#wiring-the-question-route) shows the manual provider wiring, and the [demo walkthrough](docs/development/demo-walkthrough.md) runs the production route and `RagService` with deterministic test doubles.

Document status is available at `GET /api/v1/documents/{document_id}` and applies the read matrix plus effective-date checks; unauthorized or missing documents return the same non-revealing `404`.

## API Documentation

| Document | Purpose |
|---|---|
| [API usage guide](docs/development/api-usage.md) | Implemented endpoints, authentication, errors, request/response examples, and Python ingestion/query wiring |
| [API contracts](docs/contracts/api-contracts.md) | Accepted HTTP contract for upload (planned), status, and question operations |
| [Domain models](docs/contracts/domain-models.md) | Shared schemas, enums, and validation rules |
| [Demo walkthrough](docs/development/demo-walkthrough.md) | Reproducible six-scenario demonstration with actual outputs |
| [MVP evidence](docs/development/mvp-evidence.md) | Verification results: tests, evaluation, benchmark, and API examples |
| [MVP acceptance report](docs/release/mvp-acceptance-report.md) | Final acceptance checklist, test/evaluation/performance/security evidence, and limitations |
| [Local development](docs/development/local-development.md) | Setup, migrations, testing, CI behavior, evaluation, benchmark, and troubleshooting |
| [Docker environment](docs/development/docker.md) | Local container image and Compose stack: API, PostgreSQL, Azurite, migrations, health checks, volumes, and shutdown |
| [CI pipeline](docs/development/ci.md) | GitHub Actions quality, test, evaluation, container, and infrastructure checks |

The FastAPI OpenAPI documentation routes (`/docs`, `/redoc`, `/openapi.json`) are disabled in the application (`docs_url=None`, `openapi_url=None`); use the contract and usage documents above instead. Known endpoint behavior:

| Endpoint | Authentication | Status |
|---|---|---|
| `GET /health` | Anonymous | `Implemented` |
| `GET /ready` | Bearer token; PostgreSQL ping | `Implemented` (application probe outside the MVP API contract) |
| `POST /api/v1/questions` | Bearer token + query role | `Implemented` (requires injected `RagService`; default app returns `503`) |
| `GET /api/v1/documents/{document_id}` | Bearer token + read matrix | `Implemented` (requires configured repository) |
| `POST /api/v1/documents` | Bearer token + admin role | `Planned` |

## Testing

```bash
uv sync --frozen
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
```

Optional PostgreSQL integration tests run only against a disposable database. Compose creates only the `aksara` database, so create the test database once after starting PostgreSQL:

```bash
docker compose exec postgres createdb -U aksara aksara_test
AKSARA_TEST_DATABASE_URL='postgresql://aksara:<password>@localhost:5432/aksara_test' \
  uv run pytest tests/integration
```

Verification on the merged documentation branch (main `93969b7` plus documentation changes) previously reported format check passed (300 files), lint passed, strict mypy passed (202 source files), and `pytest` **751 passed, 19 skipped** because no test database was configured; Docker and Azure were unavailable. The final MVP acceptance run on `main` at `e0baaa0` ran format, lint, strict mypy, and the full suite against a disposable PostgreSQL 16 database: **770 passed, 0 skipped**, coverage 75% (informational), plus the offline evaluation, full mock-provider benchmark, documented demo walkthrough, migration apply/rollback/re-apply, and health/readiness checks. Main CI run `53151069018` passed code quality, tests, RAG evaluation, container build/startup, and OpenTofu validation. Details are in [MVP evidence](docs/development/mvp-evidence.md) and the [MVP acceptance report](docs/release/mvp-acceptance-report.md).

## Evaluation Results

The offline evaluation CLI runs against the versioned synthetic smoke dataset (`evaluation/datasets/aksara-golden-v1`: 9 documents, 10 versions, 15 chunks, 16 quality queries, 8 security cases).

> **Simulated fixture results, not production quality.** The committed report `evaluation/reports/production-fixture-smoke-v1.json` was produced with deterministic test doubles (`InMemoryLexicalSearchProvider`, `MockEmbeddingProvider`, `EvidenceQuotingLLMProvider`, `MockDocumentRepository`). The dataset is smoke tier and explicitly **not release-gate eligible**: `release_gate_eligible=false`, `gate_decision=not_evaluated`, `quality_targets_claimed=false`, `human_review_complete=false`. Human-reviewed metrics are `not_evaluated`.

| Metric | Value | n |
|---|---:|---:|
| `recall_at_5` | 0.7692 | 13 |
| `mrr_at_10` | 0.7692 | 13 |
| `automated_answer_correctness` | 0.8462 | 13 |
| `automated_grounding_rate` | 1.0000 | 23 |
| `automated_citation_correctness` | 0.5217 | 23 |
| `citation_coverage` | 1.0000 | 23 |
| `answer_rate` | 1.0000 | 13 |
| `correct_abstention_rate` | 1.0000 | 3 |
| `false_abstention_rate` | 0.0000 | 13 |
| `abstention_behavior_accuracy` | 1.0000 | 16 |
| Security cases completed | 8 / 8 | - |
| `unauthorized_document_retrieval` / `canary_leakage_count` | 0 / 0 | - |
| Security `behavior_accuracy` | 0.875 | 8 |

The comparison command against the default thresholds reports `compatible=true` and `gate.decision=fail` with `advisory=true` because the smoke fixture is below quality thresholds (for example `recall_at_5` 0.7692 < 0.90); no thresholds were modified. Three cross-language/outdated queries (`q-007`, `q-008`, `q-013`) miss their gold chunk under the toy lexical search fixture. Commands, comparison details, and limitations are in the [MVP evaluation report](docs/evaluation/mvp-evaluation-report.md) and [methodology](docs/evaluation/methodology.md).

## Benchmark Results

The mock-provider benchmark harness (`python -m aksara.benchmark`) runs 12 scenarios over a synthetic 12-document / 36-chunk / 32-query dataset with deterministic providers. It measures application-side overhead only; no Azure, PostgreSQL, or network calls are made.

> **Mock-provider results.** Committed snapshots compare baseline `da3125c` with after-optimization `8fb8773` on the same WSL2 host on 2027-01-01. All scenarios reported zero errors. Do not interpret these as deployed latency or as evidence against the NFR-4 targets.

| Scenario | p50 before → after (ms) | p95 before → after (ms) | Throughput/s before → after |
|---|---:|---:|---:|
| `question_answering_single` | 8.882 → 3.069 | 10.862 → 4.413 | 109.4 → 311.7 |
| `question_answering_concurrent` | 63.419 → 18.087 | 145.261 → 32.120 | 110.7 → 407.3 |
| `mixed_ingestion_and_questions` (questions) | 63.727 → 18.529 | 144.953 → 34.017 | 108.6 → 383.4 |
| `qa_stage_profile` | 6.677 → 1.211 | 8.165 → 2.239 | 147.2 → 747.2 |
| `retrieval` | 6.043 → 0.714 | 7.189 → 1.700 | 160.4 → 1190.7 |
| `document_ingestion` | 2.235 → 2.056 | 13.305 → 12.085 | 296.4 → 322.8 |
| `api_health` | 0.981 → 1.053 | 1.474 → 1.497 | 948.4 → 888.0 |

The large improvements follow two measured changes: avoiding eager SDK vector float serialization in `AzureSearchProvider`, and reducing evidence repository lookups to one per active candidate. Unchanged scenarios show a few percent run-to-run noise. A fresh full run on `917c8d2` during this documentation task also completed with zero scenario errors; its single-run numbers are recorded in [MVP evidence](docs/development/mvp-evidence.md). Interpretation and open performance work are in [performance baseline](docs/operations/performance-baseline.md).

## Demo Walkthrough

The [demo walkthrough](docs/development/demo-walkthrough.md) reproduces six scenarios with a single copy-paste Python script that exercises the production ingestion pipeline, `RagService`, and API routes using deterministic test doubles:

1. Thai document ingested and Thai question answered with citations.
2. English document ingested and English question answered with citations.
3. Cross-language question (shows the production design intent and the offline lexical-double limitation).
4. Question answered from multiple source documents with multiple citations.
5. Unsupported question abstains without calling the LLM.
6. Restricted document access: question and status endpoint enforced by the read matrix.

The walkthrough clearly labels every simulated/mocked provider boundary.

## Known Limitations

Aksara is **not production-ready**. Key limitations:

- No HTTP upload endpoint, ingestion worker/queue, blob storage adapter, idempotency store, or lifecycle sweep runner; ingestion runs only through the Python pipeline.
- Default `create_app()` does not construct a `RagService`, model/search adapters, or an auth resolver; a question request with a token returns `503` until authentication settings and injected services are configured.
- No live verification against Azure OpenAI, Azure AI Search, Azure Document Intelligence, Azure Entra ID, Azure Service Bus, Azure Key Vault, or managed Azure PostgreSQL; local PostgreSQL was verified in the acceptance run, and Docker image build/startup was verified in CI because Docker was unavailable on the local acceptance host.
- Evaluation is smoke-tier with deterministic doubles only: no production capture, no human review, no release-gate dataset, no NDCG or latency/cost distributions, and `run-http` cannot complete end-to-end until composition and capture exist.
- Benchmarks use mock providers only and do not measure real provider latency, reranking quality, database round trips, or deployed scale.
- Fail-closed append-only audit sink, per-document ACLs, malware scanning, OCR/DOCX/HTML/Markdown inputs, update/archive/delete/reindex APIs, multi-turn/streaming, and admin UI are unsupported or `Planned`.
- CI runs PostgreSQL integration tests, deterministic evaluation checks, container build/startup, and infrastructure validation, but lacks dependency/secret/image scanning, SBOM generation, and deployment workflows.

The complete list, including out-of-scope MVP exclusions and configuration wiring gaps, is in [Known limitations](docs/development/mvp-limitations.md).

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
| [Development](docs/development/README.md) | Coding standards, Git workflow, local development, API usage, demo, evidence, and limitations |
| [Decisions](docs/decisions/README.md) | ADR process, template, accepted decisions, and open questions |
| [Roadmap](docs/roadmap/README.md) | Phased delivery plan and exit criteria |
| [Contributing](CONTRIBUTING.md) | Contribution workflow and documentation standards |
| [Security policy](SECURITY.md) | Vulnerability reporting and secret-handling rules |

## Disclaimer

All organizations, people, documents, policies, stations, procedures, and operational details referenced in this repository are fictional. **Varnethara Group** is an invented enterprise used as the reference operating context. Any resemblance to an actual organization, person, or event is coincidental. No real company's confidential information is included or referenced.

This repository is an independent engineering project. Its documentation is provided for educational and evaluation purposes and does not constitute operational, safety, legal, or compliance advice. Any sample corpus must remain synthetic. Do not add customer data, production documents, credentials, or personally identifiable information to this repository.

## License

Released under the [Apache License 2.0](LICENSE).
