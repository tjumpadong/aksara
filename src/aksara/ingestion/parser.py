"""Document parser implementations for plain text and layout-extracted PDFs."""

import inspect
import re
import unicodedata
from typing import Any

from aksara.config import Settings
from aksara.domain.enums import DocumentFormat
from aksara.domain.errors import (
    DocumentParsingError,
    EmptyDocumentError,
    MalformedDocumentError,
    UnsupportedDocumentFormatError,
)
from aksara.ingestion.errors import IngestionConfigurationError
from aksara.ingestion.language import detect_language
from aksara.interfaces.parser import (
    DocumentParser,
    ParsedDocument,
    ParsedPage,
    ParseRequest,
)

_PDF_PAGE_OBJECT = re.compile(rb"/Type\s*/Page\b")
_PDF_PAGE_COUNT = re.compile(rb"/Count\s+(\d+)")
_PDF_ENCRYPT = re.compile(rb"/Encrypt\b")
_PDF_TRAILER = re.compile(rb"\btrailer\b")
_PDF_XREF_STREAM = re.compile(rb"/Type\s*/XRef\b")
_STREAM_BLOCK = re.compile(rb"stream\r?\n.*?endstream", re.DOTALL)


def validate_pdf_structure(content: bytes) -> None:
    """Validate MVP PDF structure without executing embedded content.

    Checks the PDF header, a trailer or xref stream, EOF marker, at least one
    page, and the absence of encryption. Raises typed parser errors.
    """

    if not content.startswith(b"%PDF-"):
        raise MalformedDocumentError("source content does not start with a PDF header")
    if b"%%EOF" not in content[-2048:]:
        raise MalformedDocumentError("PDF document is missing an EOF marker")

    masked = _STREAM_BLOCK.sub(b" ", content)
    if _PDF_ENCRYPT.search(masked):
        raise UnsupportedDocumentFormatError("encrypted PDF documents are not supported")
    if not (_PDF_TRAILER.search(masked) or _PDF_XREF_STREAM.search(masked)):
        raise MalformedDocumentError("PDF document is missing a trailer or xref stream")
    if b"/Root" not in masked:
        raise MalformedDocumentError("PDF document is missing a document catalog")

    page_objects = len(_PDF_PAGE_OBJECT.findall(masked))
    counts = [int(match.group(1)) for match in _PDF_PAGE_COUNT.finditer(masked)]
    if page_objects < 1 and not any(count >= 1 for count in counts):
        raise MalformedDocumentError("PDF document contains no pages")


def _normalize_plain_text(text: str) -> str:
    normalized = unicodedata.normalize(
        "NFC",
        text.replace("\r\n", "\n").replace("\r", "\n"),
    )
    return normalized.strip()


def decode_plain_text_content(content: bytes) -> str:
    """Decode strict UTF-8 text (optional BOM) and normalize line endings."""

    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise MalformedDocumentError("source text is not valid UTF-8") from error
    normalized = _normalize_plain_text(decoded)
    if not normalized:
        raise EmptyDocumentError("source text is empty")
    return normalized


def _clean_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    without_controls = "".join(
        char
        for char in normalized
        if char in {"\n", " "} or not unicodedata.category(char).startswith("C")
    )
    lines = [re.sub(r" +", " ", line).strip() for line in without_controls.split("\n")]
    return "\n".join(lines).strip()


def _clean_inline_text(text: str) -> str:
    return _clean_text(text).replace("\n", " ").strip()


def _span_items(element: Any) -> list[Any]:
    spans = getattr(element, "spans", None)
    return list(spans) if spans else []


def _first_offset(element: Any) -> int | None:
    spans = _span_items(element)
    if not spans:
        return None
    offset = getattr(spans[0], "offset", None)
    return int(offset) if offset is not None else None


def _bounding_page(element: Any) -> int | None:
    regions = getattr(element, "bounding_regions", None)
    if not regions:
        return None
    page_number = getattr(regions[0], "page_number", None)
    return int(page_number) if page_number is not None else None


def _page_for_offset(page_ranges: list[tuple[int, int, int]], offset: int | None) -> int | None:
    if offset is None:
        return None
    for page_number, start, end in page_ranges:
        if start <= offset < end:
            return page_number
    return page_ranges[-1][0] if page_ranges else None


def _span_is_in_table(element: Any, table_spans: list[tuple[int, int]]) -> bool:
    if not table_spans:
        return False
    for span in _span_items(element):
        offset = getattr(span, "offset", None)
        length = getattr(span, "length", None)
        if offset is None or length is None:
            continue
        start = int(offset)
        end = start + int(length)
        if any(table_start <= start and end <= table_end for table_start, table_end in table_spans):
            return True
    return False


