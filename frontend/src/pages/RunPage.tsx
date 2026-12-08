import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ChevronsDownUp, ChevronsUpDown, Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router";
import { AgentTimeline } from "../components/AgentTimeline";
import { PageHeader } from "../components/AppShell";
import { RunAnswer, engineLabel } from "../components/RunAnswer";
import { SourceList } from "../components/Sources";
import { RunStatusBadge } from "../components/status";
import { Badge, Button, ButtonLink, Card, ConfirmModal, ErrorState, Skeleton, cx } from "../components/ui";
import { StatusScreen } from "../components/StatusScreen";
import { ApiError, api } from "../lib/api";
import { formatDate, formatDuration, formatNumber, percent } from "../lib/format";
import { useLiveRun } from "../lib/hooks";
import type { Run } from "../lib/types";

export default function RunPage() {
  const { runId } = useParams();
  const live = useLiveRun(runId);
  const { run } = live;
  const [expand, setExpand] = useState(false);
  const [activeCitation, setActiveCitation] = useState<number | null>(null);
  const [confirm, setConfirm] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const remove = useMutation({
    mutationFn: () => api.research.remove(runId as string),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ["run", runId] });
      void qc.invalidateQueries({ queryKey: ["conversation"] });
      void qc.invalidateQueries({ queryKey: ["conversations"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      navigate(run?.conversation_id ? `/app/research/${run.conversation_id}` : "/app/history", { replace: true });
    },
  });

  if (live.isError) {
    if (live.error instanceof ApiError && live.error.status === 404) return <StatusScreen code="404" title="This run does not exist or belongs to someone else." />;
    return (
      <div className="p-8">
        <ErrorState error={live.error} onRetry={() => void live.refetch()} title="Could not load this run" />
      </div>
    );
  }
  if (!run) return <RunSkeleton />;

  return (
    <div className="pb-16">
      <PageHeader
        eyebrow="Agent run"
        title={<span className="line-clamp-2">{run.question}</span>}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <RunStatusBadge status={run.status} />
            <span className="font-mono text-[11px]">
              {engineLabel(run)} · started {formatDate(run.created_at)}
            </span>
          </span>
        }
        actions={
          <>
            {run.conversation_id && (
              <ButtonLink to={`/app/research/${run.conversation_id}`} variant="outline" icon={<ArrowLeft className="size-3.5" />}>
                Back to session
              </ButtonLink>
            )}
            <Button variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => setConfirm(true)} disabled={live.active}>
              Delete run
            </Button>
          </>
        }
      />
      <div className="space-y-6 px-6 pt-6 lg:px-10">
        <RunMetrics run={run} />
        <div className="grid gap-6 xl:grid-cols-[1.45fr_1fr]">
          <Card className="min-w-0 p-5">
            <div className="mb-3 flex items-center justify-between gap-3">
              <div>
                <h2 className="text-[14px] font-medium text-paper">Execution trace</h2>
                <p className="mt-0.5 text-[12px] text-paper-mute">Every planning step, tool call, retry and check, in order. Expand a step for its inputs and outputs.</p>
              </div>
              <div className="flex items-center gap-2">
                {live.active && (
                  <Badge tone={live.stream === "open" ? "ember" : "ochre"} dot pulse>
                    {live.stream === "open" ? "live" : live.stream === "error" ? "polling" : live.stream}
                  </Badge>
                )}
                <Button size="sm" variant="ghost" icon={expand ? <ChevronsDownUp className="size-3.5" /> : <ChevronsUpDown className="size-3.5" />} onClick={() => setExpand((v) => !v)}>
                  {expand ? "Collapse all" : "Expand all"}
                </Button>
              </div>
            </div>
            {live.streamError && <p className="mb-2 text-[12px] text-ochre">Live updates paused ({live.streamError}); refreshing periodically.</p>}
            <AgentTimeline key={expand ? "open" : "closed"} steps={run.steps} active={live.active} expandAll={expand} />
          </Card>
          <div className="min-w-0 space-y-6">
            <PlanCard run={run} />
            <UsageCard run={run} />
            <ScopeCard run={run} />
          </div>
        </div>
        <div className="grid gap-6 xl:grid-cols-[1.45fr_1fr]">
          <Card className="min-w-0 p-6">
            <h2 className="eyebrow mb-4">Answer</h2>
            <RunAnswer run={run} activeCitation={activeCitation} onCitation={setActiveCitation} hideTraceLink />
          </Card>
          <Card className="min-w-0 p-5">
            <h2 className="eyebrow mb-3">Sources</h2>
            <SourceList citations={run.citations} active={activeCitation} onSelect={setActiveCitation} />
          </Card>
        </div>
      </div>
      <ConfirmModal
        open={confirm}
        onClose={() => setConfirm(false)}
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
        error={remove.error}
        title="Delete this run?"
        body="The run, its trace and its citations are removed permanently. Reports already saved from it are kept."
      />
    </div>
  );
}

