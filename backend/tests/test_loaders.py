import pytest

from app.services.chunking import PREAMBLE, split_clauses
from app.services.loaders import UnsupportedDocument, load_bytes, load_path
from tests.conftest import data_file


@pytest.mark.parametrize(
    "rel, contract_id, doc_type, n_clauses",
    [
        ("contracts/NDA-NORTHWIND-001.md", "NDA-NORTHWIND-001", "NDA", 9),
        ("contracts/MSA-QUILLSTONE-001.docx", "MSA-QUILLSTONE-001", "MSA", 14),
        ("contracts/MSA-REDMAPLE-001.pdf", "MSA-REDMAPLE-001", "MSA", 13),
    ],
)
def test_every_format_yields_metadata_and_numbered_clauses(rel, contract_id, doc_type, n_clauses):
    doc = load_path(data_file(rel))
    assert doc.meta["contract_id"] == contract_id
    assert doc.meta["doc_type"] == doc_type
    assert doc.meta["vendor"] != "Unknown"
    headings = [h for h, _ in split_clauses(doc.markdown) if h != PREAMBLE]
    assert len(headings) == n_clauses
    assert headings[0].startswith("1. ")


def test_amendment_is_detected_with_its_target():
    doc = load_path(data_file("amendments/AMD-MSA-TIDEWATER-001-01.md"))
    assert doc.is_amendment
    assert doc.target_contract_id == "MSA-TIDEWATER-001"
    assert doc.meta["amendment_id"] == "AMD-MSA-TIDEWATER-001-01"


def test_form_overrides_win_over_parsed_header():
    md = b"# X\n\nContract ID: A-1\nVendor: Acme\n\n## 1. Term\n\nOne year."
    doc = load_bytes("a.md", md, {"vendor": "Override Co", "doc_type": None})
    assert doc.meta["vendor"] == "Override Co"
    assert doc.meta["contract_id"] == "A-1"


def test_missing_header_falls_back_to_file_name():
    doc = load_bytes("acme-nda.md", b"## 1. Term\n\nOne year.")
    assert doc.meta["contract_id"] == "ACME-NDA"


def test_unsupported_extension_is_rejected():
    with pytest.raises(UnsupportedDocument):
        load_bytes("contract.xlsx", b"...")