def flatten_layout_result(result: Any) -> ParsedDocument:
    """Flatten an Azure Document Intelligence layout result into page text.

    Paragraphs and table rows are preserved in reading order, separated by blank
    lines, with table cells joined by ` | `. Control characters other than
    newline and spaces are removed. The result pages are ordered ascending and
    `ParsedDocument.text` equals the page texts joined by `\n\n`.
    """

    pages_raw = list(getattr(result, "pages", None) or [])
    pages_raw.sort(key=lambda page: int(getattr(page, "page_number", 0)))

    content = getattr(result, "content", None) or ""
    page_ranges: list[tuple[int, int, int]] = []
    for page in pages_raw:
        page_number = int(getattr(page, "page_number", 0))
        spans = _span_items(page)
        offsets = [int(getattr(span, "offset", 0)) for span in spans]
        lengths = [int(getattr(span, "length", 0)) for span in spans]
        if offsets:
            page_ranges.append(
                (
                    page_number,
                    min(offsets),
                    max(offset + length for offset, length in zip(offsets, lengths, strict=True)),
                )
            )
        else:
            page_ranges.append((page_number, 0, 0))

    tables = list(getattr(result, "tables", None) or [])
    table_cell_spans: list[tuple[int, int]] = []
    for table in tables:
        for cell in getattr(table, "cells", None) or []:
            for span in _span_items(cell):
                offset = getattr(span, "offset", None)
                length = getattr(span, "length", None)
                if offset is not None and length is not None:
                    start = int(offset)
                    table_cell_spans.append((start, start + int(length)))

    entries: dict[int, list[tuple[int | None, int, str]]] = {}
    sequence = 0
    for paragraph in getattr(result, "paragraphs", None) or []:
        if _span_is_in_table(paragraph, table_cell_spans):
            continue
        text = _clean_text(getattr(paragraph, "content", "") or "")
        if not text:
            continue
        offset = _first_offset(paragraph)
        paragraph_page = _bounding_page(paragraph) or _page_for_offset(page_ranges, offset)
        if paragraph_page is None:
            paragraph_page = 1
        entries.setdefault(paragraph_page, []).append((offset, sequence, text))
        sequence += 1

    for table in tables:
        cells = list(getattr(table, "cells", None) or [])
        if not cells:
            continue
        rows: dict[int, list[tuple[int, str]]] = {}
        cell_offsets: list[int] = []
        for cell in cells:
            row_index = int(getattr(cell, "row_index", 0) or 0)
            column_index = int(getattr(cell, "column_index", 0) or 0)
            cell_text = _clean_inline_text(getattr(cell, "content", "") or "")
            rows.setdefault(row_index, []).append((column_index, cell_text))
            cell_offset = _first_offset(cell)
            if cell_offset is not None:
                cell_offsets.append(cell_offset)
        row_texts: list[str] = []
        for row_index in sorted(rows):
            ordered_cells = sorted(rows[row_index], key=lambda item: item[0])
            row_text = " | ".join(text for _, text in ordered_cells)
            if row_text.strip():
                row_texts.append(row_text)
        if not row_texts:
            continue
        table_text = "\n".join(row_texts)
        table_offset = min(cell_offsets) if cell_offsets else _first_offset(table)
        table_page = _bounding_page(table) or _page_for_offset(page_ranges, table_offset)
        if table_page is None and cells:
            table_page = _bounding_page(cells[0]) or _page_for_offset(
                page_ranges,
                _first_offset(cells[0]),
            )
        if table_page is None:
            table_page = 1
        entries.setdefault(table_page, []).append((table_offset, sequence, table_text))
        sequence += 1

    page_numbers = [int(getattr(page, "page_number", 0)) for page in pages_raw]
    if not page_numbers:
        fallback = _clean_text(content)
        if not fallback:
            for page_entries in entries.values():
                fallback = "\n\n".join(
                    text for _, _, text in sorted(page_entries, key=lambda item: item[1])
                )
                if fallback:
                    break
        if not fallback:
            raise EmptyDocumentError("PDF document contains no extractable text")
        return ParsedDocument(
            text=fallback,
            pages=[ParsedPage(page_number=1, text=fallback)],
            detected_language=detect_language(fallback),
        )

    parsed_pages: list[ParsedPage] = []
    page_by_number = {int(getattr(page, "page_number", 0)): page for page in pages_raw}
    for page_number in sorted(set(page_numbers)):
        page_entries = entries.get(page_number, [])
        if page_entries:
            ordered = sorted(
                page_entries,
                key=lambda item: (
                    0 if item[0] is not None else 1,
                    item[0] if item[0] is not None else item[1],
                    item[1],
                ),
            )
            page_text = _clean_text("\n\n".join(text for _, _, text in ordered))
        else:
            page = page_by_number[page_number]
            spans = _span_items(page)
            if spans and content:
                pieces = []
                for span in spans:
                    start = int(getattr(span, "offset", 0))
                    length = int(getattr(span, "length", 0))
                    pieces.append(content[start : start + length])
                page_text = _clean_text(" ".join(pieces))
            elif len(pages_raw) == 1 and content:
                page_text = _clean_text(content)
            else:
                page_text = ""
        parsed_pages.append(ParsedPage(page_number=page_number, text=page_text))

    joined_text = "\n\n".join(page.text for page in parsed_pages)
    if not joined_text.strip():
        raise EmptyDocumentError("PDF document contains no extractable text")
    return ParsedDocument(
        text=joined_text,
        pages=parsed_pages,
        detected_language=detect_language(joined_text),
    )


