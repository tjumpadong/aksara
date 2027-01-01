# Development Documentation

## Purpose

This section defines how contributors work on Aksara: coding standards, Git workflow, and local development expectations. It applies to documentation and to the application and infrastructure baseline.

## Documents

| Document | Purpose |
|---|---|
| [Coding standards](coding-standards.md) | Code quality, error handling, logging, testing, and documentation rules |
| [Git workflow](git-workflow.md) | Branching, commits, reviews, and releases |
| [Local development](local-development.md) | Environment setup and expected developer workflow |
| [CI pipeline](ci.md) | GitHub Actions quality, test, evaluation, container, and infrastructure checks |
| [Docker environment](docker.md) | Container image, Compose stack, migrations, health checks, volumes, shutdown, and verification |
| [Implementation readiness](implementation-readiness.md) | Pre-implementation review, confirmed scope and decisions, interfaces, blockers, and workstream boundaries |
| [Ingestion implementation](ingestion-implementation.md) | Implemented MVP ingestion modules, decisions, contract dependencies, and validation |
| [Retrieval engine implementation](retrieval-implementation.md) | Implemented retrieval modules, Azure AI Search adapter, filtering, ranking, orchestration, tests, and limitations |
| [MVP gap analysis](mvp-gap-analysis.md) | Audit of implementation status, missing MVP requirements, gaps, and prioritized remediation |
| [MVP baseline](mvp-baseline.md) | Reproducible baseline check, test, evaluation, and fixture-path latency results |

## Current State

The repository contains a Python 3.12 FastAPI application, a dependency lockfile, a container image, local compose services, CI workflows, an OpenTofu infrastructure baseline, shared MVP contracts, and a test foundation. The ingestion pipeline, retrieval engine, offline evaluation harness, PostgreSQL persistence adapters, grounded generation, and the question API route are `Implemented` against shared contracts, deterministic test doubles, and a disposable database; the default app lacks production composition (question requests return `503`), and upload/status routes, JWT/JWKS authentication, live Azure validation, and production evaluation capture remain `Planned` or `In Progress`. The concrete commands are in [local development](local-development.md); implementation blockers and workstream boundaries are in [implementation readiness](implementation-readiness.md). For the audited status at commit `bdb4eae`, see [MVP gap analysis](mvp-gap-analysis.md) and [MVP baseline](mvp-baseline.md).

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
- `tests/` holds unit tests at the root; integration, security, evaluation, and performance suites use subdirectories as they are added.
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
