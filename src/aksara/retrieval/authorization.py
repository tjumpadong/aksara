"""Deny-by-default document authorization policy for retrieval."""

from dataclasses import dataclass
from datetime import date

from aksara.domain.enums import Classification
from aksara.domain.models import DocumentMetadata, UserContext

DEFAULT_QUERY_ROLES = frozenset({"employee", "knowledge_admin", "security_admin", "evaluator"})
DEFAULT_RESTRICTED_READER_ROLE = "restricted_reader"
DEFAULT_RESTRICTED_READERS_GROUP = "restricted-readers"
DEFAULT_POLICY_VERSION = "mvp-policy-v1"


@dataclass(frozen=True)
class AuthorizationPolicy:
    """Classification, department, and role/group access policy.

    The policy uses only shared contract fields: caller roles, groups, and
    department from UserContext, plus classification, department, and effective
    dates from DocumentMetadata. Comparisons are exact after trimming whitespace;
    no case or Unicode normalization is applied silently.
    """

    query_roles: frozenset[str] = DEFAULT_QUERY_ROLES
    restricted_reader_role: str = DEFAULT_RESTRICTED_READER_ROLE
    restricted_readers_group: str = DEFAULT_RESTRICTED_READERS_GROUP
    policy_version: str = DEFAULT_POLICY_VERSION

    def __post_init__(self) -> None:
        if not self.query_roles:
            raise ValueError("authorization policy must define at least one query role")
        if not self.restricted_reader_role.strip():
            raise ValueError("restricted_reader_role must not be empty")
        if not self.restricted_readers_group.strip():
            raise ValueError("restricted_readers_group must not be empty")
        if not self.policy_version.strip():
            raise ValueError("policy_version must not be empty")

    def has_query_role(self, user_context: UserContext) -> bool:
        """Return whether the caller holds any configured query role."""
        return bool(self.query_roles.intersection(user_context.roles))

    def can_read_metadata(
        self,
        metadata: DocumentMetadata,
        user_context: UserContext,
    ) -> bool:
        """Evaluate the read matrix for a document metadata record."""
        if not user_context.principal_id.strip():
            return False
        if not self.has_query_role(user_context):
            return False
        classification = metadata.classification
        if classification is Classification.INTERNAL:
            return True
        if classification is Classification.CONFIDENTIAL:
            return _same_department(metadata.department, user_context.department)
        if classification is Classification.RESTRICTED:
            if not _same_department(metadata.department, user_context.department):
                return False
            return (
                self.restricted_reader_role in user_context.roles
                or self.restricted_readers_group in user_context.groups
            )
        return False

    def is_authorized_record(
        self,
        metadata: DocumentMetadata,
        user_context: UserContext,
        business_date: date,
    ) -> bool:
        """Return whether the record is both authorized and effective today."""
        return self.can_read_metadata(metadata, user_context) and is_effective(
            metadata, business_date
        )

    def can_read_department(self, department: str | None, user_context: UserContext) -> bool:
        """Return whether a non-empty caller department matches an indexed department."""
        return _same_department(department, user_context.department)


def is_effective(metadata: DocumentMetadata, business_date: date) -> bool:
    """Evaluate inclusive effective dates in the configured business timezone."""
    if metadata.effective_from > business_date:
        return False
    return metadata.effective_to is None or business_date <= metadata.effective_to


def normalized_department(value: str | None) -> str | None:
    """Return a trimmed department value, treating whitespace-only values as absent."""
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def _same_department(
    document_department: str | None,
    caller_department: str | None,
) -> bool:
    caller = normalized_department(caller_department)
    document = normalized_department(document_department)
    return caller is not None and document is not None and caller == document