class PlainTextDocumentParser:
    """Strict UTF-8 plain-text parser for the `txt` format."""

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        if request.format is not DocumentFormat.TEXT:
            raise UnsupportedDocumentFormatError("plain-text parser accepts txt only")
        normalized = decode_plain_text_content(request.content)
        return ParsedDocument(
            text=normalized,
            pages=[],
            detected_language=detect_language(normalized),
        )


class AzureDocumentIntelligenceParser:
    """PDF parser adapter over Azure Document Intelligence `prebuilt-layout`."""

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        credential: Any | None = None,
        client: Any | None = None,
        model_id: str = "prebuilt-layout",
    ) -> "AzureDocumentIntelligenceParser":
        """Build from existing Settings without adding test or vendor coupling."""

        endpoint = settings.azure_document_intelligence_endpoint
        return cls(
            endpoint=str(endpoint) if endpoint is not None else None,
            credential=credential,
            client=client,
            model_id=model_id,
        )

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        credential: Any | None = None,
        client: Any | None = None,
        model_id: str = "prebuilt-layout",
    ) -> None:
        self._endpoint = endpoint
        self._credential = credential
        self._client = client
        self._model_id = model_id

    async def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._endpoint:
            raise IngestionConfigurationError(
                "document intelligence endpoint is required for PDF parsing"
            )
        from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
        from azure.identity.aio import DefaultAzureCredential

        credential = self._credential or DefaultAzureCredential()
        self._credential = credential
        self._client = DocumentIntelligenceClient(self._endpoint, credential)
        return self._client

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        if request.format is not DocumentFormat.PDF:
            raise UnsupportedDocumentFormatError("PDF parser accepts pdf only")
        validate_pdf_structure(request.content)
        client = await self._get_client()
        try:
            from azure.ai.documentintelligence.models import AnalyzeDocumentRequest

            analyze_request = AnalyzeDocumentRequest(bytes_source=request.content)
            poller = client.begin_analyze_document(self._model_id, analyze_request)
            if inspect.isawaitable(poller):
                poller = await poller
            if hasattr(poller, "result"):
                result = poller.result()
                if inspect.isawaitable(result):
                    result = await result
            else:
                result = poller
        except Exception as error:
            status_code = getattr(error, "status_code", None)
            if status_code == 400:
                raise MalformedDocumentError("PDF document could not be analyzed") from error
            raise DocumentParsingError("PDF text extraction service is unavailable") from error
        return flatten_layout_result(result)


class DefaultDocumentParser:
    """Dispatch parser for the MVP formats (`pdf` and `txt`)."""

    def __init__(
        self,
        *,
        text_parser: DocumentParser | None = None,
        pdf_parser: DocumentParser | None = None,
        document_intelligence_endpoint: str | None = None,
    ) -> None:
        self._text_parser = text_parser or PlainTextDocumentParser()
        self._pdf_parser = pdf_parser or AzureDocumentIntelligenceParser(
            endpoint=document_intelligence_endpoint
        )

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        if request.format is DocumentFormat.PDF:
            return await self._pdf_parser.parse(request)
        if request.format is DocumentFormat.TEXT:
            return await self._text_parser.parse(request)
        raise UnsupportedDocumentFormatError(f"unsupported format {request.format!r}")
