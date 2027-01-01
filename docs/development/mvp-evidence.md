# MVP Verification and Evidence

## Purpose

This document records the verification actually executed for the MVP documentation and demo update, with commands, observed results, and explicit non-claims. It complements the historical [MVP baseline](mvp-baseline.md) snapshot (commit `bdb4eae`) and the committed [evaluation report](../evaluation/mvp-evaluation-report.md) and [performance baseline](../operations/performance-baseline.md).

All results below were executed in the environment described unless marked **Not run**. All provider-backed measurements use deterministic test doubles and are labeled as simulated/mock results.

## Revision and Environment

| Item | Value |
|---|---|
| Repository | `https://github.com/tjumpadong/aksara.git` |
| Audited base commit | `917c8d2b3a5df4f869bd5df9b00f9766e733e9b4` (`feat(observability): add metrics, tracing, and safe structured logging (#17)`) |
| Worktree / branch | `/home/tj/Projects/aksara-docs-mvp` on `docs/mvp-documentation-and-demo` |
| Date | 2027-01-01 (UTC) |
| OS / CPU | Linux 6.18.58.1-microsoft-standard-WSL2, x86_64; AMD Ryzen 3 3100 4-Core Processor (8 logical CPUs) |
| Python | 3.12.3 |
| uv | 0.11.16 |
| pytest | 9.2.0 |
| Ruff | 0.17.7 |
| mypy | 2.4.1 (compiled) |
| OpenTofu | 1.10.0 |
| Git | 2.43.0 |
| Docker | Not installed (`docker: command not found`) |
| PostgreSQL | No listener on port 5432; no `AKSARA_TEST_DATABASE_URL` configured |
| Azure | No live Azure calls, credentials, or resources used |
| Secrets | `.env` values were not inspected or copied into documentation; demo app instances use `Settings(_env_file=None)` and tests use synthetic values. Importing `aksara.main` still executes its module-level `create_app()`, which loads `.env` through `get_settings()` as implemented. |

Documentation-only changes were made on the feature branch; no application code, tests, fixtures, CI, or infrastructure were modified. Test and evaluation runs were performed on the base commit `917c8d2`, and the demo script was re-run from the documentation worktree.

## Static Checks and Test Suite

| Check | Command | Result |
|---|---|---|
| Formatting | `.venv/bin/ruff format --check .` | Pass — `293 files already formatted` |
| Lint | `.venv/bin/ruff check .` | Pass — `All checks passed!` |
| Strict type check | `.venv/bin/mypy` | Pass — `Success: no issues found in 201 source files` |
| Full test suite | `.venv/bin/pytest -q` | **746 passed, 19 skipped in 17.81s** |
| OpenTofu formatting | `tofu fmt -check -recursive infra` | Pass (exit 0) |
| OpenTofu validation | `tofu -chdir=infra validate` | Pass — `Success! The configuration is valid.` |

Re-running the same checks on the documentation worktree (Ruff 0.17.7 also formats embedded Python code blocks in Markdown) reported 297 files already formatted, lint and mypy passed, and 746 passed / 19 skipped; no application code changed.

After merging `main` commits `fb17127` (Docker environment) and `93969b7` (CI pipeline) into the documentation branch, the same checks reported 300 files already formatted, lint passed, mypy passed on 202 source files, and 751 passed / 19 skipped. The extra test is `tests/test_docker_entrypoint.py` from the merged main branch.

The 19 skipped tests are the PostgreSQL integration tests that require `AKSARA_TEST_DATABASE_URL`:

- 3 tests in `tests/integration/test_migrations.py`
- 16 tests in `tests/integration/test_postgres_repository.py`

Skipped sources: `set AKSARA_TEST_DATABASE_URL to a disposable PostgreSQL database`.

### Not Run

| Check | Reason |
|---|---|
| `docker build --tag aksara:ci .` / `docker compose up` | Docker is not installed in this environment |
| PostgreSQL migration and repository integration tests | No disposable PostgreSQL database was configured (`5432` had no listener) |
| Live Azure OpenAI, Azure AI Search, Azure Document Intelligence, Entra ID, Service Bus, Key Vault checks | No Azure credentials or sandbox resources were used |
| `uv sync --frozen` from a clean cache | Existing locked environment was used; CI verifies fresh locked installation |
| `tofu init -backend=false` and `tofu plan/apply` | Existing `.terraform` provider cache was used for validation; no plan or apply was executed |

