"""Render an evaluation run as Markdown (docs/eval-results.md)."""

from __future__ import annotations


def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:.0f}%"


def _f(x, d=2) -> str:
    return "—" if x is None else f"{x:.{d}f}"


def render_markdown(results: dict, meta: dict) -> str:
    out = ["# Evaluation results", ""]
    out.append(
        f"Run on {meta.get('date', '?')} · release `{meta.get('release', 'dev')}` · "
        f"model `{meta.get('model', '?')}` · embeddings `{meta.get('embeddings', '?')}` · "
        f"30-question golden set (`data/eval/golden.json`)."
    )
    out.append("")
    tokens = results.get("tokens") or {}
    if tokens.get("budget_reached"):
        out += [
            f"> **Partial run:** the token cap of {tokens['budget']:,} was reached, so "
            f"{tokens['blocked_calls']} Claude call(s) were not made and some questions were "
            "skipped. Scores below cover only the questions that finished.",
            "",
        ]

    ret = results.get("retrieval")
    if ret:
        ks = ret["ks"]
        out += [
            "## Retrieval",
            "",
            "Each pipeline adds one stage to the one before it. Relevance is per clause.",
            "",
            "| Pipeline | "
            + " | ".join(f"recall@{k}" for k in ks)
            + " | precision@5 | MRR | nDCG@5 |",
            "|---|" + "---|" * (len(ks) + 3),
        ]
        for p in ret["pipelines"]:
            s = p["summary"]
            out.append(
                f"| {p['name']} | "
                + " | ".join(_pct(s[f"recall@{k}"]) for k in ks)
                + f" | {_pct(s['precision@5'])} | {_f(s['mrr'])} | {_f(s['ndcg@5'])} |"
            )
        cats = sorted(ret["pipelines"][0]["by_category"])
        out += [
            "",
            "### Recall@5 by question type",
            "",
            "| Pipeline | " + " | ".join(cats) + " |",
            "|---|" + "---|" * len(cats),
        ]
        for p in ret["pipelines"]:
            out.append(
                f"| {p['name']} | "
                + " | ".join(_pct(p["by_category"][c]["recall@5"]) for c in cats)
                + " |"
            )
        out += ["", "### Misses at k=5 (best pipeline)", ""]
        best = ret["pipelines"][-1]
        misses = [q for q in best["questions"] if q["recall@5"] < 1]
        if misses:
            for q in misses:
                out.append(
                    f"- **{q['id']}** ({q['category']}): recall@5 {_pct(q['recall@5'])}, "
                    f"first relevant at rank {q['first_relevant_rank'] or 'not found'}"
                )
        else:
            out.append("- none: every relevant clause is in the top 5")
        out.append("")

    if "generation" not in results or "skills" not in results:
        missing = [
            s
            for s in ("answer quality", "skill A/B")
            if ("generation" if s == "answer quality" else "skills") not in results
        ]
        out += [
            f"> **Not measured in this run:** {', '.join(missing)}. Run "
            "`python backend/scripts/run_eval.py` (needs Claude API credits; capped by "
            "`--max-tokens`).",
            "",
        ]
        if not any(p["name"] == "full pipeline" for p in (ret or {}).get("pipelines", [])):
            out += [
                "> The *full pipeline* row (with comparison decomposition) is missing too: "
                "decomposition needs an LLM call, and this run used `--no-llm`.",
                "",
            ]

    gen = results.get("generation")
    if gen:
        s = gen["summary"]
        out += [
            "## Answer quality (full pipeline, with verification)",
            "",
            "| Accuracy | Faithfulness | Relevancy (1-5) | Cites a relevant clause "
            "| Refused | Revised by CoVe |",
            "|---|---|---|---|---|---|",
            f"| {_pct(s['accuracy'])} | {_pct(s['faithfulness'])} | {_f(s['relevancy'])} "
            f"| {_pct(s['cites_relevant'])} | {_pct(s['refusal_rate'])} "
            f"| {_pct(s['revision_rate'])} |",
            "",
            "- **Accuracy**: every expected fact appears verbatim in the answer (strict: "
            '"USD 3.5 million" for "USD 3,500,000" counts as wrong).',
            "- **Faithfulness**: share of the draft's claims that the cited excerpts support "
            "(from Chain-of-Verification).",
            "- **Relevancy**: LLM judge, does the answer address the question.",
            "",
            "| Question type | Accuracy | n |",
            "|---|---|---|",
        ]
        if gen.get("skipped"):
            out += [f"| *{gen['skipped']} question(s) skipped: token cap* | | |"]
        for c, v in gen["by_category"].items():
            out.append(f"| {c} | {_pct(v['accuracy'])} | {v['n']} |")
        wrong = [q for q in gen["questions"] if not q["correct"]]
        out += ["", "### Answers marked incorrect", ""]
        if wrong:
            for q in wrong:
                answer = q["answer"].replace("\n", " ")
                out.append(
                    f"- **{q['id']}** expected {q['expected']}: "
                    f"{answer[:220]}{'…' if len(answer) > 220 else ''}"
                )
        else:
            out.append("- none")
        u = gen.get("usage", {})
        out += [
            "",
            f"Tokens (answers + verification): input {u.get('input_tokens', 0):,}, "
            f"cache read {u.get('cache_read_input_tokens', 0):,}, "
            f"output {u.get('output_tokens', 0):,}.",
            "",
        ]

    sk = results.get("skills")
    if sk and sk.get("per_skill"):
        out += [
            "## Skill packs: routed pack vs generic prompt",
            "",
            "Reference-based LLM judge, 1-5, same retrieval for both arms.",
            "",
            "| Skill | Questions | With skill pack | Generic | Gain |",
            "|---|---|---|---|---|",
        ]
        for name, v in sorted(sk["per_skill"].items()):
            out.append(
                f"| {name} | {v['n']} | {_f(v['skill'])} | {_f(v['generic'])} | {v['gain']:+.2f} |"
            )
        opt = sk.get("optimization")
        if opt:
            out += [
                "",
                f"### Meta-prompt optimisation round: {opt['skill']}",
                "",
                f"Average score {_f(opt['before_avg'])} → {_f(opt['after_avg'])} on its "
                f"{len(opt['questions'])} questions. {opt['rationale']}",
                "",
                "| Old rules | New rules |",
                "|---|---|",
            ]
            n = max(len(opt["old_rules"]), len(opt["new_rules"]))
            for i in range(n):
                old = opt["old_rules"][i] if i < len(opt["old_rules"]) else ""
                new = opt["new_rules"][i] if i < len(opt["new_rules"]) else ""
                out.append(f"| {old} | {new} |")
            out += [
                "",
                "The new rules are a *proposal*: they are recorded here, not applied to "
                "the code automatically. Adopt them only if a re-run on fresh questions "
                "confirms the gain.",
            ]
        out.append("")
    out += _token_section(tokens)
    return "\n".join(out)


