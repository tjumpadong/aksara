from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from aksara.domain.enums import DocumentFormat, DocumentLanguage, DocumentStatus
from aksara.domain.models import Document, DocumentMetadata, DocumentVersion
from tests.fakes.embeddings import MockEmbeddingProvider
from tests.fakes.parser import MockDocumentParser
from tests.fakes.repository import MockDocumentRepository
from tests.integration.harness import (
    DEFAULT_TODAY,
    IngestionOutcome,
    InMemoryLexicalSearchProvider,
    process_version,
)
from tests.support.builders import make_document_for_version, make_document_version, make_metadata
from tests.support.chunker import ReferenceTextChunker

DEFAULT_DOCUMENT_CONTENT = (
    "# Fuel Valve Inspection Procedure (Synthetic)\n\n"
    "## 1. Pre-Restart Inspection\n"
    "Before restarting the fuel line, inspect the valve body and verify that the inlet seal "
    "is intact. Record the pressure reading in the inspection form.\n"
)
DEFAULT_DOCUMENT_BYTES = DEFAULT_DOCUMENT_CONTENT.encode("utf-8")


@dataclass(slots=True)
class Components:
    repository: MockDocumentRepository
    parser: MockDocumentParser
    chunker: ReferenceTextChunker
    embeddings: MockEmbeddingProvider
    search: InMemoryLexicalSearchProvider


def make_components(
    *,
    parser: MockDocumentParser | None = None,
    chunker: ReferenceTextChunker | None = None,
    embeddings: MockEmbeddingProvider | None = None,
    search: InMemoryLexicalSearchProvider | None = None,
    today: date = DEFAULT_TODAY,
) -> Components:
    resolved_parser = parser if parser is not None else MockDocumentParser()
    resolved_chunker = chunker if chunker is not None else ReferenceTextChunker()
    resolved_embeddings = (
        embeddings
        if embeddings is not None
        else MockEmbeddingProvider(dimension=4, model_id="fake-embedding-v1")
    )
    resolved_search = search if search is not None else InMemoryLexicalSearchProvider(today=today)
    return Components(
        repository=MockDocumentRepository(),
        parser=resolved_parser,
        chunker=resolved_chunker,
        embeddings=resolved_embeddings,
        search=resolved_search,
    )


def make_stored_document(
    *,
    metadata: DocumentMetadata | None = None,
    content: bytes = DEFAULT_DOCUMENT_BYTES,
    document_id: str = "doc-int-001",
    version_id: str = "ver-int-001",
    version: int = 1,
    document_format: DocumentFormat = DocumentFormat.TEXT,
    original_filename: str = "synthetic.txt",
) -> tuple[Document, DocumentVersion]:
    resolved_metadata = (
        metadata
        if metadata is not None
        else make_metadata(
            title="Fuel Valve Inspection Procedure",
            owner="operations-procedure-owner",
            department="operations",
            language=DocumentLanguage.ENGLISH,
        )
    )
    version_model = make_document_version(
        version_id=version_id,
        document_id=document_id,
        version=version,
        status=DocumentStatus.STORED,
        metadata=resolved_metadata,
        document_format=document_format,
        original_filename=original_filename,
        content=content,
        indexed_at=None,
    )
    return make_document_for_version(version_model), version_model


async def ingest_document(
    components: Components,
    document: Document,
    version: DocumentVersion,
    content: bytes,
    *,
    today: date = DEFAULT_TODAY,
    pipeline_version: str = "mvp-1",
    max_tokens: int = 500,
) -> IngestionOutcome:
    await components.repository.create_document(document, version)
    return await process_version(
        repository=components.repository,
        version_id=version.version_id,
        content=content,
        parser=components.parser,
        chunker=components.chunker,
        embeddings=components.embeddings,
        search=components.search,
        pipeline_version=pipeline_version,
        max_tokens=max_tokens,
        today=today,
    )
