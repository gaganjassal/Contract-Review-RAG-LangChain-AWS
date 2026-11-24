"""Query rewriting, decomposition and skill routing with scripted LLM responses."""

import pytest

from app.agents.query import build_contextualizer, decompose, is_comparison, make_query_generator
from app.agents.skills import SKILLS, route_skill
from app.core.llm import FakeLLM

# --------------------------------------------------------------------------- decomposition


def test_comparison_questions_are_detected():
    assert is_comparison("Compare the indemnity caps of Northwind and Skylark")
    assert is_comparison("How does Skylark's termination notice differ from Ironbridge's?")
    assert is_comparison("Northwind vs Tidewater on data breach notice")
    # Found by the live eval: a choice between two named options, with no "compare" word.
    assert is_comparison("Which NDA lasts longer, Skylark's or Copperline's?")
    assert is_comparison("Is the Lumen cap higher or lower than Redmaple's?")
    assert not is_comparison("What is the indemnity cap in the Northwind MSA?")
    assert not is_comparison("Which contract has escrow deposit reference 3165?")
    assert not is_comparison("Can we terminate for convenience, or only for breach?")


def test_decomposition_produces_one_sub_question_per_party_and_topic():
    llm = FakeLLM(
        json_responders={
            "decompose": lambda s, u: {
                "sub_questions": [
                    {"question": "Northwind indemnity cap?", "vendor": "Northwind"},
                    {"question": "Northwind governing law?", "vendor": "Northwind"},
                    {"question": "Skylark indemnity cap?", "vendor": "Skylark"},
                    {"question": "Skylark governing law?", "vendor": ""},
                ]
            }
        }
    )
    subs = decompose(llm, "Compare Northwind and Skylark on indemnity cap and governing law")
    assert len(subs) >= 2
    assert [s.vendor for s in subs] == ["Northwind", "Northwind", "Skylark", None]


def test_multi_query_keeps_at_most_three_paraphrases():
    llm = FakeLLM(json_responders={"multi_query": lambda s, u: {"queries": list("abcde")}})
    assert make_query_generator(llm)("q") == ["a", "b", "c"]


# --------------------------------------------------------------------------- contextualize


def test_contextualizer_skips_the_llm_without_history():
    llm = FakeLLM()
    out = build_contextualizer(llm).invoke({"question": "What is the cap?", "history": []})
    assert out == "What is the cap?"
    assert llm.json_calls == []


def test_contextualizer_rewrites_follow_ups_with_trimmed_history():
    seen = {}

    def rewrite(system, user):
        seen["user"] = user
        return {"question": "What is the Skylark MSA's governing law?"}

    llm = FakeLLM(json_responders={"contextualize": rewrite})
    history = [{"question": f"old question {i}", "answer": "x " * 400} for i in range(10)]
    history.append({"question": "Skylark termination notice?", "answer": "120 days [doc 1]."})
    out = build_contextualizer(llm, max_tokens=300).invoke(
        {"question": "and what about its governing law?", "history": history}
    )
    assert out == "What is the Skylark MSA's governing law?"
    assert "Skylark termination notice?" in seen["user"]  # most recent turn kept
    assert "old question 0" not in seen["user"]  # oldest turns trimmed away


# --------------------------------------------------------------------------- skills

FIXTURES = [
    ("How long does confidentiality survive in the Blue Harbor NDA?", "NDA", "keyword"),
    ("Is there a return of materials obligation for confidential information?", "NDA", "keyword"),
    ("Are trade secrets protected indefinitely?", "NDA", "keyword"),
    ("What is the indemnity cap with Northwind?", "MSA", "keyword"),
    ("What is the limitation of liability in the Ironbridge MSA?", "MSA", "keyword"),
    ("Which statement of work has the shortest acceptance period?", "MSA", "keyword"),
    ("Does any supplier have a SCEA escrow arrangement?", "MSA", "keyword"),
    ("What salary does the Senior Data Engineer earn?", "EMPLOYMENT", "keyword"),
    ("How long is the employee non-solicit period?", "EMPLOYMENT", "keyword"),
    ("Do any contracts allow a non-compete?", "EMPLOYMENT", "keyword"),
    # No keywords -> the LLM classifier decides (scripted here).
    ("How quickly must Skylark tell us about a breach?", "MSA", "llm"),
    ("What did Corvane agree about governing law across its deals?", "GENERAL", "llm"),
]


@pytest.mark.parametrize("question, expected, method", FIXTURES)
def test_skill_router_fixtures(question, expected, method):
    classifier = {
        "How quickly must Skylark tell us about a breach?": "MSA",
    }
    llm = FakeLLM(
        json_responders={
            "classify_skill": lambda s, u: {"skill": classifier.get(u, "GENERAL")},
        }
    )
    choice = route_skill(question, llm)
    assert (choice.skill.name, choice.method) == (expected, method)


def test_explicit_doc_type_filter_wins_and_sow_uses_the_msa_pack():
    assert route_skill("salary?", None, doc_type="NDA").skill.name == "NDA"
    assert route_skill("anything", None, doc_type="sow").skill.name == "MSA"


def test_classifier_failure_falls_back_to_general():
    def boom(s, u):
        raise RuntimeError("API down")

    choice = route_skill("hello there", FakeLLM(json_responders={"classify_skill": boom}))
    assert (choice.skill.name, choice.method) == ("GENERAL", "default")


def test_only_one_skill_pack_is_rendered():
    text = SKILLS["NDA"].render()
    assert "Non-disclosure" in text and "Master services" not in text
