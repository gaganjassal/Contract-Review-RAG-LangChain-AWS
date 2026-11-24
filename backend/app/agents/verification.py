"""Chain-of-Verification (CoVe): check the draft answer before the user relies on it.

    draft ──> 1. extract claims    every factual statement + the [doc N] it cites
          ──> 2. verify claims     is each claim actually supported by the excerpt it cites?
          ──> 3. revise            only if something failed: rewrite without the bad claims

Why: a citation parser can only check that `[doc 3]` *exists*. It cannot tell whether doc 3
really says "USD 5,000,000". CoVe asks a second, independent question - "does this excerpt
support this exact claim?" - which catches wrong numbers and claims cited to the wrong clause.
Steps 1-2 are small structured-output calls; step 3 runs only when needed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from langchain_core.documents import Document

from app.agents.prompts import format_context
from app.core.llm import AnswerLLM, Usage
from app.core.tracing import traced

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "docs": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["claim", "docs"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}
EXTRACT_SYSTEM = (
    "List every factual statement about the contracts in the answer as a short standalone "
    "claim, with the excerpt numbers it cites (the N in [doc N]). Skip opinions, playbook "
    "assessments and statements marked [memory]."
)

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "supported": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["index", "supported", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}
VERIFY_SYSTEM = (
    "You are a strict fact checker for contracts of Corvane Industries Inc. Background you may "
    "rely on: Corvane is always the 'Customer' (or 'the Company' in employment agreements), so "
    "'Corvane', 'Customer' and 'the Company' name the same party. For each numbered claim, "
    "decide whether the excerpts support it: same figures, same contract, same clause meaning. "
    "Check a claim against the excerpts it cites; if it cites nothing, check it against all "
    "excerpts. Paraphrase and plain inferences from the text (such as noting that a clause "
    "lists no carve-out for X) are fine; a different number, party, clause or contract is not. "
    "Judge each claim independently."
)

REVISE_SYSTEM = (
    "Rewrite the answer so that it no longer states the unsupported claims listed. Correct them "
    "only if the excerpts give the right value; otherwise remove them. Keep every other "
    "sentence and every [doc N] citation exactly as it was. Return only the revised answer."
)


@dataclass
class ClaimCheck:
    claim: str
    docs: list[int]
    supported: bool
    reason: str


@dataclass
class VerificationReport:
    checked: bool
    claims: list[ClaimCheck] = field(default_factory=list)
    revised: bool = False
    answer: str = ""
    usage: Usage = field(default_factory=Usage)

    @property
    def unsupported(self) -> list[ClaimCheck]:
        return [c for c in self.claims if not c.supported]

    def as_dict(self) -> dict:
        return {
            "checked": self.checked,
            "revised": self.revised,
            "claims": [c.__dict__ for c in self.claims],
            "unsupported": len(self.unsupported),
        }


@traced("verify_answer")
def verify_answer(llm: AnswerLLM, answer: str, docs: list[Document]) -> VerificationReport:
    if not docs or "[doc" not in answer:
        return VerificationReport(checked=False, answer=answer)

    extracted = llm.generate_json(EXTRACT_SYSTEM, answer, EXTRACT_SCHEMA, task="extract_claims")
    # (claim, valid doc numbers, cited a number that doesn't exist?)
    claims = []
    for c in extracted.get("claims", []):
        if not c.get("claim"):
            continue
        cited = list(c.get("docs", []))
        valid = [n for n in cited if 1 <= n <= len(docs)]
        claims.append((c["claim"], valid, bool(cited) and not valid))
    if not claims:
        return VerificationReport(checked=True, answer=answer)

    listing = "\n".join(
        f"{i}. {text} (cites: {', '.join(f'doc {n}' for n in ns) or 'nothing - check all'})"
        for i, (text, ns, _) in enumerate(claims, 1)
    )
    verified = llm.generate_json(
        VERIFY_SYSTEM,
        f"Excerpts:\n\n{format_context(docs)}\n\nClaims:\n{listing}",
        VERIFY_SCHEMA,
        task="verify_claims",
    )
    by_index = {v["index"]: v for v in verified.get("verdicts", [])}
    checks = []
    for i, (text, ns, hallucinated) in enumerate(claims, 1):
        v = by_index.get(i, {"supported": True, "reason": "not judged"})
        if hallucinated:
            # It cited [doc N] for an excerpt that was never given: unsupported by definition.
            checks.append(ClaimCheck(text, ns, False, "cites an excerpt that does not exist"))
        else:
            checks.append(ClaimCheck(text, ns, bool(v["supported"]), v.get("reason", "")))

    report = VerificationReport(checked=True, claims=checks, answer=answer)
    if report.unsupported:
        bad = "\n".join(f"- {c.claim} ({c.reason})" for c in report.unsupported)
        prompt = (
            f"Excerpts:\n\n{format_context(docs)}\n\n"
            f"Answer:\n{answer}\n\nUnsupported claims:\n{bad}"
        )
        revised = llm.generate(REVISE_SYSTEM, prompt, task="revise")
        report.usage.add(revised.usage)
        report.answer = revised.text.strip() or answer
        report.revised = report.answer != answer
    return report
