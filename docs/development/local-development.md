# Local Development

## Purpose

This document describes how to run, test, and validate Aksara locally. The stack is recorded in [ADR-0011](../decisions/adr-0011-azure-technology-stack.md).

## Current State

- A FastAPI service skeleton exists with configuration, structured JSON logging, request IDs, OpenTelemetry bootstrap, and a `/health` endpoint.
- Baseline unit tests cover configuration, health, request IDs, and the log format.
- Shared MVP contracts, synthetic fixtures, mock adapters, and initial contract tests exist under `src/aksara/` and `tests/`.
- Ingestion, retrieval, generation, authorization, and evaluation remain `Planned`; see [implementation readiness](implementation-readiness.md) for blockers and workstream boundaries.
- Local PostgreSQL and Azurite are defined in `compose.yaml`. Azure AI Search, Azure OpenAI, Service Bus, Document Intelligence, and Key Vault have no local emulators; use a fake or a sandbox subscription.

## Prerequisites

| Capability | Requirement |
|---|---|
| Python | 3.12 |
| Package manager | uv 0.11 or later |
| Containers | Docker with Compose for local PostgreSQL and Azurite |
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
uv run uvicorn aksara.main:app --reload
```

The API starts without cloud configuration. Cloud-backed features fail with a clear configuration error until their endpoints and identity are provided.

Verify the service:

```bash
curl -i http://127.0.0.1:8000/health
```

The response reports the service name, environment, and version; the `X-Request-ID` header carries the correlation ID.

## Commands

| Check | Command |
|---|---|
| Install dependencies | `uv sync` |
| Format | `uv run ruff format .` |
| Lint | `uv run ruff check .` |
| Type check | `uv run mypy` |
| Unit tests | `uv run pytest` |
| Run the API | `uv run uvicorn aksara.main:app --reload` |
| Build the container | `docker build -t aksara:local .` |
| Validate infrastructure | `tofu -chdir=infra init -backend=false && tofu -chdir=infra validate` |

The same format, lint, type, and test commands run in CI. Integration, security, and benchmark commands will be added with those capabilities.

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
- Logs are JSON on stdout with timestamp, level, logger, message, and request ID.
- Do not log document content, query text, prompts, completions, tokens, or personal data.
- If content capture is unavoidable, use a local-only flag, synthetic data, and delete the output afterward.

## Common Problems

| Symptom | Likely cause | Resolution |
|---|---|---|
| `docker compose up` fails with `set POSTGRES_PASSWORD` | The local password is absent | Set `POSTGRES_PASSWORD` in `.env` |
| Startup fails on configuration | A required value for an enabled feature is absent | Follow the error; do not hard-code a secret |
| PostgreSQL rejects the connection | Wrong URL or the container is not healthy | Check `docker compose ps` and the `DATABASE_URL` |
| Azure calls fail with authentication errors | Not signed in or missing a role | Run `az login`; verify the sandbox role assignment |
| Search returns nothing | Index not created or not loaded | Create and load the index; check `AZURE_SEARCH_INDEX_NAME` |
| Tests pass locally but fail in CI | Toolchain drift | Use `uv sync --frozen` and the versions in `uv.lock` |
| `tofu validate` cannot find providers | Not initialized | Run `tofu -chdir=infra init -backend=false` |

## Related Documents

- [Coding standards](coding-standards.md)
- [Git workflow](git-workflow.md)
- [Infrastructure baseline](../../infra/README.md)
- [Contributing](../../CONTRIBUTING.md)
- [Security policy](../../SECURITY.md)
