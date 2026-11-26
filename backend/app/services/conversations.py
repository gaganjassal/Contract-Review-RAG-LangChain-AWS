"""Conversation and matter-memory storage (PostgreSQL).

Tables
  chat_sessions  one row per chat, tied to a legal *matter* (e.g. "northwind-renewal")
  chat_messages  the raw API message history, append-only, exactly as sent/received - including
                 thinking, tool_use/tool_result and compaction blocks, which must round-trip
                 unchanged for server-side context management and prompt caching to work
  chat_turns     one readable row per question/answer, for the UI and the rewrite step
  memory_files   the Memory Tool's "filesystem", one directory per matter (survives sessions)
  matter_members who may open a matter's chats and memory (AUTH_MODE=cognito); the first person
                 to open a new matter becomes its owner and adds colleagues by email
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


class SessionNotFound(LookupError):
    pass


class ConversationStore:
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
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    session_id TEXT PRIMARY KEY,
                    matter_id  TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                );
                CREATE TABLE IF NOT EXISTS chat_messages (
                    session_id TEXT NOT NULL REFERENCES chat_sessions ON DELETE CASCADE,
                    seq        INT  NOT NULL,
                    message    JSONB NOT NULL,
                    PRIMARY KEY (session_id, seq)
                );
                CREATE TABLE IF NOT EXISTS chat_turns (
                    session_id          TEXT NOT NULL REFERENCES chat_sessions ON DELETE CASCADE,
                    turn                INT  NOT NULL,
                    question            TEXT NOT NULL,
                    standalone_question TEXT NOT NULL,
                    answer              TEXT NOT NULL,
                    refused             BOOLEAN NOT NULL,
                    skill               TEXT,
                    citations           JSONB NOT NULL DEFAULT '[]',
                    verification        JSONB,
                    usage               JSONB,
                    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (session_id, turn)
                );
                CREATE TABLE IF NOT EXISTS memory_files (
                    matter_id  TEXT NOT NULL,
                    path       TEXT NOT NULL,
                    content    TEXT NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (matter_id, path)
                );
                CREATE TABLE IF NOT EXISTS matter_members (
                    matter_id TEXT NOT NULL,
                    email     TEXT NOT NULL,           -- lower-cased
                    role      TEXT NOT NULL,           -- owner | member
                    added_by  TEXT,
                    added_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (matter_id, email)
                );
                CREATE INDEX IF NOT EXISTS matter_members_email_idx ON matter_members (email);
                """
            )

    # ------------------------------------------------------------------ matter membership
    def claim_or_check(self, matter_id: str, email: str) -> bool:
        """True if `email` may use the matter. A matter nobody belongs to yet is claimed: the
        caller becomes its owner. One transaction, so two people can't both claim it."""
        with self._conn() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (matter_id,))
            rows = conn.execute(
                "SELECT email FROM matter_members WHERE matter_id = %s", (matter_id,)
            ).fetchall()
            if not rows:
                conn.execute(
                    "INSERT INTO matter_members (matter_id, email, role, added_by) "
                    "VALUES (%s, %s, 'owner', %s)",
                    (matter_id, email, email),
                )
                return True
            return any(r["email"] == email for r in rows)

    def member_role(self, matter_id: str, email: str) -> str | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT role FROM matter_members WHERE matter_id = %s AND email = %s",
                (matter_id, email),
            ).fetchone()
        return row["role"] if row else None

    def members(self, matter_id: str) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                "SELECT email, role, added_by, added_at FROM matter_members "
                "WHERE matter_id = %s ORDER BY role DESC, email",
                (matter_id,),
            ).fetchall()

    def add_member(self, matter_id: str, email: str, added_by: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO matter_members (matter_id, email, role, added_by) "
                "VALUES (%s, %s, 'member', %s) ON CONFLICT (matter_id, email) DO NOTHING",
                (matter_id, email, added_by),
            )

    def remove_member(self, matter_id: str, email: str) -> int:
        """Owners can't be removed (a matter always keeps one)."""
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM matter_members WHERE matter_id = %s AND email = %s "
                "AND role <> 'owner'",
                (matter_id, email),
            )
        return cur.rowcount

    def matters_for(self, email: str) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                "SELECT matter_id, role, added_at FROM matter_members WHERE email = %s "
                "ORDER BY matter_id",
                (email,),
            ).fetchall()

    # ------------------------------------------------------------------ sessions
    def create_session(self, matter_id: str) -> str:
        sid = uuid.uuid4().hex
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO chat_sessions (session_id, matter_id) VALUES (%s, %s)",
                (sid, matter_id),
            )
        return sid

    def get_session(self, session_id: str) -> dict:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM chat_sessions WHERE session_id = %s", (session_id,)
            ).fetchone()
        if row is None:
            raise SessionNotFound(session_id)
        return row

    def messages(self, session_id: str) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT message FROM chat_messages WHERE session_id = %s ORDER BY seq",
                (session_id,),
            ).fetchall()
        return [r["message"] for r in rows]

    def turns(self, session_id: str) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                "SELECT turn, question, standalone_question, answer, refused, skill, citations, "
                "verification, usage, created_at FROM chat_turns WHERE session_id = %s "
                "ORDER BY turn",
                (session_id,),
            ).fetchall()

    def append_turn(self, session_id: str, new_messages: list[dict], turn: dict) -> int:
        """Append raw messages and the readable turn in one transaction. Never edits history."""
        with self._conn() as conn, conn.transaction():
            seq = conn.execute(
                "SELECT coalesce(max(seq), -1) + 1 AS n FROM chat_messages WHERE session_id = %s",
                (session_id,),
            ).fetchone()["n"]
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chat_messages (session_id, seq, message) VALUES (%s, %s, %s)",
                    [(session_id, seq + i, Jsonb(m)) for i, m in enumerate(new_messages)],
                )
            n = conn.execute(
                "SELECT coalesce(max(turn), 0) + 1 AS n FROM chat_turns WHERE session_id = %s",
                (session_id,),
            ).fetchone()["n"]
            conn.execute(
                "INSERT INTO chat_turns (session_id, turn, question, standalone_question, "
                "answer, refused, skill, citations, verification, usage) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    session_id,
                    n,
                    turn["question"],
                    turn["standalone_question"],
                    turn["answer"],
                    turn["refused"],
                    turn.get("skill"),
                    Jsonb(turn.get("citations", [])),
                    Jsonb(turn.get("verification")),
                    Jsonb(turn.get("usage")),
                ),
            )
        return n

    # ------------------------------------------------------------------ memory files
    def memory_list(self, matter_id: str, prefix: str = "/memories") -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                "SELECT path, length(content) AS size, updated_at FROM memory_files "
                "WHERE matter_id = %s AND (path = %s OR path LIKE %s) ORDER BY path",
                (matter_id, prefix, prefix.rstrip("/") + "/%"),
            ).fetchall()

    def memory_get(self, matter_id: str, path: str) -> str | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT content FROM memory_files WHERE matter_id = %s AND path = %s",
                (matter_id, path),
            ).fetchone()
        return row["content"] if row else None

    def memory_put(self, matter_id: str, path: str, content: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO memory_files (matter_id, path, content) VALUES (%s, %s, %s) "
                "ON CONFLICT (matter_id, path) DO UPDATE SET content = EXCLUDED.content, "
                "updated_at = now()",
                (matter_id, path, content),
            )

    def memory_delete(self, matter_id: str, path: str) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM memory_files WHERE matter_id = %s AND (path = %s OR path LIKE %s)",
                (matter_id, path, path.rstrip("/") + "/%"),
            )
        return cur.rowcount

    def memory_rename(self, matter_id: str, old: str, new: str) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE memory_files SET path = %s || substr(path, length(%s) + 1), "
                "updated_at = now() WHERE matter_id = %s AND (path = %s OR path LIKE %s)",
                (new, old, matter_id, old, old.rstrip("/") + "/%"),
            )
        return cur.rowcount
