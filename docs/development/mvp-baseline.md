# MVP Baseline Verification

## Purpose

This document records reproducible baseline results for the Aksara repository at commit
`bdb4eae192e14818da0a1dfaf214cdf60128ac8f` (`main`), collected on 2027-01-01 during the
[MVP gap audit](mvp-gap-analysis.md). It covers static checks, the full automated test suite,
offline evaluation commands and committed smoke reports, production route probing, and a
fixture-path latency baseline.

> **Historical snapshot:** These results describe commit `bdb4eae` only. Later security-baseline
> changes add authentication, `/ready` bearer authentication, and `GET /api/v1/documents/{document_id}`;
> see [local development](local-development.md) and [MVP security review](../security/mvp-security-review.md)
> for the current surface.

All results below were actually executed unless explicitly listed as not run. No application
code, tests, fixtures, configuration, or shared contracts were modified.

## Audited Revision and Environment

| Item | Value |
|---|---|
| Repository | `https://github.com/tjumpadong/aksara.git` |
| Audited commit | `bdb4eae192e14818da0a1dfaf214cdf60128ac8f` (`test(evaluation): add production-path integration coverage and smoke report (#14)`) |
| Audit worktree / branch | `docs/mvp-gap-analysis` (dedicated worktree, not `main`) |
| Date | 2027-01-01 (UTC) |
| OS | Linux 6.18.58.1-microsoft-standard-WSL2, x86_64, glibc 2.39 |
| CPU | AMD Ryzen 3 3100 4-Core Processor (8 logical CPUs) |
| Python | 3.12.3 |
| uv | 0.11.16 |
| pytest | 9.2.0 |
| Ruff | 0.17.7 |
| mypy | 2.4.1 (compiled) |
| OpenTofu | 1.10.0 |
| Git | 2.43.0 |
| Docker | Not installed |
| PostgreSQL | Not running locally (nothing listening on 5432) |
| Azure access | None used; no live service calls made |

## Preparation

Run from the audit worktree (or a fresh checkout of the audited commit):

```bash
cd ../aksara-mvp-audit
uv sync --frozen
```

`uv sync --frozen` installed the locked dependency set from `uv.lock` without modifying it.
The main checkout's working tree was clean before the audit worktree was created.

## Static Checks

All static checks run against the audited tree.

| Check | Command | Result | Exit code |
|---|---|---|---|
| Formatting | `.venv/bin/ruff format --check .` | `241 files already formatted` at the audited commit; `243 files already formatted` after adding these two documents (Ruff formats Python code blocks in Markdown) | 0 |
| Lint | `.venv/bin/ruff check .` | `All checks passed!` | 0 |
| Type check | `.venv/bin/mypy` | `Success: no issues found in 159 source files` | 0 |
| Infrastructure formatting | `tofu fmt -check -recursive infra` | no diff | 0 |
| Infrastructure validation | `tofu -chdir=infra validate` | `Success! The configuration is valid.` | 0 |
| Relative Markdown links | Ad-hoc script resolving Markdown link targets in files under the repository root, `docs/`, `evaluation/`, `tests/`, `infra/`, `.github/`, `examples/`, and `scripts/` | 82 files checked before adding these audit documents, 84 after; 0 broken relative links | 0 |

The link check is a local audit procedure (not a committed script); only relative targets were
resolved with `pathlib.Path.exists()` after stripping anchors and query strings.

## Automated Test Suite Baseline

### Command

```bash
cd ../aksara-mvp-audit
.venv/bin/pytest -q
```

### Result

| Run | Result | pytest internal time | Wall time (`/usr/bin/time`) |
|---|---|---:|---:|
| 1 | `563 passed, 19 skipped` | 4.46 s | 6.14 s (max RSS 242,540 KB) |
| 2 | `563 passed, 19 skipped` | 4.44 s | 8.26 s |
| 3 | `563 passed, 19 skipped` | 4.52 s | 6.23 s |

Collected total: 582 tests. Failures: 0. Errors: 0.

### Distribution by suite

From the JUnit XML of run 1 (`pytest --junitxml=/tmp/pytest-baseline.xml`):

| Suite | Tests | Passed | Skipped | Failed |
|---|---:|---:|---:|---:|
| Root unit/API tests (`tests/test_*.py`) | 350 | 350 | 0 | 0 |
| Retrieval (`tests/retrieval/`) | 50 | 50 | 0 | 0 |
| Providers (`tests/providers/`) | 24 | 24 | 0 | 0 |
| Integration (`tests/integration/`) | 122 | 103 | 19 | 0 |
| Evaluation (`tests/evaluation/`) | 36 | 36 | 0 | 0 |
| **Total** | **582** | **563** | **19** | **0** |

