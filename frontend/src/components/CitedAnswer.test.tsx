import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Citation } from "../types";
import { CitedAnswer, linkCitations } from "./CitedAnswer";

const cite = (n: number, clause: string, version = 1): Citation => ({
  n,
  chunk_id: `MSA-SKYLARK-001::v${version}::c${n}`,
  contract_id: "MSA-SKYLARK-001",
  version,
  vendor: "Skylark Cloud Services Inc.",
  clause_heading: clause,
  snippet: "...",
});

describe("linkCitations", () => {
  it("turns single, grouped and unspaced markers into links", () => {
    expect(linkCitations("A [doc 1]. B [doc 2, doc 3][Doc4].")).toBe(
      "A [1](#cite-1). B [2](#cite-2)[3](#cite-3)[4](#cite-4).",
    );
  });

  it("leaves other brackets alone and marks memory", () => {
    expect(linkCitations("Clause [A] in [2025]. Noted [memory].")).toBe(
      "Clause [A] in [2025]. Noted [memory](#memory).",
    );
  });
});

describe("<CitedAnswer>", () => {
  const citations = [cite(1, "10. Termination", 2), cite(2, "13. Governing Law")];

  it("renders a clickable chip per citation that opens the right clause", async () => {
    const onOpen = vi.fn();
    render(
      <CitedAnswer
        answer="Notice is 120 days [doc 1]; New York law [doc 2]."
        citations={citations}
        onOpen={onOpen}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Open citation 1:.*Termination/ }));
    expect(onOpen).toHaveBeenCalledWith(citations[0]);
    expect(screen.getByRole("list", { name: "Sources" })).toHaveTextContent("v2 · 10. Termination");
  });

  it("flags a citation number that was never retrieved", () => {
    render(<CitedAnswer answer="See [doc 9]." citations={citations} />);
    expect(screen.getByTitle("Cites an excerpt that was not retrieved")).toHaveTextContent("9?");
  });

  it("shows memory facts as a badge, not a link", () => {
    render(<CitedAnswer answer="Risk appetite is low [memory]." citations={[]} />);
    expect(screen.getByTitle("From this matter's memory")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Sources" })).not.toBeInTheDocument();
  });

  it("renders Markdown tables from comparison answers", () => {
    render(
      <CitedAnswer
        answer={"| Party | Cap |\n|---|---|\n| Skylark | USD 2,000,000 [doc 1] |"}
        citations={citations}
      />,
    );
    expect(screen.getByRole("table")).toHaveTextContent("USD 2,000,000");
    expect(screen.getByRole("button", { name: /Open citation 1/ })).toBeInTheDocument();
  });
});
