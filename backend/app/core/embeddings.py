"""Embedding providers behind LangChain's `Embeddings` interface.

- openai : OpenAI `text-embedding-3-small` - real semantic embeddings (needs OPENAI_API_KEY).
- hashing: offline "bag of words" embeddings. Each word is hashed into one of `dim` buckets and
           the vector is L2-normalised, so cosine similarity ~= word overlap. No semantics, but
           deterministic, free and keyless - good for unit tests and a no-key demo.
- bedrock: Amazon Titan Text Embeddings v2 - semantic embeddings that stay inside AWS.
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


class BedrockTitanEmbeddings(Embeddings):
    """Amazon Titan Text Embeddings v2 through Bedrock.

    In AWS the call goes through a private VPC endpoint, so contract text (including names - the
    PII redactor covers LLM calls, not embeddings) never leaves the AWS account's network.
    Titan v2 embeds one text per request; documents are embedded a few at a time in parallel.
    """

    TITAN_DIMS = (256, 512, 1024)

    def __init__(self, settings: Settings, client=None, workers: int = 8) -> None:
        if settings.embedding_dim not in self.TITAN_DIMS:
            raise ValueError(
                f"Titan v2 supports dimensions {self.TITAN_DIMS}, got EMBEDDING_DIM="
                f"{settings.embedding_dim}"
            )
        if client is None:
            import boto3

            client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self.client = client
        self.model = settings.bedrock_embedding_model
        self.dim = settings.embedding_dim
        self.workers = workers

    def _embed(self, text: str) -> list[float]:
        import json

        body = json.dumps({"inputText": text, "dimensions": self.dim, "normalize": True})
        response = self.client.invoke_model(
            modelId=self.model, body=body, contentType="application/json", accept="application/json"
        )
        return json.loads(response["body"].read())["embedding"]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            return list(pool.map(self._embed, texts))

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def build_embeddings(settings: Settings) -> Embeddings:
    if settings.embeddings_provider == "hashing":
        return HashingEmbeddings(settings.embedding_dim)
    if settings.embeddings_provider == "bedrock":
        return BedrockTitanEmbeddings(settings)
    from langchain_openai import OpenAIEmbeddings

    kwargs = {}
    if settings.openai_api_key:
        kwargs["api_key"] = settings.openai_api_key
    return OpenAIEmbeddings(
        model=settings.openai_embedding_model, dimensions=settings.embedding_dim, **kwargs
    )
