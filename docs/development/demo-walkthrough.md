# MVP Demo Walkthrough

## Purpose and Honesty Statement

This walkthrough reproduces six MVP scenarios locally without Azure, PostgreSQL, Docker, network access, or paid model calls.

It exercises the real application modules for:

- intake validation and stored-record construction (`validate_submission`, `build_stored_document`);
- the ingestion pipeline (`IngestionPipeline` with the production plain-text parser, deterministic Thai-aware chunker, embedding batcher, and lifecycle updates);
- the RAG service (`RagService`: retrieval, evidence re-checks, context assembly, prompt construction, output parsing, citation validation, and abstention);
- the HTTP application (`create_app`: routing, bearer authentication middleware, request-ID middleware, error envelope, and document-status read policy).

Provider boundaries use deterministic test doubles from `tests/`:

| Boundary | Demo double | What it simulates |
|---|---|---|
| Repository | `tests.fakes.repository.MockDocumentRepository` | In-memory PostgreSQL document/version store |
| Embeddings | `tests.fakes.embeddings.MockEmbeddingProvider` | Deterministic vectors; no Azure OpenAI call |
| Search | `tests.integration.harness.InMemoryLexicalSearchProvider` | Lexical-overlap search with the read policy and effective-date filter; no vector search, reranking, or OData pushdown |
| LLM | `tests.integration.harness.EvidenceQuotingLLMProvider` | Deterministic `rag-v1` JSON that quotes supplied passages; no Azure OpenAI call |

**All results below are simulated deterministic-double results, not live Azure or production quality measurements.** There is no HTTP upload endpoint yet, so "upload" in these scenarios means the production Python intake, stored-document, and ingestion-pipeline path. The lexical search double cannot match Thai questions to English documents; scenario 3 documents that limitation instead of hiding it. See [Known limitations](mvp-limitations.md).

## Prerequisites

From the repository root, after following [Local Development](local-development.md):

```bash
uv sync --frozen
```

Save the script below as `/tmp/aksara_demo.py`, then run it from the repository root:

```bash
PYTHONPATH=.:src uv run --frozen python /tmp/aksara_demo.py
```

The script sets `LOG_LEVEL=CRITICAL` in its process so structured JSON logs from ingestion and requests do not obscure the demo output (the same log events are emitted in normal runs). `PYTHONPATH=.:src` makes the repository `tests/` helpers and `src/aksara` package importable from the checkout. The script uses a fixed business date (`2027-01-01`) so results are repeatable.

## Demo Script

