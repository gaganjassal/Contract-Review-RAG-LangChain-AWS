import { authHeaders } from "./auth";
import type { AskResponse, Clause, Contract, ContractDetail, EvalRun, EvalRunSummary } from "./types";

const BASE = "/api";

/** fetch with the sign-in token (if any) added to the request headers. */
function authed(path: string, init: RequestInit = {}): Promise<Response> {
  return fetch(BASE + path, { ...init, headers: { ...authHeaders(), ...(init.headers ?? {}) } });
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await authed(path, init);
  if (!r.ok) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json() as Promise<T>;
}

const post = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  contracts: () => json<Contract[]>("/documents"),
  contract: (id: string) => json<ContractDetail>(`/documents/${encodeURIComponent(id)}`),
  clauses: (id: string) =>
    json<{ contract: Contract; clauses: Clause[] }>(`/documents/${encodeURIComponent(id)}/clauses`),
  fileUrl: (id: string, version = 1) =>
    `${BASE}/documents/${encodeURIComponent(id)}/file?version=${version}`,
  /** A plain link can't carry the token, so fetch the file and open it from memory. */
  openFile: async (id: string, version = 1) => {
    const r = await authed(`/documents/${encodeURIComponent(id)}/file?version=${version}`);
    if (!r.ok) throw new Error(`${r.status}: ${r.statusText}`);
    const url = URL.createObjectURL(await r.blob());
    window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  },
  me: () =>
    json<{ email: string; is_editor: boolean; groups: string[]; auth_mode: string }>("/me"),
  members: (matter: string) =>
    json<{ members: { email: string; role: string }[] }>(
      `/matters/${encodeURIComponent(matter)}/members`,
    ),
  addMember: (matter: string, email: string) =>
    json<{ members: { email: string; role: string }[] }>(
      `/matters/${encodeURIComponent(matter)}/members`,
      post({ email }),
    ),
  upload: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return json<{ contract_id: string; version: number; kind: string; changed_clauses: string[] }>(
      "/documents",
      { method: "POST", body: form },
    );
  },
  remove: (id: string) => json(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  ask: (question: string, extra: Record<string, unknown> = {}) =>
    json<AskResponse>("/ask", post({ question, ...extra })),
  compare: (question: string) => json<AskResponse>("/compare", post({ question })),
  memory: (matter: string) =>
    json<{ files: { path: string; content: string | null }[] }>(
      `/matters/${encodeURIComponent(matter)}/memory`,
    ),
  evalRuns: () => json<EvalRunSummary[]>("/eval/runs"),
  evalRun: (id: number) => json<EvalRun>(`/eval/runs/${id}`),
  startEval: (kind: string) => json<{ id: number; cost: string }>("/eval/run", post({ kind })),
  health: () => json<Record<string, unknown>>("/health"),
};

export type ChatEvent =
  | { event: "session"; data: { session_id: string; matter_id: string } }
  | { event: "context"; data: { standalone_question: string; skill: { name: string; method: string } } }
  | { event: "token"; data: { text: string } }
  | { event: "memory"; data: { command: string; path: string; ok: boolean } }
  | { event: "verified"; data: { revised: boolean; answer: string } }
  | { event: "done"; data: { answer: string; refused: boolean; citations: AskResponse["citations"] } }
  | { event: "error"; data: { message: string } };

/** Parse a Server-Sent Events byte stream into events. Exported for tests. */
export function parseSSE(buffer: string): { events: ChatEvent[]; rest: string } {
  const events: ChatEvent[] = [];
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let event = "message";
    let data = "";
    for (const line of block.split("\n")) {
      if (line.startsWith("event: ")) event = line.slice(7);
      else if (line.startsWith("data: ")) data += line.slice(6);
    }
    if (data) events.push({ event, data: JSON.parse(data) } as ChatEvent);
  }
  return { events, rest };
}

/** POST /chat and call `onEvent` for each Server-Sent Event as it arrives. */
export async function streamChat(
  body: { question: string; session_id?: string; matter_id?: string },
  onEvent: (e: ChatEvent) => void,
): Promise<void> {
  const r = await authed("/chat", post(body));
  if (!r.ok || !r.body) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail ?? detail; // e.g. 403 "not a member of matter ..."
    } catch {
      /* not JSON */
    }
    throw new Error(`${r.status}: ${detail}`);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { events, rest } = parseSSE(buffer);
    buffer = rest;
    events.forEach(onEvent);
  }
}

/** "10. Termination" -> "10"; unnumbered -> lower-cased heading (same rule as the backend). */
export function clauseKey(heading: string): string {
  const m = /^\s*(\d{1,2})\./.exec(heading);
  return m ? m[1] : heading.trim().toLowerCase() || "preamble";
}
