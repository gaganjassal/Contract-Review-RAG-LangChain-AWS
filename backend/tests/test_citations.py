from langchain_core.documents import Document

from app.services.citations import cited_numbers, is_refusal, resolve_citations


def _ctx(n: int) -> list[Document]:
    return [
        Document(
            page_content=f"text {i}",
            metadata={
                "chunk_id": f"C::v1::c{i}",
                "contract_id": "C",
                "version": 1,
                "clause_heading": f"{i}. Clause",
                "vendor": "V",
                "score": 0.9,
            },
        )
        for i in range(1, n + 1)
    ]


def test_parses_single_grouped_and_adjacent_citations():
    text = "Cap is USD 1M [doc 1]. Notice is 30 days [doc 2, doc 3][Doc4]. Again [doc 1]."
    assert cited_numbers(text) == [1, 2, 3, 4]


def test_tolerates_missing_space():
    assert cited_numbers("see [doc2]") == [2]


def test_ignores_non_citation_brackets():
    assert cited_numbers("Clause [A] and [2025] apply") == []


def test_out_of_range_numbers_are_reported_as_invalid():
    valid, invalid = resolve_citations("x [doc 1] y [doc 9]", _ctx(2))
    assert [c["chunk_id"] for c in valid] == ["C::v1::c1"]
    assert invalid == [9]


def test_citation_carries_clause_and_version():
    valid, _ = resolve_citations("[doc 2]", _ctx(2))
    assert valid[0]["clause_heading"] == "2. Clause"
    assert valid[0]["version"] == 1


def test_refusal_sentinel():
    assert is_refusal("NOT_IN_CONTEXT")
    assert not is_refusal("The cap is USD 1M [doc 1].")
