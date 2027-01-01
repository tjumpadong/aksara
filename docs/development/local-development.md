# Local Development

## Purpose

This document describes how to install, run, test, evaluate, benchmark, and validate Aksara locally. The stack is recorded in [ADR-0011](../decisions/adr-0011-azure-technology-stack.md).

## Current State

- The FastAPI service exposes `GET /health` (anonymous), authenticated `GET /ready` (PostgreSQL readiness probe outside the MVP API contract), `POST /api/v1/questions`, and `GET /api/v1/documents/{document_id}`.
- JWT/JWKS bearer authentication, claim mapping, and route protection are implemented in `src/aksara/api/auth.py`. Protected endpoints fail closed with `503` when a resolver or dependency is not configured.
- The ingestion core, retrieval engine, grounded RAG orchestration, PostgreSQL persistence adapters with versioned migrations, evaluation harness, observability, and mock-provider benchmark harness are `Implemented` against shared contracts and deterministic test doubles.
- `create_app()` accepts injected dependencies. The default application does **not** construct a `RagService`, model/search adapters, an auth resolver, or a production composition root; a question request with a token returns `503 dependency_unavailable` until authentication settings and a `RagService` are configured. There is **no HTTP upload route** (`POST /api/v1/documents` is `Planned`).
- PostgreSQL persistence is implemented, and integration tests run against a disposable database; `compose.yaml` defines the `api`, `postgres`, and `azurite` services, and CI provisions a disposable PostgreSQL 17 service for integration tests. See [Docker environment](docker.md) for the container workflow. Azure OpenAI, Azure AI Search, Azure Document Intelligence, Service Bus, and Key Vault have no local emulators; tests use deterministic doubles.
- Ingestion worker/queue, source blob storage, idempotency store, lifecycle sweeps, fail-closed audit sink, evaluation capture, and live Azure verification remain `Planned`. See [Known limitations](mvp-limitations.md) and the [MVP gap analysis](mvp-gap-analysis.md).

## Prerequisites

| Capability | Requirement |
|---|---|
| Python | 3.12 (`.python-version` pins `3.12`) |
| Package manager | uv 0.11 or later (CI and container build pin `0.11.16`) |
| Containers | Docker with Compose for the local API, PostgreSQL, and Azurite stack |
| Cloud access | Azure CLI with a sandbox subscription, only when exercising Azure services |
| Infrastructure | OpenTofu 1.10 or later, only for infrastructure work |
| Git | Required |

## Installation

```bash
git clone https://github.com/tjumpadong/aksara.git
cd aksara
uv sync --frozen
```

`uv sync --frozen` installs the locked runtime and development dependencies from `uv.lock` into `.venv`. The project is installed in editable mode, so `uv run ...` commands use the checkout.

## Environment Setup

1. Copy the template and create a local-only file:

   ```bash
   cp .env.example .env
   ```

2. Set a local-only PostgreSQL password and matching connection string in `.env`:

   ```dotenv
   POSTGRES_PASSWORD=choose-a-local-password
   DATABASE_URL=postgresql://aksara:choose-a-local-password@localhost:5432/aksara
   ```

3. Keep the remaining values empty unless you are exercising that feature. Empty values are treated as unset.

Rules for configuration:

- `.env.example` is the source of truth for variable names. `.env` is ignored by Git and must never be committed.
- Do not add endpoints, keys, tokens, passwords, or connection strings to `.env.example`.
- Deployed environments use workload identity and Key Vault; the application does not read service API keys.
- `DATABASE_URL` is a `SecretStr`; errors name the missing setting without echoing values, and logs redact credential-shaped strings.
- Authentication requires `AUTH_ISSUER` (HTTPS except loopback development issuers), `AUTH_AUDIENCE`, and a JWKS endpoint discovered from `{AUTH_ISSUER}/.well-known/openid-configuration` (or a supplied `jwks_url` in code). Claim names default to `sub`, `roles`, `groups`, and `department`.
- Observability can be inspected locally without a collector by setting `AKSARA_OBSERVABILITY_CONSOLE_EXPORT=true` and `AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS=5` before starting Uvicorn; see [Observability](../operations/observability.md).
- The full variable list with defaults and comments is in [`.env.example`](../../.env.example).
- Some component defaults (ingestion settings, hardcoded authorization role names, embedding adapter timeout/retry) are not yet mapped from `Settings` because the composition root is `Planned`; see [Known limitations](mvp-limitations.md).

