"""Advanced retrieval pipeline.

    question ─┬─> [multi-query: + 3 paraphrases]                     (optional, 1 LLM call)
              │
              ├─> vector search  (pgvector, meaning)    ─┐
              └─> BM25 search    (keywords, exact terms) ─┴─> weighted Reciprocal Rank Fusion
                                                                │
                                   cross-encoder rerank  <──────┘   (question + chunk read together)
                                                                │
                                   parent expansion      <──────┘   (fragment -> whole clause)
                                                                │
                                   relevance guard       <──────┘   (nothing relevant -> refuse)

Why each stage exists
- Vector search finds *meaning* ("ending the contract early" ~ "terminate for convenience") but
  misses rare exact tokens it has never seen, like the acronym "SCEA".
- BM25 finds *exact words*, so it catches acronyms, clause numbers and defined terms, but has no
  idea that "cap" and "limit" are related.
- Fusion combines both ranked lists without having to compare their incompatible scores.
- The cross-encoder is slower but much more precise: it reads the question and a chunk *together*
  instead of comparing two separately-made embeddings, so it re-orders the shortlist.
- Parent expansion hands the model the complete clause, not a 900-character fragment of it.
"""

from __future__ import annotations

import logging
import math
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict
from rank_bm25 import BM25Okapi

from app.core.config import Settings
from app.core.text import tokenize
from app.core.tracing import traced
from app.services.chunking import Chunk, embedding_text
from app.services.store import ClauseStore

log = logging.getLogger(__name__)

Mode = Literal["vector", "hybrid"]


# --------------------------------------------------------------------------- options & results
@dataclass(frozen=True)
class Filters:
    contract_id: str | None = None
    vendor: str | None = None
    doc_type: str | None = None

    def as_kwargs(self) -> dict:
        return {"contract_id": self.contract_id, "vendor": self.vendor, "doc_type": self.doc_type}


@dataclass(frozen=True)
class RetrievalOptions:
    mode: Mode = "hybrid"
    rerank: bool = True
    multi_query: bool = False
    parent: bool = True
    k: int = 5
    fetch_k: int = 20
    filters: Filters = Filters()

    @classmethod
    def from_settings(cls, s: Settings, **overrides) -> RetrievalOptions:
        base = cls(
            mode=s.retrieval_mode,
            rerank=s.reranker != "none",
            multi_query=s.multi_query,
            parent=s.parent_expansion,
            k=s.retrieval_k,
            fetch_k=s.retrieval_fetch_k,
        )
        return replace(base, **{k: v for k, v in overrides.items() if v is not None})


@dataclass
class Candidate:
    chunk: Chunk
    vector_score: float | None = None  # cosine similarity (best over all queries)
    bm25_score: float | None = None  # raw BM25 score (best over all queries)
    fused: float = 0.0  # weighted RRF score
    rerank_score: float | None = None
    parent_chunk_ids: list[str] = field(default_factory=list)


@dataclass
class RetrievalResult:
    docs: list[Document]
    queries: list[str]
    candidates_considered: int


