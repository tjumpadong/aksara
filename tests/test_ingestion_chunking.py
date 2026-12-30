import hashlib

import pytest

from aksara.domain.enums import DocumentLanguage
from aksara.domain.models import DocumentChunk
from aksara.ingestion.chunker import DeterministicTextChunker, make_chunk_id
from aksara.ingestion.errors import ChunkingError
from aksara.ingestion.tokenizer import TokenCounter
from aksara.interfaces.chunker import ChunkingRequest
from aksara.interfaces.parser import ParsedDocument, ParsedPage


def _request(
    text: str,
    *,
    pages: list[ParsedPage] | None = None,
    declared_language: DocumentLanguage = DocumentLanguage.ENGLISH,
    max_tokens: int = 100,
    overlap_tokens: int = 0,
    document_id: str = "doc-chunk-001",
    version_id: str = "ver-chunk-001",
    version: int = 1,
) -> ChunkingRequest:
    parsed = ParsedDocument(
        text=text,
        pages=pages if pages is not None else [],
        detected_language=None,
    )
    return ChunkingRequest(
        document_id=document_id,
        version_id=version_id,
        version=version,
        parsed=parsed,
        declared_language=declared_language,
        pipeline_version="test-pipeline-v1",
        max_tokens=max_tokens,
        overlap_tokens=overlap_tokens,
    )


def test_chunk_id_matches_specification_formula() -> None:
    text = "Synthetic chunk text."
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    seed = f"doc-001|ver-001|0|{text_hash}"
    expected = "chk_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

    assert make_chunk_id("doc-001", "ver-001", 0, text) == expected


def test_chunking_is_deterministic_and_preserves_offsets_and_tokens() -> None:
    request = _request(
        "1 Purpose\n\nThis policy defines how employees claim expenses.\n\n"
        "2 Scope\n\nIt applies to all staff.\n",
        max_tokens=50,
    )
    chunker = DeterministicTextChunker()
    first = chunker.chunk(request)
    second = chunker.chunk(request)

    assert first == second
    assert [chunk.ordinal for chunk in first] == list(range(len(first)))
    assert [chunk.section_path for chunk in first] == [
        ["1 Purpose"],
        ["2 Scope"],
    ]
    counter = TokenCounter()
    for chunk in first:
        assert chunk.text == chunker_text_slice(request, chunk)
        assert chunk.start_offset < chunk.end_offset
        assert chunk.token_count == counter.count(chunk.text)
        assert chunk.token_count <= request.max_tokens
        assert chunk.pipeline_version == "test-pipeline-v1"
        assert chunk.page is None
        assert chunk.language is DocumentLanguage.ENGLISH


def chunker_text_slice(request: ChunkingRequest, chunk: DocumentChunk) -> str:
    return request.parsed.text[chunk.start_offset : chunk.end_offset]


def test_chunking_builds_heading_stack_for_numeric_thai_and_english() -> None:
    request = _request(
        (
            "1 นโยบาย Policy\n\n"
            "1.1 Purpose\n\n"
            "Body one.\n\n"
            "1.2 ข้อกำหนด\n\n"
            "Body two.\n\n"
            "SECTION 2 Review\n\n"
            "Body three.\n"
        ),
        declared_language=DocumentLanguage.MIXED,
        max_tokens=200,
    )
    chunks = DeterministicTextChunker().chunk(request)

    assert [chunk.section_path for chunk in chunks] == [
        ["1 นโยบาย Policy"],
        ["1 นโยบาย Policy", "1.1 Purpose"],
        ["1 นโยบาย Policy", "1.2 ข้อกำหนด"],
        ["SECTION 2 Review"],
    ]
    assert chunks[0].text == "1 นโยบาย Policy"
    assert chunks[1].text.startswith("1.1 Purpose")
    assert "Body one." in chunks[1].text
    assert "Body two." in chunks[2].text
    assert "Body three." in chunks[3].text


def test_chunking_keeps_thai_text_verbatim_and_detects_language() -> None:
    text = "1 นโยบาย\n\nลาป่วย ต้องแจ้งหัวหน้างานภายในวันที่เริ่มลา"
    request = _request(text, declared_language=DocumentLanguage.THAI, max_tokens=100)
    chunks = DeterministicTextChunker().chunk(request)

    assert len(chunks) == 1
    assert chunks[0].text == text
    assert chunks[0].language is DocumentLanguage.THAI


