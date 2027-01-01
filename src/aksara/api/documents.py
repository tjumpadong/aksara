"""Document status endpoint with read-policy enforcement."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request

from aksara.api.auth import authenticate_request
from aksara.api.schemas import DocumentStatusResponse
from aksara.domain.errors import DocumentRepositoryError
from aksara.generation.authorization import has_query_role, is_document_authorized
from aksara.interfaces.repository import DocumentRepository

_LOGGER = logging.getLogger("aksara.api")
_AUDIT_LOGGER = logging.getLogger("aksara.audit")
router = APIRouter(prefix="/api/v1", tags=["documents"])


@router.get(
    "/documents/{document_id}",
    response_model=DocumentStatusResponse,
    summary="Get document status",
)
async def get_document_status(
    document_id: Annotated[str, Path(min_length=1, max_length=128)],
    request: Request,
) -> DocumentStatusResponse:
    """Return status only when the caller may read the latest document version."""
    user_context = await authenticate_request(request)
    if not has_query_role(user_context):
        _audit_denial(document_id, reason="missing_query_role")
        raise HTTPException(status_code=403, detail="Access denied.")
    repository: DocumentRepository | None = getattr(
        request.app.state,
        "document_repository",
        None,
    )
    if repository is None:
        raise HTTPException(
            status_code=503,
            detail="A required service is unavailable.",
        )
    try:
        latest = await repository.get_latest_version(document_id)
    except DocumentRepositoryError as error:
        _LOGGER.error(
            "document.status.dependency_unavailable",
            extra={
                "event": "document.status.dependency_unavailable",
                "error_code": error.code,
                "outcome": "error",
                "document_id": document_id,
            },
        )
        raise HTTPException(
            status_code=503,
            detail="A required service is unavailable.",
        ) from None
    if latest is None or not is_document_authorized(user_context, latest.metadata):
        _audit_denial(document_id, reason="document_not_authorized_or_missing")
        raise HTTPException(status_code=404, detail="Document not found.")
    _AUDIT_LOGGER.info(
        "audit.document_status_allowed",
        extra={
            "event": "audit.document_status_allowed",
            "outcome": "allow",
            "document_id": document_id,
        },
    )
    return DocumentStatusResponse(
        document_id=document_id,
        metadata=latest.metadata,
        latest_version=latest,
    )


def _audit_denial(document_id: str, *, reason: str) -> None:
    _AUDIT_LOGGER.warning(
        "audit.authorization_denied",
        extra={
            "event": "audit.authorization_denied",
            "outcome": "deny",
            "reason_code": reason,
            "document_id": document_id,
        },
    )
