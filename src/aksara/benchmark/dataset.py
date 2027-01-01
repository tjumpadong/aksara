"""Synthetic benchmark dataset loading and integrity verification."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aksara.domain.enums import AnswerDisposition, DocumentLanguage
from aksara.domain.models import DocumentMetadata


class BenchmarkDatasetError(ValueError):
    """Raised when a benchmark dataset is missing, malformed, or fails integrity checks."""


class DatasetDocumentManifest(BaseModel):
    """One document entry pinned by the benchmark dataset manifest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str = Field(min_length=1, max_length=128)
    filename: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    size_bytes: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    metadata: DocumentMetadata


class DatasetCounts(BaseModel):
    """Declared dataset counts checked against the loaded artifacts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    documents: int = Field(ge=1)
    queries: int = Field(ge=1)
    languages: dict[str, int]


class DatasetManifest(BaseModel):
    """Top-level manifest for a benchmark dataset."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str = Field(min_length=1, max_length=128)
    dataset_version: str = Field(min_length=1, max_length=64)
    tier: str = Field(min_length=1, max_length=64)
    created_at: date
    description: str
    documents: list[DatasetDocumentManifest] = Field(min_length=1)
    queries_file: str = Field(min_length=1)
    queries_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    counts: DatasetCounts


class BenchmarkQuery(BaseModel):
    """One synthetic query used by component and load benchmarks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=2000)
    language: DocumentLanguage
    expected_behavior: AnswerDisposition


class QueryFile(BaseModel):
    """Queries file wrapper."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    queries: list[BenchmarkQuery] = Field(min_length=1)


@dataclass(frozen=True, slots=True)
class BenchmarkDocument:
    """Loaded synthetic document bytes and metadata."""

    document_id: str
    filename: str
    media_type: str
    content: bytes
    sha256: str
    metadata: DocumentMetadata

    @property
    def size_bytes(self) -> int:
        return len(self.content)


@dataclass(frozen=True, slots=True)
class BenchmarkDataset:
    """Verified benchmark dataset artifact."""

    manifest: DatasetManifest
    documents: tuple[BenchmarkDocument, ...]
    queries: tuple[BenchmarkQuery, ...]
    checksum: str

    @property
    def total_document_bytes(self) -> int:
        return sum(document.size_bytes for document in self.documents)

    def summary(self) -> dict[str, Any]:
        return {
            "dataset_id": self.manifest.dataset_id,
            "dataset_version": self.manifest.dataset_version,
            "tier": self.manifest.tier,
            "checksum": self.checksum,
            "counts": self.manifest.counts.model_dump(mode="json"),
            "total_document_bytes": self.total_document_bytes,
            "queries_sha256": self.manifest.queries_sha256,
        }


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _resolve_member(root: Path, relative: str) -> Path:
    member = Path(relative)
    if member.is_absolute():
        raise BenchmarkDatasetError(f"dataset member path must be relative: {relative!r}")
    resolved_root = root.resolve()
    resolved = (root / member).resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise BenchmarkDatasetError(f"dataset member path escapes dataset root: {relative!r}")
    if not resolved.is_file():
        raise BenchmarkDatasetError(f"dataset member file is missing: {relative!r}")
    return resolved


def load_benchmark_dataset(dataset_dir: Path | str) -> BenchmarkDataset:
    """Load and verify a benchmark dataset directory."""

    root = Path(dataset_dir)
    manifest_path = root / "manifest.json"
    try:
        manifest_raw = manifest_path.read_bytes()
    except OSError as error:
        raise BenchmarkDatasetError(f"cannot read dataset manifest: {error}") from error
    try:
        manifest = DatasetManifest.model_validate_json(manifest_raw)
    except ValidationError as error:
        raise BenchmarkDatasetError(
            f"dataset manifest does not match the benchmark schema: {error}"
        ) from error

    seen_document_ids: set[str] = set()
    loaded_documents: list[BenchmarkDocument] = []
    language_counts: dict[str, int] = {}
    for entry in manifest.documents:
        if entry.document_id in seen_document_ids:
            raise BenchmarkDatasetError(f"duplicate document_id in manifest: {entry.document_id!r}")
        seen_document_ids.add(entry.document_id)
        member_path = _resolve_member(root, entry.filename)
        content = member_path.read_bytes()
        actual_sha256 = sha256_bytes(content)
        if actual_sha256 != entry.sha256:
            raise BenchmarkDatasetError(
                f"document checksum mismatch for {entry.document_id!r}: "
                f"expected {entry.sha256}, got {actual_sha256}"
            )
        if len(content) != entry.size_bytes:
            raise BenchmarkDatasetError(
                f"document size mismatch for {entry.document_id!r}: "
                f"expected {entry.size_bytes}, got {len(content)}"
            )
        loaded_documents.append(
            BenchmarkDocument(
                document_id=entry.document_id,
                filename=member_path.name,
                media_type=entry.media_type,
                content=content,
                sha256=actual_sha256,
                metadata=entry.metadata,
            )
        )
        language = entry.metadata.language.value
        language_counts[language] = language_counts.get(language, 0) + 1

    if len(loaded_documents) != manifest.counts.documents:
        raise BenchmarkDatasetError(
            f"manifest counts.documents is {manifest.counts.documents}, "
            f"loaded {len(loaded_documents)}"
        )
    if manifest.counts.languages != dict(sorted(language_counts.items())):
        raise BenchmarkDatasetError("manifest counts.languages does not match loaded documents")

    queries_path = _resolve_member(root, manifest.queries_file)
    queries_raw = queries_path.read_bytes()
    actual_queries_sha256 = sha256_bytes(queries_raw)
    if actual_queries_sha256 != manifest.queries_sha256:
        raise BenchmarkDatasetError(
            "queries checksum mismatch: "
            f"expected {manifest.queries_sha256}, got {actual_queries_sha256}"
        )
    try:
        query_file = QueryFile.model_validate_json(queries_raw)
    except ValidationError as error:
        raise BenchmarkDatasetError(
            f"queries file does not match the benchmark schema: {error}"
        ) from error
    if len(query_file.queries) != manifest.counts.queries:
        raise BenchmarkDatasetError(
            f"manifest counts.queries is {manifest.counts.queries}, "
            f"loaded {len(query_file.queries)}"
        )
    seen_query_ids: set[str] = set()
    for query in query_file.queries:
        if query.query_id in seen_query_ids:
            raise BenchmarkDatasetError(f"duplicate query_id: {query.query_id!r}")
        seen_query_ids.add(query.query_id)

    return BenchmarkDataset(
        manifest=manifest,
        documents=tuple(loaded_documents),
        queries=tuple(query_file.queries),
        checksum=sha256_bytes(manifest_raw),
    )


def default_dataset_path() -> Path:
    """Return the repository's committed performance dataset path."""

    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "benchmarks" / "datasets" / "aksara-perf-v1"


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write deterministic, human-readable JSON with a trailing newline."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
