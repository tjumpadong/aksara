# CI Pipeline

**Status:** `Implemented`. The GitHub Actions workflow in
[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) runs on pull requests
targeting `main`, pushes to `main`, and manual dispatches.

## Purpose

The pipeline verifies code quality, tests, deterministic RAG fixture evaluation,
container build and startup, and the OpenTofu baseline on every pull request. It
fails when a mandatory check fails and publishes readable reports without using
cloud credentials, paid services, or deployment steps.

## Triggers and Permissions

| Setting | Value |
|---|---|
| Pull requests | `pull_request` targeting `main` |
| Main branch | `push` to `main` |
| Manual | `workflow_dispatch` |
| Token permissions | `contents: read` only, with `persist-credentials: false` on every checkout |
| Concurrency | Per workflow and ref, `cancel-in-progress: true` |
| Runner | `ubuntu-24.04` for every job |
| Actions | Pinned by commit SHA with the release tag in a comment |

## Jobs

| Job / check name | Class | What it runs |
|---|---|---|
| `Code quality` | Mandatory | `uv lock --check`, `uv sync --frozen`, `uv pip check`, `ruff format --check .`, `ruff check .`, `mypy` |
| `Tests and coverage` | Mandatory tests; informational coverage | Unit, integration, security, evaluation, and benchmark tests through `pytest`, with a disposable PostgreSQL 17 service |
| `RAG evaluation` | Mandatory validation/reproducibility/regression; informational thresholds | Golden dataset validation, production-path fixture smoke report reproduction, report replay determinism, baseline comparison, and advisory `mvp-v1` threshold comparison |
| `Container build and startup` | Mandatory | Docker Compose configuration validation, application image build, and container `/health` startup check |
| `OpenTofu validation` | Mandatory | `tofu fmt -check -recursive infra`, backend-free initialization, and `tofu validate` |

### Code quality

The workflow verifies that `uv.lock` matches `pyproject.toml` before installing
with `uv sync --frozen`, then checks dependency compatibility with
`uv pip check`. Formatting, linting, and strict type checking use the commands
documented in [coding standards](coding-standards.md).

### Tests and coverage

`pytest` runs against a disposable `postgres:17-alpine` service. The workflow
sets `AKSARA_TEST_DATABASE_URL` to that runner-local service so migration and
PostgreSQL repository tests execute instead of being skipped. The disposable
service uses trust authentication on the runner-local port and requires no
password or repository secret.

The run covers the existing `pytest` suites: unit and component tests,
`tests/integration`, `tests/security`, `tests/evaluation`, and
`tests/benchmark`. Coverage is collected with a CI-only pinned
`coverage==7.18.1` tool through `uv run --with`, and does not modify
`pyproject.toml` or `uv.lock`.

Coverage is reported in `build/coverage/coverage.txt` and
`build/coverage/coverage.xml`, displayed as a percentage in the job summary, and
uploaded with the JUnit XML as the `test-and-coverage` artifact. There is no
coverage fail-under threshold today because the repository has no accepted
coverage baseline; introducing a threshold later requires a documented baseline
decision rather than an arbitrary CI value.

### Deterministic RAG evaluation

The job runs offline against the committed smoke dataset and deterministic test
doubles. It never calls Azure, an LLM provider, or any paid service.

Mandatory steps:

1. `python -m aksara.evaluation validate` verifies dataset schemas and SHA-256
   checksums for `evaluation/datasets/aksara-golden-v1`.
2. `run_production_smoke` from `tests/evaluation/production_support.py`
   reproduces the production-path fixture smoke report.
3. `python -m aksara.evaluation replay` recomputes the committed report from
   its observations; `cmp` checks byte-for-byte determinism against
   `evaluation/reports/production-fixture-smoke-v1.json`.
