"""Cited RAG chain in LCEL, used by /ask and /compare.

    {"question"}
      -> RunnableParallel(retrieved = fetch(question), question = passthrough)
            fetch = advanced pipeline; comparison questions are decomposed first
      -> assign(skill = route_skill)          one skill pack, chosen per question
      -> assign(draft = generate)             Claude, with the cached system prefix
      -> assign(verification = CoVe)          check each claim against its cited excerpt
      -> finalize                             citations, refusal decision, usage

Hallucination guards (in order):
1. Retrieval guard - nothing relevant retrieved -> refuse without calling the LLM.
2. Prompt guard    - the model replies NOT_IN_CONTEXT when the excerpts don't answer it.
3. Citation guard  - an answer with no valid [doc N] citation is treated as a refusal.
4. CoVe            - claims the cited excerpts don't support are corrected or removed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from operator import itemgetter

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import Runnable, RunnableLambda, RunnableParallel, RunnablePassthrough

from app.agents.prompts import build_user
from app.agents.query import decompose, is_comparison
from app.agents.skills import Skill, SkillChoice, route_skill
from app.agents.verification import VerificationReport, verify_answer
from app.core.llm import AnswerLLM, LLMReply, System, Usage
from app.core.usage import TokenBudgetExceeded
from app.services.citations import (
    REFUSAL_MESSAGE,
    REFUSAL_SENTINEL,
    is_refusal,
    resolve_citations,
)
from app.services.retrieval import RetrievalOptions, RetrievalPipeline

Fetcher = Callable[[str], dict]
log = logging.getLogger(__name__)

COMPARISON_NOTE = (
    "This is a comparison question. It was split into these sub-questions to find the "
    "excerpts:\n{subs}\nAnswer with a short Markdown table (one row per party or document, one "
    "column per topic, a citation in every cell), then one or two sentences on the key "
    "difference. If a party's excerpt is missing, say so in its row."
)


def retriever_fetcher(retriever: BaseRetriever) -> Fetcher:
    """Wrap any LangChain retriever (handy for tests and simple setups)."""
    return lambda q: {"docs": retriever.invoke(q), "queries": [q], "sub_questions": []}


def pipeline_fetcher(
    pipeline: RetrievalPipeline,
    opts: RetrievalOptions,
    llm: AnswerLLM,
    *,
    decomposition: str = "auto",  # auto | always | never
) -> Fetcher:
    def fetch(question: str) -> dict:
        wants = decomposition == "always" or (decomposition == "auto" and is_comparison(question))
        if wants:
            try:
                subs = decompose(llm, question)
            except TokenBudgetExceeded:
                raise  # the run is out of budget - stop, don't silently degrade
            except Exception:  # a failed helper call must not fail the question
                log.warning("decomposition failed; using a single search", exc_info=True)
                subs = []
            if len(subs) >= 2:
                per_sub = max(2, min(opts.k, 4))
                queries: list[str] = []
                per_sub_docs: list[list[Document]] = []
                for s in subs:
                    sub_opts = replace(
                        opts,
                        k=per_sub,
                        filters=replace(opts.filters, vendor=s.vendor or opts.filters.vendor),
                    )
                    result = pipeline.retrieve(s.question, sub_opts)
                    if not result.docs and s.vendor:
                        # The decomposer's vendor name matched nothing: search unfiltered.
                        result = pipeline.retrieve(
                            s.question, replace(sub_opts, filters=opts.filters)
                        )
                    queries += result.queries
                    per_sub_docs.append(result.docs)
                # Interleave (1st of each sub-question, then 2nd, ...) so every party's best
                # clause is near the top, instead of party A's whole list before party B's.
                docs: list[Document] = []
                seen: set[str] = set()
                for rank in range(per_sub):
                    for sub_docs in per_sub_docs:
                        if rank < len(sub_docs) and sub_docs[rank].metadata["chunk_id"] not in seen:
                            seen.add(sub_docs[rank].metadata["chunk_id"])
                            docs.append(sub_docs[rank])
                return {
                    "docs": docs[:12],
                    "queries": queries,
                    "sub_questions": [s.__dict__ for s in subs],
                }
        result = pipeline.retrieve(question, opts)
        return {"docs": result.docs, "queries": result.queries, "sub_questions": []}

    return fetch


def build_rag_chain(
    fetch: Fetcher,
    llm: AnswerLLM,
    *,
    system: System,
    verify: bool = True,
    doc_type: str | None = None,
    skill_override: Skill | None = None,  # evaluation: force a pack (e.g. GENERAL for A/B)
) -> Runnable:
    def pick_skill(x: dict):
        if skill_override is not None:
            return SkillChoice(skill_override, "override")
        return route_skill(x["question"], llm, doc_type)

    def generate(x: dict) -> LLMReply:
        docs = x["retrieved"]["docs"]
        if not docs:
            return LLMReply(REFUSAL_SENTINEL)  # retrieval guard: skip the LLM call
        subs = x["retrieved"]["sub_questions"]
        extra = ""
        if subs:
            extra = COMPARISON_NOTE.format(subs="\n".join(f"- {s['question']}" for s in subs))
        user = build_user(x["question"], docs, x["skill"].skill.render(), extra)
        return llm.generate(system, user, task="answer")

    def check(x: dict) -> VerificationReport:
        draft = x["draft"].text
        if not verify or is_refusal(draft):
            return VerificationReport(checked=False, answer=draft)
        return verify_answer(llm, draft, x["retrieved"]["docs"])

    def finalize(x: dict) -> dict:
        docs = x["retrieved"]["docs"]
        report: VerificationReport = x["verification"]
        answer = report.answer
        citations, invalid = resolve_citations(answer, docs)
        refused = is_refusal(answer) or not citations
        usage = Usage().add(x["draft"].usage).add(report.usage)
        return {
            "question": x["question"],
            "answer": REFUSAL_MESSAGE if refused else answer,
            "refused": refused,
            "citations": [] if refused else citations,
            "invalid_citations": invalid,
            "skill": {"name": x["skill"].skill.name, "method": x["skill"].method},
            "verification": report.as_dict(),
            "sub_questions": x["retrieved"]["sub_questions"],
            "queries": x["retrieved"]["queries"],
            "retrieved": [_debug(d) for d in docs],
            "usage": usage.as_dict(),
        }

    return (
        RunnableParallel(
            retrieved=itemgetter("question") | RunnableLambda(fetch),
            question=itemgetter("question"),
        )
        | RunnablePassthrough.assign(skill=RunnableLambda(pick_skill))
        | RunnablePassthrough.assign(draft=RunnableLambda(generate))
        | RunnablePassthrough.assign(verification=RunnableLambda(check))
        | RunnableLambda(finalize)
    )


def _debug(d: Document) -> dict:
    m = d.metadata
    return {
        "chunk_id": m["chunk_id"],
        "clause_heading": m["clause_heading"],
        "score": m.get("score"),
        "bm25": m.get("bm25"),
        "fused": m.get("fused"),
        "rerank": m.get("rerank"),
        "parent_chunk_ids": m.get("parent_chunk_ids"),
    }
