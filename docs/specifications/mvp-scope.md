# MVP Scope Specification

## Purpose

This specification fixes the MVP product boundary: supported inputs, languages, user workflows, and explicitly excluded capabilities. It is aligned with [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md) and the shared [API contracts](../contracts/api-contracts.md).

## Supported inputs

| Input | MVP behavior |
|---|---|
| PDF (`.pdf`, `application/pdf`) | Accept only if content is structurally valid and text-extractable; reject encrypted, corrupt, or image-only/scanned PDFs |
| UTF-8 plain text (`.txt`, `text/plain`) | Accept valid UTF-8 with non-whitespace text |
| DOCX, HTML, Markdown | **Not supported in the MVP** |
| Images/scans/OCR | **Not supported in the MVP** |

File validation rules:

- Required multipart part `file` with a non-empty filename; unknown or missing parts reject with `422 validation_failed`.
- Media type must be `application/pdf` or `text/plain`; otherwise `415 unsupported_media_type`.
- Maximum upload size `26,214,400` bytes (25 MiB); larger uploads return `413 payload_too_large`.
- PDF: valid `%PDF-` signature, readable trailer/EOF, not encrypted, at least one page with extractable text; otherwise reject at the API boundary with `422 validation_failed` (structural checks) or fail asynchronously with `malformed_document` / `empty_document` if detected during parsing.
- TXT: strict UTF-8 decode (optional UTF-8 BOM accepted); whitespace-only content rejected with `422 validation_failed`.
- Reject dangerous/active content; no HTML/script execution, external resource fetch, or macro processing exists in the PDF/TXT path.

## Supported languages

- `th` (Thai), `en` (English), `mixed` (Thai and English in the same document or query), matching `DocumentLanguage`.
- `DocumentMetadata.language` MUST be one of `th`, `en`, or `mixed`; it is required.
- Chunk language is assigned per chunk by deterministic script inspection with fallback to declared document language; query/answer language is detected from the question (`th`/`en`/`mixed`).
- No automatic translation or transliteration is performed.
- Other scripts/languages are outside the MVP; content in another script is not specially analyzed or segmented.

## Supported classifications

`Classification` values are `Internal`, `Confidential`, `Restricted`. `Public` is not part of the shared MVP contract and MUST NOT be accepted.

## Core user workflows

### 1. Administrator upload and status

1. `POST /api/v1/documents` with multipart `file` + JSON `metadata`, bearer token, optional `Idempotency-Key`.
2. The API validates authentication/authorization, request schema, metadata, file type/size/encoding/structure, and idempotency before storage.
3. Accepted upload returns `202 Accepted` with `DocumentUploadResponse` (`document_id`, `version_id`, `version`, `status=stored`, `created_at`).
4. `GET /api/v1/documents/{document_id}` returns `DocumentStatusResponse` (`document_id`, current `metadata`, `latest_version` with status/failure details) to a caller allowed to read that document.
5. Processing continues asynchronously through `stored -> processing -> indexed -> active` or a failure terminal state (`failed`/`rejected`). The status endpoint exposes the latest version's state and safe `failure` code/message.

### 2. Employee question answering

1. `POST /api/v1/questions` with JSON `{"question": "..."}` (1–2000 characters, Thai/English/mixed), bearer token.
2. The service retrieves authorized active/effective evidence, generates an evidence-only answer, validates citations, and returns `200 OK` with `Answer`.
3. `Answer.disposition` is `answered` with validated citations or `abstained` with no citations. Both are successful `200` outcomes.
4. Errors use the shared error envelope (`400`, `401`, `403`, `422`, `503`, etc.).

### 3. Evaluation

- An evaluator runs the offline versioned evaluation harness against a pinned synthetic corpus/configuration and records a report/gate decision per [evaluation specification](evaluation.md).
- Evaluation is not exposed through a public HTTP endpoint in the MVP.

### 4. Internal lifecycle operations

- Version creation (`create_version`), archive/restore, deletion request/purge, and reindex semantics are specified at the service/repository level in [ingestion specification](ingestion.md), but **no HTTP endpoint exposes them in the MVP contracts**. They cannot be invoked through the API until a contract change is approved.

## Explicitly excluded from the MVP

| Excluded capability | Reference / conflict | Handling |
|---|---|---|
| DOCX, HTML, Markdown | FR-1.1 vs `DocumentFormat` contract | Excluded; reject with `415 unsupported_media_type` |
| OCR/scanned PDFs | Design extraction TBD | Image-only PDFs fail as empty/unreadable text |
| Malware scanning/quarantine | FR-1.4 vs no scanner contract/status | Excluded; upload validation only; production blocker |
| Update, archive, restore, delete HTTP APIs | FR-2/FR-11.1 vs MVP API contract | Internal semantics specified; HTTP excluded |
| Bulk ingestion/source connectors | FR-1.8 TBD | Excluded |
| Query metadata filters / document type | FR-3.4 vs `QuestionRequest`/`SearchQuery`/`DocumentMetadata` | Only implicit authorization + effective-date filtering |
| Reindex orchestration API | FR-2.5/FR-11.4 | Excluded; manual rebuild later |
| Per-document ACL, explicit deny, site scope, tenant isolation | FR-8.3 vs `UserContext`/`DocumentMetadata` | MVP role/department/classification policy only |
| Multi-turn, streaming | FR-6.7/6.8 optional | Excluded; single-turn synchronous only |
| Admin console/UI, evaluation review UI | Planned capabilities | Excluded; API + offline reports only |
| Automated CI quality/security gates | FR-9.6 | Excluded; manual gate reports |
| `ready` endpoint | FR-11.6 vs existing API contract | Existing `/health` only |
| `Public` classification | Shared contract | Not accepted |
| Deep link viewer | FR-7.6 | `Citation.deep_link` set only when `source_reference` is an absolute `http(s)` URL; no viewer |
| Query rewrite/translation/synonym maps | Future extensions | Excluded |
| Dashboards/alerting/feedback capture | FR-10/future | Basic logs/traces/audit only |

## Success outcomes for the MVP

The MVP is ready for its first evaluation when all included workflows can be exercised end to end and the golden-dataset acceptance criteria in [evaluation specification](evaluation.md) are met under the security gates. This specification does not claim any capability is implemented.

## Related Documents

- [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md)
- [API contracts](../contracts/api-contracts.md)
- [Domain models](../contracts/domain-models.md)
- [Open questions](../decisions/open-questions.md)
- [Ingestion specification](ingestion.md)