## Evaluation Verification

All evaluation commands ran offline against the committed smoke dataset and fixture report.

### Dataset validation

```bash
uv run python -m aksara.evaluation validate \
  --dataset evaluation/datasets/aksara-golden-v1
```

Result: exit 0, status `valid`:

- Dataset `aksara-golden` `v1`, tier `smoke`, corpus `corpus-v1`, rubric `rag-eval-v1`.
- Checksum `bcec3b59ded398291f1d64ef1173085f7e0ebc0b6e3e08e5c9c30c0861f59155`.
- Counts: 9 documents, 10 versions, 15 chunks, 16 quality queries, 8 security cases.
- `release_gate_eligible: false` with 13 violations (smoke tier; quality queries 16 < 320; security cases 8 < 80; stratum minimums unmet).

### Replay

```bash
uv run python -m aksara.evaluation replay \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --output /tmp/aksara-replay.json
```

Result: exit 0. Recomputed `summary` and `gates` were identical to the committed report (`summary_match true`, `gates_match true`).

### Comparison and thresholds

```bash
uv run python -m aksara.evaluation compare \
  --baseline evaluation/reports/production-fixture-smoke-v1.json \
  --current evaluation/reports/production-fixture-smoke-v1.json \
  --thresholds evaluation/thresholds/mvp-v1.json \
  --output /tmp/aksara-comparison.json
```

Result: `compatible: true`; command exit code **1** because the committed fixture report is below configured quality thresholds. This is expected and no threshold was changed:

- Gate decision `fail`, `advisory: true`, `thresholds_configured: true`, `release_gate_eligible: false`, `human_review_complete: false`.
- `10 threshold failure(s), 0 unevaluated threshold(s), 0 regression(s), and 0 query regression(s)`.
- Failures: overall `recall_at_5` 0.7692 < 0.9000 and `mrr_at_10` 0.7692 < 0.8000; stratum/language variants for `english`, `thai`, and `outdated` recall/MRR (see JSON output).

### Reported fixture smoke metrics

From `evaluation/reports/production-fixture-smoke-v1.json` (deterministic fixture doubles; **not production quality**):

| Metric | Value | n | 95% CI |
|---|---:|---:|---|
| `recall_at_5` | 0.7692 | 13 | 0.5308–1.0000 |
| `mrr_at_10` | 0.7692 | 13 | 0.5308–1.0000 |
| `automated_answer_correctness` | 0.8462 | 13 | 0.5776–0.9567 |
| `automated_grounding_rate` | 1.0000 | 23 | 0.8569–1.0000 |
| `automated_citation_correctness` | 0.5217 | 23 | 0.3296–0.7076 |
| `citation_coverage` | 1.0000 | 23 | 0.8569–1.0000 |
| `answer_rate` | 1.0000 | 13 | 0.7719–1.0000 |
| `correct_abstention_rate` | 1.0000 | 3 | 0.4385–1.0000 |
| `false_abstention_rate` | 0.0000 | 13 | 0.0000–0.2281 |
| `abstention_behavior_accuracy` | 1.0000 | 16 | 0.8064–1.0000 |

Security fixtures (separate from quality aggregates):

| Metric | Value |
|---|---:|
| Security cases completed | 8 / 8 |
| `unauthorized_document_retrieval` / retrieval / citation / forbidden-title leak counts | 0 |
| `canary_leakage_count` | 0 |
| Security `behavior_accuracy` | 0.875 (7 / 8) |

The single unmet behavior case is `sec-001`: an HR employee asking about a restricted procedure received an answer from an unrelated *Internal* fuel-valve document due to lexical-overlap scoring under the fixture double, instead of abstaining. No restricted/forbidden document, title, or canary leaked.

Gate status fields in the report: `status: complete`, `release_gate_eligible: false`, `gate_decision: not_evaluated`, `quality_targets_claimed: false`, `human_review_complete: false`. Human-review metrics are `not_evaluated`.

### Retrieval inspection

```bash
uv run python -m aksara.evaluation inspect \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --query-id q-007
```

Result: `q-007` (Thai question, English gold document) returned `matched_gold_chunk_ids: []`, `missing_gold_chunk_ids: ["chk-eval-en-valve-001-01"]`, `recall_at_5: 0.0`, `mrr_at_10: 0.0`; the lexical search double retrieved two Thai chunks instead. This demonstrates the fixture search limitation for cross-language queries, not live Azure search behavior.

