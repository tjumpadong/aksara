"""Evaluation observation and retrieval-capture models.

These models describe what the offline harness observes for one query. They
are harness-owned records, not public API contracts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aksara.domain.enums import DocumentLanguage
from aksara.domain.models import Answer, UserContext


class StrictFrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _validate_retrieved_candidates(
    retrieved: tuple[RetrievedCandidate, ...],
) -> None:
    ranks = tuple(candidate.rank for candidate in retrieved)
    expected_ranks = tuple(range(1, len(retrieved) + 1))
    if ranks != expected_ranks:
        raise ValueError("retrieved candidates must have sequential ranks starting at 1")
    chunk_ids = [candidate.chunk_id for candidate in retrieved]
    if len(set(chunk_ids)) != len(chunk_ids):
        raise ValueError("retrieved candidates must not repeat a chunk id")


class RetrievedCandidate(StrictFrozenModel):
    """One ranked retrieval candidate recorded by the evaluation harness."""

    chunk_id: str = Field(min_length=1, max_length=128)
    document_id: str = Field(min_length=1, max_length=128)
    version_id: str = Field(min_length=1, max_length=128)
    rank: int = Field(ge=1)
    score: float | None = None


class ClaimObservation(StrictFrozenModel):
    """One factual claim emitted by the generation stage and its cited labels."""

    claim: str = Field(min_length=1, max_length=4000)
    citation_ids: tuple[str, ...] = ()


class Observation(StrictFrozenModel):
    """Observed outcome for one evaluation query."""

    query_id: str = Field(min_length=1, max_length=128)
    answer: Answer
    retrieved: tuple[RetrievedCandidate, ...] = ()
    claims: tuple[ClaimObservation, ...] | None = None
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)
    degraded_flags: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_retrieved(self) -> Self:
        _validate_retrieved_candidates(self.retrieved)
        return self


class CaptureRecord(StrictFrozenModel):
    """Server-side retrieval capture joined to a request by request ID."""

    request_id: str = Field(min_length=1, max_length=128)
    retrieved: tuple[RetrievedCandidate, ...] = ()
    claims: tuple[ClaimObservation, ...] | None = None
    degraded_flags: tuple[str, ...] = ()
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_retrieved(self) -> Self:
        _validate_retrieved_candidates(self.retrieved)
        return self


@dataclass(frozen=True, slots=True)
class SubjectRequest:
    """One query submitted to a system under test."""

    query_id: str
    question: str
    language: DocumentLanguage
    user_context: UserContext