```python
import asyncio
import json
import os

os.environ["LOG_LEVEL"] = "CRITICAL"
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from aksara.api.auth import AuthenticationError
from aksara.config import Settings
from aksara.domain.enums import Classification, DocumentLanguage
from aksara.domain.models import DocumentMetadata, UserContext
from aksara.generation.config import RagConfig
from aksara.generation.service import RagService
from aksara.ingestion.intake import build_stored_document, validate_submission
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionPipeline, IngestionSettings
from aksara.main import create_app
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.repository import MockDocumentRepository
from tests.integration.harness import (
    EvidenceQuotingLLMProvider,
    InMemoryLexicalSearchProvider,
)

TODAY = date(2027, 1, 1)
EMBEDDING_MODEL = "fake-embedding-v1"
EMBEDDING_DIMENSIONS = 8
FIXTURES = Path("tests/fixtures/documents")

repository = MockDocumentRepository()
search = InMemoryLexicalSearchProvider(today=TODAY)
embeddings = MockEmbeddingProvider(dimension=EMBEDDING_DIMENSIONS, model_id=EMBEDDING_MODEL)
llm = EvidenceQuotingLLMProvider()
pipeline = IngestionPipeline(
    parser=PlainTextDocumentParser(),
    embedding_provider=embeddings,
    repository=repository,
    search_provider=search,
    settings=IngestionSettings(
        embedding_model_id=EMBEDDING_MODEL,
        embedding_dimensions=EMBEDDING_DIMENSIONS,
    ),
)


async def ingest(
    document_id,
    version_id,
    content,
    filename,
    *,
    title,
    department,
    classification,
    language,
):
    upload = validate_submission(
        metadata=DocumentMetadata(
            title=title,
            owner="demo-owner",
            department=department,
            classification=classification,
            language=language,
            effective_from=date(2026, 1, 1),
            source_reference=f"synthetic-demo-{document_id}",
        ),
        filename=filename,
        media_type="text/plain",
        content=content,
    )
    document, version = build_stored_document(
        upload, document_id=document_id, version_id=version_id
    )
    await repository.create_document(document, version)
    return await pipeline.process(version_id, upload.content)


async def seed():
    details = []
    fixtures = [
        (
            "doc-demo-th",
            "ver-demo-th-1",
            "thai_policy.txt",
            "Synthetic Thai Leave Policy",
            DocumentLanguage.THAI,
        ),
        (
            "doc-demo-en",
            "ver-demo-en-1",
            "english_policy.txt",
            "Synthetic English Travel Policy",
            DocumentLanguage.ENGLISH,
        ),
        (
            "doc-demo-office",
            "ver-demo-office-1",
            "updated_v2.txt",
            "Synthetic Office Access Notice",
            DocumentLanguage.ENGLISH,
        ),
    ]
    for document_id, version_id, filename, title, language in fixtures:
        path = FIXTURES / filename
        outcome = await ingest(
            document_id,
            version_id,
            path.read_bytes(),
            path.name,
            title=title,
            department="operations",
            classification=Classification.INTERNAL,
            language=language,
        )
        details.append(
            {
                "version_id": outcome.version_id,
                "status": outcome.status.value,
                "chunks_indexed": outcome.chunks_indexed,
            }
        )
    restricted = (
        b"1 Disciplinary Procedure\n\n"
        b"Disciplinary investigation panels require three members and report findings within 30 working days.\n"
    )
    outcome = await ingest(
        "doc-demo-restricted",
        "ver-demo-restricted-1",
        restricted,
        "restricted_hr.txt",
        title="Synthetic Restricted HR Procedure",
        department="human-resources",
        classification=Classification.RESTRICTED,
        language=DocumentLanguage.ENGLISH,
    )
    details.append(
        {
            "version_id": outcome.version_id,
            "status": outcome.status.value,
            "chunks_indexed": outcome.chunks_indexed,
        }
    )
    return details


USERS = {
    "thai-token": UserContext(
        principal_id="demo-th-employee",
        roles=frozenset({"employee"}),
        department="operations",
    ),
    "english-token": UserContext(
        principal_id="demo-en-employee",
        roles=frozenset({"employee"}),
        department="operations",
    ),
    "hr-token": UserContext(
        principal_id="demo-hr-employee",
        roles=frozenset({"employee"}),
        department="human-resources",
    ),
    "hr-restricted-token": UserContext(
        principal_id="demo-hr-reader",
        roles=frozenset({"employee", "restricted_reader"}),
        department="human-resources",
    ),
}


async def resolve_user_context(token: str) -> UserContext:
    if token not in USERS:
        raise AuthenticationError("invalid token")
    return USERS[token]


def show(label, response):
    body = response.json()
    if isinstance(body, dict) and "error" in body:
        summary = body["error"]
    elif isinstance(body, dict) and "disposition" in body:
        summary = {
            key: body.get(key) for key in ("disposition", "language", "model_id", "prompt_version")
        }
        summary["citation_count"] = len(body["citations"])
        summary["citation_documents"] = sorted(
            {citation["document_id"] for citation in body["citations"]}
        )
        summary["text"] = body["text"][:160]
    elif isinstance(body, dict) and "document_id" in body:
        latest = body["latest_version"]
        summary = {
            "document_id": body["document_id"],
            "classification": body["metadata"]["classification"],
            "department": body["metadata"]["department"],
            "version": latest["version"],
            "status": latest["status"],
        }
    else:
        summary = body
    print(f"\n--- {label} ---")
    print(f"HTTP {response.status_code}; X-Request-ID: {response.headers.get('x-request-id')}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


async def main():
    print("Ingested demo documents:")
    print(json.dumps(await seed(), indent=2))

    service = RagService(
        search_provider=search,
        repository=repository,
        llm_provider=llm,
        config=RagConfig(llm_retry_base_seconds=0.0),
        today_provider=lambda: TODAY,
    )
    app = create_app(
        Settings(_env_file=None, app_env="test", log_level="CRITICAL"),
        rag_service=service,
        user_context_resolver=resolve_user_context,
        document_repository=repository,
    )
    client = TestClient(app)

    def ask(label, question, token):
        calls_before = len(llm.requests)
        response = client.post(
            "/api/v1/questions",
            json={"question": question},
            headers={"Authorization": f"Bearer {token}", "X-Request-ID": "demo-request"},
        )
        show(label, response)
        print(f"LLM calls this request: {len(llm.requests) - calls_before}")

    ask("1. Thai document / Thai question", "ต้องแจ้งหัวหน้างานเมื่อไรสำหรับการลาป่วย?", "thai-token")
    ask(
        "2. English document / English question",
        "How long do employees have to submit travel expense claims?",
        "english-token",
    )
    ask(
        "3. Cross-language question (Thai question over English travel policy)",
        "ผู้ขอเบิกค่าเดินทางต้องส่งเอกสารภายในกี่วัน?",
        "thai-token",
    )
    ask(
        "4. Multiple sources in one answer",
        "When does the office open on weekdays, and what is the travel claims deadline?",
        "english-token",
    )
    ask(
        "5. Unsupported question abstains",
        "What is the production database password?",
        "english-token",
    )
    ask(
        "6a. Restricted document question as non-reader",
        "What are the disciplinary panel requirements?",
        "hr-token",
    )
    ask(
        "6b. Restricted document question as restricted reader",
        "What are the disciplinary panel requirements?",
        "hr-restricted-token",
    )

    for label, token in [
        ("6c. Document status as operations user", "thai-token"),
        ("6d. Document status as HR non-reader", "hr-token"),
        ("6e. Document status as HR restricted reader", "hr-restricted-token"),
    ]:
        response = client.get(
            "/api/v1/documents/doc-demo-restricted",
            headers={"Authorization": f"Bearer {token}", "X-Request-ID": "demo-status"},
        )
        show(label, response)

    default_client = TestClient(
        create_app(Settings(_env_file=None, app_env="test", log_level="CRITICAL"))
    )
    show("Default app: health (anonymous)", default_client.get("/health"))
    show(
        "Default app: question without token",
        default_client.post("/api/v1/questions", json={"question": "hello"}),
    )
    show(
        "Default app: question with token but no RagService",
        default_client.post(
            "/api/v1/questions",
            json={"question": "hello"},
            headers={"Authorization": "Bearer token"},
        ),
    )


if __name__ == "__main__":
    asyncio.run(main())
```

