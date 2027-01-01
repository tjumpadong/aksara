from __future__ import annotations

from datetime import datetime

from aksara.domain.enums import AnswerDisposition
from aksara.evaluation.dataset import GoldenDataset
from aksara.evaluation.errors import EvaluationError
from aksara.evaluation.metrics import mrr_at_k, recall_at_k
from aksara.evaluation.observations import StrictFrozenModel
from aksara.evaluation.runner import DatasetSummary, EvaluationReport, RunConfiguration

INSPECTION_VERSION = "retrieval-inspection-v1"


class GoldEvidenceInspection(StrictFrozenModel):
    document_id: str
    version_id: str
    chunk_id: str
    quote: str
    retrieved_rank: int | None = None
    matched_document_rank: int | None = None


class RetrievedCandidateInspection(StrictFrozenModel):
    rank: int
    chunk_id: str
    document_id: str
    version_id: str
    score: float | None = None
    is_gold_chunk: bool
    matches_gold_document: bool


class QueryRetrievalInspection(StrictFrozenModel):
    query_id: str
    query: str
    language: str
    strata: tuple[str, ...]
    scenarios: tuple[str, ...]
    expected_answerable: bool
    expected_behavior: AnswerDisposition
    error: str | None = None
    gold_evidence: tuple[GoldEvidenceInspection, ...] = ()
    retrieved: tuple[RetrievedCandidateInspection, ...] = ()
    matched_gold_chunk_ids: tuple[str, ...] = ()
    missing_gold_chunk_ids: tuple[str, ...] = ()
    matched_gold_document_ids: tuple[str, ...] = ()
    missing_gold_document_ids: tuple[str, ...] = ()
    recall_at_5: float | None = None
    mrr_at_10: float | None = None


class RetrievalInspectionSummary(StrictFrozenModel):
    total_queries: int
    completed_queries: int
    answerable_queries: int
    queries_with_gold_evidence: int
    queries_with_all_gold_in_top5: int
    queries_with_missing_gold: int
    missing_gold_chunk_count: int
    retrieval_error_count: int


class RetrievalInspection(StrictFrozenModel):
    inspection_version: str = INSPECTION_VERSION
    report_generated_at: datetime
    dataset: DatasetSummary
    run: RunConfiguration
    query_id: str | None = None
    queries: tuple[QueryRetrievalInspection, ...]
    summary: RetrievalInspectionSummary


def inspect_retrieval(
    report: EvaluationReport,
    dataset: GoldenDataset,
    *,
    query_id: str | None = None,
) -> RetrievalInspection:
    if report.manifest.dataset.checksum != dataset.dataset_checksum:
        raise EvaluationError(
            "report dataset checksum does not match the loaded dataset; "
            "retrieval inspection requires the same pinned dataset version"
        )
    records = dataset.quality_queries
    if query_id is not None:
        records = tuple(record for record in dataset.quality_queries if record.query_id == query_id)
        if not records:
            raise EvaluationError(f"unknown quality query id: {query_id}")

    results_by_id = {result.query_id: result for result in report.results.quality}
    inspections: list[QueryRetrievalInspection] = []
    for record in records:
        result = results_by_id.get(record.query_id)
        error = result.error if result is not None else "query result missing from report"
        observation = result.observation if result is not None else None
        retrieved = observation.retrieved if observation is not None else ()
        candidate_by_chunk = {candidate.chunk_id: candidate for candidate in retrieved}
        retrieved_pairs = {(candidate.document_id, candidate.version_id) for candidate in retrieved}
        gold_chunk_ids = {evidence.chunk_id for evidence in record.gold_evidence}
        gold_pairs = {
            (evidence.document_id, evidence.version_id) for evidence in record.gold_evidence
        }
        gold_versions_by_document: dict[str, set[str]] = {}
        for evidence in record.gold_evidence:
            gold_versions_by_document.setdefault(evidence.document_id, set()).add(
                evidence.version_id
            )

        gold_inspections = tuple(
            GoldEvidenceInspection(
                document_id=evidence.document_id,
                version_id=evidence.version_id,
                chunk_id=evidence.chunk_id,
                quote=evidence.quote,
                retrieved_rank=(
                    candidate_by_chunk[evidence.chunk_id].rank
                    if evidence.chunk_id in candidate_by_chunk
                    else None
                ),
                matched_document_rank=next(
                    (
                        candidate.rank
                        for candidate in retrieved
                        if candidate.document_id == evidence.document_id
                        and candidate.version_id == evidence.version_id
                    ),
                    None,
                ),
            )
            for evidence in record.gold_evidence
        )
        candidate_inspections = tuple(
            RetrievedCandidateInspection(
                rank=candidate.rank,
                chunk_id=candidate.chunk_id,
                document_id=candidate.document_id,
                version_id=candidate.version_id,
                score=candidate.score,
                is_gold_chunk=candidate.chunk_id in gold_chunk_ids,
                matches_gold_document=(candidate.document_id, candidate.version_id) in gold_pairs,
            )
            for candidate in retrieved
        )
        retrieved_chunk_ids = [candidate.chunk_id for candidate in retrieved]
        matched_chunks = tuple(sorted(gold_chunk_ids & set(retrieved_chunk_ids)))
        missing_chunks = tuple(sorted(gold_chunk_ids - set(retrieved_chunk_ids)))
        matched_documents = tuple(
            sorted(
                document_id
                for document_id, version_ids in gold_versions_by_document.items()
                if any((document_id, version_id) in retrieved_pairs for version_id in version_ids)
            )
        )
        missing_documents = tuple(sorted(set(gold_versions_by_document) - set(matched_documents)))
        retrieval_applicable = (
            record.expected_answerable and bool(gold_chunk_ids) and observation is not None
        )
        recall = (
            recall_at_k(gold_chunk_ids, retrieved_chunk_ids, k=5) if retrieval_applicable else None
        )
        mrr = mrr_at_k(gold_chunk_ids, retrieved_chunk_ids, k=10) if retrieval_applicable else None
        inspections.append(
            QueryRetrievalInspection(
                query_id=record.query_id,
                query=record.query,
                language=record.language.value,
                strata=record.strata,
                scenarios=record.scenarios,
                expected_answerable=record.expected_answerable,
                expected_behavior=record.expected_behavior,
                error=error,
                gold_evidence=gold_inspections,
                retrieved=candidate_inspections,
                matched_gold_chunk_ids=matched_chunks,
                missing_gold_chunk_ids=missing_chunks,
                matched_gold_document_ids=matched_documents,
                missing_gold_document_ids=missing_documents,
                recall_at_5=recall,
                mrr_at_10=mrr,
            )
        )

    queries = tuple(inspections)
    with_gold = [item for item in queries if item.gold_evidence]
    summary = RetrievalInspectionSummary(
        total_queries=len(queries),
        completed_queries=sum(1 for item in queries if item.error is None),
        answerable_queries=sum(1 for item in queries if item.expected_answerable),
        queries_with_gold_evidence=len(with_gold),
        queries_with_all_gold_in_top5=sum(1 for item in with_gold if item.recall_at_5 == 1.0),
        queries_with_missing_gold=sum(1 for item in with_gold if item.missing_gold_chunk_ids),
        missing_gold_chunk_count=sum(len(item.missing_gold_chunk_ids) for item in queries),
        retrieval_error_count=sum(1 for item in queries if item.error is not None),
    )
    return RetrievalInspection(
        report_generated_at=report.generated_at,
        dataset=report.manifest.dataset,
        run=report.manifest.run,
        query_id=query_id,
        queries=queries,
        summary=summary,
    )
