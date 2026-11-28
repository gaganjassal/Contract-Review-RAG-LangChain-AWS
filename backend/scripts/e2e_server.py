"""Offline API for UI tests and demos: throwaway Postgres + scripted LLM, no keys, no cost.

    python scripts/e2e_server.py --port 8001           # empty library (Playwright uploads)
    python scripts/e2e_server.py --port 8001 --seed    # 40 contracts + 8 amendments loaded
    python scripts/e2e_server.py --port 8001 --seed --realistic   # + reranker and PII redaction

Embeddings are the offline hashing kind and answers are canned ("Per the clause [doc 1]."), but
ingestion, versioning, retrieval, citations, the viewer and the eval endpoints are all real.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--seed", action="store_true")
    ap.add_argument(
        "--realistic",
        action="store_true",
        help="run the CPU-heavy stages a deployed request runs (cross-encoder reranker, PII "
        "redaction); only the model and embeddings stay fake. Used by the load test.",
    )
    args = ap.parse_args()

    import pgserver
    import uvicorn

    from app.core.config import Settings
    from app.main import create_app

    tmp = tempfile.mkdtemp(prefix="cr-e2e-")
    server = pgserver.get_server(tmp, cleanup_mode="stop")
    try:
        settings = Settings(
            _env_file=None,
            database_url=server.get_uri(),
            llm_provider="fake",
            embeddings_provider="hashing",
            reranker="cross_encoder" if args.realistic else "none",
            pii_redaction=args.realistic,
            verify_answers=False,
        )
        app = create_app(settings)
        if args.seed:
            # FastAPI skips on_event("startup") hooks when an app has a lifespan, so seed from a
            # thread once the lifespan has built the services.
            def seed() -> None:
                while not hasattr(app.state, "services"):
                    time.sleep(0.2)
                svc = app.state.services
                for p in sorted((ROOT / "data" / "contracts").iterdir()):
                    svc.ingestion.ingest_file(p.name, p.read_bytes())
                for p in sorted((ROOT / "data" / "amendments").glob("*.md")):
                    svc.ingestion.ingest_file(p.name, p.read_bytes())
                print("seeded 40 contracts + 8 amendments", flush=True)

            threading.Thread(target=seed, daemon=True).start()

        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        server.cleanup()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