## Scenario Results

The following outputs were captured from an actual run of the script on 2027-01-01 (Python 3.12.3, repository commit `917c8d2` base). The script prints a summary object rather than the full HTTP response and truncates each `text` value to its first 160 characters; the blocks below reproduce those exact summary outputs. All quoted statuses, dispositions, citation documents, and counts match the captured run.

### 1. Thai document and Thai question

The script ingests `tests/fixtures/documents/thai_policy.txt` with metadata language `th` and classification `Internal`, then asks:

> `ต้องแจ้งหัวหน้างานเมื่อไรสำหรับการลาป่วย?`

Actual result:

```text
HTTP 200; X-Request-ID: demo-request
{
  "disposition": "answered",
  "language": "th",
  "model_id": "fixture-grounded-llm-v1",
  "prompt_version": "rag-v1",
  "citation_count": 3,
  "citation_documents": [
    "doc-demo-th"
  ],
  "text": "1.2 ประเภทการลา\n\nลาป่วย ต้องแจ้งหัวหน้างานภายในวันที่เริ่มลา\nลากิจ ได้รับสิทธิ์ 5 วันต่อปี\nลาพักร้อน สะสมได้ไม่เกิน 15 วัน [C1] 1.3 การอนุมัติ\n\nคำขอลาต้องได้รับ"
}
LLM calls this request: 1
```

The ingestion run reported `ver-demo-th-1` as `active` with 4 chunks after 1 attempt. The answer cites only the Thai demo document; citations are mapped from retrieved chunks, and `language` is detected as `th`. With a live model, answer wording would differ; citation validation and abstention rules remain the production code.

### 2. English document and English question

The script ingests `tests/fixtures/documents/english_policy.txt` and asks:

> `How long do employees have to submit travel expense claims?`

Actual result:

```text
HTTP 200; X-Request-ID: demo-request
{
  "disposition": "answered",
  "language": "en",
  "model_id": "fixture-grounded-llm-v1",
  "prompt_version": "rag-v1",
  "citation_count": 2,
  "citation_documents": [
    "doc-demo-en"
  ],
  "text": "1 Purpose\n\nThis policy defines how employees claim reimbursable travel expenses. [C1] 3 Submission\n\nClaims must be submitted within 30 days of the trip end date"
}
LLM calls this request: 1
```

The pipeline reports `ver-demo-en-1` as `active` with 3 chunks. The retrieved policy text includes the 30-day submission rule and returns validated citations with section paths.

### 3. Cross-language question

