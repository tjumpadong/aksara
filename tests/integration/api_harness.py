from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email import policy
from email.parser import BytesParser

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from aksara.api.errors import ErrorCode, ErrorDetail, ErrorResponse, FieldError
from aksara.api.schemas import DocumentStatusResponse, DocumentUploadResponse, QuestionRequest
from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.errors import (
    DocumentRepositoryError,
    LLMProviderError,
    SearchProviderError,
)
from aksara.domain.models import (
    Document,
    DocumentMetadata,
    DocumentVersion,
    UserContext,
)
from aksara.evaluation.observations import CaptureRecord, ClaimObservation, RetrievedCandidate
from aksara.ingestion.errors import UploadValidationError
from aksara.ingestion.intake import validate_original_filename
from aksara.interfaces.chunker import TextChunker
from aksara.interfaces.embeddings import EmbeddingProvider
from aksara.interfaces.llm import LLMProvider
from aksara.interfaces.parser import DocumentParser
from aksara.interfaces.repository import DocumentRepository
from aksara.interfaces.search import SearchProvider
from aksara.middleware import add_request_id, request_id_context
from tests.integration.harness import (
    DEFAULT_TODAY,
    IngestionOutcome,
    QueryOutcome,
    answer_question,
    has_query_role,
    is_document_authorized,
    process_version,
)


@dataclass(frozen=True, slots=True)
class _FormPart:
    filename: str | None
    content_type: str
    content: bytes


def _parse_multipart_form(content_type: str, body: bytes) -> dict[str, _FormPart]:
    if not content_type.lower().startswith("multipart/form-data"):
        raise ValueError("request is not multipart/form-data")
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    message = BytesParser(policy=policy.default).parsebytes(header + body)
    if not message.is_multipart():
        raise ValueError("request body is not multipart")
    parts: dict[str, _FormPart] = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not isinstance(name, str) or not name or name in parts:
            raise ValueError("multipart part name is missing or duplicated")
        payload = part.get_payload(decode=True)
        if payload is None:
            content = b""
        elif isinstance(payload, bytes):
            content = payload
        else:
            content = str(payload).encode()
        filename = part.get_filename()
        parts[name] = _FormPart(
            filename=filename if isinstance(filename, str) else None,
            content_type=part.get_content_type(),
            content=content,
        )
    return parts


class ApiProblem(Exception):
    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        message: str,
        details: tuple[FieldError, ...] = (),
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class WorkflowHarness:
    def __init__(
        self,
        *,
        repository: DocumentRepository,
        parser: DocumentParser,
        chunker: TextChunker,
        embeddings: EmbeddingProvider,
        search: SearchProvider,
        llm: LLMProvider,
        tokens: Mapping[str, UserContext],
        today: date = DEFAULT_TODAY,
        max_upload_bytes: int = 26_214_400,
        created_at: datetime = datetime(2026, 12, 16, 0, 0, tzinfo=UTC),
    ) -> None:
        self.repository = repository
        self.parser = parser
        self.chunker = chunker
        self.embeddings = embeddings
        self.search = search
        self.llm = llm
        self.tokens = dict(tokens)
        self.today = today
        self.max_upload_bytes = max_upload_bytes
        self.created_at = created_at
        self.sources: dict[str, bytes] = {}
        self.pending_version_ids: list[str] = []
        self.capture_store: dict[str, CaptureRecord] = {}
        self._document_counter = 0
        self._version_counter = 0

    def next_document_id(self) -> str:
        self._document_counter += 1
        return f"doc-api-{self._document_counter:04d}"

    def next_version_id(self) -> str:
        self._version_counter += 1
        return f"ver-api-{self._version_counter:04d}"

    async def process_pending(self) -> tuple[IngestionOutcome, ...]:
        outcomes: list[IngestionOutcome] = []
        while self.pending_version_ids:
            version_id = self.pending_version_ids.pop(0)
            content = self.sources[version_id]
            outcome = await process_version(
                repository=self.repository,
                version_id=version_id,
                content=content,
                parser=self.parser,
                chunker=self.chunker,
                embeddings=self.embeddings,
                search=self.search,
                today=self.today,
            )
            outcomes.append(outcome)
        return tuple(outcomes)


def _error_response(
    status_code: int,
    code: ErrorCode,
    message: str,
    details: tuple[FieldError, ...] = (),
) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
            request_id=request_id_context.get(),
            details=list(details),
        )
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


def _field_code(error_type: str) -> str:
    if error_type == "missing":
        return "missing"
    if "too_long" in error_type:
        return "too_long"
    if "type" in error_type or "int_parsing" in error_type or "date" in error_type:
        return "invalid_type"
    return "invalid_value"


