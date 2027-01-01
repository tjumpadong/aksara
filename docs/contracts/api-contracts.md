# MVP API Contracts

## Purpose

This document defines the HTTP contract for the MVP operations: upload a document, get document status, submit a question, and return an answer with citations. The schemas are `Implemented` in `src/aksara/api/schemas.py` and `src/aksara/api/errors.py`. The `POST /api/v1/questions` route and `rag-v1` RAG orchestration are `Implemented`; the `GET /api/v1/documents/{document_id}` status route enforces the read matrix and is `Implemented`; the upload route remains `Planned`. Bearer/JWKS authentication resolution is `Implemented` in `src/aksara/api/auth.py` and wired by `create_app` from `AUTH_ISSUER`/`AUTH_AUDIENCE`; `GET /health` is the only anonymous route. The production composition root for the RAG service and model/search adapters remains `Planned`, so the default application still fails closed with `503 dependency_unavailable` until `RagService` and its config are wired. See the [MVP security review](../security/mvp-security-review.md).

## Conventions

| Concern | Contract |
|---|---|
| Base path | `/api/v1` |
| Encoding | UTF-8 for all JSON and Thai/English text |
| Authentication | `Authorization: Bearer <token>` on every endpoint; `UserContext` is derived from verified claims, never from request fields |
| Authorization | Upload requires an administrative role authorized to ingest documents; question and status access require an authenticated user allowed to read the resource |
| Correlation | Optional `X-Request-ID` request header matching `[A-Za-z0-9._-]{1,128}`; echoed in the response header or replaced with a generated ID; also present in error bodies |
| JSON fields | Snake case; exact enum values below; unknown fields in request bodies are rejected |
| Identifiers | Opaque strings of 1 to 128 characters; do not assume UUID format on the wire |
| Timestamps | ISO 8601 UTC, for example `2026-12-16T09:00:00Z` |
| Dates | ISO 8601 date, for example `2026-01-01` |

## Endpoint Summary

| Operation | Method and path | Success | Response body |
|---|---|---|---|
| Upload a document | `POST /api/v1/documents` | `202 Accepted` | `DocumentUploadResponse` |
| Get document status | `GET /api/v1/documents/{document_id}` | `200 OK` | `DocumentStatusResponse` |
| Submit a question | `POST /api/v1/questions` | `200 OK` | `Answer` |
| Retrieve answer with citations | Response body of `POST /api/v1/questions` | `200 OK` | `Answer` with `Citation` list |

The query path is synchronous: submitting a question returns the answer or abstention with citations in the same response. MVP does not persist question resources or expose asynchronous answer polling.

## 1. Upload a Document

`POST /api/v1/documents`

**Content-Type:** `multipart/form-data`

| Part or header | Required | Contract |
|---|---|---|
| `file` | Yes | Binary PDF (`application/pdf`) or UTF-8 plain text (`text/plain`), with a filename |
| `metadata` | Yes | JSON part matching `DocumentMetadata` |
| `Idempotency-Key` header | No | Opaque key of 1 to 128 characters matching `[A-Za-z0-9._-]`; retries with the same key and identical payload return the same accepted document and version; a different payload with the same key returns `409` |

**Example `metadata` part:**

```json
{
  "title": "Fuel Valve Inspection Procedure",
  "owner": "maintenance-operations",
  "department": "operations",
  "classification": "Internal",
  "language": "en",
  "effective_from": "2026-01-01",
  "effective_to": null,
  "source_reference": "sop-ops-014"
}
```

**Success — `202 Accepted`:**

```json
{
  "document_id": "doc_7f3a",
  "version_id": "ver_1c9e",
  "version": 1,
  "status": "stored",
  "created_at": "2026-12-16T09:00:00Z"
}
```

`202` means the source and metadata were durably stored and processing was queued. Retrieval availability arrives later through the lifecycle states.

**Errors:** `400 invalid_request`, `401 unauthorized`, `403 forbidden`, `409 conflict`, `413 payload_too_large`, `415 unsupported_media_type`, `422 validation_failed`, `503 dependency_unavailable`.

## 2. Get Document Status

`GET /api/v1/documents/{document_id}`

**Path parameter:** `document_id` is an opaque identifier.

**Success — `200 OK`:**

```json
{
  "document_id": "doc_7f3a",
  "metadata": {
    "title": "Fuel Valve Inspection Procedure",
    "owner": "maintenance-operations",
    "department": "operations",
    "classification": "Internal",
    "language": "en",
    "effective_from": "2026-01-01",
    "effective_to": null,
    "source_reference": "sop-ops-014"
  },
  "latest_version": {
    "version_id": "ver_1c9e",
    "document_id": "doc_7f3a",
    "version": 1,
    "status": "active",
    "metadata": {
      "title": "Fuel Valve Inspection Procedure",
      "owner": "maintenance-operations",
      "department": "operations",
      "classification": "Internal",
      "language": "en",
      "effective_from": "2026-01-01",
      "effective_to": null,
      "source_reference": "sop-ops-014"
    },
    "format": "pdf",
    "media_type": "application/pdf",
    "original_filename": "fuel-valve-inspection.pdf",
    "size_bytes": 48213,
    "content_hash": "5b1d0f0d8e6a7b4c3f2e1a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d",
    "created_at": "2026-12-16T09:00:00Z",
    "indexed_at": "2026-12-16T09:01:10Z",
    "failure": null
  }
}
```