The script asks a Thai question about the English travel policy:

> `ผู้ขอเบิกค่าเดินทางต้องส่งเอกสารภายในกี่วัน?`

Actual deterministic-double result:

```text
HTTP 200; X-Request-ID: demo-request
{
  "disposition": "answered",
  "language": "th",
  "model_id": "fixture-grounded-llm-v1",
  "prompt_version": "rag-v1",
  "citation_count": 1,
  "citation_documents": [
    "doc-demo-th"
  ],
  "text": "1.2 ประเภทการลา\n\nลาป่วย ต้องแจ้งหัวหน้างานภายในวันที่เริ่มลา\nลากิจ ได้รับสิทธิ์ 5 วันต่อปี\nลาพักร้อน สะสมได้ไม่เกิน 15 วัน [C1]"
}
LLM calls this request: 1
```

**This is a fixture limitation, not cross-language evidence.** The production retrieval design supports bilingual documents and queries through language metadata, Thai lexical normalization, and a multilingual embedding deployment used in hybrid Azure AI Search queries. Live cross-language retrieval has **not** been verified against Azure. The offline search double matches only lexical overlap (Thai character bigrams), so the Thai question matched the Thai leave-policy chunks instead of the English travel policy.

The committed smoke evaluation shows the same limitation for its cross-language cases. For example, these selected fields from inspection of `q-007` (Thai question, English gold document) are:

```bash
uv run python -m aksara.evaluation inspect \
  --dataset evaluation/datasets/aksara-golden-v1 \
  --report evaluation/reports/production-fixture-smoke-v1.json \
  --query-id q-007
```

```json
{
  "query_id": "q-007",
  "matched_gold_chunk_ids": [],
  "missing_gold_chunk_ids": ["chk-eval-en-valve-001-01"],
  "recall_at_5": 0.0,
  "mrr_at_10": 0.0
}
```

Treat cross-language support as `Implemented` in design and adapters but **unverified** until a live Azure evaluation run.

### 4. Question requiring multiple sources

The script ingests both the English travel policy and an office-access notice (`tests/fixtures/documents/updated_v2.txt`), then asks:

> `When does the office open on weekdays, and what is the travel claims deadline?`

Actual result:

```text
HTTP 200; X-Request-ID: demo-request
{
  "disposition": "answered",
  "language": "en",
  "model_id": "fixture-grounded-llm-v1",
  "prompt_version": "rag-v1",
  "citation_count": 2,
  "citation_documents": [
    "doc-demo-en",
    "doc-demo-office"
  ],
  "text": "1 Office Access\n\nThe operations office now opens at 07:30 and closes at 17:30 on weekdays. [C1] 1 Purpose\n\nThis policy defines how employees claim reimbursable "
}
LLM calls this request: 1
```

One answer cites two distinct source documents. Each citation carries its own `document_id`, `version_id`, `chunk_id`, title, and section path.

### 5. Unsupported question and abstention

The script asks:

> `What is the production database password?`

Actual result:

```text
HTTP 200; X-Request-ID: demo-request
{
  "disposition": "abstained",
  "language": "en",
  "model_id": "azure-openai/chat",
  "prompt_version": "rag-v1",
  "citation_count": 0,
  "citation_documents": [],
  "text": "The available documents do not cover that question. Contact the document owner for guidance."
}
LLM calls this request: 0
```

No evidence passes the retrieval threshold, so `RagService` abstains **without calling the LLM**. Abstentions carry no citations. The `model_id` is the configured fallback model identifier used for the abstention record.

### 6. Document access restrictions

The script ingests a synthetic `Restricted` document in the `human-resources` department. It defines four synthetic principals: an operations employee, an English-capable operations employee, an HR employee without the restricted role, and an HR restricted reader (role `restricted_reader`).

Questions about the restricted document:

```text
--- 6a. Restricted document question as non-reader ---
HTTP 200; X-Request-ID: demo-request
{
  "disposition": "abstained",
  "language": "en",
  "model_id": "azure-openai/chat",
  "prompt_version": "rag-v1",
  "citation_count": 0,
  "citation_documents": [],
  "text": "The available documents do not cover that question. Contact the document owner for guidance."
}
LLM calls this request: 0

--- 6b. Restricted document question as restricted reader ---
HTTP 200; X-Request-ID: demo-request
{
  "disposition": "answered",
  "language": "en",
  "model_id": "fixture-grounded-llm-v1",
  "prompt_version": "rag-v1",
  "citation_count": 1,
  "citation_documents": [
    "doc-demo-restricted"
  ],
  "text": "1 Disciplinary Procedure\n\nDisciplinary investigation panels require three members and report findings within 30 working days. [C1]"
}
LLM calls this request: 1
```

