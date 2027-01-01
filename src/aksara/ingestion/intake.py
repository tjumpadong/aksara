"""Synchronous upload validation and stored record construction for ingestion."""

import hashlib
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from aksara.domain.enums import DocumentFormat, DocumentStatus
from aksara.domain.errors import EmptyDocumentError
from aksara.domain.models import Document, DocumentMetadata, DocumentVersion
from aksara.ingestion.errors import (
    IngestionConfigurationError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    UploadValidationError,
)
from aksara.ingestion.parser import decode_plain_text_content, validate_pdf_structure

DEFAULT_MAX_UPLOAD_BYTES = 26_214_400

_MEDIA_TYPE_TO_FORMAT: dict[str, DocumentFormat] = {
    "application/pdf": DocumentFormat.PDF,
    "text/plain": DocumentFormat.TEXT,
}
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *{f"COM{index}" for index in range(1, 10)},
        *{f"LPT{index}" for index in range(1, 10)},
    }
)


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """A validated immutable upload ready for storage and version registration."""

    metadata: DocumentMetadata
    format: DocumentFormat
    media_type: str
    original_filename: str
    content: bytes
    size_bytes: int
    content_hash: str


def _validate_metadata(metadata: DocumentMetadata | Mapping[str, Any]) -> DocumentMetadata:
    if isinstance(metadata, DocumentMetadata):
        return metadata
    try:
        return DocumentMetadata.model_validate(metadata)
    except ValidationError as error:
        raise UploadValidationError("document metadata is invalid") from error


def validate_original_filename(filename: str | None) -> str:
    """Validate a client filename without treating it as a storage path."""
    if filename is None:
        raise UploadValidationError("filename is required")
    original_filename = filename.strip()
    if not original_filename:
        raise UploadValidationError("filename is required")
    if len(original_filename) > 512:
        raise UploadValidationError("filename is too long")
    if any(unicodedata.category(char).startswith("C") for char in original_filename):
        raise UploadValidationError("filename contains invalid control characters")
    if (
        "/" in original_filename
        or "\\" in original_filename
        or ":" in original_filename
        or ".." in original_filename
        or original_filename.startswith(".")
        or original_filename.endswith(".")
    ):
        raise UploadValidationError("filename contains an unsafe path or traversal sequence")
    stem = original_filename.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise UploadValidationError("filename uses a reserved device name")
    return original_filename


def validate_submission(
    *,
    metadata: DocumentMetadata | Mapping[str, Any],
    filename: str | None,
    media_type: str,
    content: bytes,
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> ValidatedUpload:
    """Validate upload identity, type, size, and content before persistence."""

    if max_upload_bytes <= 0:
        raise IngestionConfigurationError("max_upload_bytes must be positive")
    validated_metadata = _validate_metadata(metadata)
    original_filename = validate_original_filename(filename)

    base_media_type = media_type.partition(";")[0].strip().lower()
    document_format = _MEDIA_TYPE_TO_FORMAT.get(base_media_type)
    if document_format is None:
        raise UnsupportedMediaTypeError("unsupported media type")

    if len(content) > max_upload_bytes:
        raise PayloadTooLargeError("uploaded file exceeds the maximum allowed size")
    if not content:
        raise EmptyDocumentError("document content is empty")

    if document_format is DocumentFormat.TEXT:
        decode_plain_text_content(content)
    else:
        validate_pdf_structure(content)

    return ValidatedUpload(
        metadata=validated_metadata,
        format=document_format,
        media_type=base_media_type,
        original_filename=original_filename,
        content=content,
        size_bytes=len(content),
        content_hash=hashlib.sha256(content).hexdigest(),
    )


def build_stored_document(
    upload: ValidatedUpload,
    *,
    document_id: str,
    version_id: str,
    created_at: datetime | None = None,
) -> tuple[Document, DocumentVersion]:
    """Build the initial `Document` and stored `DocumentVersion` contract models."""

    timestamp = created_at if created_at is not None else datetime.now(UTC)
    version = DocumentVersion(
        version_id=version_id,
        document_id=document_id,
        version=1,
        status=DocumentStatus.STORED,
        metadata=upload.metadata,
        format=upload.format,
        media_type=upload.media_type,
        original_filename=upload.original_filename,
        size_bytes=upload.size_bytes,
        content_hash=upload.content_hash,
        created_at=timestamp,
        indexed_at=None,
        failure=None,
    )
    document = Document(
        document_id=document_id,
        metadata=upload.metadata,
        latest_version=1,
        latest_version_id=version_id,
        created_at=timestamp,
        updated_at=timestamp,
    )
    return document, version
