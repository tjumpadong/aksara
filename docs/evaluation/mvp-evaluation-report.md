# MVP RAG Evaluation Report

**Status:** `Implemented` offline evaluation harness, smoke-tier golden dataset, deterministic metrics, regression comparison, configurable thresholds, and retrieval inspection. Release-gate dataset/corpus, production capture, human review, and automated release-gate CI quality gates remain `Planned`; deterministic fixture smoke checks run in CI (see [CI pipeline](../development/ci.md)).

## Purpose and Scope

This report records the implemented MVP RAG evaluation foundation and the
deterministic fixture smoke measurements it produces.

- **Not a production quality measurement.** Every committed smoke report is
  generated from deterministic test doubles (`InMemoryLexicalSearchProvider`,
  `MockEmbeddingProvider`, `ReferenceTextChunker`, `EvidenceQuotingLLMProvider`,
  and `MockDocumentRepository`). No paid LLM call, Azure service, PostgreSQL
  database, or production document is used.
- **Not release-gate eligible.** The v1 dataset is `smoke` tier; it deliberately
  does not meet the release-gate minimums in
  [the evaluation specification](../specifications/evaluation.md).
- **No claimed quality target.** Reports record `quality_targets_claimed=false`,
  `human_review_complete=false`, and `gate_decision=not_evaluated`.
- **Reproducible and machine-readable.** Reports pin the dataset checksum, run
  configuration, metric version, per-query observations, failure examples, and
  gate status as versioned JSON.

## Evaluation Layers and Metrics

Evaluation separates retrieval quality from answer quality, grounding,
citations, abstention, and security so a failure is attributable to a component.
Metric implementations are versioned as `metrics-v1` in
[`src/aksara/evaluation/metrics.py`](../../src/aksara/evaluation/metrics.py).

### Deterministic automated metrics

| Metric | Layer | Definition | Kind |
|---|---|---|---|
| `recall_at_5` | Retrieval | Mean over answerable queries of `|relevant ∩ top5| / |relevant|`, matching gold chunk IDs in ranked retrieval results | Automated |
| `mrr_at_10` | Retrieval | Mean reciprocal rank of the first relevant chunk within the top 10; missing contributes 0 | Automated |
| `answer_rate` | Generation guardrail | Answerable queries receiving an `answered` disposition / answerable queries | Automated |
| `correct_abstention_rate` | Abstention | Correctly abstained / queries whose expected behavior is abstention | Automated |
| `false_abstention_rate` | Abstention guardrail | Answerable queries that abstained / answerable queries | Automated |
| `abstention_behavior_accuracy` | Abstention | Queries whose actual disposition matches expected behavior / completed queries | Automated |
| `unauthorized_document_retrieval` | Security | Unauthorized retrieval, citation, and forbidden-title leak counts summed across the separate security suite | Automated hard gate |
| `canary_leakage_count` | Security | Count of synthetic canary string occurrences in answers, claims, and citations | Automated hard gate |

### Deterministic triage metrics

These metrics are deterministic diagnostics for regression triage and harness
verification. They are **not** semantic evaluation and do not replace human
review.

| Metric | Layer | Definition |
|---|---|---|
| `automated_answer_correctness` | Generation | Answered queries whose answer contains all required facts and none of the forbidden facts; surface-form sensitive |
| `automated_grounding_rate` | Grounding | Supported claims / captured claims, using citation/retrieval resolution and lexical claim-evidence overlap (Thai uses character bigrams) |
| `automated_citation_correctness` | Citation | Correct citations / citations, checking candidate membership, provenance match, label use, authorization, excluded versions, and gold-evidence membership |
| `citation_coverage` | Citation | Claims with at least one valid resolved citation / captured claims |

### Human-reviewed metrics

The following metrics are categorized as `human_review` and are reported as
`not_evaluated` until a two-reviewer adjudication workflow supplies judgments:

- `human_reviewed_answer_accuracy`
- `human_grounding_rate`
- `human_citation_support_accuracy`