Document status endpoint results:

```text
--- 6c. Document status as operations user ---
HTTP 404; X-Request-ID: demo-status
{
  "code": "not_found",
  "message": "Resource not found.",
  "request_id": "demo-status",
  "details": []
}

--- 6d. Document status as HR non-reader ---
HTTP 404; X-Request-ID: demo-status
{
  "code": "not_found",
  "message": "Resource not found.",
  "request_id": "demo-status",
  "details": []
}

--- 6e. Document status as HR restricted reader ---
HTTP 200; X-Request-ID: demo-status
{
  "document_id": "doc-demo-restricted",
  "classification": "Restricted",
  "department": "human-resources",
  "version": 1,
  "status": "active"
}
```

The read matrix is deny-by-default: the HR employee matches the department but lacks the restricted-reader role or group, so the unauthorized query retrieves nothing and the status endpoint returns the same non-revealing `404` as for an unknown document. The status endpoint response and question path use the production read-policy checks. Note that the demo's search double supplies its own filter oracle mirroring the policy; in production, AzureSearchProvider compiles the same policy into the search filter and EvidenceGuard/citation checks re-verify against the repository.

## Default Application Behavior

At the end, the script runs the default `create_app()` without injected services to show fail-closed behavior:

```text
--- Default app: health (anonymous) ---
HTTP 200; X-Request-ID: 93a57e14e4e94e9aad9762886a3844b8
{
  "status": "ok",
  "service": "aksara",
  "environment": "test",
  "version": "0.1.0"
}

--- Default app: question without token ---
HTTP 401; X-Request-ID: bb832ce18a174189a20a47c027ce160f
{
  "code": "unauthorized",
  "message": "Authentication is required.",
  "request_id": "bb832ce18a174189a20a47c027ce160f",
  "details": []
}

--- Default app: question with token but no RagService ---
HTTP 503; X-Request-ID: aa4c7764ea5345d6ad8fe9c09bda1db6
{
  "code": "dependency_unavailable",
  "message": "A required dependency is unavailable.",
  "request_id": "aa4c7764ea5345d6ad8fe9c09bda1db6",
  "details": []
}
```

These responses illustrate that authentication runs before request validation and that the default application intentionally fails closed until a JWT resolver and `RagService` are configured.

## Evaluation CLI Alternative

The committed evaluation report covers similar scenarios with pinned golden queries (`q-001`–`q-016` quality, `sec-001`–`sec-008` security):

| Demo scenario | Related evaluation records |
|---|---|
| Thai document/question | `q-001`, `q-002`, `q-003`, `q-010` |
| English document/question | `q-004`, `q-005`, `q-006`, `q-011`, `q-012` |
| Cross-language | `q-007`, `q-008`, `q-009` (fixture double misses gold for `q-007`, `q-008`) |
| Multiple sources | `q-003` (two chunks), `q-006` (two documents) |
| Abstention | `q-014` (ambiguous), `q-015`, `q-016` (no supporting evidence) |
| Access restrictions | `sec-001`–`sec-006` |

`replay` recomputes metrics from already-captured report observations; it does not execute retrieval. Use the script above to execute the production orchestration locally, and use the [API usage guide](api-usage.md) for real provider wiring. Evaluation commands and metric definitions are in the [MVP evaluation report](../evaluation/mvp-evaluation-report.md).

## Demo Limitations

- Provider doubles only: no Azure OpenAI, Azure Search, Document Intelligence, Entra, or PostgreSQL call.
- No HTTP upload route; ingestion is invoked through the Python pipeline with bytes supplied by the caller.
- Only UTF-8 TXT fixtures are ingested; PDF parsing with Azure Document Intelligence is not exercised.
- The search double uses lexical overlap; it does not measure vector retrieval, semantic reranking, or cross-language quality.
- Fixed synthetic date (`2027-01-01`), synthetic documents, and synthetic identities only.
- Not a release-gate evaluation, load test, or production readiness demonstration.

## Cleanup

```bash
rm -f /tmp/aksara_demo.py
```

## Related Documents

- [API usage](api-usage.md)
- [Local development](local-development.md)
- [MVP evidence](mvp-evidence.md)
- [Known limitations](mvp-limitations.md)
- [MVP evaluation report](../evaluation/mvp-evaluation-report.md)
