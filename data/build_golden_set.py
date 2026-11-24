"""Build the RAG evaluation golden set: 30 questions with their relevant clauses and answers.

    python data/build_golden_set.py        -> data/eval/golden.json

Built from the generator's own data (same seed, amendments applied), so every expected value
is correct by construction - nobody typed an answer by hand. Relevance is recorded per clause
(`contract_id` + `clause_key`), which survives any change to chunk size.

Categories, chosen so each retrieval stage has something to prove:
  lookup      plain question naming the vendor and the clause topic
  amended     the right answer only exists in an amendment (v2/v3 wording)
  identifier  a bare deposit reference number - keyword search territory
  paraphrase  everyday wording that shares few words with the clause
  comparison  two contracts, both clauses relevant
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import generate_contracts as g  # noqa: E402

OUT = ROOT / "eval" / "golden.json"


def load() -> dict:
    """contract_id -> {"vendor", "doc_type", "clauses": {heading: (number, text)}} with
    amendments applied, exactly as the live store ends up after seeding."""
    contracts = g.build_contracts(random.Random(g.SEED))
    db = {}
    for c in contracts:
        db[c.contract_id] = {
            "vendor": c.vendor,
            "doc_type": c.doc_type,
            "clauses": {h: (i, body) for i, (h, body) in enumerate(c.clauses, 1)},
        }
    for cid, _, changes in g.AMENDMENTS:
        for heading, body in changes.items():
            n, _ = db[cid]["clauses"][heading]
            db[cid]["clauses"][heading] = (n, body)
    return db


def find(text: str, pattern: str) -> str:
    m = re.search(pattern, text)
    if not m:
        raise ValueError(f"pattern {pattern!r} not found in: {text[:120]}")
    return m.group(1) if m.groups() else m.group(0)


def item(db, qid, category, question, refs, patterns) -> dict:
    """refs: [(contract_id, clause heading)], patterns: one regex per ref for the expected value."""
    relevant, expected = [], []
    for (cid, heading), pattern in zip(refs, patterns, strict=True):
        n, text = db[cid]["clauses"][heading]
        relevant.append({"contract_id": cid, "clause_key": str(n), "clause": f"{n}. {heading}"})
        expected.append(find(text, pattern))
    return {"id": qid, "category": category, "question": question, "relevant": relevant,
            "expected": expected}


MONEY = r"(USD \d{1,3}(?:,\d{3})*)"
DAYS = r"(\d+ days)"


def build() -> list[dict]:
    db = load()
    q = []
    add = q.append
    # --- lookup -------------------------------------------------------------------------------
    add(item(db, "L1", "lookup", "What is the indemnity cap in the Skylark MSA?",
             [("MSA-SKYLARK-001", "Indemnification")], [MONEY]))
    add(item(db, "L2", "lookup", "What is the limitation of liability in the Redmaple MSA?",
             [("MSA-REDMAPLE-001", "Limitation of Liability")], [r"(\d+ times)"]))
    add(item(db, "L3", "lookup", "How many days' notice is needed to terminate the Lumen Grove MSA "
             "for convenience?", [("MSA-LUMEN-001", "Termination")], [DAYS]))
    add(item(db, "L4", "lookup", "What is the governing law of the Copperline MSA?",
             [("MSA-COPPERLINE-001", "Governing Law")], [r"laws of (?:the State of |the Province of )?(.+?), and"]))
    add(item(db, "L5", "lookup", "Within how many hours must Northwind notify us of a personal "
             "data breach?", [("MSA-NORTHWIND-001", "Data Protection")], [r"within (\d+ hours)"]))
    add(item(db, "L6", "lookup", "What are the payment terms in the Orchard Lane MSA?",
             [("MSA-ORCHARD-001", "Fees and Payment")], [r"within (\d+ days)"]))
    add(item(db, "L7", "lookup", "How long do confidentiality obligations survive in the Lumen "
             "Grove NDA?", [("NDA-LUMEN-001", "Term")], [r"survive for (\d+ years)"]))
    add(item(db, "L8", "lookup", "What is the fixed fee in the Tidewater statement of work?",
             [("SOW-TIDEWATER-001", "Fees")], [MONEY]))
    add(item(db, "L9", "lookup", "How many business days does Corvane have to accept deliverables "
             "under the Blue Harbor SOW?", [("SOW-BLUEHARBOR-001", "Acceptance")],
             [r"within (\d+ business days)"]))
    add(item(db, "L10", "lookup", "What is the base salary in employment agreement EMP-004?",
             [("EMP-004", "Compensation")], [MONEY]))
    add(item(db, "L11", "lookup", "How long is the non-solicitation period in EMP-007?",
             [("EMP-007", "Non-Solicitation")], [r"For (\d+ months)"]))
    add(item(db, "L12", "lookup", "How much notice must either party give to end employment under "
             "EMP-002?", [("EMP-002", "Termination")], [r"on (\d+ weeks)"]))
    # --- amended ------------------------------------------------------------------------------
    add(item(db, "A1", "amended", "What is the current indemnity cap in the Northwind MSA?",
             [("MSA-NORTHWIND-001", "Indemnification")], [MONEY]))
    add(item(db, "A2", "amended", "What notice period applies to terminating the Skylark MSA for "
             "convenience?", [("MSA-SKYLARK-001", "Termination")], [DAYS]))
    add(item(db, "A3", "amended", "Which law governs the Quillstone MSA?",
             [("MSA-QUILLSTONE-001", "Governing Law")], [r"laws of (England and Wales)"]))
    add(item(db, "A4", "amended", "How quickly must Tidewater report a personal data breach?",
             [("MSA-TIDEWATER-001", "Data Protection")], [r"within (\d+ hours)"]))
    add(item(db, "A5", "amended", "How many years does the Blue Harbor NDA last?",
             [("NDA-BLUEHARBOR-001", "Term")], [r"lasts (\d+ years)"]))
    add(item(db, "A6", "amended", "What termination for convenience notice does the Ironbridge MSA "
             "require now?", [("MSA-IRONBRIDGE-001", "Termination")], [DAYS]))
    # --- identifier ---------------------------------------------------------------------------
    for qid, cid in (("I1", "MSA-SKYLARK-001"), ("I2", "MSA-QUILLSTONE-001"),
                     ("I3", "MSA-TIDEWATER-001")):
        number = find(db[cid]["clauses"]["Source Code Escrow"][1], r"ESC-[A-Z]+-(\d+)")
        add(item(db, qid, "identifier", f"Which contract has escrow deposit reference {number}?",
                 [(cid, "Source Code Escrow")], [r"(ESC-[A-Z]+-\d+)"]))
    # --- paraphrase ---------------------------------------------------------------------------
    add(item(db, "P1", "paraphrase", "If Redmaple loses our customers' personal information, how "
             "soon do they have to tell us?", [("MSA-REDMAPLE-001", "Data Protection")],
             [r"within (\d+ hours)"]))
    add(item(db, "P2", "paraphrase", "Can we walk away from the Copperline deal without giving a "
             "reason, and how much warning do we owe?", [("MSA-COPPERLINE-001", "Termination")],
             [DAYS]))
    add(item(db, "P3", "paraphrase", "What happens to Skylark's software code if the company goes "
             "bust?", [("MSA-SKYLARK-001", "Source Code Escrow")], [r"(insolvency)"]))
    add(item(db, "P4", "paraphrase", "How long do we have to settle Lumen Grove's bills?",
             [("MSA-LUMEN-001", "Fees and Payment")], [r"within (\d+ days)"]))
    add(item(db, "P5", "paraphrase", "Who owns the work Ironbridge builds for us?",
             [("MSA-IRONBRIDGE-001", "Intellectual Property")], [r"(full payment)"]))
    add(item(db, "P6", "paraphrase", "How many days off per year does the employee in EMP-009 "
             "get?", [("EMP-009", "Benefits")], [r"(\d+ days) of paid"]))
    # --- comparison ---------------------------------------------------------------------------
    add(item(db, "C1", "comparison", "Compare the indemnity caps of the Redmaple and Lumen Grove "
             "MSAs.", [("MSA-REDMAPLE-001", "Indemnification"),
                       ("MSA-LUMEN-001", "Indemnification")], [MONEY, MONEY]))
    add(item(db, "C2", "comparison", "Compare the data breach notification deadlines of Northwind "
             "and Tidewater.", [("MSA-NORTHWIND-001", "Data Protection"),
                                ("MSA-TIDEWATER-001", "Data Protection")],
             [r"within (\d+ hours)", r"within (\d+ hours)"]))
    add(item(db, "C3", "comparison", "Which NDA lasts longer, Skylark's or Copperline's?",
             [("NDA-SKYLARK-001", "Term"), ("NDA-COPPERLINE-001", "Term")],
             [r"lasts (\d+ years)", r"lasts (\d+ years)"]))
    assert len(q) == 30, len(q)
    return q


def main() -> None:
    items = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8", newline="\n")
    cats = {}
    for it in items:
        cats[it["category"]] = cats.get(it["category"], 0) + 1
    print(f"{len(items)} questions -> {OUT.relative_to(ROOT.parent)}  {cats}")


if __name__ == "__main__":
    main()
