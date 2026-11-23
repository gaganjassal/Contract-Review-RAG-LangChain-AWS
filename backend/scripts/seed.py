"""Seed a running ContractReview API with the synthetic corpus.

    python scripts/seed.py                      # all 40 contracts + 8 amendments
    python scripts/seed.py --limit 5            # first 5 contracts only (quick smoke)
    python scripts/seed.py --api http://host:8000 --data ../data

Contracts are uploaded before amendments, and amendments in file-name order, so
amendment No. 2 always lands after No. 1.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

DEFAULT_DATA = Path(__file__).resolve().parents[2] / "data"


def upload(client: httpx.Client, path: Path) -> dict:
    with path.open("rb") as fh:
        r = client.post("/documents", files={"file": (path.name, fh)})
    if r.status_code >= 400:
        print(f"  ! {path.name}: {r.status_code} {r.text}", file=sys.stderr)
        r.raise_for_status()
    return r.json()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--limit", type=int, default=None, help="only the first N contracts")
    ap.add_argument("--no-amendments", action="store_true")
    args = ap.parse_args()

    contracts = sorted(p for p in (args.data / "contracts").iterdir() if p.is_file())
    if args.limit:
        contracts = contracts[: args.limit]
    loaded = set()
    with httpx.Client(base_url=args.api, timeout=120) as client:
        for p in contracts:
            res = upload(client, p)
            loaded.add(res["contract_id"])
            print(f"  + {res['contract_id']:<22} v{res['version']}  {res['chunks_added']} chunks")
        if not args.no_amendments:
            for p in sorted((args.data / "amendments").glob("*.md")):
                target = p.stem.removeprefix("AMD-").rsplit("-", 1)[0]
                if target not in loaded:
                    continue
                res = upload(client, p)
                print(
                    f"  ~ {res['contract_id']:<22} v{res['version']}  "
                    f"replaced {res['chunks_superseded']} chunk(s): {res['changed_clauses']}"
                )
    print(f"Seeded {len(loaded)} contracts.")


if __name__ == "__main__":
    main()
