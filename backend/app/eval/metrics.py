"""Retrieval metrics, written out by hand so each formula is visible.

`ranked` is the retrieved list, best first (clause keys like "MSA-SKYLARK-001#10").
`relevant` is the set of keys that answer the question. Relevance is binary (a clause either
answers the question or it doesn't).

    recall@k     Did we find what we needed?          |top-k & relevant| / |relevant|
    precision@k  How much of what we showed helped?   |top-k & relevant| / k
    hit@k        Any right clause in the top k?       1 if |top-k & relevant| > 0
    MRR          How far down is the first right one? 1 / rank of first relevant
    nDCG@k       Are right clauses near the top?      DCG@k / ideal DCG@k

nDCG rewards rank: a relevant clause at position 1 counts 1/log2(2) = 1.0, at position 3 only
1/log2(4) = 0.5. The "ideal" DCG puts every relevant clause first, so a perfect ranking scores 1.0.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def recall_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return len(set(ranked[:k]) & relevant) / len(relevant)


def precision_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    return len(set(ranked[:k]) & relevant) / k


def hit_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    return 1.0 if set(ranked[:k]) & relevant else 0.0


def reciprocal_rank(ranked: Sequence[str], relevant: set[str]) -> float:
    for i, key in enumerate(ranked, start=1):
        if key in relevant:
            return 1.0 / i
    return 0.0


def dcg_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    return sum(1.0 / math.log2(i + 1) for i, key in enumerate(ranked[:k], 1) if key in relevant)


def ndcg_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(relevant), k) + 1))
    return dcg_at_k(ranked, relevant, k) / ideal if ideal else 0.0


def dedupe(keys: Sequence[str]) -> list[str]:
    """Several chunks of one clause count once, at the rank of the first."""
    seen, out = set(), []
    for key in keys:
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def summarize(per_question: list[dict], ks: Sequence[int]) -> dict:
    """Average every metric over the questions."""
    n = len(per_question) or 1
    out = {"mrr": sum(q["mrr"] for q in per_question) / n}
    for k in ks:
        for name in ("recall", "precision", "hit", "ndcg"):
            out[f"{name}@{k}"] = sum(q[f"{name}@{k}"] for q in per_question) / n
    return out


def score_question(ranked: Sequence[str], relevant: set[str], ks: Sequence[int]) -> dict:
    ranked = dedupe(ranked)
    row = {"mrr": reciprocal_rank(ranked, relevant)}
    for k in ks:
        row[f"recall@{k}"] = recall_at_k(ranked, relevant, k)
        row[f"precision@{k}"] = precision_at_k(ranked, relevant, k)
        row[f"hit@{k}"] = hit_at_k(ranked, relevant, k)
        row[f"ndcg@{k}"] = ndcg_at_k(ranked, relevant, k)
    first = next((i for i, key in enumerate(ranked, 1) if key in relevant), None)
    row["first_relevant_rank"] = first
    return row
