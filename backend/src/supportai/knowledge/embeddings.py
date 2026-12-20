"""Text embeddings for the knowledge base.

Production uses fastembed with a small local model (default BAAI/bge-small-en-v1.5, 384
dimensions, normalized vectors, so cosine similarity is a dot product). The model loads once per
process, lazily, and runs in a worker thread so it never blocks the event loop.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
import threading
from typing import Protocol

from supportai.core.config import Settings
from supportai.knowledge.models import EMBEDDING_DIM


class Embedder(Protocol):
    model_name: str

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class FastEmbedder:
    def __init__(self, model_name: str, cache_dir: str) -> None:
        self.model_name = model_name
        self._cache_dir = cache_dir
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(self.model_name, cache_dir=self._cache_dir)
            return self._model

    def _embed(self, texts: list[str], query: bool) -> list[list[float]]:
        model = self._load()
        vectors = model.query_embed(texts) if query else model.embed(texts, batch_size=32)
        out = [v.tolist() for v in vectors]
        if out and len(out[0]) != EMBEDDING_DIM:
            raise RuntimeError(
                f"{self.model_name} returns {len(out[0])} dimensions; the database stores "
                f"{EMBEDDING_DIM}. Choose a {EMBEDDING_DIM}-dimension model."
            )
        return out

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._embed, texts, False)

    async def embed_query(self, text: str) -> list[float]:
        return (await asyncio.to_thread(self._embed, [text], True))[0]


class HashingEmbedder:
    """Deterministic bag-of-words vectors for automated tests only (no model download).

    Words are hashed into buckets, so texts that share words are similar. It is not a semantic
    model and is refused by the settings outside APP_ENV=test.
    """

    model_name = "test-hashing-384"

    @staticmethod
    def _vector(text: str) -> list[float]:
        vec = [0.0] * EMBEDDING_DIM
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            digest = hashlib.blake2b(word.encode(), digest_size=4).digest()
            vec[int.from_bytes(digest, "big") % EMBEDDING_DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


_embedder: Embedder | None = None


def get_embedder(settings: Settings) -> Embedder:
    global _embedder
    if _embedder is None:
        if settings.embedding_backend == "hashing":
            _embedder = HashingEmbedder()
        else:
            _embedder = FastEmbedder(settings.embedding_model, settings.embedding_cache_dir)
    return _embedder


# ---------------------------------------------------------------- re-ranking


class Reranker(Protocol):
    model_name: str

    async def score(self, query: str, documents: list[str]) -> list[float]: ...


class FastReranker:
    """A cross-encoder: reads the question and a passage together and scores how well the
    passage answers it. Slower than comparing embeddings, so it only re-orders the top few
    candidates. Scores are raw logits (higher is better), comparable within one model."""

    def __init__(self, model_name: str, cache_dir: str) -> None:
        self.model_name = model_name
        self._cache_dir = cache_dir
        self._model = None
        self._lock = threading.Lock()

    def _score(self, query: str, documents: list[str]) -> list[float]:
        with self._lock:
            if self._model is None:
                from fastembed.rerank.cross_encoder import TextCrossEncoder

                self._model = TextCrossEncoder(self.model_name, cache_dir=self._cache_dir)
            model = self._model
        return [float(s) for s in model.rerank(query, documents, batch_size=32)]

    async def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        return await asyncio.to_thread(self._score, query, documents)


_reranker: Reranker | None = None


def get_reranker(settings: Settings) -> Reranker | None:
    """The configured re-ranker, or None when re-ranking is off (RERANK_MODEL empty)."""
    global _reranker
    if not settings.rerank_model:
        return None
    if _reranker is None:
        _reranker = FastReranker(settings.rerank_model, settings.embedding_cache_dir)
    return _reranker
