"""Shared fixtures.

Database for `db` tests, in order of preference:
  1. TEST_DATABASE_URL (CI sets this to its pgvector service container)
  2. a throwaway local PostgreSQL + pgvector started with `pgserver` (pip package, no Docker)
Tests TRUNCATE tables, so they never use DATABASE_URL - your dev data is safe.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import psycopg
import pytest

from app.core.config import Settings
from app.core.embeddings import HashingEmbeddings
from app.services.conversations import ConversationStore
from app.services.ingestion import IngestionService
from app.services.store import ClauseStore

DATA = Path(__file__).resolve().parents[2] / "data"
TEST_DIM = 1536


def _can_connect(url: str) -> bool:
    try:
        with psycopg.connect(url, connect_timeout=3):
            return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def database_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        if not _can_connect(url):
            pytest.fail(f"TEST_DATABASE_URL is set but not reachable: {url}")
        yield url
        return
    try:
        import pgserver
    except ImportError:
        pytest.skip("No TEST_DATABASE_URL and pgserver is not installed")
    tmp = tempfile.mkdtemp(prefix="contractreview-pg-")
    server = pgserver.get_server(tmp, cleanup_mode="stop")
    try:
        yield server.get_uri()
    finally:
        server.cleanup()
        shutil.rmtree(tmp, ignore_errors=True)


def make_settings(database_url: str = "postgresql://unused", **kw) -> Settings:
    base = dict(
        database_url=database_url,
        llm_provider="fake",
        embeddings_provider="hashing",
        embedding_dim=TEST_DIM,
        min_relevance=0.25,
        retrieval_k=5,
        reranker="none",  # the cross-encoder model is exercised in live tests only
        multi_query=False,
        pii_redaction=False,  # enabled explicitly in the PII tests (spaCy load is slow)
    )
    base.update(kw)
    return Settings(_env_file=None, **base)


@pytest.fixture
def store(database_url) -> ClauseStore:
    s = ClauseStore(database_url, TEST_DIM)
    s.init_schema()
    ConversationStore(database_url).init_schema()
    with psycopg.connect(database_url) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS pii_tokens (token TEXT PRIMARY KEY, entity TEXT NOT NULL,"
            " value TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now());"
            "TRUNCATE contracts, contract_versions, chunks, chat_sessions, chat_messages, "
            "chat_turns, memory_files, matter_members, pii_tokens CASCADE"
        )
    return s


@pytest.fixture
def conversations(store, database_url) -> ConversationStore:
    return ConversationStore(database_url)


@pytest.fixture
def embeddings() -> HashingEmbeddings:
    return HashingEmbeddings(TEST_DIM)


@pytest.fixture
def ingestion(store, embeddings, database_url) -> IngestionService:
    return IngestionService(store, embeddings, make_settings(database_url))


def data_file(rel: str) -> Path:
    return DATA / rel