def _token_section(tokens: dict) -> list[str]:
    total = tokens.get("total") or {}
    if not total.get("calls"):
        return []
    cap = tokens.get("budget")
    cap_text = f"{cap:,}" if cap else "none"
    out = [
        "## Claude token usage",
        "",
        f"{total['calls']} calls, {total['tokens']:,} tokens (cap {cap_text}), estimated "
        f"USD {total['usd']:.2f} at list prices. The Anthropic Console shows the billed amount.",
        "",
        "| Stage | Calls | Input | Cache read | Cache write | Output | Est. USD |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, u in (tokens.get("by_stage") or {}).items():
        out.append(
            f"| {name} | {u['calls']} | {u['input_tokens']:,} | "
            f"{u['cache_read_input_tokens']:,} | {u['cache_creation_input_tokens']:,} | "
            f"{u['output_tokens']:,} | {u['usd']:.2f} |"
        )
    out += ["", "| Task | Calls | Tokens | Est. USD |", "|---|---|---|---|"]
    for task, u in (tokens.get("by_task") or {}).items():
        out.append(f"| {task} | {u['calls']} | {u['tokens']:,} | {u['usd']:.2f} |")
    if tokens.get("by_model"):
        out += ["", "| Model | Calls | Tokens | Est. USD |", "|---|---|---|---|"]
        for model, u in tokens["by_model"].items():
            out.append(f"| {model} | {u['calls']} | {u['tokens']:,} | {u['usd']:.2f} |")
    out.append("")
    return out
