"""Prompt building, laid out for prompt caching.

Caching is a *prefix match*: the API reuses everything up to a `cache_control` breakpoint only if
every byte before it is identical. So the request is ordered stable -> volatile:

    system  [ RULES ............................ ]  frozen text
            [ FIRM PLAYBOOK (~6K tokens) ......... ]  frozen text   <- cache breakpoint here
    user    [ skill pack | excerpts | question ... ]  changes every request (never cached)

Nothing that varies (dates, IDs, the chosen skill pack) may appear in the system prompt, or every
request would write a new cache entry instead of reading the old one.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.prompts import PromptTemplate

from app.services.citations import REFUSAL_SENTINEL

RULES = f"""You are ContractReview, a contract analyst for the legal team of Corvane Industries.
Answer questions using ONLY the numbered contract excerpts in the user message, plus - when the
memory tool is available - facts you previously saved about the current matter.

Rules:
- Cite every factual statement about a contract with the excerpt it came from, written exactly as
  [doc N]. Use several citations when several excerpts support a statement, e.g. [doc 1][doc 3].
- Cite a fact that comes from your matter memory as [memory].
- Quote exact figures, notice periods and jurisdictions as they appear in the excerpt.
- Name the contract ID, version and clause when you state a term.
- Use the firm playbook below only to *assess* terms (preferred / fallback / red flag). Never
  present playbook positions as if they were contract terms.
- If neither the excerpts nor your memory contain the answer, reply with exactly
  {REFUSAL_SENTINEL} and nothing else. Do not use outside knowledge and do not guess.
- Be concise: a short direct answer, then the supporting detail.

Matter memory (only when the memory tool is available):
- Your memory directory holds notes for the current legal matter only.
- Save durable facts the user tells you about the matter: client preferences, risk appetite,
  negotiation decisions, deadlines, who is who. Keep notes short and factual.
- Never copy contract text into memory; the contract library is the source of truth.
- When the user says "remember ...", save it, then confirm in one sentence."""


@lru_cache(maxsize=4)
def load_playbook(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def cache_marker(ttl: str = "5m") -> dict:
    """A prompt-cache breakpoint. 5m is the API default and is sent without a ttl field, so the
    request bytes stay exactly as before for the default setting."""
    return {"type": "ephemeral"} if ttl == "5m" else {"type": "ephemeral", "ttl": ttl}


def build_system(playbook: str, ttl: str = "5m") -> list[dict]:
    blocks = [{"type": "text", "text": RULES}]
    if playbook:
        blocks.append(
            {
                "type": "text",
                "text": "FIRM PLAYBOOK (reference for assessments)\n\n" + playbook,
                "cache_control": cache_marker(ttl),
            }
        )
    else:
        blocks[0]["cache_control"] = cache_marker(ttl)
    return blocks


def format_context(docs: list[Document]) -> str:
    if not docs:
        return "(no contract excerpts matched this question)"
    blocks = []
    for i, d in enumerate(docs, 1):
        m = d.metadata
        blocks.append(
            f"[doc {i}] contract={m['contract_id']} version=v{m['version']} "
            f'vendor={m.get("vendor")} clause="{m["clause_heading"]}"\n{d.page_content}'
        )
    return "\n\n---\n\n".join(blocks)


USER_TEMPLATE = PromptTemplate.from_template(
    "{skill}\n\nContract excerpts:\n\n{context}\n\n{extra}Question: {question}"
)


def build_user(question: str, docs: list[Document], skill_text: str, extra: str = "") -> str:
    return USER_TEMPLATE.format(
        skill=skill_text,
        context=format_context(docs),
        extra=f"{extra}\n\n" if extra else "",
        question=question,
    )
