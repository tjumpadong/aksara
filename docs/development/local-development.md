# Local Development

## Purpose

This document describes how to run, test, and validate Aksara locally. The stack is recorded in [ADR-0011](../decisions/adr-0011-azure-technology-stack.md).

## Current State

- A FastAPI service skeleton exists with configuration, structured JSON logging, request IDs, OpenTelemetry bootstrap, common error handling, and `/health`.
- A `GET /ready` readiness probe is provided by the application foundation; it is not part of the MVP API contract (Q12) and is intended for local/container probes until the readiness contract is decided.
- PostgreSQL persistence for documents, versions, metadata, and chunks is implemented behind the shared `DocumentRepository` protocol plus a `DocumentChunkRepository` adapter in `src/aksara/repositories/`, with versioned SQL migrations.
- Baseline unit tests cover configuration, health, readiness, request IDs, log format, error handling, and migrations; integration tests cover PostgreSQL persistence and are skipped without a database.
- Shared MVP contracts, synthetic fixtures, mock adapters, and initial contract tests exist under `src/aksara/` and `tests/`.
- Ingestion, retrieval, generation, authorization, and evaluation remain `Planned`; see [implementation readiness](implementation-readiness.md) for blockers and workstream boundaries.
- Local PostgreSQL, Azurite, and the API container are defined in `compose.yaml`; see [Docker environment](docker.md) for the container workflow. Azure AI Search, Azure OpenAI, Service Bus, Document Intelligence, and Key Vault have no local emulators; use a fake or a sandbox subscription.

## Prerequisites

| Capability | Requirement |
|---|---|
| Python | 3.12 |
| Package manager | uv 0.11 or later |
| Containers | Docker with Compose for the local API, PostgreSQL, and Azurite stack |
| Cloud access | Azure CLI with a sandbox subscription, only when exercising Azure services |
| Infrastructure | OpenTofu 1.10 or later, only for infrastructure work |
| Git | Required |

## Setup

```bash
git clone https://github.com/tjumpadong/aksara.git
cd aksara
cp .env.example .env
```

Set a local-only PostgreSQL password in `.env`:

```dotenv
POSTGRES_PASSWORD=choose-a-local-password
DATABASE_URL=postgresql://aksara:choose-a-local-password@localhost:5432/aksara
```

Install dependencies and start local services:

```bash
uv sync
docker compose up -d postgres azurite
uv run python -m aksara.repositories.migrate
uv run uvicorn aksara.main:app --reload
```

The API starts without cloud configuration. Cloud-backed features fail with a clear configuration error until their endpoints and identity are provided.

To run the API itself in the container stack instead of a local Uvicorn process, follow [Docker environment](docker.md). The container path builds the image, applies migrations from the API entrypoint, and exposes `GET /health` on `127.0.0.1:8000`.

Verify the service:

```bash
curl -i http://127.0.0.1:8000/health
```

The response reports the service name, environment, and version; the `X-Request-ID` header carries the correlation ID.

`GET /ready` requires a valid bearer token (`Authorization: Bearer <token>`); without one it returns `401`. With a valid token it returns `503` until `DATABASE_URL` is configured and reachable, then `200` with the same identity fields. It is an application readiness probe only; the MVP API contract still exposes `/health` as the only anonymous endpoint.

## Commands

| Check | Command |
|---|---|
| Install dependencies | `uv sync` |
| Format | `uv run ruff format .` |
| Lint | `uv run ruff check .` |
| Type check | `uv run mypy` |
| Unit tests | `uv run pytest` |
| PostgreSQL integration tests | `AKSARA_TEST_DATABASE_URL=postgresql://... uv run pytest tests/integration` |
| Run the API | `uv run uvicorn aksara.main:app --reload` |
| Build the container | `docker build -t aksara:local .` |
| Run the container stack | `docker compose up --build -d` (see [Docker environment](docker.md)) |
| Validate infrastructure | `tofu -chdir=infra init -backend=false && tofu -chdir=infra validate` |

