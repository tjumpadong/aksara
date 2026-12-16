import asyncio

import pytest

from aksara.domain.models import Citation, SearchResult
from tests.fakes.llm import MockLLMProvider
from tests.support.builders import make_llm_request
from tests.support.errors import UnknownCitationError
from tests.support.reference import extract_citation_ids, map_citations


def test_extract_citation_ids_finds_labels_in_appearance_order() -> None:
    ids = extract_citation_ids("ดู [C1] และ [C2] และ [C1] ตามเอกสาร")

    assert ids == ("C1", "C2", "C1")
    assert extract_citation_ids("No citation markers here.") == ()


def test_map_citations_returns_label_order_without_duplicates_and_maps_provenance(
    sample_results: tuple[SearchResult, ...],
) -> None:
    citations = map_citations(["C2", "C1", "C2"], sample_results)

    assert all(isinstance(citation, Citation) for citation in citations)
    assert [citation.citation_id for citation in citations] == ["C1", "C2"]

    citation_by_id = {citation.citation_id: citation for citation in citations}
    first_result = sample_results[0]
    second_result = sample_results[1]
    first_citation = citation_by_id["C1"]
    second_citation = citation_by_id["C2"]
    assert first_citation.chunk_id == first_result.chunk.chunk_id
    assert second_citation.document_id == second_result.chunk.document_id
    assert second_citation.version_id == second_result.chunk.version_id
    assert second_citation.version == second_result.chunk.version
    assert second_citation.chunk_id == second_result.chunk.chunk_id
    assert second_citation.document_title == second_result.document_metadata.title
    assert second_citation.section_path == second_result.chunk.section_path
    assert second_citation.page == second_result.chunk.page
    assert second_citation.effective_from == second_result.document_metadata.effective_from
    assert second_citation.deep_link is None


def test_map_citations_derives_deep_link_only_from_absolute_http_url(
    sample_results: tuple[SearchResult, ...],
) -> None:
    url = "https://docs.example.test/synthetic/sop-ops-014"
    result = sample_results[0]
    metadata = result.document_metadata.model_copy(update={"source_reference": url})
    with_url = result.model_copy(update={"document_metadata": metadata})

    citations = map_citations(["C1"], (with_url,))

    assert citations[0].deep_link == url


def test_map_citations_accepts_empty_citation_list(
    sample_results: tuple[SearchResult, ...],
) -> None:
    assert map_citations([], sample_results) == ()


def test_map_citations_rejects_unknown_passage_id(
    sample_results: tuple[SearchResult, ...],
) -> None:
    with pytest.raises(UnknownCitationError) as error:
        map_citations(["C1", "C404"], sample_results)

    assert error.value.code == "unknown_citation"


def test_llm_response_citations_map_to_evidence_provenance(
    sample_results: tuple[SearchResult, ...],
) -> None:
    provider = MockLLMProvider()
    response = asyncio.run(provider.generate(make_llm_request("What should be inspected?")))
    citation_ids = extract_citation_ids(response.text)

    citations = map_citations(citation_ids, sample_results)

    assert citation_ids == ("C1",)
    assert len(citations) == 1
    assert citations[0].chunk_id == sample_results[0].chunk.chunk_id
    assert citations[0].document_title == sample_results[0].document_metadata.title


def test_unknown_citation_from_llm_text_is_rejected(
    sample_results: tuple[SearchResult, ...],
) -> None:
    provider = MockLLMProvider(response_text="Unsupported claim [C404].")
    response = asyncio.run(provider.generate(make_llm_request("Question?")))
    citation_ids = extract_citation_ids(response.text)

    with pytest.raises(UnknownCitationError):
        map_citations(citation_ids, sample_results)
