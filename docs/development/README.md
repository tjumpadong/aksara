# Development Documentation

## Purpose

This section defines how contributors will work on Aksara: coding standards, Git workflow, and local development expectations. It applies to documentation now and to application code once implementation begins.

## Documents

| Document | Purpose |
|---|---|
| [Coding standards](coding-standards.md) | Code quality, error handling, logging, testing, and documentation rules |
| [Git workflow](git-workflow.md) | Branching, commits, reviews, and releases |
| [Local development](local-development.md) | Environment setup and expected developer workflow |

## Current State

There is no application code, build system, dependency manifest, or local service. This section is a forward-looking standard. Commands that depend on the chosen stack are marked `TBD`.

## Development Principles

- Read the requirements and design document before changing behavior.
- Keep changes small enough to review and revert independently.
- Record material decisions in an ADR before implementation.
- Never bypass authorization, citation validation, or evaluation gates for convenience.
- Use synthetic data only. Never use production documents or credentials.
- Update documentation and status labels in the same pull request as the behavior change.
- Prefer explicit contracts and typed boundaries over implicit coupling.

## Planned Repository Layout

Once implementation starts, code will be organized by component boundary rather than by framework convention alone. The exact layout is `TBD` and will be recorded in an ADR. Constraints:

- Ingestion, retrieval, generation, authorization, and evaluation remain separable.
- Shared contracts live in a clearly named module, not duplicated per service.
- Tests live close to the code they cover, with cross-cutting evaluation fixtures in a dedicated location.
- Generated artifacts are not committed.
- Secrets never appear in code, fixtures, or examples.

## Tooling

Language, package manager, formatter, linter, type checker, and test runner are `TBD`. Whatever is selected must support:

- Reproducible dependency installation with a lockfile.
- Automated formatting and linting in CI.
- Type checking where the language supports it.
- Unit and integration tests with coverage reporting.
- Dependency and secret scanning.

## Getting Help

- Architecture questions: read [architecture](../architecture/README.md), then open a discussion or issue.
- Security questions: follow [SECURITY.md](../../SECURITY.md); do not open a public issue for vulnerabilities.
- Contribution process: see [CONTRIBUTING.md](../../CONTRIBUTING.md).
