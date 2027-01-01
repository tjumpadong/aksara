# Shared Domain Models

## Purpose

This document defines the shared domain schemas used by API, ingestion, retrieval, generation, and storage contracts. The schemas are `Implemented` as Pydantic models in `src/aksara/domain/models.py`; behavior that uses them is `Implemented` across the ingestion, retrieval, generation, API, and PostgreSQL modules, with remaining gaps tracked in [Known limitations](../development/mvp-limitations.md).

## Conventions

- **Single tenant.** Models have no `tenant_id` field.
- **Opaque identifiers.** `document_id`, `version_id`, `chunk_id`, and `principal_id` are stable non-empty strings of at most 128 characters. Adapters may use UUIDs internally.
- **Bilingual content.** Language values are `th`, `en`, and `mixed` for documents, chunks, queries, and answers.
- **MVP formats.** Only PDF (`pdf`) and UTF-8 plain text (`txt`) are accepted.
- **Timestamps.** `datetime` values are ISO 8601 timestamps in UTC.
- **Metadata.** Every submission requires title, owner, department, classification, language, effective date, and source reference. `effective_to` is optional and must not precede `effective_from`.
- **Strict metadata.** `DocumentMetadata` rejects unknown fields.

## Enumerations

Defined in `src/aksara/domain/enums.py`.

| Enum | Values | Meaning |
|---|---|---|
| `DocumentFormat` | `pdf`, `txt` | Accepted MVP source formats |
| `DocumentLanguage` | `th`, `en`, `mixed` | Language of a document, chunk, query, or answer |
| `Classification` | `Internal`, `Confidential`, `Restricted` | Baseline handling level |
| `DocumentStatus` | `received`, `rejected`, `stored`, `processing`, `retry_pending`, `failed`, `indexed`, `active`, `superseded`, `archived`, `deletion_requested`, `purged` | Lifecycle state of a document version |
| `AnswerDisposition` | `answered`, `abstained` | Final outcome of a question request |

The `DocumentStatus` values follow the lifecycle state machine in [ingestion pipeline](../design/ingestion-pipeline.md). Answer queries by default serve versions in `active`.

## Core Models

Defined in `src/aksara/domain/models.py`.

### DocumentMetadata

Basic metadata attached to every submitted version.

| Field | Type | Constraints |
|---|---|---|
| `title` | string | 1 to 500 characters |
| `owner` | string | 1 to 200 characters |
| `department` | string | 1 to 200 characters |
| `classification` | `Classification` | Required |
| `language` | `DocumentLanguage` | Required |
| `effective_from` | date | Required; `YYYY-MM-DD` |
| `effective_to` | date or null | Must be on or after `effective_from` |
| `source_reference` | string | 1 to 1000 characters |

### Document

Logical document identity and its current metadata snapshot.

| Field | Type | Meaning |
|---|---|---|
| `document_id` | identifier | Stable document identity |
| `metadata` | `DocumentMetadata` | Current metadata snapshot |
| `latest_version` | integer | Highest version number, at least 1 |
| `latest_version_id` | identifier | Identifier of the latest version |
| `created_at` | datetime | Creation timestamp |
| `updated_at` | datetime | Last metadata or version-pointer update |

### DocumentVersion

One immutable document version and its processing state.

| Field | Type | Meaning |
|---|---|---|
| `version_id` | identifier | Stable version identity |
| `document_id` | identifier | Parent document identity |
| `version` | integer | Monotonic version number, starting at 1 |
| `status` | `DocumentStatus` | Current lifecycle state |
| `metadata` | `DocumentMetadata` | Metadata captured for this version |
| `format` | `DocumentFormat` | Source format |
| `media_type` | string | Source media type, such as `application/pdf` or `text/plain` |
| `original_filename` | string | Submitted filename |
| `size_bytes` | integer | Stored byte size |
| `content_hash` | string | Lowercase SHA-256 hex digest of source bytes |
| `created_at` | datetime | Version creation timestamp |
| `indexed_at` | datetime or null | Time chunks were indexed |
| `failure` | `VersionFailure` or null | Safe failure reason when processing fails |

