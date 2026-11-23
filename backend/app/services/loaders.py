"""Document loaders: PDF, DOCX and Markdown -> one normalised Markdown string + metadata.

Every format is converted to the same Markdown shape (`# Title`, `## 7. Clause`) so that a
single clause-aware splitter works for all of them:

- Markdown: used as is.
- DOCX:     Word heading styles become `#` / `##`.
- PDF:      text has no structure, so numbered clause lines ("7. Indemnification") are
            detected with a regex and promoted to `##` headings.

The header block at the top of every contract ("Contract ID: ...", "Vendor: ...") supplies the
metadata. An amendment carries "Amends: <contract id>" instead.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

SUPPORTED = {".md", ".markdown", ".txt", ".pdf", ".docx"}

_CLAUSE_LINE = re.compile(r"^\s*(\d{1,2})\.\s+([A-Z][A-Za-z0-9 ,&/'()-]{2,80})\s*$")
_FIELD = re.compile(
    r"^\s*(Contract ID|Amendment ID|Amends|Vendor|Document Type|Effective Date)"
    r"\s*:\s*(.+?)\s*$",
    re.MULTILINE,
)
_FIELD_KEYS = {
    "Contract ID": "contract_id",
    "Amendment ID": "amendment_id",
    "Amends": "amends",
    "Vendor": "vendor",
    "Document Type": "doc_type",
    "Effective Date": "effective_date",
}


class UnsupportedDocument(ValueError):
    pass


@dataclass
class ParsedDocument:
    markdown: str
    title: str
    source: str
    meta: dict[str, str] = field(default_factory=dict)

    @property
    def is_amendment(self) -> bool:
        return "amends" in self.meta

    @property
    def target_contract_id(self) -> str:
        return self.meta.get("amends") or self.meta["contract_id"]


def _docx_to_markdown(data: bytes) -> str:
    doc = DocxDocument(io.BytesIO(data))
    lines: list[str] = []
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        if style in {"title", "heading 1"}:
            lines += [f"# {text}", ""]
        elif style.startswith("heading"):
            lines += [f"## {text}", ""]
        else:
            lines += [text, ""]
    return "\n".join(lines)


def _pdf_to_markdown(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    raw = "\n".join(page.extract_text() or "" for page in reader.pages)
    out: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            out.extend([" ".join(paragraph), ""])
            paragraph.clear()

    for i, line in enumerate(raw.splitlines()):
        line = line.strip()
        if not line:
            flush()
            continue
        if i == 0 and not out:
            out += [f"# {line}", ""]
        elif _CLAUSE_LINE.match(line):
            flush()
            out += [f"## {line}", ""]
        elif _FIELD.match(line):
            flush()
            out.append(line)
        else:
            paragraph.append(line)
    flush()
    return "\n".join(out)


def _parse_meta(markdown: str) -> dict[str, str]:
    head = markdown[:2000]
    return {_FIELD_KEYS[k]: v for k, v in _FIELD.findall(head)}


def _title(markdown: str, fallback: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def load_bytes(
    filename: str, data: bytes, overrides: dict[str, str | None] | None = None
) -> ParsedDocument:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise UnsupportedDocument(f"Unsupported file type {ext!r}; use one of {sorted(SUPPORTED)}")
    if ext == ".pdf":
        markdown = _pdf_to_markdown(data)
    elif ext == ".docx":
        markdown = _docx_to_markdown(data)
    else:
        markdown = data.decode("utf-8-sig")

    meta = _parse_meta(markdown)
    meta.update({k: v for k, v in (overrides or {}).items() if v})
    if "contract_id" not in meta and "amends" not in meta:
        meta["contract_id"] = Path(filename).stem.upper()
    meta.setdefault("vendor", "Unknown")
    meta.setdefault("doc_type", "UNKNOWN")
    meta["doc_type"] = meta["doc_type"].upper()
    return ParsedDocument(
        markdown=markdown,
        title=_title(markdown, Path(filename).stem),
        source=Path(filename).name,
        meta=meta,
    )


def load_path(path: str | Path) -> ParsedDocument:
    p = Path(path)
    return load_bytes(p.name, p.read_bytes())
