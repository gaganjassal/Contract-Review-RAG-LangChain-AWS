import { clauseKey, parseSSE } from "./api";

describe("parseSSE", () => {
  it("splits complete events and keeps a partial one for the next chunk", () => {
    const chunk =
      'event: token\ndata: {"text":"Hel"}\n\n' +
      'event: token\ndata: {"text":"lo"}\n\n' +
      'event: done\ndata: {"answer":"He';
    const { events, rest } = parseSSE(chunk);
    expect(events.map((e) => e.event)).toEqual(["token", "token"]);
    expect(rest).toBe('event: done\ndata: {"answer":"He');
    const next = parseSSE(rest + 'llo","refused":false,"citations":[]}\n\n');
    expect(next.events[0]).toEqual({
      event: "done",
      data: { answer: "Hello", refused: false, citations: [] },
    });
  });
});

describe("clauseKey", () => {
  it("matches the backend rule", () => {
    expect(clauseKey("10. Termination")).toBe("10");
    expect(clauseKey("Preamble")).toBe("preamble");
  });
});
