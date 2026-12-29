"""Optional semantic encoders.

``FastEmbedEncoder`` runs a local ONNX sentence-embedding model through the
``fastembed`` package (``pip install agec[embeddings]``). The model is downloaded
once and runs offline afterwards; no API key or network call per request.
Default: BAAI/bge-base-en-v1.5 (768 dimensions).
"""

from __future__ import annotations

from functools import lru_cache

from .semantic import MAX_DIM, MIN_DIM


class FastEmbedEncoder:
    """Local sentence-embedding encoder (768-4096 dims, matching the AGEC context_vector range)."""

    def __init__(self, model_name: str = "BAAI/bge-base-en-v1.5", *, cache_size: int = 4096) -> None:
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ImportError("FastEmbedEncoder needs: pip install 'agec[embeddings]'") from exc
        self.model_name = model_name
        self._model = TextEmbedding(model_name)
        self.dim = len(self._raw("dimension probe"))
        if not MIN_DIM <= self.dim <= MAX_DIM:
            raise ValueError(f"{model_name} has {self.dim} dimensions; AGEC requires {MIN_DIM}-{MAX_DIM}")
        self.encode = lru_cache(maxsize=cache_size)(self._encode)  # type: ignore[method-assign]

    def _raw(self, text: str) -> list[float]:
        return [float(x) for x in next(iter(self._model.embed([text])))]

    def _encode(self, text: str) -> list[float]:
        return self._raw(text)

    def encode_uncached(self, text: str) -> list[float]:
        return self._raw(text)
