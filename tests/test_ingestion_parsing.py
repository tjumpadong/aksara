import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from aksara.domain.enums import DocumentFormat, DocumentLanguage
from aksara.domain.errors import (
    DocumentParsingError,
    EmptyDocumentError,
    MalformedDocumentError,
    UnsupportedDocumentFormatError,
)
from aksara.ingestion.errors import IngestionConfigurationError
from aksara.ingestion.parser import (
    AzureDocumentIntelligenceParser,
    DefaultDocumentParser,
    PlainTextDocumentParser,
    flatten_layout_result,
    validate_pdf_structure,
)
from aksara.interfaces.parser import ParseRequest
from tests.support.fixtures import fixture_path


def _parse_text(request: ParseRequest) -> Any:
    return asyncio.run(PlainTextDocumentParser().parse(request))


def test_plain_text_parser_decodes_bom_crlf_and_nfc() -> None:
    content = b"\xef\xbb\xbf1  Policy\r\n\r\nCafe\xcc\x81 text\r\n"
    parsed = _parse_text(ParseRequest(content=content, format=DocumentFormat.TEXT))

    assert parsed.text == "1  Policy\n\nCaf\u00e9 text"
    assert parsed.pages == []
    assert parsed.detected_language is DocumentLanguage.ENGLISH


def test_plain_text_parser_detects_thai_and_mixed() -> None:
    thai = _parse_text(ParseRequest(content="นโยบายการลา".encode(), format=DocumentFormat.TEXT))
    mixed = _parse_text(ParseRequest(content="นโยบาย Policy".encode(), format=DocumentFormat.TEXT))

    assert thai.detected_language is DocumentLanguage.THAI
    assert mixed.detected_language is DocumentLanguage.MIXED


def test_plain_text_parser_rejects_invalid_utf8_and_empty_text() -> None:
    with pytest.raises(MalformedDocumentError) as invalid:
        _parse_text(ParseRequest(content=b"\xff\xfe invalid", format=DocumentFormat.TEXT))
    with pytest.raises(EmptyDocumentError) as empty:
        _parse_text(ParseRequest(content=b" \n\t\n", format=DocumentFormat.TEXT))

    assert invalid.value.code == "malformed_document"
    assert empty.value.code == "empty_document"


def test_plain_text_parser_rejects_non_text_format() -> None:
    with pytest.raises(UnsupportedDocumentFormatError):
        _parse_text(ParseRequest(content=b"%PDF-1.4", format=DocumentFormat.PDF))


def test_pdf_structure_validation_accepts_valid_fixtures() -> None:
    for name in ("english_policy.pdf", "thai_notice.pdf"):
        validate_pdf_structure(fixture_path(f"documents/{name}").read_bytes())


def test_pdf_structure_validation_rejects_malformed_and_encrypted() -> None:
    malformed = fixture_path("documents/malformed.pdf").read_bytes()
    with pytest.raises(MalformedDocumentError):
        validate_pdf_structure(malformed)

    header = (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R >>\nendobj\n"
        b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
    )
    validate_pdf_structure(header)

    with pytest.raises(MalformedDocumentError):
        validate_pdf_structure(header.replace(b"%%EOF", b""))
    no_pages = (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
        b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
    )
    with pytest.raises(MalformedDocumentError):
        validate_pdf_structure(no_pages)
    with pytest.raises(UnsupportedDocumentFormatError):
        validate_pdf_structure(header.replace(b"/Root 1 0 R", b"/Root 1 0 R /Encrypt 4 0 R"))


def _span(offset: int, length: int) -> Any:
    return SimpleNamespace(offset=offset, length=length)


def _region(page_number: int) -> Any:
    return SimpleNamespace(page_number=page_number)


def _layout_result() -> Any:
    page_one = SimpleNamespace(page_number=1, spans=[_span(0, 40)])
    page_two = SimpleNamespace(page_number=2, spans=[_span(50, 20)])
    paragraphs = [
        SimpleNamespace(
            content="Title\x00 text",
            spans=[_span(0, 10)],
            bounding_regions=[_region(1)],
        ),
        SimpleNamespace(
            content="Second page",
            spans=[_span(52, 11)],
            bounding_regions=[_region(2)],
        ),
    ]
    table = SimpleNamespace(
        cells=[
            SimpleNamespace(
                row_index=0,
                column_index=1,
                content="B",
                spans=[_span(20, 1)],
                bounding_regions=[_region(1)],
            ),
            SimpleNamespace(
                row_index=0,
                column_index=0,
                content="A",
                spans=[_span(15, 1)],
                bounding_regions=[_region(1)],
            ),
            SimpleNamespace(
                row_index=1,
                column_index=0,
                content="C",
                spans=[_span(22, 1)],
                bounding_regions=[_region(1)],
            ),
            SimpleNamespace(
                row_index=1,
                column_index=1,
                content="D",
                spans=[_span(24, 1)],
                bounding_regions=[_region(1)],
            ),
        ],
        spans=[_span(15, 12)],
        bounding_regions=[_region(1)],
    )
    return SimpleNamespace(
        content="unused",
        pages=[page_two, page_one],
        paragraphs=paragraphs,
        tables=[table],
    )


