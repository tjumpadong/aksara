# Development Documentation

## Purpose

This section defines how contributors work on Aksara: coding standards, Git workflow, and local development expectations. It applies to documentation and to the application and infrastructure baseline.

## Documents

| Document | Purpose |
|---|---|
| [Coding standards](coding-standards.md) | Code quality, error handling, logging, testing, and documentation rules |
| [Git workflow](git-workflow.md) | Branching, commits, reviews, and releases |
| [Local development](local-development.md) | Installation, environment, Docker, migrations, testing, CI behavior, evaluation/benchmark commands, troubleshooting |
| [CI pipeline](ci.md) | GitHub Actions quality, test, evaluation, container, and infrastructure checks |
| [Docker environment](docker.md) | Container image, Compose stack, migrations, health checks, volumes, shutdown, and verification |
| [API usage](api-usage.md) | Implemented HTTP endpoints, authentication, error envelope, request/response examples, and Python ingestion/query wiring |
| [Demo walkthrough](demo-walkthrough.md) | Reproducible six-scenario demo using production modules with deterministic test doubles |
| [MVP evidence](mvp-evidence.md) | Executed verification results, API examples, evaluation/benchmark summaries, and non-claims |
| [Known limitations](mvp-limitations.md) | Unsupported functionality, known gaps, configuration wiring gaps, and MVP exclusions |
| [Implementation readiness](implementation-readiness.md) | Pre-implementation review, confirmed scope and decisions, interfaces, blockers, and workstream boundaries |
| [Ingestion implementation](ingestion-implementation.md) | Implemented MVP ingestion modules, decisions, contract dependencies, and validation |
| [Retrieval engine implementation](retrieval-implementation.md) | Implemented retrieval modules, Azure AI Search adapter, filtering, ranking, orchestration, tests, and limitations |
| [MVP gap analysis](mvp-gap-analysis.md) | Audit at commit `bdb4eae` of implementation status, missing MVP requirements, gaps, and prioritized remediation |
| [MVP baseline](mvp-baseline.md) | Historical reproducible baseline at commit `bdb4eae` for checks, tests, evaluation, and fixture-path latency |

## Current State

The repository contains a Python 3.12 FastAPI application, locked dependencies, a multi-stage Dockerfile, a local Compose stack (API, PostgreSQL, and Azurite), CI workflows, an OpenTofu infrastructure baseline, shared MVP contracts, and automated test suites. Implemented modules include the ingestion pipeline, retrieval engine, PostgreSQL persistence adapters with migrations, grounded generation with citations, JWT/JWKS authentication, the question API route, the document status route with read-policy enforcement, the offline evaluation harness (validation, metrics, replay, comparison/thresholds, inspection), structured logs/traces/metrics, and the mock-provider benchmark harness.

Known gaps: no HTTP upload route; no production composition root for `RagService`/providers or auth settings in the default app (question requests with a token return `503` until authentication and services are configured); no ingestion worker/queue, blob storage, idempotency store, or lifecycle sweeps; no fail-closed audit sink or production evaluation capture; live Azure, Entra ID, PostgreSQL, and Docker image verification were not performed in the documentation environment. See [Known limitations](mvp-limitations.md) and [MVP evidence](mvp-evidence.md). Concrete commands are in [local development](local-development.md); the [MVP gap analysis](mvp-gap-analysis.md) and [MVP baseline](mvp-baseline.md) remain historical snapshots at commit `bdb4eae`.

## Development Principles

- Read the requirements and design document before changing behavior.
- Keep changes small enough to review and revert independently.
- Record material decisions in an ADR before implementation.
- Never bypass authorization, citation validation, or evaluation gates for convenience.
- Use synthetic data only. Never use production documents or credentials.
- Update documentation and status labels in the same pull request as the behavior change.
- Prefer explicit contracts and typed boundaries over implicit coupling.

## Repository Layout

The layout follows component boundaries rather than framework convention alone:

- `src/aksara/` contains the API and shared application modules.
- `tests/` holds unit tests at the root plus `integration/`, `retrieval/`, `providers/`, `security/`, `evaluation/`, and `benchmark/` suites; `tests/fakes/`, `tests/support/`, and `tests/fixtures/` hold deterministic doubles and synthetic data.
- `evaluation/` contains the smoke golden dataset, fixture reports, and threshold configuration.
- `benchmarks/` contains the synthetic performance dataset, runner documentation, and committed mock-provider snapshots.
- `infra/` contains the OpenTofu baseline.
- `docs/` contains requirements, architecture, design, security, evaluation, operations, and decisions.

Constraints:

- Ingestion, retrieval, generation, authorization, and evaluation remain separable.
- Shared contracts live in a clearly named module, not duplicated per service.
- Tests live close to the code they cover, with cross-cutting evaluation fixtures in a dedicated location.
- Generated artifacts are not committed.
- Secrets never appear in code, fixtures, or examples.

## Tooling

The selected toolchain is recorded in [coding standards](coding-standards.md): Python 3.12, uv, Ruff, mypy, and pytest. The toolchain must continue to support:

- Reproducible dependency installation with a lockfile.
- Automated formatting and linting in CI.
- Type checking where the language supports it.
- Unit and integration tests.
- Dependency and secret scanning.

## Getting Help

- Architecture questions: read [architecture](../architecture/README.md), then open a discussion or issue.
- Security questions: follow [SECURITY.md](../../SECURITY.md); do not open a public issue for vulnerabilities.
- Contribution process: see [CONTRIBUTING.md](../../CONTRIBUTING.md).
