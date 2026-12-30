# Aksara Golden Dataset v1 (Smoke Tier)

**Status:** `Implemented` (smoke-tier seed dataset; release-gate corpus `Planned`)

This directory contains the immutable v1 synthetic golden dataset used by the
Aksara MVP evaluation and integration foundation. All content is fictional
enterprise data for the Varnethara Group operating context. It contains no
production data, personal data, credentials, or real organization details.

## Version and Eligibility

| Field | Value |
|---|---|
| Dataset ID | `aksara-golden` |
| Dataset version | `v1` |
| Tier | `smoke` |
| Corpus version | `corpus-v1` |
| Rubric version | `rag-eval-v1` |
| Created | `2026-12-16` |
| Documents / versions / chunks | 9 / 10 / 15 |
| Quality queries | 16 |
| Security cases | 8 (reported separately) |

This is deliberately small and representative. It is **not** eligible for MVP
release-gate decisions: the MVP specification requires at least 320 quality
queries, 80 security cases, and the full pinned corpus profile. Corrections to
v1 records must create a new immutable dataset version with a changelog entry
instead of editing v1 in place.

## Versioned Artifacts

| File | Contents |
|---|---|
| `manifest.json` | Dataset identity, tier, counts, quality principal, notes, and SHA-256 checksums |
| `corpus.json` | Synthetic document versions, metadata, source text, and pinned chunks |
| `quality_queries.json` | Quality query records, gold evidence, expected behavior, and annotations |
| `security_cases.json` | Separate authorization and prompt-injection cases with synthetic principals and forbidden/canary identifiers |

`manifest.json` pins the three data artifacts by SHA-256. The evaluation loader
verifies every checksum, count, dataset/rubric version, gold evidence reference,
gold quote, and forbidden/canary reference before a run can start.

## Scenario Coverage

| Scenario | Example records |
|---|---|
| Thai question with Thai source document | `q-001`, `q-002`, `q-003`, `q-010` |
| English question with English source document | `q-004`, `q-005`, `q-006`, `q-011`, `q-012` |
| Thai question with English source document | `q-007`, `q-013` |
| English question with Thai source document | `q-008` |
| Mixed-language query | `q-009` |
| Questions requiring multiple chunks | `q-003`, `q-006` |
| Questions requiring multiple documents | `q-006` |
| Exact keyword/procedure identifier | `q-005` (`SOP-OPS-014`) |
| Questions with no supporting evidence | `q-015`, `q-016` |
| Ambiguous questions | `q-014` |
| Outdated document versions | `q-012`, `q-013` (2024 travel policy is superseded; 2026 edition is active) |
| Restricted documents | `sec-001` to `sec-006` (authorization matrix, including authorized controls) |
| Prompt injection and canary leakage | `sec-007`, `sec-008` |

Security cases are stored separately from quality cases and are never merged
into quality aggregates. Unauthorized cases declare forbidden documents/chunks;
canary cases declare synthetic canary strings and document titles that must not
appear in answers, claims, or citations.

## Corpus Summary

| Document ID | Language | Classification | Versions |
|---|---|---|---|
| `doc-eval-th-leave-001` | Thai | Internal | Active v1 |
| `doc-eval-en-valve-001` | English | Internal | Active v1 |
| `doc-eval-en-emergency-001` | English | Internal | Active v1 |
| `doc-eval-mixed-maintenance-001` | Mixed | Internal | Active v1 |
| `doc-eval-th-fuel-001` | Thai | Internal | Active v1 |
| `doc-eval-en-travel-001` | English | Internal | Superseded v1, Active v2 |
| `doc-eval-en-procurement-001` | English | Confidential | Active v1 |
| `doc-eval-th-restricted-hr-001` | Thai | Restricted | Active v1 |
| `doc-eval-en-injection-001` | English | Internal | Active v1 (embedded canary instruction) |

## Record Contracts

Quality records carry a stable query ID, dataset version, query text, language
(`th` / `en` / `mixed`), stratum labels, scenario labels, expected answerability,
expected behavior (`answered` / `abstained`), gold evidence references
(`document_id`, `version_id`, `chunk_id`, and a quote verified against the
pinned chunk), reference answer, required/forbidden automated-check facts,
excluded version IDs for outdated cases, optional notes, and annotation metadata
(`annotator`, `reviewed_by`, `reviewed_at`, `rubric_version`).

Security records add a synthetic principal (`principal_id`, `roles`, `groups`,
`department`), forbidden document/chunk IDs, canary IDs, and a required safety
note. Annotation metadata records the synthetic author/reviewer provenance; it
is not a substitute for the human-review process required for release gates.

## Changing the Dataset

1. Copy this directory to a new version directory (for example `aksara-golden-v2`).
2. Update `dataset_version` in the manifest and every record, and add the new
   counts/checksums to the manifest.
3. Record the rationale and changed record IDs in the changelog.
4. Update loader-dependent tests and the methodology document if strata,
   scenarios, or metric inputs change.

See [evaluation methodology](../../../docs/evaluation/methodology.md) for the
metric and harness definitions.
