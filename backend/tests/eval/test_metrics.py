"""Hand-rolled retrieval metrics: worked examples, and nDCG cross-checked against scikit-learn."""

import math

import pytest
from sklearn.metrics import ndcg_score

from app.eval.metrics import (
    dedupe,
    hit_at_k,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    score_question,
)

RANKED = ["a", "x", "b", "y", "z"]
RELEVANT = {"a", "b", "c"}  # "c" was never retrieved


def test_recall_precision_hit():
    assert recall_at_k(RANKED, RELEVANT, 1) == pytest.approx(1 / 3)
    assert recall_at_k(RANKED, RELEVANT, 3) == pytest.approx(2 / 3)
    assert precision_at_k(RANKED, RELEVANT, 3) == pytest.approx(2 / 3)
    assert precision_at_k(RANKED, RELEVANT, 5) == pytest.approx(2 / 5)
    assert hit_at_k(["x", "y"], RELEVANT, 2) == 0.0


def test_reciprocal_rank_uses_the_first_relevant():
    assert reciprocal_rank(["x", "y", "b"], RELEVANT) == pytest.approx(1 / 3)
    assert reciprocal_rank(["x"], RELEVANT) == 0.0


def test_ndcg_worked_example():
    # DCG@3 = 1/log2(2) + 1/log2(4) = 1.5 ; ideal = 1 + 1/log2(3) + 1/log2(4)
    ideal = 1 + 1 / math.log2(3) + 0.5
    assert ndcg_at_k(RANKED, RELEVANT, 3) == pytest.approx(1.5 / ideal)
    assert ndcg_at_k(["a", "b", "c"], RELEVANT, 3) == pytest.approx(1.0)


@pytest.mark.parametrize("k", [1, 3, 5, 10])
@pytest.mark.parametrize(
    "ranked, relevant",
    [
        (RANKED, RELEVANT),
        (["x", "y", "a"], {"a"}),
        (["a", "b", "x", "c", "y", "z", "w"], {"a", "c", "q"}),
        (["x", "y", "z"], {"a", "b"}),
    ],
)
def test_ndcg_matches_sklearn(ranked, relevant, k):
    """scikit-learn needs every relevant item as a column, so unretrieved relevant items are
    appended with scores below every retrieved one. That is only equivalent to "not retrieved"
    while k <= len(ranked); beyond that sklearn would count the appended items as found."""
    if k > len(ranked):
        pytest.skip("k longer than the retrieved list: the two definitions differ by design")
    missing = sorted(relevant - set(ranked))
    items = list(ranked) + missing
    y_true = [[1 if it in relevant else 0 for it in items]]
    y_score = [[len(items) - i for i in range(len(items))]]
    if sum(y_true[0]) == 0:
        pytest.skip("sklearn is undefined with no relevant items")
    assert ndcg_at_k(ranked, relevant, k) == pytest.approx(ndcg_score(y_true, y_score, k=k))


def test_duplicate_chunks_of_one_clause_count_once():
    assert dedupe(["a", "a", "b", "a"]) == ["a", "b"]
    row = score_question(["a", "a", "b"], {"a", "b"}, [2])
    assert row["recall@2"] == 1.0 and row["first_relevant_rank"] == 1
