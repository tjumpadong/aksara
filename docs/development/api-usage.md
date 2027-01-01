# API Usage Examples

## Purpose and Scope

This document describes the HTTP API implemented in the repository today, with request examples and actual responses captured from a local deterministic run. The accepted contract, including the `Planned` upload route, is in [API contracts](../contracts/api-contracts.md); schemas and error codes are implemented in `src/aksara/api/`. The full contract for a feature may describe endpoints that are not implemented yet; the status column below is authoritative.

| Endpoint | Method and path | Authentication | Status |
|---|---|---|---|
| Liveness | `GET /health` | Anonymous | `Implemented` |
| Readiness | `GET /ready` | Bearer token; PostgreSQL ping | `Implemented` (application probe outside the MVP API contract) |
| Submit a question | `POST /api/v1/questions` | Bearer token + query role | `Implemented`; requires injected `RagService` |
| Document status | `GET /api/v1/documents/{document_id}` | Bearer token + read matrix | `Implemented`; requires configured repository |
| Upload a document | `POST /api/v1/documents` | Bearer token + admin role | `Planned` (not routed; see [Known limitations](mvp-limitations.md)) |

FastAPI's `/docs`, `/redoc`, and `/openapi.json` routes are disabled in `create_app()` (`docs_url=None`, `redoc_url=None`, `openapi_url=None`). Use this guide and the [API contracts](../contracts/api-contracts.md) for the API reference.

> **Example provenance.** Question, status, and error examples below were produced by the deterministic offline demo in the [demo walkthrough](demo-walkthrough.md) using production routing, validation, authorization, and `RagService` code with test-double providers (`MockDocumentRepository`, `MockEmbeddingProvider`, `InMemoryLexicalSearchProvider`, `EvidenceQuotingLLMProvider`). They are simulated examples, not live Azure or production responses. All identifiers and documents are synthetic.

## Conventions

- JSON is UTF-8 with snake_case fields; Thai and English text are both valid.
- Identifiers are opaque strings of 1 to 128 characters; do not assume UUID formatting.
- Dates are ISO 8601 dates (`2026-01-01`); timestamps are ISO 8601 UTC (`2027-01-01T13:03:22Z`).
- Send `Authorization: Bearer <token>` on every protected route. Identity comes only from verified token claims, never from request bodies, query parameters, or extra headers.
- Send an optional `X-Request-ID` header matching `[A-Za-z0-9._-]{1,128}`. A valid value is echoed in the response header and error body; otherwise the server generates a UUID hex ID.
- Unknown JSON fields are rejected (`extra="forbid"` on request models).

## Authentication and Authorization

Bearer tokens are verified as RS256 JWTs against the issuer's JWKS. Configuration comes from `AUTH_ISSUER`, `AUTH_AUDIENCE`, optional `AKSARA_AUTH_JWKS_CACHE_SECONDS` (default 300, bounded 1–300), and claim-name settings (`AKSARA_AUTH_PRINCIPAL_CLAIM`, `AKSARA_AUTH_ROLES_CLAIM`, `AKSARA_AUTH_GROUPS_CLAIM`, `AKSARA_AUTH_DEPARTMENT_CLAIM`; defaults `sub`, `roles`, `groups`, `department`).