def test_flatten_layout_preserves_pages_reading_order_tables_and_text() -> None:
    parsed = flatten_layout_result(_layout_result())

    assert [page.page_number for page in parsed.pages] == [1, 2]
    assert parsed.pages[0].text == "Title text\n\nA | B\nC | D"
    assert parsed.pages[1].text == "Second page"
    assert parsed.text == "Title text\n\nA | B\nC | D\n\nSecond page"
    assert "\x00" not in parsed.text
    assert parsed.detected_language is DocumentLanguage.ENGLISH


def test_flatten_layout_result_extracts_thai_page_language() -> None:
    result = SimpleNamespace(
        content="",
        pages=[SimpleNamespace(page_number=1, spans=[_span(0, 10)])],
        paragraphs=[
            SimpleNamespace(
                content="นโยบายการลา",
                spans=[_span(0, 10)],
                bounding_regions=[_region(1)],
            )
        ],
        tables=[],
    )
    parsed = flatten_layout_result(result)

    assert parsed.pages[0].text == "นโยบายการลา"
    assert parsed.detected_language is DocumentLanguage.THAI


def test_flatten_layout_raises_empty_document_error() -> None:
    result = SimpleNamespace(content="", pages=[], paragraphs=[], tables=[])
    with pytest.raises(EmptyDocumentError) as error:
        flatten_layout_result(result)

    assert error.value.code == "empty_document"


class _FakePoller:
    def __init__(self, result: Any) -> None:
        self._result = result

    async def result(self) -> Any:
        return self._result


class _FakeDocumentIntelligenceClient:
    def __init__(
        self,
        result: Any = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self._result = result
        self._error = error
        self.calls: list[tuple[str, Any]] = []

    async def begin_analyze_document(self, model_id: str, request: Any) -> Any:
        self.calls.append((model_id, request))
        if self._error is not None:
            raise self._error
        return _FakePoller(self._result)


def test_azure_parser_uses_prebuilt_layout_and_flattens_result() -> None:
    client = _FakeDocumentIntelligenceClient(_layout_result())
    parser = AzureDocumentIntelligenceParser(client=client)
    request = ParseRequest(
        content=fixture_path("documents/english_policy.pdf").read_bytes(),
        format=DocumentFormat.PDF,
        filename="english_policy.pdf",
    )

    parsed = asyncio.run(parser.parse(request))

    assert parsed.pages[0].text == "Title text\n\nA | B\nC | D"
    assert client.calls[0][0] == "prebuilt-layout"
    assert client.calls[0][1].bytes_source == request.content


def test_azure_parser_maps_provider_errors_safely() -> None:
    parser = AzureDocumentIntelligenceParser(
        client=_FakeDocumentIntelligenceClient(error=RuntimeError("secret host"))
    )
    request = ParseRequest(
        content=fixture_path("documents/english_policy.pdf").read_bytes(),
        format=DocumentFormat.PDF,
    )
    with pytest.raises(DocumentParsingError) as transient:
        asyncio.run(parser.parse(request))
    assert "secret host" not in transient.value.message
    assert not isinstance(transient.value, MalformedDocumentError)

    class _BadRequestError(Exception):
        status_code = 400

    parser_bad = AzureDocumentIntelligenceParser(
        client=_FakeDocumentIntelligenceClient(error=_BadRequestError("bad"))
    )
    with pytest.raises(MalformedDocumentError):
        asyncio.run(parser_bad.parse(request))


def test_azure_parser_requires_endpoint_without_injected_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", raising=False)
    parser = AzureDocumentIntelligenceParser()
    request = ParseRequest(
        content=fixture_path("documents/english_policy.pdf").read_bytes(),
        format=DocumentFormat.PDF,
    )
    with pytest.raises(IngestionConfigurationError):
        asyncio.run(parser.parse(request))


def test_default_document_parser_dispatches_formats() -> None:
    fake_client = _FakeDocumentIntelligenceClient(_layout_result())
    parser = DefaultDocumentParser(pdf_parser=AzureDocumentIntelligenceParser(client=fake_client))
    text_request = ParseRequest(content=b"Hello\r\n", format=DocumentFormat.TEXT)
    pdf_request = ParseRequest(
        content=fixture_path("documents/english_policy.pdf").read_bytes(),
        format=DocumentFormat.PDF,
    )

    text_parsed = asyncio.run(parser.parse(text_request))
    pdf_parsed = asyncio.run(parser.parse(pdf_request))

    assert text_parsed.text == "Hello"
    assert pdf_parsed.pages[0].page_number == 1
    assert len(fake_client.calls) == 1
