"""Citation parsing: turn `[doc N]` markers in an answer into chunk references."""

from __future__ import annotations

import re

from langchain_core.documents import Document

_BRACKET = re.compile(r"\[([^\[\]]*?doc\s*\d+[^\[\]]*?)\]", re.IGNORECASE)
_NUM = re.compile(r"doc\s*(\d+)", re.IGNORECASE)

REFUSAL_SENTINEL = "NOT_IN_CONTEXT"
REFUSAL_MESSAGE = (
    "I can't answer that from the contracts in the library. "
    "No clause I retrieved covers this question."
)


def cited_numbers(answer: str) -> list[int]:
    """All doc numbers cited, in first-seen order. Handles [doc 1], [doc 1, doc 3], [Doc2]."""
    seen: list[int] = []
    for group in _BRACKET.findall(answer):
        for n in _NUM.findall(group):
            if int(n) not in seen:
                seen.append(int(n))
    return seen


def resolve_citations(answer: str, context: list[Document]) -> tuple[list[dict], list[int]]:
    """Return (valid citations, invalid numbers). A number is valid if it indexes the context."""
    valid, invalid = [], []
    for n in cited_numbers(answer):
        if 1 <= n <= len(context):
            d = context[n - 1]
            valid.append(
                {
                    "n": n,
                    "chunk_id": d.metadata["chunk_id"],
                    "contract_id": d.metadata["contract_id"],
                    "version": d.metadata["version"],
                    "vendor": d.metadata.get("vendor"),
                    "clause_heading": d.metadata["clause_heading"],
                    "score": d.metadata.get("score"),
                    "snippet": d.page_content[:300],
                }
            )
        else:
            invalid.append(n)
    return valid, invalid


def is_refusal(answer: str) -> bool:
    return REFUSAL_SENTINEL in answer
