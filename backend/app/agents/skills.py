"""Skill packs: contract-type expertise loaded only when the question needs it.

A "skill" is a small bundle of review rules plus worked examples for one contract type. Loading
*every* rule set into every prompt wastes tokens and confuses the model with irrelevant rules, so
a router picks exactly one pack per question:

    1. explicit filter   the caller asked about a doc type (doc_type="NDA")
    2. keywords          cheap and instant; wins only if one pack clearly scores highest
    3. LLM classifier    one small structured-output call for ambiguous questions
    4. GENERAL           nothing matched
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.llm import AnswerLLM
from app.core.usage import TokenBudgetExceeded


@dataclass(frozen=True)
class Skill:
    name: str
    title: str
    keywords: tuple[str, ...]
    rules: tuple[str, ...]
    examples: tuple[tuple[str, str], ...] = field(default=())

    def render(self) -> str:
        lines = [f"Skill pack: {self.title}", "Review rules:"]
        lines += [f"- {r}" for r in self.rules]
        if self.examples:
            lines.append("Worked examples (format to imitate, not facts to reuse):")
            for q, a in self.examples:
                lines += [f"Q: {q}", f"A: {a}"]
        return "\n".join(lines)


SKILLS: dict[str, Skill] = {
    "NDA": Skill(
        name="NDA",
        title="Non-disclosure agreements",
        keywords=(
            "nda",
            "non-disclosure",
            "confidential information",
            "confidentiality",
            "disclosing party",
            "receiving party",
            "trade secret",
            "return of materials",
            "residuals",
        ),
        rules=(
            "State how long confidentiality obligations last after termination, and whether "
            "trade secrets are protected indefinitely.",
            "List the standard exclusions and flag any that are missing.",
            "Check for a return-or-destroy obligation and its deadline.",
            "Compare governing law with the playbook's preferred jurisdiction.",
        ),
        examples=(
            (
                "How long does confidentiality survive in the NDA?",
                "3 years after termination, and indefinitely for trade secrets (NDA-X-001 v1, "
                "clause 5 Term) [doc 1]. This meets the playbook minimum of 3 years.",
            ),
        ),
    ),
    "MSA": Skill(
        name="MSA",
        title="Master services agreements and statements of work",
        keywords=(
            "msa",
            "master services",
            "sow",
            "statement of work",
            "indemn",
            "liability",
            "limitation of liability",
            "warrant",
            "fees",
            "invoice",
            "payment terms",
            "service level",
            "escrow",
            "scea",
            "deliverable",
            "acceptance",
            "change control",
            "data protection",
            "breach notification",
        ),
        rules=(
            "For indemnity, give the cap amount and say which claims are carved out (uncapped).",
            "For liability, give the cap as written (e.g. a multiple of fees) and its exclusions.",
            "For termination, separate termination for convenience from termination for breach.",
            "A SOW never overrides its MSA; say which MSA governs when you cite a SOW.",
            "If an amendment changed a clause, say so and cite the amended version.",
        ),
        examples=(
            (
                "What is the liability cap with the supplier?",
                "2 times the fees paid in the prior 12 months, excluding indemnity and "
                "confidentiality breaches (MSA-X-001 v1, clause 9) [doc 2]. The playbook prefers "
                "2x with those carve-outs, so this matches the preferred position.",
            ),
        ),
    ),
    "EMPLOYMENT": Skill(
        name="EMPLOYMENT",
        title="Employment agreements",
        keywords=(
            "employee",
            "employment",
            "salary",
            "compensation",
            "non-solicit",
            "non-compete",
            "notice of resignation",
            "benefits",
            "annual leave",
            "hybrid",
            "hours of work",
            "intellectual property assignment",
        ),
        rules=(
            "Give salary, notice period and non-solicitation length exactly as written.",
            "Flag any non-compete clause: the playbook never accepts one.",
            "Refer to the employee by their role and agreement ID, not by personal details "
            "beyond what the question needs.",
        ),
        examples=(
            (
                "What notice does the employee have to give?",
                "4 weeks' written notice; the Company may pay salary in lieu (EMP-001 v1, clause 7 "
                "Termination) [doc 1].",
            ),
        ),
    ),
    "GENERAL": Skill(
        name="GENERAL",
        title="General contract questions",
        keywords=(),
        rules=("Identify which contracts the excerpts come from before answering.",),
    ),
}

DOC_TYPE_TO_SKILL = {"NDA": "NDA", "MSA": "MSA", "SOW": "MSA", "EMPLOYMENT": "EMPLOYMENT"}

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {"skill": {"type": "string", "enum": list(SKILLS)}},
    "required": ["skill"],
    "additionalProperties": False,
}

CLASSIFY_SYSTEM = (
    "Classify a legal question by the contract type it is about. Answer NDA for confidentiality "
    "and non-disclosure agreements, MSA for supplier services agreements and statements of "
    "work, EMPLOYMENT for employee contracts, GENERAL if it spans types or is unclear."
)


@dataclass
class SkillChoice:
    skill: Skill
    method: str  # filter | keyword | llm | default


def keyword_scores(question: str) -> dict[str, int]:
    q = question.lower()
    scores = {}
    for name, skill in SKILLS.items():
        hits = sum(1 for kw in skill.keywords if re.search(rf"\b{re.escape(kw)}", q))
        if hits:
            scores[name] = hits
    return scores


def route_skill(question: str, llm: AnswerLLM | None, doc_type: str | None = None) -> SkillChoice:
    if doc_type and doc_type.upper() in DOC_TYPE_TO_SKILL:
        return SkillChoice(SKILLS[DOC_TYPE_TO_SKILL[doc_type.upper()]], "filter")

    scores = keyword_scores(question)
    if scores:
        best = max(scores.values())
        leaders = [n for n, s in scores.items() if s == best]
        if len(leaders) == 1:
            return SkillChoice(SKILLS[leaders[0]], "keyword")

    if llm is not None:
        try:
            out = llm.generate_json(
                CLASSIFY_SYSTEM, question, CLASSIFY_SCHEMA, task="classify_skill"
            )
            name = out.get("skill", "GENERAL")
            if name in SKILLS:
                return SkillChoice(SKILLS[name], "llm")
        except TokenBudgetExceeded:
            raise
        except Exception:  # classifier failure must never break answering
            pass
    return SkillChoice(SKILLS["GENERAL"], "default")
