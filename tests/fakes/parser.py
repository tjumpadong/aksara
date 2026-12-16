import re
import unicodedata
from collections.abc import Mapping

from aksara.domain.enums import DocumentFormat, DocumentLanguage
from aksara.interfaces.parser import ParsedDocument, ParseRequest
from tests.support.errors import (
    DocumentParsingError,
    EmptyDocumentError,
    MalformedDocumentError,
)

_THAI_PATTERN = re.compile(r"[\u0e00-\u0e7f]")
_LATIN_PATTERN = re.compile(r"[A-Za-z]")


def _detect_language(text: str) -> DocumentLanguage | None:
    has_thai = bool(_THAI_PATTERN.search(text))
    has_latin = bool(_LATIN_PATTERN.search(text))
    if has_thai and has_latin:
        return DocumentLanguage.MIXED
    if has_thai:
        return DocumentLanguage.THAI
    if has_latin:
        return DocumentLanguage.ENGLISH
    return None


class MockDocumentParser:
    def __init__(
        self,
        *,
        registered: Mapping[str, ParsedDocument] | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        self._registered: dict[str, ParsedDocument] = (
            dict(registered) if registered is not None else {}
        )
        self._fail_with = fail_with

    def register(self, filename: str, parsed: ParsedDocument) -> None:
        self._registered[filename] = parsed

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        if self._fail_with is not None:
            raise self._fail_with
        if not request.content.strip():
            raise EmptyDocumentError("source content is empty")

        if request.format is DocumentFormat.PDF:
            if not request.content.startswith(b"%PDF-"):
                raise MalformedDocumentError("source content is not a valid PDF header")
            if request.filename is not None and request.filename in self._registered:
                return self._registered[request.filename]
            raise DocumentParsingError(f"no registered parse response for PDF {request.filename!r}")

        try:
            text = request.content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise MalformedDocumentError("source content is not valid UTF-8") from error
        normalized = unicodedata.normalize(
            "NFC",
            text.replace("\r\n", "\n").replace("\r", "\n"),
        ).strip()
        if not normalized:
            raise EmptyDocumentError("source content is empty")
        return ParsedDocument(
            text=normalized,
            pages=[],
            detected_language=_detect_language(normalized),
        )
