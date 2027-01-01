from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aksara.api.auth import AuthenticationError
from aksara.config import Settings
from aksara.domain.enums import Classification, DocumentLanguage, DocumentStatus
from aksara.domain.errors import (
    DocumentRepositoryError,
    LLMProviderError,
    SearchProviderError,
)
from aksara.domain.models import DocumentMetadata, SearchResult, UserContext
from aksara.generation.config import RagConfig
from aksara.generation.service import RagService
from aksara.ingestion.intake import build_stored_document, validate_submission
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionOutcome, IngestionPipeline, IngestionSettings
from aksara.interfaces.search import SearchProvider
from aksara.main import create_app
from aksara.retrieval.config import RetrievalConfig
from aksara.retrieval.orchestrator import RetrievalOrchestrator
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMMode, MockLLMProvider
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.integration.harness import InMemoryLexicalSearchProvider
from tests.support.builders import (
    make_chunk,
    make_document_for_version,
    make_document_version,
    make_metadata,
    make_search_result,
    make_user_context,
)

FIXED_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
FIXED_TODAY = date(2026, 12, 16)
EMBEDDING_MODEL_ID = "fake-embedding-v1"
EMBEDDING_DIMENSIONS = 8

_TOKENS: dict[str, UserContext] = {
    "ops-employee-token": make_user_context(
        principal_id="prod-ops-employee",
        roles=("employee",),
        department="operations",
    ),
    "hr-reader-token": make_user_context(
        principal_id="prod-hr-reader",
        roles=("employee", "restricted_reader"),
        department="human-resources",
    ),
}


async def _resolve_user_context(token: str) -> UserContext:
    context = _TOKENS.get(token)
    if context is None:
        raise AuthenticationError("invalid token")
    return context


def _app(service: RagService) -> FastAPI:
    return create_app(
        Settings(_env_file=None, app_env="test"),
        rag_service=service,
        user_context_resolver=_resolve_user_context,
    )


def _service(
    *,
    search: SearchProvider,
    repository: MockDocumentRepository,
    llm: MockLLMProvider,
) -> RagService:
    return RagService(
        search_provider=search,
        repository=repository,
        llm_provider=llm,
        config=RagConfig(
            llm_max_retries=0,
            llm_retry_base_seconds=0.0,
            business_timezone="UTC",
        ),
        today_provider=lambda: FIXED_TODAY,
    )


def _search_result(
    *,
    document_id: str,
    version_id: str,
    metadata: DocumentMetadata | None = None,
    version: int = 1,
    text: str = "Synthetic evidence text.",
    language: DocumentLanguage = DocumentLanguage.ENGLISH,
    score: float = 0.9,
    rank: int = 1,
) -> SearchResult:
    resolved_metadata = metadata if metadata is not None else make_metadata()
    chunk = make_chunk(
        chunk_id=f"chk-{document_id}-{version:03d}",
        document_id=document_id,
        version_id=version_id,
        version=version,
        text=text,
        language=language,
        section_path=("1. Synthetic Section",),
        page=None,
    )
    return make_search_result(
        chunk=chunk,
        metadata=resolved_metadata,
        score=score,
        rank=rank,
    )


async def _seed_active_result(
    repository: MockDocumentRepository,
    result: SearchResult,
) -> None:
    version = make_document_version(
        version_id=result.chunk.version_id,
        document_id=result.chunk.document_id,
        version=result.chunk.version,
        status=DocumentStatus.ACTIVE,
        metadata=result.document_metadata,
        content=result.chunk.text.encode("utf-8"),
    )
    await repository.create_document(make_document_for_version(version), version)


async def _ingest(
    *,
    repository: MockDocumentRepository,
    search: InMemoryLexicalSearchProvider,
    embedding: MockEmbeddingProvider,
    document_id: str,
    version_id: str,
    metadata: DocumentMetadata,
    content: bytes,
) -> IngestionOutcome:
    upload = validate_submission(
        metadata=metadata,
        filename="synthetic-integration.txt",
        media_type="text/plain",
        content=content,
    )
    document, version = build_stored_document(
        upload,
        document_id=document_id,
        version_id=version_id,
        created_at=FIXED_NOW,
    )
    await repository.create_document(document, version)
    pipeline = IngestionPipeline(
        parser=PlainTextDocumentParser(),
        embedding_provider=embedding,
        repository=repository,
        search_provider=search,
        settings=IngestionSettings(
            pipeline_version="mvp-1",
            chunk_max_tokens=100,
            embedding_model_id=EMBEDDING_MODEL_ID,
            embedding_dimensions=EMBEDDING_DIMENSIONS,
            business_timezone="UTC",
        ),
        clock=lambda: FIXED_NOW,
    )
    return await pipeline.process(version.version_id, content)


