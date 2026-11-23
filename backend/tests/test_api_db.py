"""End-to-end through FastAPI with a real database, offline embeddings and a scripted LLM."""

import pytest
from fastapi.testclient import TestClient

from app.core.embeddings import HashingEmbeddings
from app.core.llm import FakeLLM
from app.main import create_app
from tests.conftest import TEST_DIM, data_file, make_settings

pytestmark = pytest.mark.db


def _cite_first(system: str, user: str) -> str:
    return "Per the retrieved clause [doc 1]."


@pytest.fixture
def client(store, database_url):
    llm = FakeLLM(_cite_first)
    app = create_app(make_settings(database_url), llm=llm, embeddings=HashingEmbeddings(TEST_DIM))
    with TestClient(app) as c:
        c.llm = llm
        yield c


def _upload(client, rel):
    p = data_file(rel)
    with p.open("rb") as fh:
        return client.post("/documents", files={"file": (p.name, fh)})


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["database"] is True


def test_upload_list_get_delete(client):
    r = _upload(client, "contracts/MSA-SKYLARK-001.md")
    assert r.status_code == 201, r.text
    assert r.json()["contract_id"] == "MSA-SKYLARK-001"

    r = _upload(client, "amendments/AMD-MSA-SKYLARK-001-01.md")
    assert r.status_code == 201 and r.json()["version"] == 2

    listing = client.get("/documents").json()
    assert [d["contract_id"] for d in listing] == ["MSA-SKYLARK-001"]
    assert listing[0]["current_version"] == 2

    detail = client.get("/documents/MSA-SKYLARK-001").json()
    assert [v["version"] for v in detail["versions"]] == [1, 2]
    assert any(not c["is_current"] for c in detail["chunks"])

    assert client.delete("/documents/MSA-SKYLARK-001").status_code == 200
    assert client.get("/documents/MSA-SKYLARK-001").status_code == 404
    assert client.delete("/documents/MSA-SKYLARK-001").status_code == 404


def test_upload_errors(client):
    r = client.post("/documents", files={"file": ("x.xlsx", b"data")})
    assert r.status_code == 415
    r = _upload(client, "amendments/AMD-NDA-ORCHARD-001-01.md")  # base contract not loaded
    assert r.status_code == 404


def test_ask_returns_cited_answer_after_amendment(client):
    _upload(client, "contracts/MSA-SKYLARK-001.md")
    _upload(client, "amendments/AMD-MSA-SKYLARK-001-01.md")
    r = client.post(
        "/ask",
        json={
            "question": "termination for convenience notice days",
            "contract_id": "MSA-SKYLARK-001",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["refused"] is False
    top = body["citations"][0]
    assert top["clause_heading"] == "10. Termination"
    assert top["chunk_id"].startswith("MSA-SKYLARK-001::v2::")
    assert "120 days" in top["snippet"]


def test_ask_out_of_corpus_refuses_without_llm(client):
    _upload(client, "contracts/MSA-SKYLARK-001.md")
    r = client.post("/ask", json={"question": "volcano penguin saxophone"})
    body = r.json()
    assert body["refused"] is True and body["citations"] == []
    assert client.llm.calls == []


def test_ask_validates_input(client):
    assert client.post("/ask", json={"question": ""}).status_code == 422
