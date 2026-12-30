"""Deterministic Thai/English script-based language detection."""

import re

from aksara.domain.enums import DocumentLanguage

_THAI_CHAR = re.compile(r"[\u0e00-\u0e7f]")
_LATIN_CHAR = re.compile(r"[A-Za-z]")


def detect_language(
    text: str,
    *,
    declared_language: DocumentLanguage | None = None,
) -> DocumentLanguage | None:
    """Detect language from Thai and Latin code points.

    Thai and Latin script present -> `mixed`; Thai only -> `th`; Latin only ->
    `en`; neither -> `declared_language` (or `None` when omitted).
    """

    has_thai = bool(_THAI_CHAR.search(text))
    has_latin = bool(_LATIN_CHAR.search(text))
    if has_thai and has_latin:
        return DocumentLanguage.MIXED
    if has_thai:
        return DocumentLanguage.THAI
    if has_latin:
        return DocumentLanguage.ENGLISH
    return declared_language
