import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api";
import { CitedAnswer } from "../components/CitedAnswer";
import { useOpenCitation } from "../components/useOpenCitation";
import type { Citation } from "../types";

const TOPICS = [
  "indemnity cap",
  "limitation of liability",
  "termination for convenience notice",
  "data breach notification deadline",
  "governing law",
  "payment terms",
];

/** Side-by-side clause comparison: pick parties and a topic, get a cited table plus the
 *  full text of each party's cited clauses next to each other. */
export function Compare() {
  const contracts = useQuery({ queryKey: ["contracts"], queryFn: api.contracts });
  const vendors = [...new Set((contracts.data ?? []).filter((c) => c.doc_type !== "EMPLOYMENT")
    .map((c) => c.vendor))].sort();
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [topic, setTopic] = useState(TOPICS[0]);
  const [custom, setCustom] = useState("");
  const open = useOpenCitation();
  const run = useMutation({ mutationFn: api.compare });

  const question =
    custom.trim() || (a && b ? `Compare the ${topic} of ${a} and ${b.replace(/\.$/, "")}.` : "");
  const byContract = new Map<string, Citation[]>();
  for (const c of run.data?.citations ?? []) {
    byContract.set(c.contract_id, [...(byContract.get(c.contract_id) ?? []), c]);
  }

  return (
    <>
      <h1>Compare</h1>
      <p className="muted">
        The question is split into one sub-question per party, each searched separately, then
        answered as one table. Every cell is cited.
      </p>
      <div className="panel grid2">
        <label>Party A
          <select value={a} onChange={(e) => setA(e.target.value)} aria-label="Party A">
            <option value="">Choose…</option>
            {vendors.map((v) => <option key={v}>{v}</option>)}
          </select>
        </label>
        <label>Party B
          <select value={b} onChange={(e) => setB(e.target.value)} aria-label="Party B">
            <option value="">Choose…</option>
            {vendors.map((v) => <option key={v}>{v}</option>)}
          </select>
        </label>
        <label>Topic
          <select value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Topic">
            {TOPICS.map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <label>…or write your own
          <input type="text" value={custom} placeholder="e.g. Which NDA lasts longer, Skylark's or Copperline's?"
                 onChange={(e) => setCustom(e.target.value)} />
        </label>
      </div>
      <div className="row" style={{ margin: "12px 0" }}>
        <button type="button" className="btn primary" disabled={!question || run.isPending}
                onClick={() => run.mutate(question)}>
          {run.isPending ? "Comparing…" : "Compare"}
        </button>
        {question && <span className="muted small">{question}</span>}
      </div>
      {run.isError && <p className="error">{(run.error as Error).message}</p>}
      {run.data && (
        <>
          <div className="panel">
            <div className="meta">
              {run.data.sub_questions.map((s, i) => <span key={i} className="badge">{s.question}</span>)}
              {run.data.verification.checked && (
                <span className={`badge ${run.data.verification.revised ? "warn" : "ok"}`}>
                  {run.data.verification.revised ? "corrected after fact-check" : "fact-checked"}
                </span>
              )}
            </div>
            <CitedAnswer answer={run.data.answer} citations={run.data.citations} onOpen={open} />
          </div>
          <h2>Cited clauses side by side</h2>
          <div className="grid2">
            {[...byContract.entries()].map(([cid, cites]) => (
              <div key={cid} className="panel">
                <h3 style={{ marginTop: 0 }}>{cid}</h3>
                <p className="muted small">{cites[0].vendor}</p>
                {cites.map((c) => (
                  <div key={c.n} className="clause" style={{ marginBottom: 8 }}>
                    <button type="button" className="chip" onClick={() => open(c)}>{c.n}</button>{" "}
                    <strong>{c.clause_heading}</strong> (v{c.version}){"\n"}
                    {c.snippet.replace(/^#+\s*/gm, "")}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </>
      )}
    </>
  );
}
