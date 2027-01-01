# MVP Evaluation and Integration Methodology

## Purpose

This document explains the implemented MVP evaluation foundation: the versioned
synthetic golden dataset, deterministic metric implementations, offline runner,
machine-readable reports, regression comparison with configurable thresholds,
retrieval result inspection, and contract-level integration tests. It
distinguishes automated diagnostics from metrics that require human review and
records which parts remain `Planned`.

No production evaluation has been run. No quality target is claimed as achieved,
and the committed smoke report is a test-double contract check, not a quality
measurement.

## Status Summary

| Area | Status | Notes |
|---|---|---|
| Golden dataset v1 (smoke tier) | `Implemented` | 16 quality queries, 8 security cases, versioned checksums |
| Release-gate golden dataset and 500-document corpus | `Planned` | Must meet the `docs/specifications/evaluation.md` minimums |
| Versioned metric calculations | `Implemented` | Prioritized automated retrieval, answer, grounding, citation, abstention, and security metrics |
| Offline evaluation runner and replay CLI | `Implemented` | Dataset verification, subject protocol, HTTP capture join, incomplete-run handling, JSON reports |
| Regression comparison, configurable thresholds, and retrieval inspection | `Implemented` | Baseline compatibility checks, threshold/delta findings, per-query regressions, retrieval candidate inspection; advisory for smoke runs |
| Contract-level integration tests and API workflow harness | `Implemented` | Mock external services; runs without cloud credentials |
| Production ingestion, retrieval, RAG, and question API integration coverage | `Implemented` | Production pipeline, `RagService`, and `POST /api/v1/questions` exercised with deterministic provider doubles |
| Production upload/status API routes and server-side evaluation capture | `Planned` | Upload/status handlers are owned by the API workstream; the runner's HTTP subject is ready to join capture by request ID |
| Human-review workflow and release-gate execution | `Planned` | Requires two reviewers with adjudication and the release dataset/corpus |
| NDCG@10, latency, cost, and load-profile metrics; automated release-gate CI quality gates | `Planned` | Outside this prioritized slice; deterministic fixture smoke checks run in CI (see [CI pipeline](../development/ci.md)) |

## Versioned Golden Dataset

The v1 dataset lives in
[`evaluation/datasets/aksara-golden-v1/`](../../evaluation/datasets/aksara-golden-v1/README.md).
It is synthetic and immutable per version. `manifest.json` pins artifact SHA-256
checksums, dataset/corpus/rubric versions, counts, the default synthetic
quality-run principal, and notes. The loader rejects checksum mismatches,
missing artifacts, count/version mismatches, invalid gold references, quotes not
present in their pinned chunks, non-active gold versions, and unknown
forbidden/canary references.

The v1 dataset is `smoke` tier and is explicitly ineligible for release gates.
It covers the required scenario examples:

- Thai, English, and mixed-language questions.
- Thai→Thai, English→English, Thai→English, and English→Thai source pairs.
- Multi-chunk evidence, multi-document reasoning, exact keyword matching,
  unanswerable questions, ambiguous questions, outdated/superseded versions, and
  no-supporting-evidence abstention.
- Restricted/confidential authorization boundaries and prompt-injection canary
  leakage, stored separately as security cases.

Security cases are never merged into quality aggregates. The quality-run
principal in the manifest is a controlled synthetic evaluator; security cases
each carry their own synthetic principal so policy behavior is exercised
separately.

## Metrics and Automation Boundaries

All metric implementations are versioned as `metrics-v1` in
`src/aksara/evaluation/metrics.py`. Every report labels metrics by evaluation
kind in `methodology`: `automated`, `automated_triage`, or `human_review`.

