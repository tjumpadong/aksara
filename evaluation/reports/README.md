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

For production evaluation runs, use the HTTP subject against the implemented
question endpoint plus server-side evaluation capture; those runs require the
pinned release-gate dataset and human review and are `Planned`.
