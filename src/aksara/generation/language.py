"""Deterministic question language detection for Thai, English, and mixed text."""

from aksara.domain.enums import DocumentLanguage

_THAI_START = 0x0E00
_THAI_END = 0x0E7F


def _is_thai(character: str) -> bool:
    return _THAI_START <= ord(character) <= _THAI_END


def _is_latin(character: str) -> bool:
    return (
        "A" <= character <= "Z"
        or "a" <= character <= "z"
        or "\u00c0" <= character <= "\u024f"
        or "\u1e00" <= character <= "\u1eff"
    )


def detect_question_language(question: str) -> DocumentLanguage:
    """Return the question language from Thai code points and Latin letters.

    Thai only -> ``th``; Latin only or neither -> ``en``; both -> ``mixed``.
    """
    has_thai = any(_is_thai(character) for character in question)
    has_latin = any(_is_latin(character) for character in question)
    if has_thai and has_latin:
        return DocumentLanguage.MIXED
    if has_thai:
        return DocumentLanguage.THAI
    return DocumentLanguage.ENGLISH
