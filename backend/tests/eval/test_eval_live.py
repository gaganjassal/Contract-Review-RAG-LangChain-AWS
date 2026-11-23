"""Live evaluation gate (real embeddings + cross-encoder; retrieval only, costs < USD 0.05).

pytest tests/eval -m live
"""

import os

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import REPO_ROOT, Settings
from app.eval import runner
from app.main import create_app
from tests.conftest import DATA

pytestmark = [pytest.mark.live, pytest.mark.db]


def _load_env_keys() -> None:
    env = REPO_ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key in {"OPENAI_API_KEY", "ANTHROPIC_API_KEY"} and value.strip():
                os.environ.setdefault(key, value.strip())


@pytest.fixture(scope="module")
def retrieval(database_url):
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
        }
    )
    with psycopg.connect(database_url) as conn:
        conn.execute(
            "DROP TABLE IF EXISTS chunks, contract_versions, document_files, "
            "contracts, store_meta CASCADE"
        )
    with TestClient(create_app(settings)) as c:
        svc = c.app.state.services
        for p in sorted((DATA / "contracts").iterdir()):
            svc.ingestion.ingest_file(p.name, p.read_bytes())
        for p in sorted((DATA / "amendments").glob("*.md")):
            svc.ingestion.ingest_file(p.name, p.read_bytes())
        golden = runner.load_golden(settings.golden_path)
        out = runner.retrieval_eval(svc.pipeline, svc.llm, golden)
    return {p["name"]: p for p in out["pipelines"]}


def test_hybrid_rerank_beats_vector_only_on_recall_at_5(retrieval):
    vector = retrieval["vector only"]["summary"]["recall@5"]
    best = retrieval["hybrid + rerank"]["summary"]["recall@5"]
    print(f"\nrecall@5 vector={vector:.3f} hybrid+rerank={best:.3f}")
    assert best > vector


def test_identifiers_rank_first_only_with_keyword_search_and_rerank(retrieval):
    """With this wording vector search does get the escrow clause into the top 5, but not first:
    the three escrow clauses are identical apart from the reference number."""
    vector = retrieval["vector only"]["by_category"]["identifier"]["mrr"]
    best = retrieval["hybrid + rerank"]["by_category"]["identifier"]["mrr"]
    print(f"\nidentifier MRR vector={vector:.3f} hybrid+rerank={best:.3f}")
    assert vector < 1 and best == 1


def test_decomposition_completes_comparisons(retrieval):
    assert retrieval["full pipeline"]["by_category"]["comparison"]["recall@5"] == 1