The same format, lint, type, and test commands run in [CI](ci.md). In CI, a disposable PostgreSQL service sets `AKSARA_TEST_DATABASE_URL` so PostgreSQL integration tests execute; locally they are skipped automatically unless `AKSARA_TEST_DATABASE_URL` points at a disposable PostgreSQL database — never point tests at a database you cannot reset. The CI pipeline also validates the golden dataset, deterministic fixture evaluation, container build and startup, and OpenTofu formatting and validation.

## Migrations

PostgreSQL schema migrations are versioned SQL files under `src/aksara/repositories/migrations/` and are tracked in a `schema_migrations` table:

| Operation | Command |
|---|---|
| Apply pending migrations | `uv run python -m aksara.repositories.migrate` |
| Roll back the most recent migration | `uv run python -m aksara.repositories.migrate --down` |

The runner reads `DATABASE_URL`, holds a PostgreSQL advisory lock while applying, and reports the applied or rolled-back version. It does not print the connection string.

## Azure Services

`DefaultAzureCredential` authenticates to Azure services. Locally, sign in with an account that has the least-privilege role on a sandbox resource:

```bash
az login
```

Service keys are disabled in the infrastructure baseline, so a connection string or account key will not work. Use the sandbox subscription's Entra roles.

Do not point a local environment at production data stores. Tests and fixtures use synthetic Thai and English content only.

## Environment Variables

- `.env.example` is the source of truth for names. Copy it to `.env`.
- Empty values are treated as unset.
- `.env` is ignored and must never be committed.
- Deployed environments use workload identity and Key Vault, not `.env` files.
- A missing value fails when the feature that needs it is used, with an error that names the setting.

## Synthetic Data

- All local data is synthetic.
- Thai and English fixtures cover policy, procedure, safety, and maintenance document types.
- Restricted and injection fixtures are added with the security test suite.
- Fixtures never contain real names, employee records, or production excerpts.
- Corpus versions used for evaluation are recorded.

## Debugging

- Use the `X-Request-ID` header to correlate a request across logs and traces.
- Logs are JSON on stdout with timestamp, level, logger, service, environment, message, request ID, trace ID, and span ID.
- Do not log document content, query text, prompts, completions, tokens, or personal data.
- To inspect spans and metrics locally without a collector or cloud subscription, set `AKSARA_OBSERVABILITY_CONSOLE_EXPORT=true` and `AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS=5` before starting uvicorn; see [Observability](../operations/observability.md).
- If content capture is unavoidable, use a local-only flag, synthetic data, and delete the output afterward.

## Common Problems

| Symptom | Likely cause | Resolution |
|---|---|---|
| `docker compose up` fails with `set POSTGRES_PASSWORD` | The local password is absent | Set `POSTGRES_PASSWORD` in `.env` |
| Startup fails on configuration | A required value for an enabled feature is absent | Follow the error; do not hard-code a secret |
| PostgreSQL rejects the connection | Wrong URL or the container is not healthy | Check `docker compose ps` and the `DATABASE_URL` |
| Migrations report `DATABASE_URL` required | The setting is missing or blank | Set `DATABASE_URL` in `.env`; never hard-code credentials |
| `GET /ready` returns 401 or 503 | The bearer token is missing, or the database is not configured or unreachable | Send `Authorization: Bearer <token>`, run migrations, check `DATABASE_URL`, then re-query |
| Azure calls fail with authentication errors | Not signed in or missing a role | Run `az login`; verify the sandbox role assignment |
| Search returns nothing | Index not created or not loaded | Create and load the index; check `AZURE_SEARCH_INDEX_NAME` |
| Tests pass locally but fail in CI | Toolchain drift | Use `uv sync --frozen` and the versions in `uv.lock` |
| `tofu validate` cannot find providers | Not initialized | Run `tofu -chdir=infra init -backend=false` |

## Related Documents

- [Docker environment](docker.md)
- [Coding standards](coding-standards.md)
- [Git workflow](git-workflow.md)
- [CI pipeline](ci.md)
- [Infrastructure baseline](../../infra/README.md)
- [Contributing](../../CONTRIBUTING.md)
- [Security policy](../../SECURITY.md)