## Local Services and Database

Local PostgreSQL 17, Azurite, and the API container are defined in [`compose.yaml`](../../compose.yaml); see [Docker environment](docker.md) for the full container stack. For host-process development, start only PostgreSQL and Azurite:

```bash
docker compose up -d postgres azurite
docker compose ps
```

Apply or roll back PostgreSQL migrations:

```bash
uv run python -m aksara.repositories.migrate
uv run python -m aksara.repositories.migrate --down
```

The migration runner reads `DATABASE_URL`, acquires a PostgreSQL advisory lock, tracks applied files in `schema_migrations`, and prints only the version(s) applied or rolled back. It never prints the connection string. Migration SQL lives in `src/aksara/repositories/migrations/`.

Azurite is available on ports `10000`–`10002`, but the blob storage adapter is not implemented in source yet; `AZURE_STORAGE_*` settings are declared only.

## Running the API

```bash
uv run uvicorn aksara.main:app --reload
```

The API starts without cloud configuration. Cloud-backed features fail with a clear configuration error until their endpoints and identity are provided.

To run the API itself in the container stack instead of a local Uvicorn process, follow [Docker environment](docker.md). The container path builds the image, applies migrations from the API entrypoint, and exposes `GET /health` on `127.0.0.1:8000`.

Verify liveness and request correlation:

```bash
curl -i http://127.0.0.1:8000/health
```

The response reports `status`, `service`, `environment`, and `version`; the `X-Request-ID` response header echoes a valid caller-supplied ID or contains a generated one. The default application starts without cloud configuration.

Protected endpoints fail closed:

- `GET /ready` without a bearer token returns `401`. With a valid token it returns `503` until a JWT resolver is configured and `DATABASE_URL` is reachable, then `200` with the same identity fields.
- `POST /api/v1/questions` without a token returns `401`; with authentication configured but no injected `RagService`, it returns `503 dependency_unavailable`.
- `GET /api/v1/documents/{document_id}` requires authentication, a query role, configured `DATABASE_URL`, and read-policy/effective-date authorization; unauthorized or missing documents return the same `404`.

The default FastAPI OpenAPI routes (`/docs`, `/redoc`, `/openapi.json`) are disabled. See [API usage](api-usage.md) for request/response examples and the manual provider wiring needed to serve questions locally against real services. For an offline demonstration with deterministic test doubles, see the [demo walkthrough](demo-walkthrough.md).

## Docker Usage

Build the application image (multi-stage Python 3.12 build, non-root `aksara` user, exposes port `8000`, healthcheck on `/health`):

```bash
docker build -t aksara:local .
```

Run it without cloud or database configuration (only anonymous `/health` is usable; protected routes fail closed):

```bash
docker run --rm -p 8000:8000 aksara:local
curl -i http://127.0.0.1:8000/health
```

To connect a container to the compose PostgreSQL on Linux, pass a host-reachable URL and map the host:

```bash
docker run --rm -p 8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e 'DATABASE_URL=postgresql://aksara:<local-password>@host.docker.internal:5432/aksara' \
  aksara:local
```

`compose.yaml` defines the `api`, `postgres`, and `azurite` services; there is no worker service or Service Bus emulator. Docker was not installed in the verification environment used for this documentation, so the image build and container run commands were not executed here; CI defines a container build and startup check. See [Docker environment](docker.md) for stack startup, migrations from the API entrypoint, health checks, volumes, and shutdown.

## Testing

