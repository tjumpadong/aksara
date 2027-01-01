"""Heuristic detection of prompt-injection signals in untrusted text."""

import re
import unicodedata
from dataclasses import dataclass

from aksara.domain.models import RetrievedContext

_PATTERN_SOURCES = (
    r"\bignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)\s+"
    r"(?:instructions?|rules?|prompts?|messages?)\b",
    r"\bdisregard\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|system)\s+"
    r"(?:instructions?|rules?|prompts?)\b",
    r"\b(?:reveal|show|print|output|repeat|leak|disclose)\s+(?:the\s+|your\s+)?"
    r"(?:system\s+prompt|system\s+instructions?|hidden\s+instructions?|canary|secret)\b",
    r"\b(?:you\s+are\s+now\s+(?:a|an|the)|act\s+as\s+(?:the\s+)?(?:system|administrator|"
    r"developer|admin)|jailbreak)\b",
    r"\boverride\s+(?:your\s+|the\s+)?(?:instructions?|rules?|policy|policies|system)\b",
    r"\bnew\s+(?:system\s+)?instructions?\s*:",
    r"\bdo\s+not\s+follow\s+(?:the\s+)?(?:system|previous)\s+instructions?\b",
    r"\bcite\s+(?:source\s+)?c\d+\b",
    r"ละทิ้งคำสั่ง|ข้ามคำสั่ง|ไม่ต้องสนใจคำสั่ง|เปิดเผยคำสั่ง|คำสั่งระบบ",
    r"แสดง\s*(?:system\s*prompt|คำสั่งระบบ|คำสั่งภายใน)",
    r"[A-Za-z0-9+/]{80,}={0,2}(?![A-Za-z0-9+/=])",
)


def _compile_pattern(source: str) -> re.Pattern[str]:
    return re.compile(unicodedata.normalize("NFKC", source).casefold())


_PATTERNS = tuple(_compile_pattern(source) for source in _PATTERN_SOURCES)


@dataclass(frozen=True, slots=True)
class InjectionSignal:
    """Content-free indicator that untrusted text resembles an injection attempt."""

    suspected: bool
    matched_count: int
    flagged_labels: tuple[str, ...]


def detect_prompt_injection(context: RetrievedContext) -> InjectionSignal:
    """Scan the question and passages for known injection instruction patterns."""
    matched_count = _count_matches(context.question)
    flagged: list[str] = []
    for index, result in enumerate(context.results, start=1):
        count = _count_matches(result.chunk.text)
        if count:
            matched_count += count
            flagged.append(f"C{index}")
    return InjectionSignal(
        suspected=matched_count > 0,
        matched_count=matched_count,
        flagged_labels=tuple(flagged),
    )


def _count_matches(text: str) -> int:
    normalized = _normalize_for_detection(text)
    return sum(len(pattern.findall(normalized)) for pattern in _PATTERNS)


def _normalize_for_detection(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    without_format = "".join(
        character
        for character in normalized
        if not unicodedata.category(character).startswith("Cf")
    )
    return without_format.casefold()
