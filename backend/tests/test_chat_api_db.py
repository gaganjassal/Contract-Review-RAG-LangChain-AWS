"""/chat, /sessions, matter memory and /compare end to end, with a scripted LLM."""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.embeddings import HashingEmbeddings
from app.core.llm import FakeLLM
from app.main import create_app
from tests.conftest import TEST_DIM, data_file, make_settings

pytestmark = pytest.mark.db


def chat_responder(messages, memory):
    """Plays Claude: saves to memory when told to remember, reads it back when asked."""
    q = messages[-1]["content"].rsplit("Question:", 1)[-1]
    if "Remember that" in q:
        memory.execute(
            {
                "command": "create",
                "path": "/memories/client.md",
                "file_text": "Client risk appetite: low",
            }
        )
        return "Noted - I saved that the client's risk appetite is low."
    if "risk appetite" in q:
        try:
            note = memory.execute({"command": "view", "path": "/memories/client.md"})
        except Exception:
            return "NOT_IN_CONTEXT"
        return f"You told me: {note.split(chr(9), 1)[-1]} [memory]."
    return "Termination for convenience needs 120 days' written notice [doc 1]."


def contextualize(system, user):
    latest = user.rsplit("Latest message:", 1)[-1].strip()
    if latest.startswith("and what about"):
        return {"question": "What is the governing law in the Skylark MSA?"}
    return {"question": latest}


def decompose(system, user):
    return {
        "sub_questions": [
            {"question": "What is the termination notice in the Skylark MSA?", "vendor": "Skylark"},
            {
                "question": "What is the termination notice in the Northwind MSA?",
                "vendor": "Northwind",
            },
        ]
    }


@pytest.fixture
def client(store, database_url):
    llm = FakeLLM(
        responder=lambda s, u: "Skylark: 120 days [doc 1]; Northwind: see [doc 2].",
        json_responders={"contextualize": contextualize, "decompose": decompose},
        chat_responder=chat_responder,
    )
    app = create_app(make_settings(database_url), llm=llm, embeddings=HashingEmbeddings(TEST_DIM))
    with TestClient(app) as c:
        c.llm = llm
        for rel in (
            "contracts/MSA-SKYLARK-001.md",
            "amendments/AMD-MSA-SKYLARK-001-01.md",
            "contracts/MSA-NORTHWIND-001.md",
        ):
            p = data_file(rel)
            with p.open("rb") as fh:
                assert c.post("/documents", files={"file": (p.name, fh)}).status_code == 201
        yield c


def _chat(client, **body) -> list[tuple[str, dict]]:
    events = []
    with client.stream("POST", "/chat", json=body) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        event = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                events.append((event, json.loads(line[6:])))
    return events


def _done(events) -> dict:
    kinds = [k for k, _ in events]
    assert "error" not in kinds, events
    return next(d for k, d in events if k == "done")


def test_chat_turn_streams_events_in_order(client):
    events = _chat(client, matter_id="skylark-review", question="Skylark termination notice?")
    kinds = [k for k, _ in events]
    assert kinds[0] == "session" and kinds[1] == "context" and kinds[-1] == "done"
    assert kinds.count("token") > 1  # streamed word by word
    done = _done(events)
    assert done["refused"] is False
    assert done["citations"][0]["contract_id"] == "MSA-SKYLARK-001"

    sid = events[0][1]["session_id"]
    session = client.get(f"/sessions/{sid}").json()
    assert session["matter_id"] == "skylark-review"
    assert [t["question"] for t in session["turns"]] == ["Skylark termination notice?"]


def test_follow_up_is_rewritten_and_history_is_sent(client):
    first = _chat(client, matter_id="skylark-review", question="Skylark termination notice?")
    sid = first[0][1]["session_id"]
    second = _chat(client, session_id=sid, question="and what about its governing law?")
    context = next(d for k, d in second if k == "context")
    assert context["standalone_question"] == "What is the governing law in the Skylark MSA?"
    # The second Claude call received the stored first turn plus the new user message.
    sent = client.llm.chat_calls[-1]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert "governing law" in sent[-1]["content"]


def test_memory_survives_into_a_new_session_of_the_same_matter(client):
    saved = _done(
        _chat(
            client,
            matter_id="northwind-renewal",
            question="Remember that the client's risk appetite is low.",
        )
    )
    assert saved["refused"] is False and saved["memory_writes"] == 1

    memory = client.get("/matters/northwind-renewal/memory").json()
    assert [f["path"] for f in memory["files"]] == ["/memories/client.md"]

    recalled = _done(
        _chat(client, matter_id="northwind-renewal", question="What is the client's risk appetite?")
    )
    assert recalled["refused"] is False
    assert "low" in recalled["answer"] and "[memory]" in recalled["answer"]

    other = _done(
        _chat(client, matter_id="other-matter", question="What is the client's risk appetite?")
    )
    assert other["refused"] is True  # another matter can't see it


def test_compare_decomposes_and_cites_both_parties(client):
    r = client.post(
        "/compare",
        json={
            "question": "Compare the termination notice of Skylark and Northwind",
            "verify": False,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["sub_questions"]) == 2
    contracts = {d["chunk_id"].split("::")[0] for d in body["retrieved"]}
    assert contracts == {"MSA-SKYLARK-001", "MSA-NORTHWIND-001"}
    _, user = client.llm.calls[-1]
    assert "comparison question" in user


def test_chat_validation(client):
    assert client.post("/chat", json={"question": "hi"}).status_code == 422
    assert client.post("/chat", json={"question": "hi", "session_id": "nope"}).status_code == 404
    assert client.get("/sessions/nope").status_code == 404