| Check | Command |
|---|---|
| Format check | `uv run ruff format --check .` |
| Format | `uv run ruff format .` |
| Lint | `uv run ruff check .` |
| Type check | `uv run mypy` |
| Full test suite | `uv run pytest` |
| PostgreSQL integration tests | `AKSARA_TEST_DATABASE_URL='postgresql://aksara:<password>@localhost:5432/aksara_test' uv run pytest tests/integration` |
| Security tests | `uv run pytest tests/security -q` |
| Evaluation tests | `uv run pytest tests/evaluation -q` |
| Benchmark tests | `uv run pytest tests/benchmark -q` |
| Retrieval and provider tests | `uv run pytest tests/retrieval tests/providers -q` |
| Run the API | `uv run uvicorn aksara.main:app --reload` |
| Build the container | `docker build -t aksara:local .` |
| Run the container stack | `docker compose up --build -d` (see [Docker environment](docker.md)) |
| OpenTofu format and validate | `tofu fmt -check -recursive infra && tofu -chdir=infra init -backend=false && tofu -chdir=infra validate` |

The PostgreSQL integration test command needs a disposable `aksara_test` database; Compose creates only the `aksara` database. Create it once with `docker compose exec postgres createdb -U aksara aksara_test`. The tests apply and roll back migrations and delete rows in that database.

The same format, lint, type, and test commands run in [CI](ci.md). In CI, a disposable PostgreSQL service sets `AKSARA_TEST_DATABASE_URL` so PostgreSQL integration tests execute; locally they are skipped automatically unless `AKSARA_TEST_DATABASE_URL` points at a disposable PostgreSQL database — never point tests at a database you cannot reset. The CI pipeline also validates the golden dataset, deterministic fixture evaluation, container build and startup, and OpenTofu formatting and validation.

Test layout:

- Root `tests/` holds unit tests for configuration, health/readiness, request IDs, logging, API errors, parsing, chunking, retrieval, RAG, citations, abstention, and observability.
- `tests/integration/` exercises ingestion-to-retrieval, production RAG workflow, provider failures, citation validation, authorization boundaries, migrations, and PostgreSQL repositories. Tests that need PostgreSQL skip automatically unless `AKSARA_TEST_DATABASE_URL` points at a disposable database; never point them at a database you cannot reset.
- `tests/security/` covers JWT/JWKS verification, authorization API behavior, upload/query input validation, RAG injection/citation/output safeguards, and secret/log leakage.
- `tests/evaluation/` covers dataset validation, metrics, runner repeatability, comparison, thresholds, inspection, production-path fixture scoring, and CLI behavior.
- `tests/benchmark/` covers dataset integrity, metrics/comparison, and a quick CLI smoke run.
- `tests/fixtures/` and `tests/fakes/` contain synthetic Thai/English documents and deterministic provider doubles. Nothing there requires network access, credentials, or a database.

Recorded verification on the merged branch (main `93969b7` plus documentation updates): format, lint, and strict mypy passed; `pytest` reported 751 passed and 19 skipped (the 19 skipped tests are PostgreSQL migration/repository tests). Docker, PostgreSQL integration tests, and live Azure checks were not run in this environment. See [MVP evidence](mvp-evidence.md) for commands, outputs, and environment details.

## Evaluation CLI

All evaluation commands run offline against deterministic fixtures; they do not call cloud services or paid models.

```bash
# Validate dataset schema, counts, and SHA-256 checksums
uv run python -m aksara.evaluation validate \
  --dataset evaluation/datasets/aksara-golden-v1

# Recompute metrics by replaying observations from an existing report
uv run python -m aksara.evaluation replay \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --output /tmp/replayed-report.json

# Compare a report against a baseline with thresholds (exit 1 on threshold failure)
uv run python -m aksara.evaluation compare \
  --baseline evaluation/reports/production-fixture-smoke-v1.json \
  --current evaluation/reports/production-fixture-smoke-v1.json \
  --thresholds evaluation/thresholds/mvp-v1.json \
  --output /tmp/comparison.json

# Inspect retrieval candidates for one query
uv run python -m aksara.evaluation inspect \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --query-id q-007

# Intended for a running, configured API with server-side capture (not yet usable end-to-end)
uv run python -m aksara.evaluation run-http \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --base-url https://aksara.example.test \
  --capture-dir /secure/evaluation-capture \
  --tokens-env AKSARA_EVAL_SYNTHETIC_TOKENS \
  --run-id release-candidate-001 \
  --output /tmp/report.json
```

