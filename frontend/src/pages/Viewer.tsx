import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api } from "../api";
import type { Clause } from "../types";

// PDF.js is most of the app's JavaScript; load it only when a PDF is actually shown.
const PdfView = lazy(() => import("../components/PdfView"));

/** One contract: original document (PDF rendered, others as clauses), the selected clause
 *  highlighted, its earlier wording, and the version timeline. */
export function Viewer() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const selected = params.get("clause");
  const contract = useQuery({ queryKey: ["contract", id], queryFn: () => api.contract(id) });
  const clauses = useQuery({ queryKey: ["clauses", id], queryFn: () => api.clauses(id) });
  const [view, setView] = useState<"document" | "clauses">("document");

  const list = clauses.data?.clauses ?? [];
  const active = list.find((c) => c.clause_key === selected) ?? null;
  const original = contract.data?.versions.find((v) => v.version === 1);
  const isPdf = original?.source.toLowerCase().endsWith(".pdf") ?? false;

  useEffect(() => {
    if (!isPdf || view === "clauses") {
      document.getElementById(`clause-${selected}`)?.scrollIntoView({ block: "center" });
    }
  }, [selected, isPdf, view, clauses.data]);

  if (contract.isError) return <p className="error">{(contract.error as Error).message}</p>;
  if (!contract.data || !clauses.data) return <p className="muted">Loading…</p>;
  const c = contract.data;

  // The PDF is version 1. Highlight the clause's v1 wording there; if it was amended, the
  // current wording is shown next to it.
  const v1Text = active?.versions.find((v) => v.version === 1)?.text ?? active?.text;

  return (
    <>
      <p className="small">
        <Link to="/library">← Library</Link>
      </p>
      <h1>{c.contract_id}</h1>
      <p className="muted">
        {c.title} · {c.vendor} · <span className="badge">{c.doc_type}</span> · current version v
        {c.current_version}
      </p>

      <div className="split">
        <aside className="panel">
          <h3 style={{ marginTop: 0 }}>Clauses</h3>
          <div className="toc">
            {list.map((cl) => (
              <button
                key={cl.clause_key}
                type="button"
                className={cl.clause_key === selected ? "active" : ""}
                onClick={() => setParams({ clause: cl.clause_key })}
              >
                {cl.clause_heading}
                {cl.current_version > 1 && <span className="badge warn"> v{cl.current_version}</span>}
              </button>
            ))}
          </div>
          <h3>Version history</h3>
          <ol className="timeline">
            {c.versions.map((v) => (
              <li key={v.version}>
                <strong>v{v.version}</strong> {v.kind === "original" ? "original" : v.amendment_id}
                <div className="muted">{v.source}</div>
                {v.changed_clauses.length > 0 && <div>changed: {v.changed_clauses.join(", ")}</div>}
                <button
                  type="button"
                  className="link"
                  onClick={() => api.openFile(c.contract_id, v.version).catch((e) => alert(e))}
                >
                  open file
                </button>
              </li>
            ))}
          </ol>
        </aside>

        <section>
          {isPdf && (
            <div className="row" style={{ marginBottom: 8 }}>
              <button type="button" className={`btn ${view === "document" ? "primary" : ""}`}
                      onClick={() => setView("document")}>
                Original PDF
              </button>
              <button type="button" className={`btn ${view === "clauses" ? "primary" : ""}`}
                      onClick={() => setView("clauses")}>
                Clauses (current text)
              </button>
            </div>
          )}
          {isPdf && view === "document" ? (
            <>
              {active && active.current_version > 1 && <AmendedNote clause={active} />}
              <Suspense fallback={<p className="muted">Loading the PDF viewer…</p>}>
                <PdfView url={api.fileUrl(c.contract_id, 1)} highlight={v1Text} />
              </Suspense>
            </>
          ) : (
            <div className="panel">
              {list.map((cl) => (
                <ClauseBlock key={cl.clause_key} clause={cl} active={cl.clause_key === selected} />
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}

function AmendedNote({ clause }: { clause: Clause }) {
  return (
    <div className="panel" style={{ marginBottom: 12 }} role="note">
      <span className="badge warn">amended in v{clause.current_version}</span>{" "}
      <strong>{clause.clause_heading}</strong>: the PDF below is the original (v1). Current
      wording:
      <div className="clause hl" style={{ marginTop: 8 }}>
        <ClauseText text={clause.text} />
      </div>
    </div>
  );
}

/** Clause text is stored as Markdown ("## 10. Termination ..."); render it as formatted text. */
function ClauseText({ text }: { text: string }) {
  return (
    <div className="clause-text">
      <ReactMarkdown>{text}</ReactMarkdown>
    </div>
  );
}

function ClauseBlock({ clause, active }: { clause: Clause; active: boolean }) {
  const [open, setOpen] = useState(false);
  const older = clause.versions.filter((v) => !v.is_current);
  return (
    <div id={`clause-${clause.clause_key}`} className={`clause ${active ? "hl" : ""}`}
         data-testid={active ? "active-clause" : undefined}>
      {clause.current_version > 1 && (
        <span className="badge warn">amended in v{clause.current_version}</span>
      )}
      <ClauseText text={clause.text} />
      {older.length > 0 && (
        <div>
          <button type="button" className="btn small" style={{ marginTop: 8 }}
                  onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Show"} earlier wording ({older.map((v) => `v${v.version}`).join(", ")})
          </button>
          {open &&
            older.map((v) => (
              <div key={v.version} className="history">
                <strong>v{v.version}</strong> (superseded)
                <ClauseText text={v.text} />
              </div>
            ))}
        </div>
      )}
    </div>
  );
}
