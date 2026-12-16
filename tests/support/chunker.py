import hashlib
import re
import unicodedata
from dataclasses import dataclass

from aksara.domain.enums import DocumentLanguage
from aksara.domain.models import DocumentChunk
from aksara.interfaces.chunker import ChunkingRequest
from aksara.interfaces.parser import ParsedDocument

_NUMERIC_HEADING = re.compile(r"^([0-9]+(?:\.[0-9]+){0,4})\b")
_THAI_HEADING = re.compile(r"^(?:หมวด|ข้อ|บทที่|ส่วนที่)\b")
_ENGLISH_HEADING = re.compile(r"^(?:SECTION|CHAPTER|ANNEX|APPENDIX)\b", re.IGNORECASE)
_THAI_CHAR = re.compile(r"[\u0e00-\u0e7f]")
_LATIN_CHAR = re.compile(r"[A-Za-z]")
_WORD = re.compile(r"\S+")
_MAX_HEADING_LENGTH = 120


@dataclass(frozen=True, slots=True)
class _TextSegment:
    text: str
    start_offset: int
    end_offset: int
    section_path: tuple[str, ...]
    token_count: int


def make_chunk_id(
    document_id: str,
    version_id: str,
    ordinal: int,
    text: str,
) -> str:
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    seed = f"{document_id}|{version_id}|{ordinal}|{text_hash}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"chk_{digest[:24]}"


def _heading_depth(line: str) -> int | None:
    stripped = line.strip()
    if not stripped or len(stripped) > _MAX_HEADING_LENGTH:
        return None
    numeric_match = _NUMERIC_HEADING.match(stripped)
    if numeric_match:
        return numeric_match.group(1).count(".") + 1
    if _THAI_HEADING.match(stripped) or _ENGLISH_HEADING.match(stripped):
        return 1
    return None


def _chunk_language(text: str, declared_language: DocumentLanguage) -> DocumentLanguage:
    has_thai = bool(_THAI_CHAR.search(text))
    has_latin = bool(_LATIN_CHAR.search(text))
    if has_thai and has_latin:
        return DocumentLanguage.MIXED
    if has_thai:
        return DocumentLanguage.THAI
    if has_latin:
        return DocumentLanguage.ENGLISH
    return declared_language


def _normalize_text(text: str) -> str:
    normalized = unicodedata.normalize(
        "NFC",
        text.replace("\r\n", "\n").replace("\r", "\n"),
    )
    normalized = re.sub(r"[ \t]+", " ", normalized)
    return normalized.strip()


def _line_records(text: str) -> list[tuple[str, int, int]]:
    records: list[tuple[str, int, int]] = []
    cursor = 0
    for raw_line in text.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        records.append((line, cursor, cursor + len(line.rstrip())))
        cursor += len(raw_line)
    return records


def _page_for_offset(parsed: ParsedDocument, offset: int) -> int | None:
    if not parsed.pages:
        return None
    if len(parsed.pages) == 1:
        return parsed.pages[0].page_number
    cursor = 0
    for page in parsed.pages:
        page_end = cursor + len(page.text)
        if cursor <= offset <= page_end:
            return page.page_number
        cursor = page_end + 2
    return parsed.pages[-1].page_number