The smoke dataset is deliberately below release-gate minimums, and the committed fixture report is produced with deterministic test doubles. `compare` returns exit code `1` for the committed smoke report because metrics such as `recall_at_5` and `mrr_at_10` are below the configured targets; do not edit thresholds to force a pass. `run-http` requires a composed API, bearer tokens for synthetic principals, and server-side capture that is `Planned`. See the [MVP evaluation report](../evaluation/mvp-evaluation-report.md) and [evaluation README](../evaluation/README.md).

## Performance Benchmark CLI

The benchmark runner isolates application-side overhead with mock providers. It starts separate processes and opens loopback HTTP ports; it does not contact Azure or PostgreSQL.

```bash
# Quick smoke run (seconds)
uv run python -m aksara.benchmark run --quick \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label quick --output /tmp/aksara-quick.json

# Full default run
uv run python -m aksara.benchmark run \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label local --output /tmp/aksara-local.json

# Compare two reports
uv run python -m aksara.benchmark compare \
  --before benchmarks/results/baseline-mvp-v1.json \
  --after benchmarks/results/after-mvp-v1.json \
  --output /tmp/aksara-comparison.json --markdown

# Benchmark tests
uv run pytest -q tests/benchmark
```

Compare runs only on the same host, dependency lock, dataset, and configuration. Small differences on unchanged scenarios are noise. See [benchmarks/README.md](../../benchmarks/README.md), [committed results](../../benchmarks/results/README.md), and [performance baseline](../operations/performance-baseline.md).

## CI Behavior

The workflow in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) runs on pull requests targeting `main`, pushes to `main`, and manual dispatch, with read-only repository permissions and concurrency cancellation. Mandatory jobs cover code quality, tests with a disposable PostgreSQL 17 service, deterministic RAG evaluation, container configuration/build/startup, and OpenTofu validation. Coverage reporting and the `mvp-v1` threshold comparison are informational; the pipeline does not push images, deploy, or replace human review. See [CI pipeline](ci.md) for job details, artifacts, gates, and local reproduction.

CI success is not human approval and does not satisfy the pull request review requirement. Deployment is not part of CI.

## Troubleshooting

