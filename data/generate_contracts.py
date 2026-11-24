"""Generate the synthetic ContractReview corpus.

Creates, deterministically (fixed seed):
  data/contracts/   40 contracts - NDA, MSA and SOW with 10 fictional vendors, plus 10
                    employment agreements - as Markdown, DOCX and PDF (to exercise every loader)
  data/amendments/  8 amendments that replace specific clauses (indemnity cap, termination
                    notice, governing law, ...)
  data/playbook.md  the firm's negotiation playbook (>4K tokens, used for prompt caching in Phase 2)

Every company and person here is fictional. Re-run with:
    python data/generate_contracts.py
"""

from __future__ import annotations

import io
import random
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from docx import Document as DocxDocument
from fpdf import FPDF

ROOT = Path(__file__).resolve().parent
CLIENT = "Corvane Industries Inc."
SEED = 21
FIXED_DATE = datetime(2025, 1, 1, tzinfo=UTC)  # stamped into DOCX/PDF so output is reproducible

VENDORS = [
    ("NORTHWIND", "Northwind Analytics Ltd."),
    ("BLUEHARBOR", "Blue Harbor Logistics LLC"),
    ("QUILLSTONE", "Quillstone Software GmbH"),
    ("REDMAPLE", "Red Maple Facilities Corp."),
    ("SKYLARK", "Skylark Cloud Services Inc."),
    ("IRONBRIDGE", "Ironbridge Security Partners"),
    ("LUMEN", "Lumen Grove Marketing Co."),
    ("TIDEWATER", "Tidewater Data Systems Ltd."),
    ("ORCHARD", "Orchard Lane Consulting LLP"),
    ("COPPERLINE", "Copperline Hardware Supply Inc."),
]

EMPLOYEES = [
    ("Priya Natarajan", "Senior Data Engineer"),
    ("Marcus Oyelaran", "Product Manager"),
    ("Elena Varga", "Financial Controller"),
    ("Tomasz Wierzbicki", "Site Reliability Engineer"),
    ("Aiko Matsuda", "UX Researcher"),
    ("Daniel Okafor", "Procurement Lead"),
    ("Sofia Lindqvist", "Legal Counsel"),
    ("Rahul Mehta", "Machine Learning Engineer"),
    ("Grace Achterberg", "Customer Success Manager"),
    ("Luis Carvajal", "Security Analyst"),
]

LAWS = ["the State of New York", "the State of Delaware", "the Province of Ontario",
        "England and Wales", "the State of California"]


@dataclass
class Contract:
    contract_id: str
    title: str
    vendor: str
    doc_type: str
    effective: str
    clauses: list[tuple[str, str]] = field(default_factory=list)  # (heading, body)

    def header_lines(self) -> list[str]:
        corvane_name, corvane_title = _pick(CORVANE_SIGNERS, self.contract_id)
        if self.doc_type == "EMPLOYMENT":
            counter = f"Signed by the Employee: {self.vendor}"
        else:
            first = _pick(SIGNER_FIRST, self.contract_id + "f")
            last = _pick(SIGNER_LAST, self.contract_id + "l")
            title = _pick(SIGNER_TITLES, self.contract_id + "t")
            counter = f"Signed for {self.vendor}: {first} {last}, {title}"
        return [
            f"Contract ID: {self.contract_id}",
            f"Vendor: {self.vendor}",
            f"Document Type: {self.doc_type}",
            f"Effective Date: {self.effective}",
            f"Signed for {CLIENT}: {corvane_name}, {corvane_title}",
            counter,
        ]


# Signatories (fictional). Chosen by hashing the contract ID - not with the seeded rng - so adding
# them did not shift any other generated value.
CORVANE_SIGNERS = [
    ("Helena Brandt", "General Counsel"),
    ("Omar Siddiqui", "Chief Procurement Officer"),
    ("Julia Ferreira", "VP Operations"),
]
SIGNER_FIRST = ["Nadia", "Victor", "Ingrid", "Kwame", "Mei", "Rafael", "Olga", "Tariq", "Lena",
                "Samuel"]
SIGNER_LAST = ["Okonkwo", "Haldane", "Petrov", "Castellano", "Whitfield", "Nakamura", "Duval",
               "Brennan", "Aziz", "Sorensen"]
SIGNER_TITLES = ["Managing Director", "Chief Executive Officer", "Head of Legal",
                 "VP Commercial", "Director of Operations"]


