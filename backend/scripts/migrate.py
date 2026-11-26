"""Prepare the database, and optionally load the sample library - the one-off deploy task.

    python scripts/migrate.py            # enable pgvector, create every table (idempotent)
    python scripts/migrate.py --seed     # ...and ingest data/contracts + data/amendments
                                         #    if the library is empty

On AWS this runs as an ECS task inside the VPC (`make seed` / `scripts/aws/seed.ps1`), with the
same image, settings and secrets as the API. It talks to the database directly, so it needs no
sign-in token - which is also why it is a task you start, not an API endpoint.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--seed", action="store_true", help="load the sample library if empty")
    args = ap.parse_args()

    from app.core.config import REPO_ROOT, get_settings
    from app.core.embeddings import build_embeddings
    from app.eval.store import EvalStore
    from app.services.conversations import ConversationStore
    from app.services.files import build_file_store
    from app.services.ingestion import IngestionService
    from app.services.pii import PostgresVault
    from app.services.store import ClauseStore

    s = get_settings()
    store = ClauseStore(s.database_url, s.embedding_dim, files=build_file_store(s))
    store.init_schema()  # CREATE EXTENSION vector + library tables
    ConversationStore(s.database_url).init_schema()
    EvalStore(s.database_url).init_schema()
    PostgresVault(s.database_url).init_schema()
    print("schema ready")

    if not args.seed:
        return
    if store.list_contracts():
        print(f"library already has {len(store.list_contracts())} contracts; not seeding")
        return
    data = REPO_ROOT / "data"
    ingestion = IngestionService(store, build_embeddings(s), s)
    contracts = sorted(p for p in (data / "contracts").iterdir() if p.is_file())
    for p in contracts:
        ingestion.ingest_file(p.name, p.read_bytes())
    amendments = sorted((data / "amendments").glob("*.md"))
    for p in amendments:
        ingestion.ingest_file(p.name, p.read_bytes())
    print(f"seeded {len(contracts)} contracts and {len(amendments)} amendments")


if __name__ == "__main__":
    main()