4. `python -m aksara.evaluation compare` compares the current fixture smoke
   report with the accepted baseline report checked out from `main` without
   thresholds. Any incompatibility or regression fails the job. Maintainers can
   apply the `evaluation-baseline-update` label to use the baseline report
   committed in the pull request instead; label changes retrigger the workflow,
   and human review is still required.

Informational step:

- `python -m aksara.evaluation compare` with
  `evaluation/thresholds/mvp-v1.json` writes
  `build/evaluation/comparison-mvp-v1-thresholds.json`. The workflow captures
  its exit code and displays the failing threshold table in the job summary, but
  does not fail the job for threshold misses. The smoke dataset is `smoke` tier
  and not release-gate eligible, and the committed `mvp-v1` thresholds are
  initial proposals that the fixture smoke baseline intentionally does not meet.
  The step still fails if the comparison does not produce a compatible report.

These checks are contract and regression verification, not a production release
gate. Release-gate eligibility, human-reviewed metrics, production capture, and
threshold changes remain governed by
[the evaluation specification](../specifications/evaluation.md) and
[the MVP evaluation report](../evaluation/mvp-evaluation-report.md). Thresholds
must not be changed merely to make a failing comparison pass.

The job writes an evaluation summary and uploads the validation, smoke report,
replay, and comparison JSON files as the `evaluation-reports` artifact.

### Container build and startup

The container job consumes the existing `Dockerfile` and `compose.yaml` without
modifying them:

1. `docker compose config --quiet` validates the Compose configuration using
   the runner's `GITHUB_RUN_ID` as an ephemeral inline value for
   `POSTGRES_PASSWORD` interpolation; the local backing services are not
   started.
2. `docker build --tag aksara:ci .` builds the application image.
3. `docker run` starts the image on port `18000`, polls
   `http://127.0.0.1:18000/health` until it returns `status: ok`, prints only
   that health payload, and stops the container. Container logs are printed only
   if startup fails.

The Compose validation is configuration-only; `compose.yaml` defines the local
API container, PostgreSQL, and Azurite services.

### OpenTofu validation

The existing infrastructure validation remains mandatory: formatting, backend-free
initialization, and validation of `infra/`. It uses OpenTofu 1.10.0 and the
action tool cache.

## Quality Gates and Required Checks

Mandatory jobs fail the workflow on any formatting, lint, type, dependency,
test, evaluation, container, or infrastructure failure. Informational reports
(coverage percentage and the advisory `mvp-v1` threshold comparison) are always
published for review but do not fail the pipeline by themselves.

The job names above are the status-check contexts to configure as required checks
in the repository ruleset for `main`. Required-check enforcement is a repository
owner setting maintained outside this workflow; the workflow does not modify
branch protection or merge rules. Passing CI does not replace human review, and
no agent may approve or merge its own pull request. See
[git workflow](git-workflow.md) and [AGENTS.md](../../AGENTS.md).

## Dependency Caching and Toolchain Pinning

- `astral-sh/setup-uv` is pinned to uv `0.11.16` (matching the local
  toolchain and container builder) and enables the GitHub Actions cache keyed on
  `uv.lock`.
- The coverage tool is an explicit CI-only pin in the workflow environment.
- All third-party actions are pinned to commit SHAs.
- The OpenTofu setup action enables its tool cache for the pinned `1.10.0`
  binary.
- Docker image layers are not pushed to or pulled from a remote registry; the
  workflow builds the existing Dockerfile directly.

## Secrets and Log Hygiene

- No repository secrets, cloud credentials, or paid services are required.
- The workflow has read-only repository permissions and does not persist checkout
  credentials.
- The disposable PostgreSQL service uses trust authentication on the
  runner-local port. The Compose configuration check passes `GITHUB_RUN_ID`
  inline for the required `POSTGRES_PASSWORD` interpolation only; it is not a
  stored credential. No password literal is committed in the workflow.
