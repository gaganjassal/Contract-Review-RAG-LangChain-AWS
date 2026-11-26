import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/TextLayer.css";

import { authHeaders } from "../auth";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

const norm = (s: string) => s.replace(/\s+/g, " ").trim().toLowerCase();
const escape = (s: string) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** Renders a PDF and highlights every text line that belongs to `highlight` (a clause's text).
 *  PDF text comes back line by line, so a line is highlighted when the clause contains it. */
export function PdfView({ url, highlight }: { url: string; highlight?: string }) {
  const [pages, setPages] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [width, setWidth] = useState(780);
  const box = useRef<HTMLDivElement>(null);
  const target = useMemo(() => (highlight ? norm(highlight) : ""), [highlight]);
  // PDF.js fetches the file itself, so it needs the sign-in header too. Memoised: a new object
  // on every render would make react-pdf reload the document.
  const file = useMemo(() => ({ url, httpHeaders: authHeaders() }), [url]);

  useEffect(() => {
    // Fit the page to the panel (minus a small margin for the scrollbar).
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) =>
      setWidth(Math.max(320, Math.min(900, Math.floor(entry.contentRect.width) - 4))),
    );
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const renderText = useCallback(
    ({ str }: { str: string }) => {
      const n = norm(str);
      if (target && n.length > 3 && target.includes(n)) {
        return `<mark class="hl">${escape(str)}</mark>`;
      }
      return escape(str);
    },
    [target],
  );

  return (
    <div className="pdf" data-testid="pdf-view" ref={box}>
      {error && <p className="error">{error}</p>}
      <Document
        file={file}
        onLoadSuccess={({ numPages }) => setPages(numPages)}
        onLoadError={(e) => setError(e.message)}
      >
        {Array.from({ length: pages }, (_, i) => (
          <Page
            key={i}
            pageNumber={i + 1}
            width={width}
            renderAnnotationLayer={false}
            customTextRenderer={renderText}
            onRenderTextLayerSuccess={() => {
              if (i === pages - 1) {
                document.querySelector(".pdf mark.hl")?.scrollIntoView({ block: "center" });
              }
            }}
          />
        ))}
      </Document>
    </div>
  );
}

export default PdfView; // for React.lazy (the Viewer loads PDF.js only when a PDF is shown)
