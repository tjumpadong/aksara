import asyncio
from collections.abc import Sequence
from datetime import date

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import SearchResult, UserContext
from aksara.generation.authorization import is_document_authorized
from aksara.generation.config import RagConfig
from aksara.generation.evidence import Authorizer
from aksara.generation.service import RagService
from aksara.generation.usage import RagOutcome
from aksara.interfaces.llm import LLMProvider
from aksara.interfaces.search import SearchProvider
from tests.fakes.repository import MockDocumentRepository
from tests.support.builders import (
    make_document_for_version,
    make_document_version,
    make_user_context,
)

FIXED_TODAY = date(2026, 12, 16)


async def register_results(
    repository: MockDocumentRepository,
    results: Sequence[SearchResult],
) -> None:
    for result in results:
        existing_version = await repository.get_version(result.chunk.version_id)
        if existing_version is not None:
            continue
        version = make_document_version(
            version_id=result.chunk.version_id,
            document_id=result.chunk.document_id,
            version=result.chunk.version,
            status=DocumentStatus.ACTIVE,
            metadata=result.document_metadata,
        )
        existing_document = await repository.get_document(result.chunk.document_id)
        if existing_document is None:
            await repository.create_document(make_document_for_version(version), version)
        else:
            await repository.create_version(version)


def test_config() -> RagConfig:
    return RagConfig(llm_retry_base_seconds=0.0)


def build_service(
    *,
    search_provider: SearchProvider,
    repository: MockDocumentRepository,
    llm_provider: LLMProvider,
    config: RagConfig | None = None,
    authorizer: Authorizer = is_document_authorized,
    today: date = FIXED_TODAY,
) -> RagService:
    return RagService(
        search_provider=search_provider,
        repository=repository,
        llm_provider=llm_provider,
        config=config or test_config(),
        authorizer=authorizer,
        today_provider=lambda: today,
    )


def default_user() -> UserContext:
    return make_user_context(department="operations")


def setup_repository(results: Sequence[SearchResult]) -> MockDocumentRepository:
    repository = MockDocumentRepository()
    asyncio.run(register_results(repository, results))
    return repository


def answer_question(
    service: RagService,
    question: str,
    *,
    user: UserContext | None = None,
    request_id: str | None = None,
) -> RagOutcome:
    return asyncio.run(
        service.answer_question(
            question,
            user or default_user(),
            request_id=request_id,
        )
    )
