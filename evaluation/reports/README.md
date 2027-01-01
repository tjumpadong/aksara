# Evaluation Reports

This directory holds machine-readable evaluation report artifacts.

## `contract-fixture-smoke-v1.json`

**Scope:** `contract_fixture_smoke` — deterministic contract-level smoke output,
not a production quality measurement.

The committed report is produced by the offline evaluation runner
(`src/aksara/evaluation/`) using the v1 smoke dataset and the test-only
contract-fixture subject in `tests/evaluation/support.py`. That subject wires
the shared contracts through deterministic test doubles (`MockDocumentRepository`,
`MockDocumentParser`, `ReferenceTextChunker`, `MockEmbeddingProvider`,
`InMemoryLexicalSearchProvider`, and `EvidenceQuotingLLMProvider`) and never
calls a cloud service.

It exists to prove that the runner emits a complete, repeatable,
machine-readable report and to pin the report shape. It must not be read as
evidence that Aksara meets any quality target:

- `manifest.dataset.tier` is `smoke` and `gates.release_gate_eligible` is `false`.
- `gates.gate_decision` is `not_evaluated` and `gates.quality_targets_claimed` is
  `false`.
- Human-reviewed metrics are reported as `not_evaluated`.
- The toy lexical search fixture is not production retrieval and does not
  represent cross-lingual semantic quality.

The report contains the dataset provenance and checksum, run configuration,
methodology metric classification, overall/by-stratum/by-language quality
metrics, separately reported security metrics, per-query observations, failure
examples, and gate-status reasons.

`tests/evaluation/test_runner.py::test_committed_contract_fixture_smoke_report_matches_current_runner`
checks that this committed artifact matches the current runner output. If a
deliberate metrics or harness change alters the report, regenerate it with the
test support helper (`run_contract_smoke`) after reviewing the change and note
the update in the pull request.

## `production-fixture-smoke-v1.json`

**Scope:** `production_fixture_smoke` — deterministic smoke output from the
production RAG orchestration path, not a production quality measurement.

This report is produced by the same offline runner using the v1 smoke dataset
and `tests/evaluation/production_support.py`. The subject calls the production
`RagService` with deterministic search, embedding, LLM, and repository test
doubles (`InMemoryLexicalSearchProvider`, `MockEmbeddingProvider`,
`EvidenceQuotingLLMProvider`, and `MockDocumentRepository`) and never calls a
cloud service. It proves that the production RAG path can be scored into the
same machine-readable report shape and that retrieval candidates and claims are
captured for automated triage metrics.

Like the contract report, it is not release-gate eligible
(`manifest.dataset.tier` is `smoke`), reports human-reviewed metrics as
`not_evaluated`, and must not be read as evidence that Aksara meets any quality
target. The deterministic provider doubles do not represent production
retrieval quality.

`tests/evaluation/test_production_runner.py::test_committed_production_fixture_smoke_report_matches_current_runner`
checks that this artifact matches the current production-path runner output.
Regenerate it with `run_production_smoke` from
`tests/evaluation/production_support.py` after reviewing any deliberate change.

For production evaluation runs, use the HTTP subject against the implemented
question endpoint plus server-side evaluation capture; capture storage,
release-gate dataset/corpus execution, and human review remain `Planned`.

## Machine-Readable Comparison and Inspection Outputs

The `compare` command writes a `comparison-v1` JSON report containing
compatibility checks, overall/security/per-stratum/per-language metric deltas,
regression, unevaluated-threshold, and threshold findings, per-query
regressions, and an advisory gate decision. The `inspect` command writes a `retrieval-inspection-v1` JSON report
matching retrieved candidates to gold evidence for quality queries. Their
schemas, threshold configuration, fixture smoke values, and limitations are
documented in the [MVP evaluation report](../../docs/evaluation/mvp-evaluation-report.md).