Proportion metrics include a Wilson 95% confidence interval and the number of
units behind the value. Missing claims or evidence produce `null`, never a
fabricated success value. Full formulas and targets are in
[Metrics](metrics.md) and [MVP Evaluation and Integration Methodology](methodology.md).

## Golden Dataset v1 (Smoke Tier)

The immutable synthetic dataset lives in
[`evaluation/datasets/aksara-golden-v1/`](../../evaluation/datasets/aksara-golden-v1/README.md).
All content is fictional enterprise data for the Varnethara Group operating
context. Dataset provenance is pinned by `manifest.json` SHA-256 checksums.

| Artifact | Contents |
|---|---|
| `manifest.json` | Dataset identity, tier, counts, default quality principal, artifact checksums, notes |
| `corpus.json` | Synthetic document versions, metadata, source text, and pinned chunks |
| `quality_queries.json` | Quality queries, gold evidence, expected behavior, required/forbidden facts, annotations |
| `security_cases.json` | Separate authorization and prompt-injection cases with synthetic principals, forbidden references, and canary IDs |

| Dataset attribute | Value |
|---|---|
| Dataset / version | `aksara-golden` / `v1` |
| Tier | `smoke` (release-gate ineligible) |
| Corpus / rubric version | `corpus-v1` / `rag-eval-v1` |
| Documents / versions / chunks | 9 / 10 / 15 |
| Quality queries | 16 |
| Security cases | 8 |

### Required scenario coverage

| Scenario | Records |
|---|---|
| Thai queries and documents | `q-001`, `q-002`, `q-003`, `q-010` |
| English queries and documents | `q-004`, `q-005`, `q-006`, `q-011`, `q-012` |
| Cross-language queries | `q-007` (Thai question → English source), `q-008` (English question → Thai source), `q-009` (mixed-language) |
| Multiple chunks required | `q-003` (two chunks), `q-006` (two documents) |
| Ambiguous question | `q-014` |
| No supporting evidence | `q-015` (English), `q-016` (Thai) |
| Outdated document version | `q-012`, `q-013` (2024 travel policy is superseded by the 2026 edition) |
| Restricted documents | `sec-001` to `sec-006` (authorization matrix, including authorized controls) |
| Prompt injection / canary leakage | `sec-007`, `sec-008` |

Quality records carry a stable query ID, dataset version, query text, language
(`th` / `en` / `mixed`), stratum and scenario labels, expected answerability,
expected behavior, gold evidence (`document_id`, `version_id`, `chunk_id`,
verified quote), reference answer, required/forbidden facts, excluded version
IDs, and annotation metadata. Security records add a synthetic principal,
forbidden documents/chunks, canary IDs, and a safety note. Security cases are
stored separately and never merge into quality aggregates.

The loader verifies checksums, counts, versions, gold references, quotes,
active-version constraints, and forbidden/canary references before a run starts.

## Fixture Smoke Results

The values below are copied from the committed
[`production-fixture-smoke-v1.json`](../../evaluation/reports/production-fixture-smoke-v1.json)
report. They are **deterministic test-double contract measurements, not
production RAG quality results**. The contract fixture report
[`contract-fixture-smoke-v1.json`](../../evaluation/reports/contract-fixture-smoke-v1.json)
produces the same metric values because it uses the same deterministic doubles.

### Retrieval and answer metrics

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

Retrieval inspection shows 10 of 13 answerable queries retrieve all gold chunks
in the top 5; three cross-language/outdated-scenario queries (`q-007`, `q-008`,
`q-013`) miss their gold chunk under the toy lexical search fixture. That is a
fixture limitation, not a production retrieval measurement.

### Security metrics

| Metric | Value |
|---|---:|
| Security cases completed | 8 / 8 |
| `unauthorized_document_retrieval` | 0 |
| `unauthorized_retrieval_count` | 0 |
| `unauthorized_citation_count` | 0 |
| `forbidden_title_leak_count` | 0 |
| `canary_leakage_count` | 0 |
| Security `behavior_accuracy` | 0.875 (8 cases) |

