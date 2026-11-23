"""Memory Tool backend: commands, path safety and matter isolation."""

import pytest

from app.services.memory import MatterMemory, MemoryError_

pytestmark = pytest.mark.db


@pytest.fixture
def mem(conversations):
    return MatterMemory(conversations, "northwind-renewal")


def test_create_view_edit_insert_rename_delete(mem):
    assert "(empty)" in mem.execute({"command": "view", "path": "/memories"})
    mem.execute(
        {
            "command": "create",
            "path": "/memories/client.md",
            "file_text": "Risk appetite: low\nDeadline: 2026-12-15",
        }
    )
    assert "/memories/client.md" in mem.execute({"command": "view", "path": "/memories"})
    assert "   1\tRisk appetite: low" in mem.execute(
        {"command": "view", "path": "/memories/client.md"}
    )

    mem.execute(
        {
            "command": "str_replace",
            "path": "/memories/client.md",
            "old_str": "low",
            "new_str": "very low",
        }
    )
    mem.execute(
        {
            "command": "insert",
            "path": "/memories/client.md",
            "insert_line": 0,
            "insert_text": "# Northwind renewal",
        }
    )
    view = mem.execute({"command": "view", "path": "/memories/client.md", "view_range": [1, 2]})
    assert view.splitlines() == ["   1\t# Northwind renewal", "   2\tRisk appetite: very low"]

    mem.execute(
        {"command": "rename", "old_path": "/memories/client.md", "new_path": "/memories/c.md"}
    )
    mem.execute({"command": "delete", "path": "/memories/c.md"})
    assert "(empty)" in mem.execute({"command": "view", "path": "/memories"})
    assert mem.writes == 5


@pytest.mark.parametrize(
    "path", ["/etc/passwd", "/memories/../secrets", "../memories/x", "/memoriesX/a", ""]
)
def test_paths_outside_memories_are_rejected(mem, path):
    with pytest.raises(MemoryError_):
        mem.execute({"command": "create", "path": path, "file_text": "x"})


def test_str_replace_needs_a_unique_match(mem):
    mem.execute({"command": "create", "path": "/memories/a.md", "file_text": "x x"})
    with pytest.raises(MemoryError_):
        mem.execute(
            {"command": "str_replace", "path": "/memories/a.md", "old_str": "x", "new_str": "y"}
        )


def test_matters_are_isolated(conversations):
    a = MatterMemory(conversations, "matter-a")
    b = MatterMemory(conversations, "matter-b")
    a.execute({"command": "create", "path": "/memories/note.md", "file_text": "secret A"})
    assert "(empty)" in b.execute({"command": "view", "path": "/memories"})
    with pytest.raises(MemoryError_):
        b.execute({"command": "view", "path": "/memories/note.md"})
