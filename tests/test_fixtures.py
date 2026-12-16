import hashlib

import pytest

from aksara.domain.enums import DocumentLanguage, DocumentStatus
from tests.support.fixtures import (
    document_fixture_entry,
    fixture_path,
    load_all_document_fixtures,
    load_chunks,
    load_document_fixture,
    load_embeddings,
    load_search_case,
)
from tests.support.models import DocumentFixture
from tests.support.temp_data import TempDataSource, temporary_fixture_store


def test_pdf_fixtures_are_pdf_and_malformed_fixture_is_not() -> None:
    assert fixture_path("documents/english_policy.pdf").read_bytes().startswith(b"%PDF-")
    assert fixture_path("documents/thai_notice.pdf").read_bytes().startswith(b"%PDF-")
    assert not fixture_path("documents/malformed.pdf").read_bytes().startswith(b"%PDF-")


def test_empty_fixture_is_zero_bytes() -> None:
    assert fixture_path("documents/empty.txt").read_bytes() == b""


def test_thai_and_mixed_text_fixtures_decode_as_utf8_with_thai_content() -> None:
    thai = load_document_fixture("thai_policy")
    mixed = load_document_fixture("mixed_procedure")

    assert thai.version.metadata.language is DocumentLanguage.THAI
    assert "นโยบายการลา" in thai.content.decode("utf-8")
    assert mixed.version.metadata.language is DocumentLanguage.MIXED
    mixed_text = mixed.content.decode("utf-8")
    assert "ขั้นตอน" in mixed_text
    assert "Record the pressure reading" in mixed_text


def test_updated_document_fixture_supersedes_previous_version() -> None:
    v1 = load_document_fixture("superseded_policy_v1")
    v2 = load_document_fixture("updated_policy_v2")

    assert v1.version.document_id == v2.version.document_id
    assert v1.version.version_id != v2.version.version_id
    assert v1.version.version == 1
    assert v2.version.version == 2
    assert v1.version.status is DocumentStatus.SUPERSEDED
    assert v2.version.status is DocumentStatus.ACTIVE
    assert v1.version.metadata.effective_to is not None
    assert v2.version.metadata.effective_from == v1.version.metadata.effective_to
    assert v1.version.content_hash != v2.version.content_hash
    assert v1.content != v2.content


def test_document_fixture_builds_consistent_document_and_version() -> None:
    fixture: DocumentFixture = load_document_fixture("thai_policy")

    assert fixture.document.document_id == fixture.version.document_id
    assert fixture.document.metadata == fixture.version.metadata
    assert fixture.document.latest_version == fixture.version.version
    assert fixture.document.latest_version_id == fixture.version.version_id
    assert fixture.version.size_bytes == len(fixture.content)
    assert fixture.version.content_hash == hashlib.sha256(fixture.content).hexdigest()


def test_unknown_fixture_errors_include_available_names() -> None:
    with pytest.raises(KeyError, match="thai_policy"):
        document_fixture_entry("missing_fixture")

    with pytest.raises(KeyError, match="ranked_results"):
        load_search_case("missing_case")


def test_retrieval_fixtures_link_chunks_embeddings_and_search_results() -> None:
    fixtures = load_all_document_fixtures()
    by_version_id = {fixture.version.version_id: fixture.version for fixture in fixtures}
    chunks = load_chunks()
    chunks_by_id = {chunk.chunk_id: chunk for chunk in chunks}
    embedding_fixture = load_embeddings()

    assert embedding_fixture.chunk_ids == tuple(chunk.chunk_id for chunk in chunks)
    assert embedding_fixture.embedding_result.model_id == "fake-embedding-v1"
    assert embedding_fixture.embedding_result.dimensions == 4

    for chunk in chunks:
        version = by_version_id[chunk.version_id]
        assert chunk.document_id == version.document_id
        assert chunk.version == version.version
        assert chunk.section_path
        assert chunk.page is None
        assert chunk.start_offset < chunk.end_offset

    ranked = load_search_case("ranked_results")
    assert len(ranked.results) == 3
    assert ranked.results[0].score >= ranked.results[1].score >= ranked.results[2].score
    assert ranked.results[-1].score < ranked.relevance_threshold
    for result in ranked.results:
        fixture_version = by_version_id[result.chunk.version_id]
        assert result.document_metadata == fixture_version.metadata
        assert chunks_by_id[result.chunk.chunk_id].text == result.chunk.text

    missing = load_search_case("missing_evidence")
    assert missing.results == ()

    insufficient = load_search_case("insufficient_evidence")
    assert len(insufficient.results) == 1
    assert insufficient.results[0].score < insufficient.relevance_threshold


def test_fixture_paths_reject_traversal() -> None:
    with pytest.raises(ValueError, match="escapes"):
        fixture_path("../catalog.json")


def test_temp_fixture_store_copies_and_writes_fixture_files(
    temp_fixture_store: TempDataSource,
) -> None:
    copied = temp_fixture_store.copy_fixture("documents/thai_policy.txt")
    written = temp_fixture_store.write_text("nested/note.txt", "synthetic note")

    assert copied.read_bytes() == load_document_fixture("thai_policy").content
    assert written.read_text(encoding="utf-8") == "synthetic note"
    assert set(temp_fixture_store.list_files()) == {written.resolve(), copied.resolve()}


def test_temp_fixture_store_blocks_path_traversal(temp_fixture_store: TempDataSource) -> None:
    with pytest.raises(ValueError, match="escapes"):
        temp_fixture_store.write_text("../escape.txt", "nope")

    with pytest.raises(ValueError, match="escapes"):
        temp_fixture_store.copy_fixture("../catalog.json")


def test_temporary_fixture_store_cleans_up_directory() -> None:
    with temporary_fixture_store() as store:
        root = store.root
        path = store.write_text("temporary.txt", "temporary data")
        assert path.exists()

    assert not root.exists()
