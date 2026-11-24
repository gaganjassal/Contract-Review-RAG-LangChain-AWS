"""Evaluation runs, stored so the dashboard can chart them over time."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


class EvalStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    @contextmanager
    def _conn(self) -> Iterator[psycopg.Connection]:
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            yield conn

    def init_schema(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS eval_runs (
                    id          SERIAL PRIMARY KEY,
                    kind        TEXT NOT NULL,           -- retrieval | generation | skills | full
                    status      TEXT NOT NULL,           -- running | done | failed
                    release     TEXT,
                    config      JSONB NOT NULL DEFAULT '{}',
                    results     JSONB,
                    error       TEXT,
                    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                    finished_at TIMESTAMPTZ
                )
                """
            )

    def start(self, kind: str, release: str, config: dict) -> int:
        with self._conn() as conn:
            return conn.execute(
                "INSERT INTO eval_runs (kind, status, release, config) "
                "VALUES (%s, 'running', %s, %s) RETURNING id",
                (kind, release, Jsonb(config)),
            ).fetchone()["id"]

    def finish(self, run_id: int, results: dict) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE eval_runs SET status = 'done', results = %s, finished_at = now() "
                "WHERE id = %s",
                (Jsonb(results), run_id),
            )

    def fail(self, run_id: int, error: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE eval_runs SET status = 'failed', error = %s, finished_at = now() "
                "WHERE id = %s",
                (error[:4000], run_id),
            )

    def get(self, run_id: int) -> dict | None:
        with self._conn() as conn:
            return conn.execute("SELECT * FROM eval_runs WHERE id = %s", (run_id,)).fetchone()

    def list(self, limit: int = 50) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                "SELECT id, kind, status, release, config, started_at, finished_at, error, "
                "results -> 'summary' AS summary FROM eval_runs ORDER BY id DESC LIMIT %s",
                (limit,),
            ).fetchall()