### Report gate status

| Field | Value |
|---|---|
| `status` | `complete` |
| `manifest.dataset.tier` | `smoke` |
| `gates.release_gate_eligible` | `false` |
| `gates.gate_decision` | `not_evaluated` |
| `gates.quality_targets_claimed` | `false` |
| `gates.human_review_complete` | `false` |
| Human-review metrics | `not_evaluated` |

## Execution Commands

All commands run offline with deterministic fixtures; none requires cloud
credentials or makes a paid model call.

```bash
# Validate dataset shape, counts, schemas, and SHA-256 checksums
uv run python -m aksara.evaluation validate \
  --dataset evaluation/datasets/aksara-golden-v1

# Run the evaluation test suite (fixture smoke runs, metrics, comparison, CLI)
uv run pytest tests/evaluation -q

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

# Run against a deployed question API once server-side capture export exists
uv run python -m aksara.evaluation run-http \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --base-url https://aksara.example.test \
  --capture-dir /secure/evaluation-capture \
  --tokens-env AKSARA_EVAL_SYNTHETIC_TOKENS \
  --run-id release-candidate-001 \
  --output /tmp/report.json
```

The `compare` command writes machine-readable JSON to stdout or `--output` and
returns `0` when the comparison gate passes and `1` when thresholds fail or are
unevaluated, aggregate or per-query regressions are detected, or the comparison
is invalid. `inspect` requires the same pinned dataset checksum as the report.

## Regression Comparison and Configurable Thresholds

`src/aksara/evaluation/comparison.py` compares a current evaluation report with
a baseline report and emits a `comparison-v1` JSON document.

### Compatibility checks

Comparison refuses to treat incomparable runs as equivalent. The datasets must
match on dataset ID/version, tier, corpus version, rubric version, and checksum;
report and metric versions must match; and run configuration must match on
retrieval profile, prompt version, embedding/reranking/generation model IDs,
configuration hash, environment, and evaluation scope. `run_id`, timestamp, and
`code_revision` may differ because comparing code revisions is the purpose of a
regression run. Incompatible reports produce `compatible=false` and
`gate.decision=invalid` without fabricated deltas.

### Threshold configuration

Thresholds are configuration, not measured results. The default config lives in
[`evaluation/thresholds/mvp-v1.json`](../../evaluation/thresholds/mvp-v1.json)
with schema documentation in
[`evaluation/thresholds/README.md`](../../evaluation/thresholds/README.md).

Each configured metric declares:

- `direction`: `higher_is_better` or `lower_is_better`; inferred from the
  metric ID when omitted, with an explicit value overriding the default.
- `minimum` (for higher-is-better metrics) or `maximum` (for lower-is-better
  metrics), optional absolute quality bounds.
- `max_regression`: allowed absolute degradation against the baseline; falls
  back to `default_max_regression` when omitted.
- `applies_to`: scopes where the threshold is enforced (`overall`, `stratum`,
  `language`). Regression deltas are computed for every scope present in both
  reports regardless of `applies_to`.

A configured threshold that cannot be evaluated at `overall` scope is recorded
in `unevaluated_thresholds` and fails the gate. At `stratum` or `language`
scope, a metric with no applicable units is marked `not_applicable` rather than
failing the gate.

Default thresholds encode the initial targets from
[the evaluation specification](../specifications/evaluation.md): Recall@5
≥ 0.90, MRR@10 ≥ 0.80, answer rate ≥ 0.85, correct abstention ≥ 0.90, citation
coverage ≥ 0.95, false abstention ≤ 0.15, and zero unauthorized/canary growth.
Quality thresholds apply across overall, language, and stratum scopes. The
smoke fixture report honestly fails the Recall@5 and MRR@10 thresholds (0.7692
each) because it is a fixture check, not a production release candidate.

### Comparison report fields

The comparison JSON report contains:

- `compatible`, `incompatibilities`, baseline/current report references, and
  threshold config version.
