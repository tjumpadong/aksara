# Aksara Performance Dataset v1

**Status:** `Implemented` (small synthetic performance dataset; not a quality or release-gate dataset)

This directory contains the immutable v1 synthetic dataset used by the MVP
performance benchmark. All content is fictional Varnethara Group material
written for benchmarking; it contains no personal data, credentials, real
organization details, or production documents.

## Dataset Profile

| Field | Value |
|---|---|
| Dataset ID | `aksara-perf` |
| Dataset version | `v1` |
| Tier | `performance-smoke` |
| Created | 2027-01-01 |
| Documents | 12 (38,961 bytes) |
| Document languages | `en` 6, `th` 4, `mixed` 2 |
| Classifications | `Internal` 9, `Confidential` 2, `Restricted` 1 |
| Chunks | 36 (with production chunker, `cl100k_base`, `max_tokens=500`, `overlap_tokens=0`) |
| Queries | 32 (`en` 15, `th` 13, `mixed` 4; 30 answerable, 2 unanswerable) |
| Dataset checksum | `580289f6c9246b2280a5f35cfe5bd59f0257119e8f6e40a64d00796583dcf548` |
| Queries SHA-256 | `298cebf0f5375da00153ccce5a498b88c9804bccd148a69ce4e57b69cb0accb3` |

The dataset deliberately combines short documents with one long English
handbook and one long Thai manual. That produces a mix of small fast ingestion
jobs and a long-tail chunking tail without making a full benchmark run slow.

## Files

| File | Contents |
|---|---|
| `manifest.json` | Dataset identity, counts, per-document SHA-256 and size, document metadata, queries SHA-256 |
| `queries.json` | Query IDs, question text, language, and expected retrieval outcome (`answered` / `abstained`) |
| `documents/*.txt` | Synthetic UTF-8 plain-text documents (fuel safety, HR leave, emergency response, maintenance, procurement, restricted access, travel, warehouse operations, long manuals) |

Every document in `manifest.json` pins its `size_bytes` and `sha256`.
`load_benchmark_dataset` verifies every file hash, size, count, language
summary, unique document/query ID, and rejects paths that escape the dataset
directory. Tampering fails the benchmark before any scenario runs.

## Scenario Design

- Thai, English, and mixed documents exercise the production plain-text parser,
  bilingual chunker, language detection, Thai lexical analyzer, and mock
  retrieval.
- Metadata includes effective dates (`2026-01-01` onward), departments, and
  `Internal` / `Confidential` / `Restricted` classifications so the production
  authorization and date filters are exercised.
- The two unanswerable queries (`q-031`, `q-032`) exercise the no-evidence
  abstention path; the remaining 30 queries should return evidence with the
  benchmark search double.
- The dataset is intentionally small for fast, repeatable runs on a developer
  laptop. It does not satisfy evaluation dataset size requirements (320 quality
  queries / 80 security cases) and must not be used to claim retrieval or
  answer quality.

## Changing the Dataset

`v1` is immutable once committed. To change content, create a new versioned
directory (for example `aksara-perf-v2`), update the manifest counts and
checksums, update any tests or documentation that pin v1, and record the reason
in the pull request. Do not edit v1 files in place because committed benchmark
reports reference its checksum.

## Related Documents

- [Benchmark overview](../../README.md)
- [Benchmark results](../../results/README.md)
- [MVP performance baseline](../../../docs/operations/performance-baseline.md)
