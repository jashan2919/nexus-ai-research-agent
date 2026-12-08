import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, ArrowUpRight, CircleAlert, CircleCheck, FileStack, FileText, LoaderCircle, MessageSquareText, Search, Upload } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { PageHeader, useServerSettings } from "../components/AppShell";
import { DocumentStatusBadge, RunStatusBadge } from "../components/status";
import { Badge, Button, ButtonLink, Card, EmptyState, ErrorState, InlineError, Skeleton, Textarea, cx } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatBytes, formatDuration, formatNumber, percent, timeAgo } from "../lib/format";
import type { ActivityItem, DashboardStats, DocumentStatus, RunStatus } from "../lib/types";

function greeting(now = new Date()): string {
  const h = now.getHours();
  return h < 5 ? "Working late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export default function Dashboard() {
  const { user } = useAuth();
  const stats = useQuery({
    queryKey: ["dashboard"],
    queryFn: api.dashboard,
    // Keep the queue live while documents are being indexed.
    refetchInterval: (q) => ((q.state.data?.documents_processing ?? 0) > 0 ? 3000 : false),
  });
  const firstName = user?.full_name?.split(/\s+/)[0];

  return (
    <div className="pb-16">
      <PageHeader
        eyebrow="Overview"
        title={`${greeting()}${firstName ? `, ${firstName}` : ""}`}
        description="Your library, the agent's recent work and what is still being indexed."
        actions={
          <>
            <ButtonLink to="/app/upload" variant="outline" icon={<Upload className="size-3.5" />}>
              Upload
            </ButtonLink>
            <ButtonLink to="/app/research" variant="primary" icon={<MessageSquareText className="size-3.5" />}>
              New research
            </ButtonLink>
          </>
        }
      />
      <div className="space-y-8 px-6 pt-7 lg:px-10">
        {stats.isError ? (
          <ErrorState error={stats.error} onRetry={() => void stats.refetch()} title="Could not load the dashboard" />
        ) : !stats.data ? (
          <DashboardSkeleton />
        ) : stats.data.documents_total === 0 ? (
          <Onboarding />
        ) : (
          <Loaded stats={stats.data} />
        )}
      </div>
    </div>
  );
}

function Loaded({ stats }: { stats: DashboardStats }) {
  return (
    <>
      <QuickAsk canAsk={stats.documents_indexed > 0} />
      <StatRow stats={stats} />
      <div className="grid gap-6 xl:grid-cols-[1.25fr_1fr]">
        <RecentActivity items={stats.recent_activity} />
        <div className="space-y-6">
          <LibraryHealth stats={stats} />
          <EngineCard />
        </div>
      </div>
    </>
  );
}

