"""Scripted 10-turn matter conversation against a running API (the Phase 2 definition of done).

    python scripts/demo_matter.py                       # http://localhost:8000
    python scripts/demo_matter.py --api http://host:8000

Session 1 asks 10 questions about the Northwind renewal (follow-ups, a comparison, playbook
assessments, one fact to remember). Session 2 is a *new* chat on the same matter and must recall
that fact through the Memory Tool. Exits non-zero if any answer is uncited or refused.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid

import httpx

TURNS = [
    "Remember that on this matter the client's risk appetite is low and our renewal deadline is "
    "15 December 2026.",
    "What is the indemnity cap in the Northwind MSA?",
    "Does that cap cover intellectual property infringement claims?",
    "And what does its limitation of liability clause say?",
    "Given the client's risk appetite, is that liability cap acceptable under our playbook?",
    "Compare the data breach notification periods in the Northwind and Tidewater MSAs.",
    "What is the governing law of the Northwind MSA?",
    "How much notice does Northwind need to give to terminate for convenience?",
    "What are the payment terms in the Northwind MSA?",
    "Is there a statement of work under the Northwind MSA, and what is its fixed fee?",
]
RECALL = "What deadline did I give you for this matter?"


def chat(client: httpx.Client, **body) -> dict:
    out: dict = {"tokens": []}
    event = None
    with client.stream("POST", "/chat", json=body) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event == "token":
                    out["tokens"].append(data["text"])
                else:
                    out[event] = data
    if "error" in out:
        raise RuntimeError(out["error"]["message"])
    return out


def show(n: int | str, question: str, turn: dict) -> bool:
    done, ctx = turn["done"], turn["context"]
    memory_ops = [k for k in ("memory",) if k in turn]
    cites = sorted(
        {f"{c['contract_id']} v{c['version']} {c['clause_heading']}" for c in done["citations"]}
    )
    grounded = not done["refused"] and (
        cites or "[memory]" in done["answer"] or done["memory_writes"]
    )
    print(f"\n{'=' * 100}\nTurn {n}: {question}")
    if ctx["standalone_question"] != question:
        print(f"  rewritten -> {ctx['standalone_question']}")
    print(
        f"  skill: {ctx['skill']['name']} ({ctx['skill']['method']})"
        + (f" | sub-questions: {len(ctx['sub_questions'])}" if ctx["sub_questions"] else "")
        + (f" | memory writes: {done['memory_writes']}" if done["memory_writes"] else "")
        + (" | memory used" if memory_ops else "")
    )
    if turn.get("verified"):
        v = turn["verified"]["verification"]
        print(
            f"  verified: {len(v['claims'])} claims, {v['unsupported']} unsupported"
            + (" -> answer revised" if v["revised"] else "")
        )
    u = done["usage"]
    print(
        f"  tokens: in={u['input_tokens']} out={u['output_tokens']} "
        f"cache_read={u['cache_read_input_tokens']} cache_write={u['cache_creation_input_tokens']}"
    )
    print("  answer: " + done["answer"].replace("\n", "\n          "))
    for c in cites:
        print(f"  cite: {c}")
    print(f"  -> {'OK' if grounded else 'NOT GROUNDED'}")
    return bool(grounded)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    args = ap.parse_args()
    matter = f"northwind-renewal-{uuid.uuid4().hex[:6]}"
    ok = True
    with httpx.Client(base_url=args.api, timeout=300) as client:
        sid = None
        for i, q in enumerate(TURNS, 1):
            body = {"question": q, **({"session_id": sid} if sid else {"matter_id": matter})}
            turn = chat(client, **body)
            sid = turn["session"]["session_id"]
            ok &= show(i, q, turn)

        print(f"\n{'#' * 100}\nNew session, same matter ({matter})")
        recall = chat(client, matter_id=matter, question=RECALL)
        recalled = (
            "15 December 2026" in recall["done"]["answer"]
            or "2026-12-15" in recall["done"]["answer"]
        )
        ok &= show("recall", RECALL, recall) and recalled
        memory = client.get(f"/matters/{matter}/memory").json()
        print(f"\nMemory files: {[f['path'] for f in memory['files']]}")
    verdict = "PASS - every turn grounded, fact recalled in a new session" if ok else "FAIL"
    print(f"\nRESULT: {verdict}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