def _validation_problem(
    error: ValidationError,
    *,
    prefix: str | None = None,
) -> ApiProblem:
    details: list[FieldError] = []
    for item in error.errors():
        location = [str(part) for part in item.get("loc", ())]
        parts = ([prefix] if prefix else []) + location
        field_name = ".".join(parts) or prefix or "request"
        message = str(item.get("msg", "Invalid value."))
        details.append(
            FieldError(
                field=field_name,
                code=_field_code(str(item.get("type", "invalid_value"))),
                message=message[:500],
            )
        )
    return ApiProblem(
        422,
        ErrorCode.VALIDATION_FAILED,
        "Request validation failed.",
        tuple(details),
    )


def _authenticate(request: Request, harness: WorkflowHarness) -> UserContext:
    header = request.headers.get("Authorization")
    if header is None or not header.startswith("Bearer "):
        raise ApiProblem(401, ErrorCode.UNAUTHORIZED, "Authentication required.")
    token = header.removeprefix("Bearer ").strip()
    context = harness.tokens.get(token)
    if context is None:
        raise ApiProblem(401, ErrorCode.UNAUTHORIZED, "Authentication required.")
    return context


def _capture_outcome(request_id: str, outcome: QueryOutcome) -> CaptureRecord:
    claims = (
        tuple(
            ClaimObservation(
                claim=claim.claim,
                citation_ids=tuple(claim.citation_ids),
            )
            for claim in outcome.claims
        )
        if outcome.claims is not None
        else None
    )
    retrieved = tuple(
        RetrievedCandidate(
            chunk_id=result.chunk.chunk_id,
            document_id=result.chunk.document_id,
            version_id=result.chunk.version_id,
            rank=result.rank,
            score=result.score,
        )
        for result in outcome.retrieved
    )
    return CaptureRecord(
        request_id=request_id,
        retrieved=retrieved,
        claims=claims,
    )


