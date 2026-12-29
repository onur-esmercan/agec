"""Semantic context state for AGEC (patent claims 1(i), 1(d), 5).

Each execution context can carry a ``context_vector`` (768-4096 dimensions).
Before execution, the vector is compared with the vectors of earlier approved
executions for the same intent and approved path, using cosine similarity.
A similarity at or above the threshold (default 0.92) means the context is
semantically equivalent to a context that was already approved.

No network or model is required: :class:`HashingEncoder` turns text into a
deterministic vector locally. Any other encoder (for example a local
sentence-transformers model) can be plugged in through :class:`ContextEncoder`.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from operator import mul
from typing import Protocol

MIN_DIM = 768
MAX_DIM = 4096
DEFAULT_THRESHOLD = 0.92
DEFAULT_DRIFT_FLOOR = 0.75


class ContextEncoder(Protocol):
    """Turns context text into a fixed-size vector."""

    dim: int

    def encode(self, text: str) -> list[float]: ...


def check_dim(vector: Sequence[float]) -> None:
    """Raise ``ValueError`` unless the vector has 768-4096 dimensions."""
    if not MIN_DIM <= len(vector) <= MAX_DIM:
        raise ValueError(f"context_vector must have {MIN_DIM}-{MAX_DIM} dimensions, got {len(vector)}")


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity of two equal-length vectors (0.0 if either is zero)."""
    if len(a) != len(b):
        raise ValueError("vectors must have the same dimension")
    dot = sum(map(mul, a, b))
    na = math.sqrt(sum(map(mul, a, a)))
    nb = math.sqrt(sum(map(mul, b, b)))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


_TOKEN = re.compile(r"[\w.:/-]+", re.UNICODE)


class HashingEncoder:
    """Deterministic, dependency-free text encoder (feature hashing).

    Tokens and token pairs are hashed with SHA-256 into ``dim`` signed buckets
    and the result is L2-normalised. Same text always gives the same vector.
    It measures lexical overlap, not meaning; use a sentence-embedding model
    when paraphrases must count as equivalent.
    """

    def __init__(self, dim: int = MIN_DIM) -> None:
        if not MIN_DIM <= dim <= MAX_DIM:
            raise ValueError(f"dim must be {MIN_DIM}-{MAX_DIM}")
        self.dim = dim

    def encode(self, text: str) -> list[float]:
        tokens = _TOKEN.findall(text.lower())
        features = tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:])]
        vec = [0.0] * self.dim
        for feature in features:
            digest = hashlib.sha256(feature.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            vec[index] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm else vec


class SemanticStateStore:
    """Semantic State Store (patent element 50).

    Keeps the context vectors of approved executions, keyed by
    ``(intent_type, approved_path_id)``.
    """

    def __init__(self, *, max_per_key: int = 200) -> None:
        self._items: dict[tuple[str, str], list[list[float]]] = {}
        self.max_per_key = max_per_key

    def add(self, intent_type: str, path_id: str | None, vector: Sequence[float]) -> None:
        check_dim(vector)
        items = self._items.setdefault((intent_type, path_id or ""), [])
        items.append(_unit(vector))   # stored normalised: similarity is a plain dot product
        if len(items) > self.max_per_key:
            del items[0]

    def count(self, intent_type: str, path_id: str | None) -> int:
        return len(self._items.get((intent_type, path_id or ""), []))

    def best_similarity(self, intent_type: str, path_id: str | None, vector: Sequence[float]) -> float | None:
        """Highest cosine similarity to a stored vector, or ``None`` if nothing is stored."""
        items = self._items.get((intent_type, path_id or ""))
        if not items:
            return None
        q = _unit(vector)
        if len(q) != len(items[0]):
            raise ValueError("vectors must have the same dimension")
        return max(sum(map(mul, q, item)) for item in items)


def _unit(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(map(mul, vector, vector)))
    return [v / norm for v in vector] if norm else list(vector)


def evaluate_semantic(
    store: SemanticStateStore | None,
    intent_type: str,
    path_id: str | None,
    vector: Sequence[float] | None,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    drift_floor: float = DEFAULT_DRIFT_FLOOR,
    require_reference: bool = False,
) -> tuple[str, float | None, str]:
    """Return ``(status, similarity, reason)`` for the semantic state stage."""
    if vector is None or store is None:
        return "proceed", None, "Semantic state not evaluated."
    try:
        check_dim(vector)
    except ValueError as exc:
        return "halt", 0.0, str(exc)
    similarity = store.best_similarity(intent_type, path_id, vector)
    if similarity is None:
        if require_reference:
            return "review", None, "No approved reference context for this intent and path."
        return "proceed", None, "No reference context yet; semantic state accepted as first reference."
    if similarity >= threshold:
        return "proceed", similarity, "Semantic state matches an approved context."
    if similarity >= drift_floor:
        return "review", similarity, f"Semantic context drift: similarity {similarity:.3f} below threshold {threshold}."
    return "suspend", similarity, f"Semantic context mismatch: similarity {similarity:.3f}."