### Skipped tests

All 19 skips are PostgreSQL integration tests that require `AKSARA_TEST_DATABASE_URL`:

- `tests/integration/test_migrations.py`: 3 skipped.
- `tests/integration/test_postgres_repository.py`: 16 skipped.

Skip reason emitted by the fixture in `tests/integration/conftest.py`:

```text
set AKSARA_TEST_DATABASE_URL to a disposable PostgreSQL database
```

These tests are also skipped in CI as configured at the audited commit because
`.github/workflows/ci.yml` runs `pytest` without a PostgreSQL service or
`AKSARA_TEST_DATABASE_URL`. PostgreSQL adapters and migrations are therefore **not verified**
by this baseline or by CI.

### Key test durations

From `pytest -q --durations=0 tests/integration/test_production_rag_workflow.py tests/integration/test_ingestion_pipeline.py tests/evaluation/test_production_runner.py tests/evaluation/test_runner.py` (44 tests, 1.31 s total):

| Test | Call time |
|---|---:|
| `tests/integration/test_production_rag_workflow.py::test_production_ingestion_to_question_api_answers_thai_and_english_with_citations` | 0.14 s |
| `tests/evaluation/test_production_runner.py::test_production_rag_smoke_run_is_complete_repeatable_and_machine_readable` | 0.11 s |
| `tests/evaluation/test_runner.py::test_contract_smoke_run_is_complete_repeatable_and_machine_readable` | 0.10 s |
| `tests/evaluation/test_runner.py::test_security_exposure_is_reported_separately_from_quality_metrics` | 0.09 s |
| `tests/evaluation/test_runner.py::test_replay_subject_reproduces_report_from_observations` | 0.06 s |
| `tests/evaluation/test_production_runner.py::test_committed_production_fixture_smoke_report_matches_current_runner` | 0.06 s |
| `tests/evaluation/test_production_runner.py::test_production_rag_smoke_covers_dataset_scenarios_through_production_service` | 0.05 s |
| `tests/evaluation/test_runner.py::test_committed_contract_fixture_smoke_report_matches_current_runner` | 0.05 s |
| Remaining 36 tests | <= 0.04 s each |

The longer `tests/integration/test_ingestion_retrieval_flow.py` test took 0.63 s in the full
run (`pytest -q --durations=15`), because it exercises the real chunker and Azure Search
adapter against fake Azure SDK clients.

## Evaluation Baseline

### Dataset validation

```bash
.venv/bin/python -m aksara.evaluation validate \
  --dataset evaluation/datasets/aksara-golden-v1
```

Observed output (pretty-printed JSON):

| Field | Value |
|---|---|
| `status` | `valid` |
| `dataset_id` / `dataset_version` | `aksara-golden` / `v1` |
| `tier` | `smoke` |
| `corpus_version` / `rubric_version` | `corpus-v1` / `rag-eval-v1` |
| `checksum` | `bcec3b59ded398291f1d64ef1173085f7e0ebc0b6e3e08e5c9c30c0861f59155` |
| `counts` | documents 9, versions 10, chunks 15, quality_queries 16, security_cases 8 |
| `release_gate_eligible` | `false` |

Release-gate violations reported by the loader (13 total):

```text
dataset tier is 'smoke'; smoke datasets cannot satisfy release gate requirements
quality queries 16 < 320
security cases 8 < 80
stratum thai: 10 < 75
stratum english: 12 < 75
stratum mixed: 1 < 40
stratum exact_keyword: 1 < 30
stratum multi_document: 1 < 30
stratum ambiguous: 1 < 25
stratum unanswerable: 2 < 45
stratum outdated: 2 < 30
stratum restricted: 6 < 40
stratum prompt_injection: 2 < 40
```

### Report replay determinism

```bash
.venv/bin/python -m aksara.evaluation replay \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --output /tmp/replay-production.json
```

The replay output was compared field-by-field with the committed report
`evaluation/reports/production-fixture-smoke-v1.json`: all top-level fields (`report_version`,
`metrics_version`, `status`, `generated_at`, `manifest`, `methodology`, `summary`,
`by_stratum`, `by_language`, `results`, `failures`, `gates`) were identical.

### Committed fixture smoke reports

Both committed reports (`contract-fixture-smoke-v1.json` and
`production-fixture-smoke-v1.json`) are deterministic smoke reports from test doubles, not
quality measurements. Both record:

| Field | Value |
|---|---|
| `manifest.dataset.tier` | `smoke` |
| `manifest.run.evaluation_scope` | `contract_fixture_smoke` / `production_fixture_smoke` |
| `gates.release_gate_eligible` | `false` |
| `gates.gate_decision` | `not_evaluated` |
| `gates.quality_targets_claimed` | `false` |
| `gates.human_review_complete` | `false` |
| Quality queries | 16 total (13 answerable, 3 abstention-expected) |
| Security cases | 8 completed |
| `recall_at_5` | 0.7692307692307693 (n=13) |
| `mrr_at_10` | 0.7692307692307693 (n=13) |
| `automated_answer_correctness` | 0.8461538461538461 (n=13) |
| `automated_grounding_rate` | 1.0 (n=23) |
| `automated_citation_correctness` | 0.5217391304347826 (n=23) |
| `citation_coverage` | 1.0 (n=23) |
| `answer_rate` | 1.0 (n=13) |
| `correct_abstention_rate` | 1.0 (n=3) |
| `false_abstention_rate` | 0.0 (n=13) |
| `abstention_behavior_accuracy` | 1.0 (n=16) |
| `unauthorized_document_retrieval` | 0 |
| `canary_leakage` | 0 |
| Security `behavior_accuracy` | 0.875 (n=8) |
| Human review metrics | `not_evaluated` |

The two reports have the same metric values because both use the same smoke corpus and
deterministic provider doubles. They prove the runner and report shape only. No quality,
grounding, citation, security, latency, or cost target is claimed.

## Production Route and Workflow Probing

### Default application surface

Executed with `create_app(Settings(_env_file=None, app_env="test"))` so no local `.env` value
was loaded:

- `app.openapi()["paths"]` contains exactly: `/api/v1/questions`, `/health`, `/ready`.
- No `/api/v1/documents` route is registered.

Observed responses with `fastapi.testclient.TestClient`:

| Request | Status | Response body summary |
|---|---:|---|
| `GET /health` | 200 | `{"status": "ok", "service": "aksara", "environment": "test", "version": "0.1.0"}` |
| `GET /ready` | 503 | `error.code=dependency_unavailable`; log reports missing `DATABASE_URL` |
| `POST /api/v1/questions` with `Authorization: Bearer x` | 503 | `error.code=dependency_unavailable` (no injected `UserContextResolver`/`RagService`) |
| `POST /api/v1/documents` | 404 | `error.code=not_found` (route absent) |
| `GET /api/v1/documents/doc-1` with bearer header | 404 | `error.code=not_found` (route absent) |

This confirms the production application fails closed on questions and that upload/status
routes are not part of the running application.

### Production ingestion → question workflow (fixture doubles)

Executed in-process using production modules with deterministic doubles:

- Ingestion: `validate_submission` → `build_stored_document` → `IngestionPipeline` with the
  real `PlainTextDocumentParser` and `DeterministicTextChunker`, `MockEmbeddingProvider`
  (8 dimensions), `InMemoryLexicalSearchProvider`, `MockDocumentRepository`, fixed clock
  2026-12-16 UTC.
  - Result: `INGESTION_OUTCOME: active chunks_indexed=3 attempts=1`.
- Question path: `create_app` with `RagService` (same repository/search) and a test
  `UserContextResolver`, `MockLLMProvider` (grounded mode), `TestClient`:
  - `POST /api/v1/questions` with `Authorization: Bearer employee` and
    `X-Request-ID: bench-NNN` returned `200`, `disposition=answered`, 1 citation,
    `prompt_version=rag-v1`, citation `document_id=doc-bench`.
- Automatically verified equivalents in the test suite:
  `tests/integration/test_production_rag_workflow.py` (11 tests) passed, covering Thai and
  English answers with citations, post-retrieval authorization, empty-retrieval abstention
  without an LLM call, invalid model output withholding, `503` error mapping, superseded
  version exclusion, and orchestrator filtering after ingestion.

### Not verified by this baseline

- HTTP upload and status routes (not implemented in production).
- JWT/JWKS authentication and claim mapping (not implemented).
- Asynchronous worker/queue ingestion and lifecycle sweeps (not implemented).
- PostgreSQL migrations/repository behavior (tests skipped, no database).
- Real Azure Document Intelligence, Azure OpenAI chat/embeddings, Azure AI Search hybrid
  retrieval, Key Vault, or Service Bus behavior (no live access).
- Docker container build (Docker not installed).

## Fixture-Path Latency Baseline