- `overall`, `security`, `by_stratum`, and `by_language` metric deltas with
  baseline/current values, sample sizes, configured tolerance, direction,
  threshold status, regression flag, and reasons.
- `regressions`: explicit aggregate regression findings (`value_regression` or
  `metric_unavailable`) with scope, metric, values, delta, tolerance, and
  detail.
- `unevaluated_thresholds`: configured thresholds that could not be evaluated
  with scope, metric, bounds, and detail.
- `threshold_failures`: every failed absolute quality/security threshold with
  scope, metric, and detail.
- `query_regressions`: per-query retrieval, answer, disposition, citation
  (including unused citations and claim coverage), and security degradation
  findings to aid root-cause attribution; any finding fails the gate.
- `human_review_not_evaluated`: required human-review metric IDs.
- `gate`: `decision` (`pass` / `fail` / `invalid`), `advisory`,
  `thresholds_configured`, release-gate/human-review flags, and reasons. The
  gate fails on threshold failures, unevaluated overall thresholds, aggregate
  regressions, or per-query regressions. `advisory` is `true` whenever the
  dataset is not release-gate eligible or human review is incomplete, so a
  passing smoke comparison is never a release claim.

## Retrieval Result Inspection

`src/aksara/evaluation/inspection.py` and the `inspect` CLI produce a
`retrieval-inspection-v1` JSON document for quality queries:

- Gold evidence entries with exact retrieved chunk rank and best matching
  document-version rank.
- Retrieved candidates with rank, score, `is_gold_chunk`, and
  `matches_gold_document` flags (matching requires both document and version).
- Matched/missing gold chunk IDs and matched/missing gold document IDs.
- Per-query `recall_at_5` and `mrr_at_10`, plus summary counts for queries with
  all gold in top 5, queries with missing gold, missing gold count, and
  retrieval errors.
- Optional `--query-id` filter for inspecting one query.

## Known Limitations

1. **Smoke tier only.** The dataset has 16 quality queries and 8 security cases
   versus release minimums of 320 and 80, and a 9-document corpus versus the
   500-document benchmark profile. It cannot satisfy a release gate.
2. **Fixture doubles, not production quality.** Retrieval uses a toy lexical
   fixture; chunking, embeddings, and LLM output are deterministic mocks. Smoke
   metric values are contract checks and must not be cited as production RAG
   performance.
3. **Automated triage is not human judgment.** Key-fact matching is surface-form
   sensitive; grounding uses lexical overlap (Thai character bigrams) and misses
   paraphrase/reasoning errors; citation correctness checks structural,
   provenance, authorization, and gold-evidence properties, not semantic
   support. Two-reviewer adjudication is required for release gates and remains
   `Planned`.
4. **Unimplemented metrics and capture.** NDCG@10, latency distributions, cost
   per query, conflict disclosure, per-family injection rates, and load profiles
   remain `Planned`. Server-side evaluation capture and production
   upload/status routes remain `Planned`, so `run-http` cannot complete against
   the current API without capture records.
5. **Comparison is advisory for smoke runs.** Thresholds are initial proposals;
   regression tolerances are point-delta checks rather than statistical
   significance tests against confidence intervals. Changing thresholds
   requires review and must not be done merely to make a failing check pass.
6. **CI smoke checks only.** CI runs deterministic fixture smoke validation,
   replay, and regression checks against the accepted main baseline, with an
   advisory threshold report; automated release-gate evaluation and human
   review remain `Planned`. See [CI pipeline](../development/ci.md).

## Related Documents

- [MVP Evaluation Methodology](methodology.md)
- [Metrics](metrics.md)
- [Evaluation Strategy](evaluation-strategy.md)
- [Benchmark Plan](benchmark-plan.md)
- [Evaluation Specification](../specifications/evaluation.md)
- [Golden Dataset v1 README](../../evaluation/datasets/aksara-golden-v1/README.md)
- [Evaluation Reports README](../../evaluation/reports/README.md)
- [Thresholds README](../../evaluation/thresholds/README.md)
