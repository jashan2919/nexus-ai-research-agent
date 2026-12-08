import type { AgentStep, StepStatus } from "./types";

/** One row in the timeline: the lifecycle of a step key (started → completed/failed), plus retries. */
export interface TimelineEntry {
  key: string;
  phase: string;
  title: string;
  tool: string | null;
  status: StepStatus;
  startedAt: string;
  firstSeq: number;
  durationMs: number | null;
  detail: Record<string, unknown>;
  retries: AgentStep[];
}

/**
 * Merge raw step events into timeline entries. Events with the same step_key describe one step
 * (the backend emits "started" then "completed"/"failed"); "retrying" events attach to the most
 * recent open tool step. Events are de-duplicated by seq, so replays after a reconnect are safe.
 */
export function buildTimeline(steps: readonly AgentStep[]): TimelineEntry[] {
  const seen = new Set<number>();
  const byKey = new Map<string, TimelineEntry>();
  const order: TimelineEntry[] = [];
  const sorted = [...steps].sort((a, b) => a.seq - b.seq);
  for (const step of sorted) {
    if (seen.has(step.seq)) continue;
    seen.add(step.seq);
    if (step.status === "retrying") {
      const open = [...order].reverse().find((e) => e.status === "started" && (!step.tool || e.tool === step.tool));
      if (open) {
        open.retries.push(step);
        continue;
      }
    }
    const existing = byKey.get(step.step_key);
    if (existing) {
      existing.status = step.status;
      existing.title = step.title || existing.title;
      existing.durationMs = step.duration_ms ?? existing.durationMs;
      existing.detail = { ...existing.detail, ...step.detail };
      continue;
    }
    const entry: TimelineEntry = {
      key: step.step_key,
      phase: step.phase,
      title: step.title,
      tool: step.tool,
      status: step.status,
      startedAt: step.created_at,
      firstSeq: step.seq,
      durationMs: step.duration_ms,
      detail: { ...step.detail },
      retries: [],
    };
    byKey.set(step.step_key, entry);
    order.push(entry);
  }
  return order;
}

export function mergeSteps(existing: readonly AgentStep[], incoming: readonly AgentStep[]): AgentStep[] {
  const map = new Map(existing.map((s) => [s.seq, s]));
  for (const s of incoming) map.set(s.seq, s);
  return [...map.values()].sort((a, b) => a.seq - b.seq);
}

export const PHASES: Record<string, { label: string; glyph: string }> = {
  planning: { label: "Planning", glyph: "◇" },
  decomposition: { label: "Decomposition", glyph: "⋔" },
  tool_selection: { label: "Tool selection", glyph: "⌁" },
  retrieval: { label: "Retrieval", glyph: "⌕" },
  analysis: { label: "Analysis", glyph: "◎" },
  comparison: { label: "Comparison", glyph: "⇄" },
  summary: { label: "Summary", glyph: "≡" },
  summarization: { label: "Summarization", glyph: "≡" },
  generation: { label: "Generation", glyph: "✎" },
  verification: { label: "Verification", glyph: "✓" },
  report: { label: "Report", glyph: "▤" },
  final: { label: "Final", glyph: "●" },
};

export function phaseInfo(phase: string): { label: string; glyph: string } {
  return PHASES[phase] ?? { label: phase.replace(/_/g, " "), glyph: "·" };
}
