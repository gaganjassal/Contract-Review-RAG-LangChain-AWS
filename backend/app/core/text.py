"""Shared word tokenizer for the lexical parts of the system (BM25 and hashing embeddings)."""

from __future__ import annotations

import re

_TOKEN = re.compile(r"[a-z0-9]+")

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "each",
        "for",
        "from",
        "has",
        "have",
        "how",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "shall",
        "should",
        "the",
        "their",
        "there",
        "this",
        "to",
        "under",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "within",
        "would",
    ]
)


def tokenize(text: str) -> list[str]:
    """Lower-case word tokens, stopwords removed: "SCEA" -> scea; "USD 1,000" -> usd, 1, 000."""
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]
