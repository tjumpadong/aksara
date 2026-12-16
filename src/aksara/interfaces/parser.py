"""Document parser interface and its request and result models."""

from typing import Protocol

from pydantic import BaseModel, Field

from aksara.domain.enums import DocumentFormat, DocumentLanguage


class ParseRequest(BaseModel):
    """Input passed to a parser adapter for one stored source object."""

    content: bytes
    format: DocumentFormat
    filename: str | None = Field(default=None, max_length=512)


class ParsedPage(BaseModel):
    """Extracted text mapped to a one-based page number."""

    page_number: int = Field(ge=1)
    text: str


class ParsedDocument(BaseModel):
    """Extracted text and page mapping produced by a parser adapter."""

    text: str
    pages: list[ParsedPage] = Field(default_factory=list)
    detected_language: DocumentLanguage | None = None


class DocumentParser(Protocol):
    """Extract normalized text from a PDF or plain-text source document."""

    async def parse(self, request: ParseRequest) -> ParsedDocument:
        """Return extracted text; unsupported or malformed input raises a typed error."""
        ...