# --------------------------------------------------------------------------- fusion
def weighted_rrf(ranked_lists: list[tuple[float, list[str]]], k: int = 60) -> dict[str, float]:
    """Weighted Reciprocal Rank Fusion: score(d) = sum over lists of weight / (k + rank(d)).

    Only ranks matter, never raw scores - which is why a cosine similarity (0..1) and a BM25 score
    (0..30+) can be combined at all. A document ranked well by *several* lists beats one ranked
    first by a single list. `k` (60 by convention) damps the advantage of the very top ranks.
    This is the same algorithm LangChain's EnsembleRetriever uses.
    """
    scores: dict[str, float] = {}
    for weight, ids in ranked_lists:
        for rank, doc_id in enumerate(ids, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + weight / (k + rank)
    return scores


# --------------------------------------------------------------------------- BM25
class LuceneBM25(BM25Okapi):
    """BM25 with Lucene's IDF: log(1 + (N - n + 0.5) / (n + 0.5)), always positive.

    The textbook Okapi IDF is zero (or negative) for a word found in half the documents or more.
    With a small, filtered corpus - one vendor's 15 chunks - that silently zeroes out exactly the
    words you searched for. Lucene/Elasticsearch use this variant for the same reason.
    """

    def _calc_idf(self, nd: dict) -> None:
        for word, freq in nd.items():
            self.idf[word] = math.log(1 + (self.corpus_size - freq + 0.5) / (freq + 0.5))


class BM25Index:
    """Keyword index over the *contextual* chunk text (same header the embeddings see)."""

    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        self._bm25 = LuceneBM25([tokenize(embedding_text(c)) for c in chunks]) if chunks else None

    def search(self, query: str, k: int) -> list[tuple[Chunk, float]]:
        if self._bm25 is None:
            return []
        tokens = tokenize(query)
        if not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        ranked = sorted(zip(self.chunks, scores, strict=True), key=lambda x: x[1], reverse=True)
        return [(c, float(s)) for c, s in ranked[:k] if s > 0]


class BM25Cache:
    """Builds an index per filter set, rebuilt only when the corpus version changes."""

    def __init__(self, store: ClauseStore, max_entries: int = 16) -> None:
        self.store = store
        self.max_entries = max_entries
        self._cache: OrderedDict[tuple, BM25Index] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, filters: Filters) -> BM25Index:
        key = (self.store.corpus_version(), filters)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        index = BM25Index(self.store.current_corpus(**filters.as_kwargs()))
        with self._lock:
            self._cache[key] = index
            while len(self._cache) > self.max_entries:
                self._cache.popitem(last=False)
        return index


# --------------------------------------------------------------------------- reranking
class Reranker(Protocol):
    name: str

    def score(self, query: str, texts: list[str]) -> list[float]: ...


class NoReranker:
    name = "none"

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [0.0] * len(texts)


class CrossEncoderReranker:
    """sentence-transformers cross-encoder (MS MARCO MiniLM). Loaded lazily, CPU is fine."""

    def __init__(self, model_name: str) -> None:
        self.name = model_name
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                try:
                    from sentence_transformers import CrossEncoder
                except ImportError as e:  # pragma: no cover - depends on install
                    raise RuntimeError(
                        "RERANKER=cross_encoder needs the 'rerank' extra: "
                        'pip install -e "backend[rerank]" (or set RERANKER=none)'
                    ) from e
                self._model = CrossEncoder(self.name)
        return self._model

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        return [float(s) for s in self._load().predict([(query, t) for t in texts])]


def build_reranker(settings: Settings) -> Reranker:
    if settings.reranker == "cross_encoder":
        return CrossEncoderReranker(settings.reranker_model)
    return NoReranker()


# --------------------------------------------------------------------------- pipeline
QueryGenerator = Callable[[str], list[str]]


