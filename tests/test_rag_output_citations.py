import json

import pytest

from aksara.domain.enums import AnswerDisposition
from aksara.domain.models import SearchResult
from aksara.generation.citations import map_citations
from aksara.generation.output import (
    ModelClaim,
    ModelOutput,
    ModelOutputError,
    parse_model_output,
    validate_abstained_output,
    validate_answered_output,
)
from tests.support.errors import CitationValidationError, UnknownCitationError


def _answered_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "disposition": "answered",
        "answer": "Inspect the valve before restarting [C1].",
        "claims": [{"claim": "Inspect the valve", "citation_ids": ["C1"]}],
        "abstention_message": "",
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "```json\n{}\n```",
        '{"disposition":"answered"} trailing',
        "[]",
        json.dumps(_answered_payload(extra="unexpected")),
        json.dumps(_answered_payload(answer=123)),
        json.dumps(_answered_payload(disposition="ANSWERED")),
        json.dumps(_answered_payload(claims=[{"claim": "x", "citation_ids": []}])),
        json.dumps(
            _answered_payload(claims=[{"claim": "x", "citation_ids": ["C1"], "extra": "field"}])
        ),
        json.dumps(
            {
                key: value
                for key, value in _answered_payload().items()
                if key != "abstention_message"
            }
        ),
    ],
)
def test_parse_model_output_rejects_malformed_or_non_contract_output(raw: str) -> None:
    with pytest.raises(ModelOutputError):
        parse_model_output(raw)


def test_parse_model_output_accepts_grounded_answer_and_abstention() -> None:
    answered = parse_model_output(json.dumps(_answered_payload()))

    assert answered.disposition is AnswerDisposition.ANSWERED
    assert answered.answer.startswith("Inspect")
    assert answered.claims[0].citation_ids == ["C1"]

    abstained = parse_model_output(
        json.dumps(
            {
                "disposition": "abstained",
                "answer": "",
                "claims": [],
                "abstention_message": "Not covered.",
            }
        )
    )
    assert abstained.disposition is AnswerDisposition.ABSTAINED


def test_validate_answered_output_rejects_unknown_claim_and_inline_citations() -> None:
    claimed = ModelOutput(
        disposition=AnswerDisposition.ANSWERED,
        answer="Claim [C1].",
        claims=[ModelClaim(claim="Claim", citation_ids=["C9"])],
        abstention_message="",
    )
    with pytest.raises(UnknownCitationError):
        validate_answered_output(claimed, supplied=frozenset({"C1"}))

    inline = ModelOutput(
        disposition=AnswerDisposition.ANSWERED,
        answer="Claim [C9].",
        claims=[ModelClaim(claim="Claim", citation_ids=["C1"])],
        abstention_message="",
    )
    with pytest.raises(UnknownCitationError):
        validate_answered_output(inline, supplied=frozenset({"C1"}))


def test_validate_answered_output_requires_claims_and_inline_markers() -> None:
    no_claims = ModelOutput(
        disposition=AnswerDisposition.ANSWERED,
        answer="Claim [C1].",
        claims=[],
        abstention_message="",
    )
    with pytest.raises(CitationValidationError):
        validate_answered_output(no_claims, supplied=frozenset({"C1"}))

    no_markers = ModelOutput(
        disposition=AnswerDisposition.ANSWERED,
        answer="Claim without marker.",
        claims=[ModelClaim(claim="Claim", citation_ids=["C1"])],
        abstention_message="",
    )
    with pytest.raises(CitationValidationError):
        validate_answered_output(no_markers, supplied=frozenset({"C1"}))


def test_validate_answered_output_ignores_non_citation_bracketed_tokens() -> None:
    output = ModelOutput(
        disposition=AnswerDisposition.ANSWERED,
        answer="Inspect [see SOP-014] the valve [C1].",
        claims=[ModelClaim(claim="Inspect the valve", citation_ids=["C1"])],
        abstention_message="",
    )

    validated = validate_answered_output(output, supplied=frozenset({"C1"}))

    assert validated.cited_labels == ("C1",)

    unsupplied = ModelOutput(
        disposition=AnswerDisposition.ANSWERED,
        answer="Inspect [see SOP-014] the valve [C99].",
        claims=[ModelClaim(claim="Inspect the valve", citation_ids=["C1"])],
        abstention_message="",
    )
    with pytest.raises(UnknownCitationError):
        validate_answered_output(unsupplied, supplied=frozenset({"C1"}))


def test_validate_answered_output_returns_deduplicated_labels_in_numeric_order() -> None:
    output = ModelOutput(
        disposition=AnswerDisposition.ANSWERED,
        answer="Second [C2] and first [C1] and again [C2].",
        claims=[ModelClaim(claim="Second", citation_ids=["C2"])],
        abstention_message="",
    )

    validated = validate_answered_output(output, supplied=frozenset({"C1", "C2"}))

    assert validated.cited_labels == ("C1", "C2")
    assert validated.text == output.answer


def test_validate_abstained_output_enforces_empty_fields_and_falls_back() -> None:
    valid = ModelOutput(
        disposition=AnswerDisposition.ABSTAINED,
        answer="",
        claims=[],
        abstention_message="",
    )
    assert validate_abstained_output(valid, fallback_message="Fallback.") == "Fallback."

    missing_message = parse_model_output(
        json.dumps({"disposition": "abstained", "answer": "", "claims": []})
    )
    assert validate_abstained_output(missing_message, fallback_message="Fallback.") == "Fallback."

    with pytest.raises(ModelOutputError):
        validate_abstained_output(
            ModelOutput(
                disposition=AnswerDisposition.ABSTAINED,
                answer="Not empty",
                claims=[],
                abstention_message="No.",
            ),
            fallback_message="Fallback.",
        )


def test_map_citations_maps_contract_provenance_and_absolute_deep_link(
    sample_results: tuple[SearchResult, ...],
) -> None:
    first = sample_results[0]
    metadata = first.document_metadata.model_copy(
        update={"source_reference": "https://docs.example.test/sop-014"}
    )
    result = first.model_copy(update={"document_metadata": metadata})

    citations = map_citations(["C1"], [result])

    assert len(citations) == 1
    citation = citations[0]
    assert citation.citation_id == "C1"
    assert citation.document_id == result.chunk.document_id
    assert citation.version_id == result.chunk.version_id
    assert citation.version == result.chunk.version
    assert citation.chunk_id == result.chunk.chunk_id
    assert citation.document_title == metadata.title
    assert citation.section_path == result.chunk.section_path
    assert citation.page == result.chunk.page
    assert citation.effective_from == metadata.effective_from
    assert citation.deep_link == "https://docs.example.test/sop-014"


def test_map_citations_sets_deep_link_only_for_absolute_http_urls(
    sample_results: tuple[SearchResult, ...],
) -> None:
    result = sample_results[0]
    for reference in ("sop-ops-014", "/docs/sop-014", "ftp://example.test/sop"):
        metadata = result.document_metadata.model_copy(update={"source_reference": reference})
        labeled = result.model_copy(update={"document_metadata": metadata})
        assert map_citations(["C1"], [labeled])[0].deep_link is None


def test_map_citations_orders_by_label_and_rejects_unknown(
    sample_results: tuple[SearchResult, ...],
) -> None:
    citations = map_citations(["C2", "C1", "C2"], sample_results)

    assert [citation.citation_id for citation in citations] == ["C1", "C2"]
    with pytest.raises(UnknownCitationError):
        map_citations(["C404"], sample_results)
