"""Deterministic Thai/English chunking over parsed document text."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass

from aksara.domain.enums import DocumentLanguage
from aksara.domain.models import DocumentChunk
from aksara.ingestion.errors import ChunkingError
from aksara.ingestion.language import detect_language
from aksara.ingestion.tokenizer import TokenCounter
from aksara.interfaces.chunker import ChunkingRequest, TextChunker
from aksara.interfaces.parser import ParsedPage

_NUMERIC_HEADING = re.compile(r"^[0-9]+(?:\.[0-9]+){0,4}\b")
_THAI_HEADING = re.compile(r"^(?:หมวด|ข้อ|บทที่|ส่วนที่)\b")
_ENGLISH_HEADING = re.compile(r"^(?:SECTION|CHAPTER|ANNEX|APPENDIX)\b", re.IGNORECASE)
_MAX_HEADING_LENGTH = 120


@dataclass(frozen=True, slots=True)
class _PageSlice:
    page_number: int | None
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _Segment:
    start: int
    end: int
    section_path: tuple[str, ...]
    page: int | None


def make_chunk_id(document_id: str, version_id: str, ordinal: int, text: str) -> str:
    """Return the deterministic chunk identifier defined by the ingestion specification."""

    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    seed = f"{document_id}|{version_id}|{ordinal}|{text_hash}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"chk_{digest[:24]}"


def _normalize_text(text: str) -> str:
    normalized = unicodedata.normalize(
        "NFC",
        text.replace("\r\n", "\n").replace("\r", "\n"),
    )
    normalized = re.sub(r"[ \t]+", " ", normalized)
    return normalized.strip()


def _trim_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _heading_depth(line: str) -> int | None:
    stripped = line.strip()
    if not stripped or len(stripped) > _MAX_HEADING_LENGTH:
        return None
    numeric_match = _NUMERIC_HEADING.match(stripped)
    if numeric_match:
        return numeric_match.group(0).count(".") + 1
    if _THAI_HEADING.match(stripped) or _ENGLISH_HEADING.match(stripped):
        return 1
    return None


def _build_document_text(request: ChunkingRequest) -> tuple[str, list[_PageSlice]]:
    if not request.parsed.pages:
        normalized = _normalize_text(request.parsed.text)
        return normalized, [_PageSlice(page_number=None, start=0, end=len(normalized))]

    ordered_pages: list[ParsedPage] = sorted(
        request.parsed.pages,
        key=lambda page: page.page_number,
    )
    slices: list[_PageSlice] = []
    normalized_pages: list[str] = []
    cursor = 0
    for index, page in enumerate(ordered_pages):
        if index > 0:
            cursor += 2  # separator between pages
        normalized = _normalize_text(page.text)
        start = cursor
        end = start + len(normalized)
        slices.append(_PageSlice(page_number=page.page_number, start=start, end=end))
        normalized_pages.append(normalized)
        cursor = end
    return "\n\n".join(normalized_pages), slices


def _line_records(page_text: str, base_offset: int) -> list[tuple[str, int, int]]:
    records: list[tuple[str, int, int]] = []
    cursor = 0
    for raw_line in page_text.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        records.append((line, base_offset + cursor, base_offset + cursor + len(line)))
        cursor += len(raw_line)
    return records


def _page_segments(
    full_text: str,
    page_slice: _PageSlice,
    heading_stack: list[tuple[int, str]],
) -> list[_Segment]:
    page_text = full_text[page_slice.start : page_slice.end]
    if not page_text:
        return []
    records = _line_records(page_text, page_slice.start)
    segments: list[_Segment] = []
    block: list[tuple[str, int, int]] = []

    def current_section() -> tuple[str, ...]:
        return tuple(title for _, title in heading_stack)

    def flush_block() -> None:
        if not block:
            return
        start, end = _trim_span(full_text, block[0][1], block[-1][2])
        if end > start:
            segments.append(
                _Segment(
                    start=start,
                    end=end,
                    section_path=current_section(),
                    page=page_slice.page_number,
                )
            )
        block.clear()

    for line, line_start, line_end in records:
        depth = _heading_depth(line)
        if depth is not None:
            flush_block()
            title = line.strip()
            while heading_stack and heading_stack[-1][0] >= depth:
                heading_stack.pop()
            heading_stack.append((depth, title))
            start, end = _trim_span(full_text, line_start, line_end)
            if end > start:
                segments.append(
                    _Segment(
                        start=start,
                        end=end,
                        section_path=current_section(),
                        page=page_slice.page_number,
                    )
                )
            continue
        if not line.strip():
            flush_block()
            continue
        block.append((line, line_start, line_end))
    flush_block()
    return segments


def _find_split_end(
    full_text: str,
    start: int,
    end: int,
    budget: int,
    token_counter: TokenCounter,
) -> int:
    """Return the furthest boundary at or before `end` fitting `budget` tokens."""

    if token_counter.count(full_text[start:end]) <= budget:
        return end

    candidates: set[int] = set()
    for index in range(start, end):
        char = full_text[index]
        if char == "\n" or char == " " or char in ".!?":
            candidates.add(index + 1)
    ordered_candidates = sorted(candidates)
    low = 0
    high = len(ordered_candidates) - 1
    best_candidate: int | None = None
    while low <= high:
        middle = (low + high) // 2
        candidate_end = ordered_candidates[middle]
        while candidate_end > start and full_text[candidate_end - 1].isspace():
            candidate_end -= 1
        if candidate_end <= start:
            low = middle + 1
            continue
        if token_counter.count(full_text[start:candidate_end]) <= budget:
            best_candidate = candidate_end
            low = middle + 1
        else:
            high = middle - 1
    if best_candidate is not None:
        return best_candidate

    low = start + 1
    high = end
    best = start
    while low <= high:
        middle = (low + high) // 2
        candidate_end = middle
        while candidate_end > start and full_text[candidate_end - 1].isspace():
            candidate_end -= 1
        if candidate_end > start and token_counter.count(full_text[start:candidate_end]) <= budget:
            best = candidate_end
            low = middle + 1
        else:
            high = middle - 1
    if best <= start:
        raise ChunkingError("max_tokens is too small for a single token")
    return best


def _overlap_start(
    full_text: str,
    previous_start: int,
    previous_end: int,
    overlap_tokens: int,
    token_counter: TokenCounter,
) -> int:
    if overlap_tokens <= 0:
        return previous_end
    low = previous_start
    high = previous_end
    best = previous_end
    while low <= high:
        middle = (low + high) // 2
        if token_counter.count(full_text[middle:previous_end]) <= overlap_tokens:
            best = middle
            high = middle - 1
        else:
            low = middle + 1
    if best > previous_start and best < previous_end and not full_text[best - 1].isspace():
        next_space = full_text.find(" ", best, previous_end)
        if next_space != -1:
            aligned = next_space + 1
            if (
                aligned < previous_end
                and token_counter.count(full_text[aligned:previous_end]) <= overlap_tokens
            ):
                return aligned
    return best


def _split_oversized_segment(
    full_text: str,
    segment: _Segment,
    *,
    max_tokens: int,
    overlap_tokens: int,
    token_counter: TokenCounter,
) -> list[_Segment]:
    if token_counter.count(full_text[segment.start : segment.end]) <= max_tokens:
        return [segment]

    pieces: list[_Segment] = []
    new_cursor = segment.start
    previous_start = segment.start
    previous_end = segment.start
    first = True

    while new_cursor < segment.end:
        if first:
            piece_start = new_cursor
            budget = max_tokens
        else:
            prefix_start = (
                _overlap_start(
                    full_text,
                    previous_start,
                    previous_end,
                    overlap_tokens,
                    token_counter,
                )
                if overlap_tokens > 0
                else new_cursor
            )
            prefix_start, _ = _trim_span(full_text, prefix_start, previous_end)
            prefix_count = token_counter.count(full_text[prefix_start:new_cursor])
            if prefix_count >= max_tokens:
                prefix_start = new_cursor
                prefix_count = 0
            piece_start = prefix_start
            budget = max_tokens - prefix_count

        piece_end = _find_split_end(
            full_text,
            new_cursor,
            segment.end,
            budget,
            token_counter,
        )
        _, piece_end = _trim_span(full_text, new_cursor, piece_end)
        piece_start, piece_end = _trim_span(full_text, piece_start, piece_end)
        if piece_end <= piece_start:
            break
        piece_token_count = max(1, token_counter.count(full_text[piece_start:piece_end]))
        if piece_token_count > max_tokens:
            # Tokenization across the overlap boundary can exceed the estimate;
            # drop the overlap prefix for this piece so the ceiling is absolute.
            piece_start = new_cursor
            if token_counter.count(full_text[piece_start:piece_end]) > max_tokens:
                piece_end = _find_split_end(
                    full_text,
                    piece_start,
                    piece_end,
                    max_tokens,
                    token_counter,
                )
            piece_start, piece_end = _trim_span(full_text, piece_start, piece_end)
            piece_token_count = max(1, token_counter.count(full_text[piece_start:piece_end]))

        pieces.append(
            _Segment(
                start=piece_start,
                end=piece_end,
                section_path=segment.section_path,
                page=segment.page,
            )
        )
        previous_start = piece_start
        previous_end = piece_end
        new_cursor = piece_end
        while new_cursor < segment.end and full_text[new_cursor].isspace():
            new_cursor += 1
        if new_cursor <= previous_end and new_cursor < segment.end:
            new_cursor = previous_end + 1
        first = False
    return pieces


class DeterministicTextChunker(TextChunker):
    """Deterministic block-accumulation chunker per ADR-0003 and ingestion spec."""

    def __init__(
        self,
        *,
        token_counter: TokenCounter | None = None,
        encoding_name: str = "cl100k_base",
    ) -> None:
        self._token_counter = token_counter or TokenCounter(encoding_name=encoding_name)

    @property
    def token_counter(self) -> TokenCounter:
        return self._token_counter

    def chunk(self, request: ChunkingRequest) -> list[DocumentChunk]:
        if request.overlap_tokens < 0:
            raise ChunkingError("overlap_tokens must not be negative")
        if request.overlap_tokens >= request.max_tokens:
            raise ChunkingError("overlap_tokens must be smaller than max_tokens")

        full_text, page_slices = _build_document_text(request)
        if not full_text:
            raise ChunkingError("parsed document contains no chunkable text")

        heading_stack: list[tuple[int, str]] = []
        chunks: list[DocumentChunk] = []
        ordinal = 0
        for page_slice in page_slices:
            if page_slice.end <= page_slice.start:
                continue
            raw_segments = _page_segments(full_text, page_slice, heading_stack)
            segments: list[_Segment] = []
            for segment in raw_segments:
                if (
                    token_counter_count(full_text, segment, self._token_counter)
                    > request.max_tokens
                ):
                    segments.extend(
                        _split_oversized_segment(
                            full_text,
                            segment,
                            max_tokens=request.max_tokens,
                            overlap_tokens=request.overlap_tokens,
                            token_counter=self._token_counter,
                        )
                    )
                else:
                    segments.append(segment)

            groups: list[list[_Segment]] = []
            current: list[_Segment] = []
            for segment in segments:
                if not current:
                    current = [segment]
                    continue
                same_section = current[-1].section_path == segment.section_path
                candidate_end = max(current[-1].end, segment.end)
                fits = (
                    self._token_counter.count(full_text[current[0].start : candidate_end])
                    <= request.max_tokens
                )
                if same_section and fits:
                    current.append(segment)
                else:
                    groups.append(current)
                    current = [segment]
            if current:
                groups.append(current)

            for group in groups:
                start = min(piece.start for piece in group)
                end = max(piece.end for piece in group)
                start, end = _trim_span(full_text, start, end)
                if end <= start:
                    continue
                chunk_text = full_text[start:end]
                token_count = max(1, self._token_counter.count(chunk_text))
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
                        language=detect_language(
                            chunk_text,
                            declared_language=request.declared_language,
                        )
                        or DocumentLanguage.ENGLISH,
                        section_path=list(group[0].section_path),
                        page=group[0].page,
                        start_offset=start,
                        end_offset=end,
                        token_count=token_count,
                        pipeline_version=request.pipeline_version,
                    )
                )
                ordinal += 1
        if not chunks:
            raise ChunkingError("parsed document produced no chunks")
        return chunks


def token_counter_count(
    full_text: str,
    segment: _Segment,
    token_counter: TokenCounter,
) -> int:
    return max(1, token_counter.count(full_text[segment.start : segment.end]))