function RunMetrics({ run }: { run: Run }) {
  const v = run.result?.verification;
  const items: { label: string; value: string; hint?: string }[] = [
    { label: "Run time", value: formatDuration(run.latency_ms), hint: run.finished_at ? `finished ${formatDate(run.finished_at)}` : undefined },
    { label: "Tool calls", value: formatNumber(run.tool_calls) },
    { label: "Model calls", value: formatNumber(run.llm_calls), hint: run.llm_calls === 0 ? "demo engine, no LLM" : undefined },
    { label: "Tokens in / out", value: `${formatNumber(run.input_tokens)} / ${formatNumber(run.output_tokens)}` },
    { label: "Evidence passages", value: formatNumber(run.result?.evidence_count ?? null) },
    { label: "Citations", value: formatNumber(run.citations.length) },
    { label: "Claim support", value: percent(run.support_score), hint: v ? `${v.supported} of ${v.claims.length} claims supported` : undefined },
  ];
  return (
    <section aria-label="Run metrics" className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border hairline bg-[var(--line)] sm:grid-cols-4 xl:grid-cols-7">
      {items.map((m) => (
        <div key={m.label} className="bg-ink-900 px-4 py-3.5">
          <p className="text-[11.5px] text-paper-mute">{m.label}</p>
          <p className="mt-1.5 text-[19px] leading-none font-semibold tracking-[-0.01em] text-paper">{m.value}</p>
          {m.hint && <p className="mt-1.5 truncate text-[11px] text-paper-faint">{m.hint}</p>}
        </div>
      ))}
    </section>
  );
}

function PlanCard({ run }: { run: Run }) {
  const plan = run.result?.plan;
  return (
    <Card className="p-5">
      <h2 className="text-[14px] font-medium text-paper">Research plan</h2>
      {!plan ? (
        <p className="mt-2 text-[12.5px] text-paper-faint">{run.status === "completed" ? "No plan was recorded for this run." : "The plan appears once the agent has decomposed the question."}</p>
      ) : (
        <>
          <p className="mt-2 text-[13px] leading-relaxed text-paper-dim">{plan.intent}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Badge>{plan.question_type}</Badge>
            {/* Flags add information only when they differ from the question type ("comparison" twice is noise). */}
            {plan.needs_comparison && plan.question_type !== "comparison" && <Badge tone="sky">+ comparison</Badge>}
            {plan.needs_summary && plan.question_type !== "summary" && <Badge tone="sky">+ summary</Badge>}
          </div>
          <ol className="mt-4 space-y-3 border-t hairline pt-4">
            {plan.subtasks.map((t, i) => (
              <li key={t.id} className="grid grid-cols-[22px_1fr] gap-2">
                <span className="font-mono text-[11px] text-ember">{String(i + 1).padStart(2, "0")}</span>
                <div className="min-w-0">
                  <p className="text-[13px] text-paper">{t.question}</p>
                  <p className="mt-0.5 font-mono text-[10.5px] break-words text-paper-mute">
                    {t.tool} · “{t.search_query}”
                  </p>
                  {t.rationale && <p className="mt-0.5 text-[12px] text-paper-faint">{t.rationale}</p>}
                </div>
              </li>
            ))}
          </ol>
          {plan.comparison_aspects.length > 0 && (
            <p className="mt-3 text-[12px] text-paper-mute">
              Comparing on: <span className="text-paper-dim">{plan.comparison_aspects.join(", ")}</span>
            </p>
          )}
        </>
      )}
    </Card>
  );
}

function UsageCard({ run }: { run: Run }) {
  const usage = run.result?.usage;
  const purposes = Object.entries(usage?.by_purpose ?? {});
  return (
    <Card className="p-5">
      <h2 className="text-[14px] font-medium text-paper">Model usage</h2>
      {run.llm_calls === 0 ? (
        <p className="mt-2 text-[12.5px] text-paper-mute">No language-model calls: this run used the local extractive engine, so no tokens were spent.</p>
      ) : purposes.length === 0 ? (
        <p className="mt-2 text-[12.5px] text-paper-faint">No per-step breakdown was recorded.</p>
      ) : (
        <table className="mt-3 w-full text-[12px]">
          <thead>
            <tr className="text-left text-paper-faint">
              <th className="pb-1.5 font-normal">Step</th>
              <th className="pb-1.5 text-right font-normal">Calls</th>
              <th className="pb-1.5 text-right font-normal">In</th>
              <th className="pb-1.5 text-right font-normal">Out</th>
            </tr>
          </thead>
          <tbody className="font-mono text-[11.5px] text-paper-dim">
            {purposes.map(([purpose, u]) => (
              <tr key={purpose} className="border-t hairline">
                <td className="py-1.5 font-sans text-paper-dim">{purpose.replace(/_/g, " ")}</td>
                <td className="py-1.5 text-right tabular">{formatNumber(u.calls ?? 0)}</td>
                <td className="py-1.5 text-right tabular">{formatNumber(u.input_tokens ?? 0)}</td>
                <td className="py-1.5 text-right tabular">{formatNumber(u.output_tokens ?? 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function ScopeCard({ run }: { run: Run }) {
  const rows: [string, ReactNode][] = [
    ["Mode", run.mode],
    ["Scope", run.document_ids.length ? `${run.document_ids.length} selected document${run.document_ids.length === 1 ? "" : "s"}` : run.collection_id ? "one collection" : "all documents"],
    ...Object.entries(run.options ?? {})
      .filter(([, v]) => v !== null && typeof v !== "object")
      .map(([k, v]): [string, ReactNode] => [k.replace(/_/g, " "), String(v)]),
  ];
  return (
    <Card className="p-5">
      <h2 className="text-[14px] font-medium text-paper">Settings used</h2>
      <dl className="mt-3 space-y-1.5">
        {rows.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[110px_1fr] gap-3 text-[12px]">
            <dt className="text-paper-faint capitalize">{k}</dt>
            <dd className="font-mono text-[11.5px] break-words text-paper-dim">{v}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function RunSkeleton() {
  return (
    <div className="space-y-6 px-6 pt-8 lg:px-10" role="status" aria-label="Loading run">
      <Skeleton className="h-9 w-2/3" />
      <Skeleton className="h-20" />
      <div className={cx("grid gap-6 xl:grid-cols-[1.45fr_1fr]")}>
        <Skeleton className="h-96" />
        <Skeleton className="h-96" />
      </div>
    </div>
  );
}
