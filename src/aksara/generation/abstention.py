"""Internal reason codes and safe abstention messages."""

from enum import StrEnum
from typing import assert_never

from aksara.domain.enums import DocumentLanguage


class QueryReason(StrEnum):
    """Internal reason codes recorded with query usage records."""

    NO_EVIDENCE = "no_evidence"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    MALFORMED_MODEL_OUTPUT = "malformed_model_output"
    INCOMPLETE_MODEL_OUTPUT = "incomplete_model_output"
    CITATION_VALIDATION_FAILED = "citation_validation_failed"
    UNKNOWN_CITATION = "unknown_citation"
    UNAUTHORIZED_CITATION = "unauthorized_citation"
    OUTDATED_EVIDENCE = "outdated_evidence"
    SENSITIVE_OUTPUT_WITHHELD = "sensitive_output_withheld"


def no_evidence_message(language: DocumentLanguage) -> str:
    """Return a safe abstention message when no authorized evidence remains."""
    match language:
        case DocumentLanguage.THAI:
            return "ไม่พบเอกสารที่ได้รับอนุญาตและเกี่ยวข้องกับคำถามนี้ กรุณาติดต่อเจ้าของเอกสาร"
        case DocumentLanguage.ENGLISH | DocumentLanguage.MIXED:
            return (
                "The available documents do not cover that question. "
                "Contact the document owner for guidance."
            )
        case unreachable:
            assert_never(unreachable)


def insufficient_evidence_message(language: DocumentLanguage) -> str:
    """Return a safe fallback when the model abstains without a message."""
    match language:
        case DocumentLanguage.THAI:
            return "หลักฐานในเอกสารที่มีอยู่ไม่เพียงพอที่จะตอบคำถามนี้"
        case DocumentLanguage.ENGLISH | DocumentLanguage.MIXED:
            return "The available evidence is insufficient to answer that question."
        case unreachable:
            assert_never(unreachable)


def verification_failed_message(language: DocumentLanguage) -> str:
    """Return a safe, non-revealing message when an answer is withheld."""
    match language:
        case DocumentLanguage.THAI:
            return "ไม่สามารถยืนยันคำตอบจากเอกสารอ้างอิงได้ กรุณาติดต่อเจ้าของเอกสาร"
        case DocumentLanguage.ENGLISH | DocumentLanguage.MIXED:
            return (
                "A verified answer could not be produced from the available documents. "
                "Contact the document owner for guidance."
            )
        case unreachable:
            assert_never(unreachable)
