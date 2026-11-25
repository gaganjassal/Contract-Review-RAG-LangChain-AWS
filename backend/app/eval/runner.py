"""The evaluation suite: retrieval metrics, answer quality, and a skill-pack A/B test.

    retrieval   recall@k, precision@k, hit@k, MRR, nDCG@k for each pipeline, k in {1,3,5,10}
                (no LLM calls except decomposition of the 3 comparison questions)
    generation  answer correctness (expected facts present), faithfulness (share of claims the
                cited excerpts support - from Chain-of-Verification), relevancy (LLM judge, 1-5),
                refusal and revision rates
    skills      each question answered with its routed skill pack vs the generic GENERAL pack,
                scored by a reference-based LLM judge; then one meta-prompt optimisation round on
                the weakest pack, re-scored

Pipelines compared - each adds one stage, so the table shows what that stage buys:
    vector only -> hybrid (+BM25) -> hybrid + rerank -> full (+ decomposition of comparisons)
"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from app.agents.rag_chain import build_rag_chain, pipeline_fetcher
from app.agents.skills import SKILLS, Skill, route_skill
from app.core.llm import AnswerLLM, System, Usage, with_meter
from app.core.usage import TokenBudgetExceeded, TokenMeter, diff
from app.eval.metrics import score_question, summarize
from app.services.retrieval import NoReranker, RetrievalOptions, RetrievalPipeline

log = logging.getLogger(__name__)

KS = (1, 3, 5, 10)


@dataclass(frozen=True)
class Spec:
    name: str
    mode: str
    rerank: bool
    decompose: bool = False


PIPELINES = (
    Spec("vector only", "vector", False),
    Spec("hybrid", "hybrid", False),
    Spec("hybrid + rerank", "hybrid", True),
    Spec("full pipeline", "hybrid", True, decompose=True),
)


def load_golden(path: Path) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _key(contract_id: str, clause_key: str) -> str:
    return f"{contract_id}#{clause_key}"


def _relevant(q: dict) -> set[str]:
    return {_key(r["contract_id"], r["clause_key"]) for r in q["relevant"]}


def _until_budget(fn):
    """Per-question wrapper: once the token budget is spent, the remaining questions are
    skipped (None) instead of failing the whole run, so finished questions are kept."""

    def wrapped(item):
        try:
            return fn(item)
        except TokenBudgetExceeded:
            return None

    return wrapped


# --------------------------------------------------------------------------- retrieval
def retrieval_eval(
    pipeline: RetrievalPipeline, llm: AnswerLLM, golden: list[dict], ks=KS, specs=PIPELINES
) -> dict:
    can_rerank = not isinstance(pipeline.reranker, NoReranker)
    out = []
    for spec in specs:
        if spec.rerank and not can_rerank:
            continue
        opts = RetrievalOptions(mode=spec.mode, rerank=spec.rerank, k=max(ks), parent=False)
        fetch = pipeline_fetcher(
            pipeline, opts, llm, decomposition="auto" if spec.decompose else "never"
        )
        rows = []
        for q in golden:
            try:
                docs = fetch(q["question"])["docs"]
            except TokenBudgetExceeded:
                continue
            ranked = [_key(d.metadata["contract_id"], d.metadata["clause_key"]) for d in docs]
            row = score_question(ranked, _relevant(q), ks)
            row.update(id=q["id"], category=q["category"], top=ranked[:5])
            rows.append(row)
        by_cat: dict[str, list] = {}
        for r in rows:
            by_cat.setdefault(r["category"], []).append(r)
        out.append(
            {
                "name": spec.name,
                "summary": summarize(rows, ks),
                "by_category": {c: summarize(rs, ks) for c, rs in sorted(by_cat.items())},
                "questions": rows,
            }
        )
    return {"ks": list(ks), "pipelines": out}


# --------------------------------------------------------------------------- generation
RELEVANCY_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
    "required": ["score", "reason"],
    "additionalProperties": False,
}
RELEVANCY_SYSTEM = (
    "Rate how directly an answer addresses the question asked, from 1 (ignores it) to 5 "
    "(answers exactly what was asked, nothing missing, no padding). Do not judge factual "
    "accuracy - only whether it answers this question."
)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("’", "'").lower()).strip()


def correct(answer: str, expected: list[str]) -> bool:
    """Strict and conservative: every expected fact must appear verbatim (case/space-insensitive).
    "USD 3.5 million" for "USD 3,500,000" counts as wrong - the eval may undercount, never
    overcount."""
    a = _norm(answer)
    return all(_norm(e) in a for e in expected)


def generation_eval(
    pipeline: RetrievalPipeline,
    llm: AnswerLLM,
    system: System,
    golden: list[dict],
    *,
    workers: int = 4,
) -> dict:
    opts = RetrievalOptions(mode="hybrid", rerank=not isinstance(pipeline.reranker, NoReranker))

    def one(q: dict) -> dict:
        chain = build_rag_chain(pipeline_fetcher(pipeline, opts, llm), llm, system=system)
        out = chain.invoke({"question": q["question"]})
        claims = out["verification"].get("claims", [])
        faith = (sum(c["supported"] for c in claims) / len(claims)) if claims else None
        judged = llm.generate_json(
            RELEVANCY_SYSTEM,
            f"Question: {q['question']}\n\nAnswer:\n{out['answer']}",
            RELEVANCY_SCHEMA,
            task="judge_relevancy",
        )
        cited = {_key(c["contract_id"], _clause(c)) for c in out["citations"]}
        return {
            "id": q["id"],
            "category": q["category"],
            "question": q["question"],
            "expected": q["expected"],
            "answer": out["answer"],
            "correct": correct(out["answer"], q["expected"]),
            "faithfulness": faith,
            "relevancy": max(1, min(5, int(judged.get("score", 1)))),
            "relevancy_reason": judged.get("reason", ""),
            "refused": out["refused"],
            "revised": out["verification"].get("revised", False),
            "cites_relevant": bool(cited & _relevant(q)),
            "skill": out["skill"]["name"],
            "usage": out["usage"],
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = [r for r in pool.map(_until_budget(one), golden) if r is not None]

    n = len(rows) or 1
    faiths = [r["faithfulness"] for r in rows if r["faithfulness"] is not None]
    usage = Usage()
    for r in rows:
        usage.add(Usage(**r["usage"]))
    by_cat: dict[str, list] = {}
    for r in rows:
        by_cat.setdefault(r["category"], []).append(r)
    return {
        "summary": {
            "accuracy": sum(r["correct"] for r in rows) / n,
            "faithfulness": sum(faiths) / len(faiths) if faiths else None,
            "relevancy": sum(r["relevancy"] for r in rows) / n,
            "refusal_rate": sum(r["refused"] for r in rows) / n,
            "revision_rate": sum(r["revised"] for r in rows) / n,
            "cites_relevant": sum(r["cites_relevant"] for r in rows) / n,
        },
        "by_category": {
            c: {"accuracy": sum(r["correct"] for r in rs) / len(rs), "n": len(rs)}
            for c, rs in sorted(by_cat.items())
        },
        "usage": usage.as_dict(),
        "answered": len(rows),
        "skipped": len(golden) - len(rows),
        "questions": rows,
    }


def _clause(citation: dict) -> str:
    # "8. Indemnification" -> "8"; "Preamble" -> "preamble" (same rule as chunking.clause_key)
    from app.services.chunking import clause_key

    return clause_key(citation["clause_heading"])


# --------------------------------------------------------------------------- skills A/B
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
    "required": ["score", "reason"],
    "additionalProperties": False,
}
JUDGE_SYSTEM = (
    "You grade answers written for a contracts lawyer. You are given the question, the facts a "
    "correct answer must contain, and the answer. Score 1-5: 5 = states every expected fact "
    "exactly, names the contract and clause, adds a short risk note only where useful, concise; "
    "3 = correct but vague or padded; 1 = wrong or missing the key fact. Be strict and "
    "consistent; explain the score in one sentence."
)

OPTIMIZE_SCHEMA = {
    "type": "object",
    "properties": {
        "rules": {"type": "array", "items": {"type": "string"}},
        "rationale": {"type": "string"},
    },
    "required": ["rules", "rationale"],
    "additionalProperties": False,
}
OPTIMIZE_SYSTEM = (
    "You improve the review rules of a 'skill pack' - instructions an AI contract analyst follows "
    "for one contract type. You get the current rules and graded answers with the grader's "
    "reasons. Rewrite the rules (3-6 short imperative bullets) so answers fix the weaknesses the "
    "grader named, without overfitting to these exact questions. Keep what already works."
)


def _judge(llm: AnswerLLM, q: dict, answer: str) -> tuple[int, str]:
    out = llm.generate_json(
        JUDGE_SYSTEM,
        f"Question: {q['question']}\nExpected facts: {'; '.join(q['expected'])}\n\n"
        f"Answer:\n{answer}",
        JUDGE_SCHEMA,
        task="judge_answer",
    )
    return max(1, min(5, int(out.get("score", 1)))), out.get("reason", "")


def skills_eval(
    pipeline: RetrievalPipeline,
    llm: AnswerLLM,
    system: System,
    golden: list[dict],
    *,
    workers: int = 4,
) -> dict:
    opts = RetrievalOptions(mode="hybrid", rerank=not isinstance(pipeline.reranker, NoReranker))
    routed = []
    for q in golden:
        try:
            choice = route_skill(q["question"], llm)
        except TokenBudgetExceeded:
            break
        if choice.skill.name != "GENERAL":
            routed.append((q, choice.skill))

    def answer(q: dict, skill: Skill) -> str:
        chain = build_rag_chain(
            pipeline_fetcher(pipeline, opts, llm),
            llm,
            system=system,
            verify=False,
            skill_override=skill,
        )
        return chain.invoke({"question": q["question"]})["answer"]

    def ab(item) -> dict:
        q, skill = item
        with_skill = answer(q, skill)
        generic = answer(q, SKILLS["GENERAL"])
        s1, r1 = _judge(llm, q, with_skill)
        s2, r2 = _judge(llm, q, generic)
        return {
            "id": q["id"],
            "skill": skill.name,
            "question": q["question"],
            "skill_score": s1,
            "skill_reason": r1,
            "skill_answer": with_skill,
            "generic_score": s2,
            "generic_reason": r2,
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = [r for r in pool.map(_until_budget(ab), routed) if r is not None]

    per_skill: dict[str, dict] = {}
    for r in rows:
        s = per_skill.setdefault(r["skill"], {"n": 0, "skill": 0.0, "generic": 0.0})
        s["n"] += 1
        s["skill"] += r["skill_score"]
        s["generic"] += r["generic_score"]
    for s in per_skill.values():
        s["skill"] /= s["n"]
        s["generic"] /= s["n"]
        s["gain"] = s["skill"] - s["generic"]

    result = {
        "per_skill": per_skill,
        "questions": rows,
        "skipped": len(routed) - len(rows),
        "optimization": None,
    }
    if not per_skill:
        return result

    # --- one meta-prompt optimisation round on the weakest pack -------------------------------
    weakest = min(per_skill, key=lambda k: (per_skill[k]["skill"], per_skill[k]["gain"]))
    pack = SKILLS[weakest]
    graded = [r for r in rows if r["skill"] == weakest]
    feedback = "\n\n".join(
        f"Q: {r['question']}\nScore {r['skill_score']}/5 - {r['skill_reason']}" for r in graded
    )
    try:
        proposal = llm.generate_json(
            OPTIMIZE_SYSTEM,
            "Current rules:\n"
            + "\n".join(f"- {x}" for x in pack.rules)
            + "\n\nGraded answers:\n"
            + feedback,
            OPTIMIZE_SCHEMA,
            task="optimize_skill",
        )
    except TokenBudgetExceeded:
        return result
    new_rules = tuple(r for r in proposal.get("rules", []) if r.strip())[:6] or pack.rules
    optimized = replace(pack, rules=new_rules)
    by_id = {q["id"]: q for q in golden}

    def rescore(r: dict) -> dict:
        q = by_id[r["id"]]
        new_answer = answer(q, optimized)
        score, reason = _judge(llm, q, new_answer)
        return {"id": r["id"], "before": r["skill_score"], "after": score, "reason": reason}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        after = [a for a in pool.map(_until_budget(rescore), graded) if a is not None]
    if not after:
        return result
    n = len(after)
    result["optimization"] = {
        "skill": weakest,
        "before_avg": sum(a["before"] for a in after) / n,
        "after_avg": sum(a["after"] for a in after) / n,
        "old_rules": list(pack.rules),
        "new_rules": list(new_rules),
        "rationale": proposal.get("rationale", ""),
        "questions": after,
    }
    return result


# --------------------------------------------------------------------------- orchestration
def run(
    kind: str,
    pipeline: RetrievalPipeline,
    llm: AnswerLLM,
    system: System,
    golden: list[dict],
    *,
    workers: int = 1,
    use_llm: bool = True,
    meter: TokenMeter | None = None,
) -> dict:
    """use_llm=False measures retrieval without the one stage that needs an LLM call
    (decomposition) - e.g. when no Claude credits are available.

    Every Claude call goes through `meter` (a fresh uncapped one if none is given): the results
    carry the tokens and estimated cost per stage and per task. When the meter's budget is
    spent, the remaining questions are skipped and the run is marked `budget_reached`.
    """
    meter = meter or TokenMeter()
    llm = with_meter(llm, meter)
    stages: dict[str, dict] = {}
    results: dict = {}

    def stage(name: str, fn):
        before, usd_before = meter.total, meter.usd
        results[name] = fn()
        spent = diff(meter.total, before)
        stages[name] = {**spent.as_dict(), "usd": round(meter.usd - usd_before, 4)}

    if kind in {"retrieval", "full"}:
        specs = PIPELINES if use_llm else tuple(s for s in PIPELINES if not s.decompose)
        stage("retrieval", lambda: retrieval_eval(pipeline, llm, golden, specs=specs))
    if kind in {"generation", "full"}:
        stage(
            "generation",
            lambda: generation_eval(pipeline, llm, system, golden, workers=workers),
        )
    if kind in {"skills", "full"}:
        stage("skills", lambda: skills_eval(pipeline, llm, system, golden, workers=workers))
    results["tokens"] = {**meter.snapshot(), "by_stage": stages}
    results["summary"] = _headline(results)
    return results


def _headline(results: dict) -> dict:
    h: dict = {}
    for p in results.get("retrieval", {}).get("pipelines", []):
        h[f"recall@5 {p['name']}"] = round(p["summary"]["recall@5"], 3)
    g = results.get("generation", {}).get("summary")
    if g:
        h["accuracy"] = round(g["accuracy"], 3)
        if g["faithfulness"] is not None:
            h["faithfulness"] = round(g["faithfulness"], 3)
        h["relevancy"] = round(g["relevancy"], 2)
    t = results.get("tokens") or {}
    if t.get("total", {}).get("calls"):
        h["claude tokens"] = t["total"]["tokens"]
        h["claude cost (est. USD)"] = t["total"]["usd"]
    if t.get("budget_reached"):
        h["stopped"] = f"token budget of {t['budget']:,} reached - results are partial"
    opt = (results.get("skills") or {}).get("optimization")
    if opt:
        h[f"skill {opt['skill']} before->after"] = (
            f"{opt['before_avg']:.2f}->{opt['after_avg']:.2f}"
        )
    return h
