"""An in-memory FAISS index of chunks for one session."""

from __future__ import annotations

from dataclasses import dataclass

import faiss
import numpy as np

from .chunker import Chunk


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float  # cosine similarity, higher is closer


class VectorStore:
    def __init__(self, dim: int) -> None:
        # Exact inner-product search. With normalized vectors this is cosine
        # similarity, and a few thousand chunks need no approximate index.
        self._index = faiss.IndexFlatIP(dim)
        self._chunks: list[Chunk] = []

    def __len__(self) -> int:
        return len(self._chunks)

    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        if not chunks:
            return
        self._index.add(np.ascontiguousarray(vectors, dtype=np.float32))
        self._chunks.extend(chunks)

    def search(self, query_vector: np.ndarray, k: int) -> list[SearchHit]:
        if not self._chunks:
            return []
        k = min(k, len(self._chunks))
        scores, ids = self._index.search(
            np.ascontiguousarray(query_vector, dtype=np.float32).reshape(1, -1), k
        )
        return [
            SearchHit(chunk=self._chunks[i], score=float(s))
            for s, i in zip(scores[0], ids[0])
            if i != -1
        ]

    def first_chunk_hits(self, query_vector: np.ndarray) -> list[SearchHit]:
        """The opening chunk of every document, scored against the query."""
        query = np.asarray(query_vector, dtype=np.float32).reshape(-1)
        seen: set[str] = set()
        hits: list[SearchHit] = []
        for i, chunk in enumerate(self._chunks):
            if chunk.doc_id in seen:
                continue
            seen.add(chunk.doc_id)
            score = float(np.dot(self._index.reconstruct(i), query))
            hits.append(SearchHit(chunk=chunk, score=score))
        return hits
