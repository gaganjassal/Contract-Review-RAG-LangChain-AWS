"""Fusion, BM25 and clause merging - pure functions, no database."""

from app.services.chunking import Chunk
from app.services.retrieval import BM25Index, _merge_overlapping, weighted_rrf


def test_rrf_rewards_documents_ranked_well_by_both_lists():
    vector = ["a", "b", "c"]
    bm25 = ["d", "b", "e"]
    scores = weighted_rrf([(0.5, vector), (0.5, bm25)])
    order = sorted(scores, key=scores.get, reverse=True)
    # "b" is 2nd in both lists, so it beats "a" and "d", each 1st in only one list.
    assert order[0] == "b"
    assert set(order[1:3]) == {"a", "d"}


def test_rrf_weights_decide_between_single_list_leaders():
    vector, bm25 = ["a", "x"], ["d", "y"]
    vector_heavy = weighted_rrf([(0.8, vector), (0.2, bm25)])
    keyword_heavy = weighted_rrf([(0.2, vector), (0.8, bm25)])
    assert vector_heavy["a"] > vector_heavy["d"]
    assert keyword_heavy["d"] > keyword_heavy["a"]


def test_rrf_uses_ranks_not_raw_scores():
    """Only positions matter, so incompatible score scales (cosine vs BM25) can be fused."""
    assert weighted_rrf([(1.0, ["a", "b"])], k=60) == {"a": 1 / 61, "b": 1 / 62}


def _chunk(cid: str, text: str, vendor: str = "Acme", heading: str = "1. Clause") -> Chunk:
    return Chunk(
        id=cid,
        contract_id=cid.split("::")[0],
        version=1,
        index=0,
        clause_key="1",
        clause_heading=heading,
        content=text,
        metadata={"title": "Master Services Agreement", "vendor": vendor, "doc_type": "MSA"},
    )


def test_bm25_finds_a_rare_acronym():
    index = BM25Index(
        [
            _chunk("A::v1::c1", "Supplier shall deposit source code with an agent (the SCEA)."),
            _chunk("B::v1::c1", "Either party may terminate on 30 days notice."),
            _chunk("C::v1::c1", "Fees are payable within 45 days of invoice."),
        ]
    )
    hits = index.search("What does the SCEA arrangement require?", k=5)
    assert hits and hits[0][0].id == "A::v1::c1"
    assert all(score > 0 for _, score in hits)


def test_bm25_searches_the_contextual_header_too():
    index = BM25Index(
        [
            _chunk("A::v1::c1", "Either party may terminate.", vendor="Skylark"),
            _chunk("B::v1::c1", "Either party may terminate.", vendor="Northwind"),
        ]
    )
    assert index.search("Skylark termination", k=1)[0][0].id == "A::v1::c1"


def test_bm25_returns_nothing_for_unrelated_words():
    index = BM25Index([_chunk("A::v1::c1", "Fees are payable within 45 days.")])
    assert index.search("volcano penguin saxophone", k=5) == []


def test_merge_overlapping_drops_repeated_overlap():
    a = "Supplier shall protect personal data and notify"
    b = "and notify Customer within 48 hours."
    assert _merge_overlapping([a, b]) == (
        "Supplier shall protect personal data and notify Customer within 48 hours."
    )