- JWKS is discovered from `{AUTH_ISSUER}/.well-known/openid-configuration` or a supplied JWKS URL. HTTPS is required except loopback development hosts.
- Tokens must have a valid signature, `exp`, matching issuer/audience, and an allowed algorithm (`RS256` only). Rejections return `401 unauthorized` with `WWW-Authenticate: Bearer` and no token material.
- A valid token without `principal_id` is `401`; group overage markers (`_claim_names`, `_claim_sources`, `hasgroups: true`) return `403 forbidden`.
- `AUTH_ISSUER`/`AUTH_AUDIENCE` are absent in the default local application, so protected routes cannot authenticate: requests without a token return `401`; requests with any token return `503 dependency_unavailable` because no resolver is configured.
- Query access requires at least one role in `employee`, `knowledge_admin`, `security_admin`, or `evaluator`.
- Document read matrix (deny by default; see `src/aksara/generation/authorization.py` and `src/aksara/retrieval/authorization.py`):

  | Classification | Requirement |
  |---|---|
  | `Internal` | Query role |
  | `Confidential` | Query role + exact non-empty department match |
  | `Restricted` | Query role + exact department match + `restricted_reader` role or `restricted-readers` group |

  Effective dates are inclusive in `AKSARA_BUSINESS_TIMEZONE` (default `Asia/Bangkok`): `effective_from <= today` and (`effective_to` is null or `today <= effective_to`). Unauthorized, missing, future-effective, and expired documents all return the same `404 not_found`.

## Error Envelope

Every non-2xx response uses one envelope (implemented in `src/aksara/api/errors.py` and `exception_handlers.py`):

```json
{
  "error": {
    "code": "not_found",
    "message": "Resource not found.",
    "request_id": "demo-status",
    "details": []
  }
}
```

`details` carries field-level validation errors when applicable. Error codes are stable: `invalid_request` (400), `unauthorized` (401), `forbidden` (403), `not_found` (404), `conflict` (409), `payload_too_large` (413), `unsupported_media_type` (415), `validation_failed` (422), `dependency_unavailable` (503), and `internal_error` (500). Error responses never echo submitted values, stack traces, or provider internals.

Example `422 validation_failed` for a whitespace-only question:

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Request validation failed.",
    "request_id": "c3f8eddd7a7e40c99ec2f445c57ba049",
    "details": [
      {
        "field": "question",
        "code": "invalid_value",
        "message": "Value error, question must contain non-whitespace characters"
      }
    ]
  }
}
```

Malformed JSON maps to `400 invalid_request`; unknown fields or wrong types map to `422 validation_failed`.

## GET /health

Anonymous liveness check. It reports service identity and version without touching dependencies.

Request:

```bash
curl -i http://127.0.0.1:8000/health
```

Actual response from the local application (`app_env=test`, `X-Request-ID` generated because none was sent):

```json
{
  "status": "ok",
  "service": "aksara",
  "environment": "test",
  "version": "0.1.0"
}
```

The response header includes `X-Request-ID: <id>`.

## GET /ready

Readiness probe requiring bearer authentication and a reachable PostgreSQL database via `DATABASE_URL`. It is an application-level probe outside the MVP API contract.

- No/malformed token: `401 unauthorized`.
- Valid token but no configured JWT resolver: `503 dependency_unavailable` (the resolver is absent; the HTTP middleware renders the shared error envelope).
- Missing or unreachable database: `503 dependency_unavailable`. The probe only runs `SELECT 1`; it does not check migrations, so a reachable database without the schema still returns `200`.
- Ready: `200 OK`:

```json
{
  "status": "ready",
  "service": "aksara",
  "environment": "development",
  "version": "0.1.0"
}
```

Example request:

```bash
curl -i http://127.0.0.1:8000/ready \
  -H "Authorization: Bearer <access-token>"
```

## POST /api/v1/questions

Retrieves authorized evidence for a question, generates a grounded answer with validated citations, or abstains. Requires authentication and a query role. Abstractions: authentication middleware runs before request validation, so an unauthenticated request returns `401` even if its body is invalid.

Request body (`QuestionRequest`): only `question` is allowed, a string of 1–2000 characters with no control characters and at least one non-whitespace character.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/questions \
  -H "Authorization: Bearer <access-token>" \
  -H "Content-Type: application/json" \
  -H "X-Request-ID: demo-request" \
  -d '{"question": "How long do employees have to submit travel expense claims?"}'
```

Actual `200 OK` response from the deterministic demo (providers are test doubles; citations map to retrieved source records):

