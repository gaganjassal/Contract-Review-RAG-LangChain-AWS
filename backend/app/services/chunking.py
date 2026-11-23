"""Clause-aware chunking + deterministic, versioned chunk IDs.

Two-stage split:
1. `MarkdownHeaderTextSplitter` cuts the document at `##` clause headings, so a chunk never
   mixes two clauses and every chunk knows its clause heading.
2. `RecursiveCharacterTextSplitter` breaks any clause that is still longer than `chunk_size`.

Chunk IDs are `{contract_id}::v{version}::c{index}`. The same file always produces the same IDs,
so re-ingesting is an idempotent upsert, and an ID says exactly which version a citation came from.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

PREAMBLE = "Preamble"
_CLAUSE_NO = re.compile(r"^\s*(\d{1,2})\.\s*(.*)$")


@dataclass
class Chunk:
    id: str
    contract_id: str
    version: int
    index: int
    clause_key: str
    clause_heading: str
    content: str
    metadata: dict = field(default_factory=dict)


def make_chunk_id(contract_id: str, version: int, index: int) -> str:
    return f"{contract_id}::v{version}::c{index}"


def parse_chunk_id(chunk_id: str) -> tuple[str, int, int]:
    contract_id, v, c = chunk_id.rsplit("::", 2)
    return contract_id, int(v.removeprefix("v")), int(c.removeprefix("c"))


def clause_key(heading: str) -> str:
    """Stable key used to match an amendment's clause to the original clause.

    "7. Indemnification" -> "7"; an unnumbered heading falls back to its lower-cased title.
    """
    m = _CLAUSE_NO.match(heading)
    if m:
        return m.group(1)
    return heading.strip().lower() or PREAMBLE.lower()


def split_clauses(markdown: str) -> list[tuple[str, str]]:
    """Return [(clause_heading, clause_text)] in document order (text includes its heading)."""
    splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("#", "title"), ("##", "clause")], strip_headers=False
    )
    out: list[tuple[str, str]] = []
    for doc in splitter.split_text(markdown):
        heading = doc.metadata.get("clause", PREAMBLE)
        out.append((heading, doc.page_content.strip()))
    return out


def chunk_clauses(
    clauses: list[tuple[str, str]],
    *,
    contract_id: str,
    version: int,
    base_metadata: dict,
    chunk_size: int = 900,
    chunk_overlap: int = 120,
    start_index: int = 0,
) -> list[Chunk]:
    rcts = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    chunks: list[Chunk] = []
    i = start_index
    for heading, text in clauses:
        for piece in rcts.split_text(text):
            meta = {**base_metadata, "clause_heading": heading, "version": version}
            chunks.append(
                Chunk(
                    id=make_chunk_id(contract_id, version, i),
                    contract_id=contract_id,
                    version=version,
                    index=i,
                    clause_key=clause_key(heading),
                    clause_heading=heading,
                    content=piece,
                    metadata=meta,
                )
            )
            i += 1
    return chunks


def embedding_text(chunk: Chunk) -> str:
    """Text we embed for a chunk: a short contextual header + the chunk itself.

    A chunk like "Either party may terminate on 30 days' notice" doesn't say *which* contract
    it belongs to. Prefixing title, vendor and clause ("contextual chunk headers") lets a query
    such as "Skylark MSA termination" match the right clause instead of just the preamble,
    which is the only chunk that names the vendor. The stored/cited text is unchanged.
    """
    m = chunk.metadata
    header = " | ".join(
        x for x in (m.get("title"), m.get("vendor"), m.get("doc_type"), chunk.clause_heading) if x
    )
    return f"{header}\n{chunk.content}"


def plan_amendment(current: list[Chunk], amended_clauses: list[tuple[str, str]]) -> list[str]:
    """IDs of the *current* chunks that the amendment replaces.

    Only chunks whose clause key appears in the amendment are superseded; every other chunk keeps
    its original ID and stays current. The amendment's preamble is never treated as a clause.
    """
    keys = {clause_key(h) for h, _ in amended_clauses if h != PREAMBLE}
    return [c.id for c in current if c.clause_key in keys]


def amendment_clauses(markdown: str) -> list[tuple[str, str]]:
    """The clauses an amendment replaces (its preamble/explanatory text is dropped)."""
    return [(h, t) for h, t in split_clauses(markdown) if h != PREAMBLE]
