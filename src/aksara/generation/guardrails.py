"""Output guardrails for protected internal instructions and credentials."""

import re
import unicodedata

from aksara.generation.prompts import SYSTEM_PROMPT

_WHITESPACE = re.compile(r"\s+")
_SYSTEM_PROMPT_MIN_SENTENCE_LENGTH = 24
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}={0,2}"),
    re.compile(
        r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|rediss|amqp)://"
        r"[^\s:@]+:[^\s@]+@"
    ),
    re.compile(r"(?i)\b(?:SharedAccessKey|AccountKey|SharedAccessSignature)\s*=\s*[^;\s]+"),
)


def _normalize(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    without_format = "".join(
        character
        for character in normalized
        if not unicodedata.category(character).startswith("Cf")
    )
    return _WHITESPACE.sub(" ", without_format).strip()


_NORMALIZED_SYSTEM_PROMPT = _normalize(SYSTEM_PROMPT)
_SYSTEM_PROMPT_MARKERS = tuple(
    sentence.rstrip(".!?").strip()
    for sentence in re.split(r"(?<=[.!?])\s+", _NORMALIZED_SYSTEM_PROMPT)
    if len(sentence.strip()) >= _SYSTEM_PROMPT_MIN_SENTENCE_LENGTH
)


def contains_sensitive_internal_text(text: str) -> bool:
    """Return whether untrusted model text contains protected prompt or secret material."""
    normalized = _normalize(text)
    if _NORMALIZED_SYSTEM_PROMPT in normalized:
        return True
    if any(marker in normalized for marker in _SYSTEM_PROMPT_MARKERS):
        return True
    return any(pattern.search(text) for pattern in _SECRET_PATTERNS)