def create_harness_app(harness: WorkflowHarness) -> FastAPI:
    app = FastAPI(title="Aksara Contract Workflow Harness", version="0.0.0")
    app.middleware("http")(add_request_id)

    @app.exception_handler(ApiProblem)
    async def _handle_api_problem(_: Request, problem: ApiProblem) -> JSONResponse:
        return _error_response(
            problem.status_code,
            problem.code,
            problem.message,
            problem.details,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(_: Request, _error: Exception) -> JSONResponse:
        return _error_response(
            500,
            ErrorCode.INTERNAL_ERROR,
            "An internal error occurred.",
        )

    @app.post("/api/v1/documents")
    async def upload_document(request: Request) -> JSONResponse:
        user = _authenticate(request, harness)
        if "knowledge_admin" not in user.roles:
            raise ApiProblem(403, ErrorCode.FORBIDDEN, "Upload is not permitted.")
        try:
            parts = _parse_multipart_form(
                request.headers.get("content-type", ""),
                await request.body(),
            )
        except Exception as error:
            raise ApiProblem(400, ErrorCode.INVALID_REQUEST, "Invalid request body.") from error
        keys = set(parts)
        if keys != {"file", "metadata"}:
            details: list[FieldError] = []
            if "file" not in keys:
                details.append(FieldError(field="file", code="missing", message="Field required."))
            if "metadata" not in keys:
                details.append(
                    FieldError(field="metadata", code="missing", message="Field required.")
                )
            for extra in sorted(keys - {"file", "metadata"}):
                details.append(
                    FieldError(
                        field=extra,
                        code="invalid_value",
                        message="Unexpected form field.",
                    )
                )
            raise ApiProblem(
                422,
                ErrorCode.VALIDATION_FAILED,
                "Request validation failed.",
                tuple(details),
            )
        upload = parts["file"]
        metadata_part = parts["metadata"]
        try:
            metadata_raw = metadata_part.content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ApiProblem(
                422,
                ErrorCode.VALIDATION_FAILED,
                "Request validation failed.",
                (
                    FieldError(
                        field="metadata",
                        code="invalid_value",
                        message="Metadata must be UTF-8 JSON.",
                    ),
                ),
            ) from error
        try:
            metadata_payload = json.loads(metadata_raw)
        except json.JSONDecodeError as error:
            raise ApiProblem(
                422,
                ErrorCode.VALIDATION_FAILED,
                "Request validation failed.",
                (
                    FieldError(
                        field="metadata",
                        code="invalid_value",
                        message="Metadata must be valid JSON.",
                    ),
                ),
            ) from error
        try:
            metadata = DocumentMetadata.model_validate(metadata_payload)
        except ValidationError as error:
            raise _validation_problem(error, prefix="metadata") from error
        content = upload.content
        try:
            filename = validate_original_filename(upload.filename)
        except UploadValidationError as error:
            raise ApiProblem(
                422,
                ErrorCode.VALIDATION_FAILED,
                "Request validation failed.",
                (
                    FieldError(
                        field="file",
                        code="invalid_value",
                        message="Filename is invalid.",
                    ),
                ),
            ) from error
        if not content:
            raise ApiProblem(
                422,
                ErrorCode.VALIDATION_FAILED,
                "Request validation failed.",
                (
                    FieldError(
                        field="file", code="invalid_value", message="File must not be empty."
                    ),
                ),
            )
        if len(content) > harness.max_upload_bytes:
            raise ApiProblem(413, ErrorCode.PAYLOAD_TOO_LARGE, "Upload exceeds size limit.")
        media_type = upload.content_type or ""
        if media_type == "application/pdf":
            document_format = DocumentFormat.PDF
        elif media_type == "text/plain":
            document_format = DocumentFormat.TEXT
        else:
            raise ApiProblem(415, ErrorCode.UNSUPPORTED_MEDIA_TYPE, "Unsupported media type.")
        if document_format is DocumentFormat.TEXT:
            try:
                decoded = content.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise ApiProblem(
                    422,
                    ErrorCode.VALIDATION_FAILED,
                    "Request validation failed.",
                    (
                        FieldError(
                            field="file",
                            code="invalid_value",
                            message="File must be UTF-8 text.",
                        ),
                    ),
                ) from error
            if not decoded.strip():
                raise ApiProblem(
                    422,
                    ErrorCode.VALIDATION_FAILED,
                    "Request validation failed.",
                    (
                        FieldError(
                            field="file",
                            code="invalid_value",
                            message="File must not be empty.",
                        ),
                    ),
                )
        elif not content.startswith(b"%PDF-"):
            raise ApiProblem(
                422,
                ErrorCode.VALIDATION_FAILED,
                "Request validation failed.",
                (FieldError(field="file", code="invalid_value", message="Invalid PDF file."),),
            )
        document_id = harness.next_document_id()
        version_id = harness.next_version_id()
        version = DocumentVersion(
            version_id=version_id,
            document_id=document_id,
            version=1,
            status=DocumentStatus.STORED,
            metadata=metadata,
            format=document_format,
            media_type=media_type,
            original_filename=filename,
            size_bytes=len(content),
            content_hash=hashlib.sha256(content).hexdigest(),
            created_at=harness.created_at,
            indexed_at=None,
            failure=None,
        )
        document = Document(
            document_id=document_id,
            metadata=metadata,
            latest_version=1,
            latest_version_id=version_id,
            created_at=harness.created_at,
            updated_at=harness.created_at,
        )
        try:
            await harness.repository.create_document(document, version)
        except DocumentRepositoryError as error:
            raise ApiProblem(
                503, ErrorCode.DEPENDENCY_UNAVAILABLE, "Dependency unavailable."
            ) from error
        harness.sources[version_id] = content
        harness.pending_version_ids.append(version_id)
        response = DocumentUploadResponse(
            document_id=document_id,
            version_id=version_id,
            version=1,
            status=DocumentStatus.STORED,
            created_at=harness.created_at,
        )
        return JSONResponse(status_code=202, content=response.model_dump(mode="json"))

    @app.get("/api/v1/documents/{document_id}")
    async def get_document_status(document_id: str, request: Request) -> JSONResponse:
        user = _authenticate(request, harness)
        try:
            latest = await harness.repository.get_latest_version(document_id)
        except DocumentRepositoryError as error:
            raise ApiProblem(
                503, ErrorCode.DEPENDENCY_UNAVAILABLE, "Dependency unavailable."
            ) from error
        if latest is None or not is_document_authorized(latest.metadata, user):
            raise ApiProblem(404, ErrorCode.NOT_FOUND, "Document not found.")
        response = DocumentStatusResponse(
            document_id=document_id,
            metadata=latest.metadata,
            latest_version=latest,
        )
        return JSONResponse(status_code=200, content=response.model_dump(mode="json"))

    @app.post("/api/v1/questions")
    async def submit_question(request: Request) -> JSONResponse:
        user = _authenticate(request, harness)
        if not has_query_role(user):
            raise ApiProblem(403, ErrorCode.FORBIDDEN, "Query is not permitted.")
        try:
            payload = await request.json()
        except Exception as error:
            raise ApiProblem(400, ErrorCode.INVALID_REQUEST, "Invalid request body.") from error
        if not isinstance(payload, dict):
            raise ApiProblem(400, ErrorCode.INVALID_REQUEST, "Invalid request body.")
        try:
            question_request = QuestionRequest.model_validate(payload)
        except ValidationError as error:
            raise _validation_problem(error) from error
        try:
            outcome = await answer_question(
                question_request.question,
                user,
                repository=harness.repository,
                search=harness.search,
                llm=harness.llm,
                today=harness.today,
            )
        except (SearchProviderError, LLMProviderError, DocumentRepositoryError) as error:
            raise ApiProblem(
                503, ErrorCode.DEPENDENCY_UNAVAILABLE, "Dependency unavailable."
            ) from error
        request_id = request_id_context.get()
        harness.capture_store[request_id] = _capture_outcome(request_id, outcome)
        return JSONResponse(status_code=200, content=outcome.answer.model_dump(mode="json"))

    return app
