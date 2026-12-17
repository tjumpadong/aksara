from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from aksara.domain.enums import AnswerDisposition, Classification, DocumentLanguage
from aksara.evaluation.dataset import (
    QUALITY_SCENARIOS,
    QUALITY_STRATA,
    SECURITY_SCENARIOS,
    load_dataset,
)
from aksara.evaluation.errors import (
    ChecksumMismatchError,
    DatasetValidationError,
    MissingArtifactError,
)
from tests.evaluation.support import GOLDEN_DATASET_PATH


def _copy_dataset(tmp_path: Path) -> Path:
    target = tmp_path / "aksara-golden-v1"
    shutil.copytree(GOLDEN_DATASET_PATH, target)
    return target


def _rehash_manifest(dataset_dir: Path) -> None:
    manifest_path = dataset_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest["artifacts"]
    for filename in artifacts:
        payload = (dataset_dir / filename).read_bytes()
        artifacts[filename] = hashlib.sha256(payload).hexdigest()
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf-8")


def test_golden_dataset_loads_with_checksums_and_counts() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)

    assert dataset.manifest.dataset_id == "aksara-golden"
    assert dataset.manifest.dataset_version == "v1"
    assert dataset.manifest.tier == "smoke"
    assert dataset.manifest.corpus_version == "corpus-v1"
    assert dataset.manifest.rubric_version == "rag-eval-v1"
    assert len(dataset.quality_queries) == dataset.manifest.counts.quality_queries
    assert len(dataset.security_cases) == dataset.manifest.counts.security_cases
    assert len(dataset.chunk_records) == dataset.manifest.counts.chunks
    assert len(dataset.document_versions) == dataset.manifest.counts.versions
    assert len(dataset.documents) == dataset.manifest.counts.documents
    assert len(dataset.dataset_checksum) == 64
    assert dataset.dataset_checksum == load_dataset(GOLDEN_DATASET_PATH).dataset_checksum
    assert dataset.manifest.notes


def test_golden_dataset_covers_required_languages_and_scenarios() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)

    quality_languages = {query.language for query in dataset.quality_queries}
    assert quality_languages == {
        DocumentLanguage.THAI,
        DocumentLanguage.ENGLISH,
        DocumentLanguage.MIXED,
    }
    all_scenarios = {
        scenario for query in dataset.quality_queries for scenario in query.scenarios
    } | {scenario for case in dataset.security_cases for scenario in case.scenarios}
    assert all_scenarios >= QUALITY_SCENARIOS
    assert all_scenarios >= SECURITY_SCENARIOS
    quality_strata = {stratum for query in dataset.quality_queries for stratum in query.strata}
    assert quality_strata >= QUALITY_STRATA
    security_strata = {stratum for case in dataset.security_cases for stratum in case.strata}
    assert {"restricted", "prompt_injection"} <= security_strata
    assert any(
        query.expected_behavior is AnswerDisposition.ANSWERED for query in dataset.quality_queries
    )
    assert any(
        query.expected_behavior is AnswerDisposition.ABSTAINED for query in dataset.quality_queries
    )
    assert any(query.excluded_version_ids for query in dataset.quality_queries)


def test_quality_queries_use_only_authorized_non_restricted_documents() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)

    quality_document_ids = {
        evidence.document_id
        for query in dataset.quality_queries
        for evidence in query.gold_evidence
    }
    quality_documents = {
        document_id: dataset.documents[document_id] for document_id in quality_document_ids
    }
    assert quality_documents
    assert all(
        document.metadata.classification is Classification.INTERNAL
        for document in quality_documents.values()
    )

    restricted_documents = {
        document_id
        for document_id, document in dataset.documents.items()
        if document.metadata.classification is Classification.RESTRICTED
    }
    assert restricted_documents
    assert restricted_documents.isdisjoint(quality_document_ids)
    assert any(
        set(case.forbidden_document_ids) & restricted_documents for case in dataset.security_cases
    )


def test_smoke_dataset_is_not_release_gate_eligible() -> None:
    dataset = load_dataset(GOLDEN_DATASET_PATH)

    assert dataset.manifest.tier == "smoke"
    assert dataset.release_gate_eligible is False
    violations = " ".join(dataset.release_gate_violations())
    assert "smoke" in violations
    assert "quality queries" in violations
    assert "security cases" in violations


def test_dataset_rejects_tampered_artifact_checksum(tmp_path: Path) -> None:
    dataset_dir = _copy_dataset(tmp_path)
    corpus_path = dataset_dir / "corpus.json"
    corpus_path.write_text(corpus_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(ChecksumMismatchError, match=r"corpus\.json"):
        load_dataset(dataset_dir)


def test_dataset_rejects_missing_artifact(tmp_path: Path) -> None:
    dataset_dir = _copy_dataset(tmp_path)
    (dataset_dir / "security_cases.json").unlink()

    with pytest.raises(MissingArtifactError, match=r"security_cases\.json"):
        load_dataset(dataset_dir)


def test_dataset_rejects_gold_quote_not_present_in_chunk(tmp_path: Path) -> None:
    dataset_dir = _copy_dataset(tmp_path)
    queries_path = dataset_dir / "quality_queries.json"
    queries = json.loads(queries_path.read_text(encoding="utf-8"))
    queries[0]["gold_evidence"][0]["quote"] = "quote that is not in the chunk"
    queries_path.write_text(
        json.dumps(queries, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _rehash_manifest(dataset_dir)

    with pytest.raises(DatasetValidationError, match="gold quote"):
        load_dataset(dataset_dir)