def _segments_from_text(
    text: str,
    parsed: ParsedDocument,
) -> list[_TextSegment]:
    records = _line_records(text)
    segments: list[_TextSegment] = []
    heading_stack: list[tuple[int, str]] = []
    paragraph: list[tuple[str, int, int]] = []
    paragraph_page: int | None = None
    index = 0

    def current_section() -> tuple[str, ...]:
        return tuple(title for _, title in heading_stack)

    def append_segment(body: str, start: int, end: int) -> None:
        if body and end > start:
            segments.append(
                _TextSegment(
                    text=body,
                    start_offset=start,
                    end_offset=end,
                    section_path=current_section(),
                    token_count=max(1, len(body.split())),
                )
            )

    def flush_paragraph() -> None:
        nonlocal paragraph_page
        if not paragraph:
            return
        body = " ".join(part for part, _, _ in paragraph if part)
        start = paragraph[0][1]
        end = paragraph[-1][2]
        paragraph.clear()
        paragraph_page = None
        append_segment(body, start, end)

    while index < len(records):
        line, line_start, line_end = records[index]
        depth = _heading_depth(line)
        if depth is not None:
            flush_paragraph()
            title = line.strip()
            while heading_stack and heading_stack[-1][0] >= depth:
                heading_stack.pop()
            heading_stack.append((depth, title))
            append_segment(title, line_start, line_end)
            index += 1
            continue

        if not line.strip():
            flush_paragraph()
            index += 1
            continue

        line_page = _page_for_offset(parsed, line_start)
        if paragraph and line_page != paragraph_page:
            flush_paragraph()
        if not paragraph:
            paragraph_page = line_page
        paragraph.append((line.strip(), line_start, line_end))
        index += 1

    flush_paragraph()
    return segments


def _split_segment(segment: _TextSegment, max_tokens: int) -> list[_TextSegment]:
    if segment.token_count <= max_tokens:
        return [segment]
    words = list(_WORD.finditer(segment.text))
    pieces: list[_TextSegment] = []
    for index in range(0, len(words), max_tokens):
        batch = words[index : index + max_tokens]
        first = batch[0]
        last = batch[-1]
        pieces.append(
            _TextSegment(
                text=segment.text[first.start() : last.end()],
                start_offset=segment.start_offset + first.start(),
                end_offset=segment.start_offset + last.end(),
                section_path=segment.section_path,
                token_count=len(batch),
            )
        )
    return pieces


class ReferenceTextChunker:
    def chunk(self, request: ChunkingRequest) -> list[DocumentChunk]:
        if request.overlap_tokens != 0:
            raise ValueError("ReferenceTextChunker does not support non-zero overlap_tokens")

        text = _normalize_text(request.parsed.text)
        raw_segments = _segments_from_text(text, request.parsed)
        segments: list[_TextSegment] = []
        for segment in raw_segments:
            segments.extend(_split_segment(segment, request.max_tokens))

        groups: list[list[_TextSegment]] = []
        current_group: list[_TextSegment] = []
        current_tokens = 0
        current_page: int | None = None

        for segment in segments:
            segment_page = _page_for_offset(request.parsed, segment.start_offset)
            section_changed = (
                bool(current_group) and current_group[0].section_path != segment.section_path
            )
            page_changed = bool(current_group) and segment_page != current_page
            exceeds_window = (
                bool(current_group) and current_tokens + segment.token_count > request.max_tokens
            )
            if section_changed or page_changed or exceeds_window:
                groups.append(current_group)
                current_group = []
                current_tokens = 0
            if not current_group:
                current_page = segment_page
            current_group.append(segment)
            current_tokens += segment.token_count

        if current_group:
            groups.append(current_group)

        chunks: list[DocumentChunk] = []
        for ordinal, group in enumerate(groups):
            chunk_text = "\n\n".join(segment.text for segment in group)
            chunks.append(
                DocumentChunk(
                    chunk_id=make_chunk_id(
                        request.document_id,
                        request.version_id,
                        ordinal,
                        chunk_text,
                    ),
                    document_id=request.document_id,
                    version_id=request.version_id,
                    version=request.version,
                    ordinal=ordinal,
                    text=chunk_text,
                    language=_chunk_language(chunk_text, request.declared_language),
                    section_path=list(group[0].section_path),
                    page=_page_for_offset(request.parsed, group[0].start_offset),
                    start_offset=group[0].start_offset,
                    end_offset=group[-1].end_offset,
                    token_count=max(1, len(chunk_text.split())),
                    pipeline_version=request.pipeline_version,
                )
            )
        return chunks
