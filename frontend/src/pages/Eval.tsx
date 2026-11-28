import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { api } from "../api";
import type { EvalRun } from "../types";
import { useMe } from "../useMe";

// Categorical palette (colour-blind safe), one colour per pipeline in a fixed order.
const COLORS = ["#8c8c8c", "#4c78a8", "#f58518", "#54a24b"];
const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);

export function Eval() {
  const qc = useQueryClient();
  const runs = useQuery({
    queryKey: ["eval-runs"],
    queryFn: api.evalRuns,
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "running") ? 3000 : false),
  });
  const [selected, setSelected] = useState<number | null>(null);
  const latestDone = runs.data?.find((r) => r.status === "done")?.id ?? null;
  const runId = selected ?? latestDone;
  const run = useQuery({
    queryKey: ["eval-run", runId],
    queryFn: () => api.evalRun(runId!),
    enabled: runId != null,
  });
  const start = useMutation({
    mutationFn: api.startEval,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["eval-runs"] }),
  });
  useEffect(() => {
    if (run.data?.status === "done") qc.invalidateQueries({ queryKey: ["eval-runs"] });
  }, [run.data?.status, qc]);

  const running = runs.data?.some((r) => r.status === "running");
  const { canEdit } = useMe(); // runs spend money: editors only (the API enforces it too)

  return (
    <>
      <h1>Evaluation</h1>
      <p className="muted">
        30 golden questions with known answers. Retrieval metrics show what each pipeline stage
        buys; answer metrics show whether the final answers are right and supported.
      </p>
      {!canEdit && <p className="muted small">Only contract editors can start evaluation runs.</p>}
      <div className="panel row" hidden={!canEdit}>
        <button type="button" className="btn primary" disabled={running || start.isPending}
                onClick={() => start.mutate("retrieval")}>
          Run retrieval eval
        </button>
        <span className="muted small">embeddings + 3 small Claude calls</span>
        <button type="button" className="btn" disabled={running || start.isPending}
                onClick={() => {
                  if (confirm("The full evaluation makes a few hundred Claude calls. It stops at the server's token cap (EVAL_MAX_TOKENS) and reports what it spent. Run it?")) {
                    start.mutate("full");
                  }
                }}>
          Run full eval
        </button>
        <span className="muted small">answers, fact-checks and skill A/B; capped by tokens</span>
        {running && <span className="badge warn">running…</span>}
        {start.isError && <span className="error">{(start.error as Error).message}</span>}
      </div>

      <h2>Runs</h2>
      <div className="panel" style={{ padding: 0, overflowX: "auto" }}>
        <table>
          <thead>
            <tr><th>#</th><th>Kind</th><th>Status</th><th>Release</th><th>Started</th><th>Headline</th></tr>
          </thead>
          <tbody>
            {(runs.data ?? []).map((r) => (
              <tr key={r.id} onClick={() => r.status === "done" && setSelected(r.id)}
                  style={{ cursor: r.status === "done" ? "pointer" : "default",
                           background: r.id === runId ? "var(--accent-soft)" : undefined }}>
                <td>{r.id}</td>
                <td>{r.kind}</td>
                <td><span className={`badge ${r.status === "done" ? "ok" : r.status === "failed" ? "bad" : "warn"}`}>{r.status}</span></td>
                <td>{r.release}</td>
                <td className="small">{new Date(r.started_at).toLocaleString()}</td>
                <td className="small">
                  {r.summary ? Object.entries(r.summary).map(([k, v]) => `${k}: ${typeof v === "number" && v <= 1 ? pct(v) : v}`).join(" · ") : r.error?.split("\n")[0]}
                </td>
              </tr>
            ))}
            {runs.data?.length === 0 && (
              <tr><td colSpan={6} className="muted">No runs yet. Start one above.</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {run.data?.results && <RunDetail run={run.data} />}
    </>
  );
}

function RunDetail({ run }: { run: EvalRun }) {
  const r = run.results!;
  const ret = r.retrieval;
  const recallAtK = ret?.ks.map((k) => ({
    k: `k=${k}`,
    ...Object.fromEntries(ret.pipelines.map((p) => [p.name, p.summary[`recall@${k}`]])),
  }));
  const cats = ret ? Object.keys(ret.pipelines[0].by_category) : [];
  const byCat = cats.map((c) => ({
    category: c,
    ...Object.fromEntries(ret!.pipelines.map((p) => [p.name, p.by_category[c]["recall@5"]])),
  }));
  const pipes = ret?.pipelines.map((p) => p.name) ?? [];

  const t = r.tokens;

  return (
    <>
      {t && t.total.calls > 0 && (
        <>
          <h2>Claude token usage</h2>
          {t.budget_reached && (
            <p className="error">
              Stopped at the token cap ({t.budget?.toLocaleString()}): results cover only the
              questions that finished.
            </p>
          )}
          <div className="tiles">
            <Tile label="Claude calls" value={String(t.total.calls)} />
            <Tile label="Tokens (incl. cache)" value={t.total.tokens.toLocaleString()} />
            <Tile label="Estimated USD (list price)" value={t.total.usd.toFixed(2)} />
            <Tile label="Token cap" value={t.budget ? t.budget.toLocaleString() : "none"} />
          </div>
          <div className="panel" style={{ padding: 0, overflowX: "auto" }}>
            <table>
              <thead>
                <tr><th>Task</th><th>Calls</th><th>Tokens</th><th>Est. USD</th></tr>
              </thead>
              <tbody>
                {Object.entries(t.by_task).map(([task, u]) => (
                  <tr key={task}>
                    <td>{task}</td><td>{u.calls}</td><td>{u.tokens.toLocaleString()}</td>
                    <td>{u.usd.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {ret && (
        <>
          <h2>Retrieval (run #{run.id})</h2>
          <div className="grid2">
            <div className="panel" data-testid="chart-recall-k">
              <h3 style={{ marginTop: 0 }}>Recall@k: how many of the right clauses are in the top k</h3>
              <ResponsiveContainer width="100%" height={260}>
                <LineChart data={recallAtK}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="k" />
                  <YAxis domain={[0, 1]} tickFormatter={pct} />
                  <Tooltip formatter={(v: number) => pct(v)} />
                  <Legend />
                  {pipes.map((p, i) => (
                    <Line key={p} dataKey={p} stroke={COLORS[i % COLORS.length]} strokeWidth={2} dot />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </div>
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>Recall@5 by question type</h3>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={byCat}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="category" />
                  <YAxis domain={[0, 1]} tickFormatter={pct} />
                  <Tooltip formatter={(v: number) => pct(v)} />
                  <Legend />
                  {pipes.map((p, i) => <Bar key={p} dataKey={p} fill={COLORS[i % COLORS.length]} />)}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="panel" style={{ marginTop: 16, overflowX: "auto" }}>
            <table>
              <thead>
                <tr><th>Pipeline</th>{ret.ks.map((k) => <th key={k} className="num">recall@{k}</th>)}
                  <th className="num">precision@5</th><th className="num">MRR</th><th className="num">nDCG@5</th></tr>
              </thead>
              <tbody>
                {ret.pipelines.map((p) => (
                  <tr key={p.name}>
                    <td>{p.name}</td>
                    {ret.ks.map((k) => <td key={k} className="num">{pct(p.summary[`recall@${k}`])}</td>)}
                    <td className="num">{pct(p.summary["precision@5"])}</td>
                    <td className="num">{p.summary.mrr.toFixed(2)}</td>
                    <td className="num">{p.summary["ndcg@5"].toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {r.generation && (
        <>
          <h2>Answer quality</h2>
          <div className="tiles">
            <Tile label="Accuracy (expected facts present)" value={pct(r.generation.summary.accuracy)} />
            <Tile label="Faithfulness (claims supported)" value={pct(r.generation.summary.faithfulness)} />
            <Tile label="Relevancy (judge, 1-5)" value={(r.generation.summary.relevancy ?? 0).toFixed(2)} />
            <Tile label="Cites a relevant clause" value={pct(r.generation.summary.cites_relevant)} />
            <Tile label="Revised by fact-check" value={pct(r.generation.summary.revision_rate)} />
            <Tile label="Refused" value={pct(r.generation.summary.refusal_rate)} />
          </div>
          <div className="panel" style={{ marginTop: 16 }}>
            <h3 style={{ marginTop: 0 }}>Answers marked incorrect</h3>
            {r.generation.questions.filter((q) => !q.correct).map((q) => (
              <p key={q.id} className="small"><strong>{q.id}</strong> expected {q.expected.join(", ")}: {q.answer.slice(0, 240)}</p>
            ))}
            {r.generation.questions.every((q) => q.correct) && <p className="muted">None.</p>}
          </div>
        </>
      )}

      {r.skills && Object.keys(r.skills.per_skill).length > 0 && (
        <>
          <h2>Skill packs vs generic prompt</h2>
          <div className="grid2">
            <div className="panel">
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={Object.entries(r.skills.per_skill).map(([name, v]) => ({ name, "with skill pack": v.skill, generic: v.generic }))}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="name" />
                  <YAxis domain={[0, 5]} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="generic" fill={COLORS[0]} />
                  <Bar dataKey="with skill pack" fill={COLORS[1]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            {r.skills.optimization && (
              <div className="panel">
                <h3 style={{ marginTop: 0 }}>Optimisation round: {r.skills.optimization.skill}</h3>
                <p>Judge score {r.skills.optimization.before_avg.toFixed(2)} → <strong>{r.skills.optimization.after_avg.toFixed(2)}</strong></p>
                <p className="small muted">{r.skills.optimization.rationale}</p>
                <h3>Proposed rules</h3>
                <ul className="small">{r.skills.optimization.new_rules.map((x) => <li key={x}>{x}</li>)}</ul>
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return <div className="tile"><div className="v">{value}</div><div className="l">{label}</div></div>;
}
