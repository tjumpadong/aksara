"""Pinned token counting for chunk budgets and token_count metadata."""

from dataclasses import dataclass, field

import tiktoken


@dataclass
class TokenCounter:
    """Count tokens with a pinned tiktoken encoding (`cl100k_base` by default)."""

    encoding_name: str = "cl100k_base"
    _encoding: tiktoken.Encoding | None = field(default=None, init=False, repr=False)

    def _get_encoding(self) -> tiktoken.Encoding:
        if self._encoding is None:
            self._encoding = tiktoken.get_encoding(self.encoding_name)
        return self._encoding

    def encode(self, text: str) -> list[int]:
        """Return token ids for `text`; special-token text is treated literally."""

        if not text:
            return []
        return self._get_encoding().encode(text, disallowed_special=())

    def count(self, text: str) -> int:
        """Return the non-negative token count for `text`."""

        return len(self.encode(text))
