"""Document status endpoint with read-policy enforcement."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request

from aksara.api.auth import resolved_user_context
from aksara.api.schemas import DocumentStatusResponse
from aksara.config import Settings
from aksara.domain.errors import DocumentRepositoryError
from aksara.domain.models import UserContext
from aksara.generation.authorization import has_query_role, is_document_authorized
from aksara.generation.config import today_in_timezone
from aksara.generation.evidence import is_effective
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
    user_context = resolved_user_context(request)
    if not has_query_role(user_context):
        _audit_denial(document_id, user_context, reason="missing_query_role")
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
        _audit_denial(document_id, user_context, reason="document_not_authorized_or_missing")
        raise HTTPException(status_code=404, detail="Document not found.")
    settings: Settings = request.app.state.settings
    today = today_in_timezone(settings.business_timezone)()
    if not is_effective(latest.metadata, today):
        _audit_denial(document_id, user_context, reason="document_not_effective")
        raise HTTPException(status_code=404, detail="Document not found.")
    _AUDIT_LOGGER.info(
        "audit.document_status_allowed",
        extra={
            "event": "audit.document_status_allowed",
            "outcome": "allow",
            "action": "document_status",
            "principal_id": user_context.principal_id,
            "document_id": document_id,
        },
    )
    return DocumentStatusResponse(
        document_id=document_id,
        metadata=latest.metadata,
        latest_version=latest,
    )


def _audit_denial(document_id: str, user_context: UserContext, *, reason: str) -> None:
    _AUDIT_LOGGER.warning(
        "audit.authorization_denied",
        extra={
            "event": "audit.authorization_denied",
            "outcome": "deny",
            "action": "document_status",
            "principal_id": user_context.principal_id,
            "reason_code": reason,
            "document_id": document_id,
        },
    )
