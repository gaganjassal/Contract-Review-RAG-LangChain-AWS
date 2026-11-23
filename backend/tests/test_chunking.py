from app.services.chunking import (
    Chunk,
    amendment_clauses,
    chunk_clauses,
    clause_key,
    make_chunk_id,
    parse_chunk_id,
    plan_amendment,
    split_clauses,
)
from app.services.loaders import load_path
from tests.conftest import data_file

CONTRACT = """# Master Services Agreement

Contract ID: MSA-TEST-001
Vendor: Test Vendor

## 1. Term

The agreement lasts two years.

## 2. Indemnification

Supplier indemnifies Customer up to USD 1,000,000.

## 3. Termination

Either party may terminate on 30 days' notice.
"""

AMENDMENT = """# Amendment No. 1

Amendment ID: AMD-MSA-TEST-001-01
Amends: MSA-TEST-001

The clause below replaces the clause with the same number.

## 2. Indemnification

Supplier indemnifies Customer up to USD 3,000,000.
"""


def _chunks(md: str, version: int = 1, **kw) -> list[Chunk]:
    return chunk_clauses(
        split_clauses(md), contract_id="MSA-TEST-001", version=version, base_metadata={}, **kw
    )


def test_chunk_id_format_and_round_trip():
    cid = make_chunk_id("MSA-TEST-001", 2, 7)
    assert cid == "MSA-TEST-001::v2::c7"
    assert parse_chunk_id(cid) == ("MSA-TEST-001", 2, 7)


def test_chunk_ids_are_deterministic():
    first = [(c.id, c.content) for c in _chunks(CONTRACT)]
    second = [(c.id, c.content) for c in _chunks(CONTRACT)]
    assert first == second
    assert [i for i, _ in first] == [f"MSA-TEST-001::v1::c{i}" for i in range(len(first))]


def test_real_contract_ids_are_deterministic_across_loads():
    path = data_file("contracts/MSA-REDMAPLE-001.pdf")
    a = chunk_clauses(
        split_clauses(load_path(path).markdown), contract_id="X", version=1, base_metadata={}
    )
    b = chunk_clauses(
        split_clauses(load_path(path).markdown), contract_id="X", version=1, base_metadata={}
    )
    assert [c.id for c in a] == [c.id for c in b]
    assert [c.content for c in a] == [c.content for c in b]


def test_a_chunk_never_spans_two_clauses():
    for c in _chunks(CONTRACT):
        assert c.content.count("## ") <= 1


def test_long_clause_is_split_but_keeps_its_heading():
    long_md = "## 4. Data Protection\n\n" + ("Supplier protects personal data. " * 120)
    chunks = chunk_clauses(
        split_clauses(long_md),
        contract_id="X",
        version=1,
        base_metadata={},
        chunk_size=400,
        chunk_overlap=50,
    )
    assert len(chunks) > 1
    assert {c.clause_heading for c in chunks} == {"4. Data Protection"}
    assert {c.clause_key for c in chunks} == {"4"}


def test_clause_key_uses_number_then_title():
    assert clause_key("7. Indemnification") == "7"
    assert clause_key("Schedule A") == "schedule a"


def test_amendment_supersedes_only_the_changed_clause():
    original = _chunks(CONTRACT)
    superseded = plan_amendment(original, amendment_clauses(AMENDMENT))
    by_id = {c.id: c for c in original}
    assert superseded, "the indemnification chunk must be superseded"
    assert {by_id[i].clause_key for i in superseded} == {"2"}
    untouched = [c for c in original if c.id not in superseded]
    assert {c.clause_key for c in untouched} >= {"1", "3"}


def test_amendment_preamble_is_not_a_clause():
    assert [h for h, _ in amendment_clauses(AMENDMENT)] == ["2. Indemnification"]


def test_embedding_text_adds_contract_context_but_keeps_content():
    from app.services.chunking import embedding_text

    c = _chunks(CONTRACT)[-1]
    c.metadata = {"title": "Master Services Agreement", "vendor": "Skylark", "doc_type": "MSA"}
    text = embedding_text(c)
    assert text.startswith("Master Services Agreement | Skylark | MSA | 3. Termination\n")
    assert text.endswith(c.content)