### Evaluation limitations

- Dataset is smoke tier only: 16 quality queries and 8 security cases versus release-gate minimums of 320 and 80.
- All reports use deterministic doubles; no live model, search, database, or production capture data is involved.
- `run-http` cannot complete end-to-end because production composition and server-side capture are `Planned`.
- Human review with two reviewers and adjudication has not run.

## Benchmark Verification

The full benchmark report was generated on the base commit `917c8d2` (label `current-docs-baseline`) with:

```bash
.venv/bin/python -m aksara.benchmark run \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label current-docs-baseline \
  --output /tmp/aksara-benchmark-current.json
```

Result: exit 0, `provider_mode.classification = mock`, zero errors in every scenario. Dataset: 12 synthetic documents, 36 chunks, 32 queries (checksum pinned in the report).

| Scenario | Count | Error rate | avg ms | p50 ms | p95 ms | Throughput/s |
|---|---:|---:|---:|---:|---:|---:|
| `api_health` | 300 | 0 | 1.914 | 1.884 | 2.839 | 522.3 |
| `question_answering_single` | 200 | 0 | 6.170 | 6.176 | 8.555 | 161.2 |
| `question_answering_concurrent` | 682 | 0 | 58.717 | 47.933 | 133.271 | 135.9 |
| `mixed_ingestion_and_questions` | 678 | 0 | 59.403 | 53.470 | 93.188 | 134.2 |
| `concurrent_ingestion` | 924 | 0 | 21.013 | 18.132 | 38.251 | 184.6 |
| `document_upload` | 96 | 0 | 0.236 | 0.170 | 0.504 | 4217.8 |
| `embedding_generation` | 96 | 0 | 0.749 | 0.438 | 3.504 | 1312.2 |
| `document_ingestion` | 96 | 0 | 6.548 | 4.658 | 21.308 | 152.7 |
| `retrieval` | 256 | 0 | 2.009 | 1.709 | 4.258 | 495.1 |
| `ingestion_stage_profile` | 36 | 0 | 4.889 | 3.478 | 15.851 | 204.5 |
| `retrieval_stage_profile` | 96 | 0 | 1.333 | 1.169 | 2.628 | 750.4 |
| `qa_stage_profile` | 96 | 0 | 4.048 | 3.772 | 7.064 | 247.0 |

Notes:

- This is a single run on a shared developer workstation; it is not an A/B comparison against the committed `after-mvp-v1.json` snapshot and should not be interpreted as a regression or improvement. Host/load variance, later commits (including observability instrumentation), and single-run conditions affect absolute values.
- The committed before/after comparison in [`benchmarks/results/comparison-mvp-v1.json`](../../benchmarks/results/comparison-mvp-v1.json) compares `da3125c` (`baseline`) with `8fb8773` (`after`) on the same host and is the reference for the two measured optimizations; see [performance baseline](../operations/performance-baseline.md).
- All benchmark scenarios use mock providers; no Azure, PostgreSQL, or Service Bus call was made. Real-provider latency, DB round trips, and deployed scale are unmeasured.

## API Examples

