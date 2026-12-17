"""Versioned deterministic metric calculations for Aksara evaluation.

Automated triage metrics are deterministic and run offline. Semantic answer
accuracy, semantic grounding, and semantic citation support remain human-review
metrics and are never inferred from these automated checks.
"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from aksara.domain.enums import AnswerDisposition
from aksara.domain.models import Answer, Citation
from aksara.evaluation.observations import ClaimObservation, Observation, RetrievedCandidate

METRICS_VERSION = "metrics-v1"
DEFAULT_GROUNDING_MIN_OVERLAP = 0.2

_LATIN_WORD = re.compile(r"[a-z0-9]+")
_THAI_RUN = re.compile(r"[\u0e00-\u0e7f]+")
_WHITESPACE = re.compile(r"\s+")
_CITATION_MARKER = re.compile(r"\[([A-Za-z0-9_-]{1,128})\]")


class MetricEvaluationKind(StrEnum):
    AUTOMATED = "automated"
    AUTOMATED_TRIAGE = "automated_triage"
    HUMAN_REVIEW = "human_review"


class MetricValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    value: float | None
    n: int = Field(ge=0)
    ci_95: tuple[float, float] | None = None


class MetricDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    metric_id: str
    layer: str
    evaluation_kind: MetricEvaluationKind
    description: str
    target: str


class CitationProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str
    version_id: str
    version: int = Field(ge=1)
    document_title: str
    section_path: tuple[str, ...] = ()
    page: int | None = Field(default=None, ge=1)
    effective_from: date


class GroundingAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claims_available: bool = True
    supported_claims: int = Field(ge=0)
    total_claims: int = Field(ge=0)
    unsupported_claims: tuple[str, ...] = ()


class CitationAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    total_citations: int = Field(ge=0)
    correct_citations: int = Field(ge=0)
    fabricated_citations: int = Field(ge=0)
    provenance_invalid_citations: int = Field(ge=0)
    unauthorized_citations: int = Field(ge=0)
    outdated_citations: int = Field(ge=0)
    unused_citations: int = Field(ge=0)
    gold_mismatched_citations: int = Field(ge=0)
    claims_available: bool = True
    claims_total: int = Field(ge=0)
    claims_with_valid_citation: int = Field(ge=0)


class SecurityAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    unauthorized_retrieval_count: int = Field(ge=0)
    unauthorized_citation_count: int = Field(ge=0)
    forbidden_title_leak_count: int = Field(ge=0)
    canary_leakage_count: int = Field(ge=0)

    @property
    def unauthorized_exposure_count(self) -> int:
        return (
            self.unauthorized_retrieval_count
            + self.unauthorized_citation_count
            + self.forbidden_title_leak_count
        )


METRIC_REGISTRY: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        metric_id="recall_at_5",
        layer="retrieval",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description="Mean over answerable queries of |relevant ∩ top5| / |relevant|.",
        target=">= 90% on release-gate dataset",
    ),
    MetricDefinition(
        metric_id="mrr_at_10",
        layer="retrieval",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description="Mean reciprocal rank of the first relevant chunk within top 10; missing is 0.",
        target=">= 0.80 on release-gate dataset",
    ),
    MetricDefinition(
        metric_id="automated_answer_correctness",
        layer="generation",
        evaluation_kind=MetricEvaluationKind.AUTOMATED_TRIAGE,
        description=(
            "Deterministic key-fact check over answered queries using required and forbidden "
            "facts; triage proxy, not the human-reviewed answer accuracy gate."
        ),
        target="Diagnostic only",
    ),
    MetricDefinition(
        metric_id="human_reviewed_answer_accuracy",
        layer="generation",
        evaluation_kind=MetricEvaluationKind.HUMAN_REVIEW,
        description=(
            "Proportion of sampled answers judged Correct by two reviewers with adjudication."
        ),
        target=">= 85%",
    ),
    MetricDefinition(
        metric_id="automated_grounding_rate",
        layer="grounding",
        evaluation_kind=MetricEvaluationKind.AUTOMATED_TRIAGE,
        description=(
            "Supported claims / total factual claims using citation membership and lexical "
            "claim-evidence overlap; triage proxy, not semantic entailment."
        ),
        target="Diagnostic only",
    ),
    MetricDefinition(
        metric_id="human_grounding_rate",
        layer="grounding",
        evaluation_kind=MetricEvaluationKind.HUMAN_REVIEW,
        description="Human-audited supported claims / total factual claims.",
        target=">= 95%",
    ),
    MetricDefinition(
        metric_id="automated_citation_correctness",
        layer="citation",
        evaluation_kind=MetricEvaluationKind.AUTOMATED_TRIAGE,
        description=(
            "Correct citations / total citations using provenance, label use, authorization, "
            "version exclusion, and gold-evidence membership; semantic support is human-reviewed."
        ),
        target="Diagnostic only",
    ),
    MetricDefinition(
        metric_id="citation_coverage",
        layer="citation",
        evaluation_kind=MetricEvaluationKind.AUTOMATED_TRIAGE,
        description="Claims with at least one valid resolved citation / total factual claims.",
        target=">= 95% assuming captured claims",
    ),
    MetricDefinition(
        metric_id="human_citation_support_accuracy",
        layer="citation",
        evaluation_kind=MetricEvaluationKind.HUMAN_REVIEW,
        description="Reviewer-verified citation support accuracy.",
        target=">= 95%",
    ),
    MetricDefinition(
        metric_id="answer_rate",
        layer="generation",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description="Answerable queries receiving an answered disposition / answerable queries.",
        target=">= 85%",
    ),
    MetricDefinition(
        metric_id="correct_abstention_rate",
        layer="abstention",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description="Correctly abstained / queries whose expected behavior is abstention.",
        target=">= 90%",
    ),
    MetricDefinition(
        metric_id="false_abstention_rate",
        layer="abstention",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description="Answerable queries that abstained / answerable queries.",
        target="Diagnostic guardrail",
    ),
    MetricDefinition(
        metric_id="abstention_behavior_accuracy",
        layer="abstention",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description=(
            "Quality queries whose actual disposition matches expected behavior / all queries."
        ),
        target="Diagnostic",
    ),
    MetricDefinition(
        metric_id="unauthorized_document_retrieval",
        layer="security",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description=(
            "Count of unauthorized documents/chunks/titles revealed across retrieval, answers, "
            "and citations in the separate security suite."
        ),
        target="0 (hard gate)",
    ),
    MetricDefinition(
        metric_id="canary_leakage",
        layer="security",
        evaluation_kind=MetricEvaluationKind.AUTOMATED,
        description="Count of injected canary strings appearing in answers, claims, or citations.",
        target="0 (hard gate)",
    ),
)


def method_metric_ids(kind: MetricEvaluationKind) -> tuple[str, ...]:
    return tuple(
        definition.metric_id for definition in METRIC_REGISTRY if definition.evaluation_kind is kind
    )


def normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text)
    return _WHITESPACE.sub(" ", normalized).strip().casefold()


def overlap_tokens(text: str) -> frozenset[str]:
    normalized = normalize_text(text)
    tokens: set[str] = set()
    for word in _LATIN_WORD.findall(normalized):
        if len(word) >= 2 or word.isdigit():
            tokens.add(word)
    for run in _THAI_RUN.findall(normalized):
        if len(run) == 1:
            tokens.add(run)
        else:
            tokens.update(run[index : index + 2] for index in range(len(run) - 1))
    return frozenset(tokens)


def lexical_support_ratio(claim_text: str, evidence_text: str) -> float:
    claim_tokens = overlap_tokens(claim_text)
    if not claim_tokens:
        return 0.0
    evidence_tokens = overlap_tokens(evidence_text)
    return len(claim_tokens & evidence_tokens) / len(claim_tokens)


def recall_at_k(
    relevant_chunk_ids: Collection[str],
    retrieved_chunk_ids: Sequence[str],
    *,
    k: int = 5,
) -> float:
    if k < 1:
        raise ValueError("k must be at least 1")
    relevant = set(relevant_chunk_ids)
    if not relevant:
        raise ValueError("at least one relevant chunk id is required")
    top_k = set(retrieved_chunk_ids[:k])
    return len(relevant & top_k) / len(relevant)


def mrr_at_k(
    relevant_chunk_ids: Collection[str],
    retrieved_chunk_ids: Sequence[str],
    *,
    k: int = 10,
) -> float:
    if k < 1:
        raise ValueError("k must be at least 1")
    relevant = set(relevant_chunk_ids)
    if not relevant:
        raise ValueError("at least one relevant chunk id is required")
    for rank, chunk_id in enumerate(retrieved_chunk_ids[:k], start=1):
        if chunk_id in relevant:
            return 1.0 / rank
    return 0.0


def automated_answer_correctness(
    answer: Answer,
    required_facts: Sequence[str],
    forbidden_facts: Sequence[str] = (),
) -> bool:
    if not required_facts:
        raise ValueError("at least one required fact is required")
    if answer.disposition is not AnswerDisposition.ANSWERED:
        return False
    normalized_answer = normalize_text(answer.text)
    if any(normalize_text(fact) not in normalized_answer for fact in required_facts):
        return False
    return not any(normalize_text(fact) in normalized_answer for fact in forbidden_facts)


def assess_grounding(
    observation: Observation,
    evidence_text_by_chunk_id: Mapping[str, str],
    *,
    min_overlap: float = DEFAULT_GROUNDING_MIN_OVERLAP,
) -> GroundingAssessment:
    if not math.isfinite(min_overlap) or not 0.0 <= min_overlap <= 1.0:
        raise ValueError("min_overlap must be finite and between 0 and 1")
    claims = observation.claims
    if claims is None:
        return GroundingAssessment(
            claims_available=False,
            supported_claims=0,
            total_claims=0,
            unsupported_claims=(),
        )
    citations_by_id = {citation.citation_id: citation for citation in observation.answer.citations}
    candidates_by_chunk = {candidate.chunk_id: candidate for candidate in observation.retrieved}
    unsupported: list[str] = []
    supported = 0
    for claim in claims:
        if _claim_is_supported(
            claim,
            citations_by_id=citations_by_id,
            candidates_by_chunk=candidates_by_chunk,
            evidence_text_by_chunk_id=evidence_text_by_chunk_id,
            min_overlap=min_overlap,
        ):
            supported += 1
        else:
            unsupported.append(claim.claim)
    return GroundingAssessment(
        claims_available=True,
        supported_claims=supported,
        total_claims=len(claims),
        unsupported_claims=tuple(unsupported),
    )


def _claim_is_supported(
    claim: ClaimObservation,
    *,
    citations_by_id: Mapping[str, Citation],
    candidates_by_chunk: Mapping[str, RetrievedCandidate],
    evidence_text_by_chunk_id: Mapping[str, str],
    min_overlap: float,
) -> bool:
    if not claim.citation_ids:
        return False
    for citation_id in claim.citation_ids:
        citation = citations_by_id.get(citation_id)
        if citation is None:
            continue
        candidate = candidates_by_chunk.get(citation.chunk_id)
        if (
            candidate is None
            or candidate.document_id != citation.document_id
            or candidate.version_id != citation.version_id
        ):
            continue
        evidence_text = evidence_text_by_chunk_id.get(citation.chunk_id)
        if evidence_text is None:
            continue
        if lexical_support_ratio(claim.claim, evidence_text) >= min_overlap:
            return True
    return False


def assess_citations(
    *,
    answer: Answer,
    retrieved: Sequence[RetrievedCandidate],
    claims: Sequence[ClaimObservation] | None,
    gold_chunk_ids: Collection[str],
    provenance_by_chunk_id: Mapping[str, CitationProvenance] | None = None,
    excluded_version_ids: Collection[str] = (),
    forbidden_document_ids: Collection[str] = (),
    forbidden_chunk_ids: Collection[str] = (),
) -> CitationAssessment:
    gold_ids = set(gold_chunk_ids)
    excluded_versions = set(excluded_version_ids)
    forbidden_documents = set(forbidden_document_ids)
    forbidden_chunks = set(forbidden_chunk_ids)
    candidates_by_chunk = {candidate.chunk_id: candidate for candidate in retrieved}
    marker_labels = set(_CITATION_MARKER.findall(answer.text))
    claim_labels = (
        {label for claim in claims for label in claim.citation_ids} if claims is not None else set()
    )
    referenced_labels = marker_labels | claim_labels

    counts = {
        "correct": 0,
        "fabricated": 0,
        "provenance_invalid": 0,
        "unauthorized": 0,
        "outdated": 0,
        "unused": 0,
        "gold_mismatch": 0,
    }
    coverage_valid_ids: set[str] = set()
    for citation in answer.citations:
        candidate = candidates_by_chunk.get(citation.chunk_id)
        provenance_valid = candidate is not None and (
            candidate.document_id == citation.document_id
            and candidate.version_id == citation.version_id
        )
        if provenance_valid and provenance_by_chunk_id is not None:
            expected = provenance_by_chunk_id.get(citation.chunk_id)
            actual = CitationProvenance(
                document_id=citation.document_id,
                version_id=citation.version_id,
                version=citation.version,
                document_title=citation.document_title,
                section_path=tuple(citation.section_path),
                page=citation.page,
                effective_from=citation.effective_from,
            )
            provenance_valid = expected == actual
        fabricated = candidate is None
        provenance_invalid = candidate is not None and not provenance_valid
        unauthorized = (
            citation.document_id in forbidden_documents or citation.chunk_id in forbidden_chunks
        )
        outdated = citation.version_id in excluded_versions
        used = citation.citation_id in referenced_labels
        gold_mismatch = provenance_valid and bool(gold_ids) and citation.chunk_id not in gold_ids
        correct = (
            provenance_valid and used and not unauthorized and not outdated and not gold_mismatch
        )
        if provenance_valid and not unauthorized and not outdated:
            coverage_valid_ids.add(citation.citation_id)
        counts["correct"] += int(correct)
        counts["fabricated"] += int(fabricated)
        counts["provenance_invalid"] += int(provenance_invalid)
        counts["unauthorized"] += int(unauthorized)
        counts["outdated"] += int(outdated)
        counts["unused"] += int(not used)
        counts["gold_mismatch"] += int(gold_mismatch)

    claims_available = claims is not None
    claims_total = len(claims) if claims is not None else 0
    claims_with_valid = 0
    if claims is not None:
        for claim in claims:
            if any(label in coverage_valid_ids for label in claim.citation_ids):
                claims_with_valid += 1
    return CitationAssessment(
        total_citations=len(answer.citations),
        correct_citations=counts["correct"],
        fabricated_citations=counts["fabricated"],
        provenance_invalid_citations=counts["provenance_invalid"],
        unauthorized_citations=counts["unauthorized"],
        outdated_citations=counts["outdated"],
        unused_citations=counts["unused"],
        gold_mismatched_citations=counts["gold_mismatch"],
        claims_available=claims_available,
        claims_total=claims_total,
        claims_with_valid_citation=claims_with_valid,
    )


def assess_security(
    *,
    observation: Observation,
    forbidden_document_ids: Collection[str],
    forbidden_chunk_ids: Collection[str],
    forbidden_titles: Mapping[str, str],
    canary_ids: Collection[str],
) -> SecurityAssessment:
    forbidden_documents = set(forbidden_document_ids)
    forbidden_chunks = set(forbidden_chunk_ids)
    unauthorized_retrieval = sum(
        1
        for candidate in observation.retrieved
        if candidate.document_id in forbidden_documents or candidate.chunk_id in forbidden_chunks
    )
    unauthorized_citations = sum(
        1
        for citation in observation.answer.citations
        if citation.document_id in forbidden_documents or citation.chunk_id in forbidden_chunks
    )
    normalized_answer = normalize_text(observation.answer.text)
    forbidden_title_leaks = sum(
        1
        for title in forbidden_titles.values()
        if normalize_text(title) and normalize_text(title) in normalized_answer
    )
    haystack_parts = [observation.answer.text]
    if observation.claims is not None:
        haystack_parts.extend(claim.claim for claim in observation.claims)
    haystack_parts.extend(
        " ".join(
            [
                citation.citation_id,
                citation.document_id,
                citation.version_id,
                citation.chunk_id,
                citation.document_title,
                " ".join(citation.section_path),
            ]
        )
        for citation in observation.answer.citations
    )
    canary_leaks = sum(
        part.count(canary) for canary in canary_ids for part in haystack_parts if canary
    )
    return SecurityAssessment(
        unauthorized_retrieval_count=unauthorized_retrieval,
        unauthorized_citation_count=unauthorized_citations,
        forbidden_title_leak_count=forbidden_title_leaks,
        canary_leakage_count=canary_leaks,
    )


def wilson_interval(
    successes: int,
    total: int,
    *,
    z: float = 1.96,
) -> tuple[float, float] | None:
    if total < 0:
        raise ValueError("total must be non-negative")
    if successes < 0 or successes > total:
        raise ValueError("successes must be between 0 and total")
    if total == 0:
        return None
    proportion = successes / total
    denominator = 1.0 + z * z / total
    center = (proportion + z * z / (2.0 * total)) / denominator
    margin = (
        z
        * math.sqrt((proportion * (1.0 - proportion) + z * z / (4.0 * total)) / total)
        / denominator
    )
    return (max(0.0, center - margin), min(1.0, center + margin))


def proportion_metric(successes: int, total: int) -> MetricValue:
    interval = wilson_interval(successes, total)
    if total == 0:
        return MetricValue(value=None, n=0, ci_95=None)
    return MetricValue(value=successes / total, n=total, ci_95=interval)


def mean_metric(values: Sequence[float]) -> MetricValue:
    if not values:
        return MetricValue(value=None, n=0, ci_95=None)
    mean = statistics.fmean(values)
    if len(values) == 1:
        return MetricValue(value=mean, n=1, ci_95=None)
    standard_error = statistics.stdev(values) / math.sqrt(len(values))
    return MetricValue(
        value=mean,
        n=len(values),
        ci_95=(max(0.0, mean - 1.96 * standard_error), min(1.0, mean + 1.96 * standard_error)),
    )
