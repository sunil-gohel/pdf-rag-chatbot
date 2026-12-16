"""Text embeddings with fastembed (ONNX Runtime, no torch).

Vectors are L2-normalized, so an inner product between two of them is their
cosine similarity.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

import numpy as np

log = logging.getLogger(__name__)


class Embedder(Protocol):
    dim: int

    def embed_passages(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def normalize(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    if vectors.ndim == 1:
        vectors = vectors[None, :]
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return np.ascontiguousarray(vectors / norms, dtype=np.float32)


class FastEmbedder:
    """Loads the model once (downloading it into cache_dir if needed)."""

    # Small batches keep peak memory low on a 512 MB server.
    batch_size = 16

    def __init__(self, model_name: str, cache_dir: Path) -> None:
        from fastembed import TextEmbedding

        cache_dir.mkdir(parents=True, exist_ok=True)
        log.info("Loading embedding model %s from %s", model_name, cache_dir)
        self._model = TextEmbedding(model_name=model_name, cache_dir=str(cache_dir))
        self.dim = int(self.embed_query("warm up").shape[1])
        log.info("Embedding model ready (dim=%d)", self.dim)

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        vectors = list(self._model.passage_embed(texts, batch_size=self.batch_size))
        return normalize(np.vstack(vectors))

    def embed_query(self, text: str) -> np.ndarray:
        vector = next(iter(self._model.query_embed(text)))
        return normalize(vector)
