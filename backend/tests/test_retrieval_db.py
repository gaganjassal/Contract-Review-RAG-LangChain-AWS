"""The advanced pipeline against a real pgvector database (offline embeddings, fake reranker)."""

import pytest

from app.services.retrieval import Filters, RetrievalOptions, RetrievalPipeline
from tests.conftest import data_file, make_settings

pytestmark = pytest.mark.db


def _ingest(ingestion, *rels):
    for rel in rels:
        p = data_file(rel)
        ingestion.ingest_file(p.name, p.read_bytes())


class ReverseReranker:
    """Scores later candidates higher, so a rerank visibly changes the order."""

    name = "reverse"

    def score(self, query, texts):
        return [float(i) for i in range(len(texts))]


@pytest.fixture
def corpus(ingestion):
    _ingest(
        ingestion,
        "contracts/MSA-SKYLARK-001.md",
        "contracts/MSA-NORTHWIND-001.md",
        "contracts/MSA-REDMAPLE-001.pdf",
        "contracts/NDA-NORTHWIND-001.md",
    )


def _pipeline(store, embeddings, database_url, **kw):
    return RetrievalPipeline(store, embeddings, make_settings(database_url), **kw)


def test_hybrid_finds_the_escrow_clause_by_its_acronym(corpus, store, embeddings, database_url):
    result = _pipeline(store, embeddings, database_url).retrieve(
        "SCEA", RetrievalOptions(mode="hybrid", rerank=False, k=3)
    )
    top = result.docs[0].metadata
    assert top["clause_heading"].endswith("Source Code Escrow")
    assert top["contract_id"] == "MSA-SKYLARK-001"
    assert top["bm25"] and top["bm25"] > 0


def test_filters_apply_to_both_retrievers(corpus, store, embeddings, database_url):
    result = _pipeline(store, embeddings, database_url).retrieve(
        "governing law",
        RetrievalOptions(mode="hybrid", rerank=False, k=5, filters=Filters(vendor="Northwind")),
    )
    assert result.docs
    assert {d.metadata["vendor"] for d in result.docs} == {"Northwind Analytics Ltd."}


@pytest.mark.parametrize("spelling", ["Red Maple", "Redmaple", "red-maple", "REDMAPLE"])
def test_vendor_filter_ignores_spaces_and_punctuation(
    corpus, store, embeddings, database_url, spelling
):
    result = _pipeline(store, embeddings, database_url).retrieve(
        "indemnification cap",
        RetrievalOptions(mode="hybrid", rerank=False, k=3, filters=Filters(vendor=spelling)),
    )
    assert result.docs and {d.metadata["contract_id"] for d in result.docs} == {"MSA-REDMAPLE-001"}


def test_reranker_reorders_the_shortlist(corpus, store, embeddings, database_url):
    base = RetrievalOptions(mode="hybrid", k=3, parent=False)
    plain = _pipeline(store, embeddings, database_url).retrieve(
        "termination notice", RetrievalOptions(**{**base.__dict__, "rerank": False})
    )
    reranked = _pipeline(store, embeddings, database_url, reranker=ReverseReranker()).retrieve(
        "termination notice", RetrievalOptions(**{**base.__dict__, "rerank": True})
    )
    assert [d.metadata["chunk_id"] for d in plain.docs] != [
        d.metadata["chunk_id"] for d in reranked.docs
    ]
    assert all(d.metadata["rerank"] is not None for d in reranked.docs)


def test_parent_expansion_returns_the_whole_clause(ingestion, store, embeddings, database_url):
    """With tiny chunks a clause splits into pieces; parent expansion stitches it back."""
    tiny = make_settings(database_url, chunk_size=120, chunk_overlap=20)
    from app.services.ingestion import IngestionService

    IngestionService(store, embeddings, tiny).ingest_file(
        "MSA-NORTHWIND-001.md", data_file("contracts/MSA-NORTHWIND-001.md").read_bytes()
    )
    pipe = RetrievalPipeline(store, embeddings, tiny)
    q = "personal data breach notify hours"
    opts = dict(mode="hybrid", rerank=False, k=1)
    child = pipe.retrieve(q, RetrievalOptions(**opts, parent=False)).docs[0]
    parent = pipe.retrieve(q, RetrievalOptions(**opts, parent=True)).docs[0]
    assert len(parent.metadata["parent_chunk_ids"]) > 1
    assert len(parent.page_content) > len(child.page_content)
    assert child.page_content.strip()[-20:] in parent.page_content


def test_bm25_index_rebuilds_after_an_amendment(corpus, ingestion, store, embeddings, database_url):
    pipe = _pipeline(store, embeddings, database_url)
    opts = RetrievalOptions(mode="hybrid", rerank=False, k=3, filters=Filters(vendor="Skylark"))
    before = pipe.retrieve("120 days written notice", opts).docs[0].metadata
    _ingest(ingestion, "amendments/AMD-MSA-SKYLARK-001-01.md")
    after = pipe.retrieve("120 days written notice", opts).docs[0].metadata
    assert after["chunk_id"].startswith("MSA-SKYLARK-001::v2::")
    assert before["chunk_id"] != after["chunk_id"]


def test_nonsense_query_returns_nothing(corpus, store, embeddings, database_url):
    result = _pipeline(store, embeddings, database_url).retrieve(
        "volcano penguin saxophone", RetrievalOptions(mode="hybrid", rerank=False)
    )
    assert result.docs == []
