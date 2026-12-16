# Tests

## Purpose

This directory contains automated tests for Aksara. The baseline covers configuration, the health endpoint, request IDs, and structured logging.

## Current State

- pytest 9 is configured in `pyproject.toml`.
- Unit tests cover settings, health, request IDs, and the JSON log format.
- No ingestion, retrieval, authorization, or evaluation fixtures exist yet.

## Planned Test Levels

| Level | Scope | Location intent |
|---|---|---|
| Unit | Pure logic, policy evaluation, formatting, redaction | Alongside source modules |
| Integration | Component boundaries with real stores or fakes | `tests/integration/` |
| End-to-end | Query and ingestion paths with synthetic identities | `tests/e2e/` |
| Security | Authorization matrix, injection, upload handling | `tests/security/` |
| Evaluation | Benchmark harness and metric implementation tests | `tests/evaluation/` |
| Performance | Load and soak profiles | `tests/performance/` |

The final layout is `tests/` for unit tests at the root, with subdirectories added for integration, end-to-end, security, evaluation, and performance suites as those capabilities exist.

## Test Data Rules

- All documents, identities, and queries are synthetic.
- Thai and English fixtures are both required.
- Restricted, superseded, and injection fixtures are explicit and labeled.
- No production data, credentials, personal data, or real organization names.
- Fixtures are small and reviewed like code.

## Security Tests

Authorization and injection tests are release-blocking. They must:

- Use production-equivalent policy configuration.
- Compare results with an independent policy oracle.
- Include canary strings that must never appear in answers, citations, logs, or traces.
- Run on every release candidate.

The test plan is specified in [docs/security/security-testing.md](../docs/security/security-testing.md).

## Quality Rules

- A test must be able to fail for the right reason.
- Tests assert behavior, not incidental implementation details.
- A regression test names the defect it prevents.
- Flaky tests are fixed or removed, never retried into silence.
- Test names describe the scenario and expected outcome.

## Commands

```bash
uv sync
uv run pytest
```

Format, lint, and type-check commands are documented in [local development](../docs/development/local-development.md).

## Related Documents

- [Coding standards](../docs/development/coding-standards.md)
- [Evaluation strategy](../docs/evaluation/evaluation-strategy.md)
- [Security testing](../docs/security/security-testing.md)
- [Contributing](../CONTRIBUTING.md)
