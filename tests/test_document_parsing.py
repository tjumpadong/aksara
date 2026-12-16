import asyncio

import pytest

from aksara.domain.enums import DocumentFormat, DocumentLanguage
from aksara.interfaces.parser import ParsedDocument, ParsedPage, ParseRequest
from tests.fakes.parser import MockDocumentParser
from tests.support.errors import (
    DocumentParsingError,
    EmptyDocumentError,
    MalformedDocumentError,
)
from tests.support.fixtures import load_document_fixture
from tests.support.models import DocumentFixture


def _parse_fixture(fixture: DocumentFixture) -> ParsedDocument:
    request = ParseRequest(
        content=fixture.content,
        format=fixture.version.format,
        filename=fixture.version.original_filename,
    )
    return asyncio.run(MockDocumentParser().parse(request))


def test_parse_english_policy_returns_text_page_and_language(
    english_document: DocumentFixture,
) -> None:
    parsed = _parse_fixture(english_document)

    expected_text = english_document.content.decode("utf-8").strip()
    assert parsed.text == expected_text
    assert parsed.pages == []
    assert parsed.detected_language is DocumentLanguage.ENGLISH


def test_parse_thai_policy_preserves_thai_text(
    thai_document: DocumentFixture,
) -> None:
    parsed = _parse_fixture(thai_document)

    assert parsed.detected_language is DocumentLanguage.THAI
    assert "1 นโยบายการลาและวันหยุด" in parsed.text
    assert "ลาป่วย ต้องแจ้งหัวหน้างานภายในวันที่เริ่มลา" in parsed.text
    assert parsed.pages == []


def test_parse_mixed_document_detects_mixed_language(
    mixed_document: DocumentFixture,
) -> None:
    parsed = _parse_fixture(mixed_document)

    assert parsed.detected_language is DocumentLanguage.MIXED
    assert "ขั้นตอนการทำงาน Steps" in parsed.text
    assert "Record the pressure reading in the inspection form." in parsed.text
    assert parsed.pages == []


def test_parse_structured_document_preserves_headings_and_table_text(
    table_document: DocumentFixture,
) -> None:
    parsed = _parse_fixture(table_document)

    assert "1 Maintenance Schedule / ตารางการบำรุงรักษา" in parsed.text
    assert "Equipment Code | Task | Interval" in parsed.text
    assert "PUMP-001 | ตรวจสอบแรงดัน | ทุก 3 เดือน" in parsed.text
    assert "VALVE-204 | Replace seal | ทุก 6 เดือน" in parsed.text
    assert parsed.detected_language is DocumentLanguage.MIXED


def test_parse_normalizes_crlf_line_endings() -> None:
    request = ParseRequest(content=b"# Title\r\n\r\nBody\r\n", format=DocumentFormat.TEXT)

    parsed = asyncio.run(MockDocumentParser().parse(request))

    assert parsed.text == "# Title\n\nBody"
    assert parsed.pages == []


def test_parse_empty_document_raises_typed_error(
    empty_document: DocumentFixture,
) -> None:
    with pytest.raises(EmptyDocumentError) as error:
        _parse_fixture(empty_document)

    assert error.value.code == "empty_document"


def test_parse_whitespace_only_text_raises_empty_error() -> None:
    request = ParseRequest(content=b" \n\t\n", format=DocumentFormat.TEXT)

    with pytest.raises(EmptyDocumentError) as error:
        asyncio.run(MockDocumentParser().parse(request))

    assert error.value.code == "empty_document"


def test_parse_malformed_pdf_raises_malformed_error(
    malformed_document: DocumentFixture,
) -> None:
    with pytest.raises(MalformedDocumentError) as error:
        _parse_fixture(malformed_document)

    assert error.value.code == "malformed_document"


def test_parse_invalid_utf8_text_raises_malformed_error() -> None:
    request = ParseRequest(content=b"\xff\xfe\xfd invalid utf-8", format=DocumentFormat.TEXT)

    with pytest.raises(MalformedDocumentError) as error:
        asyncio.run(MockDocumentParser().parse(request))

    assert error.value.code == "malformed_document"


def test_parse_registered_pdf_fixture_returns_registered_output() -> None:
    pdf_fixture = load_document_fixture("english_policy_pdf")
    parsed = ParsedDocument(
        text="Page one synthetic text.\n\nPage two synthetic text.",
        pages=[
            ParsedPage(page_number=1, text="Page one synthetic text."),
            ParsedPage(page_number=2, text="Page two synthetic text."),
        ],
        detected_language=DocumentLanguage.ENGLISH,
    )
    parser = MockDocumentParser()
    parser.register(pdf_fixture.version.original_filename, parsed)

    request = ParseRequest(
        content=pdf_fixture.content,
        format=pdf_fixture.version.format,
        filename=pdf_fixture.version.original_filename,
    )

    assert asyncio.run(parser.parse(request)) == parsed


def test_parse_unregistered_valid_pdf_raises_parser_error() -> None:
    request = ParseRequest(
        content=b"%PDF-1.4\nsynthetic fixture\n",
        format=DocumentFormat.PDF,
        filename="unregistered.pdf",
    )

    with pytest.raises(DocumentParsingError) as error:
        asyncio.run(MockDocumentParser().parse(request))

    assert error.value.code == "parser_error"
