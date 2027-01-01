# Tests

## Purpose

This directory contains automated tests for Aksara. The baseline covers configuration, the health and readiness endpoints, request IDs, structured logging, API error envelopes, migration definitions, and PostgreSQL persistence.

## Current State

- pytest 9 is configured in `pyproject.toml`.
- Unit tests cover settings validation, health, readiness, request IDs, the JSON log format, API error envelopes, migration pairing/ordering, schema validation, document parsing, chunking, retrieval result handling, citation mapping, abstention, and typed mock-adapter failures.
- The MVP test foundation provides synthetic Thai/English/mixed PDF and text documents, retrieval fixtures, mock adapters, reusable builders, and temporary test data helpers under `tests/support/` and `tests/fixtures/`.
- RAG orchestration and question API tests (`tests/test_rag_service.py`, `tests/test_rag_resilience.py`, `tests/test_rag_authorization.py`, `tests/test_rag_config.py`, `tests/test_rag_context_prompt.py`, `tests/test_rag_output_citations.py`, `tests/test_rag_provider.py`, `tests/test_questions_api.py`) use injected fake search, repository, LLM, and user-context resolver dependencies. Production bearer/JWKS authentication is covered in `tests/security/test_authentication.py` with generated RSA keys and a fake JWKS fetcher.
- `tests/integration/` adds contract-level ingestion-to-retrieval, retrieval-to-answer, empty-retrieval, citation-validation, invalid-document, provider-failure, authorization-boundary, and end-to-end API workflow tests using deterministic fakes and a test-only API workflow harness. `test_production_rag_workflow.py` exercises the production ingestion pipeline, retrieval orchestration, `RagService`, and question route through the FastAPI app with injected provider doubles. The production upload route, capture storage, and a unified authorization-policy adapter remain `Planned`; the API harness is not production code, although the production document status route is covered in `tests/security/test_authorization_api.py`.
- Integration tests in `tests/integration/` also exercise PostgreSQL migrations and the document/version/chunk repositories against a disposable database. They are skipped unless `AKSARA_TEST_DATABASE_URL` is set (the final acceptance run supplied a disposable PostgreSQL 16 database and all 19 passed); see [local development](../docs/development/local-development.md).
- `tests/evaluation/` tests the versioned smoke dataset loader, metric calculations, runner repeatability/replay, incomplete-run handling, security exposure detection, HTTP capture join, production-path `RagService` scoring, regression comparison, configurable thresholds, retrieval inspection, and CLI. The evaluation package lives in `src/aksara/evaluation/` with dataset artifacts under `evaluation/`.
- `tests/security/` covers RS256 JWT/JWKS authentication, route protection, document status/read-matrix authorization, upload/query input validation, RAG injection and output safeguards, and secret/log leakage. `tests/benchmark/` covers benchmark dataset integrity, metrics/comparison, and a quick CLI smoke run. `tests/providers/` covers the Azure AI Search adapter with fake SDK clients; `tests/retrieval/` covers normalization, filters, ranking, mapping, configuration, and orchestration.
- The foundation uses the shared contracts in `src/aksara/domain/` and `src/aksara/interfaces/` and follows the MVP decision ADRs. Test-only fixture container schemas live in `tests/support/models.py`; reference helpers, the reference chunker, and integration harnesses are documented provisional utilities, not production implementations. See [fixtures/README.md](fixtures/README.md).
- There is no `tests/performance/` load/soak suite yet; the benchmark harness under `src/aksara/benchmark/` is exercised by `tests/benchmark/`. Live Azure/PostgreSQL verification remains `Planned`; see [Known limitations](../docs/development/mvp-limitations.md).

## Test Foundation

- `tests/fixtures/` holds synthetic document and retrieval data, including catalog metadata and intentionally malformed or empty inputs.
- `tests/fakes/` holds mock document repository, parser, embedding, search, and LLM adapters implementing the shared protocols, with deterministic responses and configurable typed failures.
- `tests/support/` holds fixture loaders, builders, reference helpers, the reference chunker, and temporary data management.
- Shared pytest fixtures are defined in `tests/conftest.py`.

Usage details, decision alignment, and known test-double limitations are documented in [fixtures/README.md](fixtures/README.md).

## Test Levels and Suites

| Level / suite | Scope | Location | Status |
|---|---|---|---|
| Unit | Configuration, health/readiness, request IDs, logging/redaction, errors, parsing, chunking, retrieval, RAG, citations, abstention, observability | `tests/` root | Implemented |
| Integration | Production ingestion-to-retrieval, production RAG workflow, citation validation, provider failures, authorization boundaries, test-only API workflow harness, PostgreSQL migrations/repositories | `tests/integration/` | Implemented (PostgreSQL tests require `AKSARA_TEST_DATABASE_URL`) |
| Retrieval / providers | Normalization, policy filters, ranking, mapping, orchestration, Azure AI Search adapter with SDK doubles | `tests/retrieval/`, `tests/providers/` | Implemented |
| Security | JWT/JWKS auth, protected routes, document status read matrix, input/file validation, RAG injection/output/citation safeguards, secret/log leakage | `tests/security/` | Implemented |
| Evaluation | Smoke dataset, metrics, runner, replay, comparison, thresholds, inspection, production-path fixture scoring, CLI | `tests/evaluation/` | Implemented |
| Benchmark | Dataset integrity/tamper checks, metrics/comparison, quick CLI smoke | `tests/benchmark/` | Implemented |
| End-to-end HTTP upload flow | Multipart upload/status/question workflow with production routes | `tests/integration/test_api_workflow.py` uses test harness; production upload route `Planned` | Partially implemented |
| Performance / load | Peak/stress/soak profiles, real-provider latency | `tests/performance/` | `Planned` |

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
uv sync --frozen
uv run pytest
uv run pytest tests/security -q
uv run pytest tests/evaluation -q
uv run pytest tests/benchmark -q

# PostgreSQL migration/repository tests against a disposable database only
# Compose creates only `aksara`; create a disposable test database once
docker compose exec postgres createdb -U aksara aksara_test
AKSARA_TEST_DATABASE_URL='postgresql://aksara:<password>@localhost:5432/aksara_test' \
  uv run pytest tests/integration
```

Recorded verification on commit `917c8d2`: 746 passed, 19 skipped (PostgreSQL integration tests). Final acceptance verification on `main` at `e0baaa0` with a disposable PostgreSQL 16 database: 770 passed, 0 skipped. Format, lint, and type-check commands are documented in [local development](../docs/development/local-development.md); verification details are in [MVP evidence](../docs/development/mvp-evidence.md) and the [MVP acceptance report](../docs/release/mvp-acceptance-report.md).

## Related Documents

- [Coding standards](../docs/development/coding-standards.md)
- [Evaluation strategy](../docs/evaluation/evaluation-strategy.md)
- [Security testing](../docs/security/security-testing.md)
- [Contributing](../CONTRIBUTING.md)
