"""End to end: a contract with signatory names reaches the LLM with the names replaced."""

import json

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.embeddings import HashingEmbeddings
from app.core.llm import FakeLLM
from app.main import create_app
from app.services.pii import TOKEN_RE
from tests.conftest import TEST_DIM, data_file, make_settings

pytestmark = pytest.mark.db

NAMES = ("Tariq Castellano", "Helena Brandt", "Priya Natarajan", "Julia Ferreira")


def _echo_tokens(system, user):
    tokens = TOKEN_RE.findall(user)
    return f"The signatories are {' and '.join(tokens) or 'unknown'} [doc 1]."


@pytest.fixture
def client(store, database_url):
    llm = FakeLLM(
        responder=_echo_tokens,
        chat_responder=lambda m, mem: _echo_tokens("", m[-1]["content"]),
    )
    settings = make_settings(database_url, pii_redaction=True)
    app = create_app(settings, llm=llm, embeddings=HashingEmbeddings(TEST_DIM))
    with TestClient(app) as c:
        c.llm = llm
        for rel in ("contracts/MSA-SKYLARK-001.md", "contracts/EMP-001.md"):
            p = data_file(rel)
            with p.open("rb") as fh:
                assert c.post("/documents", files={"file": (p.name, fh)}).status_code == 201
        yield c


def test_ask_sends_no_names_and_restores_them_in_the_answer(client):
    body = client.post(
        "/ask",
        json={
            "question": "Who signed the Skylark master services agreement?",
            "verify": False,
            "contract_id": "MSA-SKYLARK-001",
        },
    ).json()
    sent = "\n".join(u for _, u in client.llm.calls)
    assert "Signed for Skylark Cloud Services Inc.:" in sent  # the preamble was retrieved...
    for name in NAMES:
        assert name not in sent  # ...but no name reached the model
    assert "Tariq Castellano" in body["answer"]  # restored for the user
    assert "Helena Brandt" in body["answer"]


def test_a_name_typed_by_the_user_is_redacted_too(client):
    client.post("/ask", json={"question": "What did Priya Natarajan agree to?", "verify": False})
    assert all("Priya Natarajan" not in u for _, u in client.llm.calls)


def test_chat_history_and_vault(client, database_url):
    events = []
    with client.stream(
        "POST", "/chat", json={"matter_id": "pii-check", "question": "Who signed for Skylark?"}
    ) as r:
        events = [line for line in r.iter_lines() if line.startswith("data: ")]
    done = json.loads(events[-1][6:])
    assert "Tariq Castellano" in done["answer"]

    with psycopg.connect(database_url) as conn:
        stored = conn.execute("SELECT message::text FROM chat_messages").fetchall()
        vault = conn.execute("SELECT count(*) FROM pii_tokens").fetchone()[0]
    history = "\n".join(row[0] for row in stored)
    for name in NAMES:
        assert name not in history  # the stored model history is PII-free
    assert TOKEN_RE.search(history)
    assert vault >= 2  # the real names live only in the vault
