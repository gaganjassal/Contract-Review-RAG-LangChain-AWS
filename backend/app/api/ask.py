"""/ask - one question in, a cited answer out."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.agents.rag_chain import build_rag_chain
from app.api.deps import Services, get_services
from app.services.retriever import ClauseRetriever

router = APIRouter(tags=["ask"])


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    k: int | None = Field(default=None, ge=1, le=20)
    contract_id: str | None = None
    vendor: str | None = None
    doc_type: str | None = None


class Citation(BaseModel):
    n: int
    chunk_id: str
    contract_id: str
    version: int
    vendor: str | None
    clause_heading: str
    score: float | None
    snippet: str


class AskResponse(BaseModel):
    question: str
    answer: str
    refused: bool
    citations: list[Citation]
    invalid_citations: list[int]
    retrieved: list[dict]


@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, svc: Services = Depends(get_services)) -> dict:
    retriever = ClauseRetriever(
        store=svc.store,
        embeddings=svc.embeddings,
        k=req.k or svc.settings.retrieval_k,
        min_relevance=svc.settings.min_relevance,
        contract_id=req.contract_id,
        vendor=req.vendor,
        doc_type=req.doc_type,
    )
    chain = build_rag_chain(retriever, svc.llm)
    return chain.invoke({"question": req.question})