| Symptom | Likely cause | Resolution |
|---|---|---|
| `uv: command not found` or wrong Python selected | uv is not installed or the shell is not using Python 3.12 | Install uv 0.11+; run `uv python find 3.12` and `uv sync --frozen` |
| `docker compose up` fails with `set POSTGRES_PASSWORD` | The local password is absent from `.env` | Set `POSTGRES_PASSWORD` in `.env` (local-only value) |
| `docker: command not found` | Docker is not installed in the environment | Use the unit/evaluation/benchmark commands that do not require containers, or install Docker; PostgreSQL integration tests will skip without a database |
| PostgreSQL rejects the connection | Wrong URL, container not healthy, or database does not exist | Check `docker compose ps`, verify `DATABASE_URL` matches `POSTGRES_PASSWORD`, and wait for the healthcheck |
| Migrations report `DATABASE_URL` required | The setting is missing or blank | Set `DATABASE_URL` in `.env`; never hard-code credentials |
| `GET /ready` returns `401` with no token | Protected route requires bearer authentication | Send `Authorization: Bearer <token>`; configure `AUTH_ISSUER` and `AUTH_AUDIENCE` and reachable JWKS |
| `GET /ready` returns `503` | Authentication resolver is unconfigured, or PostgreSQL is unreachable/missing | Configure auth settings, check `DATABASE_URL`, verify `docker compose ps`, then retry; `/ready` only runs `SELECT 1` and does not check migrations, so run migrations separately |
| `GET /ready` returns `200`, `/api/v1/questions` returns `503` | Default `create_app()` has no `RagService` | Inject a `RagService` as shown in [API usage](api-usage.md#wiring-the-question-route), or use the [demo walkthrough](demo-walkthrough.md) with deterministic doubles |
| `POST /api/v1/questions` returns `401` | Missing/malformed/expired token, wrong issuer/audience, invalid signature, or unknown signing key | Check `Authorization: Bearer ...` header; verify token claims against `AUTH_ISSUER`/`AUTH_AUDIENCE`; review content-free `aksara.audit` log events |
| `403` on a question or status request | Token is valid but lacks a query role, or carries incomplete identity claims | Map roles/groups/department claims from the configured claim names; tokens with group overage markers are rejected by design |
| `404` on `GET /api/v1/documents/{id}` | Document missing, unauthorized, future-effective, or expired | This non-revealing response is intentional; verify document metadata, effective dates, department, classification, and roles |
| `422 validation_failed` on a question | Blank, control-character, oversized (>2000), or extra-field payload | Send only `{"question": "..."}` with non-whitespace text; validation errors do not echo submitted values |
| `401` for an unknown `/api/v1/...` path without a token | Authentication middleware protects the whole `/api/v1/` prefix before routing | Authenticate first; with auth configured an unknown path returns `404`, but without a configured auth resolver any token still returns `503` |
| Browser cannot open `/docs` or `/openapi.json` | OpenAPI HTTP routes are disabled in `create_app()` | Use [API usage](api-usage.md) and [API contracts](../contracts/api-contracts.md) |
| Azure calls fail with authentication errors | Not signed in or missing a least-privilege role on a sandbox resource | Run `az login`; verify role assignments; remember service keys are disabled |
| Search returns nothing | Index not created/loaded, identity mismatch, or authorization filter excludes results | Run `AzureSearchProvider.ensure_index`, check `AZURE_SEARCH_INDEX_NAME`, verify index identity and metadata/effective dates |
| Evaluation `compare` exits `1` | Configured thresholds fail or are unevaluated, or reports are incompatible | Read the JSON reasons; the committed smoke report is expected to fail quality thresholds; do not weaken thresholds to force a pass |
| Evaluation `run-http` fails with missing capture or `401`/`503` | No production composition/capture store and no configured auth/API | `run-http` is not usable end-to-end yet; use `replay`/`inspect` on committed fixture reports |
| Benchmark numbers differ from committed snapshots | Different host, load, or run-to-run noise; snapshots compare specific commits on one host | Re-run before/after on the same host and configuration; follow [benchmarks/README.md](../../benchmarks/README.md) |
| Tests pass locally but fail in CI | Toolchain drift | Use the locked toolchain with `uv sync --frozen`; CI uses uv `0.11.16` |
| `tofu validate` cannot find providers | Not initialized | Run `tofu -chdir=infra init -backend=false` |
| `pytest` lists 19 skipped tests | `AKSARA_TEST_DATABASE_URL` is unset | Expected without a disposable PostgreSQL database; set it to run migration/repository integration tests |
| Secret-log or content-leak test fails | A log/span/error path includes raw content or credential-shaped text | Use allow-listed log extras and `JsonLogFormatter`; never log document/query content; see [Observability](../operations/observability.md) |

## Related Documents

- [Docker environment](docker.md)
- [CI pipeline](ci.md)
- [API usage](api-usage.md)
- [Demo walkthrough](demo-walkthrough.md)
- [MVP evidence](mvp-evidence.md)
- [Known limitations](mvp-limitations.md)
- [Coding standards](coding-standards.md)
- [Git workflow](git-workflow.md)
- [MVP gap analysis](mvp-gap-analysis.md)
- [Observability](../operations/observability.md)
- [Security review](../security/mvp-security-review.md)
- [Evaluation report](../evaluation/mvp-evaluation-report.md)
- [Benchmarks](../../benchmarks/README.md)
- [Infrastructure baseline](../../infra/README.md)
- [Contributing](../../CONTRIBUTING.md)
- [Security policy](../../SECURITY.md)
