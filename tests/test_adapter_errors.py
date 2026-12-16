import asyncio

import pytest

from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.interfaces.parser import ParseRequest
from aksara.interfaces.search import SearchQuery
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.llm import MockLLMProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.fakes.search import MockSearchProvider
from tests.support.builders import (
    make_document_for_version,
    make_document_version,
    make_indexed_chunk,
    make_llm_request,
    make_search_result,
    make_user_context,
)
from tests.support.errors import (
    AksaraError,
    CitationValidationError,
    DocumentParsingError,
    DocumentRepositoryError,
    DuplicateDocumentVersionError,
    EmbeddingProviderError,
    EmptyDocumentError,
    LLMProviderError,
    MalformedDocumentError,
    SearchProviderError,
    UnauthorizedCitationError,
    UnknownCitationError,
    UnsupportedDocumentFormatError,
)


def test_repository_failure_propagates_typed_error() -> None:
    error = DocumentRepositoryError("simulated repository outage")
    repository = MockDocumentRepository(fail_with=error)
    version = make_document_version(status=DocumentStatus.STORED)
    document = make_document_for_version(version)

    with pytest.raises(DocumentRepositoryError) as first:
        asyncio.run(repository.create_document(document, version))
    assert first.value is error
    assert first.value.code == "repository_unavailable"

    with pytest.raises(DocumentRepositoryError):
        asyncio.run(repository.create_version(version))
    with pytest.raises(DocumentRepositoryError):
        asyncio.run(repository.get_document("doc-test-001"))
    with pytest.raises(DocumentRepositoryError):
        asyncio.run(repository.get_version("ver-test-001"))
    with pytest.raises(DocumentRepositoryError):
        asyncio.run(repository.get_latest_version("doc-test-001"))
    with pytest.raises(DocumentRepositoryError):
        asyncio.run(
            repository.update_version_status(
                "ver-test-001",
                DocumentStatus.FAILED,
            )
        )


def test_parser_failure_propagates_typed_error() -> None:
    error = DocumentParsingError("simulated parser outage")
    parser = MockDocumentParser(fail_with=error)
    request = ParseRequest(content=b"text", format=DocumentFormat.TEXT)

    with pytest.raises(DocumentParsingError) as raised:
        asyncio.run(parser.parse(request))

    assert raised.value is error
    assert raised.value.code == "parser_error"


def test_embedding_failure_propagates_typed_error() -> None:
    error = EmbeddingProviderError("simulated embedding outage")
    provider = MockEmbeddingProvider(fail_with=error)

    with pytest.raises(EmbeddingProviderError) as raised:
        asyncio.run(provider.embed(["synthetic text"]))

    assert raised.value is error
    assert raised.value.code == "embedding_provider_unavailable"
    assert provider.requests == [("synthetic text",)]


def test_search_failure_propagates_typed_error() -> None:
    error = SearchProviderError("simulated search outage")
    provider = MockSearchProvider(fail_with=error)
    result = make_search_result()
    indexed = make_indexed_chunk(result.chunk, result.document_metadata, [0.5, 0.5, 0.5, 0.5])
    query = SearchQuery(
        query="synthetic query",
        user_context=make_user_context(),
        limit=5,
    )

    with pytest.raises(SearchProviderError) as index_error:
        asyncio.run(provider.index_chunks([indexed]))
    assert index_error.value is error
    assert index_error.value.code == "search_provider_unavailable"
    assert provider.indexed_chunks == ()

    with pytest.raises(SearchProviderError) as search_error:
        asyncio.run(provider.search(query))
    assert search_error.value is error
    assert provider.queries == [query]


def test_llm_failure_propagates_typed_error() -> None:
    error = LLMProviderError("simulated LLM outage")
    provider = MockLLMProvider(fail_with=error)
    request = make_llm_request("What is the policy?")

    with pytest.raises(LLMProviderError) as raised:
        asyncio.run(provider.generate(request))

    assert raised.value is error
    assert raised.value.code == "llm_provider_unavailable"
    assert provider.requests == [request]


@pytest.mark.parametrize(
    ("error_type", "expected_code"),
    [
        (AksaraError, "internal_error"),
        (CitationValidationError, "citation_validation_failed"),
        (DocumentParsingError, "parser_error"),
        (UnsupportedDocumentFormatError, "unsupported_document_format"),
        (MalformedDocumentError, "malformed_document"),
        (EmptyDocumentError, "empty_document"),
        (DocumentRepositoryError, "repository_unavailable"),
        (DuplicateDocumentVersionError, "duplicate_document_version"),
        (EmbeddingProviderError, "embedding_provider_unavailable"),
        (SearchProviderError, "search_provider_unavailable"),
        (LLMProviderError, "llm_provider_unavailable"),
        (UnknownCitationError, "unknown_citation"),
        (UnauthorizedCitationError, "unauthorized_citation"),
    ],
)
def test_typed_errors_expose_stable_codes(
    error_type: type[AksaraError],
    expected_code: str,
) -> None:
    error = error_type("synthetic failure")

    assert error.code == expected_code
    assert error.message == "synthetic failure"
