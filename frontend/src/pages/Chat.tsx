import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api, streamChat, type ChatEvent } from "../api";
import { authEnabled } from "../auth";
import { CitedAnswer } from "../components/CitedAnswer";
import { useOpenCitation } from "../components/useOpenCitation";
import type { Citation } from "../types";
import { useMe } from "../useMe";

interface Turn {
  question: string;
  answer: string;
  streaming: boolean;
  citations: Citation[];
  refused?: boolean;
  rewritten?: string;
  skill?: string;
  memory: string[];
  corrected?: boolean;
  error?: string;
}

const KEY = "contractreview.chat";

function load(): { matter: string; session?: string } {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "") as { matter: string; session?: string };
  } catch {
    return { matter: "northwind-renewal" };
  }
}

function save(state: { matter: string; session?: string }) {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    /* storage blocked: the session just isn't remembered across reloads */
  }
}

/** Who can open this matter. The owner adds colleagues by email (the API enforces it). */
function MatterMembers({ matter }: { matter: string }) {
  const { me } = useMe();
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const members = useQuery({
    queryKey: ["members", matter],
    queryFn: () => api.members(matter),
    retry: false,
  });
  const isOwner = members.data?.members.some((m) => m.email === me?.email && m.role === "owner");
  const add = useMutation({
    mutationFn: () => api.addMember(matter, email.trim()),
    onSuccess: () => {
      setEmail("");
      setError(null);
      void members.refetch();
    },
    onError: (e: Error) => setError(e.message),
  });
  return (
    <>
      <h3>Members</h3>
      <ul className="small">
        {(members.data?.members ?? []).map((m) => (
          <li key={m.email}>
            {m.email} {m.role === "owner" && <span className="badge">owner</span>}
          </li>
        ))}
      </ul>
      {isOwner && (
        <form className="row" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
          <input type="email" aria-label="Colleague's email" placeholder="colleague@firm.com"
                 value={email} onChange={(e) => setEmail(e.target.value)} />
          <button type="submit" className="btn small" disabled={!email.trim() || add.isPending}>Add</button>
        </form>
      )}
      {error && <p className="error small">{error}</p>}
    </>
  );
}

export function Chat() {
  const initial = load();
  const [matter, setMatter] = useState(initial.matter);
  const [session, setSession] = useState<string | undefined>(initial.session);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const busy = turns.some((t) => t.streaming);
  const open = useOpenCitation();
  const bottom = useRef<HTMLDivElement>(null);
  const memory = useQuery({
    queryKey: ["memory", matter],
    queryFn: () => api.memory(matter),
    enabled: /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(matter),
    retry: false, // 403 until the first question makes you the owner of a new matter
  });

  const update = (fn: (t: Turn) => Turn) =>
    setTurns((all) => all.map((t, i) => (i === all.length - 1 ? fn(t) : t)));

  async function send() {
    const q = question.trim();
    if (!q || busy) return;
    setQuestion("");
    setTurns((all) => [...all, { question: q, answer: "", streaming: true, citations: [], memory: [] }]);
    const onEvent = (e: ChatEvent) => {
      switch (e.event) {
        case "session":
          setSession(e.data.session_id);
          save({ matter, session: e.data.session_id });
          break;
        case "context":
          update((t) => ({
            ...t,
            rewritten: e.data.standalone_question !== q ? e.data.standalone_question : undefined,
            skill: e.data.skill.name,
          }));
          break;
        case "token":
          update((t) => ({ ...t, answer: t.answer + e.data.text }));
          break;
        case "memory":
          update((t) => ({ ...t, memory: [...t.memory, `${e.data.command} ${e.data.path ?? ""}`] }));
          break;
        case "verified":
          if (e.data.revised) update((t) => ({ ...t, answer: e.data.answer, corrected: true }));
          break;
        case "done":
          update((t) => ({
            ...t,
            answer: e.data.answer,
            citations: e.data.citations,
            refused: e.data.refused,
            streaming: false,
          }));
          memory.refetch();
          break;
        case "error":
          update((t) => ({ ...t, error: e.data.message, streaming: false }));
          break;
      }
      bottom.current?.scrollIntoView({ block: "end" });
    };
    try {
      await streamChat(session ? { question: q, session_id: session } : { question: q, matter_id: matter },
                       onEvent);
    } catch (err) {
      update((t) => ({ ...t, error: (err as Error).message, streaming: false }));
    }
  }

  function newSession() {
    setSession(undefined);
    setTurns([]);
    save({ matter });
  }

  return (
    <div className="split">
      <aside className="panel">
        <label className="small muted" htmlFor="matter">Matter</label>
        <input id="matter" type="text" value={matter} disabled={!!session}
               onChange={(e) => setMatter(e.target.value)} />
        <p className="small muted">
          {session ? `Session ${session.slice(0, 8)}…` : "A new session starts with your first question."}
        </p>
        <button type="button" className="btn" onClick={newSession}>New session</button>
        <h3>Matter memory</h3>
        <p className="small muted">What the assistant chose to remember about this matter. It carries over to new sessions.</p>
        {(memory.data?.files ?? []).length === 0 && <p className="small muted">Nothing yet.</p>}
        {(memory.data?.files ?? []).map((f) => (
          <details key={f.path} open>
            <summary className="small">{f.path}</summary>
            <pre className="small" style={{ whiteSpace: "pre-wrap" }}>{f.content}</pre>
          </details>
        ))}
        {authEnabled() && session && <MatterMembers matter={matter} />}
      </aside>

      <section className="chat">
        <h1>Chat</h1>
        {turns.length === 0 && (
          <p className="muted">
            Ask about the contracts, follow up ("and its governing law?"), or tell it something to
            remember about this matter.
          </p>
        )}
        {turns.map((t, i) => (
          <div key={i} className="chat">
            <div className="msg user">{t.question}</div>
            <div className="msg assistant" data-testid="assistant-message">
              <div className="meta">
                {t.rewritten && <span className="badge" title="Follow-up rewritten for search">searched: {t.rewritten}</span>}
                {t.skill && <span className="badge">{t.skill} skill</span>}
                {t.memory.map((m, j) => <span key={j} className="badge ok">memory: {m}</span>)}
                {t.corrected && <span className="badge warn">corrected after fact-check</span>}
                {t.refused && <span className="badge bad">not in the library</span>}
              </div>
              {t.error ? (
                <p className="error">{t.error}</p>
              ) : t.streaming ? (
                <p className="cursor">{t.answer}</p>
              ) : (
                <CitedAnswer answer={t.answer} citations={t.citations} onOpen={open} />
              )}
            </div>
          </div>
        ))}
        <div ref={bottom} />
        <form className="composer" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <input type="text" aria-label="Question" placeholder="Ask about the contracts…"
                 value={question} onChange={(e) => setQuestion(e.target.value)} />
          <button type="submit" className="btn primary" disabled={busy || !question.trim()}>
            {busy ? "Answering…" : "Send"}
          </button>
        </form>
      </section>
    </div>
  );
}