def _pick(options: list, key: str):
    return options[sum(map(ord, key)) * 31 % len(options)]


def money(n: int) -> str:
    return f"USD {n:,}"


# ---------------------------------------------------------------------------
# Clause templates
# ---------------------------------------------------------------------------

def msa(code: str, vendor: str, rng: random.Random, escrow: bool) -> Contract:
    p = {
        "net": rng.choice([30, 45, 60]),
        "cap_mult": rng.choice([1, 2, 3]),
        "indem_cap": rng.choice([500_000, 1_000_000, 2_000_000, 5_000_000]),
        "notice": rng.choice([30, 60, 90]),
        "law": rng.choice(LAWS),
        "term": rng.choice([2, 3, 5]),
        "breach_hours": rng.choice([24, 48, 72]),
    }
    c = Contract(f"MSA-{code}-001", "Master Services Agreement", vendor, "MSA",
                 f"2025-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}")
    c.clauses = [
        ("Definitions", f'"Services" means the services described in each Statement of Work. '
         f'"Customer" means {CLIENT}. "Supplier" means {vendor}. "Fees" means the amounts '
         "payable under Clause 4."),
        ("Services", "Supplier shall perform the Services in a professional and workmanlike "
         "manner, using appropriately skilled personnel, and in accordance with each Statement "
         "of Work executed under this Agreement."),
        ("Term", f"This Agreement starts on the Effective Date and continues for {p['term']} years, "
         "then renews automatically for successive one-year periods unless either party gives "
         "written notice of non-renewal at least 90 days before the end of the current term."),
        ("Fees and Payment", f"Customer shall pay undisputed invoices within {p['net']} days of "
         "receipt. Late amounts accrue interest at 1 percent per month. Customer may withhold "
         "disputed amounts in good faith while the parties resolve the dispute."),
        ("Confidentiality", "Each party shall protect the other party's Confidential Information "
         "with at least the same care it uses for its own, and no less than reasonable care, "
         "and shall use it only to perform this Agreement."),
        ("Intellectual Property", "Customer owns all deliverables created specifically for "
         "Customer upon full payment. Supplier keeps its pre-existing materials and grants "
         "Customer a perpetual, royalty-free licence to use them as part of the deliverables."),
        ("Warranties", "Supplier warrants that the Services will conform to the applicable "
         "Statement of Work for 90 days after acceptance, and will re-perform non-conforming "
         "Services at no additional charge."),
        ("Indemnification", f"Supplier shall defend and indemnify Customer against third-party "
         "claims arising from Supplier's negligence, wilful misconduct or infringement of "
         f"intellectual property rights. Supplier's total indemnity obligation is capped at "
         f"{money(p['indem_cap'])}, except for claims of infringement, which are uncapped."),
        ("Limitation of Liability", f"Except for indemnity obligations and breaches of "
         f"confidentiality, each party's total liability is limited to {p['cap_mult']} times the "
         "Fees paid in the 12 months before the claim. Neither party is liable for indirect or "
         "consequential losses."),
        ("Termination", f"Either party may terminate this Agreement for convenience on "
         f"{p['notice']} days' written notice. Either party may terminate immediately if the other "
         "commits a material breach that is not cured within 30 days of written notice."),
        ("Data Protection", f"Supplier shall process personal data only on Customer's documented "
         f"instructions and shall notify Customer of any personal data breach within "
         f"{p['breach_hours']} hours of becoming aware of it."),
    ]
    if escrow:
        # The deposit reference is a pure identifier: the three escrow clauses are otherwise
        # near-identical, so only exact keyword matching (BM25) can tell them apart by it.
        # Derived from the vendor code (no rng call) so other generated values don't shift.
        ref = f"ESC-{code[:4]}-{sum(map(ord, code)) * 37 % 9000 + 1000}"
        c.clauses.append(("Source Code Escrow", "Supplier shall deposit the source code of any "
                          "licensed software with an independent escrow agent (the SCEA "
                          f"arrangement, deposit reference {ref}) and update the deposit within "
                          "30 days of each major release. Release events are insolvency, "
                          "cessation of business and failure to support the software for 60 "
                          "days."))
    c.clauses += [
        ("Governing Law", f"This Agreement is governed by the laws of {p['law']}, and the courts "
         "of that jurisdiction have exclusive jurisdiction over any dispute."),
        ("General", "This Agreement, with its Statements of Work, is the entire agreement between "
         "the parties. Amendments must be in writing and signed by both parties."),
    ]
    return c