```json
{
  "text": "1 Purpose\n\nThis policy defines how employees claim reimbursable travel expenses. [C1] 3 Submission\n\nClaims must be submitted within 30 days of the trip end date. [C2]",
  "disposition": "answered",
  "citations": [
    {
      "citation_id": "C1",
      "document_id": "doc-demo-en",
      "version_id": "ver-demo-en-1",
      "version": 1,
      "chunk_id": "chk_e1acd61da7b1d1a10afc1f96",
      "document_title": "Synthetic English Travel Policy",
      "section_path": ["1 Purpose"],
      "page": null,
      "effective_from": "2026-01-01",
      "deep_link": null
    },
    {
      "citation_id": "C2",
      "document_id": "doc-demo-en",
      "version_id": "ver-demo-en-1",
      "version": 1,
      "chunk_id": "chk_a0a26ef03c6e4c1a0b3e4b94",
      "document_title": "Synthetic English Travel Policy",
      "section_path": ["3 Submission"],
      "page": null,
      "effective_from": "2026-01-01",
      "deep_link": null
    }
  ],
  "language": "en",
  "model_id": "fixture-grounded-llm-v1",
  "prompt_version": "rag-v1"
}
```

Abstention response shape: `disposition` is `abstained`, `text` is a safe abstention message, and `citations` is always empty. When retrieval returns no evidence, the service abstains without calling the LLM; in the demo, an unsupported question returned:

```json
{
  "text": "The available documents do not cover that question. Contact the document owner for guidance.",
  "disposition": "abstained",
  "citations": [],
  "language": "en",
  "model_id": "azure-openai/chat",
  "prompt_version": "rag-v1"
}
```

Behavior and errors:

- The default `create_app()` stores no `RagService`. With a configured resolver but no injected service, an authenticated request returns `503 dependency_unavailable`; without auth settings, a request without a token returns `401` and one with any token returns `503` because no resolver is configured.
- Missing query role returns `403 forbidden` (for example a token whose only role is `viewer`).
- Search, repository, or LLM failures return `503 dependency_unavailable` with no provider details.
- Citation validation failures, unauthorized evidence, or outdated evidence withhold the answer and return a safe abstention; model text is never trusted for citation provenance.
- `X-Request-ID` is echoed; logs and metrics record outcome, counts, prompt version, model, latency, and tokens, never question or document content.

Actual default-app behavior from the demo (no auth resolver and no `RagService` configured):

Response: `HTTP 401`

```json
{
  "error": {
    "code": "unauthorized",
    "message": "Authentication is required.",
    "request_id": "91f58a32a9774cac9463157b6a596bf2",
    "details": []
  }
}
```

Response: `HTTP 503` (token supplied; the default app has no auth resolver or `RagService` configured)

```json
{
  "error": {
    "code": "dependency_unavailable",
    "message": "A required dependency is unavailable.",
    "request_id": "14a73275efab4dbfb9fd77d1b75b8f27",
    "details": []
  }
}
```

## GET /api/v1/documents/{document_id}

Returns the latest version and metadata for a document only when the caller may read it and the document is effective today. Requires authentication, a query role, and a configured repository (`DATABASE_URL` at startup or an injected repository). Path `document_id` is 1–128 characters.

Request:

```bash
curl -sS http://127.0.0.1:8000/api/v1/documents/doc-demo-restricted \
  -H "Authorization: Bearer <access-token>" \
  -H "X-Request-ID: demo-status"
```

Actual `200 OK` response from the deterministic demo for an authorized restricted reader:

