"""LangChain retriever over the versioned clause store.

Being a `BaseRetriever` makes it a Runnable, so it drops straight into an LCEL chain
(`question | retriever`) and Phase 2 can wrap it in EnsembleRetriever / MultiQueryRetriever.
"""

from __future__ import annotations

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict

from app.services.store import ClauseStore


class ClauseRetriever(BaseRetriever):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    store: ClauseStore
    embeddings: Embeddings
    k: int = 5
    min_relevance: float = 0.0
    contract_id: str | None = None
    vendor: str | None = None
    doc_type: str | None = None

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        hits = self.store.search(
            self.embeddings.embed_query(query),
            self.k,
            contract_id=self.contract_id,
            vendor=self.vendor,
            doc_type=self.doc_type,
        )
        return [
            Document(
                page_content=h.chunk.content,
                metadata={
                    **h.chunk.metadata,
                    "chunk_id": h.chunk.id,
                    "contract_id": h.chunk.contract_id,
                    "version": h.chunk.version,
                    "clause_heading": h.chunk.clause_heading,
                    "score": round(h.score, 4),
                },
            )
            for h in hits
            if h.score >= self.min_relevance
        ]
