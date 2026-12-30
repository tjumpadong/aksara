"""Map contract chunks to index records and indexed records back to citations."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from pydantic import ValidationError

from aksara.domain.models import (
    DocumentChunk,
    DocumentMetadata,
    SearchResult,
)
from aksara.interfaces.search import IndexedChunk
from aksara.retrieval.authorization import normalized_department
from aksara.retrieval.errors import IndexRecordMappingError
from aksara.retrieval.normalization import ThaiLexicalProcessor

INDEX_DOCUMENT_FIELDS: tuple[str, ...] = (
    "chunk_id",
    "document_id",
    "version_id",
    "version",
    "ordinal",
    "title",
    "owner",
    "department",
    "classification",
    "language",
    "chunk_language",
    "effective_from",
    "effective_to",
    "source_reference",
    "section_path",
    "page",
    "start_offset",
    "end_offset",
    "token_count",
    "pipeline_version",
    "text",
    "lexical_text",
    "content_vector",
    "embedding_model_id",
    "tokenizer_config_version",
)

RESULT_SELECT_FIELDS: tuple[str, ...] = tuple(
    field_name
    for field_name in INDEX_DOCUMENT_FIELDS
    if field_name not in {"content_vector", "lexical_text"}
)


@dataclass(frozen=True)
class SearchIndexRecord:
    """Validated contract objects reconstructed from one indexed search record."""

    chunk: DocumentChunk
    document_metadata: DocumentMetadata
    embedding_model_id: str
    tokenizer_config_version: str


def map_indexed_chunk(
    indexed_chunk: IndexedChunk,
    *,
    lexical_processor: ThaiLexicalProcessor,
) -> dict[str, object]:
    """Derive one Azure AI Search document from an indexed chunk contract."""
    chunk = indexed_chunk.chunk
    metadata = indexed_chunk.document_metadata
    if not _all_finite(indexed_chunk.embedding):
        raise IndexRecordMappingError("chunk embedding contains a non-finite value")
    department = normalized_department(metadata.department)
    if department is None:
        raise IndexRecordMappingError("document metadata department must not be empty")
    analysis = lexical_processor.analyze(chunk.text)
    return {
        "chunk_id": chunk.chunk_id,
        "document_id": chunk.document_id,
        "version_id": chunk.version_id,
        "version": chunk.version,
        "ordinal": chunk.ordinal,
        "title": metadata.title,
        "owner": metadata.owner,
        "department": department,
        "classification": metadata.classification.value,
        "language": metadata.language.value,
        "chunk_language": chunk.language.value,
        "effective_from": _encode_date(metadata.effective_from),
        "effective_to": _encode_date(metadata.effective_to),
        "source_reference": metadata.source_reference,
        "section_path": list(chunk.section_path),
        "page": chunk.page,
        "start_offset": chunk.start_offset,
        "end_offset": chunk.end_offset,
        "token_count": chunk.token_count,
        "pipeline_version": chunk.pipeline_version,
        "text": chunk.text,
        "lexical_text": analysis.lexical_text,
        "content_vector": list(indexed_chunk.embedding),
        "embedding_model_id": indexed_chunk.embedding_model_id,
        "tokenizer_config_version": analysis.tokenizer_config_version,
    }


def map_index_record(record: Mapping[str, object]) -> SearchIndexRecord:
    """Validate and map one provider record back to shared contract models."""
    try:
        chunk = DocumentChunk(
            chunk_id=_require_str(record, "chunk_id"),
            document_id=_require_str(record, "document_id"),
            version_id=_require_str(record, "version_id"),
            version=_require_int(record, "version"),
            ordinal=_require_int(record, "ordinal"),
            text=_require_str(record, "text"),
            language=_require_str(record, "chunk_language", fallback_key="language"),
            section_path=_optional_str_sequence(record, "section_path"),
            page=_optional_int(record, "page"),
            start_offset=_require_int(record, "start_offset"),
            end_offset=_require_int(record, "end_offset"),
            token_count=_require_int(record, "token_count"),
            pipeline_version=_require_str(record, "pipeline_version"),
        )
        document_metadata = DocumentMetadata(
            title=_require_str(record, "title"),
            owner=_require_str(record, "owner"),
            department=_require_str(record, "department"),
            classification=_require_str(record, "classification"),
            language=_require_str(record, "language"),
            effective_from=_decode_date(record, "effective_from", required=True),
            effective_to=_decode_date(record, "effective_to", required=False),
            source_reference=_require_str(record, "source_reference"),
        )
    except ValidationError as exc:
        raise IndexRecordMappingError("index record does not satisfy contract models") from exc

    return SearchIndexRecord(
        chunk=chunk,
        document_metadata=document_metadata,
        embedding_model_id=_require_str(record, "embedding_model_id"),
        tokenizer_config_version=_require_str(record, "tokenizer_config_version"),
    )


def to_search_result(
    record: SearchIndexRecord,
    *,
    score: float,
    rank: int,
) -> SearchResult:
    """Build a citation-ready SearchResult preserving source metadata."""
    if not math.isfinite(score):
        raise IndexRecordMappingError("search result score must be finite")
    return SearchResult(
        chunk=record.chunk,
        document_metadata=record.document_metadata,
        score=score,
        rank=rank,
    )


def _encode_date(value: date | None) -> str | None:
    if value is None:
        return None
    return f"{value.isoformat()}T00:00:00Z"


def _decode_date(
    record: Mapping[str, object],
    field_name: str,
    *,
    required: bool,
) -> date | None:
    value = record.get(field_name)
    if value is None:
        if required:
            raise IndexRecordMappingError(f"index record missing {field_name}")
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            if "T" in value:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
            return date.fromisoformat(value)
        except ValueError as exc:
            raise IndexRecordMappingError(f"index record has invalid {field_name}") from exc
    raise IndexRecordMappingError(f"index record has invalid {field_name}")


def _require_str(
    record: Mapping[str, object],
    field_name: str,
    *,
    fallback_key: str | None = None,
) -> str:
    value = record.get(field_name)
    if value is None and fallback_key is not None:
        value = record.get(fallback_key)
    if not isinstance(value, str) or not value:
        raise IndexRecordMappingError(f"index record missing {field_name}")
    return value


def _require_int(record: Mapping[str, object], field_name: str) -> int:
    value = record.get(field_name)
    if not isinstance(value, int) or isinstance(value, bool):
        raise IndexRecordMappingError(f"index record has invalid {field_name}")
    return value


def _optional_int(record: Mapping[str, object], field_name: str) -> int | None:
    value = record.get(field_name)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise IndexRecordMappingError(f"index record has invalid {field_name}")
    return value


def _optional_str_sequence(record: Mapping[str, object], field_name: str) -> list[str]:
    value = record.get(field_name)
    if value is None:
        return []
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise IndexRecordMappingError(f"index record has invalid {field_name}")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise IndexRecordMappingError(f"index record has invalid {field_name}")
        items.append(item)
    return items


def _all_finite(values: Sequence[float]) -> bool:
    return all(math.isfinite(value) for value in values)
