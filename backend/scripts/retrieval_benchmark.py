"""Compare retrieval pipelines on identifier-style queries (real OpenAI embeddings).

    python scripts/retrieval_benchmark.py

Loads the full corpus into a throwaway local Postgres (pgserver), then asks where each pipeline
ranks the right contract for queries that contain only a deposit reference number. Prints a
Markdown table. Costs a fraction of a cent (embeddings only, no LLM calls).

Why identifiers: the three escrow clauses are word-for-word identical except for their deposit
reference, so semantic similarity cannot tell them apart - only exact matching can.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

QUERIES = {
    "MSA-SKYLARK-001": ["3165", "escrow deposit reference 3165", "Which contract mentions 3165?"],
    "MSA-QUILLSTONE-001": [
        "3008",
        "escrow deposit reference 3008",
        "Which contract mentions 3008?",
    ],
    "MSA-TIDEWATER-001": ["8197", "escrow deposit reference 8197", "Which contract mentions 8197?"],
}
PIPELINES = [
    ("vector only", "vector", False),
    ("hybrid", "hybrid", False),
    ("hybrid + rerank", "hybrid", True),
]


def _load_keys() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key in {"OPENAI_API_KEY"} and value.strip():
                os.environ.setdefault(key, value.strip())


def main() -> None:
    _load_keys()
    import pgserver

    from app.core.config import Settings
    from app.core.embeddings import build_embeddings
    from app.services.ingestion import IngestionService
    from app.services.retrieval import RetrievalOptions, RetrievalPipeline, build_reranker
    from app.services.store import ClauseStore

    tmp = tempfile.mkdtemp(prefix="cr-bench-")
    server = pgserver.get_server(tmp, cleanup_mode="stop")
    try:
        s = Settings(
            _env_file=None,
            database_url=server.get_uri(),
            llm_provider="fake",
            embeddings_provider="openai",
        )
        store = ClauseStore(s.database_url, s.embedding_dim)
        store.init_schema()
        emb = build_embeddings(s)
        ingestion = IngestionService(store, emb, s)
        for p in sorted((ROOT / "data" / "contracts").iterdir()):
            ingestion.ingest_file(p.name, p.read_bytes())
        pipe = RetrievalPipeline(store, emb, s, reranker=build_reranker(s))

        rows, totals = [], {name: [0, 0] for name, *_ in PIPELINES}
        for want, queries in QUERIES.items():
            for q in queries:
                cells = []
                for name, mode, rerank in PIPELINES:
                    docs = pipe.retrieve(
                        q, RetrievalOptions(mode=mode, rerank=rerank, k=5, parent=False)
                    ).docs
                    ids = [d.metadata["contract_id"] for d in docs]
                    rank = ids.index(want) + 1 if want in ids else None
                    totals[name][0] += rank is not None
                    totals[name][1] += rank == 1
                    cells.append(f"#{rank}" if rank else "missed")
                rows.append(f"| `{q}` | {want} | " + " | ".join(cells) + " |")

        n = sum(len(q) for q in QUERIES.values())
        print("| Query | Right contract | " + " | ".join(p[0] for p in PIPELINES) + " |")
        print("|---|---|" + "---|" * len(PIPELINES))
        print("\n".join(rows))
        print("| **In top 5** | | " + " | ".join(f"**{t[0]}/{n}**" for t in totals.values()) + " |")
        print(
            "| **Ranked #1** | | " + " | ".join(f"**{t[1]}/{n}**" for t in totals.values()) + " |"
        )
    finally:
        server.cleanup()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