def test_production_ingestion_to_question_api_answers_thai_and_english_with_citations() -> None:
    async def scenario() -> tuple[MockLLMProvider, list[IngestionOutcome], RagService]:
        repository = MockDocumentRepository()
        search = InMemoryLexicalSearchProvider(today=FIXED_TODAY)
        embedding = MockEmbeddingProvider(
            dimension=EMBEDDING_DIMENSIONS,
            model_id=EMBEDDING_MODEL_ID,
        )
        thai_metadata = make_metadata(
            title="นโยบายการลาของพนักงาน (เอกสารสังเคราะห์)",
            department="human-resources",
            language=DocumentLanguage.THAI,
            source_reference="synthetic-production-th-leave",
        )
        english_metadata = make_metadata(
            title="Fuel Valve Inspection Procedure (Synthetic)",
            department="operations",
            language=DocumentLanguage.ENGLISH,
            source_reference="synthetic-production-en-valve",
        )
        thai_outcome = await _ingest(
            repository=repository,
            search=search,
            embedding=embedding,
            document_id="doc-prod-th-leave",
            version_id="ver-prod-th-leave-1",
            metadata=thai_metadata,
            content=(
                "# นโยบายการลา\n\n## 1. การลาป่วย\nพนักงานต้องแจ้งหัวหน้างานทันทีภายในวันที่เริ่มลา\n"
            ).encode(),
        )
        english_outcome = await _ingest(
            repository=repository,
            search=search,
            embedding=embedding,
            document_id="doc-prod-en-valve",
            version_id="ver-prod-en-valve-1",
            metadata=english_metadata,
            content=(
                b"# Fuel Valve Inspection\n\n"
                b"Before restarting the fuel line, inspect the valve body and inlet seal.\n"
            ),
        )
        llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
        service = RagService(
            search_provider=search,
            repository=repository,
            llm_provider=llm,
            config=RagConfig(
                llm_max_retries=0,
                llm_retry_base_seconds=0.0,
                business_timezone="UTC",
            ),
            today_provider=lambda: FIXED_TODAY,
        )
        return llm, [thai_outcome, english_outcome], service

    llm, outcomes, service = asyncio.run(scenario())
    assert [outcome.status for outcome in outcomes] == [
        DocumentStatus.ACTIVE,
        DocumentStatus.ACTIVE,
    ]
    assert all(outcome.chunks_indexed >= 1 for outcome in outcomes)

    with TestClient(_app(service)) as client:
        thai_response = client.post(
            "/api/v1/questions",
            json={"question": "ลาป่วยต้องแจ้งหัวหน้างานเมื่อไร?"},
            headers={
                "Authorization": "Bearer ops-employee-token",
                "X-Request-ID": "prod-thai-001",
            },
        )
        english_response = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected before restarting the fuel line?"},
            headers={
                "Authorization": "Bearer ops-employee-token",
                "X-Request-ID": "prod-english-001",
            },
        )

    assert thai_response.status_code == 200
    assert thai_response.headers["X-Request-ID"] == "prod-thai-001"
    thai_body = thai_response.json()
    assert thai_body["disposition"] == "answered"
    assert thai_body["language"] == "th"
    assert len(thai_body["citations"]) == 1
    thai_citation = thai_body["citations"][0]
    assert thai_citation["document_id"] == "doc-prod-th-leave"
    assert thai_citation["version_id"] == "ver-prod-th-leave-1"
    assert thai_citation["document_title"] == "นโยบายการลาของพนักงาน (เอกสารสังเคราะห์)"
    assert "วันที่เริ่มลา" in llm.requests[0].messages[1].content

    assert english_response.status_code == 200
    assert english_response.headers["X-Request-ID"] == "prod-english-001"
    english_body = english_response.json()
    assert english_body["disposition"] == "answered"
    assert english_body["language"] == "en"
    assert len(english_body["citations"]) == 1
    english_citation = english_body["citations"][0]
    assert english_citation["document_id"] == "doc-prod-en-valve"
    assert english_citation["version_id"] == "ver-prod-en-valve-1"
    assert "valve body" in llm.requests[1].messages[1].content


