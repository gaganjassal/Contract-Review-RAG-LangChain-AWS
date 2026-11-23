"""Query intelligence: rewrite the user's question into what retrieval actually needs.

- multi-query      one question -> 3 paraphrases, so a clause phrased differently is still found
- decomposition    "compare A and B on X and Y" -> one focused sub-question per (party, topic)
- contextualize    "and what about its notice period?" -> a standalone question, using recent
                   history trimmed to a token budget (client-side `trim_messages`)

All three are small structured-output calls at low effort.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, trim_messages
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.runnables import Runnable, RunnableBranch, RunnableLambda

from app.core.llm import AnswerLLM

# --------------------------------------------------------------------------- multi-query
MULTI_QUERY_SCHEMA = {
    "type": "object",
    "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
    "required": ["queries"],
    "additionalProperties": False,
}
MULTI_QUERY_SYSTEM = (
    "You help search a library of commercial contracts. Rewrite the user's question as 3 "
    "different search queries that use the wording a contract clause would use (for example "
    "'terminate for convenience' for 'get out of the contract'). Keep names and numbers. "
    "Return only the queries."
)


def make_query_generator(llm: AnswerLLM):
    def generate(question: str) -> list[str]:
        out = llm.generate_json(
            MULTI_QUERY_SYSTEM, question, MULTI_QUERY_SCHEMA, task="multi_query"
        )
        return [q for q in out.get("queries", [])[:3] if isinstance(q, str)]

    return generate


# --------------------------------------------------------------------------- decomposition
_COMPARE = re.compile(
    r"\b(compare|comparison|versus|vs\.?|differ|difference|better|worse|which (of|one))\b"
    r"|\bbetween\b.+\band\b"
    # "Which NDA lasts longer, Skylark's or Copperline's?" - a choice between named options
    r"|\bwhich\b.+\bor\b"
    r"|\b(longer|shorter|higher|lower|larger|smaller|stricter|earlier|later)\b.+\bor\b",
    re.IGNORECASE,
)


def is_comparison(question: str) -> bool:
    return bool(_COMPARE.search(question))


@dataclass
class SubQuestion:
    question: str
    vendor: str | None = None


DECOMPOSE_SCHEMA = {
    "type": "object",
    "properties": {
        "sub_questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "vendor": {"type": "string"},
                },
                "required": ["question", "vendor"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["sub_questions"],
    "additionalProperties": False,
}
DECOMPOSE_SYSTEM = (
    "Split a comparison question about contracts into simple sub-questions, one per "
    "(party, topic) pair, so each can be looked up separately. 'vendor' is the single company "
    "name the sub-question is about (a short distinctive word like 'Northwind'), or an empty "
    "string if none. Example: 'Compare the indemnity caps of Northwind and Skylark' -> "
    "[{question: 'What is the indemnity cap in the Northwind MSA?', vendor: 'Northwind'}, "
    "{question: 'What is the indemnity cap in the Skylark MSA?', vendor: 'Skylark'}]."
)


def decompose(llm: AnswerLLM, question: str) -> list[SubQuestion]:
    out = llm.generate_json(DECOMPOSE_SYSTEM, question, DECOMPOSE_SCHEMA, task="decompose")
    subs = []
    for item in out.get("sub_questions", [])[:8]:
        q = (item.get("question") or "").strip()
        if q:
            subs.append(SubQuestion(q, (item.get("vendor") or "").strip() or None))
    return subs


# --------------------------------------------------------------------------- contextualize
CONTEXTUALIZE_SCHEMA = {
    "type": "object",
    "properties": {"question": {"type": "string"}},
    "required": ["question"],
    "additionalProperties": False,
}
CONTEXTUALIZE_SYSTEM = (
    "Rewrite the user's latest message as a standalone question about the contracts, using the "
    "conversation only to resolve references like 'it', 'they', 'that clause' or 'the other "
    "vendor'. Keep it short. If it is already standalone, or it is not a question (e.g. an "
    "instruction to remember something), return it unchanged."
)


def history_to_messages(turns: list[dict]) -> list[BaseMessage]:
    msgs: list[BaseMessage] = []
    for t in turns:
        msgs.append(HumanMessage(t["question"]))
        msgs.append(AIMessage(t["answer"]))
    return msgs


def build_contextualizer(llm: AnswerLLM, max_tokens: int = 1500) -> Runnable:
    """{question, history} -> standalone question.

    RunnableBranch: with no history there is nothing to resolve, so skip the LLM call entirely.
    `trim_messages` keeps only the most recent turns that fit `max_tokens` - this rewrite step
    only needs the last few exchanges, never the whole conversation.
    """

    def rewrite(inputs: dict) -> str:
        trimmed = trim_messages(
            history_to_messages(inputs["history"]),
            max_tokens=max_tokens,
            token_counter=count_tokens_approximately,
            strategy="last",
            start_on="human",
        )
        transcript = "\n".join(
            f"{'User' if isinstance(m, HumanMessage) else 'Assistant'}: {m.content}"
            for m in trimmed
        )
        out = llm.generate_json(
            CONTEXTUALIZE_SYSTEM,
            f"Conversation so far:\n{transcript}\n\nLatest message: {inputs['question']}",
            CONTEXTUALIZE_SCHEMA,
            task="contextualize",
        )
        return (out.get("question") or "").strip() or inputs["question"]

    return RunnableBranch(
        (lambda x: bool(x["history"]), RunnableLambda(rewrite)),
        RunnableLambda(lambda x: x["question"]),
    )
