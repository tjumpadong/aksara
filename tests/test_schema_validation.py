from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from aksara.domain.enums import AnswerDisposition, DocumentLanguage, DocumentStatus
from aksara.domain.models import (
    Answer,
    Citation,
    DocumentChunk,
    DocumentMetadata,
    DocumentVersion,
    RetrievedContext,
)
from aksara.interfaces.embeddings import EmbeddingResult
from aksara.interfaces.parser import ParseRequest
from tests.support.builders import (
    make_chunk,
    make_chunking_request,
    make_document_version,
    make_metadata,
    make_search_result,
)
from tests.support.fixtures import load_all_document_fixtures


def _make_citation(*, citation_id: str = "C1") -> Citation:
    return Citation(
        citation_id=citation_id,
        document_id="doc-test-001",
        version_id="ver-test-001",
        version=1,
        chunk_id="chunk-test-001",
        document_title="Synthetic Test Policy",
        section_path=["Synthetic Test Policy"],
        page=1,
        effective_from=date(2026, 1, 1),
        deep_link=None,
    )


def test_document_catalog_fixtures_validate_with_language_coverage() -> None:
    fixtures = load_all_document_fixtures()

    assert len(fixtures) == 10
    assert {fixture.version.metadata.language for fixture in fixtures} == {
        DocumentLanguage.THAI,
        DocumentLanguage.ENGLISH,
        DocumentLanguage.MIXED,
    }
    assert len({fixture.version.version_id for fixture in fixtures}) == len(fixtures)


def test_document_metadata_rejects_unknown_fields() -> None:
    payload = make_metadata().model_dump()
    payload["unexpected"] = "value"

    with pytest.raises(ValidationError):
        DocumentMetadata.model_validate(payload)


def test_document_metadata_rejects_effective_end_before_start() -> None:
    with pytest.raises(ValidationError):
        make_metadata(
            effective_from=date(2026, 2, 1),
            effective_to=date(2026, 1, 31),
        )


def test_document_version_rejects_invalid_content_hash() -> None:
    with pytest.raises(ValidationError):
        make_document_version(content_hash="not-a-sha256")

    with pytest.raises(ValidationError):
        make_document_version(content_hash="A" * 64)


def test_document_chunk_rejects_inverted_offsets() -> None:
    with pytest.raises(ValidationError):
        make_chunk(start_offset=10, end_offset=5)


def test_document_chunk_requires_provenance_fields() -> None:
    base = make_chunk().model_dump()
    for required_field in ("version_id", "pipeline_version"):
        payload = dict(base)
        payload.pop(required_field)
        with pytest.raises(ValidationError):
            DocumentChunk.model_validate(payload)


def test_search_result_rejects_non_positive_rank() -> None:
    with pytest.raises(ValidationError):
        make_search_result(rank=0)


def test_citation_rejects_invalid_identifier() -> None:
    with pytest.raises(ValidationError):
        _make_citation(citation_id="")

    with pytest.raises(ValidationError):
        _make_citation(citation_id="c" * 129)


def test_answer_rejects_citations_on_abstention() -> None:
    with pytest.raises(ValidationError):
        Answer(
            text="The available documents do not cover that question.",
            disposition=AnswerDisposition.ABSTAINED,
            citations=[_make_citation()],
            language=DocumentLanguage.ENGLISH,
            model_id="fake-chat-v1",
            prompt_version="rag-v1",
        )


def test_retrieved_context_rejects_negative_token_count() -> None:
    with pytest.raises(ValidationError):
        RetrievedContext(
            question="Synthetic question",
            results=[],
            token_count=-1,
            truncated=False,
            degraded=False,
        )


def test_chunking_request_rejects_invalid_limits() -> None:
    with pytest.raises(ValidationError):
        make_chunking_request(max_tokens=0)

    with pytest.raises(ValidationError):
        make_chunking_request(overlap_tokens=-1)


def test_parse_request_rejects_unsupported_format() -> None:
    with pytest.raises(ValidationError):
        ParseRequest.model_validate({"content": b"text", "format": "md"})


def test_embedding_result_rejects_non_positive_dimensions() -> None:
    with pytest.raises(ValidationError):
        EmbeddingResult(vectors=[], model_id="fake-embedding-v1", dimensions=0)


def test_document_version_accepts_controlled_timestamps() -> None:
    version = make_document_version(
        status=DocumentStatus.INDEXED,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        indexed_at=datetime(2026, 1, 1, 0, 5, tzinfo=UTC),
    )

    assert isinstance(version, DocumentVersion)
    assert version.indexed_at == datetime(2026, 1, 1, 0, 5, tzinfo=UTC)
