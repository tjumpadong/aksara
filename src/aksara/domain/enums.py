"""Shared enumerations for Aksara domain contracts."""

from enum import StrEnum


class DocumentFormat(StrEnum):
    """Document formats accepted by the MVP ingestion path."""

    PDF = "pdf"
    TEXT = "txt"


class DocumentLanguage(StrEnum):
    """Language classification for documents, chunks, queries, and answers."""

    THAI = "th"
    ENGLISH = "en"
    MIXED = "mixed"


class Classification(StrEnum):
    """Baseline handling level carried in document metadata."""

    INTERNAL = "Internal"
    CONFIDENTIAL = "Confidential"
    RESTRICTED = "Restricted"


class DocumentStatus(StrEnum):
    """Lifecycle state of a document version."""

    RECEIVED = "received"
    REJECTED = "rejected"
    STORED = "stored"
    PROCESSING = "processing"
    RETRY_PENDING = "retry_pending"
    FAILED = "failed"
    INDEXED = "indexed"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"
    DELETION_REQUESTED = "deletion_requested"
    PURGED = "purged"


class AnswerDisposition(StrEnum):
    """Whether the query path answered or abstained."""

    ANSWERED = "answered"
    ABSTAINED = "abstained"