// ── quick ask ─────────────────────────────────────────────────────────────────────
function QuickAsk({ canAsk }: { canAsk: boolean }) {
  const [question, setQuestion] = useState("");
  const navigate = useNavigate();
  const qc = useQueryClient();
  const ask = useMutation({
    mutationFn: (q: string) => api.research.create({ question: q, mode: "auto" }),
    onSuccess: (run) => {
      void qc.invalidateQueries({ queryKey: ["conversations"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.setQueryData(["run", run.id], run);
      navigate(run.conversation_id ? `/app/research/${run.conversation_id}` : `/app/runs/${run.id}`);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (q.length >= 3 && canAsk) ask.mutate(q);
  };

  return (
    <form onSubmit={submit} className="panel relative overflow-hidden p-1.5" aria-label="Ask a research question">
      <div aria-hidden className="ledger pointer-events-none absolute inset-0 opacity-40" />
      <div className="relative flex items-end gap-2 rounded-[10px] bg-ink-900/80 p-2">
        <Search className="mt-2.5 ml-1.5 size-4 shrink-0 self-start text-paper-faint" aria-hidden />
        <Textarea
          name="question"
          aria-label="Research question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit(e);
            }
          }}
          rows={1}
          maxLength={2000}
          disabled={!canAsk}
          placeholder={canAsk ? "Ask anything across your library — the agent will plan, search, verify and cite…" : "Questions unlock once at least one document has finished indexing."}
          className="min-h-[40px] resize-none border-0 bg-transparent font-serif text-[17px] focus:bg-transparent"
        />
        <Button type="submit" variant="primary" disabled={!canAsk || question.trim().length < 3} loading={ask.isPending}>
          Research
          {!ask.isPending && <ArrowRight className="size-3.5" />}
        </Button>
      </div>
      {ask.isError && (
        <div className="relative px-3 pt-2 pb-1">
          <InlineError error={ask.error} />
        </div>
      )}
    </form>
  );
}

// ── KPI row ───────────────────────────────────────────────────────────────────────
function StatRow({ stats }: { stats: DashboardStats }) {
  const tiles: { label: string; value: string; sub: ReactNode; to?: string }[] = [
    {
      label: "Documents indexed",
      value: formatNumber(stats.documents_indexed),
      sub: `of ${formatNumber(stats.documents_total)} in ${formatNumber(stats.collections)} ${stats.collections === 1 ? "collection" : "collections"}`,
      to: "/app/library",
    },
    { label: "Searchable chunks", value: formatNumber(stats.chunks), sub: "embedded passages" },
    {
      label: "Research runs",
      value: formatNumber(stats.research_runs),
      sub: `${formatNumber(stats.runs_completed)} completed · ${formatNumber(stats.research_sessions)} ${stats.research_sessions === 1 ? "session" : "sessions"}`,
      to: "/app/history",
    },
    { label: "Reports", value: formatNumber(stats.reports), sub: "saved from runs", to: "/app/reports" },
    { label: "Average run time", value: formatDuration(stats.avg_latency_ms), sub: "completed runs, end to end" },
    { label: "Model tokens", value: formatNumber(stats.tokens_used), sub: stats.tokens_used === 0 ? "none used — demo engine is local" : "input + output, all runs" },
  ];
  return (
    <section aria-label="Workspace statistics" className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border hairline bg-[var(--line)] md:grid-cols-3 xl:grid-cols-6">
      {tiles.map((t, i) => {
        const body = (
          <>
            <p className="text-[12px] text-paper-mute">{t.label}</p>
            <p className="mt-2 text-[26px] leading-none font-semibold tracking-[-0.02em] text-paper">{t.value}</p>
            <p className="mt-2 truncate text-[11.5px] text-paper-faint">{t.sub}</p>
          </>
        );
        const cls = "group relative block bg-ink-900 px-4 py-4 animate-rise";
        const style = { animationDelay: `${i * 40}ms` };
        return t.to ? (
          <Link key={t.label} to={t.to} className={cx(cls, "transition-colors hover:bg-ink-850")} style={style}>
            {body}
            <ArrowUpRight className="absolute top-3.5 right-3.5 size-3.5 text-paper-faint opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
          </Link>
        ) : (
          <div key={t.label} className={cls} style={style}>
            {body}
          </div>
        );
      })}
    </section>
  );
}

// ── library health: status breakdown + processing queue ─────────────────────────
const STATUS_PARTS = [
  { key: "indexed", label: "Indexed", bar: "bg-mint", icon: CircleCheck, iconClass: "text-mint" },
  { key: "progress", label: "In progress", bar: "bg-ochre", icon: LoaderCircle, iconClass: "text-ochre" },
  { key: "failed", label: "Failed", bar: "bg-rose", icon: CircleAlert, iconClass: "text-rose" },
] as const;

export function StatusBreakdown({ indexed, progress, failed }: { indexed: number; progress: number; failed: number }) {
  const counts = { indexed, progress, failed };
  const total = indexed + progress + failed;
  const [hover, setHover] = useState<string | null>(null);
  const parts = STATUS_PARTS.map((p) => ({ ...p, count: counts[p.key], share: total ? counts[p.key] / total : 0 }));
  const hovered = parts.find((p) => p.key === hover);

  return (
    <div>
      <div className="mb-2 h-4 text-[11.5px] text-paper-dim" aria-live="polite">
        {hovered ? `${hovered.label}: ${hovered.count} ${hovered.count === 1 ? "document" : "documents"} (${percent(hovered.share)})` : ""}
      </div>
      <div className="flex h-2 w-full gap-[2px]" role="img" aria-label={parts.map((p) => `${p.label} ${p.count}`).join(", ")}>
        {total === 0 ? (
          <div className="h-full w-full rounded-full bg-ink-700" />
        ) : (
          parts
            .filter((p) => p.count > 0)
            .map((p) => (
              <div
                key={p.key}
                className={cx("h-full rounded-full transition-opacity", p.bar, hover && hover !== p.key && "opacity-40")}
                style={{ flexGrow: p.count, flexBasis: 0, minWidth: 6 }}
                onMouseEnter={() => setHover(p.key)}
                onMouseLeave={() => setHover(null)}
                title={`${p.label}: ${p.count} (${percent(p.share)})`}
              />
            ))
        )}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5">
        {parts.map(({ key, label, count, share, icon: Icon, iconClass }) => (
          <li key={key} className="flex items-center gap-1.5 text-[12px] text-paper-dim" onMouseEnter={() => setHover(key)} onMouseLeave={() => setHover(null)}>
            <Icon className={cx("size-3.5", iconClass)} aria-hidden />
            {label}
            <span className="text-paper">{formatNumber(count)}</span>
            {total > 0 && <span className="text-paper-faint">{percent(share)}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function LibraryHealth({ stats }: { stats: DashboardStats }) {
  const queue = stats.processing_queue;
  return (
    <Card className="p-5">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-[14px] font-medium text-paper">Library status</h2>
        <Link to="/app/library" className="text-[12px] text-paper-mute hover:text-paper">
          Open library
        </Link>
      </div>
      <StatusBreakdown indexed={stats.documents_indexed} progress={stats.documents_processing} failed={stats.documents_failed} />
      <div className="mt-5 border-t hairline pt-4">
        <p className="eyebrow mb-2">Processing queue</p>
        {queue.length === 0 ? (
          <p className="text-[12.5px] text-paper-faint">Nothing waiting — every document has been processed.</p>
        ) : (
          <ul className="divide-y divide-[var(--line)]">
            {queue.map((d) => (
              <li key={d.id} className="flex items-center gap-3 py-2">
                <FileText className="size-3.5 shrink-0 text-paper-faint" aria-hidden />
                <Link to={`/app/library/${d.id}`} className="min-w-0 flex-1 truncate text-[12.5px] text-paper-dim hover:text-paper" title={d.error_message ?? d.filename}>
                  {d.filename}
                </Link>
                <span className="hidden font-mono text-[10.5px] text-paper-faint sm:inline">{formatBytes(d.size_bytes)}</span>
                <DocumentStatusBadge status={d.status} error={d.error_message} />
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

// ── engine ────────────────────────────────────────────────────────────────────────
function EngineCard() {
  const settings = useServerSettings();
  const server = settings.data?.server;
  const prefs = settings.data?.user;
  if (settings.isError) return <ErrorState error={settings.error} title="Could not load engine settings" />;
  if (!server || !prefs) return <Skeleton className="h-44" />;
  const demo = server.demo_mode || prefs.llm_provider === "demo";
  const rows: [string, ReactNode][] = [
    ["Reasoning", demo ? "Extractive demo (no LLM)" : `${prefs.llm_provider} · ${prefs.llm_model}`],
    ["Embeddings", `${server.embedding_model}${server.embedding_semantic ? "" : " (lexical hashing)"}`],
    ["Retrieval", `${prefs.search_mode}, top ${prefs.top_k}${prefs.rerank_enabled ? `, ${server.reranker} rerank` : ", no rerank"}`],
    ["Vector store", server.vector_store],
    ["Tasks", server.task_backend],
  ];
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-[14px] font-medium text-paper">Engine</h2>
        {demo ? <Badge tone="ochre">Demo mode</Badge> : <Badge tone="mint">LLM connected</Badge>}
      </div>
      <dl className="space-y-1.5">
        {rows.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[96px_1fr] gap-3 text-[12px]">
            <dt className="text-paper-faint">{k}</dt>
            <dd className="truncate font-mono text-[11.5px] text-paper-dim" title={typeof v === "string" ? v : undefined}>
              {v}
            </dd>
          </div>
        ))}
      </dl>
      {demo && (
        <p className="mt-3 border-t hairline pt-3 text-[12px] leading-relaxed text-paper-mute">
          Answers are assembled from retrieved sentences. Add an Anthropic or OpenAI key on the server to enable synthesized answers.{" "}
          <Link to="/app/settings" className="text-paper-dim underline decoration-paper-faint underline-offset-2 hover:text-paper">
            Settings
          </Link>
        </p>
      )}
    </Card>
  );
}

// ── activity ──────────────────────────────────────────────────────────────────────
const ACTIVITY_META = {
  document: { icon: FileStack, verb: "Uploaded", href: (id: string) => `/app/library/${id}` },
  research: { icon: MessageSquareText, verb: "Asked", href: (id: string) => `/app/runs/${id}` },
  report: { icon: FileText, verb: "Saved report", href: (id: string) => `/app/reports/${id}` },
} as const;

function ActivityStatus({ item }: { item: ActivityItem }) {
  if (!item.status) return null;
  if (item.type === "document") return <DocumentStatusBadge status={item.status as DocumentStatus} />;
  if (item.type === "research") return <RunStatusBadge status={item.status as RunStatus} />;
  return null;
}

function RecentActivity({ items }: { items: ActivityItem[] }) {
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-[14px] font-medium text-paper">Recent activity</h2>
        <Link to="/app/history" className="text-[12px] text-paper-mute hover:text-paper">
          All history
        </Link>
      </div>
      {items.length === 0 ? (
        <p className="py-6 text-center text-[12.5px] text-paper-faint">No activity yet.</p>
      ) : (
        <ol className="relative">
          <span aria-hidden className="absolute top-3 bottom-3 left-[13px] w-px bg-[var(--line)]" />
          {items.map((item) => {
            const meta = ACTIVITY_META[item.type];
            const Icon = meta.icon;
            return (
              <li key={`${item.type}-${item.id}`}>
                <Link to={meta.href(item.id)} className="group relative flex items-center gap-3 rounded-lg py-2 pr-2 hover:bg-ink-850">
                  <span className="relative z-10 grid size-[27px] shrink-0 place-items-center rounded-full border hairline-strong bg-ink-900 text-paper-mute group-hover:text-paper">
                    <Icon className="size-3.5" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[13px] text-paper-dim group-hover:text-paper">{item.title}</p>
                    <p className="font-mono text-[10.5px] text-paper-faint">
                      {meta.verb} · {timeAgo(item.created_at)}
                    </p>
                  </div>
                  <ActivityStatus item={item} />
                </Link>
              </li>
            );
          })}
        </ol>
      )}
    </Card>
  );
}

// ── empty + loading ───────────────────────────────────────────────────────────────
function Onboarding() {
  const steps = [
    { n: "01", title: "Upload documents", body: "PDF, DOCX or TXT. Each file is parsed per page, chunked and embedded." },
    { n: "02", title: "Ask a question", body: "The agent plans sub-questions, searches, compares sources and verifies its claims." },
    { n: "03", title: "Check the receipts", body: "Every citation opens the exact page and passage it came from." },
  ];
  return (
    <div className="space-y-6">
      <EmptyState
        icon={<Upload className="size-5" />}
        title="Your library is empty"
        body="NEXUS only answers from documents you upload, so start by adding a few. Nothing leaves your workspace — other users can never retrieve your files."
        action={
          <ButtonLink to="/app/upload" variant="primary" icon={<Upload className="size-3.5" />}>
              Upload your first document
            </ButtonLink>
        }
      />
      <ol className="grid gap-px overflow-hidden rounded-2xl border hairline bg-[var(--line)] md:grid-cols-3">
        {steps.map((s) => (
          <li key={s.n} className="bg-ink-900 p-5">
            <span className="font-mono text-[11px] text-ember">{s.n}</span>
            <h3 className="mt-3 font-serif text-[19px] text-paper">{s.title}</h3>
            <p className="mt-1 text-[12.5px] leading-relaxed text-paper-mute">{s.body}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-8" role="status" aria-label="Loading dashboard">
      <Skeleton className="h-[60px]" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="h-[98px]" />
        ))}
      </div>
      <div className="grid gap-6 xl:grid-cols-[1.25fr_1fr]">
        <Skeleton className="h-80" />
        <Skeleton className="h-80" />
      </div>
    </div>
  );
}
