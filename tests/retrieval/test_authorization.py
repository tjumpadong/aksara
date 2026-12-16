from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from aksara.domain.enums import Classification
from aksara.retrieval.authorization import AuthorizationPolicy, is_effective
from aksara.retrieval.errors import AuthorizationDeniedError, AuthorizationPolicyError
from aksara.retrieval.filters import (
    SearchFilterCompiler,
    business_date_for,
    odata_string_literal,
)
from tests.support.builders import make_metadata, make_user_context


def test_internal_document_is_readable_by_any_query_role() -> None:
    policy = AuthorizationPolicy()
    metadata = make_metadata(classification=Classification.INTERNAL)

    for role in ("employee", "knowledge_admin", "security_admin", "evaluator"):
        user = make_user_context(roles=(role,), department=None)
        assert policy.can_read_metadata(metadata, user)


def test_caller_without_query_role_is_denied_every_classification() -> None:
    policy = AuthorizationPolicy()
    user = make_user_context(roles=("platform_operator",), department="operations")

    for classification in Classification:
        metadata = make_metadata(classification=classification)
        assert not policy.can_read_metadata(metadata, user)


def test_confidential_document_requires_matching_department() -> None:
    policy = AuthorizationPolicy()
    metadata = make_metadata(
        classification=Classification.CONFIDENTIAL,
        department="operations",
    )

    assert policy.can_read_metadata(metadata, make_user_context(department="operations"))
    assert not policy.can_read_metadata(metadata, make_user_context(department="finance"))
    assert not policy.can_read_metadata(metadata, make_user_context(department=None))
    assert not policy.can_read_metadata(metadata, make_user_context(department="   "))


def test_restricted_document_requires_department_and_role_or_group() -> None:
    policy = AuthorizationPolicy()
    metadata = make_metadata(
        classification=Classification.RESTRICTED,
        department="operations",
    )

    assert policy.can_read_metadata(
        metadata,
        make_user_context(roles=("employee", "restricted_reader"), department="operations"),
    )
    assert policy.can_read_metadata(
        metadata,
        make_user_context(
            roles=("employee",),
            groups=("restricted-readers",),
            department="operations",
        ),
    )
    assert not policy.can_read_metadata(
        metadata,
        make_user_context(roles=("employee",), department="operations"),
    )
    assert not policy.can_read_metadata(
        metadata,
        make_user_context(
            roles=("employee", "restricted_reader"),
            department="finance",
        ),
    )


def test_department_comparison_trims_but_does_not_change_case_or_unicode() -> None:
    policy = AuthorizationPolicy()
    metadata = make_metadata(
        classification=Classification.CONFIDENTIAL,
        department="Operations",
    )

    assert policy.can_read_metadata(metadata, make_user_context(department="  Operations  "))
    assert policy.can_read_metadata(metadata, make_user_context(department="Operations "))
    assert not policy.can_read_metadata(metadata, make_user_context(department="operations"))


def test_effective_dates_are_inclusive() -> None:
    metadata = make_metadata(
        effective_from=date(2026, 1, 10),
        effective_to=date(2026, 1, 20),
    )

    assert not is_effective(metadata, date(2026, 1, 9))
    assert is_effective(metadata, date(2026, 1, 10))
    assert is_effective(metadata, date(2026, 1, 20))
    assert not is_effective(metadata, date(2026, 1, 21))
    assert is_effective(make_metadata(effective_to=None), date(2030, 1, 1))


def test_business_date_uses_configured_timezone() -> None:
    bangkok = ZoneInfo("Asia/Bangkok")

    assert business_date_for(bangkok, datetime(2026, 6, 1, 18, 30, tzinfo=UTC)) == date(2026, 6, 2)
    assert business_date_for(bangkok, datetime(2026, 6, 1, 23, 30)) == date(2026, 6, 1)


def test_filter_compiler_combines_authorization_and_effective_dates() -> None:
    compiler = SearchFilterCompiler(timezone=ZoneInfo("Asia/Bangkok"))

    compiled = compiler.compile(
        make_user_context(department="operations"),
        today=date(2026, 6, 1),
    )

    assert "classification eq 'Internal'" in compiled.expression
    assert (
        "(classification eq 'Confidential' and department eq 'operations')" in compiled.expression
    )
    assert "(classification eq 'Restricted'" not in compiled.expression
    assert "effective_from le 2026-06-01T00:00:00Z" in compiled.expression
    assert "(effective_to eq null or effective_to ge 2026-06-01T00:00:00Z)" in compiled.expression
    assert compiled.policy_version == AuthorizationPolicy().policy_version
    assert len(compiled.filter_hash) == 64


def test_restricted_filter_branch_is_included_only_for_authorized_restricted_callers() -> None:
    compiler = SearchFilterCompiler(timezone=ZoneInfo("UTC"))
    restricted_reader = make_user_context(
        roles=("employee", "restricted_reader"),
        department="operations",
    )
    group_reader = make_user_context(
        roles=("employee",),
        groups=("restricted-readers",),
        department="operations",
    )
    plain_employee = make_user_context(roles=("employee",), department="operations")

    restricted_filter = compiler.compile(restricted_reader, today=date(2026, 6, 1))
    group_filter = compiler.compile(group_reader, today=date(2026, 6, 1))
    plain_filter = compiler.compile(plain_employee, today=date(2026, 6, 1))

    restricted_branch = "(classification eq 'Restricted' and department eq 'operations')"
    assert restricted_branch in restricted_filter.expression
    assert restricted_branch in group_filter.expression
    assert "classification eq 'Restricted'" not in plain_filter.expression


def test_filter_compiler_denies_callers_without_query_role() -> None:
    compiler = SearchFilterCompiler(timezone=ZoneInfo("UTC"))

    with pytest.raises(AuthorizationDeniedError):
        compiler.compile(make_user_context(roles=("platform_operator",)), today=date(2026, 6, 1))


def test_filter_compiler_escapes_department_values_and_rejects_control_characters() -> None:
    compiler = SearchFilterCompiler(timezone=ZoneInfo("UTC"))
    quoted = compiler.compile(
        make_user_context(department="ops' or '1'='1"),
        today=date(2026, 6, 1),
    )

    assert "department eq 'ops'' or ''1''=''1'" in quoted.expression
    assert odata_string_literal("a'b") == "'a''b'"
    with pytest.raises(AuthorizationPolicyError):
        odata_string_literal("bad\nvalue")


def test_filter_hash_is_deterministic_for_same_inputs() -> None:
    compiler = SearchFilterCompiler(timezone=ZoneInfo("UTC"))
    user = make_user_context(department="operations")

    first = compiler.compile(user, today=date(2026, 6, 1))
    second = compiler.compile(user, today=date(2026, 6, 1))

    assert first.filter_hash == second.filter_hash
    assert first.expression == second.expression
