import { describe, expect, it } from "vitest";
import { SSEParser } from "./sse";

describe("SSEParser", () => {
  it("parses named events with ids", () => {
    const p = new SSEParser();
    const out = p.feed('id: 3\nevent: step\ndata: {"seq":3}\n\n');
    expect(out).toEqual([{ event: "step", data: '{"seq":3}', id: "3" }]);
    expect(p.lastEventId).toBe("3");
  });

  it("reassembles messages split across arbitrary chunk boundaries", () => {
    const p = new SSEParser();
    const text = 'event: step\ndata: {"a":1}\n\nevent: done\ndata: {"status":"completed"}\n\n';
    const out = [...text].flatMap((ch) => p.feed(ch));
    expect(out.map((m) => m.event)).toEqual(["step", "done"]);
    expect(JSON.parse(out[1].data)).toEqual({ status: "completed" });
  });

  it("handles CRLF split between chunks, comments, retry and multi-line data", () => {
    const p = new SSEParser();
    expect(p.feed(": keep-alive\r\nretry: 1500\r\ndata: line one\r")).toEqual([]);
    const out = p.feed("\ndata: line two\r\n\r\n");
    expect(out).toEqual([{ event: "message", data: "line one\nline two", id: null }]);
    expect(p.retry).toBe(1500);
  });

  it("ignores blocks without data and resets the event name between messages", () => {
    const p = new SSEParser();
    const out = p.feed("event: ping\n\ndata: x\n\n");
    expect(out).toEqual([{ event: "message", data: "x", id: null }]);
  });
});