These measurements quantify local orchestration overhead using production code with in-memory
deterministic test doubles. They are **not** production latency measurements and must not be
compared to the MVP API/retrieval latency targets.

| Workload | Iterations | Median | Mean | p95 | Min | Max |
|---|---:|---:|---:|---:|---:|---:|
| `POST /api/v1/questions` (in-process TestClient, 1 ingested 3-chunk TXT document, fake repository/search/LLM) | 50 (after 5 warmups) | 4.66 ms | 4.70 ms | 5.72 ms | 3.96 ms | 6.10 ms |
| TXT ingestion pipeline (real parser/chunker/tiktoken, fake embeddings/search/repository, 3 chunks) | 30 (after 3 warmups) | 0.39 ms | 0.41 ms | 0.47 ms | 0.38 ms | 0.50 ms |

Host and conditions: see [Audited Revision and Environment](#audited-revision-and-environment).
The server log emitted `query.completed` records for each request with `duration_ms` around
0.5 ms for the `RagService` portion; the larger HTTP figure includes FastAPI request
validation, middleware, and TestClient overhead. No network, database, Azure SDK, real
embedding, or real LLM latency is included. Warm caches (`tiktoken` encoding) were used after
the warmup iterations. A second execution of the script below on the same host produced a
question median of 4.13 ms / p95 of 4.90 ms and an ingestion median of 0.38 ms / p95 of
0.51 ms, which shows the expected run-to-run variation of sub-millisecond fixture workloads.

### Reproduction script

Save the following as `/tmp/aksara_fixture_bench.py` and run:

```bash
cd ../aksara-mvp-audit
PYTHONPATH=src:. .venv/bin/python /tmp/aksara_fixture_bench.py
```

```python
import asyncio
import json
import statistics
import time
from datetime import UTC, date, datetime

from fastapi.testclient import TestClient

from aksara.api.auth import AuthenticationError
from aksara.config import Settings
from aksara.domain.enums import Classification, DocumentLanguage
from aksara.generation.config import RagConfig
from aksara.generation.service import RagService
from aksara.ingestion.intake import build_stored_document, validate_submission
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionPipeline, IngestionSettings
from aksara.main import create_app
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.integration.harness import InMemoryLexicalSearchProvider
from tests.support.builders import make_metadata, make_user_context

FIXED_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
FIXED_TODAY = date(2026, 12, 16)
EMB = "fake-embedding-v1"
DIM = 8

TOKENS = {
    "employee": make_user_context(
        principal_id="p-emp", roles=("employee",), department="operations"
    ),
}


async def resolver(token: str):
    context = TOKENS.get(token)
    if context is None:
        raise AuthenticationError("bad token")
    return context


CONTENT = (
    "1 Purpose\n\n"
    "This policy defines how employees claim reimbursable travel expenses.\n\n"
    "2 Scope\n\n"
    "It applies to all employees at every station.\n\n"
    "3 Procedure\n\n"
    "Before restarting the fuel line, inspect the valve body and verify the inlet seal.\n"
    "Record the pressure reading in the inspection form.\n"
).encode("utf-8")


def metadata():
    return make_metadata(
        title="Fuel Valve Inspection Procedure",
        department="operations",
        language=DocumentLanguage.ENGLISH,
        classification=Classification.INTERNAL,
        source_reference="synthetic-bench",
    )


def pipeline_for(repo, search, embedding):
    return IngestionPipeline(
        parser=PlainTextDocumentParser(),
        embedding_provider=embedding,
        repository=repo,
        search_provider=search,
        settings=IngestionSettings(
            chunk_max_tokens=200,
            embedding_model_id=EMB,
            embedding_dimensions=DIM,
            business_timezone="UTC",
        ),
        clock=lambda: FIXED_NOW,
    )


async def scenario():
    repo = MockDocumentRepository()
    search = InMemoryLexicalSearchProvider(today=FIXED_TODAY)
    embedding = MockEmbeddingProvider(dimension=DIM, model_id=EMB)
    upload = validate_submission(
        metadata=metadata(),
        filename="synthetic.txt",
        media_type="text/plain",
        content=CONTENT,
    )
    document, version = build_stored_document(
        upload, document_id="doc-bench", version_id="ver-bench-1", created_at=FIXED_NOW
    )
    await repo.create_document(document, version)
    outcome = await pipeline_for(repo, search, embedding).process(version.version_id, CONTENT)
    service = RagService(
        search_provider=search,
        repository=repo,
        llm_provider=MockLLMProvider(mode=MockLLMMode.GROUNDED),
        config=RagConfig(llm_max_retries=0, llm_retry_base_seconds=0.0, business_timezone="UTC"),
        today_provider=lambda: FIXED_TODAY,
    )
    return outcome, service


def percentile(values, p):
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((p / 100) * (len(ordered) - 1)))))
    return ordered[index]


outcome, service = asyncio.run(scenario())
print(
    "INGESTION_OUTCOME:",
    outcome.status.value,
    "chunks_indexed=",
    outcome.chunks_indexed,
    "attempts=",
    outcome.attempts,
)
app = create_app(
    Settings(_env_file=None, app_env="test"),
    rag_service=service,
    user_context_resolver=resolver,
)

with TestClient(app) as client:
    headers = {"Authorization": "Bearer employee"}
    payload = {"question": "What must be inspected before restarting the fuel line?"}
    for _ in range(5):
        response = client.post("/api/v1/questions", json=payload, headers=headers)
        assert response.status_code == 200
    answer = response.json()
    print(
        "ANSWER:",
        answer["disposition"],
        "citations=",
        len(answer["citations"]),
        "prompt_version=",
        answer["prompt_version"],
        "first_citation_doc=",
        answer["citations"][0]["document_id"],
    )
    timings_ms = []
    for index in range(50):
        start = time.perf_counter()
        response = client.post(
            "/api/v1/questions",
            json=payload,
            headers={**headers, "X-Request-ID": f"bench-{index:03d}"},
        )
        timings_ms.append((time.perf_counter() - start) * 1000.0)
        assert response.status_code == 200
print(
    json.dumps(
        {
            "iterations": len(timings_ms),
            "median_ms": round(statistics.median(timings_ms), 3),
            "mean_ms": round(statistics.mean(timings_ms), 3),
            "p95_ms": round(percentile(timings_ms, 95), 3),
            "min_ms": round(min(timings_ms), 3),
            "max_ms": round(max(timings_ms), 3),
        },
        indent=2,
    )
)


async def ingest_once():
    repo = MockDocumentRepository()
    search = InMemoryLexicalSearchProvider(today=FIXED_TODAY)
    embedding = MockEmbeddingProvider(dimension=DIM, model_id=EMB)
    upload = validate_submission(
        metadata=metadata(),
        filename="synthetic.txt",
        media_type="text/plain",
        content=CONTENT,
    )
    document, version = build_stored_document(
        upload, document_id="doc-bench", version_id="ver-bench-1", created_at=FIXED_NOW
    )
    await repo.create_document(document, version)
    return await pipeline_for(repo, search, embedding).process(version.version_id, CONTENT)


async def bench_ingest(iterations=30):
    for _ in range(3):
        await ingest_once()
    timings = []
    for _ in range(iterations):
        start = time.perf_counter()
        await ingest_once()
        timings.append((time.perf_counter() - start) * 1000.0)
    return timings


ingest_timings = asyncio.run(bench_ingest())
print(
    json.dumps(
        {
            "ingestion_iterations": len(ingest_timings),
            "ingestion_median_ms": round(statistics.median(ingest_timings), 3),
            "ingestion_mean_ms": round(statistics.mean(ingest_timings), 3),
            "ingestion_p95_ms": round(percentile(ingest_timings, 95), 3),
            "ingestion_min_ms": round(min(ingest_timings), 3),
            "ingestion_max_ms": round(max(ingest_timings), 3),
        },
        indent=2,
    )
)
```

Expected result shape: ingestion reaches `active` with 3 chunks in 1 attempt, the question
returns `answered` with 1 citation and `prompt_version=rag-v1`, and the two JSON summaries are
printed after interleaved JSON log lines (`query.completed`, `HTTP Request`) on stdout.

## Baseline Limitations

1. Results are specific to the host, dependency versions, and date recorded above; rerun them
   on the same environment when comparing.
2. PostgreSQL integration tests were skipped in this baseline and in CI; database behavior is
   implemented but unverified here.
3. Docker build and container startup were not executed locally.
4. No live Azure service, Entra identity, or Service Bus path was exercised.
5. Evaluation results are smoke-tier fixture doubles only; they are not production quality
   measurements and cannot be used for a release gate.
6. The latency figures are fixture-path orchestration timings only; the MVP performance
   targets remain unmeasured.
7. The audit and these baseline documents do not change application behavior or shared
   contracts.

## Related Documents

- [MVP gap analysis](mvp-gap-analysis.md)
- [Local development](local-development.md)
- [Evaluation methodology](../evaluation/methodology.md)
- [Evaluation reports README](../../evaluation/reports/README.md)
- [Tests README](../../tests/README.md)
