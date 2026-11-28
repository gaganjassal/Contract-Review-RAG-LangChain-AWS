"""/ask and /compare - one question in, a cited (and verified) answer out."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.agents.rag_chain import build_rag_chain, pipeline_fetcher
from app.api.deps import Services, get_services
from app.core.auth import current_user
from app.core.tracing import traced
from app.services.retrieval import Filters, RetrievalOptions

router = APIRouter(tags=["ask"], dependencies=[Depends(current_user)])


class RetrievalControls(BaseModel):
    """Per-request overrides of the .env defaults - handy for comparing pipelines."""

    k: int | None = Field(default=None, ge=1, le=20)
    mode: Literal["vector", "hybrid"] | None = None
    rerank: bool | None = None
    multi_query: bool | None = None
    parent: bool | None = None
    verify: bool | None = None
    contract_id: str | None = None
    vendor: str | None = None
    doc_type: str | None = None

    def options(self, svc: Services) -> RetrievalOptions:
        rerank = self.rerank if svc.settings.reranker != "none" else False
        return RetrievalOptions.from_settings(
            svc.settings,
            k=self.k,
            mode=self.mode,
            rerank=rerank,
            multi_query=self.multi_query,
            parent=self.parent,
            filters=Filters(self.contract_id, self.vendor, self.doc_type),
        )

    def verify_enabled(self, svc: Services) -> bool:
        return svc.settings.verify_answers if self.verify is None else self.verify


class AskRequest(RetrievalControls):
    question: str = Field(min_length=3, max_length=2000)


class CompareRequest(RetrievalControls):
    question: str = Field(min_length=3, max_length=2000)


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
    skill: dict
    verification: dict
    sub_questions: list[dict]
    queries: list[str]
    retrieved: list[dict]
    usage: dict


@traced("answer_question")
def _run(req: RetrievalControls, question: str, svc: Services, decomposition: str) -> dict:
    fetch = pipeline_fetcher(svc.pipeline, req.options(svc), svc.llm, decomposition=decomposition)
    chain = build_rag_chain(
        fetch, svc.llm, system=svc.system, verify=req.verify_enabled(svc), doc_type=req.doc_type
    )
    return chain.invoke({"question": question})


@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, svc: Services = Depends(get_services)) -> dict:
    """Comparison questions ("compare X and Y...") are decomposed automatically."""
    return _run(req, req.question, svc, decomposition="auto")


@router.post("/compare", response_model=AskResponse)
def compare(req: CompareRequest, svc: Services = Depends(get_services)) -> dict:
    """Always decompose: one focused retrieval per (party, topic), then a comparison table."""
    return _run(req, req.question, svc, decomposition="always")
