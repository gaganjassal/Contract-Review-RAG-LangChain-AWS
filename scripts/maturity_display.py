"""Whole-number display for the maturity assessment.

docs/maturity.json keeps the exact weighted score in `result` (precision). This script adds a
`display` block next to it - the score rounded to the nearest whole level, for the README and
the tag - and rewrites the README's generated maturity block to show it.

Run it after the assessment renders the README:

    python <assess-maturity>/scripts/score_maturity.py docs/maturity.json --readme README.md --write
    python scripts/maturity_display.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ["Prototype", "Dev / demo", "Hardened demo", "Pre-production", "Production"]


def main() -> None:
    path = ROOT / "docs" / "maturity.json"
    m = json.loads(path.read_text(encoding="utf-8"))
    exact = float(m["result"]["overall"])
    level = min(5, max(1, int(exact + 0.5)))  # nearest whole level (2.5 rounds up)
    name = LEVELS[level - 1]
    slug = name.lower().replace(" / ", "-").replace(" ", "-")
    m["display"] = {
        "overall": level,
        "name": name,
        "rounding": "nearest whole level",
        "exact": exact,
        "tag": f"maturity/{level}-{slug}",
    }
    path.write_text(
        json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )

    readme = ROOT / "README.md"
    s = readme.read_text(encoding="utf-8")
    a, b = s.index("<!-- project-maturity:start -->"), s.index("<!-- project-maturity:end -->")
    blk = s[a:b]
    d = m["display"]
    headline = (
        r"\*\*Maturity: [^*]+\*\*, (?:a|the) weighted average over (\d+) areas"
        r"(?: \([\d.]+\) rounded to the nearest level)?"
    )
    blk = re.sub(
        headline,
        rf"**Maturity: {d['name']} ({d['overall']}/5)**, the weighted average over \1 areas "
        rf"({d['exact']:g}) rounded to the nearest level",
        blk,
    )
    blk = blk.replace(
        "Fixes that raise the overall score most:\n",
        "Fixes that raise the overall score most, biggest first:\n",
    )
    blk = blk.replace(
        "| Fix | Area | Raises overall by |\n|---|---|---|", "| Fix | Area |\n|---|---|"
    )
    blk = re.sub(r"(\| [^\n]*?\| [^|\n]+→ \d/5) \| \+[\d.]+ \|", r"\1 |", blk)
    readme.write_text(s[:a] + blk + s[b:], encoding="utf-8", newline="\n")
    print(f"exact {exact:g} -> display {d['name']} ({d['overall']}/5), tag {d['tag']}")


if __name__ == "__main__":
    main()
