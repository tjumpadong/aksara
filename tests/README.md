# Tests

## Purpose

This directory contains automated tests for Aksara. The baseline covers configuration, the health and readiness endpoints, request IDs, structured logging, API error envelopes, migration definitions, and PostgreSQL persistence.

## Current State

- pytest 9 is configured in `pyproject.toml`.
- Unit tests cover settings validation, health, readiness, request IDs, the JSON log format, API error envelopes, migration pairing/ordering, schema validation, document parsing, chunking, retrieval result handling, citation mapping, abstention, and typed mock-adapter failures.
- The MVP test foundation provides synthetic Thai/English/mixed PDF and text documents, retrieval fixtures, mock adapters, reusable builders, and temporary test data helpers under `tests/support/` and `tests/fixtures/`.
- RAG orchestration and question API tests (`tests/test_rag_service.py`, `tests/test_rag_resilience.py`, `tests/test_rag_authorization.py`, `tests/test_rag_config.py`, `tests/test_rag_context_prompt.py`, `tests/test_rag_output_citations.py`, `tests/test_rag_provider.py`, `tests/test_questions_api.py`) use injected fake search, repository, LLM, and user-context resolver dependencies. Production bearer/JWKS authentication and provider adapters remain `Planned`.
- `tests/integration/` adds contract-level ingestion-to-retrieval, retrieval-to-answer, empty-retrieval, citation-validation, invalid-document, provider-failure, authorization-boundary, and end-to-end API workflow tests using deterministic fakes and a test-only API workflow harness. `test_production_rag_workflow.py` exercises the production ingestion pipeline, retrieval orchestration, `RagService`, and question route through the FastAPI app with injected provider doubles. Production upload/status API handlers, capture storage, and the production authorization-policy adapter remain `Planned`; the harness is not production code.
- Integration tests in `tests/integration/` also exercise PostgreSQL migrations and the document/version/chunk repositories against a disposable database. They are skipped unless `AKSARA_TEST_DATABASE_URL` is set; see [local development](../docs/development/local-development.md).
- `tests/evaluation/` tests the versioned smoke dataset loader, metric calculations, runner repeatability/replay, incomplete-run handling, security exposure detection, HTTP capture join, production-path `RagService` scoring, and CLI. The evaluation package lives in `src/aksara/evaluation/` with dataset artifacts under `evaluation/`.
- The foundation uses the shared contracts in `src/aksara/domain/` and `src/aksara/interfaces/` and follows the MVP decision ADRs. Test-only fixture container schemas live in `tests/support/models.py`; reference helpers, the reference chunker, and integration harnesses are documented provisional utilities, not production implementations. See [fixtures/README.md](fixtures/README.md).
- Dedicated security and performance suites do not exist yet; authorization policy unit tests live in `tests/retrieval/test_authorization.py` and `tests/test_rag_authorization.py`. See [evaluation methodology](../docs/evaluation/methodology.md).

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
| Integration | Component boundaries with fakes (ingestion, retrieval-to-answer, citations, failures, auth boundaries) | `tests/integration/` |
| End-to-end | Contract-level upload/status/question workflow with synthetic identities; production question route with injected providers | `tests/integration/test_api_workflow.py`, `tests/integration/test_production_rag_workflow.py` (production upload/status route E2E `Planned`) |
| Security | Authorization matrix, injection, upload handling | `tests/integration/test_authorization_boundaries.py` (production policy adapter `Planned`) |
| Evaluation | Golden dataset, metrics, runner, replay, reports | `tests/evaluation/` |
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
