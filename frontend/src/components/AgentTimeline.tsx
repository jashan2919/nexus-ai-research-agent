import { ChevronRight, RotateCcw, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { formatDuration } from "../lib/format";
import { buildTimeline, phaseInfo, type TimelineEntry } from "../lib/steps";
import type { AgentStep } from "../lib/types";
import { cx } from "./ui";

interface AgentTimelineProps {
  steps: readonly AgentStep[];
  active: boolean;
  dense?: boolean;
  expandAll?: boolean;
}

const NODE: Record<string, string> = {
  started: "bg-ember animate-pulse-ember",
  completed: "bg-mint",
  failed: "bg-rose",
  retrying: "bg-ochre",
  info: "bg-paper-faint",
};

/**
 * The agent's execution trace, drawn like an instrument log: each step is a node on a rail with
 * its offset from the start of the run, phase, tool, duration and (expandable) tool input/output.
 */
export function AgentTimeline({ steps, active, dense, expandAll }: AgentTimelineProps) {
  const entries = useMemo(() => buildTimeline(steps), [steps]);
  const t0 = entries.length ? new Date(entries[0].startedAt).getTime() : 0;
  const lastOpen = entries.at(-1)?.status === "started";

  if (!entries.length) {
    return (
      <div className="space-y-3 py-2" role="status" aria-label={active ? "Waiting for the agent" : "No steps recorded"}>
        {active ? (
          <>
            <TraceSkeleton />
            <p className="font-mono text-[11px] text-paper-mute">Waiting for the agent to start…</p>
          </>
        ) : (
          <p className="text-[12.5px] text-paper-mute">No steps were recorded for this run.</p>
        )}
      </div>
    );
  }

  return (
    <ol className="relative" aria-label="Agent execution steps">
      <span aria-hidden className="absolute top-2 bottom-2 left-[61px] w-px bg-[var(--line-strong)]" />
      {entries.map((entry, i) => (
        <TimelineRow key={entry.key} entry={entry} offsetMs={new Date(entry.startedAt).getTime() - t0} dense={dense} defaultOpen={expandAll} index={i} />
      ))}
      {active && !lastOpen && (
        <li className="relative flex items-center gap-3 py-2 pl-[54px]" role="status">
          <span className="relative z-10 size-[15px] rounded-full border border-ember/50 bg-ink-900">
            <span className="absolute inset-[4px] animate-ping rounded-full bg-ember/70" />
          </span>
          <span className="font-mono text-[11px] text-paper-mute">working…</span>
        </li>
      )}
    </ol>
  );
}

function TimelineRow({ entry, offsetMs, dense, defaultOpen, index }: { entry: TimelineEntry; offsetMs: number; dense?: boolean; defaultOpen?: boolean; index: number }) {
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const phase = phaseInfo(entry.phase);
  const hasDetail = Object.keys(entry.detail).length > 0 || entry.retries.length > 0;
  const error = typeof entry.detail.error === "string" ? entry.detail.error : null;
  return (
    <li className="group relative animate-rise" style={{ animationDelay: `${Math.min(index, 8) * 30}ms` }}>
      <div className={cx("flex gap-3", dense ? "py-1.5" : "py-2")}>
        <span className="w-[44px] shrink-0 pt-[3px] text-right font-mono text-[10.5px] text-paper-faint tabular">+{(offsetMs / 1000).toFixed(offsetMs < 10_000 ? 2 : 1)}s</span>
        <span className="relative z-10 mt-[5px] grid size-[11px] shrink-0 place-items-center rounded-full bg-ink-900 ring-4 ring-ink-900">
          <span className={cx("size-[7px] rounded-full", NODE[entry.status] ?? "bg-paper-faint")} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-2">
            <span className="font-mono text-[10px] tracking-[0.14em] text-paper-mute uppercase">
              <span aria-hidden className="mr-1 text-paper-faint">{phase.glyph}</span>
              {phase.label}
            </span>
            {entry.tool && <span className="rounded border hairline-strong px-1.5 font-mono text-[10px] text-paper-dim">{entry.tool}</span>}
            {entry.retries.length > 0 && (
              <span className="inline-flex items-center gap-1 font-mono text-[10px] text-ochre">
                <RotateCcw className="size-2.5" aria-hidden />
                {entry.retries.length} {entry.retries.length === 1 ? "retry" : "retries"}
              </span>
            )}
            <span className="ml-auto shrink-0 font-mono text-[10.5px] text-paper-mute tabular">
              {entry.status === "started" ? <span className="text-ember">running</span> : entry.durationMs !== null ? formatDuration(entry.durationMs) : ""}
            </span>
          </div>
          <button
            type="button"
            disabled={!hasDetail}
            onClick={() => setOpen((o) => !o)}
            aria-expanded={hasDetail ? open : undefined}
            className={cx("mt-0.5 flex w-full items-start gap-1 text-left text-paper disabled:cursor-default", dense ? "text-[12.5px]" : "text-[13.5px]", entry.status === "failed" && "text-rose")}
          >
            {hasDetail && <ChevronRight aria-hidden className={cx("mt-[3px] size-3 shrink-0 text-paper-faint transition-transform", open && "rotate-90")} />}
            <span className={cx(!hasDetail && "pl-4")}>{entry.title}</span>
          </button>
          {error && !open && (
            <p className="mt-1 flex items-center gap-1.5 pl-4 text-[12px] text-rose">
              <TriangleAlert className="size-3" aria-hidden />
              {error}
            </p>
          )}
          {open && hasDetail && <StepDetail entry={entry} />}
        </div>
      </div>
    </li>
  );
}

interface Hit {
  ref?: number;
  document?: string;
  pages?: string;
  score?: number;
  snippet?: string;
}

function StepDetail({ entry }: { entry: TimelineEntry }) {
  const [raw, setRaw] = useState(false);
  const output = entry.detail.output as Record<string, unknown> | undefined;
  const input = entry.detail.input as Record<string, unknown> | undefined;
  const hits = Array.isArray(output?.top_hits) ? (output.top_hits as Hit[]) : null;
  const summaryPairs = Object.entries(entry.detail).filter(([k, v]) => !["input", "output", "error"].includes(k) && (typeof v !== "object" || v === null));
  return (
    <div className="mt-2 ml-4 space-y-2.5 rounded-lg border hairline bg-ink-950/60 p-3 animate-fade">
      {input && typeof input.query === "string" && (
        <p className="font-mono text-[11.5px] text-paper-dim">
          <span className="text-paper-faint">query › </span>
          {input.query}
        </p>
      )}
      {output && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-paper-mute">
          {Object.entries(output)
            .filter(([, v]) => typeof v === "number" || typeof v === "string" || typeof v === "boolean")
            .map(([k, v]) => (
              <span key={k}>
                {k.replace(/_/g, " ")} <span className="text-paper-dim">{String(v)}</span>
              </span>
            ))}
        </div>
      )}
      {summaryPairs.length > 0 && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-paper-mute">
          {summaryPairs.map(([k, v]) => (
            <span key={k}>
              {k.replace(/_/g, " ")} <span className="text-paper-dim">{String(v)}</span>
            </span>
          ))}
        </div>
      )}
      {hits && hits.length > 0 && (
        <ul className="space-y-1.5">
          {hits.map((h, i) => (
            <li key={i} className="text-[12px] leading-snug">
              <span className="font-mono text-[10.5px] text-ember">[{h.ref ?? i + 1}]</span>{" "}
              <span className="text-paper-dim">{h.document}</span> <span className="font-mono text-[10.5px] text-paper-faint">p.{h.pages} · {typeof h.score === "number" ? h.score.toFixed(3) : "—"}</span>
              {h.snippet && <p className="mt-0.5 line-clamp-2 text-paper-mute">{h.snippet}</p>}
            </li>
          ))}
        </ul>
      )}
      {entry.retries.map((r) => (
        <p key={r.seq} className="flex items-start gap-1.5 text-[12px] text-ochre">
          <RotateCcw className="mt-0.5 size-3 shrink-0" aria-hidden />
          {r.title}
          {typeof r.detail.error === "string" && <span className="text-paper-mute">— {r.detail.error}</span>}
        </p>
      ))}
      {typeof entry.detail.error === "string" && <p className="text-[12px] text-rose">{entry.detail.error}</p>}
      <button type="button" onClick={() => setRaw((r) => !r)} className="font-mono text-[10.5px] text-paper-faint hover:text-paper-dim">
        {raw ? "hide raw event" : "show raw event"}
      </button>
      {raw && <pre className="max-h-72 overflow-auto rounded-md bg-ink-900 p-2.5 font-mono text-[10.5px] leading-relaxed text-paper-dim">{JSON.stringify(entry.detail, null, 2)}</pre>}
    </div>
  );
}

function TraceSkeleton() {
  return (
    <div className="space-y-3">
      {[0.9, 0.7, 0.8].map((w, i) => (
        <div key={i} className="flex items-center gap-3">
          <div className="skeleton h-3 w-10" />
          <div className="skeleton size-2.5 rounded-full" />
          <div className="skeleton h-3" style={{ width: `${w * 60}%` }} />
        </div>
      ))}
    </div>
  );
}
