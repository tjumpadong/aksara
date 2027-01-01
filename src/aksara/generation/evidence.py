"""Post-retrieval evidence filtering and citation-time authorization re-checks."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from aksara.domain.enums import DocumentStatus
from aksara.domain.models import DocumentMetadata, DocumentVersion, SearchResult, UserContext
from aksara.generation.authorization import is_document_authorized
from aksara.interfaces.repository import DocumentRepository

Authorizer = Callable[[UserContext, DocumentMetadata], bool]

_AUDIT_LOGGER = logging.getLogger("aksara.audit")


class EvidenceStatus(StrEnum):
    """Outcome of re-checking one evidence version."""

    ALLOWED = "allowed"
    OUTDATED = "outdated"
    UNAUTHORIZED = "unauthorized"


@dataclass(frozen=True, slots=True)
class EvidenceSelection:
    """Surviving evidence after the post-retrieval state and policy re-check."""

    results: tuple[SearchResult, ...]
    unauthorized_count: int
    outdated_count: int


def is_effective(metadata: DocumentMetadata, today: date) -> bool:
    """Return whether the document is effective on ``today`` (inclusive dates)."""
    if metadata.effective_from > today:
        return False
    return metadata.effective_to is None or today <= metadata.effective_to


class EvidenceGuard:
    """Re-check retrieved and cited evidence against current repository state."""

    def __init__(
        self,
        *,
        repository: DocumentRepository,
        today_provider: Callable[[], date],
        authorizer: Authorizer = is_document_authorized,
    ) -> None:
        self._repository = repository
        self._today_provider = today_provider
        self._authorizer = authorizer

    async def filter_results(
        self,
        results: Sequence[SearchResult],
        user_context: UserContext,
    ) -> EvidenceSelection:
        """Drop evidence that is missing, outdated, inactive, or unauthorized."""
        today = self._today_provider()
        survivors: list[SearchResult] = []
        unauthorized_count = 0
        outdated_count = 0

        for result in sorted(results, key=lambda item: item.rank):
            status, current = await self._check_result(result, user_context, today)
            match status:
                case EvidenceStatus.ALLOWED:
                    if current is not None:
                        survivors.append(
                            result.model_copy(update={"document_metadata": current.metadata})
                        )
                case EvidenceStatus.OUTDATED:
                    outdated_count += 1
                case EvidenceStatus.UNAUTHORIZED:
                    unauthorized_count += 1
                    self._audit_denial(result, user_context, reason="unauthorized_citation")
        return EvidenceSelection(
            results=tuple(survivors),
            unauthorized_count=unauthorized_count,
            outdated_count=outdated_count,
        )

    async def check_citations(
        self,
        cited_results: Sequence[tuple[str, SearchResult]],
        user_context: UserContext,
    ) -> EvidenceStatus:
        """Re-check each cited version at citation time.

        Returns UNAUTHORIZED if any citation fails the current policy, otherwise
        OUTDATED if any version is missing or no longer active/effective.
        """
        today = self._today_provider()
        overall = EvidenceStatus.ALLOWED
        for label, result in cited_results:
            status, _ = await self._check_result(result, user_context, today)
            match status:
                case EvidenceStatus.UNAUTHORIZED:
                    self._audit_citation_withheld(label, result, user_context)
                    return EvidenceStatus.UNAUTHORIZED
                case EvidenceStatus.OUTDATED:
                    overall = EvidenceStatus.OUTDATED
                case EvidenceStatus.ALLOWED:
                    continue
        return overall

    async def _check_result(
        self,
        result: SearchResult,
        user_context: UserContext,
        today: date,
    ) -> tuple[EvidenceStatus, DocumentVersion | None]:
        chunk = result.chunk
        latest = await self._repository.get_latest_version(chunk.document_id)
        if latest is not None and latest.version_id == chunk.version_id:
            if not self._authorizer(user_context, latest.metadata):
                return EvidenceStatus.UNAUTHORIZED, latest
            if latest.status is not DocumentStatus.ACTIVE or not is_effective(
                latest.metadata, today
            ):
                return EvidenceStatus.OUTDATED, latest
            return EvidenceStatus.ALLOWED, latest
        current = await self._repository.get_version(chunk.version_id)
        if current is None:
            return EvidenceStatus.OUTDATED, None
        if current.document_id != chunk.document_id or current.version != chunk.version:
            return EvidenceStatus.OUTDATED, None
        if not self._authorizer(user_context, current.metadata):
            return EvidenceStatus.UNAUTHORIZED, current
        return EvidenceStatus.OUTDATED, current

    @staticmethod
    def _audit_denial(
        result: SearchResult,
        user_context: UserContext,
        *,
        reason: str,
    ) -> None:
        chunk = result.chunk
        _AUDIT_LOGGER.warning(
            "audit.authorization_denied",
            extra={
                "event": "audit.authorization_denied",
                "outcome": "deny",
                "action": "retrieval",
                "principal_id": user_context.principal_id,
                "reason_code": reason,
                "document_id": chunk.document_id,
                "version_id": chunk.version_id,
                "chunk_id": chunk.chunk_id,
            },
        )

    @staticmethod
    def _audit_citation_withheld(
        label: str,
        result: SearchResult,
        user_context: UserContext,
    ) -> None:
        chunk = result.chunk
        _AUDIT_LOGGER.warning(
            "audit.citation_withheld",
            extra={
                "event": "audit.citation_withheld",
                "outcome": "withheld",
                "action": "citation_release",
                "principal_id": user_context.principal_id,
                "reason_code": "unauthorized_citation",
                "citation_id": label,
                "document_id": chunk.document_id,
                "version_id": chunk.version_id,
                "chunk_id": chunk.chunk_id,
            },
        )