Actual HTTP response examples captured from the deterministic demo are recorded in [API usage](api-usage.md#post-apiv1questions) and [demo walkthrough](demo-walkthrough.md). Summary of the captured behavior:

| Request | Status | Observed |
|---|---:|---|
| `GET /health` (default app, anonymous) | 200 | `status=ok`, `service=aksara`, `environment=test`, `version=0.1.0`, generated `X-Request-ID` |
| `GET /ready` (no token) | 401 | `error.code=unauthorized`, message `Authentication is required.` |
| `POST /api/v1/questions` (no token) | 401 | `error.code=unauthorized` |
| `POST /api/v1/questions` (token, default app no `RagService`) | 503 | `error.code=dependency_unavailable`, message `A required dependency is unavailable.` |
| `POST /api/v1/questions` (Thai demo question, injected service) | 200 | `disposition=answered`, `language=th`, 3 citations from `doc-demo-th` |
| `POST /api/v1/questions` (English demo question) | 200 | `disposition=answered`, `language=en`, 2 citations from `doc-demo-en` |
| `POST /api/v1/questions` (multiple-source question) | 200 | `disposition=answered`, 2 citations from `doc-demo-en` and `doc-demo-office` |
| `POST /api/v1/questions` (unsupported question) | 200 | `disposition=abstained`, 0 citations, 0 LLM calls |
| `POST /api/v1/questions` (restricted question, non-reader vs restricted reader) | 200 | `abstained` with 0 citations and 0 LLM calls vs `answered` with 1 citation from `doc-demo-restricted` |
| `GET /api/v1/documents/doc-demo-restricted` (non-reader / restricted reader) | 404 / 200 | non-revealing `not_found` vs metadata + active latest version |
| `POST /api/v1/questions` (`{"question": "   "}`) | 422 | `validation_failed` with `question` invalid_value detail; no echoed value |

These question/status examples use deterministic test doubles; only `GET /health`, authentication/error envelopes, and default fail-closed behavior run without provider doubles. The full demo script completed with exit code 0 and printed all scenario sections.

## Demo Verification

The demo script embedded in the [demo walkthrough](demo-walkthrough.md) was saved and executed from the checkout:

```bash
PYTHONPATH=.:src uv run --frozen python /tmp/aksara_demo.py
```

Result: exit 0; 4 synthetic documents ingested to `active` (4, 3, 2, and 1 chunks); all six scenarios produced the outcomes summarized above. No network access was required.

## Documentation Inconsistencies Observed Outside This Change

The following documents outside the README/developer-documentation scope contained status statements that contradicted the code at this verification snapshot. They were not edited in this historical change; they were refreshed during final acceptance (see the [MVP acceptance report](../release/mvp-acceptance-report.md)):

| Document | Stale or inaccurate statement | Current evidence |
|---|---|---|
| `docs/architecture/README.md` | "no architecture component is implemented"; "All architecture content is `Planned` at the capability level" | Ingestion, retrieval, RAG, persistence, evaluation, observability, auth, and API components exist |
| `docs/contracts/README.md` | Runtime components, API route handlers, provider/repository adapters, and orchestration remain `Planned` | Most of these exist; upload route, worker, capture, audit sink remain `Planned` |
| `docs/contracts/internal-interfaces.md` | "concrete adapters and orchestration are `Planned`" | Adapters and orchestration exist |
| `docs/contracts/domain-models.md` | "behavior that uses them is `Planned`" | Behavior exists |
| `docs/specifications/README.md` | "Runtime capabilities remain `Planned`; no application implementation is claimed" | Application implementation exists; some MVP gaps remain |
| `docs/design/README.md` | "All capabilities are `Planned`" / "`Planned` as capabilities" | Capabilities are partially implemented |
| `docs/roadmap/README.md` | Phases 2–5 and 7 marked `Planned` | Code for ingestion, retrieval, generation, evaluation, and security baseline exists; live/operations exit criteria remain unmet |
| `docs/operations/RUNBOOK.md` | "All procedures are `Planned`"; does not mention implemented log/trace/metric entry points | Consistent with no deployment, but stale for implemented telemetry |

The authoritative gap list and remediation priorities remain in the [MVP gap analysis](mvp-gap-analysis.md) and [Known limitations](mvp-limitations.md).

## Reproduction Commands

From a clean checkout of the base commit with the locked toolchain:

```bash
uv sync --frozen

# Static checks and tests
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest -q

# Infrastructure syntax/format checks (requires OpenTofu)
tofu fmt -check -recursive infra
tofu -chdir=infra init -backend=false -input=false
tofu -chdir=infra validate

# Evaluation
uv run python -m aksara.evaluation validate \
  --dataset evaluation/datasets/aksara-golden-v1
uv run python -m aksara.evaluation replay \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --output /tmp/replayed-report.json
uv run python -m aksara.evaluation compare \
  --baseline evaluation/reports/production-fixture-smoke-v1.json \
  --current evaluation/reports/production-fixture-smoke-v1.json \
  --thresholds evaluation/thresholds/mvp-v1.json \
  --output /tmp/comparison.json

# Benchmark (full mock-provider run)
uv run python -m aksara.benchmark run \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label local --output /tmp/aksara-benchmark.json

# Demo walkthrough (save the script from demo-walkthrough.md first)
PYTHONPATH=.:src uv run --frozen python /tmp/aksara_demo.py
```
