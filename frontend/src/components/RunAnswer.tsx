import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronRight, Copy, FileText, GitBranch, Square, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, errorMessage } from "../lib/api";
import { formatDuration, percent, pluralize } from "../lib/format";
import type { ClaimCheck, ComparisonResult, Run, Verification } from "../lib/types";
import { Markdown } from "./Markdown";
import { ConfidenceBadge, RunStatusBadge, isRunActive } from "./status";
import { Badge, Button, cx, Skeleton, type Tone } from "./ui";

const MODE_LABEL: Record<string, string> = { auto: "Auto", answer: "Answer", research: "Research report", compare: "Compare", summarize: "Summarize" };

export function engineLabel(run: Run): string {
  if (run.result?.engine === "extractive-demo" || run.provider === "demo") return "Extractive demo engine";
  return `${run.provider} · ${run.model}`;
}

interface RunAnswerProps {
  run: Run;
  activeCitation: number | null;
  onCitation: (ref: number) => void;
  onFollowUp?: (question: string) => void;
  /** Hide the "Agent trace" link (when already on the run page). */
  hideTraceLink?: boolean;
}

export function RunAnswer({ run, activeCitation, onCitation, onFollowUp, hideTraceLink }: RunAnswerProps) {
  const refs = useMemo(() => new Set(run.citations.map((c) => c.ref)), [run.citations]);
  const result = run.result ?? {};
  const active = isRunActive(run.status);

  return (
    <article className="animate-rise" aria-busy={active}>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Badge>{MODE_LABEL[run.mode] ?? run.mode}</Badge>
        <RunStatusBadge status={run.status} />
        <ConfidenceBadge confidence={run.confidence} />
        <span className="font-mono text-[10.5px] text-paper-mute">
          {engineLabel(run)}
          {run.latency_ms !== null && ` · ${formatDuration(run.latency_ms)}`}
          {run.support_score !== null && ` · support ${percent(run.support_score)}`}
        </span>
      </div>

      {active && <PendingAnswer run={run} />}
      {run.status === "failed" && (
        <div role="alert" className="flex items-start gap-3 rounded-xl border border-rose/25 bg-rose/[0.06] p-4">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-rose" aria-hidden />
          <div>
            <p className="text-[13.5px] font-medium text-paper">The research run failed</p>
            <p className="mt-0.5 text-[12.5px] text-paper-dim">{run.error_message ?? "No error message was recorded."}</p>
            <Link to={`/app/runs/${run.id}`} className="mt-2 inline-block text-[12.5px] text-ember hover:underline">
              Inspect the trace →
            </Link>
          </div>
        </div>
      )}
      {run.status === "cancelled" && <p className="text-[13px] text-paper-mute">This run was cancelled before it finished.</p>}

      {run.status === "completed" && run.answer_markdown && (
        <>
          <Markdown citations={refs} activeCitation={activeCitation} onCitationClick={onCitation}>
            {run.answer_markdown}
          </Markdown>
          {result.comparison && result.comparison.aspects.length > 0 && <ComparisonView comparison={result.comparison} refs={refs} active={activeCitation} onCitation={onCitation} />}
          {result.verification && <VerificationView verification={result.verification} />}
          {result.limitations && result.limitations.length > 0 && (
            <section className="mt-6">
              <h4 className="eyebrow mb-2">Limitations</h4>
              <ul className="space-y-1 text-[12.5px] text-paper-mute">
                {result.limitations.map((l) => (
                  <li key={l} className="flex gap-2">
                    <span aria-hidden className="text-paper-faint">—</span>
                    {l}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {onFollowUp && result.follow_up_questions && result.follow_up_questions.length > 0 && (
            <section className="mt-6">
              <h4 className="eyebrow mb-2">Follow up</h4>
              <div className="flex flex-wrap gap-2">
                {result.follow_up_questions.map((q) => (
                  <button key={q} type="button" onClick={() => onFollowUp(q)} className="rounded-full border hairline-strong px-3 py-1.5 text-left text-[12.5px] text-paper-dim transition-colors hover:border-ember/40 hover:text-paper">
                    {q}
                  </button>
                ))}
              </div>
            </section>
          )}
        </>
      )}
      <RunActions run={run} hideTraceLink={hideTraceLink} />
    </article>
  );
}

function PendingAnswer({ run }: { run: Run }) {
  const last = run.steps.at(-1);
  return (
    <div className="space-y-2.5" role="status" aria-label="Agent is working">
      <p className="flex items-center gap-2 font-mono text-[11.5px] text-ember">
        <span className="size-1.5 animate-pulse rounded-full bg-ember" />
        {last ? last.title : run.status === "queued" ? "Queued — waiting for a worker" : "Starting…"}
      </p>
      <Skeleton className="h-4 w-[92%]" />
      <Skeleton className="h-4 w-[84%]" />
      <Skeleton className="h-4 w-[66%]" />
    </div>
  );
}

const AGREEMENT: Record<string, Tone> = { agree: "mint", differ: "rose", partial: "ochre", insufficient: "neutral" };

function ComparisonView({ comparison, refs, active, onCitation }: { comparison: ComparisonResult; refs: Set<number>; active: number | null; onCitation: (r: number) => void }) {
  return (
    <section className="mt-7 rounded-xl border hairline bg-ink-900/60">
      <header className="flex items-center justify-between border-b hairline px-4 py-2.5">
        <h4 className="eyebrow">Cross-document comparison</h4>
        <span className="font-mono text-[10.5px] text-paper-mute">{pluralize(comparison.contradictions.length, "potential contradiction")}</span>
      </header>
      <div className="divide-y divide-[var(--line)]">
        {comparison.aspects.map((a) => (
          <div key={a.aspect} className="px-4 py-3">
            <div className="mb-2 flex items-center gap-2">
              <span className="text-[13px] font-medium text-paper">{a.aspect}</span>
              <Badge tone={AGREEMENT[a.agreement]}>{a.agreement}</Badge>
            </div>
            <ul className="space-y-1.5">
              {a.positions.map((p) => (
                <li key={p.document_id} className="grid grid-cols-[minmax(0,180px)_1fr] gap-3 text-[12.5px]">
                  <span className="truncate font-mono text-[11px] text-paper-mute" title={p.document_name}>
                    {p.document_name}
                  </span>
                  <span className="text-paper-dim">
                    {p.position}{" "}
                    {p.refs.filter((r) => refs.has(r)).map((r) => (
                      <button key={r} type="button" className="cite" data-active={active === r} onClick={() => onCitation(r)} aria-label={`Source ${r}`}>
                        {r}
                      </button>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      {comparison.contradictions.length > 0 && (
        <div className="border-t hairline px-4 py-3">
          {comparison.contradictions.map((c, i) => (
            <p key={i} className="flex gap-2 text-[12.5px] text-paper-dim">
              <TriangleAlert className={cx("mt-0.5 size-3.5 shrink-0", c.severity === "major" ? "text-rose" : "text-ochre")} aria-hidden />
              <span>
                {c.description}{" "}
                {c.refs.filter((r) => refs.has(r)).map((r) => (
                  <button key={r} type="button" className="cite" data-active={active === r} onClick={() => onCitation(r)} aria-label={`Source ${r}`}>
                    {r}
                  </button>
                ))}
              </span>
            </p>
          ))}
        </div>
      )}
    </section>
  );
}

const VERDICT: Record<ClaimCheck["verdict"], { tone: Tone; label: string }> = {
  supported: { tone: "mint", label: "Supported" },
  partially_supported: { tone: "ochre", label: "Partial" },
  unsupported: { tone: "rose", label: "Unsupported" },
  uncited: { tone: "neutral", label: "Uncited" },
};

function VerificationView({ verification: v }: { verification: Verification }) {
  const [open, setOpen] = useState(false);
  const total = v.claims.length;
  if (!total) return null;
  const segments: [number, string][] = [
    [v.supported, "bg-mint"],
    [v.partially_supported, "bg-ochre"],
    [v.unsupported, "bg-rose"],
    [v.uncited, "bg-paper-faint"],
  ];
  return (
    <section className="mt-7">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-center gap-3 text-left">
        <h4 className="eyebrow shrink-0">Source verification</h4>
        <div className="flex h-1.5 flex-1 overflow-hidden rounded-full bg-ink-700" aria-hidden>
          {segments.map(([n, c], i) => n > 0 && <span key={i} className={c} style={{ width: `${(n / total) * 100}%` }} />)}
        </div>
        <span className="shrink-0 font-mono text-[10.5px] text-paper-mute">
          {v.supported}/{total} supported{v.support_score !== null && ` · ${percent(v.support_score)}`}
        </span>
        <ChevronRight className={cx("size-3.5 shrink-0 text-paper-faint transition-transform", open && "rotate-90")} aria-hidden />
      </button>
      {open && (
        <ul className="mt-3 space-y-2 animate-fade">
          {v.claims.map((c) => (
            <li key={c.index} className="flex items-start gap-3 rounded-lg border hairline bg-ink-900 p-2.5 text-[12.5px]">
              <Badge tone={VERDICT[c.verdict].tone} className="mt-px">
                {VERDICT[c.verdict].label}
              </Badge>
              <div className="min-w-0 flex-1">
                <p className="text-paper-dim">{c.claim}</p>
                <p className="mt-1 font-mono text-[10.5px] text-paper-faint">
                  {c.refs.length ? `refs ${c.refs.join(", ")} · ` : ""}support {c.support.toFixed(2)} (lexical {c.lexical_support.toFixed(2)}, semantic {c.semantic_support.toFixed(2)}) · {c.method}
                </p>
                {c.explanation && <p className="mt-1 text-paper-mute">{c.explanation}</p>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RunActions({ run, hideTraceLink }: { run: Run; hideTraceLink?: boolean }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [copied, setCopied] = useState<boolean | null>(false);
  const cancel = useMutation({
    mutationFn: () => api.research.cancel(run.id),
    onSuccess: (data) => qc.setQueryData(["run", run.id], data),
  });
  const report = useMutation({
    mutationFn: () => api.reports.create(run.id),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ["reports"] });
      void qc.invalidateQueries({ queryKey: ["run", run.id] });
      navigate(`/app/reports/${r.id}`);
    },
  });
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(run.answer_markdown ?? "");
      setCopied(true);
    } catch {
      setCopied(null); // clipboard blocked (insecure context or permission denied)
    }
    setTimeout(() => setCopied(false), 1800);
  };
  const active = isRunActive(run.status);
  return (
    <div className="mt-5 flex flex-wrap items-center gap-1.5">
      {!hideTraceLink && (
        <Link to={`/app/runs/${run.id}`} className="inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[12px] text-paper-dim hover:bg-ink-800 hover:text-paper">
          <GitBranch className="size-3.5" aria-hidden /> Agent trace
        </Link>
      )}
      {run.status === "completed" &&
        (run.report_id ? (
          <Link to={`/app/reports/${run.report_id}`} className="inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[12px] text-paper-dim hover:bg-ink-800 hover:text-paper">
            <FileText className="size-3.5" aria-hidden /> View report
          </Link>
        ) : (
          <Button size="sm" variant="ghost" icon={<FileText className="size-3.5" />} loading={report.isPending} onClick={() => report.mutate()}>
            Save as report
          </Button>
        ))}
      {run.status === "completed" && run.answer_markdown && (
        <Button size="sm" variant="ghost" icon={copied ? <Check className="size-3.5 text-mint" /> : <Copy className="size-3.5" />} onClick={copy}>
          {copied ? "Copied" : copied === null ? "Copy blocked" : "Copy"}
        </Button>
      )}
      {active && (
        <Button size="sm" variant="ghost" icon={<Square className="size-3" />} loading={cancel.isPending} onClick={() => cancel.mutate()}>
          Stop
        </Button>
      )}
      {(cancel.error || report.error) && <span className="text-[12px] text-rose">{errorMessage(cancel.error ?? report.error)}</span>}
    </div>
  );
}
