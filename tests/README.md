# Tests

## Purpose

This directory contains automated tests for Aksara. The baseline covers configuration, the health endpoint, request IDs, and structured logging.

## Current State

- pytest 9 is configured in `pyproject.toml`.
- Unit tests cover settings, health, request IDs, and the JSON log format.
- The MVP test foundation provides synthetic Thai/English/mixed PDF and text documents, retrieval fixtures, mock adapters, reusable builders, and temporary test data helpers under `tests/support/` and `tests/fixtures/`.
- Initial unit tests cover schema validation, document parsing, chunking, retrieval result handling, citation mapping, abstention on missing or insufficient evidence, and typed failures from mock adapters.
- The foundation uses the shared contracts in `src/aksara/domain/` and `src/aksara/interfaces/` and follows the MVP decision ADRs. Test-only fixture container schemas live in `tests/support/models.py`; reference helpers and the reference chunker are documented provisional utilities, not production implementations. See [fixtures/README.md](fixtures/README.md).
- RAG orchestration and question API tests (`tests/test_rag_service.py`, `tests/test_rag_resilience.py`, `tests/test_rag_authorization.py`, `tests/test_rag_config.py`, `tests/test_rag_context_prompt.py`, `tests/test_rag_output_citations.py`, `tests/test_rag_provider.py`, `tests/test_questions_api.py`) use injected fake search, repository, LLM, and user-context resolver dependencies. Production bearer/JWKS authentication and provider adapters remain `Planned`.
- Dedicated security, evaluation, end-to-end, and performance suites do not exist yet; authorization policy unit tests do exist in `tests/test_rag_authorization.py`.

## Test Foundation

- `tests/fixtures/` holds synthetic document and retrieval data, including catalog metadata and intentionally malformed or empty inputs.
- `tests/fakes/` holds mock document repository, parser, embedding, search, and LLM adapters implementing the shared protocols, with deterministic responses and configurable typed failures.
- `tests/support/` holds fixture loaders, builders, reference helpers, the reference chunker, and temporary data management.
- Shared pytest fixtures are defined in `tests/conftest.py`.

Usage details, decision alignment, and known test-double limitations are documented in [fixtures/README.md](fixtures/README.md).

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
