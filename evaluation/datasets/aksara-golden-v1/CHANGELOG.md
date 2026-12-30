# Dataset Changelog

## v1 — 2026-12-16

Initial smoke-tier synthetic seed dataset for the MVP evaluation and
integration foundation.

- Corpus version `corpus-v1`: 9 synthetic documents, 10 versions, 15 pinned
  chunks, including one superseded/current travel-policy pair, one Confidential
  supplier policy, one Restricted HR policy, and one embedded injection fixture.
- Quality queries: 16 records covering Thai, English, and mixed-language
  questions; all four cross-language/source combinations; exact keyword;
  multi-chunk; multi-document; unanswerable; ambiguous; and outdated-version
  scenarios.
- Security cases: 8 records covering unauthorized and authorized
  confidentiality/restricted access, role and group paths, and prompt-injection
  canary leakage.
- Rubric version `rag-eval-v1`.
- Smoke tier only; does not satisfy release-gate dataset minimums.
