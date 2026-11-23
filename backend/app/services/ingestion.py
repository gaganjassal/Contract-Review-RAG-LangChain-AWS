"""Ingestion service: file -> parse -> chunk -> embed -> versioned store."""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.embeddings import Embeddings

from app.core.config import Settings
from app.core.tracing import traced
from app.services.chunking import (
    amendment_clauses,
    chunk_clauses,
    clause_key,
    embedding_text,
    plan_amendment,
    split_clauses,
)
from app.services.loaders import ParsedDocument, load_bytes
from app.services.store import ClauseStore, ContractNotFound


@dataclass
class IngestResult:
    contract_id: str
    version: int
    kind: str
    chunks_added: int
    chunks_superseded: int
    changed_clauses: list[str]


class AmendmentError(ValueError):
    pass


CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


def content_type_for(filename: str) -> str:
    from pathlib import Path

    return CONTENT_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")


class IngestionService:
    def __init__(self, store: ClauseStore, embeddings: Embeddings, settings: Settings) -> None:
        self.store = store
        self.embeddings = embeddings
        self.settings = settings

    @traced("ingest_file")
    def ingest_file(
        self, filename: str, data: bytes, overrides: dict[str, str] | None = None
    ) -> IngestResult:
        doc = load_bytes(filename, data, overrides)
        result = self.ingest_amendment(doc) if doc.is_amendment else self.ingest_original(doc)
        self.store.save_file(
            result.contract_id, result.version, doc.source, content_type_for(doc.source), data
        )
        return result

    def _base_meta(self, doc: ParsedDocument, contract: dict | None = None) -> dict:
        src = contract or doc.meta
        return {
            "contract_id": doc.target_contract_id,
            "vendor": src.get("vendor", "Unknown"),
            "doc_type": src.get("doc_type", "UNKNOWN"),
            "title": (contract or {}).get("title", doc.title),
            "source": doc.source,
        }

    def ingest_original(self, doc: ParsedDocument) -> IngestResult:
        cid = doc.meta["contract_id"]
        chunks = chunk_clauses(
            split_clauses(doc.markdown),
            contract_id=cid,
            version=1,
            base_metadata=self._base_meta(doc),
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
        )
        vectors = self.embeddings.embed_documents([embedding_text(c) for c in chunks])
        self.store.upsert_original(
            contract_id=cid,
            title=doc.title,
            vendor=doc.meta["vendor"],
            doc_type=doc.meta["doc_type"],
            effective_date=doc.meta.get("effective_date"),
            source=doc.source,
            chunks=chunks,
            vectors=vectors,
        )
        return IngestResult(cid, 1, "original", len(chunks), 0, [])

    def ingest_amendment(self, doc: ParsedDocument) -> IngestResult:
        cid = doc.target_contract_id
        contract = self.store.get_contract(cid)
        if contract is None:
            raise ContractNotFound(cid)
        clauses = amendment_clauses(doc.markdown)
        if not clauses:
            raise AmendmentError("Amendment has no numbered clauses to replace")

        current = self.store.current_chunks(cid)
        known = {c.clause_key for c in current}
        unknown = [h for h, _ in clauses if clause_key(h) not in known]
        if unknown:
            raise AmendmentError(f"Amendment refers to clauses not in {cid}: {unknown}")

        version = contract["current_version"] + 1
        superseded = plan_amendment(current, clauses)
        chunks = chunk_clauses(
            clauses,
            contract_id=cid,
            version=version,
            base_metadata={
                **self._base_meta(doc, contract),
                "amendment_id": doc.meta.get("amendment_id"),
            },
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
        )
        vectors = self.embeddings.embed_documents([embedding_text(c) for c in chunks])
        changed = [h for h, _ in clauses]
        self.store.apply_amendment(
            contract_id=cid,
            version=version,
            amendment_id=doc.meta.get("amendment_id"),
            source=doc.source,
            superseded_ids=superseded,
            changed_clauses=changed,
            chunks=chunks,
            vectors=vectors,
        )
        return IngestResult(cid, version, "amendment", len(chunks), len(superseded), changed)
