from __future__ import annotations

import asyncio

import pytest

from aksara.evaluation.dataset import load_dataset
from aksara.evaluation.errors import EvaluationError
from aksara.evaluation.inspection import INSPECTION_VERSION, inspect_retrieval
from tests.evaluation.production_support import run_production_smoke
from tests.evaluation.support import GOLDEN_DATASET_PATH


def test_inspect_retrieval_reports_matches_missing_gold_and_metrics() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)
    report = asyncio.run(run_production_smoke())

    inspection = inspect_retrieval(report, dataset)

    assert inspection.inspection_version == INSPECTION_VERSION
    assert inspection.dataset.checksum == dataset.dataset_checksum
    assert inspection.summary.total_queries == 16
    assert inspection.summary.completed_queries == 16
    assert inspection.summary.answerable_queries == 13
    assert inspection.summary.queries_with_gold_evidence == 13
    assert inspection.summary.queries_with_all_gold_in_top5 == 10
    assert inspection.summary.queries_with_missing_gold == 3
    assert inspection.summary.missing_gold_chunk_count == 3
    assert inspection.summary.retrieval_error_count == 0

    by_id = {query.query_id: query for query in inspection.queries}
    multi_chunk = by_id["q-003"]
    assert multi_chunk.recall_at_5 == 1.0
    assert multi_chunk.mrr_at_10 == 1.0
    assert multi_chunk.missing_gold_chunk_ids == ()
    assert len(multi_chunk.matched_gold_chunk_ids) == 2
    assert all(item.retrieved_rank is not None for item in multi_chunk.gold_evidence)
    assert any(candidate.is_gold_chunk for candidate in multi_chunk.retrieved)

    cross_language = by_id["q-007"]
    assert cross_language.recall_at_5 == 0.0
    assert cross_language.missing_gold_chunk_ids == ("chk-eval-en-valve-001-01",)
    assert cross_language.missing_gold_document_ids == ("doc-eval-en-valve-001",)
    assert all(not candidate.matches_gold_document for candidate in cross_language.retrieved)

    abstained = by_id["q-015"]
    assert abstained.recall_at_5 is None
    assert abstained.mrr_at_10 is None
    assert abstained.gold_evidence == ()


def test_inspect_retrieval_supports_query_filter_and_rejects_unknown_or_mismatched() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)
    report = asyncio.run(run_production_smoke())

    filtered = inspect_retrieval(report, dataset, query_id="q-001")
    assert filtered.query_id == "q-001"
    assert len(filtered.queries) == 1
    assert filtered.queries[0].query_id == "q-001"
    assert filtered.summary.total_queries == 1
    assert filtered.queries[0].recall_at_5 == 1.0

    with pytest.raises(EvaluationError, match="unknown quality query id"):
        inspect_retrieval(report, dataset, query_id="q-does-not-exist")

    changed_dataset = report.manifest.dataset.model_copy(update={"checksum": "f" * 64})
    manifest = report.manifest.model_copy(update={"dataset": changed_dataset})
    mismatched_report = report.model_copy(update={"manifest": manifest})
    with pytest.raises(EvaluationError, match="checksum"):
        inspect_retrieval(mismatched_report, dataset)
