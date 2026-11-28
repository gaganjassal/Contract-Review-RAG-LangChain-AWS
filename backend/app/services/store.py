"""Versioned clause store on PostgreSQL + pgvector (versioned CRUD with persistence).

Why a small custom store instead of `langchain_postgres.PGVector`? Legal answers need *history*:
an amendment must replace only the clauses it changes, while the old wording stays queryable for
audit. That needs columns PGVector does not have (`is_current`, `superseded_in`) and a version
table. The store is still exposed to LangChain as a normal retriever (see `retriever.py`).

Tables
  contracts          one row per contract, with its current version
  contract_versions  v1 = original, v2+ = each amendment, with the clause keys it changed
  chunks             every chunk ever ingested; only `is_current` rows are searched
  store_meta         `corpus_version`, bumped on every write so in-memory indexes (BM25) know
                     when to rebuild
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.services.chunking import Chunk


class ContractNotFound(LookupError):
    pass


class EmbeddingDimMismatch(RuntimeError):
    pass


@dataclass
class SearchHit:
    chunk: Chunk
    score: float  # cosine similarity, 1.0 = identical


class ClauseStore:
    def __init__(self, database_url: str, embedding_dim: int, files=None) -> None:
        """files: a FileStore (e.g. S3) for the original uploads; None keeps them in Postgres."""
        self.database_url = database_url
        self.dim = embedding_dim
        self.files = files

    @contextmanager
    def _conn(self) -> Iterator[psycopg.Connection]:
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            register_vector(conn)
            yield conn

    # ------------------------------------------------------------------ schema
    def init_schema(self) -> None:
        with psycopg.connect(self.database_url) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.commit()
        with self._conn() as conn:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS contracts (
                    contract_id     TEXT PRIMARY KEY,
                    title           TEXT NOT NULL,
                    vendor          TEXT NOT NULL,
                    doc_type        TEXT NOT NULL,
                    effective_date  TEXT,
                    current_version INT  NOT NULL,
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
                );
                CREATE TABLE IF NOT EXISTS contract_versions (
                    contract_id     TEXT NOT NULL REFERENCES contracts ON DELETE CASCADE,
                    version         INT  NOT NULL,
                    kind            TEXT NOT NULL,           -- original | amendment
                    source          TEXT NOT NULL,           -- uploaded file name
                    amendment_id    TEXT,
                    changed_clauses TEXT[] NOT NULL DEFAULT '{{}}',
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (contract_id, version)
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id             TEXT PRIMARY KEY,         -- {{contract}}::v{{n}}::c{{i}}
                    contract_id    TEXT NOT NULL REFERENCES contracts ON DELETE CASCADE,
                    version        INT  NOT NULL,
                    chunk_index    INT  NOT NULL,
                    clause_key     TEXT NOT NULL,
                    clause_heading TEXT NOT NULL,
                    content        TEXT NOT NULL,
                    metadata       JSONB NOT NULL,
                    embedding      vector({self.dim}) NOT NULL,
                    is_current     BOOLEAN NOT NULL DEFAULT true,
                    superseded_in  INT
                );
                CREATE INDEX IF NOT EXISTS chunks_current_idx
                    ON chunks (contract_id) WHERE is_current;
                CREATE TABLE IF NOT EXISTS document_files (
                    contract_id  TEXT NOT NULL REFERENCES contracts ON DELETE CASCADE,
                    version      INT  NOT NULL,
                    filename     TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    data         BYTEA NOT NULL,             -- unused with FILE_STORE=s3
                    PRIMARY KEY (contract_id, version)
                );
                CREATE TABLE IF NOT EXISTS store_meta (
                    key   TEXT PRIMARY KEY,
                    value BIGINT NOT NULL
                );
                INSERT INTO store_meta (key, value) VALUES ('corpus_version', 0)
                    ON CONFLICT (key) DO NOTHING;
                """
            )
            row = conn.execute(
                "SELECT format_type(atttypid, atttypmod) AS t FROM pg_attribute "
                "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
            ).fetchone()
            if row and row["t"] != f"vector({self.dim})":
                raise EmbeddingDimMismatch(
                    f"chunks.embedding is {row['t']} but EMBEDDING_DIM={self.dim}. "
                    "Use a fresh database or re-create the tables after changing embeddings."
                )
            conn.commit()

    def ping(self) -> bool:
        with self._conn() as conn:
            conn.execute("SELECT 1")
        return True

    # ------------------------------------------------------------------ writes
    @staticmethod
    def _bump_corpus_version(conn: psycopg.Connection) -> None:
        conn.execute("UPDATE store_meta SET value = value + 1 WHERE key = 'corpus_version'")

    def _insert_chunks(
        self, conn: psycopg.Connection, chunks: list[Chunk], vectors: list[list[float]]
    ) -> None:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO chunks (id, contract_id, version, chunk_index, clause_key,
                                    clause_heading, content, metadata, embedding)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    content = EXCLUDED.content, metadata = EXCLUDED.metadata,
                    embedding = EXCLUDED.embedding, clause_key = EXCLUDED.clause_key,
                    clause_heading = EXCLUDED.clause_heading,
                    is_current = true, superseded_in = NULL
                """,
                [
                    (
                        c.id,
                        c.contract_id,
                        c.version,
                        c.index,
                        c.clause_key,
                        c.clause_heading,
                        c.content,
                        Jsonb(c.metadata),
                        v,
                    )
                    for c, v in zip(chunks, vectors, strict=True)
                ],
            )

    def upsert_original(
        self,
        *,
        contract_id: str,
        title: str,
        vendor: str,
        doc_type: str,
        effective_date: str | None,
        source: str,
        chunks: list[Chunk],
        vectors: list[list[float]],
    ) -> None:
        """Ingest version 1. Re-ingesting the same contract replaces it (and drops amendments)."""
        with self._conn() as conn, conn.transaction():
            conn.execute("DELETE FROM contracts WHERE contract_id = %s", (contract_id,))
            conn.execute(
                "INSERT INTO contracts (contract_id, title, vendor, doc_type, effective_date, "
                "current_version) VALUES (%s, %s, %s, %s, %s, 1)",
                (contract_id, title, vendor, doc_type, effective_date),
            )
            conn.execute(
                "INSERT INTO contract_versions (contract_id, version, kind, source) "
                "VALUES (%s, 1, 'original', %s)",
                (contract_id, source),
            )
            self._insert_chunks(conn, chunks, vectors)
            self._bump_corpus_version(conn)

    def apply_amendment(
        self,
        *,
        contract_id: str,
        version: int,
        amendment_id: str | None,
        source: str,
        superseded_ids: list[str],
        changed_clauses: list[str],
        chunks: list[Chunk],
        vectors: list[list[float]],
    ) -> None:
        with self._conn() as conn, conn.transaction():
            conn.execute(
                "UPDATE chunks SET is_current = false, superseded_in = %s "
                "WHERE id = ANY(%s) AND is_current",
                (version, superseded_ids),
            )
            self._insert_chunks(conn, chunks, vectors)
            conn.execute(
                "INSERT INTO contract_versions (contract_id, version, kind, source, amendment_id, "
                "changed_clauses) VALUES (%s, %s, 'amendment', %s, %s, %s)",
                (contract_id, version, source, amendment_id, changed_clauses),
            )
            conn.execute(
                "UPDATE contracts SET current_version = %s, updated_at = now() "
                "WHERE contract_id = %s",
                (version, contract_id),
            )
            self._bump_corpus_version(conn)

    def save_file(
        self, contract_id: str, version: int, filename: str, content_type: str, data: bytes
    ) -> None:
        """Keep the original upload of each version, so the UI can show the real document."""
        if self.files is not None:
            self.files.put(contract_id, version, filename, content_type, data)
            return
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO document_files (contract_id, version, filename, content_type, data) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (contract_id, version) DO UPDATE SET "
                "filename = EXCLUDED.filename, content_type = EXCLUDED.content_type, "
                "data = EXCLUDED.data",
                (contract_id, version, filename, content_type, data),
            )

    def get_file(self, contract_id: str, version: int) -> dict | None:
        if self.files is not None:
            return self.files.get(contract_id, version)
        with self._conn() as conn:
            return conn.execute(
                "SELECT filename, content_type, data FROM document_files "
                "WHERE contract_id = %s AND version = %s",
                (contract_id, version),
            ).fetchone()

    def clause_history(self, contract_id: str) -> list[dict]:
        """Every clause in document order, with the text of each version it has had."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, version, chunk_index, clause_key, clause_heading, content, is_current "
                "FROM chunks WHERE contract_id = %s ORDER BY version, chunk_index",
                (contract_id,),
            ).fetchall()
        clauses: dict[str, dict] = {}
        for r in rows:
            c = clauses.setdefault(
                r["clause_key"],
                {
                    "clause_key": r["clause_key"],
                    "clause_heading": r["clause_heading"],
                    "order": r["chunk_index"],
                    "versions": {},
                },
            )
            v = c["versions"].setdefault(
                r["version"],
                {
                    "version": r["version"],
                    "pieces": [],
                    "chunk_ids": [],
                    "is_current": r["is_current"],
                },
            )
            v["pieces"].append(r["content"])
            v["chunk_ids"].append(r["id"])
            if r["version"] == 1:
                c["order"] = min(c["order"], r["chunk_index"])
        from app.services.retrieval import _merge_overlapping

        out = []
        for c in sorted(clauses.values(), key=lambda c: c["order"]):
            versions = []
            for v in sorted(c["versions"].values(), key=lambda v: v["version"]):
                versions.append(
                    {
                        "version": v["version"],
                        "is_current": v["is_current"],
                        "chunk_ids": v["chunk_ids"],
                        "text": _merge_overlapping(v["pieces"]),
                    }
                )
            current = next((v for v in versions if v["is_current"]), versions[-1])
            out.append(
                {
                    "clause_key": c["clause_key"],
                    "clause_heading": c["clause_heading"],
                    "current_version": current["version"],
                    "text": current["text"],
                    "chunk_ids": current["chunk_ids"],
                    "versions": versions,
                }
            )
        return out

    def delete_contract(self, contract_id: str) -> int:
        with self._conn() as conn, conn.transaction():
            n = conn.execute(
                "SELECT count(*) AS n FROM chunks WHERE contract_id = %s", (contract_id,)
            ).fetchone()["n"]
            cur = conn.execute("DELETE FROM contracts WHERE contract_id = %s", (contract_id,))
            if cur.rowcount == 0:
                raise ContractNotFound(contract_id)
            self._bump_corpus_version(conn)
        if self.files is not None:
            self.files.delete_contract(contract_id)
        return n

    # ------------------------------------------------------------------ reads
    def get_contract(self, contract_id: str) -> dict | None:
        with self._conn() as conn:
            return conn.execute(
                "SELECT * FROM contracts WHERE contract_id = %s", (contract_id,)
            ).fetchone()

    def list_contracts(self) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                """
                SELECT c.contract_id, c.title, c.vendor, c.doc_type, c.effective_date,
                       c.current_version,
                       (SELECT count(*) FROM chunks k
                         WHERE k.contract_id = c.contract_id AND k.is_current) AS current_chunks
                FROM contracts c ORDER BY c.contract_id
                """
            ).fetchall()

    def list_versions(self, contract_id: str) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                "SELECT version, kind, source, amendment_id, changed_clauses, created_at "
                "FROM contract_versions WHERE contract_id = %s ORDER BY version",
                (contract_id,),
            ).fetchall()

    def current_chunks(self, contract_id: str) -> list[Chunk]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM chunks WHERE contract_id = %s AND is_current "
                "ORDER BY version, chunk_index",
                (contract_id,),
            ).fetchall()
        return [_row_to_chunk(r) for r in rows]

    def all_chunks(self, contract_id: str) -> list[dict]:
        """Every chunk ever stored for a contract, with its current/superseded status."""
        with self._conn() as conn:
            return conn.execute(
                "SELECT id, version, clause_heading, is_current, superseded_in FROM chunks "
                "WHERE contract_id = %s ORDER BY version, chunk_index",
                (contract_id,),
            ).fetchall()

    def corpus_version(self) -> int:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT value FROM store_meta WHERE key = 'corpus_version'"
            ).fetchone()
        return int(row["value"]) if row else 0

    def current_corpus(
        self,
        *,
        contract_id: str | None = None,
        vendor: str | None = None,
        doc_type: str | None = None,
    ) -> list[Chunk]:
        """Every current chunk matching the filters (no embeddings) - the BM25 corpus."""
        where, params = _filters(contract_id, vendor, doc_type)
        sql = f"""
            SELECT k.id, k.contract_id, k.version, k.chunk_index, k.clause_key,
                   k.clause_heading, k.content, k.metadata
            FROM chunks k JOIN contracts c USING (contract_id)
            WHERE {" AND ".join(where)}
            ORDER BY k.contract_id, k.version, k.chunk_index
        """
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_row_to_chunk(r) for r in rows]

    def people_in_library(self) -> list[str]:
        """Individuals who are named in the contracts: employees (employment agreements are
        between Corvane and a person) and every signatory on a preamble's signature lines."""
        from app.services.pii import signatories_in

        with self._conn() as conn:
            employees = conn.execute(
                "SELECT vendor FROM contracts WHERE doc_type = 'EMPLOYMENT'"
            ).fetchall()
            preambles = conn.execute(
                "SELECT content FROM chunks WHERE is_current AND clause_heading = 'Preamble'"
            ).fetchall()
        names = {r["vendor"] for r in employees}
        for r in preambles:
            names.update(signatories_in(r["content"]))
        return sorted(names)

    def clause_chunks(self, contract_id: str, clause_key: str) -> list[Chunk]:
        """All current chunks of one clause, in order - the 'parent' of any one of them."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM chunks WHERE contract_id = %s AND clause_key = %s AND is_current "
                "ORDER BY version, chunk_index",
                (contract_id, clause_key),
            ).fetchall()
        return [_row_to_chunk(r) for r in rows]

    def search(
        self,
        vector: list[float],
        k: int,
        *,
        contract_id: str | None = None,
        vendor: str | None = None,
        doc_type: str | None = None,
    ) -> list[SearchHit]:
        where, params = _filters(contract_id, vendor, doc_type)
        sql = f"""
            SELECT k.*, 1 - (k.embedding <=> %s::vector) AS score
            FROM chunks k JOIN contracts c USING (contract_id)
            WHERE {" AND ".join(where)}
            ORDER BY k.embedding <=> %s::vector
            LIMIT %s
        """
        with self._conn() as conn:
            rows = conn.execute(sql, [vector, *params, vector, k]).fetchall()
        return [SearchHit(_row_to_chunk(r), float(r["score"])) for r in rows]


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _filters(
    contract_id: str | None, vendor: str | None, doc_type: str | None
) -> tuple[list[str], list]:
    where, params = ["k.is_current"], []
    if contract_id:
        where.append("k.contract_id = %s")
        params.append(contract_id)
    if vendor and (needle := _squash(vendor)):
        # Match ignoring case, spaces and punctuation, so "Redmaple", "Red Maple" and
        # "red-maple" all find "Red Maple Facilities Corp." (a decomposer said "Redmaple").
        where.append("regexp_replace(lower(c.vendor), '[^a-z0-9]', '', 'g') LIKE %s")
        params.append(f"%{needle}%")
    if doc_type:
        where.append("c.doc_type = %s")
        params.append(doc_type.upper())
    return where, params


def _row_to_chunk(r: dict) -> Chunk:
    return Chunk(
        id=r["id"],
        contract_id=r["contract_id"],
        version=r["version"],
        index=r["chunk_index"],
        clause_key=r["clause_key"],
        clause_heading=r["clause_heading"],
        content=r["content"],
        metadata=r["metadata"],
    )
