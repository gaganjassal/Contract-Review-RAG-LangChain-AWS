"""Embedding providers behind LangChain's `Embeddings` interface.

- openai : OpenAI `text-embedding-3-small` - real semantic embeddings (needs OPENAI_API_KEY).
- hashing: offline "bag of words" embeddings. Each word is hashed into one of `dim` buckets and
           the vector is L2-normalised, so cosine similarity ~= word overlap. No semantics, but
           deterministic, free and keyless - good for unit tests and a no-key demo.
Phase 4 adds Bedrock Titan as a third provider behind the same interface.
"""

from __future__ import annotations

import hashlib
import math

from langchain_core.embeddings import Embeddings

from app.core.config import Settings
from app.core.text import tokenize


class HashingEmbeddings(Embeddings):
    def __init__(self, dim: int = 1536) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in tokenize(text):
            h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def build_embeddings(settings: Settings) -> Embeddings:
    if settings.embeddings_provider == "hashing":
        return HashingEmbeddings(settings.embedding_dim)
    from langchain_openai import OpenAIEmbeddings

    kwargs = {}
    if settings.openai_api_key:
        kwargs["api_key"] = settings.openai_api_key
    return OpenAIEmbeddings(
        model=settings.openai_embedding_model, dimensions=settings.embedding_dim, **kwargs
    )
