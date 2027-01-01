# MVP Acceptance Report

**Report date:** 2027-01-01 (UTC)
**Verified revision:** `e0baaa0d605ada4a53d0f368067c614ba95cf6a4` (`main`)
**Verification branch:** `chore/mvp-final-acceptance` (dedicated worktree from origin/main)
**Final MVP status:** **PASS** — MVP technical-demonstration scope

> **Scope statement.** This PASS certifies the documented MVP baseline for a public technical demonstration using deterministic provider doubles, local PostgreSQL, and CI container verification. It is **not** a production-readiness certification. The HTTP upload route, production composition root, ingestion worker/queue, source storage, idempotency store, lifecycle sweeps, durable audit sink, malware scanning, live Azure verification, release-gate evaluation, and deployment remain `Planned` and are listed under [Known issues and remaining limitations](#known-issues-and-remaining-limitations).

## Summary

The clean-checkout acceptance run verified the documented local setup, migration lifecycle, health and readiness endpoints, offline ingestion-to-question workflow, citation and abstention behavior, authorization boundaries, automated test suites, reproducible evaluation, mock-provider benchmark, secret hygiene, observability signals, and CI status.

| Area | Result | Primary evidence |
|---|---|---|
| Clean environment and setup | PASS | `uv sync --frozen`, `uv pip check`, local Uvicorn start, health/readiness checks |
| Database initialization and migrations | PASS | `0001_initial` applied, idempotent re-run, rollback and re-apply against disposable PostgreSQL 16.16 |
| Functional acceptance | PASS | Documented demo walkthrough (6 scenarios), production-path integration tests, full suite |
| Quality acceptance | PASS | 770 tests passed (0 failed, 0 skipped), format/lint/type checks, evaluation, benchmark, CI |
| Security acceptance | PASS | 122 security tests, secret/history scan, no critical findings in the implemented MVP surface |
| Operational acceptance | PASS with CI evidence | Local Uvicorn logging/tracing/shutdown; Docker build/startup verified in main CI run `53151069018` |
| Documentation accuracy | PASS | Stale architecture/contract/design/roadmap/runbook status statements refreshed; limitations disclosed |
| Production readiness | NOT CLAIMED | Production blockers remain `Planned`; see [Known issues and remaining limitations](#known-issues-and-remaining-limitations) |

## Environment

| Item | Value |
|---|---|
| Repository | `https://github.com/tjumpadong/aksara.git` |
| Base commit | `e0baaa0` (`docs(mvp): finalize documentation, demo walkthrough, and evidence (#22)`) |
| Worktree / branch | `/home/tj/Projects/aksara-release-acceptance` on `chore/mvp-final-acceptance` |
| OS / kernel | Linux 6.18.58.1-microsoft-standard-WSL2, x86_64 |
| CPU | AMD Ryzen 3 3100 4-Core Processor (8 logical CPUs) |
| Python / uv | Python 3.12.3 / uv 0.11.16 |
| Dependencies | Locked environment from `uv.lock`; 81 packages checked compatible |
| PostgreSQL | Disposable user-space PostgreSQL 16.16 on `127.0.0.1:55432` (local acceptance only) |
| Docker | Not installed on the acceptance host; container configuration/build/startup verified by CI |
| Azure | No cloud credentials or live Azure calls used; deterministic provider doubles only |
| Secrets | Existing `.env` files were not inspected or copied; acceptance used a locally created gitignored `.env` with local-only values |

## Acceptance Checklist

| # | Criterion | Result | Verification |
|---|---|---|---|
| 1 | Core document question-answering workflow works end to end | PASS | Production ingestion pipeline, retrieval, `RagService`, and HTTP question route exercised end to end by the documented demo and `tests/integration/test_production_rag_workflow.py` (11 tests), with deterministic provider doubles and local PostgreSQL repository tests |
| 2 | Answers contain valid source citations | PASS | Demo answers cite source documents mapped from retrieved records; citation/citation-validation tests pass (`tests/test_citations.py`, `tests/test_rag_output_citations.py`, `tests/integration/test_citation_validation.py`); evaluation reports zero fabricated/unauthorized/outdated citations and `citation_coverage=1.0` |
| 3 | Unsupported questions are handled correctly | PASS with documented gap | Demo unsupported question abstains with 0 citations and 0 LLM calls; restricted non-reader abstains; `tests/test_abstention.py` (13) and empty-retrieval tests pass; quality `correct_abstention_rate=1.0`, `false_abstention_rate=0.0`. Security fixture `sec-001` expected abstention but answered an unrelated Internal document; no restricted content leaked (see Known Issues #11). |
| 4 | Document access restrictions are enforced | PASS | Demo shows restricted content answered only for `restricted_reader`; status endpoint returns non-revealing `404`; authorization boundary/security suites pass; zero unauthorized retrieval/citation/title/canary leaks in evaluation |
| 5 | Automated tests pass | PASS | Full suite: **770 passed, 0 failed, 0 skipped** with disposable PostgreSQL; format, lint, strict mypy, lockfile, dependency checks pass |
| 6 | Evaluation results are reproducible | PASS | Dataset validation succeeds; regenerated smoke report and replay are byte-identical to committed report; baseline comparison compatible/pass; advisory threshold comparison fails as expected for smoke tier |
| 7 | Local deployment is reproducible | PASS | Documented local Uvicorn path starts and serves `/health`; migrations apply/rollback/re-apply; `/ready` returns 200 against PostgreSQL; main CI validates Compose, builds image, and starts container |
| 8 | No critical security issues remain | PASS | Security suite (122 tests), secret/history scan, input validation, authorization, injection/output guards, redacted logs; remaining production blockers are documented and not exercised through unimplemented routes |
| 9 | Documentation accurately reflects the implementation | PASS | README, architecture, contracts, design, specifications, roadmap, runbook, limitations, and tests documentation refreshed to match the implemented MVP; remaining gaps explicitly labeled `Planned` |

## Clean Environment Verification

Performed from a fresh worktree created from `origin/main` (no tracked changes before the acceptance documentation work):

```bash
git worktree add /home/tj/Projects/aksara-release-acceptance -b chore/mvp-final-acceptance origin/main
cd /home/tj/Projects/aksara-release-acceptance
uv sync --frozen
uv pip check --python .venv/bin/python
```

Observed results:

- `uv sync --frozen` installed the locked environment cleanly.
- `uv lock --check`: resolved 84 packages, exit 0.
- `uv pip check --python .venv/bin/python`: 81 packages compatible, exit 0.
- A local gitignored `.env` was created from `.env.example` with local-only values; `git status --short` remained clean (`.env` ignored).
- Application started with the documented command family:
  `uv run --frozen uvicorn aksara.main:app --host 127.0.0.1 --port 18080`.
- `GET /health` returned `200`:
  `{"status":"ok","service":"aksara","environment":"development","version":"0.1.0"}`.
- `X-Request-ID` header echoed a caller-supplied ID (`accept-trace-1`) and generated IDs when absent.
- `GET /ready` without a bearer token returned `401 unauthorized` with `WWW-Authenticate: Bearer`.
- `POST /api/v1/questions` without a token returned `401 unauthorized` with the standard error envelope.
- `GET /ready` with an injected test resolver and `DATABASE_URL` pointing at PostgreSQL returned `200`
  `{"status":"ready","service":"aksara","environment":"test","version":"0.1.0"}` after a real database ping.
- `SIGTERM` produced Uvicorn logs `Shutting down`, `Application shutdown complete`, `Finished server process` (signal exit code 143, no traceback).

### Database initialization and migrations

| Check | Result |
|---|---|
| `python -m aksara.repositories.migrate` | `applied migrations: 0001_initial` |
| Second run | `database is up to date` |
| `schema_migrations` contents | `0001_initial` |
| `python -m aksara.repositories.migrate --down` | `rolled back 0001_initial` |
| Re-apply after rollback | `applied migrations: 0001_initial` |
| Integration migrations/repository tests | 3 migration tests + 17 repository tests passed against PostgreSQL |

## Functional Acceptance

The documented demo walkthrough script was extracted from
[`docs/development/demo-walkthrough.md`](../development/demo-walkthrough.md) and executed with
`PYTHONPATH=.:src uv run --frozen python build/demo_script.py`; exit code 0.

| Scenario | Observed result |
|---|---|
| Thai document ingested, Thai question | `200`, `disposition=answered`, `language=th`, 3 citations, all from `doc-demo-th`; 1 LLM call |
| English document ingested, English question | `200`, `disposition=answered`, `language=en`, 2 citations from `doc-demo-en`; 1 LLM call |
| Cross-language question (Thai question over English policy) | Lexical double answers from the Thai document due to fixture lexical overlap; documented limitation, not hidden |
| Multiple sources in one answer | `200`, 2 citations from `doc-demo-en` and `doc-demo-office` |
| Unsupported question | `200`, `disposition=abstained`, 0 citations, 0 LLM calls |
| Restricted document, non-reader vs restricted reader | Non-reader abstains (0 citations, 0 LLM calls); `restricted_reader` answers with 1 citation from `doc-demo-restricted` |
| Document status authorization | Operations user `404`; HR non-reader `404`; HR `restricted_reader` `200` with metadata and active version |
| Default fail-closed app | `/health` `200`; protected endpoint without token `401`; token without `RagService` `503 dependency_unavailable` |

Ingestion outcomes in the demo: four synthetic documents reached `active` with 4, 3, 2, and 1 chunks respectively.

Feature-level evidence from the full suite:

| Feature | Primary tests (all passed) |
|---|---|
| Intake validation and parsing | `test_ingestion_intake.py` (7), `test_document_parsing.py` (11), `test_ingestion_parsing.py` (13), `test_ingestion_language.py` (5) |
| Thai-aware chunking | `test_chunking.py` (13), `test_ingestion_chunking.py` (14) |
| Embedding generation/batching | `test_ingestion_embeddings.py` (10, includes `AzureOpenAIEmbeddingProvider`) |
| Indexing, lifecycle, retries | `test_ingestion_lifecycle.py` (33), `test_ingestion_pipeline.py` (19), `test_provider_failures.py` (10) |
| Thai/English retrieval and authorization | `tests/retrieval/*` (50), `tests/providers/test_azure_search.py` (25) |
| Grounded generation, citations, abstention | `test_rag_service.py` (15), `test_rag_context_prompt.py` (10), `test_rag_provider.py` (13), `test_rag_output_citations.py` (19), `test_rag_resilience.py` (6), `test_citations.py` (7), `test_abstention.py` (13) |
| Authorization boundaries | `test_authorization_boundaries.py` (22), `test_rag_authorization.py` (4), `test_authorization_api.py` (8) |
| Production-path workflow | `test_production_rag_workflow.py` (11), `test_ingestion_to_retrieval.py` (3), `test_ingestion_retrieval_flow.py` (2), `test_retrieval_to_answer.py` (9), `test_api_workflow.py` (3) |

All functional results above use deterministic provider doubles for Azure OpenAI, Azure AI Search,
Azure Document Intelligence, and Entra ID; PostgreSQL migration/repository tests use a real
disposable PostgreSQL server. Live Azure behavior is not claimed.

## Quality Acceptance

### Static checks and dependency validation

| Check | Command | Result |
|---|---|---|
| Lockfile | `uv lock --check` | PASS — 84 packages resolved |
| Dependency consistency | `uv pip check --python .venv/bin/python` | PASS — 81 packages compatible |
| Formatting | `uv run --frozen ruff format --check .` | PASS — 300 files already formatted (before acceptance docs; re-checked after docs) |
| Lint | `uv run --frozen ruff check .` | PASS — all checks passed |
| Strict type check | `uv run --frozen mypy` | PASS — no issues in 202 source files |

### Test execution

Command:

```bash
AKSARA_TEST_DATABASE_URL=postgresql://aksara@127.0.0.1:55432/aksara_test \
  uv run --frozen --with "coverage==7.18.1" coverage run --source=src -m pytest -q \
  --junitxml=build/test-results/pytest-junit.xml
```

| Suite | Tests | Failed/errors | Skipped |
|---|---:|---:|---:|
| Unit and component | 457 | 0 | 0 |
| Integration | 122 | 0 | 0 |
| Security | 122 | 0 | 0 |
| Evaluation | 62 | 0 | 0 |
| Benchmark | 7 | 0 | 0 |
| **Total** | **770** | **0** | **0** |

- Result: `770 passed in 27.21s`.
- Line coverage (informational, no coverage gate): **75%** (8,078 statements, 2,044 missing).
- Previously skipped PostgreSQL tests (19) all passed with `AKSARA_TEST_DATABASE_URL` configured.

### RAG evaluation

Commands run offline against `evaluation/datasets/aksara-golden-v1`:

1. `python -m aksara.evaluation validate` — `valid`; dataset `aksara-golden` `v1`, tier `smoke`,
   checksum `bcec3b59ded398291f1d64ef1173085f7e0ebc0b6e3e08e5c9c30c0861f59155`; counts:
   9 documents, 10 versions, 15 chunks, 16 quality queries, 8 security cases.
   `release_gate_eligible=false` (smoke tier; 13 release-gate violations, including query/security
   minimums).
2. Regenerated production-path smoke report with `tests.evaluation.production_support.run_production_smoke()`:
   byte-identical to `evaluation/reports/production-fixture-smoke-v1.json`.
3. `python -m aksara.evaluation replay`: output byte-identical to committed report (`REPLAY_IDENTICAL`,
   exit 0).
4. `python -m aksara.evaluation compare` against committed baseline without thresholds:
   `compatible=true`, `gate.decision=pass` (no regressions), advisory.
5. `python -m aksara.evaluation compare` with `evaluation/thresholds/mvp-v1.json`:
   `compatible=true`, `gate.decision=fail`, `advisory=true`, exit 1, **10 threshold failures**
   (expected for the smoke fixture; thresholds were not changed). Failures: overall `recall_at_5`
   0.7692 < 0.90, overall `mrr_at_10` 0.7692 < 0.80, plus stratum/language recall/MRR failures for
   `english`, `thai`, and `outdated`.
6. `python -m aksara.evaluation inspect --query-id q-007`: shows the lexical fixture misses the gold
   English chunk for the Thai cross-language query, documenting the known fixture limitation.

Reported smoke metrics (deterministic fixture doubles; **not production quality**):

| Metric | Value | n |
|---|---:|---:|
| `recall_at_5` | 0.7692 | 13 |
| `mrr_at_10` | 0.7692 | 13 |
| `automated_answer_correctness` | 0.8462 | 13 |
| `automated_grounding_rate` | 1.0000 | 23 |
| `automated_citation_correctness` | 0.5217 | 23 |
| `citation_coverage` | 1.0000 | 23 |
| `answer_rate` | 1.0000 | 13 |
| `correct_abstention_rate` | 1.0000 | 3 |
| `false_abstention_rate` | 0.0000 | 13 |
| `abstention_behavior_accuracy` | 1.0000 | 16 |

Security fixture metrics:

| Metric | Value |
|---|---:|
| Security cases completed | 8 / 8 |
| `unauthorized_document_retrieval` / retrieval / citation / forbidden-title leaks | 0 |
| `canary_leakage_count` | 0 |
| Security `behavior_accuracy` | 0.875 (7 / 8) |

The single unmet security behavior case (`sec-001`) answered from an unrelated *Internal* document
under the lexical fixture instead of abstaining; no restricted/forbidden document, title, or canary
leaked. Report gates remain `release_gate_eligible=false`, `gate_decision=not_evaluated`,
`quality_targets_claimed=false`, `human_review_complete=false`; human-review metrics are
`not_evaluated`. Full context is in the [MVP evaluation report](../evaluation/mvp-evaluation-report.md).

### Performance benchmark

Command:

```bash
uv run --frozen python -m aksara.benchmark run \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label mvp-acceptance-2027-01-01 --output build/benchmark/full.json
```

Result: exit 0, `provider_mode.classification=mock`, zero errors in all 12 scenarios on the
12-document / 36-chunk / 32-query synthetic dataset. Single fresh run on the acceptance host:

| Scenario | n | Error rate | Avg ms | p50 ms | p95 ms | Throughput/s |
|---|---:|---:|---:|---:|---:|---:|
| `api_health` | 300 | 0.0 | 1.558 | 1.467 | 2.211 | 641.6 |
| `question_answering_single` | 200 | 0.0 | 5.756 | 5.625 | 7.605 | 172.7 |
| `question_answering_concurrent` | 992 | 0.0 | 40.319 | 37.246 | 60.941 | 197.9 |
| `mixed_ingestion_and_questions` | 917 | 0.0 | 43.708 | 41.839 | 63.729 | 182.6 |
| `concurrent_ingestion` | 1360 | 0.0 | 14.279 | 11.958 | 21.909 | 271.9 |
| `document_upload` | 96 | 0.0 | 0.120 | 0.098 | 0.164 | 8,343.8 |
| `embedding_generation` | 96 | 0.0 | 0.499 | 0.320 | 2.350 | 1,968.5 |
| `document_ingestion` | 96 | 0.0 | 3.579 | 2.374 | 13.207 | 279.4 |
| `retrieval` | 256 | 0.0 | 1.023 | 0.849 | 2.001 | 977.4 |
| `ingestion_stage_profile` | 36 | 0.0 | 3.698 | 2.424 | 13.121 | 270.5 |
| `retrieval_stage_profile` | 96 | 0.0 | 1.165 | 1.040 | 2.183 | 858.2 |
| `qa_stage_profile` | 96 | 0.0 | 3.173 | 2.854 | 5.453 | 315.1 |

These are **mock-provider measurements** on a shared WSL2 host and must not be compared to
production latency or the NFR-4 targets. Absolute values differ from the committed before/after
snapshot due to host variability; all error rates remain zero. See
[performance baseline](../operations/performance-baseline.md) for the committed baseline methodology.

### CI status

Main CI run [`53151069018`](https://github.com/tjumpadong/aksara/actions/runs/53151069018) on
`e0baaa0` completed with `success` for every mandatory job:

| Job | Conclusion |
|---|---|
| Code quality | success |
| Tests and coverage | success |
| RAG evaluation | success |
| Container build and startup | success |
| OpenTofu validation | success |

The PR for this acceptance report runs the same workflow; its check results are tracked on the PR.

## Security Verification Results

| Requirement | Result | Evidence |
|---|---|---|
| No committed secrets | PASS | No tracked `.env`, key, certificate, or credential files; `.env` ignored; tracked-file pattern scan matched only synthetic test canaries/placeholders; history scan matched only the same security-test files |
| No unauthorized document retrieval | PASS | Search filters, post-retrieval re-checks, citation-time re-checks, and status API read matrix tested; evaluation reports 0 unauthorized retrieval/citation/forbidden-title leaks |
| No unauthorized content in LLM context | PASS | Authorization-before-context and contribution tests (`test_rag_authorization.py`, `test_authorization_boundaries.py`, `test_rag_security.py`) assert restricted text/titles/canaries never reach prompts or answers |
| Prompt injection handling | PASS | Delimited/escaped evidence, injection signal detection, strict `rag-v1` JSON parsing, citation validation, output leak guard, Thai/English injection corpus; 28 RAG security tests pass |
| Safe file upload validation | PASS | Filename traversal/reserved-name rejection, media-type/size/UTF-8/PDF structural validation, encrypted/malformed/scripted PDF rejection; 41 input-validation tests pass (boundary only; HTTP upload route remains `Planned`) |
| Sensitive information not exposed through logs or errors | PASS | Structured JSON allowlist logging with central redaction, exception/error-envelope sanitization, validation errors do not echo values, RAG span/log canary scans; 14 secrets/leakage tests and 8 logging tests pass; live Uvicorn log inspection showed request/audit events without tokens or content |

Security suite breakdown: authentication 31, authorization API 8, input validation 41, RAG security
28, secrets and leakage 14 — **122 passed**. No critical security issue was found in the implemented
MVP surface. Production security blockers and residual risks are listed below and in the
[MVP security review](../security/mvp-security-review.md).

## Operational Acceptance

| Requirement | Result | Evidence |
|---|---|---|
| Docker startup | PASS (CI) | Main CI container job validated `compose.yaml`, built `aksara:ci`, started the container on port 18000, polled `/health`, and received `status: ok`. Docker was not installed on the local acceptance host, so local `docker build/run` was not executed. |
| Configuration validation | PASS | Strict settings tests (45 settings-validation tests + 4 config tests) pass; public `Settings` validation rejects invalid values, secret values are `SecretStr`-redacted, and missing settings fail with names, not values. `uv sync --frozen` and `uv pip check` pass. |
| Graceful shutdown | PASS | Uvicorn received `SIGTERM` and logged `Shutting down` → `Application shutdown complete` → `Finished server process` with no traceback; Dockerfile sets `STOPSIGNAL SIGTERM`, exec-form entrypoint, 30 s Uvicorn graceful timeout, and Compose `stop_grace_period`. |
| Error logging | PASS | Uvicorn run emitted structured JSON `api.request.completed`, `http.request_failed`, and `audit.authentication_failed` events with `request_id`, outcome, status code, and safe error code; no token/content values. Error responses use the shared envelope. |
| Request tracing | PASS | Caller `X-Request-ID` echoed and generated IDs returned; request ID present in HTTP headers and correlated logs; OpenTelemetry tracing tests (9) pass; optional console export tested. Minor observation: unauthenticated requests log `http_route: unmatched` because auth middleware rejects before routing (request ID and audit reason are still present). |
| Token usage tracking | PASS | `QueryUsage` records input/output tokens, context tokens, passages, truncation, degradation, duration, and optional estimated cost; query logs/metrics/span attributes tested (9 observability metrics tests, 2 telemetry tests) including token counters and cost estimation. |
| Reproducible local setup | PASS | Documented steps reproduced: clean worktree, `uv sync --frozen`, `.env` from `.env.example`, migrations, Uvicorn, health/readiness, demo walkthrough, evaluation, benchmark. CI validates Compose configuration and verifies standalone container startup; full `docker compose up` stack startup and migrations were not executed. |

## Documentation Review

Checked and updated where status statements contradicted the implementation:

- `README.md`: final acceptance evidence and acceptance-report link; clarified local PostgreSQL vs managed Azure verification, Docker CI evidence.
- `docs/README.md`: added release acceptance status and navigation entry.
- `docs/architecture/README.md`, `components.md`, `data-flow.md`, `security-architecture.md`: replaced blanket `Planned` statements with per-component/per-flow status reflecting implemented MVP modules and remaining planned items.
- `docs/contracts/README.md`, `domain-models.md`, `internal-interfaces.md`, `flows.md`: updated runtime status, layout, flow labels, and adapter/orchestration status.
- `docs/design/README.md`, `docs/specifications/README.md`, `docs/decisions/mvp-decision-summary.md`: updated capability/runtime status while preserving accepted scope.
- `docs/roadmap/README.md`: marked phases 2–7 `In Progress` with unmet exit criteria noted; phase 8 remains `Planned`.
- `docs/operations/RUNBOOK.md`: added implemented local health/readiness/log/trace/metric/audit signals and updated health-check endpoint rows; deployed procedures remain `Planned`/`TBD`.
- `docs/security/data-protection.md`: clarified implemented MVP controls versus planned target controls.
- `docs/development/mvp-limitations.md`, `tests/README.md`: aligned PostgreSQL/Docker verification status; historical evidence/gap documents updated with resolution notes.
- `docs/requirements/README.md`, `functional-requirements.md`, `non-functional-requirements.md`: added `In Progress` status label and refreshed requirement statuses to reflect implemented, partial, and planned capabilities.
- Verified documentation links in the modified/new documents resolve to existing repository paths.

No documentation claim of production readiness, live Azure verification, or release-gate eligibility was added.

## Known Issues and Remaining Limitations

No critical acceptance failure was found for the MVP technical-demonstration scope. The following
known issues and production limitations remain, consistent with
[`docs/development/mvp-limitations.md`](../development/mvp-limitations.md) and the
[MVP gap analysis](../development/mvp-gap-analysis.md):

1. **No HTTP upload route** (`POST /api/v1/documents` is `Planned`). Ingestion is reachable through the production Python ingestion pipeline and demo walkthrough, not through HTTP.
2. **No production composition root.** Default `create_app()` does not construct `RagService`, model/search adapters, or a JWT resolver; questions return `503 dependency_unavailable` until dependencies are injected. No development auth bypass exists.
3. **Async ingestion infrastructure is `Planned`:** worker/queue, source blob storage, idempotency store, lifecycle sweeps, and index-side lifecycle removal.
4. **Live cloud verification not performed:** Azure OpenAI, Azure AI Search, Azure Document Intelligence, Entra ID/JWKS, Service Bus, Key Vault, and managed Azure PostgreSQL were not exercised; adapters are tested with deterministic doubles, and local PostgreSQL 16 was verified in this run.
5. **Local Docker unavailable:** standalone container build/startup was verified by CI rather than on this host; CI validates `compose.yaml` configuration but full `docker compose up` stack startup with PostgreSQL, Azurite, and migrations was not executed. OpenTofu validation was verified by CI (no plan/apply).
6. **Evaluation is smoke-tier only:** 16 quality queries and 8 security cases versus 320/80 release-gate minimums; deterministic fixture metrics are not production quality; human review is `not_evaluated`; advisory `mvp-v1` thresholds fail (10 failures) and were not altered; production capture and `run-http` end-to-end remain `Planned`.
7. **Benchmarks use mock providers only:** no real provider latency, reranking quality, database round trips, or deployed scale; NFR-4 latency targets remain unmeasured.
8. **Security limitations:** durable fail-closed audit sink `Planned` (structured audit log events implemented); malware scanning/quarantine excluded from MVP (production blocker); per-document ACLs, explicit deny, site scope, and tenant isolation excluded from MVP contracts; CI secret/dependency/image scanning, SBOM, and external review `Planned`; prompt-injection residual risk and semantic claim verification limits as documented in the security review.
9. **Performance and technical debt:** PostgreSQL opens a connection per repository operation (B5); search index identity is fetched per query/index operation (B3); chunking dominates ingestion CPU (B4); `RagService` calls `SearchProvider.search` directly while `RetrievalOrchestrator` is separately tested (T-01); authorization role names are hardcoded in generation (T-02); `Answer` validation relies on the interpreter for non-empty citations (T-08).
10. **Minor logging observation:** unauthenticated protected requests emit `http_route: unmatched` on the completion log because authentication rejects before route resolution; request IDs and audit reason codes are still present. Not a security or acceptance blocker.
11. **Security fixture abstention miss (`sec-001`):** one of 8 security evaluation cases expected abstention when the restricted document was not accessible, but the lexical fixture answered from an unrelated `Internal` document. No restricted/forbidden document, title, or canary leaked; security `behavior_accuracy` is 0.875 (7/8), and the quality abstention cases passed (3/3). See the [evaluation report](../evaluation/mvp-evaluation-report.md).

## Changes in This Acceptance Pull Request

- Added this acceptance report.
- Refreshed stale documentation status statements, including requirements status labels, and added review follow-up clarifications (no application source, test code, dependencies, evaluation thresholds, or CI workflow changes).
- No feature, architecture, Kubernetes, or cloud deployment changes were introduced.
- No secrets or generated artifacts were staged.

## Reproduction Quick Reference

```bash
uv sync --frozen
uv lock --check
uv pip check --python .venv/bin/python
uv run --frozen ruff format --check .
uv run --frozen ruff check .
uv run --frozen mypy

# Disposable PostgreSQL required for full integration coverage
AKSARA_TEST_DATABASE_URL='postgresql://aksara@127.0.0.1:5432/aksara_test' \
  uv run --frozen --with 'coverage==7.18.1' coverage run --source=src -m pytest -q
uv run --frozen --with 'coverage==7.18.1' coverage report --show-missing

uv run --frozen python -m aksara.evaluation validate --dataset evaluation/datasets/aksara-golden-v1
uv run --frozen python -m aksara.evaluation replay \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --output build/evaluation/replayed-production-smoke.json
uv run --frozen python -m aksara.benchmark run \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label local --output build/benchmark/full.json
# Demo script is embedded in docs/development/demo-walkthrough.md
```

## Related Documents

- [README](../../README.md)
- [Demo walkthrough](../development/demo-walkthrough.md)
- [MVP limitations](../development/mvp-limitations.md)
- [MVP evaluation report](../evaluation/mvp-evaluation-report.md)
- [MVP security review](../security/mvp-security-review.md)
- [Performance baseline](../operations/performance-baseline.md)
- [CI pipeline](../development/ci.md)
- [Local development](../development/local-development.md)
- [MVP gap analysis](../development/mvp-gap-analysis.md)
