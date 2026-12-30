from datetime import date

from aksara.domain.enums import Classification
from aksara.generation.authorization import is_document_authorized
from aksara.generation.evidence import is_effective
from tests.support.builders import make_metadata, make_user_context


def test_internal_documents_require_a_query_role() -> None:
    metadata = make_metadata(classification=Classification.INTERNAL)

    assert is_document_authorized(make_user_context(), metadata) is True
    assert is_document_authorized(make_user_context(roles=()), metadata) is False
    assert (
        is_document_authorized(make_user_context(roles=("restricted_reader",)), metadata) is False
    )


def test_confidential_documents_require_matching_department() -> None:
    metadata = make_metadata(
        classification=Classification.CONFIDENTIAL,
        department="operations",
    )

    assert (
        is_document_authorized(
            make_user_context(department="operations"),
            metadata,
        )
        is True
    )
    assert (
        is_document_authorized(
            make_user_context(department=" operations "),
            metadata,
        )
        is True
    )
    assert is_document_authorized(make_user_context(department="finance"), metadata) is False
    assert is_document_authorized(make_user_context(department="Operations"), metadata) is False
    assert is_document_authorized(make_user_context(department=None), metadata) is False


def test_restricted_documents_require_department_and_reader_grant() -> None:
    metadata = make_metadata(
        classification=Classification.RESTRICTED,
        department="operations",
    )

    assert (
        is_document_authorized(
            make_user_context(department="operations"),
            metadata,
        )
        is False
    )
    assert (
        is_document_authorized(
            make_user_context(
                department="operations",
                roles=("employee", "restricted_reader"),
            ),
            metadata,
        )
        is True
    )
    assert (
        is_document_authorized(
            make_user_context(
                department="operations",
                groups=("restricted-readers",),
            ),
            metadata,
        )
        is True
    )
    assert (
        is_document_authorized(
            make_user_context(
                department="finance",
                roles=("employee", "restricted_reader"),
            ),
            metadata,
        )
        is False
    )
    assert (
        is_document_authorized(
            make_user_context(
                department="operations",
                roles=("restricted_reader",),
            ),
            metadata,
        )
        is False
    )


def test_effective_dates_are_inclusive_calendar_dates() -> None:
    metadata = make_metadata(
        effective_from=date(2026, 1, 1),
        effective_to=date(2026, 6, 30),
    )

    assert is_effective(metadata, date(2025, 12, 31)) is False
    assert is_effective(metadata, date(2026, 1, 1)) is True
    assert is_effective(metadata, date(2026, 6, 30)) is True
    assert is_effective(metadata, date(2026, 7, 1)) is False

    open_ended = make_metadata(effective_from=date(2026, 1, 1), effective_to=None)
    assert is_effective(open_ended, date(2026, 12, 16)) is True