class RetrievalPipeline:
    def __init__(
        self,
        store: ClauseStore,
        embeddings: Embeddings,
        settings: Settings,
        reranker: Reranker | None = None,
        query_generator: QueryGenerator | None = None,
    ) -> None:
        self.store = store
        self.embeddings = embeddings
        self.settings = settings
        self.reranker = reranker or NoReranker()
        self.query_generator = query_generator
        self.bm25 = BM25Cache(store)

    @traced("retrieve", run_type="retriever")
    def retrieve(self, question: str, opts: RetrievalOptions) -> RetrievalResult:
        queries = [question]
        if opts.multi_query and self.query_generator is not None:
            queries += [q for q in self.query_generator(question) if q.strip() and q != question]

        candidates: dict[str, Candidate] = {}
        ranked_lists: list[tuple[float, list[str]]] = []
        per_query = 1.0 / len(queries)
        vec_w = self.settings.vector_weight if opts.mode == "hybrid" else 1.0
        bm25_w = self.settings.bm25_weight

        for q in queries:
            hits = self.store.search(
                self.embeddings.embed_query(q), opts.fetch_k, **opts.filters.as_kwargs()
            )
            ids = []
            for h in hits:
                c = candidates.setdefault(h.chunk.id, Candidate(h.chunk))
                c.vector_score = max(c.vector_score or -1.0, h.score)
                ids.append(h.chunk.id)
            ranked_lists.append((vec_w * per_query, ids))

            if opts.mode == "hybrid":
                ids = []
                for chunk, score in self.bm25.get(opts.filters).search(q, opts.fetch_k):
                    c = candidates.setdefault(chunk.id, Candidate(chunk))
                    c.bm25_score = max(c.bm25_score or 0.0, score)
                    ids.append(chunk.id)
                ranked_lists.append((bm25_w * per_query, ids))

        fused = weighted_rrf(ranked_lists, k=self.settings.rrf_k)
        for cid, score in fused.items():
            candidates[cid].fused = score
        shortlist = sorted(
            (c for c in candidates.values() if self._relevant(c)),
            key=lambda c: c.fused,
            reverse=True,
        )

        if opts.rerank and shortlist and not isinstance(self.reranker, NoReranker):
            # Rerank *every* candidate, not just the fused top-N: a chunk that only one
            # retriever found sits low in the fused order and would be cut before the
            # cross-encoder could see it. At <= 2 x fetch_k pairs this costs well under a second.
            # Score the *contextual* text (header + chunk), like BM25 and the embeddings: a bare
            # "Governing Law" clause never names its vendor, so without the header the reranker
            # would rank another contract's identical clause just as high.
            scores = self.reranker.score(question, [embedding_text(c.chunk) for c in shortlist])
            for c, s in zip(shortlist, scores, strict=True):
                c.rerank_score = s
            shortlist.sort(key=lambda c: c.rerank_score, reverse=True)

        top = shortlist[: opts.k]
        if opts.parent:
            top = self._expand_to_parents(top)
        return RetrievalResult(
            docs=[_to_document(c) for c in top],
            queries=queries,
            candidates_considered=len(candidates),
        )

    def _relevant(self, c: Candidate) -> bool:
        """Retrieval guard: a chunk must be semantically close OR share a keyword with the query."""
        if c.bm25_score:
            return True
        return (c.vector_score or 0.0) >= self.settings.min_relevance

    def _expand_to_parents(self, top: list[Candidate]) -> list[Candidate]:
        """Replace each hit with its whole clause; merge hits from the same clause."""
        seen: dict[tuple[str, str], Candidate] = {}
        out: list[Candidate] = []
        for c in top:
            key = (c.chunk.contract_id, c.chunk.clause_key)
            if key in seen:
                continue
            siblings = self.store.clause_chunks(*key)
            if len(siblings) <= 1:
                parent = replace(c, parent_chunk_ids=[c.chunk.id])
            else:
                merged = replace(
                    c.chunk,
                    content=_merge_overlapping([s.content for s in siblings]),
                )
                parent = replace(c, chunk=merged, parent_chunk_ids=[s.id for s in siblings])
            seen[key] = parent
            out.append(parent)
        return out


def _merge_overlapping(pieces: list[str]) -> str:
    """Join consecutive chunks, dropping the overlap the splitter repeated between them."""
    merged = pieces[0]
    for piece in pieces[1:]:
        overlap = 0
        for size in range(min(len(merged), len(piece)), 0, -1):
            if merged.endswith(piece[:size]):
                overlap = size
                break
        merged += piece[overlap:] if overlap else "\n" + piece
    return merged


def _to_document(c: Candidate) -> Document:
    return Document(
        page_content=c.chunk.content,
        metadata={
            **c.chunk.metadata,
            "chunk_id": c.chunk.id,
            "contract_id": c.chunk.contract_id,
            "version": c.chunk.version,
            "clause_heading": c.chunk.clause_heading,
            "clause_key": c.chunk.clause_key,
            "score": round(c.vector_score, 4) if c.vector_score is not None else None,
            "bm25": round(c.bm25_score, 3) if c.bm25_score is not None else None,
            "fused": round(c.fused, 5),
            "rerank": round(c.rerank_score, 3) if c.rerank_score is not None else None,
            "parent_chunk_ids": c.parent_chunk_ids or [c.chunk.id],
        },
    )


class AdvancedRetriever(BaseRetriever):
    """The pipeline as a LangChain retriever, so LCEL chains use it like any other."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    pipeline: RetrievalPipeline
    options: RetrievalOptions

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        return self.pipeline.retrieve(query, self.options).docs
