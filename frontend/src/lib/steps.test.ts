import { describe, expect, it } from "vitest";
import { buildTimeline, mergeSteps, phaseInfo } from "./steps";
import type { AgentStep } from "./types";

const step = (seq: number, key: string, status: AgentStep["status"], extra: Partial<AgentStep> = {}): AgentStep => ({
  seq,
  step_key: key,
  phase: "retrieval",
  status,
  title: `${key} ${status}`,
  tool: null,
  detail: {},
  duration_ms: null,
  created_at: new Date(1_700_000_000_000 + seq * 100).toISOString(),
  ...extra,
});

describe("buildTimeline", () => {
  it("merges started/completed events of one step and keeps first-seen order", () => {
    const entries = buildTimeline([
      step(1, "plan", "started", { phase: "planning" }),
      step(2, "plan", "completed", { phase: "planning", duration_ms: 42, detail: { subtasks: 2 } }),
      step(3, "search-1", "started", { tool: "document_search" }),
    ]);
    expect(entries.map((e) => [e.key, e.status])).toEqual([
      ["plan", "completed"],
      ["search-1", "started"],
    ]);
    expect(entries[0].durationMs).toBe(42);
    expect(entries[0].detail).toEqual({ subtasks: 2 });
  });

  it("attaches retry events to the open tool step and de-duplicates replays", () => {
    const s1 = step(1, "search-1", "started", { tool: "document_search" });
    const retry = step(2, "search-1-retry", "retrying", { tool: "document_search" });
    const entries = buildTimeline([s1, retry, s1, step(3, "search-1", "completed", { tool: "document_search" })]);
    expect(entries).toHaveLength(1);
    expect(entries[0].retries).toHaveLength(1);
    expect(entries[0].status).toBe("completed");
  });

  it("mergeSteps replaces by seq and sorts", () => {
    const merged = mergeSteps([step(2, "b", "started"), step(1, "a", "started")], [step(2, "b", "completed")]);
    expect(merged.map((s) => [s.seq, s.status])).toEqual([
      [1, "started"],
      [2, "completed"],
    ]);
  });

  it("labels unknown phases readably", () => {
    expect(phaseInfo("tool_selection").label).toBe("Tool selection");
    expect(phaseInfo("custom_phase").label).toBe("custom phase");
  });
});
