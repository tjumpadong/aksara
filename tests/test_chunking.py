import asyncio
import hashlib

import pytest

from aksara.domain.enums import DocumentLanguage
from aksara.domain.models import DocumentChunk
from aksara.interfaces.chunker import ChunkingRequest
from aksara.interfaces.parser import ParsedDocument, ParsedPage, ParseRequest
from tests.fakes.parser import MockDocumentParser
from tests.support.builders import make_chunking_request, make_parsed_document
from tests.support.chunker import ReferenceTextChunker, make_chunk_id
from tests.support.models import DocumentFixture


def _parsed_fixture(fixture: DocumentFixture) -> ParsedDocument:
    return asyncio.run(
        MockDocumentParser().parse(
            ParseRequest(
                content=fixture.content,
                format=fixture.version.format,
                filename=fixture.version.original_filename,
            )
        )
    )


def _chunking_request(
    fixture: DocumentFixture,
    *,
    max_tokens: int = 50,
) -> ChunkingRequest:
    return make_chunking_request(
        parsed=_parsed_fixture(fixture),
        document_id=fixture.version.document_id,
        version_id=fixture.version.version_id,
        version=fixture.version.version,
        declared_language=fixture.version.metadata.language,
        pipeline_version="test-pipeline-v1",
        max_tokens=max_tokens,
    )


def test_chunking_preserves_provenance_ordinals_and_section_paths(
    english_document: DocumentFixture,
) -> None:
    request = _chunking_request(english_document)
    chunks = ReferenceTextChunker().chunk(request)

    assert len(chunks) == 3
    assert [chunk.ordinal for chunk in chunks] == [0, 1, 2]
    for chunk in chunks:
        assert chunk.chunk_id == make_chunk_id(
            chunk.document_id,
            chunk.version_id,
            chunk.ordinal,
            chunk.text,
        )
        assert chunk.chunk_id.startswith("chk_")
        assert len(chunk.chunk_id) == 28
        assert chunk.document_id == "doc-en-policy-001"
        assert chunk.version_id == "ver-en-policy-001"
        assert chunk.version == 1
        assert chunk.pipeline_version == "test-pipeline-v1"
        assert chunk.language is DocumentLanguage.ENGLISH
        assert chunk.page is None
        assert chunk.start_offset < chunk.end_offset
        assert chunk.token_count <= request.max_tokens
    assert [chunk.section_path for chunk in chunks] == [
        ["1 Purpose"],
        ["2 Eligible Expenses"],
        ["3 Submission"],
    ]
    assert chunks[0].text.startswith("1 Purpose")
    assert "This policy defines how employees claim reimbursable travel expenses." in chunks[0].text
    assert chunks[1].text.startswith("2 Eligible Expenses")
    assert "Airfare in economy class with prior approval" in chunks[1].text
    assert "Lodging within the approved nightly limit" in chunks[1].text
    assert chunks[2].text.startswith("3 Submission")


def test_chunk_id_matches_ingestion_specification() -> None:
    text = "Synthetic chunk text."
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    seed = f"doc-001|ver-001|0|{text_hash}"
    expected = "chk_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

    assert make_chunk_id("doc-001", "ver-001", 0, text) == expected


def test_chunking_preserves_thai_text_and_section_paths(
    thai_document: DocumentFixture,
) -> None:
    chunks = ReferenceTextChunker().chunk(_chunking_request(thai_document))

    assert chunks
    assert all(chunk.language is DocumentLanguage.THAI for chunk in chunks)
    assert all(chunk.page is None for chunk in chunks)
    assert any(
        chunk.section_path == ["1 นโยบายการลาและวันหยุด", "1.2 ประเภทการลา"]
        and chunk.text.startswith("1.2 ประเภทการลา")
        and "ลาป่วย ต้องแจ้งหัวหน้างานภายในวันที่เริ่มลา" in chunk.text
        and "ลากิจ ได้รับสิทธิ์ 5 วันต่อปี" in chunk.text
        for chunk in chunks
    )


def test_chunking_keeps_table_header_context(
    table_document: DocumentFixture,
) -> None:
    chunks = ReferenceTextChunker().chunk(_chunking_request(table_document))

    table_chunk = next(
        chunk
        for chunk in chunks
        if chunk.section_path
        == ["1 Maintenance Schedule / ตารางการบำรุงรักษา", "1.1 Quarterly Checklist"]
    )
    assert table_chunk.text.startswith("1.1 Quarterly Checklist")
    assert "Equipment Code | Task | Interval" in table_chunk.text
    assert "PUMP-001 | ตรวจสอบแรงดัน | ทุก 3 เดือน" in table_chunk.text
    assert "VALVE-204 | Replace seal | ทุก 6 เดือน" in table_chunk.text
    notes_chunk = next(
        chunk
        for chunk in chunks
        if chunk.section_path == ["1 Maintenance Schedule / ตารางการบำรุงรักษา", "1.2 Notes"]
    )
    assert notes_chunk.text.startswith("1.2 Notes")
    assert "ตัวอย่างสมมติสำหรับการทดสอบเท่านั้น" in notes_chunk.text


