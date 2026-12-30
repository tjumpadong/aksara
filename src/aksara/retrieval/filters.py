"""Compile authorization and effective-date predicates into search filters."""

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from aksara.domain.enums import Classification
from aksara.domain.models import UserContext
from aksara.retrieval.authorization import (
    AuthorizationPolicy,
    normalized_department,
)
from aksara.retrieval.errors import AuthorizationDeniedError, AuthorizationPolicyError


@dataclass(frozen=True)
class CompiledSearchFilter:
    """Fail-closed OData filter plus the provenance recorded in diagnostics."""

    expression: str
    filter_hash: str
    policy_version: str
    business_date: date


def business_date_for(timezone: ZoneInfo, now: datetime | None = None) -> date:
    """Return today's date in the configured business timezone.

    Naive timestamps are interpreted as business-local wall time; aware
    timestamps are converted into the configured business timezone.
    """
    if now is None:
        return datetime.now(timezone).date()
    if now.tzinfo is None:
        return now.date()
    return now.astimezone(timezone).date()


def format_odata_date(value: date) -> str:
    """Encode a calendar date as an OData DateTimeOffset literal for filtering."""
    return f"{value.isoformat()}T00:00:00Z"


def odata_string_literal(value: str) -> str:
    """Quote and escape a string for an OData filter expression."""
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in value):
        raise AuthorizationPolicyError("filter values must not contain control characters")
    return "'" + value.replace("'", "''") + "'"


class SearchFilterCompiler:
    """Build the authorization and effective-date predicate applied inside search."""

    def __init__(
        self,
        *,
        policy: AuthorizationPolicy | None = None,
        timezone: ZoneInfo,
    ) -> None:
        self._policy = policy if policy is not None else AuthorizationPolicy()
        self._timezone = timezone

    @property
    def policy(self) -> AuthorizationPolicy:
        """Policy used for predicate compilation and post-retrieval re-checks."""
        return self._policy

    @property
    def timezone(self) -> ZoneInfo:
        """Configured business timezone."""
        return self._timezone

    def compile(
        self,
        user_context: UserContext,
        *,
        today: date | None = None,
    ) -> CompiledSearchFilter:
        """Compile the filter for a caller; deny callers without a query scope."""
        resolved_today = today if today is not None else business_date_for(self._timezone)
        if not user_context.principal_id.strip():
            raise AuthorizationDeniedError("caller principal is missing")
        if not self._policy.has_query_role(user_context):
            raise AuthorizationDeniedError("caller has no query role")

        try:
            authorization_predicate = self._authorization_predicate(user_context)
            effective_predicate = self._effective_date_predicate(resolved_today)
            expression = f"({authorization_predicate}) and ({effective_predicate})"
            filter_hash = hashlib.sha256(
                f"{self._policy.policy_version}|{expression}".encode()
            ).hexdigest()
        except AuthorizationPolicyError:
            raise
        except ValueError as exc:
            raise AuthorizationPolicyError("authorization filter compilation failed") from exc

        if not expression.strip():
            raise AuthorizationPolicyError("authorization filter must not be empty")
        return CompiledSearchFilter(
            expression=expression,
            filter_hash=filter_hash,
            policy_version=self._policy.policy_version,
            business_date=resolved_today,
        )

    def compile_now(
        self,
        user_context: UserContext,
        *,
        now: datetime | None = None,
    ) -> CompiledSearchFilter:
        """Compile the filter using the business date at the given instant."""
        return self.compile(
            user_context,
            today=business_date_for(self._timezone, now),
        )

    def _authorization_predicate(self, user_context: UserContext) -> str:
        internal = odata_string_literal(Classification.INTERNAL.value)
        confidential = odata_string_literal(Classification.CONFIDENTIAL.value)
        restricted = odata_string_literal(Classification.RESTRICTED.value)
        branches = [f"classification eq {internal}"]
        department = normalized_department(user_context.department)
        if department is not None:
            department_literal = odata_string_literal(department)
            branches.append(
                f"(classification eq {confidential} and department eq {department_literal})"
            )
            if self._allows_restricted(user_context):
                branches.append(
                    f"(classification eq {restricted} and department eq {department_literal})"
                )
        return " or ".join(branches)

    def _allows_restricted(self, user_context: UserContext) -> bool:
        return (
            self._policy.restricted_reader_role in user_context.roles
            or self._policy.restricted_readers_group in user_context.groups
        )

    def _effective_date_predicate(self, today: date) -> str:
        today_literal = format_odata_date(today)
        return (
            f"effective_from le {today_literal} and "
            f"(effective_to eq null or effective_to ge {today_literal})"
        )