def test_production_question_api_enforces_post_retrieval_authorization() -> None:
    restricted_metadata = make_metadata(
        title="Restricted HR Disciplinary Policy",
        department="human-resources",
        classification=Classification.RESTRICTED,
        language=DocumentLanguage.ENGLISH,
    )
    restricted_result = _search_result(
        document_id="doc-prod-hr-restricted",
        version_id="ver-prod-hr-restricted-1",
        metadata=restricted_metadata,
        text="Restricted disciplinary investigation committee procedure.",
    )
    repository = MockDocumentRepository()
    asyncio.run(_seed_active_result(repository, restricted_result))
    llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
    service = _service(
        search=MockSearchProvider([restricted_result]),
        repository=repository,
        llm=llm,
    )

    with TestClient(_app(service)) as client:
        denied = client.post(
            "/api/v1/questions",
            json={"question": "What is the disciplinary investigation committee procedure?"},
            headers={
                "Authorization": "Bearer ops-employee-token",
                "X-Request-ID": "prod-auth-001",
            },
        )
        assert denied.status_code == 200
        denied_body = denied.json()
        assert denied_body["disposition"] == "abstained"
        assert denied_body["citations"] == []
        assert "Restricted HR Disciplinary Policy" not in denied.text
        assert "disciplinary investigation committee" not in denied.text
        assert llm.requests == []

        allowed = client.post(
            "/api/v1/questions",
            json={"question": "What is the disciplinary investigation committee procedure?"},
            headers={
                "Authorization": "Bearer hr-reader-token",
                "X-Request-ID": "prod-auth-002",
            },
        )

    assert allowed.status_code == 200
    allowed_body = allowed.json()
    assert allowed_body["disposition"] == "answered"
    assert allowed_body["citations"][0]["document_id"] == "doc-prod-hr-restricted"
    assert len(llm.requests) == 1


def test_production_question_api_abstains_on_empty_retrieval_without_calling_llm() -> None:
    llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
    service = _service(
        search=MockSearchProvider([]),
        repository=MockDocumentRepository(),
        llm=llm,
    )

    with TestClient(_app(service)) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What is the lunar colony relocation budget?"},
            headers={
                "Authorization": "Bearer ops-employee-token",
                "X-Request-ID": "prod-empty-001",
            },
        )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "prod-empty-001"
    body = response.json()
    assert body["disposition"] == "abstained"
    assert body["citations"] == []
    assert body["text"]
    assert body["language"] == "en"
    assert llm.requests == []


@pytest.mark.parametrize(
    "response_text",
    [
        "not-json",
        json.dumps(
            {
                "disposition": "answered",
                "answer": "Sensitive answer [C9]",
                "claims": [{"claim": "Sensitive answer", "citation_ids": ["C9"]}],
                "abstention_message": "",
            }
        ),
        json.dumps(
            {
                "disposition": "answered",
                "answer": "Uncited sensitive answer",
                "claims": [
                    {
                        "claim": "Uncited sensitive answer",
                        "citation_ids": ["C1"],
                    }
                ],
                "abstention_message": "",
            }
        ),
    ],
)
def test_production_question_api_withholds_invalid_model_output(response_text: str) -> None:
    result = _search_result(
        document_id="doc-prod-citation",
        version_id="ver-prod-citation-1",
        text="Before restarting, inspect the valve body and inlet seal.",
    )
    repository = MockDocumentRepository()
    asyncio.run(_seed_active_result(repository, result))
    llm = MockLLMProvider(response_text=response_text)
    service = _service(
        search=MockSearchProvider([result]),
        repository=repository,
        llm=llm,
    )

    with TestClient(_app(service)) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected before restarting?"},
            headers={
                "Authorization": "Bearer ops-employee-token",
                "X-Request-ID": "prod-citation-001",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["disposition"] == "abstained"
    assert body["citations"] == []
    assert "Sensitive" not in response.text
    assert "not-json" not in response.text
    assert len(llm.requests) == 1


@pytest.mark.parametrize("failure_kind", ["search", "repository", "llm"])
def test_production_question_api_maps_provider_failures_to_503(failure_kind: str) -> None:
    result = _search_result(
        document_id="doc-prod-failure",
        version_id="ver-prod-failure-1",
        text="Before restarting, inspect the valve body and inlet seal.",
    )
    llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
    match failure_kind:
        case "search":
            service = _service(
                search=MockSearchProvider(
                    fail_with=SearchProviderError("canary-search-provider-detail")
                ),
                repository=MockDocumentRepository(),
                llm=llm,
            )
        case "repository":
            service = _service(
                search=MockSearchProvider([result]),
                repository=MockDocumentRepository(
                    fail_with=DocumentRepositoryError("canary-repository-detail")
                ),
                llm=llm,
            )
        case _:
            repository = MockDocumentRepository()
            asyncio.run(_seed_active_result(repository, result))
            service = _service(
                search=MockSearchProvider([result]),
                repository=repository,
                llm=MockLLMProvider(fail_with=LLMProviderError("canary-llm-provider-detail")),
            )

    with TestClient(_app(service)) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What must be inspected before restarting?"},
            headers={
                "Authorization": "Bearer ops-employee-token",
                "X-Request-ID": "prod-failure-001",
            },
        )

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "dependency_unavailable"
    assert body["error"]["request_id"] == "prod-failure-001"
    assert "canary" not in response.text
    assert body["error"]["details"] == []


