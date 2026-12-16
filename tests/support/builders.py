import hashlib
from collections.abc import Sequence
from datetime import UTC, date, datetime

from aksara.domain.enums import (
    Classification,
    DocumentFormat,
    DocumentLanguage,
    DocumentStatus,
)
from aksara.domain.models import (
    Document,
    DocumentChunk,
    DocumentMetadata,
    DocumentVersion,
    RetrievedContext,
    SearchResult,
    UserContext,
    VersionFailure,
)
from aksara.interfaces.chunker import ChunkingRequest
from aksara.interfaces.embeddings import EmbeddingResult
from aksara.interfaces.llm import LLMMessage, LLMRequest
from aksara.interfaces.parser import ParsedDocument, ParsedPage
from aksara.interfaces.search import IndexedChunk

DEFAULT_CREATED_AT = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
DEFAULT_INDEXED_AT = datetime(2026, 1, 1, 0, 5, tzinfo=UTC)
DEFAULT_EFFECTIVE_FROM = date(2026, 1, 1)
DEFAULT_CONTENT = b"# Synthetic Test Policy\n\nSynthetic content for unit tests.\n"
DEFAULT_PIPELINE_VERSION = "mvp-1"


def make_content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def make_metadata(
    *,
    title: str = "Synthetic Test Policy",
    owner: str = "operations-policy-owner",
    department: str = "operations",
    classification: Classification = Classification.INTERNAL,
    language: DocumentLanguage = DocumentLanguage.ENGLISH,
    effective_from: date = DEFAULT_EFFECTIVE_FROM,
    effective_to: date | None = None,
    source_reference: str = "synthetic-policy-001",
) -> DocumentMetadata:
    return DocumentMetadata(
        title=title,
        owner=owner,
        department=department,
        classification=classification,
        language=language,
        effective_from=effective_from,
        effective_to=effective_to,
        source_reference=source_reference,
    )


def make_document_version(
    *,
    version_id: str = "ver-test-001",
    document_id: str = "doc-test-001",
    version: int = 1,
    status: DocumentStatus = DocumentStatus.ACTIVE,
    metadata: DocumentMetadata | None = None,
    document_format: DocumentFormat = DocumentFormat.TEXT,
    media_type: str | None = None,
    original_filename: str = "synthetic_policy.txt",
    content: bytes = DEFAULT_CONTENT,
    size_bytes: int | None = None,
    content_hash: str | None = None,
    created_at: datetime = DEFAULT_CREATED_AT,
    indexed_at: datetime | None = DEFAULT_INDEXED_AT,
    failure: VersionFailure | None = None,
) -> DocumentVersion:
    resolved_metadata = metadata if metadata is not None else make_metadata()
    resolved_media_type = (
        media_type
        if media_type is not None
        else ("application/pdf" if document_format is DocumentFormat.PDF else "text/plain")
    )
    return DocumentVersion(
        version_id=version_id,
        document_id=document_id,
        version=version,
        status=status,
        metadata=resolved_metadata,
        format=document_format,
        media_type=resolved_media_type,
        original_filename=original_filename,
        size_bytes=len(content) if size_bytes is None else size_bytes,
        content_hash=make_content_hash(content) if content_hash is None else content_hash,
        created_at=created_at,
        indexed_at=indexed_at,
        failure=failure,
    )


def make_document_for_version(
    version: DocumentVersion,
    *,
    created_at: datetime | None = None,
) -> Document:
    return Document(
        document_id=version.document_id,
        metadata=version.metadata,
        latest_version=version.version,
        latest_version_id=version.version_id,
        created_at=version.created_at if created_at is None else created_at,
        updated_at=version.created_at,
    )


def make_document(
    *,
    version: DocumentVersion | None = None,
) -> Document:
    resolved_version = version if version is not None else make_document_version()
    return make_document_for_version(resolved_version)


