import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { Citation } from "../types";

// Same grammar as the backend parser: [doc 1], [doc 1, doc 3], [Doc2].
const GROUP = /\[([^[\]]*?doc\s*\d+[^[\]]*?)\]/gi;
const NUM = /doc\s*(\d+)/gi;

/** Rewrite citation markers into links the Markdown renderer hands back to us as chips. */
export function linkCitations(answer: string): string {
  return answer
    .replace(GROUP, (_, group: string) =>
      [...group.matchAll(NUM)].map((m) => `[${m[1]}](#cite-${m[1]})`).join(""),
    )
    .replace(/\[memory\]/gi, "[memory](#memory)");
}

interface Props {
  answer: string;
  citations: Citation[];
  onOpen?: (c: Citation) => void;
}

export function CitedAnswer({ answer, citations, onOpen }: Props) {
  const byN = new Map(citations.map((c) => [c.n, c]));
  return (
    <div className="answer">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => {
            if (href === "#memory") {
              return (
                <span className="chip memory" title="From this matter's memory">
                  memory
                </span>
              );
            }
            const m = /^#cite-(\d+)$/.exec(href ?? "");
            if (!m) return <a href={href}>{children}</a>;
            const c = byN.get(Number(m[1]));
            if (!c) {
              return (
                <span className="chip invalid" title="Cites an excerpt that was not retrieved">
                  {m[1]}?
                </span>
              );
            }
            return (
              <button
                type="button"
                className="chip"
                title={`${c.contract_id} v${c.version} · ${c.clause_heading}`}
                aria-label={`Open citation ${c.n}: ${c.contract_id} ${c.clause_heading}`}
                onClick={() => onOpen?.(c)}
              >
                {c.n}
              </button>
            );
          },
        }}
      >
        {linkCitations(answer)}
      </ReactMarkdown>
      {citations.length > 0 && (
        <ol className="sources" aria-label="Sources">
          {citations.map((c) => (
            <li key={c.n}>
              <button type="button" className="source" onClick={() => onOpen?.(c)}>
                <span className="chip">{c.n}</span>
                <span>
                  <strong>{c.contract_id}</strong> v{c.version} · {c.clause_heading}
                  {c.vendor ? <span className="muted"> · {c.vendor}</span> : null}
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
