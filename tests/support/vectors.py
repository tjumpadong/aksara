"""Deterministic vectors shared by fake embedding adapters and builders."""

import hashlib
import math

MAX_DIMENSION = 64


def deterministic_vector(text: str, *, dimension: int = 8) -> tuple[float, ...]:
    if dimension < 1 or dimension > MAX_DIMENSION:
        raise ValueError(f"dimension must be between 1 and {MAX_DIMENSION}")

    digest = hashlib.blake2b(text.encode("utf-8"), digest_size=dimension).digest()
    raw = [(byte / 127.5) - 1.0 for byte in digest]
    norm = math.sqrt(sum(value * value for value in raw))
    if norm == 0.0:
        raw = [1.0, *([0.0] * (dimension - 1))]
        norm = 1.0
    return tuple(round(value / norm, 6) for value in raw)