def test_chunking_detects_mixed_chunk_language() -> None:
    request = _request(
        "1 ขั้นตอน Steps\n\nตรวจสอบแรงดัน Record the reading.",
        declared_language=DocumentLanguage.THAI,
        max_tokens=100,
    )
    chunks = DeterministicTextChunker().chunk(request)

    assert chunks[0].language is DocumentLanguage.MIXED


def test_chunking_never_spans_pages_and_maps_offsets() -> None:
    page_one = ParsedPage(page_number=2, text="Second page text.")
    page_two = ParsedPage(page_number=1, text="First page text.")
    text = "First page text.\n\nSecond page text."
    request = _request(
        text,
        pages=[page_one, page_two],
        max_tokens=100,
    )
    chunks = DeterministicTextChunker().chunk(request)

    assert [chunk.page for chunk in chunks] == [1, 2]
    assert [chunk.text for chunk in chunks] == ["First page text.", "Second page text."]
    for chunk in chunks:
        assert chunk.text == text[chunk.start_offset : chunk.end_offset]


@pytest.mark.parametrize(
    ("text", "max_tokens"),
    [
        ("one two three four five six seven eight nine ten", 4),
        ("1 Policy\n\none two three\n\nfour five six", 5),
    ],
)
def test_chunking_respects_max_tokens(text: str, max_tokens: int) -> None:
    request = _request(text, max_tokens=max_tokens)
    chunks = DeterministicTextChunker().chunk(request)
    counter = TokenCounter()

    assert len(chunks) >= 2
    assert all(chunk.token_count <= max_tokens for chunk in chunks)
    assert all(chunk.token_count == counter.count(chunk.text) for chunk in chunks)
    assert all(chunk.text == text[chunk.start_offset : chunk.end_offset] for chunk in chunks)


def test_oversized_block_continuation_supports_nonzero_overlap() -> None:
    words = " ".join(f"word{index}" for index in range(20))
    text = f"1 Policy\n\n{words}"
    request = _request(text, max_tokens=8, overlap_tokens=2)
    chunks = DeterministicTextChunker().chunk(request)
    counter = TokenCounter()

    assert len(chunks) >= 2
    assert all(chunk.token_count <= 8 for chunk in chunks)
    assert all(chunk.token_count == counter.count(chunk.text) for chunk in chunks)
    assert all(chunk.text == text[chunk.start_offset : chunk.end_offset] for chunk in chunks)
    assert any(
        chunks[index].start_offset < chunks[index - 1].end_offset for index in range(1, len(chunks))
    )


def test_overlap_equal_to_or_above_max_tokens_is_rejected() -> None:
    request = _request("1 Policy\n\nBody text.", max_tokens=5, overlap_tokens=5)

    with pytest.raises(ChunkingError, match="overlap_tokens"):
        DeterministicTextChunker().chunk(request)


def test_chunking_rejects_empty_parsed_text() -> None:
    request = _request("   \n\n  ")

    with pytest.raises(ChunkingError, match="no chunkable text"):
        DeterministicTextChunker().chunk(request)


def test_chunking_normalizes_nfc_crlf_and_repeated_spaces() -> None:
    request = _request(
        "1  Policy\r\n\r\nCafe\u0301   text\t\twith   spaces\r\n",
        max_tokens=100,
    )
    chunks = DeterministicTextChunker().chunk(request)

    assert len(chunks) == 1
    assert chunks[0].text == "1 Policy\n\nCaf\u00e9 text with spaces"


def test_heading_lines_over_limit_are_not_section_headings() -> None:
    long_heading = "1 " + "x" * 130
    request = _request(f"{long_heading}\n\nBody text.", max_tokens=200)
    chunks = DeterministicTextChunker().chunk(request)

    assert chunks[0].section_path == []


def test_chunking_keeps_table_rows_and_never_mixes_versions() -> None:
    table = "1 Table\n\nHeader | A\nRow | B"
    request_v1 = _request(table, version_id="ver-1", version=1, max_tokens=100)
    request_v2 = _request(table, version_id="ver-2", version=2, max_tokens=100)
    chunker = DeterministicTextChunker()

    chunks_v1 = chunker.chunk(request_v1)
    chunks_v2 = chunker.chunk(request_v2)

    assert chunks_v1[0].text == table
    assert chunks_v1[0].version == 1
    assert chunks_v2[0].version == 2
    assert {chunk.chunk_id for chunk in chunks_v1}.isdisjoint(
        {chunk.chunk_id for chunk in chunks_v2}
    )