**Errors:** `401 unauthorized`, `403 forbidden`, `404 not_found`, `422 validation_failed` (malformed identifier), `503 dependency_unavailable`. Errors must not reveal whether a restricted document exists.

## 3. Submit a Question

`POST /api/v1/questions`

**Content-Type:** `application/json`

```json
{
  "question": "ขั้นตอนการตรวจสอบวาล์วคืออะไร"
}
```

`QuestionRequest` accepts exactly one field:

| Field | Type | Constraints |
|---|---|---|
| `question` | string | Required; 1 to 2000 characters; Thai, English, or mixed |

Unknown fields are rejected. Answering language follows the question language unless a future contract adds an override.

**Errors:** `400 invalid_request`, `401 unauthorized`, `403 forbidden`, `422 validation_failed`, `503 dependency_unavailable`.

### 4. Retrieve an Answer with Citations

The `200 OK` response body of `POST /api/v1/questions` is an `Answer`. Citations are validated before the response is released: each citation refers to a chunk that was retrieved, supplied as evidence, and authorized for the caller.

```json
{
  "text": "Inspect the valve body and verify the seal before restarting the line [C1].",
  "disposition": "answered",
  "citations": [
    {
      "citation_id": "C1",
      "document_id": "doc_7f3a",
      "version_id": "ver_1c9e",
      "version": 1,
      "chunk_id": "chk_04b2",
      "document_title": "Fuel Valve Inspection Procedure",
      "section_path": ["Maintenance", "Valve inspection"],
      "page": 4,
      "effective_from": "2026-01-01",
      "deep_link": null
    }
  ],
  "language": "en",
  "model_id": "azure-openai/chat",
  "prompt_version": "rag-v1"
}
```

An abstention is a successful `200` outcome, not an error:

```json
{
  "text": "The available documents do not cover that procedure. Contact the document owner for guidance.",
  "disposition": "abstained",
  "citations": [],
  "language": "en",
  "model_id": "azure-openai/chat",
  "prompt_version": "rag-v1"
}
```

Citation fields are defined in [domain models](domain-models.md#citation). `citations` must be empty when `disposition` is `abstained`. A citation that fails authorization is never returned.

## Error Responses

Every non-2xx response uses one envelope, defined in `src/aksara/api/errors.py`:

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Request validation failed.",
    "request_id": "req_abc123",
    "details": [
      {
        "field": "metadata.title",
        "code": "missing",
        "message": "Field required."
      }
    ]
  }
}
```

| Field | Meaning |
|---|---|
| `error.code` | Stable machine-readable value from `ErrorCode` |
| `error.message` | Human-readable summary that does not leak internals |
| `error.request_id` | Correlation ID matching the `X-Request-ID` response header |
| `error.details` | Field-level errors for validation failures; empty otherwise |

### Status and code mapping

| HTTP status | `error.code` | When |
|---|---|---|
| 400 | `invalid_request` | Malformed multipart or JSON syntax; unreadable request body |
| 401 | `unauthorized` | Missing, invalid, or expired identity token |
| 403 | `forbidden` | Authenticated caller lacks permission or document access |
| 404 | `not_found` | Resource does not exist for an authorized caller |
| 409 | `conflict` | Idempotency key reused with a different payload |
| 413 | `payload_too_large` | Upload exceeds the configured size limit |
| 415 | `unsupported_media_type` | Upload is not a supported PDF or plain-text format |
| 422 | `validation_failed` | Request schema, metadata, or file validation failed |
| 500 | `internal_error` | Unexpected server failure; no internal detail is returned |
| 503 | `dependency_unavailable` | Required dependency is unavailable and the request cannot proceed safely |

## Request Validation Conventions

1. Validate untrusted input at the HTTP boundary with the Pydantic schemas before invoking orchestration.
2. Missing required fields, wrong types, out-of-range values, unknown request fields, and invalid metadata return `422 validation_failed` with one `details` entry per failure.
3. Use dotted field paths in `details[].field` (for example `metadata.effective_from`, `file`, `question`).
4. Stable field-validation codes include `missing`, `invalid_type`, `too_long`, `invalid_value`, and `unsupported_media_type`.
5. Enum values are case-sensitive and must match the documented strings.
6. File type, encoding, and structural validity are validated before storage; invalid files never become retrievable.
7. Error responses and logs exclude stack traces, internal hostnames, restricted document existence, and document content.
8. Request and response correlation always uses `X-Request-ID`; clients may supply a valid ID, and the server generates one otherwise.

## Related Documents

- [Domain models](domain-models.md)
- [Internal interfaces](internal-interfaces.md)
- [Flows](flows.md)
- [Authorization model](../design/authorization-model.md)