def test_chunking_respects_max_tokens_within_a_section() -> None:
    parsed = make_parsed_document(
        text=(
            "1 Policy\n\none two three\n\nfour five six\n\nseven eight nine\n\nten eleven twelve\n"
        )
    )
    request = make_chunking_request(
        parsed=parsed,
        document_id="doc-chunk-001",
        version_id="ver-chunk-001",
        version=3,
        max_tokens=8,
    )

    chunks = ReferenceTextChunker().chunk(request)

    assert len(chunks) == 2
    assert chunks[0].text == "1 Policy\n\none two three\n\nfour five six"
    assert chunks[1].text == "seven eight nine\n\nten eleven twelve"
    assert chunks[0].token_count == 8
    assert chunks[1].token_count == 6
    assert all(chunk.token_count <= request.max_tokens for chunk in chunks)
    assert all(chunk.section_path == ["1 Policy"] for chunk in chunks)


def test_chunking_splits_overlong_block_to_respect_max_tokens() -> None:
    parsed = make_parsed_document(text="one two three four five six seven eight nine ten\n")
    request = make_chunking_request(parsed=parsed, max_tokens=4)

    chunks = ReferenceTextChunker().chunk(request)

    assert [chunk.text for chunk in chunks] == [
        "one two three four",
        "five six seven eight",
        "nine ten",
    ]
    assert [chunk.token_count for chunk in chunks] == [4, 4, 2]
    assert all(chunk.token_count <= request.max_tokens for chunk in chunks)
    assert all(chunk.start_offset < chunk.end_offset for chunk in chunks)


def test_chunking_starts_new_chunk_when_section_changes() -> None:
    parsed = make_parsed_document(text="1 Section A\n\nalpha beta\n\n2 Section B\n\ngamma delta\n")
    request = make_chunking_request(parsed=parsed, max_tokens=20)

    chunks = ReferenceTextChunker().chunk(request)

    assert [chunk.text for chunk in chunks] == [
        "1 Section A\n\nalpha beta",
        "2 Section B\n\ngamma delta",
    ]
    assert [chunk.section_path for chunk in chunks] == [
        ["1 Section A"],
        ["2 Section B"],
    ]


def test_chunking_detects_thai_and_english_heading_labels() -> None:
    parsed = make_parsed_document(
        text=("หมวด 1 กฎระเบียบ\n\nalpha beta\n\nSECTION 2 Scope\n\ngamma delta\n")
    )
    request = make_chunking_request(parsed=parsed, max_tokens=20)

    chunks = ReferenceTextChunker().chunk(request)

    assert [chunk.section_path for chunk in chunks] == [
        ["หมวด 1 กฎระเบียบ"],
        ["SECTION 2 Scope"],
    ]
    assert chunks[0].text == "หมวด 1 กฎระเบียบ\n\nalpha beta"
    assert chunks[1].text == "SECTION 2 Scope\n\ngamma delta"


def test_chunking_never_mixes_document_versions() -> None:
    parsed_v1 = make_parsed_document(text="1 Notice\n\nOld notice content.\n")
    parsed_v2 = make_parsed_document(text="1 Notice\n\nUpdated notice content.\n")
    request_v1 = make_chunking_request(
        parsed=parsed_v1,
        document_id="doc-versioned-001",
        version_id="ver-versioned-001",
        version=1,
    )
    request_v2 = make_chunking_request(
        parsed=parsed_v2,
        document_id="doc-versioned-001",
        version_id="ver-versioned-002",
        version=2,
    )

    v1_chunks = ReferenceTextChunker().chunk(request_v1)
    v2_chunks = ReferenceTextChunker().chunk(request_v2)

    assert {chunk.version for chunk in v1_chunks} == {1}
    assert {chunk.version_id for chunk in v1_chunks} == {"ver-versioned-001"}
    assert {chunk.version for chunk in v2_chunks} == {2}
    assert {chunk.version_id for chunk in v2_chunks} == {"ver-versioned-002"}
    assert {chunk.chunk_id for chunk in v1_chunks}.isdisjoint(
        {chunk.chunk_id for chunk in v2_chunks}
    )


def test_chunking_is_deterministic() -> None:
    parsed = make_parsed_document(text="1 Policy\n\nalpha beta gamma\n")
    request = make_chunking_request(parsed=parsed, max_tokens=10)
    chunker = ReferenceTextChunker()

    first = chunker.chunk(request)
    second = chunker.chunk(request)

    assert first == second
    assert all(isinstance(chunk, DocumentChunk) for chunk in first)


def test_chunking_never_spans_pages() -> None:
    parsed = ParsedDocument(
        text="Page one text.\n\nPage two text.",
        pages=[
            ParsedPage(page_number=1, text="Page one text."),
            ParsedPage(page_number=2, text="Page two text."),
        ],
        detected_language=DocumentLanguage.ENGLISH,
    )
    request = make_chunking_request(parsed=parsed, max_tokens=50)

    chunks = ReferenceTextChunker().chunk(request)

    assert [chunk.page for chunk in chunks] == [1, 2]
    assert [chunk.text for chunk in chunks] == ["Page one text.", "Page two text."]


def test_chunking_heading_only_text_still_emits_heading_chunk() -> None:
    parsed = make_parsed_document(text="1 Only Heading\n")
    request = make_chunking_request(parsed=parsed)

    chunks = ReferenceTextChunker().chunk(request)

    assert len(chunks) == 1
    assert chunks[0].text == "1 Only Heading"
    assert chunks[0].section_path == ["1 Only Heading"]


def test_chunking_rejects_nonzero_overlap_as_unsupported() -> None:
    request = make_chunking_request(
        parsed=make_parsed_document(text="1 Policy\n\nBody text.\n"),
        overlap_tokens=5,
    )

    with pytest.raises(ValueError, match="overlap_tokens"):
        ReferenceTextChunker().chunk(request)