```json
{
  "document_id": "doc-demo-restricted",
  "metadata": {
    "title": "Synthetic Restricted HR Procedure",
    "owner": "demo-owner",
    "department": "human-resources",
    "classification": "Restricted",
    "language": "en",
    "effective_from": "2026-01-01",
    "effective_to": null,
    "source_reference": "synthetic-demo-doc-demo-restricted"
  },
  "latest_version": {
    "version_id": "ver-demo-restricted-1",
    "document_id": "doc-demo-restricted",
    "version": 1,
    "status": "active",
    "metadata": {
      "title": "Synthetic Restricted HR Procedure",
      "owner": "demo-owner",
      "department": "human-resources",
      "classification": "Restricted",
      "language": "en",
      "effective_from": "2026-01-01",
      "effective_to": null,
      "source_reference": "synthetic-demo-doc-demo-restricted"
    },
    "format": "txt",
    "media_type": "text/plain",
    "original_filename": "restricted_hr.txt",
    "size_bytes": 126,
    "content_hash": "7c7c3a1777c8bfc6977f612c91244d6875fc798e14c565cf6ca15036c2258f12",
    "created_at": "2027-01-01T13:03:22.985336Z",
    "indexed_at": "2027-01-01T13:03:22.985860Z",
    "failure": null
  }
}
```

Actual `404 not_found` for an operations user or an HR user without `restricted_reader`:

```json
{
  "error": {
    "code": "not_found",
    "message": "Resource not found.",
    "request_id": "demo-status",
    "details": []
  }
}
```

The same `404` is returned for missing, unauthorized, future-effective, and expired documents to avoid disclosing existence or metadata. A valid caller without a query role receives `403 forbidden`; an unconfigured repository returns `503 dependency_unavailable`.

## Ingesting Documents

There is no HTTP upload endpoint in the current implementation. Use the production Python modules directly:

```python
import asyncio
from datetime import date

from aksara.config import get_settings
from aksara.domain.enums import Classification, DocumentLanguage
from aksara.domain.models import DocumentMetadata
from aksara.ingestion.intake import build_stored_document, validate_submission
from aksara.ingestion.parser import DefaultDocumentParser
from aksara.ingestion.pipeline import IngestionPipeline, IngestionSettings
from aksara.providers.azure_search import AzureSearchProvider
from aksara.providers.embeddings import AzureOpenAIEmbeddingProvider
from aksara.repositories.postgres import PostgresDocumentRepository


async def ingest_text_document(content: bytes, filename: str) -> None:
    settings = get_settings()
    repository = PostgresDocumentRepository.from_settings(settings)
    embeddings = AzureOpenAIEmbeddingProvider.from_settings(settings)
    search = AzureSearchProvider.from_settings(
        settings=settings,
        embedding_provider=embeddings,
    )
    parser = DefaultDocumentParser(
        document_intelligence_endpoint=(
            str(settings.azure_document_intelligence_endpoint)
            if settings.azure_document_intelligence_endpoint is not None
            else None
        )
    )
    pipeline = IngestionPipeline(
        parser=parser,
        embedding_provider=embeddings,
        repository=repository,
        search_provider=search,
        settings=IngestionSettings(
            chunk_max_tokens=settings.chunk_max_tokens,
            chunk_overlap_tokens=settings.chunk_overlap_tokens,
            embedding_dimensions=settings.embedding_dimensions,
            embedding_batch_size=settings.embedding_batch_size,
            business_timezone=settings.business_timezone,
            max_attempts=settings.ingest_max_attempts,
            retry_base_seconds=settings.ingest_retry_base_seconds,
            retry_max_seconds=settings.ingest_retry_max_seconds,
        ),
    )
    await search.ensure_index(embedding_model_id="text-embedding-3-large")

    upload = validate_submission(
        metadata=DocumentMetadata(
            title="Synthetic Thai Leave Policy",
            owner="operations-policy-owner",
            department="operations",
            classification=Classification.INTERNAL,
            language=DocumentLanguage.THAI,
            effective_from=date(2026, 1, 1),
            source_reference="synthetic-policy-001",
        ),
        filename=filename,
        media_type="text/plain",
        content=content,
        max_upload_bytes=settings.max_upload_bytes,
    )
    document, version = build_stored_document(
        upload,
        document_id="doc-example-001",
        version_id="ver-example-001",
    )
    await repository.create_document(document, version)
    outcome = await pipeline.process(version.version_id, upload.content)
    print(outcome)
    await search.close()
```

