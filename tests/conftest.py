from pathlib import Path

import pytest

from aksara.domain.models import DocumentChunk, SearchResult
from tests.support.fixtures import (
    load_chunks,
    load_document_fixture,
    load_embeddings,
    load_search_case,
)
from tests.support.models import (
    DocumentFixture,
    EmbeddingFixture,
    SearchCaseFixture,
)
from tests.support.temp_data import TempDataSource


@pytest.fixture
def thai_document() -> DocumentFixture:
    return load_document_fixture("thai_policy")


@pytest.fixture
def english_document() -> DocumentFixture:
    return load_document_fixture("english_policy")


@pytest.fixture
def mixed_document() -> DocumentFixture:
    return load_document_fixture("mixed_procedure")


@pytest.fixture
def table_document() -> DocumentFixture:
    return load_document_fixture("structured_tables")


@pytest.fixture
def empty_document() -> DocumentFixture:
    return load_document_fixture("empty_document")


@pytest.fixture
def malformed_document() -> DocumentFixture:
    return load_document_fixture("malformed_pdf")


@pytest.fixture
def superseded_document() -> DocumentFixture:
    return load_document_fixture("superseded_policy_v1")


@pytest.fixture
def updated_document() -> DocumentFixture:
    return load_document_fixture("updated_policy_v2")


@pytest.fixture
def sample_chunks() -> tuple[DocumentChunk, ...]:
    return load_chunks()


@pytest.fixture
def embedding_fixture() -> EmbeddingFixture:
    return load_embeddings()


@pytest.fixture
def ranked_search_case() -> SearchCaseFixture:
    return load_search_case("ranked_results")


@pytest.fixture
def missing_evidence_case() -> SearchCaseFixture:
    return load_search_case("missing_evidence")


@pytest.fixture
def insufficient_evidence_case() -> SearchCaseFixture:
    return load_search_case("insufficient_evidence")


@pytest.fixture
def sample_results(ranked_search_case: SearchCaseFixture) -> tuple[SearchResult, ...]:
    return ranked_search_case.results


@pytest.fixture
def temp_fixture_store(tmp_path: Path) -> TempDataSource:
    return TempDataSource(tmp_path / "aksara-test-data")
