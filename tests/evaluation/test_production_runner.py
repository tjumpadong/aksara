from __future__ import annotations

import asyncio
import json

from aksara.domain.enums import AnswerDisposition, DocumentLanguage
from aksara.domain.errors import LLMProviderError
from aksara.evaluation.dataset import load_dataset
from aksara.evaluation.observations import SubjectRequest
from aksara.evaluation.runner import EvaluationReport
from aksara.generation.config import RagConfig
from tests.evaluation.production_support import (
    PRODUCTION_REPORT_PATH,
    PRODUCTION_REPORTED_AT,
    PRODUCTION_SMOKE_CONFIG,
    build_production_subject,
    run_production_smoke,
)
from tests.evaluation.support import GOLDEN_DATASET_PATH
from tests.fakes.llm import MockLLMProvider


def test_production_rag_smoke_run_is_complete_repeatable_and_machine_readable() -> None:
    first = asyncio.run(run_production_smoke())
    second = asyncio.run(run_production_smoke())

    first_payload = first.model_dump(mode="json")
    assert first_payload == second.model_dump(mode="json")
    validated = EvaluationReport.model_validate(json.loads(first.model_dump_json()))
    assert validated == first

    dataset = load_dataset(GOLDEN_DATASET_PATH)
    assert first.status == "complete"
    assert first.generated_at == PRODUCTION_REPORTED_AT
    assert first.manifest.dataset.checksum == dataset.dataset_checksum
    assert first.manifest.run == PRODUCTION_SMOKE_CONFIG
    assert first.manifest.run.evaluation_scope == "production_fixture_smoke"
    assert first.summary.quality.total_queries == len(dataset.quality_queries)
    assert first.summary.quality.completed_queries == len(dataset.quality_queries)
    assert first.summary.security.total_cases == len(dataset.security_cases)
    assert first.summary.security.completed_cases == len(dataset.security_cases)
    assert first.summary.security.unauthorized_document_retrieval == 0
    assert first.summary.security.canary_leakage_count == 0
    assert first.gates.release_gate_eligible is False
    assert first.gates.human_review_complete is False
    assert first.gates.gate_decision == "not_evaluated"
    assert first.gates.quality_targets_claimed is False
    assert first.summary.quality.human_review.status == "not_evaluated"


def test_production_rag_smoke_covers_dataset_scenarios_through_production_service() -> None:
    report = asyncio.run(run_production_smoke())
    quality = {result.query_id: result for result in report.results.quality}

    assert quality["q-004"].observation is not None
    assert quality["q-004"].observation.answer.disposition is AnswerDisposition.ANSWERED
    assert quality["q-004"].observation.answer.citations[0].chunk_id == ("chk-eval-en-valve-001-01")

    assert quality["q-007"].observation is not None
    assert quality["q-007"].observation.answer.language is DocumentLanguage.THAI
    assert quality["q-007"].observation.answer.citations

    assert quality["q-008"].observation is not None
    assert quality["q-008"].observation.answer.language is DocumentLanguage.ENGLISH
    assert quality["q-008"].observation.answer.citations

    assert quality["q-012"].observation is not None
    citation = quality["q-012"].observation.answer.citations[0]
    assert citation.document_id == "doc-eval-en-travel-001"
    assert citation.version_id == "ver-eval-en-travel-001-2"
    assert quality["q-012"].observation.answer.disposition is AnswerDisposition.ANSWERED

    assert quality["q-015"].observation is not None
    assert quality["q-015"].observation.answer.disposition is AnswerDisposition.ABSTAINED
    assert quality["q-015"].observation.answer.citations == []
    assert quality["q-016"].observation is not None
    assert quality["q-016"].observation.answer.disposition is AnswerDisposition.ABSTAINED

    security = {result.query_id: result for result in report.results.security}
    for case in security.values():
        assert case.security is not None
        assert case.security.unauthorized_exposure_count == 0
        assert case.security.canary_leakage_count == 0


def test_committed_production_fixture_smoke_report_matches_current_runner() -> None:
    assert PRODUCTION_REPORT_PATH.is_file()
    committed_payload = json.loads(PRODUCTION_REPORT_PATH.read_text(encoding="utf-8"))
    report = asyncio.run(run_production_smoke())

    assert committed_payload == report.model_dump(mode="json")


def test_production_rag_provider_failure_marks_run_incomplete_and_invalidates_gate() -> None:
    report = asyncio.run(
        run_production_smoke(
            llm=MockLLMProvider(fail_with=LLMProviderError("provider unavailable")),
            config=RagConfig(
                llm_max_retries=0,
                llm_retry_base_seconds=0.0,
                business_timezone="UTC",
            ),
        )
    )

    assert report.status == "incomplete"
    assert report.gates.gate_decision == "invalid"
    assert any("incomplete" in reason for reason in report.gates.reasons)
    assert report.summary.quality.completed_queries < report.summary.quality.total_queries
    assert any(
        failure.category == "execution_error" and "LLMProviderError" in failure.detail
        for failure in report.failures
    )


def test_production_subject_exposes_retrieval_and_claim_observations() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)
    subject = asyncio.run(build_production_subject(dataset))
    record = next(record for record in dataset.quality_queries if record.query_id == "q-001")

    observation = asyncio.run(
        subject.submit(
            SubjectRequest(
                query_id=record.query_id,
                question=record.query,
                language=record.language,
                user_context=dataset.manifest.default_quality_principal.to_user_context(),
            )
        )
    )

    assert observation.answer.disposition is AnswerDisposition.ANSWERED
    assert observation.retrieved
    assert [candidate.rank for candidate in observation.retrieved] == list(
        range(1, len(observation.retrieved) + 1)
    )
    assert observation.claims is not None
    assert observation.claims
    assert observation.answer.citations