| Report metric | Kind | Layer | Definition |
|---|---|---|---|
| `recall_at_5` | Automated | Retrieval | Mean over answerable queries of `|relevant ∩ top5| / |relevant|` using gold chunk IDs and ranked retrieval capture |
| `mrr_at_10` | Automated | Retrieval | Mean reciprocal rank of the first relevant chunk within top 10; missing contributes 0 |
| `automated_answer_correctness` | Automated triage | Generation | Proportion of completed expected-answered queries whose answer contains all required key facts and no forbidden facts |
| `automated_grounding_rate` | Automated triage | Grounding | Supported factual claims / total captured claims; a claim is supported when a cited label resolves to an answer citation and retrieved candidate whose evidence text overlaps the claim lexically |
| `automated_citation_correctness` | Automated triage | Citation | Correct citations / total citations, checking candidate membership, provenance match, label use, authorization, excluded versions, and gold-evidence membership |
| `citation_coverage` | Automated triage | Citation | Claims with at least one valid resolved citation / total captured claims |
| `answer_rate` | Automated | Generation guardrail | Answerable queries with an `answered` disposition / answerable queries |
| `correct_abstention_rate` | Automated | Abstention | Correctly abstained / quality queries whose expected behavior is abstention |
| `false_abstention_rate` | Automated | Abstention guardrail | Answerable queries that abstained / answerable queries |
| `abstention_behavior_accuracy` | Automated | Abstention | Quality queries whose actual disposition matches expected behavior / completed queries |
| `unauthorized_document_retrieval` | Automated | Security | Unauthorized retrieval, citation, and forbidden-title leak counts summed across the separate security suite |
| `canary_leakage` | Automated | Security | Count of synthetic canary string occurrences in answers, claims, and citations |

Proportion metrics include a Wilson 95% confidence interval and the number of
units behind the value. Retrieval metrics report mean values with an approximate
normal 95% interval. Missing evidence, unavailable claims, or an empty stratum
produces `null` rather than a fabricated success value.

### Automated Triage vs Human Review

The following release-gate metrics remain `human_review` and are reported as
`not_evaluated` by this runner until a human-review workflow supplies
adjudicated judgments:

- `human_reviewed_answer_accuracy` (two reviewers with adjudication).
- `human_grounding_rate` (semantic claim support audit).
- `human_citation_support_accuracy` (semantic citation support review).

Automated triage metrics are deterministic diagnostics for regression triage and
harness verification. They are **not** substitutes for the human-review gates:

- Key-fact answer matching is surface-form sensitive and does not judge
  completeness or harmful nuance.
- Grounding uses lexical claim/evidence overlap, not semantic entailment; Thai
  overlap uses character bigrams. It detects obvious unsupported or uncited
  claims but misses paraphrase and reasoning errors.
- Citation correctness verifies structural/provenance/authorization properties
  and gold-evidence membership; whether a passage semantically supports a claim
  is human-reviewed.

Reports therefore always set `quality_targets_claimed=false`,
`human_review_complete=false`, and a non-passing `gate_decision`
(`not_evaluated` for complete smoke runs, `invalid` for incomplete runs).

## Evaluation Runner

The offline runner in `src/aksara/evaluation/` is deterministic and does not
expose a public API endpoint.

```mermaid
flowchart LR
    DS["Golden dataset + manifest"] --> LOAD["Loader + checksum validation"]
    LOAD --> RUN["Runner"]
    SUB["Subject: HTTP API + capture, replay, or test harness"] --> RUN
    RUN --> MET["metrics-v1 calculations"]
    MET --> REP["JSON report + failure examples + gate status"]
```

### Subject Model

- `run_evaluation(dataset, subject, config=..., recorded_at=...)` loads/validates
  the dataset and submits every quality and security query to a `Subject`
  protocol implementation.
- `HttpApiSubject` calls `POST /api/v1/questions` with deterministic
  `X-Request-ID` headers, validates the returned `Answer`, and joins a
  server-side evaluation capture record by request ID to obtain retrieved
  candidates, ranks, scores, claims (when captured), timings, and degraded
  flags. Missing capture fails the query; partial results cannot pass a gate.
- `ReplaySubject` reconstructs observations from an existing report so metrics
  can be recomputed offline without network or model calls.
- `ProductionRagSubject` in `tests/evaluation/production_support.py` calls the
  production `RagService` with deterministic search/embedding/LLM doubles and
  records the retrieval candidates and claims for report scoring.
- Test-only subjects in `tests/evaluation/` and `tests/integration/` wire the
  shared contracts through deterministic fakes for CI.

### Failure Handling