def nda(code: str, vendor: str, rng: random.Random) -> Contract:
    years = rng.choice([2, 3, 5])
    law = rng.choice(LAWS)
    c = Contract(f"NDA-{code}-001", "Mutual Non-Disclosure Agreement", vendor, "NDA",
                 f"2024-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}")
    c.clauses = [
        ("Purpose", f"{CLIENT} and {vendor} wish to evaluate a possible business relationship "
         "(the Purpose) and need to share confidential information to do so."),
        ("Definition of Confidential Information", "Confidential Information means any "
         "non-public business, technical or financial information disclosed by one party to the "
         "other, whether oral, written or electronic, that is marked or reasonably understood "
         "to be confidential."),
        ("Obligations", "The receiving party shall use Confidential Information only for the "
         "Purpose, limit disclosure to employees and advisers who need to know it, and protect "
         "it with reasonable care."),
        ("Exclusions", "Obligations do not apply to information that is public through no fault "
         "of the receiving party, was already known to it, is independently developed, or is "
         "lawfully received from a third party."),
        ("Term", f"This Agreement lasts {years} years from the Effective Date. Confidentiality "
         f"obligations survive for {years} years after termination, and indefinitely for trade "
         "secrets."),
        ("Return of Materials", "On request, the receiving party shall return or destroy all "
         "Confidential Information within 15 days and confirm this in writing."),
        ("Remedies", "Each party agrees that a breach may cause irreparable harm and that the "
         "disclosing party may seek injunctive relief in addition to any other remedy."),
        ("Governing Law", f"This Agreement is governed by the laws of {law}."),
        ("General", "Neither party may assign this Agreement without the other's written consent. "
         "No licence is granted except as expressly stated."),
    ]
    return c


def sow(code: str, vendor: str, rng: random.Random) -> Contract:
    project = rng.choice(["data warehouse migration", "warehouse robotics pilot",
                          "customer portal redesign", "network security assessment",
                          "ERP integration", "brand refresh campaign"])
    fee = rng.choice([85_000, 140_000, 260_000, 410_000])
    accept = rng.choice([10, 15, 20])
    c = Contract(f"SOW-{code}-001", "Statement of Work No. 1", vendor, "SOW",
                 f"2025-{rng.randint(1, 11):02d}-{rng.randint(1, 28):02d}")
    c.clauses = [
        ("Scope", f"Supplier shall deliver a {project} for {CLIENT} as described in this "
         "Statement of Work."),
        ("Deliverables", "Deliverables are a project plan, a design document, the implemented "
         "solution, user documentation and a handover session for Customer staff."),
        ("Timeline", f"Work starts within 10 business days of signature and completes within "
         f"{rng.choice([12, 16, 24])} weeks, following the milestone plan in Appendix A."),
        ("Fees", f"The fixed fee is {money(fee)}, invoiced 30 percent at kickoff, 40 percent at "
         "design approval and 30 percent at final acceptance."),
        ("Acceptance", f"Customer shall accept or reject each deliverable within {accept} business "
         "days of delivery. A deliverable not rejected in writing within that period is deemed "
         "accepted."),
        ("Change Control", "Any change to scope, timeline or fees requires a written change "
         "request approved by both parties' project sponsors."),
        ("Personnel", "Supplier shall assign a named project lead and shall not replace key "
         "personnel without Customer's prior written approval, not to be unreasonably withheld."),
        ("Termination", "Customer may terminate this Statement of Work on 15 days' written notice "
         "and shall pay for work performed up to the termination date."),
        ("Relationship to MSA", f"This Statement of Work is governed by the Master Services "
         f"Agreement MSA-{code}-001. If they conflict, the Master Services Agreement prevails."),
    ]
    return c