### VersionFailure

| Field | Type | Constraints |
|---|---|---|
| `code` | string | 1 to 64 characters; stable machine-readable code |
| `message` | string | 1 to 500 characters; safe to show to a client |

### DocumentChunk

Retrieval unit with provenance. A chunk never spans documents or versions.

| Field | Type | Meaning |
|---|---|---|
| `chunk_id` | identifier | Stable chunk identity |
| `document_id` | identifier | Parent document |
| `version_id` | identifier | Parent version |
| `version` | integer | Parent version number |
| `ordinal` | integer | Zero-based reading order within the version |
| `text` | string | Chunk text, original Thai or English preserved |
| `language` | `DocumentLanguage` | Detected or declared language |
| `section_path` | list of strings | Heading or procedure path |
| `page` | integer or null | One-based page number when known |
| `start_offset` | integer | Start character offset in parsed text |
| `end_offset` | integer | End character offset; must exceed `start_offset` |
| `token_count` | integer | Token count for budget calculations |
| `pipeline_version` | string | Processing pipeline version |

### UserContext

Authenticated caller context derived from trusted identity claims. No complex permission matrix is modeled here.

| Field | Type | Meaning |
|---|---|---|
| `principal_id` | identifier | Opaque principal identity |
| `roles` | set of strings | Role claims; serialized as a JSON array |
| `groups` | set of strings | Group claims; serialized as a JSON array |
| `department` | string or null | Caller's department when known |

### SearchResult

One authorized, ranked retrieval candidate.

| Field | Type | Meaning |
|---|---|---|
| `chunk` | `DocumentChunk` | Retrieved chunk with provenance |
| `document_metadata` | `DocumentMetadata` | Metadata needed for filtering and citations |
| `score` | float | Provider or fused relevance score; scale is provider-defined |
| `rank` | integer | One-based result rank, at least 1 |

### RetrievedContext

Evidence assembled for generation within a token budget.

| Field | Type | Meaning |
|---|---|---|
| `question` | string | Original question, 1 to 2000 characters |
| `results` | list of `SearchResult` | Selected evidence in presentation order |
| `token_count` | integer | Tokens consumed by the assembled context |
| `truncated` | boolean | Whether evidence was dropped to fit the budget |
| `degraded` | boolean | Whether retrieval fell back or omitted a retriever |

### Citation

Validated reference to a retrieved chunk supporting an answer.

| Field | Type | Meaning |
|---|---|---|
| `citation_id` | identifier | Stable label used in the answer text |
| `document_id` | identifier | Cited document |
| `version_id` | identifier | Cited version |
| `version` | integer | Cited version number |
| `chunk_id` | identifier | Cited chunk |
| `document_title` | string | Title for reviewer display |
| `section_path` | list of strings | Section or procedure path |
| `page` | integer or null | One-based page number when known |
| `effective_from` | date | Effective date of the cited version |
| `deep_link` | string or null | Optional relative or absolute link to the source |

### Answer

Final grounded response returned by the query path.

| Field | Type | Meaning |
|---|---|---|
| `text` | string | Answer or abstention text |
| `disposition` | `AnswerDisposition` | `answered` or `abstained` |
| `citations` | list of `Citation` | Validated supporting citations; empty when abstained |
| `language` | `DocumentLanguage` | Answer language |
| `model_id` | string | Generation model identifier |
| `prompt_version` | string | Versioned prompt identifier |

An abstained answer must not include citations.

## Related Documents

- [API contracts](api-contracts.md)
- [Internal interfaces](internal-interfaces.md)
- [Flows](flows.md)
- [Ingestion pipeline](../design/ingestion-pipeline.md)
- [Authorization model](../design/authorization-model.md)
