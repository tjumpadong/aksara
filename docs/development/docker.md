# Docker Environment

## Purpose

This document describes how to build and run Aksara locally in containers with a reproducible stack: the API image, PostgreSQL, and Azurite. It is the local container path for the MVP; the host-process path is in [local development](local-development.md).

## Status

- Container image, Compose stack, entrypoint, health checks, persistent volumes, and this documentation are `Implemented`.
- The local stack emulates PostgreSQL and Azure Blob Storage (through Azurite) only. Azure OpenAI, Azure AI Search, Azure Document Intelligence, Service Bus, Key Vault, and Entra ID have no local emulators; see [Limitations](#limitations).
- The container image runs the existing application unchanged. Where the application has no production composition for a capability (for example the question route without an injected `RagService`), the container behaves the same way as the host process.

## Services

```mermaid
flowchart LR
    DEV["Host browser or curl"] -->|"127.0.0.1:8000"| API["api container"]
    API -->|"postgres:5432"| DB["postgres container"]
    API -.->|"optional Azure settings"| CLOUD["Azure services"]
    DEV -->|"127.0.0.1:10000-10002"| AZ["azurite container"]
    DB --- PG[(postgres-data)]
    AZ --- AZD[(azurite-data)]
```

| Service | Image or build | Host binding | Persistent volume | Health check |
|---|---|---|---|---|
| `api` | Built from `Dockerfile` | `127.0.0.1:${AKSARA_API_PORT:-8000}:8000` | Stateless | `GET /health` from inside the container |
| `postgres` | `postgres:17-alpine` | `127.0.0.1:5432:5432` | `postgres-data` at `/var/lib/postgresql/data` | `pg_isready -U aksara -d aksara` |
| `azurite` | `mcr.microsoft.com/azure-storage/azurite:3.35.0` | `127.0.0.1:10000-10002` | `azurite-data` at `/data` | HTTP request to the Blob endpoint |

All host ports bind to loopback so the local stack is not exposed on the network. The `api` service waits for a healthy PostgreSQL service before starting. Azurite is defined for local Azure Storage emulation; the current application has no Blob Storage adapter, so the API does not call it yet.

## Prerequisites

- Docker Engine with the Compose v2 plugin (`docker compose`).
- Git checkout of this repository.
- `uv` and Python 3.12 on the host only for the host-side verification commands below.
- For the Cloud-backed capabilities, a sandbox Azure subscription and `az login` as described in [local development](local-development.md).

## Configuration

```bash
cp .env.example .env
```

Set a local-only, URL-safe `POSTGRES_PASSWORD` in `.env`. Compose uses it for PostgreSQL and builds the container-network `DATABASE_URL` (`postgresql://aksara:<password>@postgres:5432/aksara`), overriding any host-oriented `DATABASE_URL` in `.env`. Optionally set `AKSARA_API_PORT` to change the host API port.

- Compose reads `.env` for variable interpolation and passes it to the API container as runtime environment; the application also treats empty values as unset.
- `.env` and `.env.*` are excluded from the Docker build context and are never copied into the image. Images contain no secrets.
- Cloud settings (Azure OpenAI, Azure AI Search, Document Intelligence, Service Bus, Key Vault, Entra ID, OpenTelemetry, Langfuse) keep the names documented in `.env.example`. Empty values are fine; features that require them fail with an error naming the missing setting.
- The API image pre-populates the default `cl100k_base` tiktoken cache. If you change `AKSARA_TOKENIZER_ENCODING`, the cache directory is writable by the application user so tiktoken can populate another encoding when egress is available.

## Start the Stack

```bash
docker compose up --build -d
docker compose ps
```

Wait for `api` and `postgres` to report healthy. The API entrypoint applies pending PostgreSQL migrations before starting Uvicorn because compose sets `AKSARA_RUN_MIGRATIONS=true`. Migration runs hold the PostgreSQL advisory lock, so repeated starts and restarts are idempotent.

Verify the API:

```bash
curl -i http://127.0.0.1:8000/health
```

The response is `200 OK` with:

```json
{"status":"ok","service":"aksara","environment":"development","version":"0.1.0"}
```

The `X-Request-ID` response header carries the request correlation identifier. To inspect logs:

```bash
docker compose logs -f api
```

The migration step prints `applied migrations: 0001_initial` on first start and `database is up to date` on later starts.

Stop the stack without deleting data:

```bash
docker compose stop
```

Remove the stack but keep the named volumes:

```bash
docker compose down
```

Remove the stack and delete local data volumes (destructive; use only when you want a clean database and Azurite state):

```bash
docker compose down -v
```

## Image Details

The `Dockerfile` is a multi-stage build:

| Stage | Purpose |
|---|---|
| `builder` | Installs the locked dependency set with uv (`uv sync --frozen --no-dev`), copies `src`, installs the project, and pre-populates the default tiktoken cache. |
| `runtime` | `python:3.12-slim` with `ca-certificates` and `tzdata` (required for TLS and `AKSARA_BUSINESS_TIMEZONE`), only the virtual environment and source copied from the builder, and a dedicated non-root user (`aksara`, uid/gid `1001`). |

Runtime properties:

- No secrets or local environment files are copied into the image.
- No package installation happens at container startup.
- The image exposes port `8000` and declares a `HEALTHCHECK` against `GET /health`.
- The container user is non-root and owns the application directory and home directory.

Build the image directly:

```bash
docker build -t aksara:local .
```

Run the image without Compose. Migrations are only run when `AKSARA_RUN_MIGRATIONS=true` is set:

```bash
docker run --rm -p 127.0.0.1:8000:8000 aksara:local
docker run --rm -p 127.0.0.1:8000:8000 \
  -e DATABASE_URL="postgresql://aksara:<password>@host.docker.internal:5432/aksara" \
  -e AKSARA_RUN_MIGRATIONS=true aksara:local
```

Without a database, `GET /health` remains available; database-dependent paths fail closed as they do outside the container.

## Migrations

Migrations are versioned SQL files in `src/aksara/repositories/migrations/`. In the local stack they run automatically from the API entrypoint before Uvicorn starts. To apply or inspect them manually:

```bash
# Apply pending migrations explicitly (idempotent)
docker compose exec api python -m aksara.repositories.migrate

# List applied migration versions
docker compose exec postgres psql -U aksara -d aksara \
  -c "SELECT version, applied_at FROM schema_migrations ORDER BY version"

# Inspect tables
docker compose exec postgres psql -U aksara -d aksara -c "\dt"
```

The `api` service declares `AKSARA_RUN_MIGRATIONS=true`. For image-only runs the entrypoint defaults to `false`; set `AKSARA_RUN_MIGRATIONS=true` only when the container should apply migrations before starting. The entrypoint fails fast if a migration fails, so the container does not serve with an unmigrated schema.

## Health Checks and Readiness

- Container health check: `GET /health` inside the `api` container, matching the Dockerfile `HEALTHCHECK`. It is anonymous and returns service, environment, and version.
- `GET /ready` requires a bearer token and a reachable PostgreSQL. It is protected and is not the container health check. The API still builds a repository from `DATABASE_URL`, so the readiness check can be exercised programmatically inside the container:

```bash
docker compose exec api python -c \
  "import asyncio; from aksara.config import get_settings; \
   from aksara.readiness import check_database_readiness; \
   asyncio.run(check_database_readiness(get_settings()))"
```

An empty exit status proves the application could reach PostgreSQL. `GET /ready` fails closed with `401` when the bearer token is missing or invalid, `403` when authorization claims are rejected, and `503` when authentication or the database is unavailable; with configured authentication and a valid token it returns `200`, as documented in [local development](local-development.md).

## Graceful Shutdown

The stack is configured to shut down cleanly:

- The Dockerfile sets `STOPSIGNAL SIGTERM` and runs Uvicorn in exec form, so Uvicorn receives `SIGTERM` directly.
- The entrypoint uses `exec "$@"` after migrations, so signals reach Uvicorn rather than a shell process.
- Uvicorn is started with `--timeout-graceful-shutdown 30`, allowing in-flight requests to finish.
- Compose sets `init: true` on the API service so an init process reaps children and forwards signals, and `stop_grace_period: 35s` (longer than Uvicorn's graceful timeout) before Docker sends `SIGKILL`.
- PostgreSQL gets `stop_grace_period: 30s` so it can flush and stop cleanly.

Verify a graceful stop:

```bash
docker compose stop api
docker compose logs --tail=20 api
```

The log should show Uvicorn finishing shutdown without a forced kill or stack trace.

## Verification

Use these checks from the repository root after starting the stack:

1. Validate Compose configuration and build the image:

   ```bash
   docker compose config --quiet
   docker compose build
   ```

2. Start the stack and check health:

   ```bash
   docker compose up -d
   docker compose ps
   curl -fsS http://127.0.0.1:8000/health
   ```

3. Verify migrations were applied and are idempotent:

   ```bash
   docker compose exec postgres psql -U aksara -d aksara -tAc \
     "SELECT version FROM schema_migrations ORDER BY version"
   docker compose exec api python -m aksara.repositories.migrate
   docker compose restart api
   docker compose logs --tail=20 api
   ```

   Expected: `0001_initial`, then `database is up to date` after the explicit run and restart.

4. Verify database connectivity through the application and the PostgreSQL integration suite:

   ```bash
   docker compose exec api python -c \
     "import asyncio; from aksara.config import get_settings; \
      from aksara.readiness import check_database_readiness; \
      asyncio.run(check_database_readiness(get_settings()))"

   AKSARA_TEST_DATABASE_URL="postgresql://aksara:<password>@127.0.0.1:5432/aksara" \
     uv run pytest tests/integration
   ```

   The integration suite applies migrations, verifies PostgreSQL persistence, and exercises the production ingestion-to-question workflow with deterministic provider doubles. It resets the synthetic local database; never point it at data you cannot discard.

5. Exercise the MVP ingestion, retrieval, and question path inside the API image using the deterministic benchmark fixture (no cloud calls):

   ```bash
   SMOKE_DIR=$(mktemp -d)
   chmod 0777 "$SMOKE_DIR"
   docker compose run --rm \
     -v "$PWD/benchmarks/datasets:/datasets:ro" \
     -v "$SMOKE_DIR:/results" \
     api python -m aksara.benchmark run --quick \
       --dataset /datasets/aksara-perf-v1 --label container-smoke \
       --output /results/report.json

   python3 - "$SMOKE_DIR/report.json" <<'PY'
   import json
   import sys

   report = json.loads(open(sys.argv[1], encoding="utf-8").read())
   failures = {
       name: scenario["metrics"]["error_count"]
       for name, scenario in report["scenarios"].items()
       if scenario["metrics"]["error_count"]
   }
   if failures:
       raise SystemExit(f"smoke failed: {failures}")
   print("smoke ok:", len(report["scenarios"]), "scenarios")
   PY
   ```

   The quick benchmark starts the production application in a subprocess, seeds synthetic Thai/English corpus data through the production ingestion pipeline, and exercises `/health` and `/api/v1/questions` over HTTP with deterministic provider doubles. The command itself exits zero when a scenario records errors, so the check above fails when any scenario has a non-zero `error_count`.

6. Confirm the API container runs as non-root and does not contain `.env`:

   ```bash
   docker compose exec api id
   docker compose exec api test ! -e /app/.env && echo "no .env in image"
   ```

## Common Problems

| Symptom | Likely cause | Resolution |
|---|---|---|
| `docker compose up` fails with `set POSTGRES_PASSWORD in .env` | The local password is absent | Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` |
| `api` exits during startup with a database connection error | PostgreSQL is not ready or the password has URL-unsafe characters | Check `docker compose ps`; use a URL-safe local password; check `docker compose logs api` |
| `api` exits with `DATABASE_URL is required` or missing setting error | `.env` is missing a required value or Compose override | Check `.env` and run `docker compose config` |
| Health check keeps failing | Uvicorn did not start or the container is still migrating | Check `docker compose logs api`; wait for the health start period; test `GET /health` |
| Port already in use | Another process uses 8000 or PostgreSQL is already running on the host | Set `AKSARA_API_PORT` in `.env`; stop the conflicting local process |
| `.env` changes are not picked up | Container environment is fixed at creation | Run `docker compose up -d --force-recreate api` |
| `GET /ready` returns `401` or `503` | Readiness requires a bearer token and configured identity; missing auth returns `503` | Configure `AUTH_ISSUER`/`AUTH_AUDIENCE`, or use the database readiness command above |
| Benchmark smoke cannot find dataset | The dataset was not mounted | Use the `-v "$PWD/benchmarks/datasets:/datasets:ro"` flag shown above |
| Migration output disappears after `docker compose down` | Named volumes were removed with `-v` | Data is meant to be disposable locally; recreate the stack |

## Security Notes

- The image does not contain `.env` files, credentials, or build caches; `.dockerignore` excludes local secrets and non-runtime content.
- The container runs as non-root user `aksara` (uid/gid 1001) with a dedicated home directory.
- Host ports are bound to `127.0.0.1` only.
- No Azure keys or connection strings are added to Compose; cloud access keeps the existing workload identity/Key Vault direction from [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md).
- PostgreSQL uses a local-only password supplied through `.env`; never reuse a real credential.
- The only anonymous endpoint is `GET /health`. `/ready` and `/api/v1/*` remain protected.

## Limitations

- No local emulators exist for Azure OpenAI, Azure AI Search, Azure Document Intelligence, Service Bus, Key Vault, or Entra ID. Azurite covers Azure Blob Storage only, and the Blob Storage adapter is not yet wired into the application.
- There is no worker container or Service Bus emulator because the ingestion queue/worker is not implemented in the application.
- The default application has no production composition root for `RagService`; `POST /api/v1/questions` returns `503` unless a service is injected. The deterministic benchmark smoke run above exercises the ingestion, retrieval, and question paths through the production application with injected fixture providers; see [MVP gap analysis](mvp-gap-analysis.md).
- Production images do not include test dependencies, datasets, or evaluation reports. Verification that needs those mounts the relevant host directory read-only or runs the test suite from the host against the Compose PostgreSQL.
- The local stack is for development only; it is not a production deployment manifest and does not introduce Kubernetes.

## Related Documents

- [Local development](local-development.md)
- [MVP gap analysis](mvp-gap-analysis.md)
- [MVP baseline](mvp-baseline.md)
- [Deployment strategy](../operations/deployment-strategy.md)
- [MVP security baseline](../decisions/adr-0015-mvp-security-baseline.md)
- [Environment template](../../.env.example)
