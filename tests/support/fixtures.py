import hashlib
from functools import lru_cache
from pathlib import Path

from pydantic import TypeAdapter

from aksara.domain.enums import DocumentFormat
from aksara.domain.models import Document, DocumentChunk, DocumentVersion
from tests.support.models import (
    DocumentCatalog,
    DocumentFixture,
    DocumentFixtureEntry,
    EmbeddingFixture,
    SearchCaseFixture,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
DOCUMENT_FIXTURES_DIR = FIXTURES_DIR / "documents"
RETRIEVAL_FIXTURES_DIR = FIXTURES_DIR / "retrieval"

SEARCH_CASE_FILES: dict[str, str] = {
    "ranked_results": "ranked_results.json",
    "missing_evidence": "missing_evidence.json",
    "insufficient_evidence": "insufficient_evidence.json",
}


@lru_cache(maxsize=1)
def load_document_catalog() -> DocumentCatalog:
    catalog_path = DOCUMENT_FIXTURES_DIR / "catalog.json"
    return DocumentCatalog.model_validate_json(catalog_path.read_text(encoding="utf-8"))


def document_fixture_entry(fixture_id: str) -> DocumentFixtureEntry:
    catalog = load_document_catalog()
    for entry in catalog.fixtures:
        if entry.fixture_id == fixture_id:
            return entry
    available = ", ".join(sorted(entry.fixture_id for entry in catalog.fixtures))
    raise KeyError(f"unknown document fixture {fixture_id!r}; available: {available}")


def fixture_path(relative_path: str) -> Path:
    candidate = (FIXTURES_DIR / relative_path).resolve()
    if not candidate.is_relative_to(FIXTURES_DIR):
        raise ValueError(f"fixture path escapes fixtures directory: {relative_path}")
    return candidate


def load_document_fixture(fixture_id: str) -> DocumentFixture:
    entry = document_fixture_entry(fixture_id)
    content_path = (DOCUMENT_FIXTURES_DIR / entry.original_filename).resolve()
    if not content_path.is_relative_to(DOCUMENT_FIXTURES_DIR):
        raise ValueError(f"content path escapes document fixtures: {entry.original_filename}")
    content = content_path.read_bytes()
    media_type = "application/pdf" if entry.format is DocumentFormat.PDF else "text/plain"
    version = DocumentVersion(
        version_id=entry.version_id,
        document_id=entry.document_id,
        version=entry.version,
        status=entry.status,
        metadata=entry.metadata,
        format=entry.format,
        media_type=media_type,
        original_filename=entry.original_filename,
        size_bytes=len(content),
        content_hash=hashlib.sha256(content).hexdigest(),
        created_at=entry.created_at,
        indexed_at=entry.indexed_at,
        failure=entry.failure,
    )
    document = Document(
        document_id=entry.document_id,
        metadata=entry.metadata,
        latest_version=entry.version,
        latest_version_id=entry.version_id,
        created_at=entry.created_at,
        updated_at=entry.created_at,
    )
    return DocumentFixture(
        fixture_id=entry.fixture_id,
        document=document,
        version=version,
        content=content,
    )


def load_all_document_fixtures() -> tuple[DocumentFixture, ...]:
    return tuple(
        load_document_fixture(entry.fixture_id) for entry in load_document_catalog().fixtures
    )


def load_chunks() -> tuple[DocumentChunk, ...]:
    payload = (RETRIEVAL_FIXTURES_DIR / "chunks.json").read_text(encoding="utf-8")
    return tuple(TypeAdapter(list[DocumentChunk]).validate_json(payload))


def load_embeddings() -> EmbeddingFixture:
    payload = (RETRIEVAL_FIXTURES_DIR / "embeddings.json").read_text(encoding="utf-8")
    return EmbeddingFixture.model_validate_json(payload)


def load_search_case(name: str) -> SearchCaseFixture:
    try:
        filename = SEARCH_CASE_FILES[name]
    except KeyError as error:
        available = ", ".join(sorted(SEARCH_CASE_FILES))
        raise KeyError(f"unknown search case {name!r}; available: {available}") from error
    payload = (RETRIEVAL_FIXTURES_DIR / filename).read_text(encoding="utf-8")
    return SearchCaseFixture.model_validate_json(payload)
