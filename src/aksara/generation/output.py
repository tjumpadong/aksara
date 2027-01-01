"""Strict parsing and validation of JSON-in-text model output."""

import json
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from aksara.domain.enums import AnswerDisposition
from aksara.domain.errors import CitationValidationError, UnknownCitationError
from aksara.generation.citations import (
    extract_citation_ids,
    sort_citation_ids,
)
from aksara.generation.guardrails import contains_sensitive_internal_text


class ModelClaim(BaseModel):
    """One factual claim and the supplied labels supporting it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim: str = Field(min_length=1, strict=True)
    citation_ids: list[StrictStr] = Field(min_length=1)


class ModelOutput(BaseModel):
    """The ``rag-v1`` JSON object returned by the model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    disposition: AnswerDisposition
    answer: str = Field(strict=True)
    claims: list[ModelClaim]
    abstention_message: str = Field(strict=True)


class ModelOutputError(Exception):
    """Raised when model text is not a strictly valid ``rag-v1`` output object."""


class SensitiveOutputError(ModelOutputError):
    """Raised when model output repeats protected instructions or secret material."""


@dataclass(frozen=True, slots=True)
class ValidatedAnswer:
    """Validated answered output with its cited evidence labels."""

    text: str
    cited_labels: tuple[str, ...]


def parse_model_output(text: str) -> ModelOutput:
    """Parse one JSON object from model text and validate its strict shape."""
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as error:
        raise ModelOutputError("model output is not valid JSON") from error
    if not isinstance(decoded, dict):
        raise ModelOutputError("model output must be a JSON object")
    if (
        decoded.get("disposition") == AnswerDisposition.ABSTAINED.value
        and "abstention_message" not in decoded
    ):
        decoded = {**decoded, "abstention_message": ""}
    try:
        return ModelOutput.model_validate(decoded)
    except ValidationError as error:
        raise ModelOutputError("model output does not match the rag-v1 schema") from error


def validate_abstained_output(output: ModelOutput, *, fallback_message: str) -> str:
    """Validate an abstained output and return its safe abstention message."""
    if output.disposition is not AnswerDisposition.ABSTAINED:
        raise ModelOutputError("output disposition is not abstained")
    if output.answer.strip():
        raise ModelOutputError("abstained output must have an empty answer")
    if output.claims:
        raise ModelOutputError("abstained output must have no claims")
    message = output.abstention_message.strip()
    if contains_sensitive_internal_text(message):
        raise SensitiveOutputError("abstention message contains protected internal text")
    return message if message else fallback_message


def validate_answered_output(
    output: ModelOutput,
    *,
    supplied: frozenset[str],
) -> ValidatedAnswer:
    """Validate answered output, claim citations, and inline markers."""
    if output.disposition is not AnswerDisposition.ANSWERED:
        raise ModelOutputError("output disposition is not answered")
    answer = output.answer.strip()
    if not answer:
        raise ModelOutputError("answered output must have a non-empty answer")
    if contains_sensitive_internal_text(answer):
        raise SensitiveOutputError("answer contains protected internal text")
    if not output.claims:
        raise CitationValidationError("answered output must include claims")

    cited: set[str] = set()
    for claim in output.claims:
        if not claim.claim.strip():
            raise ModelOutputError("claim text must be non-empty")
        for citation_id in claim.citation_ids:
            if citation_id not in supplied:
                raise UnknownCitationError(
                    f"citation {citation_id!r} does not match supplied evidence"
                )
            cited.add(citation_id)

    markers = extract_citation_ids(output.answer)
    for marker in markers:
        if marker not in supplied:
            raise UnknownCitationError(f"citation {marker!r} does not match supplied evidence")
        cited.add(marker)
    if not markers:
        raise CitationValidationError("answered output must include inline citations")

    return ValidatedAnswer(text=answer, cited_labels=sort_citation_ids(tuple(cited)))
