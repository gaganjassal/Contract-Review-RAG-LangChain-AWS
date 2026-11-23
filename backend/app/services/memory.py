"""Backend for Claude's Memory Tool (`memory_20250818`), one directory per legal matter.

With the Memory Tool, the *model* decides what to remember: it calls commands like
`create /memories/client.md` or `view /memories`, and our code carries them out. We keep the
files in Postgres (`memory_files`), scoped to the session's matter, so a new chat on the same
matter starts with what earlier chats learned - and a different matter sees nothing.

Commands: view | create | str_replace | insert | delete | rename (paths under /memories only).
"""

from __future__ import annotations

import posixpath

from app.services.conversations import ConversationStore

ROOT = "/memories"
MAX_FILE_CHARS = 20_000


class MemoryError_(ValueError):
    """Returned to the model as a tool error, so it can correct itself."""


def _safe(path: str | None) -> str:
    if not path:
        raise MemoryError_("path is required")
    norm = posixpath.normpath("/" + path.strip().lstrip("/"))
    if ".." in path.split("/") or not (norm == ROOT or norm.startswith(ROOT + "/")):
        raise MemoryError_(f"path must be inside {ROOT}: {path!r}")
    return norm


class MatterMemory:
    def __init__(self, store: ConversationStore, matter_id: str) -> None:
        self.store = store
        self.matter_id = matter_id
        self.writes = 0

    def execute(self, command: dict) -> str:
        op = command.get("command")
        handler = getattr(self, f"_{op}", None)
        if handler is None:
            raise MemoryError_(f"unknown memory command {op!r}")
        return handler(command)

    # ------------------------------------------------------------------ commands
    def _view(self, c: dict) -> str:
        path = _safe(c.get("path"))
        content = self.store.memory_get(self.matter_id, path)
        if content is None:
            files = self.store.memory_list(self.matter_id, path)
            if not files and path != ROOT:
                raise MemoryError_(f"{path} does not exist")
            listing = "\n".join(f"- {f['path']} ({f['size']} chars)" for f in files)
            return f"Directory: {path}\n{listing or '(empty)'}"
        lines = content.split("\n")
        start, end = 1, len(lines)
        if c.get("view_range"):
            start, end = c["view_range"][0], c["view_range"][1]
            if end == -1:
                end = len(lines)
        numbered = [
            f"{i:>4}\t{lines[i - 1]}" for i in range(max(1, start), min(end, len(lines)) + 1)
        ]
        return "\n".join(numbered)

    def _create(self, c: dict) -> str:
        path = _safe(c.get("path"))
        text = c.get("file_text", "")
        if len(text) > MAX_FILE_CHARS:
            raise MemoryError_(f"file too large ({len(text)} > {MAX_FILE_CHARS} chars)")
        self.store.memory_put(self.matter_id, path, text)
        self.writes += 1
        return f"File created: {path}"

    def _str_replace(self, c: dict) -> str:
        path = _safe(c.get("path"))
        content = self._existing(path)
        old, new = c.get("old_str", ""), c.get("new_str", "")
        count = content.count(old) if old else 0
        if count != 1:
            raise MemoryError_(f"old_str must appear exactly once in {path} (found {count})")
        self.store.memory_put(self.matter_id, path, content.replace(old, new, 1))
        self.writes += 1
        return f"File edited: {path}"

    def _insert(self, c: dict) -> str:
        path = _safe(c.get("path"))
        lines = self._existing(path).split("\n")
        at = int(c.get("insert_line", 0))
        if not 0 <= at <= len(lines):
            raise MemoryError_(f"insert_line must be between 0 and {len(lines)}")
        lines[at:at] = c.get("insert_text", "").rstrip("\n").split("\n")
        self.store.memory_put(self.matter_id, path, "\n".join(lines))
        self.writes += 1
        return f"Text inserted at line {at}: {path}"

    def _delete(self, c: dict) -> str:
        path = _safe(c.get("path"))
        if path == ROOT:
            raise MemoryError_("refusing to delete the whole memory directory")
        n = self.store.memory_delete(self.matter_id, path)
        if n == 0:
            raise MemoryError_(f"{path} does not exist")
        self.writes += 1
        return f"Deleted {path} ({n} file(s))"

    def _rename(self, c: dict) -> str:
        old, new = _safe(c.get("old_path")), _safe(c.get("new_path"))
        n = self.store.memory_rename(self.matter_id, old, new)
        if n == 0:
            raise MemoryError_(f"{old} does not exist")
        self.writes += 1
        return f"Renamed {old} -> {new}"

    def _existing(self, path: str) -> str:
        content = self.store.memory_get(self.matter_id, path)
        if content is None:
            raise MemoryError_(f"{path} does not exist")
        return content
