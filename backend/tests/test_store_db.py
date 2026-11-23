"""Versioned CRUD against a real PostgreSQL + pgvector."""

import pytest

from app.services.ingestion import AmendmentError
from app.services.store import ContractNotFound
from tests.conftest import data_file

pytestmark = pytest.mark.db


def _ingest(ingestion, rel):
    p = data_file(rel)
    return ingestion.ingest_file(p.name, p.read_bytes())


def test_ingest_original_stores_versioned_ids(ingestion, store):
    res = _ingest(ingestion, "contracts/MSA-TIDEWATER-001.docx")
    assert (res.contract_id, res.version, res.kind) == ("MSA-TIDEWATER-001", 1, "original")
    chunks = store.current_chunks("MSA-TIDEWATER-001")
    assert len(chunks) == res.chunks_added
    assert all(c.id.startswith("MSA-TIDEWATER-001::v1::c") for c in chunks)


def test_reingest_is_idempotent(ingestion, store):
    _ingest(ingestion, "contracts/NDA-NORTHWIND-001.md")
    ids_1 = [c.id for c in store.current_chunks("NDA-NORTHWIND-001")]
    _ingest(ingestion, "contracts/NDA-NORTHWIND-001.md")
    ids_2 = [c.id for c in store.current_chunks("NDA-NORTHWIND-001")]
    assert ids_1 == ids_2
    assert len(store.list_contracts()) == 1


def test_amendment_replaces_only_changed_chunks(ingestion, store):
    _ingest(ingestion, "contracts/MSA-TIDEWATER-001.docx")
    before = {c.id: c for c in store.current_chunks("MSA-TIDEWATER-001")}

    res = _ingest(ingestion, "amendments/AMD-MSA-TIDEWATER-001-01.md")
    assert res.version == 2
    assert res.changed_clauses == ["8. Indemnification", "11. Data Protection"]

    after = {c.id: c for c in store.current_chunks("MSA-TIDEWATER-001")}
    changed_keys = {"8", "11"}
    # Every unchanged clause keeps its exact v1 chunk (same ID, same text).
    for cid, c in before.items():
        if c.clause_key not in changed_keys:
            assert cid in after and after[cid].content == c.content
        else:
            assert cid not in after
    # The changed clauses now come only from v2 and carry the new wording.
    new = [c for c in after.values() if c.version == 2]
    assert {c.clause_key for c in new} == changed_keys
    assert any("USD 750,000" in c.content for c in new)
    # History is kept: superseded chunks stay stored, tagged with the version that replaced them.
    history = store.all_chunks("MSA-TIDEWATER-001")
    superseded = [h for h in history if not h["is_current"]]
    assert len(superseded) == res.chunks_superseded
    assert {h["superseded_in"] for h in superseded} == {2}
    versions = store.list_versions("MSA-TIDEWATER-001")
    assert [v["kind"] for v in versions] == ["original", "amendment"]


def test_second_amendment_stacks_on_the_first(ingestion, store):
    _ingest(ingestion, "contracts/MSA-IRONBRIDGE-001.md")
    _ingest(ingestion, "amendments/AMD-MSA-IRONBRIDGE-001-01.md")
    res = _ingest(ingestion, "amendments/AMD-MSA-IRONBRIDGE-001-02.md")
    assert res.version == 3
    current = store.current_chunks("MSA-IRONBRIDGE-001")
    by_version = {c.clause_heading: c.version for c in current}
    assert by_version["9. Limitation of Liability"] == 2
    assert by_version["10. Termination"] == 3
    assert by_version["1. Definitions"] == 1


def test_search_returns_only_current_wording(ingestion, store, embeddings):
    _ingest(ingestion, "contracts/MSA-TIDEWATER-001.docx")
    _ingest(ingestion, "amendments/AMD-MSA-TIDEWATER-001-01.md")
    hits = store.search(
        embeddings.embed_query("indemnity obligation capped"), 10, contract_id="MSA-TIDEWATER-001"
    )
    indemnity = [h for h in hits if h.chunk.clause_key == "8"]
    assert indemnity and all(h.chunk.version == 2 for h in indemnity)


def test_search_filters_by_vendor_and_type(ingestion, store, embeddings):
    _ingest(ingestion, "contracts/MSA-TIDEWATER-001.docx")
    _ingest(ingestion, "contracts/NDA-NORTHWIND-001.md")
    q = embeddings.embed_query("governing law")
    assert {h.chunk.contract_id for h in store.search(q, 20, vendor="northwind")} == {
        "NDA-NORTHWIND-001"
    }
    assert {h.chunk.contract_id for h in store.search(q, 20, doc_type="msa")} == {
        "MSA-TIDEWATER-001"
    }


def test_amendment_for_unknown_contract_fails(ingestion):
    with pytest.raises(ContractNotFound):
        _ingest(ingestion, "amendments/AMD-MSA-SKYLARK-001-01.md")


def test_amendment_with_unknown_clause_fails(ingestion):
    _ingest(ingestion, "contracts/NDA-NORTHWIND-001.md")
    bad = b"# Amendment\n\nAmends: NDA-NORTHWIND-001\n\n## 42. Unicorns\n\nNew text."
    with pytest.raises(AmendmentError):
        ingestion.ingest_file("bad.md", bad)


def test_delete_removes_contract_versions_and_chunks(ingestion, store):
    _ingest(ingestion, "contracts/MSA-TIDEWATER-001.docx")
    _ingest(ingestion, "amendments/AMD-MSA-TIDEWATER-001-01.md")
    n = store.delete_contract("MSA-TIDEWATER-001")
    assert n > 0
    assert store.get_contract("MSA-TIDEWATER-001") is None
    assert store.all_chunks("MSA-TIDEWATER-001") == []
    with pytest.raises(ContractNotFound):
        store.delete_contract("MSA-TIDEWATER-001")