class DocumentVersionBuilder:
    def __init__(self, version: DocumentVersion | None = None) -> None:
        self._version = version if version is not None else make_document_version()

    def _replace(self, **changes: object) -> "DocumentVersionBuilder":
        payload = self._version.model_dump()
        payload.update(changes)
        return DocumentVersionBuilder(DocumentVersion.model_validate(payload))

    def with_document(
        self,
        document_id: str,
        *,
        version_id: str | None = None,
    ) -> "DocumentVersionBuilder":
        return self._replace(
            document_id=document_id,
            version_id=version_id if version_id is not None else self._version.version_id,
        )

    def with_version(self, version: int) -> "DocumentVersionBuilder":
        return self._replace(version=version)

    def with_status(
        self,
        status: DocumentStatus,
        *,
        indexed_at: datetime | None = None,
        failure: VersionFailure | None = None,
    ) -> "DocumentVersionBuilder":
        return self._replace(status=status, indexed_at=indexed_at, failure=failure)

    def with_metadata(self, metadata: DocumentMetadata) -> "DocumentVersionBuilder":
        return self._replace(metadata=metadata)

    def with_content(self, content: bytes) -> "DocumentVersionBuilder":
        return self._replace(
            size_bytes=len(content),
            content_hash=make_content_hash(content),
        )

    def build(self) -> DocumentVersion:
        return self._version


class DocumentBuilder:
    def __init__(self, document: Document | None = None) -> None:
        self._document = document if document is not None else make_document()

    def _replace(self, **changes: object) -> "DocumentBuilder":
        payload = self._document.model_dump()
        payload.update(changes)
        return DocumentBuilder(Document.model_validate(payload))

    def with_metadata(self, metadata: DocumentMetadata) -> "DocumentBuilder":
        return self._replace(metadata=metadata)

    def with_latest_version(self, version: DocumentVersion) -> "DocumentBuilder":
        return self._replace(
            metadata=version.metadata,
            latest_version=version.version,
            latest_version_id=version.version_id,
            updated_at=version.created_at,
        )

    def build(self) -> Document:
        return self._document


def make_chunk(
    *,
    chunk_id: str = "chunk-test-001",
    document_id: str = "doc-test-001",
    version_id: str = "ver-test-001",
    version: int = 1,
    ordinal: int = 0,
    text: str = "Synthetic chunk text for unit tests.",
    language: DocumentLanguage = DocumentLanguage.ENGLISH,
    section_path: Sequence[str] = ("Synthetic Test Policy",),
    page: int | None = 1,
    start_offset: int = 0,
    end_offset: int | None = None,
    token_count: int | None = None,
    pipeline_version: str = DEFAULT_PIPELINE_VERSION,
) -> DocumentChunk:
    resolved_end = start_offset + len(text) if end_offset is None else end_offset
    resolved_tokens = max(1, len(text.split())) if token_count is None else token_count
    return DocumentChunk(
        chunk_id=chunk_id,
        document_id=document_id,
        version_id=version_id,
        version=version,
        ordinal=ordinal,
        text=text,
        language=language,
        section_path=list(section_path),
        page=page,
        start_offset=start_offset,
        end_offset=resolved_end,
        token_count=resolved_tokens,
        pipeline_version=pipeline_version,
    )


class DocumentChunkBuilder:
    def __init__(self, chunk: DocumentChunk | None = None) -> None:
        self._chunk = chunk if chunk is not None else make_chunk()

    def _replace(self, **changes: object) -> "DocumentChunkBuilder":
        payload = self._chunk.model_dump()
        payload.update(changes)
        return DocumentChunkBuilder(DocumentChunk.model_validate(payload))

    def with_document(
        self,
        document_id: str,
        *,
        version_id: str | None = None,
        version: int | None = None,
    ) -> "DocumentChunkBuilder":
        return self._replace(
            document_id=document_id,
            version_id=version_id if version_id is not None else self._chunk.version_id,
            version=version if version is not None else self._chunk.version,
        )

    def with_text(self, text: str) -> "DocumentChunkBuilder":
        return self._replace(
            text=text,
            end_offset=self._chunk.start_offset + len(text),
            token_count=max(1, len(text.split())),
        )

    def with_section_path(self, section_path: Sequence[str]) -> "DocumentChunkBuilder":
        return self._replace(section_path=list(section_path))

    def build(self) -> DocumentChunk:
        return self._chunk


def make_search_result(
    *,
    chunk: DocumentChunk | None = None,
    metadata: DocumentMetadata | None = None,
    score: float = 0.75,
    rank: int = 1,
) -> SearchResult:
    return SearchResult(
        chunk=chunk if chunk is not None else make_chunk(),
        document_metadata=metadata if metadata is not None else make_metadata(),
        score=score,
        rank=rank,
    )