def employment(idx: int, name: str, role: str, rng: random.Random) -> Contract:
    salary = rng.choice([92_000, 118_000, 135_000, 160_000, 185_000])
    weeks = rng.choice([2, 4, 8])
    months = rng.choice([6, 12])
    law = rng.choice(LAWS)
    c = Contract(f"EMP-{idx:03d}", "Employment Agreement", name, "EMPLOYMENT",
                 f"2025-{rng.randint(1, 10):02d}-{rng.randint(1, 28):02d}")
    c.clauses = [
        ("Position", f"{CLIENT} employs {name} as {role}, reporting to the head of the relevant "
         "department."),
        ("Compensation", f"The base salary is {money(salary)} per year, paid in equal "
         "instalments on the regular payroll schedule and reviewed annually."),
        ("Benefits", "The Employee may take part in the Company's health, retirement and "
         "paid-leave plans under their terms, including 25 days of paid annual leave."),
        ("Hours of Work", "Normal hours are 40 per week. The role is hybrid, with at least two "
         "days per week in the office."),
        ("Confidentiality", "The Employee shall keep the Company's confidential information "
         "secret during and after employment."),
        ("Non-Solicitation", f"For {months} months after employment ends, the Employee shall not "
         "solicit Company employees or customers with whom the Employee dealt."),
        ("Termination", f"Either party may end employment on {weeks} weeks' written notice. The "
         "Company may pay salary in lieu of notice."),
        ("Intellectual Property Assignment", "All work product created in the course of "
         "employment belongs to the Company, and the Employee assigns all rights in it."),
        ("Governing Law", f"This Agreement is governed by the laws of {law}."),
    ]
    return c


# ---------------------------------------------------------------------------
# Amendments: (contract_id, amendment number, {clause heading: new body})
# ---------------------------------------------------------------------------

AMENDMENTS = [
    ("MSA-NORTHWIND-001", 1, {"Indemnification": "Supplier shall defend and indemnify Customer "
     "against third-party claims arising from Supplier's negligence, wilful misconduct or "
     "infringement. Supplier's total indemnity obligation is capped at USD 3,500,000, and "
     "claims of infringement are now subject to the same cap."}),
    ("MSA-SKYLARK-001", 1, {"Termination": "Either party may terminate this Agreement for "
     "convenience on 120 days' written notice. Either party may terminate immediately if the "
     "other commits a material breach that is not cured within 30 days of written notice."}),
    ("MSA-QUILLSTONE-001", 1, {"Governing Law": "This Agreement is governed by the laws of "
     "England and Wales, and the courts of London have exclusive jurisdiction over any dispute."}),
    ("MSA-TIDEWATER-001", 1, {
        "Indemnification": "Supplier shall defend and indemnify Customer against third-party "
        "claims arising from Supplier's negligence, wilful misconduct or infringement. "
        "Supplier's total indemnity obligation is capped at USD 750,000.",
        "Data Protection": "Supplier shall process personal data only on Customer's documented "
        "instructions and shall notify Customer of any personal data breach within 24 hours."}),
    ("NDA-BLUEHARBOR-001", 1, {"Term": "This Agreement lasts 7 years from the Effective Date. "
     "Confidentiality obligations survive for 7 years after termination, and indefinitely for "
     "trade secrets."}),
    ("MSA-IRONBRIDGE-001", 1, {"Limitation of Liability": "Except for indemnity obligations and "
     "breaches of confidentiality, each party's total liability is limited to 4 times the Fees "
     "paid in the 12 months before the claim."}),
    ("MSA-IRONBRIDGE-001", 2, {"Termination": "Either party may terminate this Agreement for "
     "convenience on 45 days' written notice. Either party may terminate immediately for an "
     "uncured material breach after 15 days' written notice."}),
    ("NDA-ORCHARD-001", 1, {"Governing Law": "This Agreement is governed by the laws of the "
     "Province of Ontario."}),
]


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------

def to_markdown(title: str, header: list[str], clauses: list[tuple[str, str]],
                numbers: list[int] | None = None) -> str:
    numbers = numbers or list(range(1, len(clauses) + 1))
    out = [f"# {title}", "", *header, ""]
    for n, (h, body) in zip(numbers, clauses, strict=True):
        out += [f"## {n}. {h}", "", body, ""]
    return "\n".join(out)


def write_text(path: Path, text: str) -> None:
    # LF on every OS, so a re-run on Windows doesn't show every file as changed.
    path.write_text(text, encoding="utf-8", newline="\n")