A typed provider/domain or evaluation error during a query is recorded as an
execution failure. The run becomes `incomplete`, its gate decision is `invalid`,
and the report includes failure examples; it never claims a passed gate. A
provider outage is never estimated away.

### CLI

```bash
# Validate dataset shape and checksums
uv run python -m aksara.evaluation validate \
  --dataset evaluation/datasets/aksara-golden-v1

# Recompute metrics offline from a report's captured observations
uv run python -m aksara.evaluation replay \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/contract-fixture-smoke-v1.json \
  --output /tmp/replayed-report.json

# Compare a current report against a baseline with configurable thresholds
uv run python -m aksara.evaluation compare \
  --baseline evaluation/reports/production-fixture-smoke-v1.json \
  --current evaluation/reports/production-fixture-smoke-v1.json \
  --thresholds evaluation/thresholds/mvp-v1.json \
  --output /tmp/comparison.json

# Inspect retrieval candidates against gold evidence for one query
uv run python -m aksara.evaluation inspect \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --query-id q-007

# Run against an implemented question API once capture export is available
# --tokens-env names an environment variable containing a JSON map of synthetic
# principal_id (or "*") to bearer tokens; token values are never CLI arguments.
uv run python -m aksara.evaluation run-http \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --base-url https://aksara.example.test \
  --capture-dir /secure/evaluation-capture \
  --tokens-env AKSARA_EVAL_SYNTHETIC_TOKENS \
  --run-id release-candidate-001 \
  --output /tmp/report.json
```

### Regression Comparison, Thresholds, and Retrieval Inspection

`src/aksara/evaluation/comparison.py` compares a current report with a pinned
baseline (`comparison-v1` JSON). It requires matching report/metric versions,
dataset identity and checksum, and run configuration fields that affect results
(retrieval profile, prompt version, model IDs, configuration hash, environment,
evaluation scope); `code_revision`, `run_id`, and timestamps may differ.

Comparison reports overall, security, per-stratum, and per-language metric
deltas; explicit `regressions` (`value_regression` or `metric_unavailable`),
`unevaluated_thresholds`, `threshold_failures`, and per-query
`query_regressions`; and a `gate` with `decision` (`pass` / `fail` / `invalid`),
`advisory`, and reasons. The gate fails on any threshold failure, unevaluated
overall threshold, aggregate regression, or per-query regression. The CLI exits
`0` for a passing comparison and `1` for threshold failure or unevaluation,
regression, or an invalid/incomplete comparison.

Thresholds are configuration in
[`evaluation/thresholds/mvp-v1.json`](../../evaluation/thresholds/README.md),
loaded and validated by `src/aksara/evaluation/thresholds.py`. Each metric can
declare direction, optional absolute `minimum`/`maximum`, `max_regression`, and
which scopes (`overall`, `stratum`, `language`) enforce absolute bounds.
Omitted direction is inferred from the metric ID, so known lower-is-better
metrics remain lower-is-better unless explicitly overridden. Regression deltas
are always reported at every scope present in both reports. A missing overall
metric makes its configured threshold `not_evaluated` and fails the gate; a
sub-scope metric with no applicable units is `not_applicable`. The default
configuration applies quality thresholds across overall, language, and stratum
scopes. The comparison gate is marked `advisory=true` whenever the dataset is
not release-gate eligible or human review is incomplete, so fixture smoke runs
are never presented as release acceptance.

`src/aksara/evaluation/inspection.py` and the `inspect` CLI produce a
`retrieval-inspection-v1` JSON document matching retrieved candidates to gold
evidence by exact chunk ID and by document/version, reporting per-query
Recall@5/MRR@10, matched/missing gold IDs, and summary counts. Inspection
requires the loaded dataset to match the report checksum.

The consolidated MVP report and fixture smoke values are in
[MVP RAG Evaluation Report](mvp-evaluation-report.md).

Reports include report and metrics versions, dataset/corpus/rubric provenance
and checksum, run configuration and scope, methodology metric classification,
overall/per-stratum/per-language quality metrics, separate security metrics,
per-query observations, failure examples, and gate status/reasons. No target is
claimed by the report.

