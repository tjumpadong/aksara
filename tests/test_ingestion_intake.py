from datetime import UTC, datetime

import pytest

from aksara.domain.enums import (
    Classification,
    DocumentFormat,
    DocumentLanguage,
    DocumentStatus,
)
from aksara.domain.errors import EmptyDocumentError, MalformedDocumentError
from aksara.ingestion.errors import (
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    UploadValidationError,
)
from aksara.ingestion.intake import build_stored_document, validate_submission
from tests.support.builders import make_metadata
from tests.support.fixtures import fixture_path


def test_validate_submission_accepts_utf8_text_with_charset_media_type() -> None:
    metadata = make_metadata(
        classification=Classification.CONFIDENTIAL,
        language=DocumentLanguage.THAI,
    )
    content = "นโยบายการลา\r\n".encode()

    upload = validate_submission(
        metadata=metadata,
        filename=" policy.txt ",
        media_type="text/plain; charset=utf-8",
        content=content,
    )

    assert upload.metadata == metadata
    assert upload.format is DocumentFormat.TEXT
    assert upload.media_type == "text/plain"
    assert upload.original_filename == "policy.txt"
    assert upload.size_bytes == len(content)
    assert upload.content_hash == __import__("hashlib").sha256(content).hexdigest()
    assert upload.content == content


def test_validate_submission_accepts_pdf_fixture() -> None:
    content = fixture_path("documents/english_policy.pdf").read_bytes()
    upload = validate_submission(
        metadata=make_metadata(),
        filename="english_policy.pdf",
        media_type="application/pdf",
        content=content,
    )

    assert upload.format is DocumentFormat.PDF
    assert upload.size_bytes == len(content)


def test_validate_submission_rejects_bad_file_identity_and_types() -> None:
    metadata = make_metadata()
    with pytest.raises(UploadValidationError):
        validate_submission(
            metadata=metadata,
            filename=" ",
            media_type="text/plain",
            content=b"text",
        )
    with pytest.raises(UnsupportedMediaTypeError) as unsupported:
        validate_submission(
            metadata=metadata,
            filename="policy.docx",
            media_type="application/vnd.openxmlformats",
            content=b"text",
        )
    assert unsupported.value.code == "unsupported_media_type"


def test_validate_submission_rejects_size_and_empty_content() -> None:
    metadata = make_metadata()
    with pytest.raises(PayloadTooLargeError) as too_large:
        validate_submission(
            metadata=metadata,
            filename="large.txt",
            media_type="text/plain",
            content=b"a" * 11,
            max_upload_bytes=10,
        )
    assert too_large.value.code == "payload_too_large"

    with pytest.raises(EmptyDocumentError):
        validate_submission(
            metadata=metadata,
            filename="empty.txt",
            media_type="text/plain",
            content=b"",
        )
    with pytest.raises(EmptyDocumentError):
        validate_submission(
            metadata=metadata,
            filename="whitespace.txt",
            media_type="text/plain",
            content=b" \n\t",
        )


def test_validate_submission_rejects_malformed_text_and_pdf() -> None:
    metadata = make_metadata()
    with pytest.raises(MalformedDocumentError):
        validate_submission(
            metadata=metadata,
            filename="bad.txt",
            media_type="text/plain",
            content=b"\xff\xfe",
        )
    with pytest.raises(MalformedDocumentError):
        validate_submission(
            metadata=metadata,
            filename="bad.pdf",
            media_type="application/pdf",
            content=fixture_path("documents/malformed.pdf").read_bytes(),
        )


def test_validate_submission_validates_mapping_metadata() -> None:
    upload = validate_submission(
        metadata=make_metadata().model_dump(),
        filename="policy.txt",
        media_type="text/plain",
        content=b"Synthetic policy",
    )

    assert upload.metadata.title == "Synthetic Test Policy"


def test_build_stored_document_creates_immutable_stored_version() -> None:
    upload = validate_submission(
        metadata=make_metadata(),
        filename="policy.txt",
        media_type="text/plain",
        content=b"Synthetic policy",
    )
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)

    document, version = build_stored_document(
        upload,
        document_id="doc-001",
        version_id="ver-001",
        created_at=timestamp,
    )

    assert document.document_id == "doc-001"
    assert document.latest_version == 1
    assert document.latest_version_id == "ver-001"
    assert document.metadata == upload.metadata
    assert version.version == 1
    assert version.status is DocumentStatus.STORED
    assert version.content_hash == upload.content_hash
    assert version.size_bytes == upload.size_bytes
    assert version.created_at == timestamp
    assert version.indexed_at is None
    assert version.failure is None