def _zip_with_fixed_dates(data: bytes) -> bytes:
    """Re-pack a .docx (a zip) with a fixed timestamp on every entry, for byte-identical runs."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            info = zipfile.ZipInfo(item.filename, date_time=FIXED_DATE.timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(info, src.read(item.filename))
    return out.getvalue()


def write_docx(path: Path, c: Contract) -> None:
    doc = DocxDocument()
    doc.add_heading(c.title, level=1)
    for line in c.header_lines():
        doc.add_paragraph(line)
    for n, (h, body) in enumerate(c.clauses, 1):
        doc.add_heading(f"{n}. {h}", level=2)
        doc.add_paragraph(body)
    props = doc.core_properties
    props.title = c.title
    props.author = props.last_modified_by = "ContractReview data generator"
    props.created = props.modified = FIXED_DATE.replace(tzinfo=None)
    props.revision = 1
    buf = io.BytesIO()
    doc.save(buf)
    path.write_bytes(_zip_with_fixed_dates(buf.getvalue()))


def write_pdf(path: Path, c: Contract) -> None:
    pdf = FPDF()
    pdf.set_creation_date(FIXED_DATE)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_title(c.title)
    pdf.set_font("Helvetica", "B", 15)
    pdf.multi_cell(0, 8, c.title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for line in c.header_lines():
        pdf.multi_cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    for n, (h, body) in enumerate(c.clauses, 1):
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 11)
        pdf.multi_cell(0, 7, f"{n}. {h}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 5, body, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(path))


def build_contracts(rng: random.Random) -> list[Contract]:
    contracts: list[Contract] = []
    escrow_codes = {"QUILLSTONE", "SKYLARK", "TIDEWATER"}
    for code, vendor in VENDORS:
        contracts.append(nda(code, vendor, rng))
        contracts.append(msa(code, vendor, rng, escrow=code in escrow_codes))
        contracts.append(sow(code, vendor, rng))
    for i, (name, role) in enumerate(EMPLOYEES, 1):
        contracts.append(employment(i, name, role, rng))
    return contracts


def main() -> None:
    rng = random.Random(SEED)
    out_c, out_a = ROOT / "contracts", ROOT / "amendments"
    for d in (out_c, out_a):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)

    contracts = build_contracts(rng)
    by_id = {c.contract_id: c for c in contracts}
    for i, c in enumerate(contracts):
        if i % 5 == 2:
            write_docx(out_c / f"{c.contract_id}.docx", c)
        elif i % 7 == 3:
            write_pdf(out_c / f"{c.contract_id}.pdf", c)
        else:
            md = to_markdown(c.title, c.header_lines(), c.clauses)
            write_text(out_c / f"{c.contract_id}.md", md)

    for cid, n, changes in AMENDMENTS:
        base = by_id[cid]
        headings = [h for h, _ in base.clauses]
        numbers = [headings.index(h) + 1 for h in changes]
        header = [
            f"Amendment ID: AMD-{cid}-{n:02d}",
            f"Amends: {cid}",
            f"Vendor: {base.vendor}",
            f"Document Type: {base.doc_type}",
            f"Effective Date: 2026-{n + 2:02d}-01",
            "",
            f"The parties agree that the clauses below replace the clauses with the same number "
            f"in {cid}. All other clauses remain unchanged.",
        ]
        md = to_markdown(f"Amendment No. {n} to {base.title}", header, list(changes.items()),
                         numbers)
        write_text(out_a / f"AMD-{cid}-{n:02d}.md", md)

    write_text(ROOT / "playbook.md", build_playbook())
    counts = {ext: len(list(out_c.glob(f"*.{ext}"))) for ext in ("md", "docx", "pdf")}
    print(f"contracts: {len(contracts)} {counts} | amendments: {len(AMENDMENTS)}")


# ---------------------------------------------------------------------------
# Playbook
# ---------------------------------------------------------------------------

PLAYBOOK_TOPICS = [
    ("Indemnification", "Supplier indemnifies for negligence, wilful misconduct and IP "
     "infringement; IP infringement is uncapped; other indemnities capped at no less than "
     "USD 1,000,000 or 2x annual fees, whichever is higher.",
     "Accept a cap of 1x annual fees for low-risk services under USD 100,000 per year.",
     "Mutual indemnities that make Corvane cover the supplier's own negligence; caps that "
     "include IP infringement; carve-outs that exclude data breaches."),
    ("Limitation of Liability", "Each party's liability capped at 2x fees paid in the prior "
     "12 months, with carve-outs for indemnity, confidentiality and data protection breaches.",
     "1x fees for commodity services; never below USD 250,000 in absolute terms.",
     "Caps measured on fees for a single SOW; exclusion of lost data as a 'consequential' loss."),
    ("Termination", "Corvane may terminate for convenience on no more than 60 days' notice; "
     "the supplier may not terminate for convenience during the initial term.",
     "Mutual convenience termination with 90 days' notice if the supplier gives transition "
     "assistance at current rates.",
     "Notice periods over 90 days; termination fees; supplier rights to suspend services "
     "over disputed invoices."),
    ("Governing Law", "Laws of the State of New York, courts of New York County.",
     "Delaware or Ontario for suppliers headquartered there; England and Wales only with "
     "General Counsel approval.",
     "Arbitration in a third country; supplier-home jurisdiction without approval; "
     "jury-waiver clauses that are one-sided."),
    ("Payment Terms", "Net 45 days from receipt of a correct invoice; disputed amounts may be "
     "withheld in good faith.",
     "Net 30 for small suppliers with fewer than 50 employees.",
     "Interest above 1 percent per month; automatic price escalators above CPI."),
    ("Confidentiality", "Mutual obligations, reasonable-care standard, survival of at least 3 "
     "years and indefinite protection for trade secrets.",
     "2 years' survival for low-sensitivity evaluations.",
     "Residuals clauses letting the supplier reuse anything retained in memory; missing "
     "return-or-destroy obligations."),
    ("Data Protection", "Process personal data only on instructions; notify breaches within "
     "48 hours; sub-processors listed and approved.",
     "72 hours' notification if the supplier holds a current SOC 2 Type II report.",
     "No breach notification deadline; unrestricted offshore transfers; no audit rights."),
    ("Intellectual Property", "Corvane owns all bespoke deliverables on payment; the supplier "
     "licenses background IP perpetually and royalty-free.",
     "Joint ownership of generic tooling if Corvane keeps a free, perpetual licence.",
     "Supplier ownership of deliverables; licences that end with the agreement."),
    ("Source Code Escrow", "Required for any business-critical licensed software; deposits "
     "verified annually; release on insolvency or 60 days without support.",
     "Escrow can be waived for SaaS with documented exit and data-export rights.",
     "Release triggers limited to insolvency only; no verification rights."),
    ("Non-Solicitation", "Employees: 12 months for customers and staff they dealt with.",
     "6 months for junior roles.",
     "Non-compete clauses; restrictions that cover all customers regardless of contact."),
    ("Acceptance", "Corvane has at least 15 business days to test each deliverable; deemed "
     "acceptance only after a written reminder.",
     "10 business days for minor deliverables.",
     "Deemed acceptance on delivery; acceptance tied to payment."),
    ("Assignment", "No assignment without consent, except to an affiliate or a successor in "
     "a merger.",
     "Supplier may assign to an affiliate with notice.",
     "Free assignment to any third party; assignment of receivables to factoring companies."),
]

DOC_TYPE_NOTES = {
    "NDA": "NDAs are low-risk but frequent. Review against the Confidentiality, Governing Law "
           "and Assignment positions only, and approve standard mutual NDAs without escalation.",
    "MSA": "MSAs set the legal terms for every SOW under them. Review every topic in this "
           "playbook. Escalate any red flag on Indemnification, Limitation of Liability or Data "
           "Protection to the General Counsel.",
    "SOW": "SOWs must not override the MSA. Check Acceptance, Fees, Change Control and "
           "Termination, and confirm that the SOW names the MSA it falls under.",
    "EMPLOYMENT": "Employment agreements follow the HR template. Check Non-Solicitation, "
                  "Intellectual Property Assignment and Governing Law, and never accept a "
                  "non-compete clause.",
}


def build_playbook() -> str:
    lines = [
        "# Corvane Industries - Contract Negotiation Playbook",
        "",
        "Owner: Office of the General Counsel. Version 4.2. Applies to every contract that "
        "Corvane signs with a supplier or an employee. Reviewers compare each clause with the "
        "preferred position, accept the fallback position only where its condition is met, and "
        "escalate red flags.",
        "",
        "## How to use this playbook",
        "",
        "1. Identify the contract type and read its section below.",
        "2. For each clause, record whether it matches the preferred position, the fallback "
        "position, or neither.",
        "3. Cite the exact clause number when you report a deviation.",
        "4. Escalate red flags to the General Counsel before signature.",
        "",
    ]
    for dt, note in DOC_TYPE_NOTES.items():
        lines += [f"## Contract type: {dt}", "", note, ""]
        for topic, pref, fallback, flags in PLAYBOOK_TOPICS:
            lines += [
                f"### {dt} - {topic}",
                "",
                f"- **Preferred position:** {pref}",
                f"- **Fallback position:** {fallback}",
                f"- **Red flags:** {flags}",
                f"- **Reviewer note:** For a {dt}, quote the {topic.lower()} clause verbatim in "
                "the review memo, state which position it matches, and list the exact wording "
                "that must change to reach the preferred position.",
                "",
            ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
