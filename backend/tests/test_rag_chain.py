"""The LCEL chain with a stub retriever and a scripted LLM - no database, no API keys."""

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from app.agents.prompts import RULES, build_system
from app.agents.rag_chain import build_rag_chain, retriever_fetcher
from app.core.llm import FakeLLM
from app.services.citations import REFUSAL_MESSAGE

SYSTEM = build_system("PLAYBOOK TEXT")


class StubRetriever(BaseRetriever):
    docs: list[Document] = []

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        return self.docs


INDEMNITY = Document(
    page_content="## 8. Indemnification\n\nSupplier's indemnity is capped at USD 2,000,000.",
    metadata={
        "chunk_id": "MSA-NORTHWIND-001::v1::c9",
        "contract_id": "MSA-NORTHWIND-001",
        "version": 1,
        "vendor": "Northwind Analytics Ltd.",
        "clause_heading": "8. Indemnification",
        "score": 0.82,
    },
)


def _chain(llm, docs, verify=False):
    return build_rag_chain(
        retriever_fetcher(StubRetriever(docs=docs)), llm, system=SYSTEM, verify=verify
    )


def test_cited_answer_maps_to_chunk_ids():
    llm = FakeLLM(lambda s, u: "The cap is USD 2,000,000 (MSA-NORTHWIND-001, clause 8) [doc 1].")
    out = _chain(llm, [INDEMNITY]).invoke({"question": "What is Northwind's indemnity cap?"})
    assert out["refused"] is False
    assert [c["chunk_id"] for c in out["citations"]] == ["MSA-NORTHWIND-001::v1::c9"]
    system, user = llm.calls[0]
    assert system.startswith(RULES) and "PLAYBOOK TEXT" in system
    assert "[doc 1] contract=MSA-NORTHWIND-001 version=v1" in user
    assert "Skill pack: Master services agreements" in user  # "indemnity" routes to the MSA pack
    assert "What is Northwind's indemnity cap?" in user


def test_system_prompt_is_cache_friendly():
    """Only the frozen prefix (rules + playbook) is in `system`; breakpoint on the last block."""
    assert [b.get("cache_control") for b in SYSTEM] == [None, {"type": "ephemeral"}]
    assert "Skill pack" not in "".join(b["text"] for b in SYSTEM)


def test_out_of_corpus_question_is_refused_without_calling_the_llm():
    llm = FakeLLM()
    out = _chain(llm, []).invoke({"question": "What is the capital of Peru?"})
    assert out["refused"] is True
    assert out["answer"] == REFUSAL_MESSAGE
    assert out["citations"] == []
    assert llm.calls == []


def test_model_sentinel_becomes_a_refusal():
    llm = FakeLLM(lambda s, u: "NOT_IN_CONTEXT")
    out = _chain(llm, [INDEMNITY]).invoke({"question": "Who is the CEO of Northwind?"})
    assert out["refused"] is True
    assert out["citations"] == []


def test_uncited_answer_is_treated_as_a_refusal():
    llm = FakeLLM(lambda s, u: "The cap is probably about two million.")
    out = _chain(llm, [INDEMNITY]).invoke({"question": "Cap?"})
    assert out["refused"] is True


def test_hallucinated_citation_number_is_flagged():
    llm = FakeLLM(lambda s, u: "Cap is USD 2,000,000 [doc 1]; see also [doc 4].")
    out = _chain(llm, [INDEMNITY]).invoke({"question": "Cap?"})
    assert out["refused"] is False
    assert out["invalid_citations"] == [4]


def test_chain_reports_skill_and_verification():
    llm = FakeLLM(lambda s, u: "Cap is USD 2,000,000 [doc 1].")
    out = _chain(llm, [INDEMNITY], verify=True).invoke({"question": "indemnity cap?"})
    assert out["skill"] == {"name": "MSA", "method": "keyword"}
    assert out["verification"]["checked"] is True
