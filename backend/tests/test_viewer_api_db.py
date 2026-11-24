"""Original files and clause history - what the document viewer needs."""

import pytest
from fastapi.testclient import TestClient

from app.core.embeddings import HashingEmbeddings
from app.core.llm import FakeLLM
from app.main import create_app
from tests.conftest import TEST_DIM, data_file, make_settings

pytestmark = pytest.mark.db


@pytest.fixture
def client(store, database_url):
    app = create_app(
        make_settings(database_url), llm=FakeLLM(), embeddings=HashingEmbeddings(TEST_DIM)
    )
    with TestClient(app) as c:
        for rel in (
            "contracts/MSA-REDMAPLE-001.pdf",
            "contracts/MSA-SKYLARK-001.md",
            "amendments/AMD-MSA-SKYLARK-001-01.md",
        ):
            p = data_file(rel)
            with p.open("rb") as fh:
                assert c.post("/documents", files={"file": (p.name, fh)}).status_code == 201
        yield c


def test_original_pdf_is_returned_byte_for_byte(client):
    r = client.get("/documents/MSA-REDMAPLE-001/file")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content == data_file("contracts/MSA-REDMAPLE-001.pdf").read_bytes()


def test_each_amendment_keeps_its_own_file(client):
    r = client.get("/documents/MSA-SKYLARK-001/file", params={"version": 2})
    assert r.status_code == 200 and b"Amendment No. 1" in r.content
    assert client.get("/documents/MSA-SKYLARK-001/file", params={"version": 9}).status_code == 404


def test_clause_history_shows_current_text_and_earlier_versions(client):
    body = client.get("/documents/MSA-SKYLARK-001/clauses").json()
    headings = [c["clause_heading"] for c in body["clauses"]]
    assert headings[0] == "Preamble" and headings[1] == "1. Definitions"
    termination = next(c for c in body["clauses"] if c["clause_heading"] == "10. Termination")
    assert termination["current_version"] == 2
    assert "120 days" in termination["text"]
    assert [v["version"] for v in termination["versions"]] == [1, 2]
    assert termination["versions"][0]["is_current"] is False
    assert "120 days" not in termination["versions"][0]["text"]
    untouched = next(c for c in body["clauses"] if c["clause_heading"] == "1. Definitions")
    assert untouched["current_version"] == 1 and len(untouched["versions"]) == 1
