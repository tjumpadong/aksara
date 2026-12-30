"""Thai-aware query normalization and lexical field derivation."""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

import pythainlp
from pythainlp.tokenize import word_tokenize

NORMALIZATION_VERSION = "nfc-collapse-v1"

_THAI_SPAN = re.compile(r"[\u0e00-\u0e7f]+")
_NON_THAI_TOKEN = re.compile(r"[^\W_]+(?:[._/-][^\W_]+)*", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


def normalize_display_text(text: str) -> str:
    """Normalize Unicode to NFC, trim, and collapse whitespace runs to one space."""
    normalized = unicodedata.normalize("NFC", text)
    return _WHITESPACE.sub(" ", normalized).strip()


@dataclass(frozen=True)
class LexicalAnalysis:
    """Normalized representation used by lexical indexing and search."""

    normalized_text: str
    tokens: tuple[str, ...]
    lexical_text: str
    tokenizer_config_version: str


class ThaiLexicalProcessor:
    """Apply the pinned Thai segmentation and lexical normalization policy.

    The same transformation is applied to indexed chunk text and queries so
    lexical matching uses one tokenization configuration.
    """

    def __init__(self, *, engine: str = "newmm") -> None:
        resolved_engine = engine.strip()
        if not resolved_engine:
            raise ValueError("Thai tokenizer engine must not be empty")
        self._engine = resolved_engine
        self._tokenizer_config_version = _tokenizer_config_version(resolved_engine)

    @property
    def engine(self) -> str:
        """Configured PyThaiNLP segmentation engine."""
        return self._engine

    @property
    def tokenizer_config_version(self) -> str:
        """Pinned tokenizer/normalization identity stored with the index."""
        return self._tokenizer_config_version

    def analyze(self, text: str) -> LexicalAnalysis:
        """Return normalized text, tokens, and a BM25 lexical field."""
        normalized = normalize_display_text(text)
        tokens = tuple(self._tokenize(normalized))
        return LexicalAnalysis(
            normalized_text=normalized,
            tokens=tokens,
            lexical_text=" ".join(tokens),
            tokenizer_config_version=self._tokenizer_config_version,
        )

    def lexical_text(self, text: str) -> str:
        """Derive the segmented, case-normalized lexical field."""
        return self.analyze(text).lexical_text

    def _tokenize(self, text: str) -> list[str]:
        tokens: list[str] = []
        position = 0
        for match in _THAI_SPAN.finditer(text):
            if match.start() > position:
                tokens.extend(_tokenize_non_thai(text[position : match.start()]))
            tokens.extend(_tokenize_thai_span(match.group(0), self._engine))
            position = match.end()
        if position < len(text):
            tokens.extend(_tokenize_non_thai(text[position:]))
        return [token for token in tokens if token]


def _tokenize_non_thai(segment: str) -> list[str]:
    lowered = segment.lower()
    return [match.group(0) for match in _NON_THAI_TOKEN.finditer(lowered)]


@lru_cache(maxsize=2048)
def _tokenize_thai_span(span: str, engine: str) -> tuple[str, ...]:
    raw_tokens = word_tokenize(span, engine=engine, keep_whitespace=False)
    tokens: list[str] = []
    for raw in raw_tokens:
        token = unicodedata.normalize("NFC", str(raw)).strip().lower()
        if token and _THAI_SPAN.search(token) is not None:
            tokens.append(token)
    return tuple(tokens)


def _tokenizer_config_version(engine: str) -> str:
    package_version = getattr(pythainlp, "__version__", "unknown")
    return f"{engine}:pythainlp-{package_version}:{NORMALIZATION_VERSION}"
