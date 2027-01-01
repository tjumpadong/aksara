"""Question-answering HTTP endpoint."""

import logging

from fastapi import APIRouter, HTTPException, Request

from aksara.api.auth import resolved_user_context
from aksara.api.schemas import QuestionRequest
from aksara.domain.errors import (
    DocumentRepositoryError,
    LLMProviderError,
    SearchProviderError,
)
from aksara.domain.models import Answer
from aksara.generation.authorization import has_query_role
from aksara.generation.service import RagService
from aksara.middleware import request_id_context

_LOGGER = logging.getLogger("aksara.api")
_AUDIT_LOGGER = logging.getLogger("aksara.audit")
router = APIRouter(prefix="/api/v1", tags=["questions"])


@router.post("/questions", response_model=Answer, summary="Submit a question")
async def ask_question(payload: QuestionRequest, request: Request) -> Answer:
    """Answer a validated question from authorized evidence or abstain safely."""
    user_context = resolved_user_context(request)
    if not has_query_role(user_context):
        _AUDIT_LOGGER.warning(
            "audit.authorization_denied",
            extra={
                "event": "audit.authorization_denied",
                "outcome": "deny",
                "action": "query",
                "principal_id": user_context.principal_id,
                "reason_code": "missing_query_role",
            },
        )
        raise HTTPException(status_code=403, detail="Access denied.")
    _AUDIT_LOGGER.info(
        "audit.authorization_allowed",
        extra={
            "event": "audit.authorization_allowed",
            "outcome": "allow",
            "action": "query",
            "principal_id": user_context.principal_id,
            "reason_code": "query_role_present",
        },
    )
    service: RagService | None = getattr(request.app.state, "rag_service", None)
    if service is None:
        raise HTTPException(
            status_code=503,
            detail="A required service is unavailable.",
        )
    try:
        outcome = await service.answer_question(
            payload.question,
            user_context,
            request_id=request_id_context.get(),
        )
    except (SearchProviderError, DocumentRepositoryError, LLMProviderError) as error:
        _LOGGER.error(
            "query.dependency_unavailable",
            extra={
                "event": "query.dependency_unavailable",
                "error_code": error.code,
                "outcome": "error",
            },
        )
        raise HTTPException(
            status_code=503,
            detail="A required service is unavailable.",
        ) from None
    return outcome.answer