- No secret values are passed to commands. GitHub Actions echoes non-secret
  job-level environment values in logs, including the passwordless test URL
  `AKSARA_TEST_DATABASE_URL`; the test database has no password. Do not place
  real credentials in job environment values; use the `secrets` context so
  GitHub masks them. The startup check prints only the public `/health`
  response, and container logs are shown only on startup failure.
- Generated reports are written under `build/` in the ephemeral runner
  workspace and uploaded as CI artifacts; `.env` files are never created.

## Local Reproduction

Run the same mandatory checks locally with the locked toolchain:

```bash
uv lock --check
uv sync --frozen
uv pip check --python .venv/bin/python
uv run --frozen ruff format --check .
uv run --frozen ruff check .
uv run --frozen mypy

uv run --frozen --with "coverage==7.18.1" coverage run --source=src -m pytest -q \
  --junitxml=build/test-results/pytest-junit.xml
uv run --frozen --with "coverage==7.18.1" coverage report --show-missing

mkdir -p build/evaluation
git show origin/main:evaluation/reports/production-fixture-smoke-v1.json \
  > build/evaluation/baseline-production-smoke.json
uv run --frozen python -m aksara.evaluation validate \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --output build/evaluation/dataset-validation.json
uv run --frozen python - <<'PY'
import asyncio
import json
from pathlib import Path

from tests.evaluation.production_support import run_production_smoke

report = asyncio.run(run_production_smoke())
Path("build/evaluation/current-production-smoke.json").write_text(
    json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
PY
uv run --frozen python -m aksara.evaluation replay \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --output build/evaluation/replayed-production-smoke.json
uv run --frozen python -m aksara.evaluation compare \
  --baseline build/evaluation/baseline-production-smoke.json \
  --current build/evaluation/current-production-smoke.json \
  --output build/evaluation/comparison-baseline.json
uv run --frozen python -m aksara.evaluation compare \
  --baseline build/evaluation/baseline-production-smoke.json \
  --current build/evaluation/current-production-smoke.json \
  --thresholds evaluation/thresholds/mvp-v1.json \
  --output build/evaluation/comparison-mvp-v1-thresholds.json

POSTGRES_PASSWORD=local-compose-validation-only docker compose config --quiet
docker build --tag aksara:ci .
tofu fmt -check -recursive infra
tofu -chdir=infra init -backend=false -input=false
tofu -chdir=infra validate
```

PostgreSQL integration tests run locally only when `AKSARA_TEST_DATABASE_URL`
points at a disposable database; CI provides one. The fixture smoke comparison
against `mvp-v1` thresholds exits `1` by design for the smoke baseline and is
informational in CI. Run `git fetch origin main` first if `origin/main` is
stale. Use any clearly non-secret placeholder for `POSTGRES_PASSWORD` when
validating Compose locally.

## Known Limitations

- Coverage has no failure threshold until an accepted baseline exists.
- The RAG evaluation job uses the committed smoke dataset and deterministic test
  doubles. It does not run the production HTTP evaluation path, does not claim
  production quality, and is not a release gate.
- External dependency vulnerability scanning, container image scanning, SBOM
  generation, and a dedicated secret scanner remain `Planned`; the executable
  security suite in `tests/security` runs on every pipeline.
- Container layer caching across runs and image publishing are not configured;
  no registry or deployment is used.
- The Compose check validates configuration only; it does not start the Compose
  stack (PostgreSQL, Azurite, or the API container). PostgreSQL-backed
  application tests use the CI service container.

## Related Documents

- [Git workflow](git-workflow.md)
- [Local development](local-development.md)
- [Coding standards](coding-standards.md)
- [Evaluation specification](../specifications/evaluation.md)
- [MVP evaluation report](../evaluation/mvp-evaluation-report.md)
- [Evaluation thresholds](../../evaluation/thresholds/README.md)
- [Evaluation reports](../../evaluation/reports/README.md)
- [Security testing](../security/security-testing.md)
- [Contributing](../../CONTRIBUTING.md)
