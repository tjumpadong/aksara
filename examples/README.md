# Examples

## Purpose

This directory will hold synthetic example material for Aksara: a fictional document corpus, sample queries, and illustrative request and response payloads. It exists so that documentation, tests, and reference deployments can use realistic content without exposing real enterprise data.

## Current State

No examples exist yet. The MVP document formats, ingestion behavior, and evaluation approach are accepted (PDF/UTF-8 TXT; see [ADR-0012](../docs/decisions/adr-0012-mvp-scope-and-document-support.md), [ADR-0013](../docs/decisions/adr-0013-ingestion-lifecycle-and-metadata.md), and [ADR-0008](../docs/decisions/adr-0008-evaluation-framework.md)); the synthetic corpus and sample payloads remain `Planned`.

## Planned Contents

| Path | Purpose | Status |
|---|---|---|
| `corpus/` | Synthetic Thai and English documents for the Varnethara Group | Planned |
| `queries/` | Sample questions by language and stratum | Planned |
| `payloads/` | Illustrative API requests and responses, with no real identifiers | Planned |
| `evaluation/` | A small, non-authoritative sample of golden dataset records | Planned |

## Corpus Design Intent

The example corpus will cover the document categories used throughout the requirements:

- HR policies.
- Employee handbooks.
- Station operation manuals.
- Standard operating procedures.
- Fuel handling and safety regulations.
- Emergency response procedures.
- Equipment maintenance documentation.

It will include:

- Thai, English, and mixed-language documents.
- Headings, numbered procedures, and tables.
- At least two versions of one policy to exercise supersession.
- A restricted document with a distinct ACL.
- An unanswerable question set.
- A prompt-injection document clearly marked as a test fixture.

## Rules

1. All content is fictional. No real company, person, station, vendor, or incident may be referenced.
2. No credentials, tokens, personal data, or production excerpts.
3. Files are small enough for review and licensed for inclusion.
4. Synthetic content is labeled as synthetic in the document metadata.
5. Security fixtures are isolated from the reference corpus so that injection text is never served as legitimate guidance.

## Status

`Planned`. Nothing in this directory is authoritative for evaluation; the golden dataset is versioned separately once the evaluation harness exists.
