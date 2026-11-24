"""Run the evaluation suite on a fresh database and write docs/eval-results.md.

    python scripts/run_eval.py                  # full: retrieval + answers + skill A/B
    python scripts/run_eval.py --kind retrieval # embeddings + 3 small Claude calls
    python scripts/run_eval.py --max-tokens 500000   # stop after ~500k Claude tokens
    python scripts/run_eval.py --database-url postgresql://...   # also store the run there

Uses real OpenAI embeddings, the cross-encoder and Claude, with PII redaction on - the same
configuration a user gets. The corpus (40 contracts + 8 amendments) is loaded into a throwaway
local Postgres (pgserver) unless --database-url is given.

Every Claude call is counted (input, output, cache read/write) and the run stops starting new
calls once --max-tokens is reached (default: EVAL_MAX_TOKENS, 2,000,000); finished questions are
kept and the report is marked partial. The report lists tokens and estimated cost per stage and
per task, so the price of a full run is measured rather than guessed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", default="full", choices=["retrieval", "generation", "skills", "full"])
    ap.add_argument("--workers", type=int, default=1, help="questions answered in parallel")
    ap.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="hard cap on Claude tokens for this run (0 = no cap; default EVAL_MAX_TOKENS)",
    )
    ap.add_argument("--database-url", default=None)
    ap.add_argument(
        "--no-llm",
        action="store_true",
        help="retrieval only, without the decomposition stage (no Claude calls)",
    )
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "eval-results.md")
    args = ap.parse_args()

    from fastapi.testclient import TestClient

    from app.core.config import Settings
    from app.core.usage import TokenMeter
    from app.eval import runner
    from app.eval.report import render_markdown
    from app.main import create_app

    tmp = server = None
    url = args.database_url
    if url is None:
        import pgserver

        tmp = tempfile.mkdtemp(prefix="cr-eval-")
        server = pgserver.get_server(tmp, cleanup_mode="stop")
        url = server.get_uri()
    try:
        settings = Settings().model_copy(
            update={
                "database_url": url,
                "llm_provider": "anthropic",
                "embeddings_provider": "openai",
                "reranker": "cross_encoder",
            }
        )
        with TestClient(create_app(settings)) as client:
            svc = client.app.state.services
            if not svc.store.list_contracts():
                print("loading corpus ...", flush=True)
                for p in sorted((ROOT / "data" / "contracts").iterdir()):
                    svc.ingestion.ingest_file(p.name, p.read_bytes())
                for p in sorted((ROOT / "data" / "amendments").glob("*.md")):
                    svc.ingestion.ingest_file(p.name, p.read_bytes())
            golden = runner.load_golden(settings.golden_path)
            cap = settings.eval_max_tokens if args.max_tokens is None else args.max_tokens
            meter = TokenMeter(budget=cap or None, label=f"eval-{args.kind}")
            limit = f"token cap {cap:,}" if cap else "no token cap"
            print(f"running '{args.kind}' on {len(golden)} questions, {limit}", flush=True)
            run_id = svc.evals.start(
                args.kind, settings.release, {"kind": args.kind, "max_tokens": cap}
            )
            results = runner.run(
                args.kind,
                svc.pipeline,
                svc.llm,
                svc.system,
                golden,
                workers=args.workers,
                use_llm=not args.no_llm,
                meter=meter,
            )
            svc.evals.finish(run_id, results)

        meta = {
            "date": dt.date.today().isoformat(),
            "release": settings.release,
            "model": settings.model_summary(),
            "embeddings": settings.openai_embedding_model,
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render_markdown(results, meta), encoding="utf-8", newline="\n")
        args.out.with_suffix(".json").write_text(
            json.dumps({"meta": meta, "results": results}, indent=2, default=str) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(json.dumps(results["summary"], indent=2))
        total = results["tokens"]["total"]
        calls, tokens, usd = total["calls"], total["tokens"], total["usd"]
        print(f"claude: {calls} calls, {tokens:,} tokens, ~USD {usd:.2f}")
        for task, row in results["tokens"]["by_task"].items():
            calls, tokens, usd = row["calls"], row["tokens"], row["usd"]
            print(f"  {task:<16} {calls:>4} calls {tokens:>10,} tokens  ~USD {usd:.2f}")
        for model, row in results["tokens"].get("by_model", {}).items():
            calls, tokens, usd = row["calls"], row["tokens"], row["usd"]
            print(f"  {model:<22} {calls:>4} calls {tokens:>10,} tokens  ~USD {usd:.2f}")
        print(f"wrote {args.out.relative_to(ROOT)} and {args.out.with_suffix('.json').name}")
    finally:
        if server is not None:
            server.cleanup()
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
