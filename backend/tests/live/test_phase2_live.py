"""Phase 2 live gate - real OpenAI embeddings, real cross-encoder, real Claude.

    pytest -m live -k phase2

Needs OPENAI_API_KEY and ANTHROPIC_API_KEY (environment or repo .env). Costs roughly USD 0.30.
"""

import json
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import REPO_ROOT, Settings
from app.main import create_app
from app.services.retrieval import RetrievalOptions
from tests.conftest import DATA

pytestmark = [pytest.mark.live, pytest.mark.db]


def _load_env_keys() -> None:
    env = REPO_ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key in {"OPENAI_API_KEY", "ANTHROPIC_API_KEY"} and value.strip():
            os.environ.setdefault(key, value.strip())


@pytest.fixture(scope="module")
def client(database_url):
    _load_env_keys()
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        if not os.environ.get(key):
            pytest.skip(f"{key} not set")
    settings = Settings().model_copy(
        update={
            "database_url": database_url,
            "llm_provider": "anthropic",
            "embeddings_provider": "openai",
            "reranker": "cross_encoder",
            "retrieval_mode": "hybrid",
            "bm25_weight": 0.5,
            "vector_weight": 0.5,
        }
    )
    with psycopg.connect(database_url) as conn:
        conn.execute(
            "DROP TABLE IF EXISTS chunks, contract_versions, contracts, store_meta CASCADE"
        )
    with TestClient(create_app(settings)) as c:
        svc = c.app.state.services
        for p in sorted((DATA / "contracts").iterdir()):
            svc.ingestion.ingest_file(p.name, p.read_bytes())
        for p in sorted((DATA / "amendments").glob("*.md")):
            svc.ingestion.ingest_file(p.name, p.read_bytes())
        yield c


def _chat(client, **body) -> dict:
    events, event = [], None
    with client.stream("POST", "/chat", json=body) as r:
        assert r.status_code == 200
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                events.append((event, json.loads(line[6:])))
    errors = [d for k, d in events if k == "error"]
    assert not errors, errors
    out = {k: d for k, d in events if k != "token"}
    out["text"] = "".join(d["text"] for k, d in events if k == "token")
    return out


@pytest.mark.parametrize(
    "ref, contract",
    [("3165", "MSA-SKYLARK-001"), ("3008", "MSA-QUILLSTONE-001"), ("8197", "MSA-TIDEWATER-001")],
)
def test_phase2_identifier_found_by_hybrid_but_missed_by_vector(client, ref, contract):
    pipe = client.app.state.services.pipeline

    def ids(mode, rerank):
        opts = RetrievalOptions(mode=mode, rerank=rerank, k=5, parent=False)
        return [d.metadata["contract_id"] for d in pipe.retrieve(ref, opts).docs]

    assert contract not in ids("vector", False)
    assert contract in ids("hybrid", False)
    assert ids("hybrid", True)[0] == contract


def test_phase2_follow_up_resolves_to_the_same_contract(client):
    first = _chat(
        client,
        matter_id=f"skylark-{uuid.uuid4().hex[:6]}",
        question="How much notice is needed to terminate the Skylark MSA for convenience?",
    )
    assert "120" in first["done"]["answer"]
    sid = first["session"]["session_id"]
    second = _chat(client, session_id=sid, question="And what is its governing law?")
    assert "skylark" in second["context"]["standalone_question"].lower()
    cited = {(c["contract_id"], c["clause_heading"]) for c in second["done"]["citations"]}
    assert any(cid == "MSA-SKYLARK-001" and "Governing Law" in h for cid, h in cited), cited


def test_phase2_second_call_reads_the_prompt_cache(client):
    body = {"question": "What is the payment term in the Lumen Grove MSA?", "verify": False}
    first = client.post("/ask", json=body).json()
    second = client.post("/ask", json=body).json()
    print("cache usage:", first["usage"], second["usage"])
    assert second["usage"]["cache_read_input_tokens"] > 0


def test_phase2_memory_is_written_and_recalled_in_a_new_session(client):
    matter = f"northwind-renewal-{uuid.uuid4().hex[:6]}"
    saved = _chat(
        client,
        matter_id=matter,
        question="Remember that on this matter the client's risk appetite is low and the "
        "renewal deadline is 15 December 2026.",
    )
    assert saved["done"]["memory_writes"] >= 1
    files = client.get(f"/matters/{matter}/memory").json()["files"]
    assert any("low" in (f["content"] or "").lower() for f in files), files

    recalled = _chat(
        client, matter_id=matter, question="What is the client's risk appetite on this matter?"
    )
    assert recalled["session"]["session_id"] != saved["session"]["session_id"]
    assert "low" in recalled["done"]["answer"].lower()
    assert recalled["done"]["refused"] is False


def test_phase2_compare_cites_both_parties_and_is_verified(client):
    body = client.post(
        "/compare",
        json={"question": "Compare the indemnity caps in the Northwind and Skylark MSAs."},
    ).json()
    print(body["answer"])
    assert len(body["sub_questions"]) >= 2
    assert {c["contract_id"] for c in body["citations"]} >= {"MSA-NORTHWIND-001", "MSA-SKYLARK-001"}
    assert "3,500,000" in body["answer"]  # Northwind's amended (v2) cap
    assert body["verification"]["checked"] is True
