"""Document read-policy checks used for evidence and citation re-checks."""

from typing import Final, assert_never

from aksara.domain.enums import Classification
from aksara.domain.models import DocumentMetadata, UserContext

QUERY_ROLES: Final[frozenset[str]] = frozenset(
    {"employee", "knowledge_admin", "security_admin", "evaluator"}
)
RESTRICTED_READER_ROLE: Final = "restricted_reader"
RESTRICTED_READERS_GROUP: Final = "restricted-readers"


def has_query_role(user_context: UserContext) -> bool:
    """Return whether the caller holds at least one query role."""
    return bool(user_context.roles & QUERY_ROLES)


def is_document_authorized(user_context: UserContext, metadata: DocumentMetadata) -> bool:
    """Apply the MVP read matrix for a document metadata snapshot.

    Deny by default. Internal documents require a query role; Confidential and
    Restricted documents also require an exact, non-empty department match;
    Restricted documents additionally require the restricted reader role or
    group.
    """
    if not has_query_role(user_context):
        return False
    caller_department = (user_context.department or "").strip()
    document_department = metadata.department.strip()
    department_matches = bool(caller_department) and caller_department == document_department

    match metadata.classification:
        case Classification.INTERNAL:
            return True
        case Classification.CONFIDENTIAL:
            return department_matches
        case Classification.RESTRICTED:
            return department_matches and (
                RESTRICTED_READER_ROLE in user_context.roles
                or RESTRICTED_READERS_GROUP in user_context.groups
            )
        case unreachable:
            assert_never(unreachable)
