"""Live smoke test - real OpenAI embeddings + real Claude. Costs a few cents.

    pytest -m live -k smoke

Needs OPENAI_API_KEY and ANTHROPIC_API_KEY (from the environment or the repo's .env).
"""

import os

import psycopg
import pytest

from app.agents.prompts import build_system, load_playbook
from app.agents.rag_chain import build_rag_chain, retriever_fetcher
from app.core.config import REPO_ROOT, Settings
from app.core.embeddings import build_embeddings
from app.core.llm import build_llm
from app.services.ingestion import IngestionService
from app.services.retriever import ClauseRetriever
from app.services.store import ClauseStore
from tests.conftest import data_file

pytestmark = [pytest.mark.live, pytest.mark.db]

CONTRACTS = [
    "contracts/MSA-NORTHWIND-001.md",
    "contracts/MSA-SKYLARK-001.md",
    "contracts/MSA-TIDEWATER-001.docx",
    "contracts/NDA-BLUEHARBOR-001.pdf",
    "contracts/EMP-001.md",
]
AMENDMENTS = ["amendments/AMD-MSA-SKYLARK-001-01.md"]

QUESTIONS = [
    ("What is the indemnity cap in the Northwind MSA?", "MSA-NORTHWIND-001"),
    (
        "How many days' notice is needed to terminate the Skylark MSA for convenience?",
        "MSA-SKYLARK-001",
    ),
    ("How long do confidentiality obligations last in the Blue Harbor NDA?", "NDA-BLUEHARBOR-001"),
]


def _load_env_keys() -> None:
    """The SDKs read keys from os.environ; copy them in from the repo .env if present."""
    env = REPO_ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key in {"OPENAI_API_KEY", "ANTHROPIC_API_KEY"} and value.strip():
            os.environ.setdefault(key, value.strip())


@pytest.fixture(scope="module")
def live(database_url):
    _load_env_keys()
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        if not os.environ.get(key):
            pytest.skip(f"{key} not set")
    settings = Settings().model_copy(
        update={
            "database_url": database_url,
            "llm_provider": "anthropic",
            "embeddings_provider": "openai",
        }
    )
    store = ClauseStore(settings.database_url, settings.embedding_dim)
    store.init_schema()
    with psycopg.connect(database_url) as conn:
        conn.execute("TRUNCATE contracts, contract_versions, chunks CASCADE")
    emb = build_embeddings(settings)
    ing = IngestionService(store, emb, settings)
    for rel in CONTRACTS + AMENDMENTS:
        p = data_file(rel)
        ing.ingest_file(p.name, p.read_bytes())
    # The Phase 1 baseline on purpose: plain vector retrieval, no rerank, no verification.
    retriever = ClauseRetriever(
        store=store, embeddings=emb, k=settings.retrieval_k, min_relevance=settings.min_relevance
    )
    system = build_system(load_playbook(settings.playbook_path))
    return build_rag_chain(
        retriever_fetcher(retriever), build_llm(settings), system=system, verify=False
    )


@pytest.mark.parametrize("question, expected_contract", QUESTIONS)
def test_smoke_every_answer_has_a_valid_citation(live, question, expected_contract):
    out = live.invoke({"question": question})
    print(f"\nQ: {question}\nA: {out['answer']}\n")
    assert out["refused"] is False, out
    assert len(out["citations"]) >= 1
    assert out["invalid_citations"] == []
    assert expected_contract in {c["contract_id"] for c in out["citations"]}