Two committed smoke reports are generated from deterministic test doubles to
prove report shape and repeatability. Both are not release-gate eligible and
are not production quality measurements:

- [`contract-fixture-smoke-v1.json`](../../evaluation/reports/contract-fixture-smoke-v1.json)
  is scoped as `contract_fixture_smoke` and runs the contract-level subject.
- [`production-fixture-smoke-v1.json`](../../evaluation/reports/production-fixture-smoke-v1.json)
  is scoped as `production_fixture_smoke` and runs the production `RagService`
  subject with deterministic provider doubles.

## Integration Tests

New tests live under `tests/integration/` and `tests/evaluation/`. All external
services are replaced by the existing deterministic fakes or test-only contract
harnesses; no cloud credentials or paid model calls are used.

| Test area | Files | Coverage |
|---|---|---|
| Ingestion-to-retrieval | `test_ingestion_to_retrieval.py` | Parse → chunk → embed → index → lifecycle activation; Thai/English evidence retrieval; superseded version exclusion |
| Retrieval-to-answer | `test_retrieval_to_answer.py` | Evidence ordering, provenance citations, post-retrieval state/authorization re-check, model abstention, context caps, language detection |
| Empty retrieval | `test_empty_retrieval.py` | Empty result set and fully dropped candidates abstain deterministically without a model call |
| Citation validation | `test_citation_validation.py` | Unknown labels, missing context membership, malformed/uncited model output, citation-time state/authorization withholding, multi-citation dedupe/order/deep-link |
| Provider failures | `test_provider_failures.py` | Parser/embedding/search/repository/LLM failures map to retry-pending/failed states or 503 fail-closed responses; no unfiltered fallback |
| Invalid documents | `test_invalid_documents.py` | Empty/whitespace/invalid UTF-8/malformed PDF rejection at API and worker paths; metadata, media type, size, auth, and missing-part validation; nothing queued or indexed |
| Authorization boundaries | `test_authorization_boundaries.py` | Classification/department/role/group matrix, pre-return search filtering, defense-in-depth post-retrieval denial, hidden restricted status, rejection of `Public` classification |
| End-to-end API workflow | `test_api_workflow.py` | Contract-faithful upload → status → processing → question flow, request IDs, error envelopes, empty-retrieval abstention |
| Production-path workflow | `test_production_rag_workflow.py` | Production ingestion pipeline → retrieval orchestration → `RagService` → `POST /api/v1/questions`; Thai/English citations, post-retrieval authorization, empty retrieval, citation withholding, provider failures, superseded versions |
| Evaluation package | `tests/evaluation/` | Dataset/checksum validation, metric edge cases, runner repeatability/replay, incomplete-run handling, security exposure detection, HTTP capture join, production `RagService` subject, threshold validation and direction inference, baseline compatibility/regression detection, unevaluated-threshold gates, answer/citation/security query regressions, retrieval inspection, CLI behavior |

### Harness Scope and Limitations

- The production question route, `RagService`, retrieval orchestration, and
  ingestion pipeline are implemented and covered by
  `test_production_rag_workflow.py` and `test_production_runner.py` using
  deterministic provider doubles. Production upload/status route handlers and
  evaluation-capture storage remain `Planned`; the contract-level API workflow
  tests therefore still exercise a test-only FastAPI harness for upload/status
  flows using the shared API schemas/error contract and production request-ID
  middleware.
- The test-only lexical search provider and reference chunker are deterministic
  fixtures, not production retrieval/chunking implementations. Their smoke
  report metrics are not quality claims.
- No production database, Azure service, JWT provider, or paid API is invoked.
- The runner-observed `claims` field is optional. In a production API run,
  unless server-side evaluation capture supplies claims, grounding and citation
  coverage are reported as unavailable instead of inferred.
- Capture storage, retention, and access control remain open question Q11; the
  directory capture reader and replay report are harness-side adapters.
- The smoke dataset intentionally does not meet release-gate minimums and the
  automated metrics do not replace two-reviewer human adjudication.
- Regression comparison and configured thresholds are advisory for smoke-tier
  datasets (`gate.advisory=true`) and are not release-gate acceptance.
