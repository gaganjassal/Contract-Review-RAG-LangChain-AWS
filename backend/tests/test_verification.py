"""Chain-of-Verification with scripted extract / verify / revise steps."""

from langchain_core.documents import Document

from app.agents.verification import verify_answer
from app.core.llm import FakeLLM

DOCS = [
    Document(
        page_content="## 8. Indemnification\n\nIndemnity is capped at USD 2,000,000.",
        metadata={
            "chunk_id": "MSA-NORTHWIND-001::v1::c8",
            "contract_id": "MSA-NORTHWIND-001",
            "version": 1,
            "vendor": "Northwind",
            "clause_heading": "8. Indemnification",
        },
    ),
    Document(
        page_content="## 12. Governing Law\n\nGoverned by the laws of the State of New York.",
        metadata={
            "chunk_id": "MSA-NORTHWIND-001::v1::c12",
            "contract_id": "MSA-NORTHWIND-001",
            "version": 1,
            "vendor": "Northwind",
            "clause_heading": "12. Governing Law",
        },
    ),
]

DRAFT = (
    "The indemnity cap is USD 9,000,000 [doc 1]. The agreement is governed by New York law [doc 2]."
)


def _llm(verdicts, revised="The agreement is governed by New York law [doc 2]."):
    return FakeLLM(
        responder=lambda s, u: revised,
        json_responders={
            "extract_claims": lambda s, u: {
                "claims": [
                    {"claim": "The indemnity cap is USD 9,000,000", "docs": [1]},
                    {"claim": "Governed by New York law", "docs": [2]},
                ]
            },
            "verify_claims": lambda s, u: {"verdicts": verdicts},
        },
    )


def test_cove_drops_an_injected_false_claim():
    llm = _llm(
        [
            {"index": 1, "supported": False, "reason": "excerpt says USD 2,000,000"},
            {"index": 2, "supported": True, "reason": "matches clause 12"},
        ]
    )
    report = verify_answer(llm, DRAFT, DOCS)
    assert report.checked and report.revised
    assert "9,000,000" not in report.answer
    assert "[doc 2]" in report.answer
    assert [c.supported for c in report.claims] == [False, True]
    # The revise step saw the excerpts, the draft and the reason for the failure.
    _, revise_prompt = llm.calls[0]
    assert "USD 2,000,000" in revise_prompt and "excerpt says USD 2,000,000" in revise_prompt


def test_cove_leaves_a_fully_supported_answer_alone():
    llm = _llm(
        [
            {"index": 1, "supported": True, "reason": "ok"},
            {"index": 2, "supported": True, "reason": "ok"},
        ]
    )
    report = verify_answer(llm, DRAFT, DOCS)
    assert report.checked and not report.revised
    assert report.answer == DRAFT
    assert llm.calls == []  # no revise call when nothing failed


def test_claim_citing_a_missing_excerpt_is_unsupported():
    llm = FakeLLM(
        responder=lambda s, u: "Governed by New York law [doc 2].",
        json_responders={
            "extract_claims": lambda s, u: {"claims": [{"claim": "Cap is 2M", "docs": [7]}]},
            "verify_claims": lambda s, u: {
                "verdicts": [{"index": 1, "supported": True, "reason": "?"}]
            },
        },
    )
    report = verify_answer(llm, "Cap is 2M [doc 7].", DOCS)
    assert report.unsupported
    assert report.unsupported[0].reason == "cites an excerpt that does not exist"


def test_uncited_inference_is_judged_against_all_excerpts_not_auto_failed():
    """'Clause 9 lists no data-protection carve-out' cites nothing but can still be right."""
    seen = {}

    def verify(system, user):
        seen["user"] = user
        return {"verdicts": [{"index": 1, "supported": True, "reason": "clause lists none"}]}

    llm = FakeLLM(
        json_responders={
            "extract_claims": lambda s, u: {
                "claims": [{"claim": "Clause 12 has no carve-out", "docs": []}]
            },
            "verify_claims": verify,
        }
    )
    report = verify_answer(llm, "Governed by New York law [doc 2]; no carve-out.", DOCS)
    assert report.unsupported == []
    assert "nothing - check all" in seen["user"]


def test_verifier_knows_corvane_is_the_customer():
    from app.agents.verification import VERIFY_SYSTEM

    assert "'Corvane', 'Customer' and 'the Company' name the same party" in VERIFY_SYSTEM


def test_answers_without_citations_are_not_checked():
    report = verify_answer(FakeLLM(), "NOT_IN_CONTEXT", DOCS)
    assert report.checked is False