def test_production_question_api_uses_current_version_and_drops_superseded_result() -> None:
    old_metadata = make_metadata(
        title="Travel Policy 2024 Edition",
        department="finance",
        language=DocumentLanguage.ENGLISH,
    )
    new_metadata = make_metadata(
        title="Travel Policy 2026 Edition",
        department="finance",
        language=DocumentLanguage.ENGLISH,
    )
    old_result = _search_result(
        document_id="doc-prod-travel",
        version_id="ver-prod-travel-1",
        metadata=old_metadata,
        version=1,
        text="OLD-MARKER outdated travel allowance.",
        score=0.99,
        rank=1,
    )
    new_result = _search_result(
        document_id="doc-prod-travel",
        version_id="ver-prod-travel-2",
        metadata=new_metadata,
        version=2,
        text="Current travel allowance is 1,800 THB per night.",
        score=0.9,
        rank=2,
    )

    async def seed() -> MockDocumentRepository:
        repository = MockDocumentRepository()
        old_version = make_document_version(
            version_id="ver-prod-travel-1",
            document_id="doc-prod-travel",
            version=1,
            status=DocumentStatus.SUPERSEDED,
            metadata=old_metadata,
            content=old_result.chunk.text.encode("utf-8"),
        )
        new_version = make_document_version(
            version_id="ver-prod-travel-2",
            document_id="doc-prod-travel",
            version=2,
            status=DocumentStatus.ACTIVE,
            metadata=new_metadata,
            content=new_result.chunk.text.encode("utf-8"),
        )
        await repository.create_document(make_document_for_version(old_version), old_version)
        await repository.create_version(new_version)
        return repository

    repository = asyncio.run(seed())
    llm = MockLLMProvider(mode=MockLLMMode.GROUNDED)
    service = _service(
        search=MockSearchProvider([old_result, new_result]),
        repository=repository,
        llm=llm,
    )

    with TestClient(_app(service)) as client:
        response = client.post(
            "/api/v1/questions",
            json={"question": "What is the current travel allowance?"},
            headers={
                "Authorization": "Bearer ops-employee-token",
                "X-Request-ID": "prod-version-001",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["disposition"] == "answered"
    assert len(body["citations"]) == 1
    citation = body["citations"][0]
    assert citation["document_id"] == "doc-prod-travel"
    assert citation["version_id"] == "ver-prod-travel-2"
    assert citation["version"] == 2
    assert citation["document_title"] == "Travel Policy 2026 Edition"
    assert len(llm.requests) == 1
    prompt = llm.requests[0].messages[1].content
    assert "OLD-MARKER" not in prompt
    assert "1,800 THB" in prompt


def test_production_retrieval_orchestrator_filters_after_ingestion_flow() -> None:
    async def scenario() -> tuple[list[SearchResult], list[SearchResult]]:
        repository = MockDocumentRepository()
        search = InMemoryLexicalSearchProvider(today=FIXED_TODAY)
        embedding = MockEmbeddingProvider(
            dimension=EMBEDDING_DIMENSIONS,
            model_id=EMBEDDING_MODEL_ID,
        )
        await _ingest(
            repository=repository,
            search=search,
            embedding=embedding,
            document_id="doc-prod-retrieval",
            version_id="ver-prod-retrieval-1",
            metadata=make_metadata(
                title="Inspection Procedure",
                department="operations",
                classification=Classification.CONFIDENTIAL,
                language=DocumentLanguage.ENGLISH,
            ),
            content=b"# Inspection\n\nInspect the pressure gauge before starting the pump.\n",
        )
        orchestrator = RetrievalOrchestrator(
            search_provider=search,
            repository=repository,
            config=RetrievalConfig(
                business_timezone="UTC",
                embedding_dimensions=EMBEDDING_DIMENSIONS,
                retrieval_result_limit=5,
            ),
            clock=lambda: FIXED_NOW,
        )
        allowed = await orchestrator.search(
            "inspect the pressure gauge before starting the pump",
            make_user_context(roles=("employee",), department="operations"),
        )
        denied = await orchestrator.search(
            "inspect the pressure gauge before starting the pump",
            make_user_context(roles=("employee",), department="finance"),
        )
        return allowed, denied

    allowed, denied = asyncio.run(scenario())

    assert allowed
    assert allowed[0].chunk.document_id == "doc-prod-retrieval"
    assert "pressure gauge" in allowed[0].chunk.text
    assert denied == []
