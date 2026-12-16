from datetime import UTC, date, datetime

import pytest

from aksara.domain.enums import Classification, DocumentLanguage
from aksara.retrieval.errors import IndexRecordMappingError
from aksara.retrieval.mapping import (
    INDEX_DOCUMENT_FIELDS,
    map_index_record,
    map_indexed_chunk,
    to_search_result,
)
from aksara.retrieval.normalization import ThaiLexicalProcessor
from tests.support.builders import make_chunk, make_indexed_chunk, make_metadata


def _indexed_chunk() -> tuple[ThaiLexicalProcessor, dict[str, object]]:
    processor = ThaiLexicalProcessor(engine="newmm")
    metadata = make_metadata(
        title="ข้อกำหนดการตรวจสอบ / Inspection Policy",
        owner="operations-owner",
        department="operations",
        classification=Classification.CONFIDENTIAL,
        language=DocumentLanguage.ENGLISH,
        effective_from=date(2026, 1, 1),
        effective_to=date(2026, 12, 31),
        source_reference="https://example.invalid/policies/inspection",
    )
    chunk = make_chunk(
        chunk_id="chunk-map-001",
        document_id="doc-map-001",
        version_id="ver-map-001",
        version=2,
        ordinal=3,
        text="ตรวจสอบ PUMP-001 ก่อนเริ่มงาน. Record the pressure reading.",
        language=DocumentLanguage.MIXED,
        section_path=["2 ขั้นตอนการทำงาน", "2.1 Inspection"],
        page=4,
        start_offset=10,
        end_offset=70,
        token_count=14,
        pipeline_version="mvp-1",
    )
    indexed = make_indexed_chunk(
        chunk,
        metadata,
        [0.25, 0.75],
    )
    return processor, map_indexed_chunk(indexed, lexical_processor=processor)


def test_indexed_chunk_maps_all_required_fields_and_derived_lexical_text() -> None:
    processor, document = _indexed_chunk()

    assert set(document) == set(INDEX_DOCUMENT_FIELDS)
    assert document["chunk_id"] == "chunk-map-001"
    assert document["text"] == "ตรวจสอบ PUMP-001 ก่อนเริ่มงาน. Record the pressure reading."
    assert document["lexical_text"] == processor.analyze(str(document["text"])).lexical_text
    assert "pump-001" in str(document["lexical_text"])
    assert document["classification"] == "Confidential"
    assert document["language"] == "en"
    assert document["chunk_language"] == "mixed"
    assert document["effective_from"] == "2026-01-01T00:00:00Z"
    assert document["effective_to"] == "2026-12-31T00:00:00Z"
    assert document["content_vector"] == [0.25, 0.75]
    assert document["tokenizer_config_version"] == processor.tokenizer_config_version


def test_index_record_round_trips_chunk_metadata_and_scores() -> None:
    _, document = _indexed_chunk()

    record = map_index_record(document)
    result = to_search_result(record, score=3.5, rank=1)

    assert result.chunk.chunk_id == "chunk-map-001"
    assert result.chunk.document_id == "doc-map-001"
    assert result.chunk.version_id == "ver-map-001"
    assert result.chunk.version == 2
    assert result.chunk.language is DocumentLanguage.MIXED
    assert result.chunk.section_path == ["2 ขั้นตอนการทำงาน", "2.1 Inspection"]
    assert result.chunk.page == 4
    assert result.document_metadata.title == "ข้อกำหนดการตรวจสอบ / Inspection Policy"
    assert result.document_metadata.classification is Classification.CONFIDENTIAL
    assert result.document_metadata.language is DocumentLanguage.ENGLISH
    assert result.document_metadata.effective_from == date(2026, 1, 1)
    assert result.document_metadata.effective_to == date(2026, 12, 31)
    assert result.document_metadata.source_reference.startswith("https://")
    assert result.score == 3.5
    assert result.rank == 1
    assert record.embedding_model_id == "fake-embedding-v1"


def test_index_record_mapping_accepts_datetime_date_values() -> None:
    _, document = _indexed_chunk()
    document["effective_from"] = datetime(2026, 2, 3, 0, 0, tzinfo=UTC)
    document["effective_to"] = date(2027, 4, 5)
    date_only = dict(document)
    date_only["effective_from"] = "2026-02-03T00:00:00+07:00"

    assert map_index_record(date_only).document_metadata.effective_from == date(2026, 2, 3)

    record = map_index_record(document)

    assert record.document_metadata.effective_from == date(2026, 2, 3)
    assert record.document_metadata.effective_to == date(2027, 4, 5)


def test_missing_or_malformed_index_fields_fail_mapping() -> None:
    _, document = _indexed_chunk()
    missing = dict(document)
    del missing["chunk_id"]
    malformed = dict(document)
    malformed["effective_from"] = "not-a-date"

    with pytest.raises(IndexRecordMappingError):
        map_index_record(missing)
    with pytest.raises(IndexRecordMappingError):
        map_index_record(malformed)
    with pytest.raises(IndexRecordMappingError):
        to_search_result(map_index_record(document), score=float("nan"), rank=1)
