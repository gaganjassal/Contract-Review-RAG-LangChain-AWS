"""Cited RAG chain in LCEL.

    {"question"}
        -> RunnableParallel(context = retriever, question = passthrough)
        -> RunnablePassthrough.assign(answer = guarded generate)
        -> finalize (parse [doc N] citations, detect refusals)

Two hallucination guards:
1. Retrieval guard - if no chunk clears MIN_RELEVANCE, we refuse *without calling the LLM*.
2. Prompt guard    - the model must reply NOT_IN_CONTEXT when the excerpts don't answer the
                     question; an answer with no valid citation is also treated as a refusal.
"""

from __future__ import annotations

from operator import itemgetter

from langchain_core.documents import Document
from langchain_core.prompts import PromptTemplate
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import Runnable, RunnableLambda, RunnableParallel, RunnablePassthrough

from app.core.llm import AnswerLLM
from app.services.citations import (
    REFUSAL_MESSAGE,
    REFUSAL_SENTINEL,
    is_refusal,
    resolve_citations,
)

SYSTEM_PROMPT = f"""You are ContractReview, a contract analyst for the legal team of Corvane
Industries. Answer questions using ONLY the numbered contract excerpts you are given.

Rules:
- Cite every factual statement with the excerpt it came from, written exactly as [doc N].
  Use several citations when several excerpts support a statement, e.g. [doc 1][doc 3].
- Quote exact figures, notice periods and jurisdictions as they appear in the excerpt.
- Name the contract ID and clause when you state a term.
- If the excerpts do not contain the answer, reply with exactly {REFUSAL_SENTINEL} and nothing
  else. Do not use outside knowledge and do not guess.
- Be concise: a short direct answer, then the supporting detail."""

USER_TEMPLATE = PromptTemplate.from_template(
    "Contract excerpts:\n\n{context}\n\nQuestion: {question}"
)


def format_context(docs: list[Document]) -> str:
    blocks = []
    for i, d in enumerate(docs, 1):
        m = d.metadata
        blocks.append(
            f"[doc {i}] contract={m['contract_id']} version=v{m['version']} "
            f'vendor={m.get("vendor")} clause="{m["clause_heading"]}"\n{d.page_content}'
        )
    return "\n\n---\n\n".join(blocks)


def build_rag_chain(retriever: BaseRetriever, llm: AnswerLLM) -> Runnable:
    def generate(inputs: dict) -> str:
        if not inputs["context"]:
            return REFUSAL_SENTINEL  # retrieval guard: nothing relevant, skip the LLM call
        user = USER_TEMPLATE.format(
            context=format_context(inputs["context"]), question=inputs["question"]
        )
        return llm.generate(SYSTEM_PROMPT, user)

    def finalize(inputs: dict) -> dict:
        answer, context = inputs["answer"], inputs["context"]
        citations, invalid = resolve_citations(answer, context)
        refused = is_refusal(answer) or not citations
        return {
            "question": inputs["question"],
            "answer": REFUSAL_MESSAGE if refused else answer,
            "refused": refused,
            "citations": [] if refused else citations,
            "invalid_citations": invalid,
            "retrieved": [
                {
                    "chunk_id": d.metadata["chunk_id"],
                    "score": d.metadata.get("score"),
                    "clause_heading": d.metadata["clause_heading"],
                }
                for d in context
            ],
        }

    return (
        RunnableParallel(
            context=itemgetter("question") | retriever, question=itemgetter("question")
        )
        | RunnablePassthrough.assign(answer=RunnableLambda(generate))
        | RunnableLambda(finalize)
    )