Important details and limits:

- Migrations must be applied before persisting documents.
- `validate_submission` accepts only `text/plain` (strict UTF-8) and `application/pdf` (structurally valid, non-encrypted) within `AKSARA_MAX_UPLOAD_BYTES`; prepared filenames reject paths, traversal, control characters, and reserved device names.
- For PDF input, the parser uses Azure Document Intelligence `prebuilt-layout`; text uses the local plain-text parser. Live PDF extraction is not verified in this repository.
- `AzureSearchProvider.ensure_index` creates/verifies the index schema and identity; indexing verifies identity, embedding model/dimensions, and tokenizer configuration before writing.
- `IngestionPipeline.process` advances `stored -> processing -> indexed -> active` (or leaves a version `indexed` when it is not yet effective), with bounded retries and safe failure states. If the version has an expired `effective_to`, it stays `indexed`; there is no sweep that archives it.
- There is no queue, worker, storage port, or idempotency store yet: the caller supplies bytes, registers the stored document, and invokes the pipeline. Do not assume concurrent redelivery or HTTP idempotency semantics exist.
- This example requires live PostgreSQL and Azure resources and is not executed by the automated test suite. The [demo walkthrough](demo-walkthrough.md) shows the same production pipeline with deterministic test doubles for local reproduction.

## Wiring the Question Route

`create_app()` intentionally has no production composition root yet. To serve questions with real adapters, build `RagService` and pass it to `create_app()`; the JWT resolver is built automatically from `AUTH_ISSUER`/`AUTH_AUDIENCE` when configured:

```python
from fastapi import FastAPI

from aksara.config import get_settings
from aksara.generation.config import RagConfig
from aksara.generation.service import RagService
from aksara.main import create_app
from aksara.providers.azure_openai import AzureOpenAILLMProvider
from aksara.providers.azure_search import AzureSearchProvider
from aksara.providers.embeddings import AzureOpenAIEmbeddingProvider
from aksara.repositories.postgres import PostgresDocumentRepository

settings = get_settings()
repository = PostgresDocumentRepository.from_settings(settings)
embeddings = AzureOpenAIEmbeddingProvider.from_settings(settings)
search = AzureSearchProvider.from_settings(
    settings=settings,
    embedding_provider=embeddings,
)
llm = AzureOpenAILLMProvider.from_settings(settings)
service = RagService(
    search_provider=search,
    repository=repository,
    llm_provider=llm,
    config=RagConfig.from_settings(settings),
)

app: FastAPI = create_app(
    settings,
    rag_service=service,
    document_repository=repository,
)
```

Run it with `uv run uvicorn your_module:app` (for example save the wiring in a local module outside `src/`). Notes:

- Without this wiring, authenticated `POST /api/v1/questions` returns `503`; there is no development bypass.
- `create_app()` builds the JWT resolver only when `AUTH_ISSUER`/`AUTH_AUDIENCE` (or an injected resolver) are present. Missing identity settings keep protected routes fail-closed.
- `RagService` currently calls `SearchProvider.search` directly and re-checks evidence and citations through `DocumentRepository`; `RetrievalOrchestrator` exists and is tested but is not wired into the production question path (gap T-01 in the [MVP gap analysis](mvp-gap-analysis.md)).
- This wiring requires live Azure services, Entra identity configuration, and PostgreSQL; it was not executed in the verification environment. Use the [demo walkthrough](demo-walkthrough.md) for an offline deterministic run of the same route and service.

## Contract References

- [API contracts](../contracts/api-contracts.md)
- [Domain models](../contracts/domain-models.md)
- [Internal interfaces](../contracts/internal-interfaces.md)
- [Security specification](../specifications/security.md)
- [Demo walkthrough](demo-walkthrough.md)
- [Demo script output evidence](mvp-evidence.md#api-examples)
