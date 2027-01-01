"""Question-answering HTTP endpoint."""

import logging

from fastapi import APIRouter, HTTPException, Request
from opentelemetry import trace

from aksara.api.auth import (
    AuthenticationError,
    AuthorizationError,
    UserContextResolver,
)
from aksara.api.schemas import QuestionRequest
from aksara.domain.errors import (
    DocumentRepositoryError,
    LLMProviderError,
    SearchProviderError,
)
from aksara.domain.models import Answer, UserContext
from aksara.generation.authorization import has_query_role
from aksara.generation.service import RagService
from aksara.middleware import request_id_context

_LOGGER = logging.getLogger("aksara.api")
_TRACER = trace.get_tracer("aksara.api")
router = APIRouter(prefix="/api/v1", tags=["questions"])


async def _resolve_user_context(request: Request) -> UserContext:
    authorization = request.headers.get("Authorization")
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    resolver: UserContextResolver | None = getattr(request.app.state, "user_context_resolver", None)
    if resolver is None:
        raise HTTPException(
            status_code=503,
            detail="Authentication service is unavailable.",
        )
    with _TRACER.start_as_current_span(
        "auth.resolve", record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            user_context = await resolver(token)
        except AuthenticationError:
            span.set_attribute("auth.outcome", "unauthenticated")
            raise HTTPException(
                status_code=401,
                detail="Authentication required.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from None
        except AuthorizationError:
            span.set_attribute("auth.outcome", "forbidden")
            raise HTTPException(status_code=403, detail="Access denied.") from None
        span.set_attribute("auth.outcome", "authorized")
        return user_context


@router.post("/questions", response_model=Answer, summary="Submit a question")
async def ask_question(payload: QuestionRequest, request: Request) -> Answer:
    """Answer a validated question from authorized evidence or abstain safely."""
    user_context = await _resolve_user_context(request)
    if not has_query_role(user_context):
        raise HTTPException(status_code=403, detail="Access denied.")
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
