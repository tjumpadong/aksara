# Evaluation Thresholds

This directory holds configurable quality and regression thresholds for the
offline evaluation comparison command.

Thresholds are configuration, not measured results or quality claims. Changing
a threshold does not change a measured metric; changes are reviewed like code
and must not be made merely to make a failing comparison pass.

## `mvp-v1.json`

Default `thresholds-v1` configuration aligned with the initial targets in
[`docs/evaluation/metrics.md`](../../docs/evaluation/metrics.md) and
[`docs/specifications/evaluation.md`](../../docs/specifications/evaluation.md).

## Schema

| Field | Meaning |
|---|---|
| `thresholds_version` | Schema version; currently `thresholds-v1` |
| `description` | Optional human-readable note |
| `default_max_regression` | Default allowed absolute degradation against the baseline when a metric does not set `max_regression`; non-negative |
| `metrics` | Mapping from report metric ID to threshold settings; unknown IDs are rejected |

Each metric entry supports:

| Field | Meaning |
|---|---|
| `direction` | `higher_is_better` (default) or `lower_is_better` |
| `minimum` | Absolute floor for higher-is-better metrics |
| `maximum` | Absolute ceiling for lower-is-better metrics |
| `max_regression` | Allowed absolute degradation against baseline; non-negative |
| `applies_to` | Scopes enforcing absolute bounds: `overall` (default), `stratum`, `language` |
| `description` | Optional note |

A metric entry must set at least one of `minimum`, `maximum`, or
`max_regression`. `higher_is_better` cannot set `maximum`; `lower_is_better`
cannot set `minimum`. Regression deltas are computed for every scope present in
both reports regardless of `applies_to`.

The supported metric IDs are the report summary fields: quality metrics
(`recall_at_5`, `mrr_at_10`, `automated_answer_correctness`,
`automated_grounding_rate`, `automated_citation_correctness`,
`citation_coverage`, `answer_rate`, `correct_abstention_rate`,
`false_abstention_rate`, `abstention_behavior_accuracy`) and security metrics
(`unauthorized_document_retrieval`, `unauthorized_retrieval_count`,
`unauthorized_citation_count`, `forbidden_title_leak_count`,
`canary_leakage_count`, `behavior_accuracy`).

## Usage

```bash
uv run python -m aksara.evaluation compare \
  --baseline evaluation/reports/production-fixture-smoke-v1.json \
  --current evaluation/reports/production-fixture-smoke-v1.json \
  --thresholds evaluation/thresholds/mvp-v1.json \
  --output /tmp/comparison.json
```

The comparison command exits `0` when the comparison gate passes and `1` when
configured thresholds fail, a regression is detected, or the reports are
incompatible/incomplete. The smoke-tier dataset is not release-gate eligible,
so comparison output is marked `gate.advisory=true` even when checks pass.

See [the MVP evaluation report](../../docs/evaluation/mvp-evaluation-report.md)
for comparison report fields and limitations.
