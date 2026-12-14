# Tests

## Purpose

This directory will contain automated tests for Aksara. It is currently empty because no application code exists yet; the repository initialization phase intentionally avoids creating test scaffolding before the language and frameworks are selected.

## Current State

- No test framework is installed.
- No fixtures or test commands exist.
- The evaluation methodology is documented but not implemented.

## Planned Test Levels

| Level | Scope | Location intent |
|---|---|---|
| Unit | Pure logic, policy evaluation, formatting, redaction | Alongside source modules |
| Integration | Component boundaries with real stores or fakes | `tests/integration/` |
| End-to-end | Query and ingestion paths with synthetic identities | `tests/e2e/` |
| Security | Authorization matrix, injection, upload handling | `tests/security/` |
| Evaluation | Benchmark harness and metric implementation tests | `tests/evaluation/` |
| Performance | Load and soak profiles | `tests/performance/` |

The final layout is `TBD` and will follow the selected stack.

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

All test commands are `TBD`. They will be documented in [local development](../docs/development/local-development.md) once the toolchain is selected.

## Related Documents

- [Coding standards](../docs/development/coding-standards.md)
- [Evaluation strategy](../docs/evaluation/evaluation-strategy.md)
- [Security testing](../docs/security/security-testing.md)
- [Contributing](../CONTRIBUTING.md)
