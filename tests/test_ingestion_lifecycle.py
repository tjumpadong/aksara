from datetime import UTC, date, datetime

import pytest

from aksara.domain.enums import Classification, DocumentLanguage, DocumentStatus
from aksara.domain.errors import (
    DocumentParsingError,
    DocumentRepositoryError,
    EmptyDocumentError,
    MalformedDocumentError,
)
from aksara.domain.models import DocumentMetadata
from aksara.ingestion.errors import (
    ChunkingError,
    ContentHashMismatchError,
    EmbeddingModelMismatchError,
    IngestionConfigurationError,
    InvalidStatusTransitionError,
)
from aksara.ingestion.lifecycle import (
    RetryPolicy,
    VersionFailureMapper,
    business_today,
    ensure_transition_allowed,
    is_effective,
    is_transient_error,
)


def _metadata(*, effective_from: date, effective_to: date | None = None) -> DocumentMetadata:
    return DocumentMetadata(
        title="Synthetic Policy",
        owner="operations-policy-owner",
        department="operations",
        classification=Classification.INTERNAL,
        language=DocumentLanguage.ENGLISH,
        effective_from=effective_from,
        effective_to=effective_to,
        source_reference="synthetic-policy-001",
    )


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (DocumentStatus.RECEIVED, DocumentStatus.STORED),
        (DocumentStatus.STORED, DocumentStatus.PROCESSING),
        (DocumentStatus.PROCESSING, DocumentStatus.RETRY_PENDING),
        (DocumentStatus.PROCESSING, DocumentStatus.FAILED),
        (DocumentStatus.PROCESSING, DocumentStatus.INDEXED),
        (DocumentStatus.INDEXED, DocumentStatus.ACTIVE),
        (DocumentStatus.ACTIVE, DocumentStatus.SUPERSEDED),
        (DocumentStatus.ACTIVE, DocumentStatus.ARCHIVED),
        (DocumentStatus.ACTIVE, DocumentStatus.DELETION_REQUESTED),
        (DocumentStatus.DELETION_REQUESTED, DocumentStatus.PURGED),
        (DocumentStatus.FAILED, DocumentStatus.PROCESSING),
        (DocumentStatus.RETRY_PENDING, DocumentStatus.PROCESSING),
    ],
)
def test_allowed_lifecycle_transitions(current: DocumentStatus, target: DocumentStatus) -> None:
    ensure_transition_allowed(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (DocumentStatus.STORED, DocumentStatus.ACTIVE),
        (DocumentStatus.INDEXED, DocumentStatus.FAILED),
        (DocumentStatus.ACTIVE, DocumentStatus.PROCESSING),
        (DocumentStatus.PURGED, DocumentStatus.ACTIVE),
        (DocumentStatus.REJECTED, DocumentStatus.STORED),
    ],
)
def test_invalid_lifecycle_transitions_fail(
    current: DocumentStatus, target: DocumentStatus
) -> None:
    with pytest.raises(InvalidStatusTransitionError) as error:
        ensure_transition_allowed(current, target)

    assert error.value.code == "invalid_status_transition"


def test_is_effective_is_inclusive_in_business_calendar_days() -> None:
    metadata = _metadata(effective_from=date(2026, 1, 10), effective_to=date(2026, 1, 20))

    assert not is_effective(metadata, today=date(2026, 1, 9))
    assert is_effective(metadata, today=date(2026, 1, 10))
    assert is_effective(metadata, today=date(2026, 1, 20))
    assert not is_effective(metadata, today=date(2026, 1, 21))


def test_is_effective_without_end_date_remains_effective() -> None:
    metadata = _metadata(effective_from=date(2026, 1, 10))

    assert is_effective(metadata, today=date(2030, 1, 1))


def test_business_today_uses_configured_timezone_boundary() -> None:
    instant = datetime(2026, 1, 1, 18, 0, tzinfo=UTC)

    assert business_today("Asia/Bangkok", now=instant) == date(2026, 1, 2)
    assert business_today("UTC", now=instant) == date(2026, 1, 1)


def test_business_today_rejects_invalid_timezone_or_naive_clock() -> None:
    with pytest.raises(IngestionConfigurationError):
        business_today("Invalid/Zone", now=datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(IngestionConfigurationError):
        business_today("UTC", now=datetime(2026, 1, 1))


def test_retry_policy_uses_bounded_exponential_backoff_and_jitter() -> None:
    policy = RetryPolicy(
        max_attempts=5,
        base_seconds=30.0,
        max_seconds=1800.0,
        jitter_ratio=0.0,
    )
    assert policy.delay_for(1) == 30.0
    assert policy.delay_for(2) == 60.0
    assert policy.delay_for(3) == 120.0
    assert policy.delay_for(10) == 1800.0

    jittered = RetryPolicy(
        max_attempts=5,
        base_seconds=30.0,
        max_seconds=1800.0,
        jitter_ratio=0.2,
    )
    assert jittered.delay_for(1, jitter_sample=1.0) == pytest.approx(36.0)
    assert jittered.delay_for(1, jitter_sample=-1.0) == pytest.approx(24.0)
    assert jittered.delay_for(10, jitter_sample=1.0) == 1800.0


def test_retry_policy_rejects_invalid_configuration() -> None:
    with pytest.raises(IngestionConfigurationError):
        RetryPolicy(max_attempts=0)
    with pytest.raises(IngestionConfigurationError):
        RetryPolicy(base_seconds=0)
    with pytest.raises(IngestionConfigurationError):
        RetryPolicy(jitter_ratio=1.5)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (DocumentRepositoryError("timeout"), True),
        (DocumentParsingError("provider timeout"), True),
        (OSError("network timeout"), True),
        (MalformedDocumentError("bad"), False),
        (EmptyDocumentError("empty"), False),
        (ChunkingError("bad"), False),
        (ContentHashMismatchError("bad"), False),
        (EmbeddingModelMismatchError("bad"), False),
        (ValueError("bad"), False),
    ],
)
def test_transient_error_classification(error: Exception, expected: bool) -> None:
    assert is_transient_error(error) is expected


def test_failure_mapper_uses_safe_stable_codes_and_messages() -> None:
    error = MalformedDocumentError("internal host secret document content")
    failure = VersionFailureMapper.from_error(error)

    assert failure.code == "malformed_document"
    assert "secret" not in failure.message
    assert len(failure.message) <= 500
    assert VersionFailureMapper.retries_exhausted().code == "retries_exhausted"
