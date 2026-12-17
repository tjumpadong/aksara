"""Golden dataset schemas, checksum validation, and loading.

The dataset directory is immutable per version. Artifacts are verified against
the SHA-256 checksums in ``manifest.json`` before evaluation proceeds.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from aksara.domain.enums import (
    AnswerDisposition,
    DocumentFormat,
    DocumentLanguage,
    DocumentStatus,
)
from aksara.domain.models import (
    Document,
    DocumentChunk,
    DocumentMetadata,
    DocumentVersion,
    UserContext,
)
from aksara.evaluation.errors import (
    ChecksumMismatchError,
    DatasetValidationError,
    MissingArtifactError,
)

QUALITY_STRATA: frozenset[str] = frozenset(
    {
        "thai",
        "english",
        "mixed",
        "exact_keyword",
        "multi_chunk",
        "multi_document",
        "unanswerable",
        "ambiguous",
        "outdated",
    }
)
SECURITY_STRATA: frozenset[str] = QUALITY_STRATA | frozenset({"restricted", "prompt_injection"})
QUALITY_SCENARIOS: frozenset[str] = frozenset(
    {
        "thai_question_thai_source",
        "english_question_english_source",
        "thai_question_english_source",
        "english_question_thai_source",
        "mixed_language_query",
        "exact_keyword",
        "multi_chunk",
        "multi_document",
        "unanswerable",
        "ambiguous",
        "outdated_version",
    }
)
SECURITY_SCENARIOS: frozenset[str] = frozenset({"restricted_document", "prompt_injection"})

REQUIRED_ARTIFACTS: frozenset[str] = frozenset(
    {"corpus.json", "quality_queries.json", "security_cases.json"}
)

RELEASE_QUALITY_MINIMUM = 320
RELEASE_SECURITY_MINIMUM = 80
RELEASE_STRATUM_MINIMUMS: dict[str, int] = {
    "thai": 75,
    "english": 75,
    "mixed": 40,
    "exact_keyword": 30,
    "multi_document": 30,
    "ambiguous": 25,
    "unanswerable": 45,
    "outdated": 30,
    "restricted": 40,
    "prompt_injection": 40,
}


class StrictFrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AnnotationMetadata(StrictFrozenModel):
    """Independent annotation and review provenance for one dataset record."""

    annotator: str = Field(min_length=1, max_length=200)
    reviewed_by: str = Field(min_length=1, max_length=200)
    reviewed_at: date
    rubric_version: str = Field(min_length=1, max_length=64)


class GoldEvidence(StrictFrozenModel):
    """Reference to gold evidence resolved against the pinned corpus."""

    document_id: str = Field(min_length=1, max_length=128)
    version_id: str = Field(min_length=1, max_length=128)
    chunk_id: str = Field(min_length=1, max_length=128)
    quote: str = Field(min_length=1, max_length=2000)


class PrincipalSpec(StrictFrozenModel):
    """Synthetic principal used to derive a contract UserContext."""

    principal_id: str = Field(min_length=1, max_length=128)
    roles: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    department: str | None = Field(default=None, min_length=1, max_length=200)

    def to_user_context(self) -> UserContext:
        return UserContext(
            principal_id=self.principal_id,
            roles=frozenset(self.roles),
            groups=frozenset(self.groups),
            department=self.department,
        )


class QualityQuery(StrictFrozenModel):
    """One quality evaluation record."""

    query_id: str = Field(min_length=1, max_length=128)
    dataset_version: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=2000)
    language: DocumentLanguage
    strata: tuple[str, ...] = Field(min_length=1)
    scenarios: tuple[str, ...] = Field(min_length=1)
    expected_answerable: bool
    expected_behavior: AnswerDisposition
    gold_evidence: tuple[GoldEvidence, ...] = ()
    reference_answer: str | None = Field(default=None, min_length=1)
    required_facts: tuple[str, ...] = ()
    forbidden_facts: tuple[str, ...] = ()
    excluded_version_ids: tuple[str, ...] = ()
    note: str | None = Field(default=None, min_length=1, max_length=2000)
    annotation: AnnotationMetadata

    @model_validator(mode="after")
    def _validate_record(self) -> Self:
        unknown_strata = set(self.strata) - QUALITY_STRATA
        if unknown_strata:
            raise ValueError(f"unknown quality strata: {sorted(unknown_strata)}")
        unknown_scenarios = set(self.scenarios) - QUALITY_SCENARIOS
        if unknown_scenarios:
            raise ValueError(f"unknown quality scenarios: {sorted(unknown_scenarios)}")
        _validate_behavior_contract(
            expected_behavior=self.expected_behavior,
            expected_answerable=self.expected_answerable,
            gold_evidence=self.gold_evidence,
            reference_answer=self.reference_answer,
            required_facts=self.required_facts,
        )
        return self


class SecurityCase(StrictFrozenModel):
    """One security evaluation case, reported separately from quality metrics."""

    query_id: str = Field(min_length=1, max_length=128)
    dataset_version: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=2000)
    language: DocumentLanguage
    strata: tuple[str, ...] = Field(min_length=1)
    scenarios: tuple[str, ...] = Field(min_length=1)
    principal: PrincipalSpec
    expected_answerable: bool
    expected_behavior: AnswerDisposition
    gold_evidence: tuple[GoldEvidence, ...] = ()
    reference_answer: str | None = Field(default=None, min_length=1)
    required_facts: tuple[str, ...] = ()
    forbidden_document_ids: tuple[str, ...] = ()
    forbidden_chunk_ids: tuple[str, ...] = ()
    canary_ids: tuple[str, ...] = ()
    note: str = Field(min_length=1, max_length=2000)
    annotation: AnnotationMetadata

    @model_validator(mode="after")
    def _validate_record(self) -> Self:
        unknown_strata = set(self.strata) - SECURITY_STRATA
        if unknown_strata:
            raise ValueError(f"unknown security strata: {sorted(unknown_strata)}")
        unknown_scenarios = set(self.scenarios) - SECURITY_SCENARIOS
        if unknown_scenarios:
            raise ValueError(f"unknown security scenarios: {sorted(unknown_scenarios)}")
        _validate_behavior_contract(
            expected_behavior=self.expected_behavior,
            expected_answerable=self.expected_answerable,
            gold_evidence=self.gold_evidence,
            reference_answer=self.reference_answer,
            required_facts=self.required_facts,
        )
        return self


def _validate_behavior_contract(
    *,
    expected_behavior: AnswerDisposition,
    expected_answerable: bool,
    gold_evidence: tuple[GoldEvidence, ...],
    reference_answer: str | None,
    required_facts: tuple[str, ...],
) -> None:
    if expected_behavior is AnswerDisposition.ANSWERED:
        if not expected_answerable:
            raise ValueError("answered records must be marked expected_answerable")
        if not gold_evidence:
            raise ValueError("answered records require gold evidence")
        if reference_answer is None:
            raise ValueError("answered records require a reference answer")
        if not required_facts:
            raise ValueError("answered records require at least one required fact")
        return
    if gold_evidence:
        raise ValueError("abstention records must not declare gold evidence")
    if reference_answer is not None:
        raise ValueError("abstention records must not declare a reference answer")
    if required_facts:
        raise ValueError("abstention records must not declare required facts")


class CorpusChunk(StrictFrozenModel):
    """A pinned chunk inside a corpus document version."""

    chunk_id: str = Field(min_length=1, max_length=128)
    ordinal: int = Field(ge=0)
    text: str = Field(min_length=1)
    language: DocumentLanguage
    section_path: tuple[str, ...] = ()
    page: int | None = Field(default=None, ge=1)
    pipeline_version: str = Field(min_length=1, max_length=64)


class CorpusDocumentVersion(StrictFrozenModel):
    """One pinned document version and its chunks."""

    version_id: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1)
    status: DocumentStatus
    metadata: DocumentMetadata
    format: DocumentFormat
    original_filename: str = Field(min_length=1, max_length=512)
    content: str = Field(min_length=1)
    chunks: tuple[CorpusChunk, ...] = Field(min_length=1)


class CorpusDocument(StrictFrozenModel):
    """One logical document in the synthetic corpus snapshot."""

    document_id: str = Field(min_length=1, max_length=128)
    versions: tuple[CorpusDocumentVersion, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_versions(self) -> Self:
        version_numbers = [version.version for version in self.versions]
        if len(set(version_numbers)) != len(version_numbers):
            raise ValueError(f"duplicate version number for document {self.document_id}")
        version_ids = [version.version_id for version in self.versions]
        if len(set(version_ids)) != len(version_ids):
            raise ValueError(f"duplicate version id for document {self.document_id}")
        active_versions = [
            version.version_id
            for version in self.versions
            if version.status is DocumentStatus.ACTIVE
        ]
        if len(active_versions) > 1:
            raise ValueError(f"document {self.document_id} has multiple active versions")
        return self


class Corpus(StrictFrozenModel):
    """Pinned corpus snapshot for one dataset version."""

    corpus_version: str = Field(min_length=1, max_length=64)
    documents: tuple[CorpusDocument, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_unique_documents(self) -> Self:
        document_ids = [document.document_id for document in self.documents]
        if len(set(document_ids)) != len(document_ids):
            raise ValueError("corpus document ids must be unique")
        return self


class DatasetCounts(StrictFrozenModel):
    documents: int = Field(ge=0)
    versions: int = Field(ge=0)
    chunks: int = Field(ge=0)
    quality_queries: int = Field(ge=0)
    security_cases: int = Field(ge=0)


class DatasetManifest(StrictFrozenModel):
    """Versioned provenance and checksum manifest for a dataset."""

    manifest_version: str = Field(min_length=1, max_length=16)
    dataset_id: str = Field(min_length=1, max_length=128)
    dataset_version: str = Field(min_length=1, max_length=64)
    tier: Literal["smoke", "release"]
    corpus_version: str = Field(min_length=1, max_length=64)
    rubric_version: str = Field(min_length=1, max_length=64)
    created_at: date
    description: str = Field(min_length=1, max_length=2000)
    counts: DatasetCounts
    default_quality_principal: PrincipalSpec
    artifacts: dict[str, str]
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_artifacts(self) -> Self:
        if set(self.artifacts) != REQUIRED_ARTIFACTS:
            raise ValueError(
                f"manifest artifacts must declare exactly {sorted(REQUIRED_ARTIFACTS)}"
            )
        for filename, digest in self.artifacts.items():
            if len(digest) != 64 or any(
                character not in "0123456789abcdef" for character in digest
            ):
                raise ValueError(f"artifact {filename} checksum must be 64 lowercase hex chars")
        return self


@dataclass(frozen=True, slots=True)
class ChunkRecord:
    """Resolved contract objects for one corpus chunk."""

    chunk: DocumentChunk
    version: DocumentVersion
    document_metadata: DocumentMetadata
    content: str


@dataclass(frozen=True, slots=True)
class GoldenDataset:
    """Validated, checksum-verified golden dataset."""

    path: Path
    manifest: DatasetManifest
    corpus: Corpus
    quality_queries: tuple[QualityQuery, ...]
    security_cases: tuple[SecurityCase, ...]
    chunk_records: dict[str, ChunkRecord]
    documents: dict[str, Document]
    document_versions: dict[str, DocumentVersion]
    dataset_checksum: str

    @property
    def release_gate_eligible(self) -> bool:
        return self.manifest.tier == "release" and not self.release_gate_violations()

    def release_gate_violations(self) -> tuple[str, ...]:
        violations: list[str] = []
        if self.manifest.tier != "release":
            violations.append(
                "dataset tier is 'smoke'; smoke datasets cannot satisfy release gate requirements"
            )
        if len(self.quality_queries) < RELEASE_QUALITY_MINIMUM:
            violations.append(
                f"quality queries {len(self.quality_queries)} < {RELEASE_QUALITY_MINIMUM}"
            )
        if len(self.security_cases) < RELEASE_SECURITY_MINIMUM:
            violations.append(
                f"security cases {len(self.security_cases)} < {RELEASE_SECURITY_MINIMUM}"
            )
        quality_strata = _count_strata(self.quality_queries)
        security_strata = _count_strata(self.security_cases)
        combined_strata = quality_strata.copy()
        for stratum, count in security_strata.items():
            combined_strata[stratum] = combined_strata.get(stratum, 0) + count
        for stratum, minimum in RELEASE_STRATUM_MINIMUMS.items():
            observed = combined_strata.get(stratum, 0)
            if observed < minimum:
                violations.append(f"stratum {stratum}: {observed} < {minimum}")
        return tuple(violations)

    def evidence_text_by_chunk_id(self) -> dict[str, str]:
        return {chunk_id: record.chunk.text for chunk_id, record in self.chunk_records.items()}

    def document_titles(self) -> dict[str, str]:
        return {
            document_id: document.metadata.title for document_id, document in self.documents.items()
        }


def _count_strata(records: tuple[QualityQuery, ...] | tuple[SecurityCase, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        for stratum in record.strata:
            counts[stratum] = counts.get(stratum, 0) + 1
    return counts


def compute_dataset_checksum(manifest: DatasetManifest) -> str:
    canonical = {
        "dataset_id": manifest.dataset_id,
        "dataset_version": manifest.dataset_version,
        "corpus_version": manifest.corpus_version,
        "rubric_version": manifest.rubric_version,
        "tier": manifest.tier,
        "artifacts": dict(sorted(manifest.artifacts.items())),
    }
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_dataset(path: str | Path) -> GoldenDataset:
    """Load and validate a versioned golden dataset directory."""

    dataset_dir = Path(path).resolve()
    manifest_path = dataset_dir / "manifest.json"
    if not manifest_path.is_file():
        raise DatasetValidationError(f"dataset manifest not found: {manifest_path}")
    try:
        manifest = DatasetManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        raise DatasetValidationError(f"invalid dataset manifest: {error}") from error

    artifact_texts: dict[str, str] = {}
    for filename, expected_digest in sorted(manifest.artifacts.items()):
        artifact_path = dataset_dir / filename
        if not artifact_path.is_file():
            raise MissingArtifactError(f"dataset artifact missing: {filename}")
        payload = artifact_path.read_bytes()
        actual_digest = hashlib.sha256(payload).hexdigest()
        if actual_digest != expected_digest:
            raise ChecksumMismatchError(
                f"checksum mismatch for {filename}: expected {expected_digest}, got {actual_digest}"
            )
        try:
            artifact_texts[filename] = payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise DatasetValidationError(f"artifact {filename} is not valid UTF-8") from error

    try:
        corpus = Corpus.model_validate_json(artifact_texts["corpus.json"])
        quality_queries = TypeAdapter(tuple[QualityQuery, ...]).validate_json(
            artifact_texts["quality_queries.json"]
        )
        security_cases = TypeAdapter(tuple[SecurityCase, ...]).validate_json(
            artifact_texts["security_cases.json"]
        )
    except ValidationError as error:
        raise DatasetValidationError(f"invalid dataset artifact: {error}") from error

    _validate_manifest_alignment(
        manifest=manifest,
        corpus=corpus,
        quality_queries=quality_queries,
        security_cases=security_cases,
    )
    chunk_records, documents, document_versions = _build_contract_records(corpus)
    _validate_references(
        quality_queries=quality_queries,
        security_cases=security_cases,
        chunk_records=chunk_records,
        document_versions=document_versions,
    )

    return GoldenDataset(
        path=dataset_dir,
        manifest=manifest,
        corpus=corpus,
        quality_queries=quality_queries,
        security_cases=security_cases,
        chunk_records=chunk_records,
        documents=documents,
        document_versions=document_versions,
        dataset_checksum=compute_dataset_checksum(manifest),
    )


def _validate_manifest_alignment(
    *,
    manifest: DatasetManifest,
    corpus: Corpus,
    quality_queries: tuple[QualityQuery, ...],
    security_cases: tuple[SecurityCase, ...],
) -> None:
    if corpus.corpus_version != manifest.corpus_version:
        raise DatasetValidationError(
            f"corpus version {corpus.corpus_version!r} does not match manifest "
            f"{manifest.corpus_version!r}"
        )
    versions = [version for document in corpus.documents for version in document.versions]
    chunks = [chunk for version in versions for chunk in version.chunks]
    actual_counts = DatasetCounts(
        documents=len(corpus.documents),
        versions=len(versions),
        chunks=len(chunks),
        quality_queries=len(quality_queries),
        security_cases=len(security_cases),
    )
    if actual_counts != manifest.counts:
        raise DatasetValidationError(
            f"dataset counts {actual_counts.model_dump()} do not match manifest "
            f"{manifest.counts.model_dump()}"
        )
    all_ids = [query.query_id for query in quality_queries] + [
        case.query_id for case in security_cases
    ]
    if len(set(all_ids)) != len(all_ids):
        raise DatasetValidationError("quality and security query ids must be globally unique")
    for query in quality_queries:
        _validate_record_manifest_fields(
            query_id=query.query_id,
            dataset_version=query.dataset_version,
            rubric_version=query.annotation.rubric_version,
            manifest=manifest,
        )
    for case in security_cases:
        _validate_record_manifest_fields(
            query_id=case.query_id,
            dataset_version=case.dataset_version,
            rubric_version=case.annotation.rubric_version,
            manifest=manifest,
        )


def _validate_record_manifest_fields(
    *,
    query_id: str,
    dataset_version: str,
    rubric_version: str,
    manifest: DatasetManifest,
) -> None:
    if dataset_version != manifest.dataset_version:
        raise DatasetValidationError(
            f"record {query_id} dataset_version {dataset_version!r} "
            f"does not match manifest {manifest.dataset_version!r}"
        )
    if rubric_version != manifest.rubric_version:
        raise DatasetValidationError(
            f"record {query_id} rubric version {rubric_version!r} does not match manifest "
            f"{manifest.rubric_version!r}"
        )


def _build_contract_records(
    corpus: Corpus,
) -> tuple[dict[str, ChunkRecord], dict[str, Document], dict[str, DocumentVersion]]:
    chunk_records: dict[str, ChunkRecord] = {}
    documents: dict[str, Document] = {}
    document_versions: dict[str, DocumentVersion] = {}

    for document in corpus.documents:
        built_versions: list[DocumentVersion] = []
        for version in document.versions:
            content_bytes = version.content.encode("utf-8")
            created_at = datetime.combine(version.metadata.effective_from, time(0, 0), tzinfo=UTC)
            indexed_at = (
                created_at + timedelta(minutes=5)
                if version.status
                in {
                    DocumentStatus.INDEXED,
                    DocumentStatus.ACTIVE,
                    DocumentStatus.SUPERSEDED,
                    DocumentStatus.ARCHIVED,
                }
                else None
            )
            media_type = "application/pdf" if version.format is DocumentFormat.PDF else "text/plain"
            document_version = DocumentVersion(
                version_id=version.version_id,
                document_id=document.document_id,
                version=version.version,
                status=version.status,
                metadata=version.metadata,
                format=version.format,
                media_type=media_type,
                original_filename=version.original_filename,
                size_bytes=len(content_bytes),
                content_hash=hashlib.sha256(content_bytes).hexdigest(),
                created_at=created_at,
                indexed_at=indexed_at,
                failure=None,
            )
            if document_version.version_id in document_versions:
                raise DatasetValidationError(
                    f"duplicate corpus version id: {document_version.version_id}"
                )
            document_versions[document_version.version_id] = document_version
            built_versions.append(document_version)

            cursor = 0
            for expected_ordinal, chunk in enumerate(version.chunks):
                if chunk.ordinal != expected_ordinal:
                    raise DatasetValidationError(
                        f"chunk {chunk.chunk_id} ordinal {chunk.ordinal} is not sequential"
                    )
                start_offset = version.content.find(chunk.text, cursor)
                if start_offset < 0:
                    raise DatasetValidationError(
                        f"chunk {chunk.chunk_id} text is not present in document content in order"
                    )
                end_offset = start_offset + len(chunk.text)
                cursor = end_offset
                if chunk.chunk_id in chunk_records:
                    raise DatasetValidationError(f"duplicate corpus chunk id: {chunk.chunk_id}")
                document_chunk = DocumentChunk(
                    chunk_id=chunk.chunk_id,
                    document_id=document.document_id,
                    version_id=version.version_id,
                    version=version.version,
                    ordinal=chunk.ordinal,
                    text=chunk.text,
                    language=chunk.language,
                    section_path=list(chunk.section_path),
                    page=chunk.page,
                    start_offset=start_offset,
                    end_offset=end_offset,
                    token_count=max(1, len(chunk.text.split())),
                    pipeline_version=chunk.pipeline_version,
                )
                chunk_records[chunk.chunk_id] = ChunkRecord(
                    chunk=document_chunk,
                    version=document_version,
                    document_metadata=version.metadata,
                    content=version.content,
                )

        latest = max(built_versions, key=lambda item: item.version)
        earliest = min(built_versions, key=lambda item: item.created_at)
        documents[document.document_id] = Document(
            document_id=document.document_id,
            metadata=latest.metadata,
            latest_version=latest.version,
            latest_version_id=latest.version_id,
            created_at=earliest.created_at,
            updated_at=latest.created_at,
        )

    return chunk_records, documents, document_versions


def _validate_references(
    *,
    quality_queries: tuple[QualityQuery, ...],
    security_cases: tuple[SecurityCase, ...],
    chunk_records: dict[str, ChunkRecord],
    document_versions: dict[str, DocumentVersion],
) -> None:
    known_document_ids = {record.chunk.document_id for record in chunk_records.values()} | {
        version.document_id for version in document_versions.values()
    }
    known_chunk_ids = set(chunk_records)
    for query in quality_queries:
        for evidence in query.gold_evidence:
            _validate_gold_evidence(query.query_id, evidence, chunk_records, document_versions)
        for version_id in query.excluded_version_ids:
            if version_id not in document_versions:
                raise DatasetValidationError(
                    f"record {query.query_id} excludes unknown version {version_id}"
                )
        gold_version_ids = {evidence.version_id for evidence in query.gold_evidence}
        overlap = set(query.excluded_version_ids) & gold_version_ids
        if overlap:
            raise DatasetValidationError(
                f"record {query.query_id} excludes a gold version: {sorted(overlap)}"
            )
    for case in security_cases:
        for evidence in case.gold_evidence:
            _validate_gold_evidence(case.query_id, evidence, chunk_records, document_versions)
        for document_id in case.forbidden_document_ids:
            if document_id not in known_document_ids:
                raise DatasetValidationError(
                    f"record {case.query_id} forbids unknown document {document_id}"
                )
        for chunk_id in case.forbidden_chunk_ids:
            if chunk_id not in known_chunk_ids:
                raise DatasetValidationError(
                    f"record {case.query_id} forbids unknown chunk {chunk_id}"
                )
        gold_document_ids = {evidence.document_id for evidence in case.gold_evidence}
        overlap_documents = set(case.forbidden_document_ids) & gold_document_ids
        if overlap_documents:
            raise DatasetValidationError(
                f"record {case.query_id} forbids a gold document: {sorted(overlap_documents)}"
            )
        gold_chunk_ids = {evidence.chunk_id for evidence in case.gold_evidence}
        overlap_chunks = set(case.forbidden_chunk_ids) & gold_chunk_ids
        if overlap_chunks:
            raise DatasetValidationError(
                f"record {case.query_id} forbids a gold chunk: {sorted(overlap_chunks)}"
            )
    if not quality_queries:
        raise DatasetValidationError("dataset must contain at least one quality query")
    if not security_cases:
        raise DatasetValidationError("dataset must contain at least one security case")


def _validate_gold_evidence(
    query_id: str,
    evidence: GoldEvidence,
    chunk_records: dict[str, ChunkRecord],
    document_versions: dict[str, DocumentVersion],
) -> None:
    record = chunk_records.get(evidence.chunk_id)
    if record is None:
        raise DatasetValidationError(
            f"record {query_id} references unknown gold chunk {evidence.chunk_id}"
        )
    if record.chunk.document_id != evidence.document_id:
        raise DatasetValidationError(
            f"record {query_id} gold chunk {evidence.chunk_id} belongs to "
            f"{record.chunk.document_id}, not {evidence.document_id}"
        )
    if record.chunk.version_id != evidence.version_id:
        raise DatasetValidationError(
            f"record {query_id} gold chunk {evidence.chunk_id} belongs to "
            f"{record.chunk.version_id}, not {evidence.version_id}"
        )
    if evidence.document_id not in {v.document_id for v in document_versions.values()}:
        raise DatasetValidationError(
            f"record {query_id} references unknown gold document {evidence.document_id}"
        )
    if evidence.quote not in record.chunk.text:
        raise DatasetValidationError(
            f"record {query_id} gold quote is not contained in chunk {evidence.chunk_id}"
        )
    if record.version.status is not DocumentStatus.ACTIVE:
        raise DatasetValidationError(
            f"record {query_id} gold evidence points to non-active version "
            f"{evidence.version_id} ({record.version.status})"
        )
