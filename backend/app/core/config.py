"""Typed settings loaded from environment variables / .env (see .env.example)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql://contractreview:contractreview@localhost:5432/contractreview"

    llm_provider: Literal["anthropic", "fake"] = "anthropic"
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    anthropic_max_tokens: int = 16000

    embeddings_provider: Literal["openai", "hashing"] = "openai"
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536

    retrieval_k: int = 5
    min_relevance: float = 0.25
    chunk_size: int = 900
    chunk_overlap: int = 120


@lru_cache
def get_settings() -> Settings:
    return Settings()