class SearchResultBuilder:
    def __init__(self, result: SearchResult | None = None) -> None:
        self._result = result if result is not None else make_search_result()

    def _replace(self, **changes: object) -> "SearchResultBuilder":
        payload = self._result.model_dump()
        payload.update(changes)
        return SearchResultBuilder(SearchResult.model_validate(payload))

    def with_score(self, score: float) -> "SearchResultBuilder":
        return self._replace(score=score)

    def with_rank(self, rank: int) -> "SearchResultBuilder":
        return self._replace(rank=rank)

    def build(self) -> SearchResult:
        return self._result


def make_user_context(
    *,
    principal_id: str = "user-synthetic-001",
    roles: Sequence[str] = ("employee",),
    groups: Sequence[str] = (),
    department: str | None = "operations",
) -> UserContext:
    return UserContext(
        principal_id=principal_id,
        roles=frozenset(roles),
        groups=frozenset(groups),
        department=department,
    )


def make_indexed_chunk(
    chunk: DocumentChunk,
    metadata: DocumentMetadata,
    embedding: Sequence[float],
    *,
    embedding_model_id: str = "fake-embedding-v1",
) -> IndexedChunk:
    return IndexedChunk(
        chunk=chunk,
        document_metadata=metadata,
        embedding=list(embedding),
        embedding_model_id=embedding_model_id,
    )


def make_retrieved_context(
    *,
    question: str = "Synthetic question",
    results: Sequence[SearchResult] = (),
    token_count: int | None = None,
    truncated: bool = False,
    degraded: bool = False,
) -> RetrievedContext:
    resolved_results = list(results)
    resolved_tokens = (
        sum(result.chunk.token_count for result in resolved_results)
        if token_count is None
        else token_count
    )
    return RetrievedContext(
        question=question,
        results=resolved_results,
        token_count=resolved_tokens,
        truncated=truncated,
        degraded=degraded,
    )


def make_parsed_document(
    *,
    text: str = "# Synthetic Test Policy\n\nSynthetic content for unit tests.\n",
    pages: Sequence[ParsedPage] | None = None,
    detected_language: DocumentLanguage | None = DocumentLanguage.ENGLISH,
) -> ParsedDocument:
    resolved_pages = [ParsedPage(page_number=1, text=text)] if pages is None else list(pages)
    return ParsedDocument(
        text=text,
        pages=resolved_pages,
        detected_language=detected_language,
    )


def make_chunking_request(
    *,
    parsed: ParsedDocument | None = None,
    document_id: str = "doc-test-001",
    version_id: str = "ver-test-001",
    version: int = 1,
    declared_language: DocumentLanguage | None = None,
    pipeline_version: str = DEFAULT_PIPELINE_VERSION,
    max_tokens: int = 500,
    overlap_tokens: int = 0,
) -> ChunkingRequest:
    resolved_parsed = parsed if parsed is not None else make_parsed_document()
    resolved_language = (
        declared_language
        if declared_language is not None
        else (resolved_parsed.detected_language or DocumentLanguage.ENGLISH)
    )
    return ChunkingRequest(
        document_id=document_id,
        version_id=version_id,
        version=version,
        parsed=resolved_parsed,
        declared_language=resolved_language,
        pipeline_version=pipeline_version,
        max_tokens=max_tokens,
        overlap_tokens=overlap_tokens,
    )


def make_embedding_result(
    vectors: Sequence[Sequence[float]],
    *,
    model_id: str = "fake-embedding-v1",
    dimensions: int | None = None,
) -> EmbeddingResult:
    resolved_vectors = [list(vector) for vector in vectors]
    resolved_dimensions = (
        len(resolved_vectors[0]) if resolved_vectors and dimensions is None else (dimensions or 1)
    )
    return EmbeddingResult(
        vectors=resolved_vectors,
        model_id=model_id,
        dimensions=resolved_dimensions,
    )


def make_llm_request(
    question: str = "What does the synthetic policy say?",
    *,
    system_prompt: str | None = None,
    max_output_tokens: int = 256,
    temperature: float = 0.0,
) -> LLMRequest:
    messages = []
    if system_prompt is not None:
        messages.append(LLMMessage(role="system", content=system_prompt))
    messages.append(LLMMessage(role="user", content=question))
    return LLMRequest(
        messages=messages,
        max_output_tokens=max_output_tokens,
        temperature=temperature,
    )
