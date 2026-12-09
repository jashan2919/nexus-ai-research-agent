import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, BookOpenCheck, Check, FileStack, GitCompareArrows, ListTree, PanelRight, Plus, ScrollText, Sparkles, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { AgentTimeline } from "../components/AgentTimeline";
import { DemoSuggestions, useDemoInfo } from "../components/Demo";
import { useServerSettings } from "../components/AppShell";
import { RunAnswer } from "../components/RunAnswer";
import { SourceList } from "../components/Sources";
import { isRunActive } from "../components/status";
import { Button, ButtonLink, EmptyState, ErrorState, IconButton, InlineError, Input, LoadMore, Modal, Select, Skeleton, SkeletonRows, cx } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatNumber, timeAgo } from "../lib/format";
import { useLiveRun, useMediaQuery, type StreamState } from "../lib/hooks";
import { PAGE_SIZE, nextPagedOffset } from "../lib/paging";
import type { Collection, ConversationDetail, ResearchMode, Run, RunSummary } from "../lib/types";

export const MODES: { value: ResearchMode; label: string; icon: typeof Sparkles; body: string }[] = [
  { value: "auto", label: "Auto", icon: Sparkles, body: "The agent decides whether to answer, compare or summarize." },
  { value: "answer", label: "Answer", icon: BookOpenCheck, body: "A direct, cited answer to a specific question." },
  { value: "research", label: "Research", icon: ListTree, body: "Decomposes the question and investigates each part." },
  { value: "compare", label: "Compare", icon: GitCompareArrows, body: "Lines sources up side by side and flags contradictions." },
  { value: "summarize", label: "Summarize", icon: ScrollText, body: "An executive summary with key facts and citations." },
];

// Only the count is used here: the document picker searches the server itself.
const INDEXED_COUNT_QUERY = { status: "indexed", limit: 1 } as const;

/** Documents still pending or processing. */
async function documentsInProgress(): Promise<number> {
  const [pending, processing] = await Promise.all([
    api.documents.list({ status: "pending", limit: 1 }),
    api.documents.list({ status: "processing", limit: 1 }),
  ]);
  return pending.total + processing.total;
}

/** A question to place in the composer, e.g. a follow-up or a sample question (never sent automatically). */
interface Draft {
  question: string;
  mode?: ResearchMode;
}

export default function Workspace() {
  const { conversationId } = useParams();
  // Remount per conversation so panel selection and citation focus never leak across sessions.
  return <WorkspaceView key={conversationId ?? "new"} conversationId={conversationId ?? null} />;
}

function WorkspaceView({ conversationId }: { conversationId: string | null }) {
  const conversation = useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => api.conversations.get(conversationId as string),
    enabled: Boolean(conversationId),
  });
  const runs = conversation.data?.runs ?? [];
  const [selectedRun, setSelectedRun] = useState<string | null>(null);
  const [tab, setTab] = useState<"trace" | "sources">("trace");
  const [activeCitation, setActiveCitation] = useState<number | null>(null);
  const [drawer, setDrawer] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const wide = useMediaQuery("(min-width: 1024px)");
  const focusRunId = selectedRun && runs.some((r) => r.id === selectedRun) ? selectedRun : (runs.at(-1)?.id ?? null);

  const onCitation = (runId: string, ref: number) => {
    setSelectedRun(runId);
    setActiveCitation(ref);
    setTab("sources");
    setDrawer(true);
  };
  const onRunCreated = (run: Run) => {
    setSelectedRun(run.id);
    setActiveCitation(null);
    setTab("trace");
  };

  return (
    <div className="flex h-full min-h-0">
      <section className="flex min-w-0 flex-1 flex-col" aria-label="Research thread">
        <ThreadHeader conversation={conversation.data ?? null} onOpenPanel={() => setDrawer(true)} showPanelButton={!wide && runs.length > 0} />
        {conversationId && conversation.isError ? (
          <div className="p-6">
            <ErrorState error={conversation.error} onRetry={() => void conversation.refetch()} title="Could not open this research session" />
          </div>
        ) : conversationId && !conversation.data ? (
          <ThreadSkeleton />
        ) : (
          <Thread
            runs={runs}
            focusRunId={focusRunId}
            activeCitation={activeCitation}
            onFocus={(id) => {
              setSelectedRun(id);
              setActiveCitation(null);
            }}
            onCitation={onCitation}
            onFollowUp={(question) => setDraft({ question })}
            onSuggestion={(question, mode) => setDraft({ question, mode })}
          />
        )}
        <Composer conversation={conversation.data ?? null} draft={draft} onDraftConsumed={() => setDraft(null)} onCreated={onRunCreated} />
      </section>

      {/* Exactly one inspector is mounted at a time, so a running run has a single live stream. */}
      {wide ? (
        <aside className="flex w-[min(440px,38vw)] shrink-0 flex-col border-l hairline bg-ink-900/50" aria-label="Run inspector">
          <RunPanel runId={focusRunId} tab={tab} onTab={setTab} activeCitation={activeCitation} onCitation={setActiveCitation} />
        </aside>
      ) : drawer && (
        <div className="fixed inset-0 z-40 flex justify-end bg-ink-950/60" onMouseDown={(e) => e.target === e.currentTarget && setDrawer(false)}>
          <div className="flex h-full w-full max-w-[440px] flex-col border-l hairline bg-ink-900 animate-rise" role="dialog" aria-modal="true" aria-label="Run inspector">
            <div className="flex justify-end px-2 pt-2">
              <IconButton label="Close inspector" onClick={() => setDrawer(false)}>
                <X className="size-4" />
              </IconButton>
            </div>
            <RunPanel runId={focusRunId} tab={tab} onTab={setTab} activeCitation={activeCitation} onCitation={setActiveCitation} />
          </div>
        </div>
      )}
    </div>
  );
}

function ThreadHeader({ conversation, onOpenPanel, showPanelButton }: { conversation: ConversationDetail | null; onOpenPanel: () => void; showPanelButton: boolean }) {
  return (
    <div className="flex h-12 shrink-0 items-center gap-3 border-b hairline px-5">
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13.5px] text-paper">{conversation ? conversation.title : "New research session"}</p>
      </div>
      {conversation && <span className="hidden font-mono text-[10.5px] text-paper-faint sm:inline">{conversation.runs.length} {conversation.runs.length === 1 ? "run" : "runs"} · updated {timeAgo(conversation.updated_at)}</span>}
      {showPanelButton && (
        <IconButton label="Show trace and sources" onClick={onOpenPanel}>
          <PanelRight className="size-4" />
        </IconButton>
      )}
      {conversation && (
        <ButtonLink to="/app/research" size="sm" variant="ghost" icon={<Plus className="size-3.5" />}>
          New session
        </ButtonLink>
      )}
    </div>
  );
}

// ── thread ────────────────────────────────────────────────────────────────────────
function Thread({
  runs,
  focusRunId,
  activeCitation,
  onFocus,
  onCitation,
  onFollowUp,
  onSuggestion,
}: {
  runs: RunSummary[];
  focusRunId: string | null;
  activeCitation: number | null;
  onFocus: (id: string) => void;
  onCitation: (runId: string, ref: number) => void;
  onFollowUp: (q: string) => void;
  onSuggestion: (question: string, mode: ResearchMode) => void;
}) {
  const end = useRef<HTMLDivElement>(null);
  const lastId = runs.at(-1)?.id;
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [lastId]);

  if (!runs.length) return <NewSessionIntro onSuggestion={onSuggestion} />;
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[780px] space-y-12 px-5 py-8 sm:px-8">
        {runs.map((r, i) => (
          <RunTurn
            key={r.id}
            summary={r}
            index={i + 1}
            focused={r.id === focusRunId}
            activeCitation={r.id === focusRunId ? activeCitation : null}
            onFocus={() => onFocus(r.id)}
            onCitation={(ref) => onCitation(r.id, ref)}
            onFollowUp={i === runs.length - 1 ? onFollowUp : undefined}
          />
        ))}
        <div ref={end} />
      </div>
    </div>
  );
}

function RunTurn({
  summary,
  index,
  focused,
  activeCitation,
  onFocus,
  onCitation,
  onFollowUp,
}: {
  summary: RunSummary;
  index: number;
  focused: boolean;
  activeCitation: number | null;
  onFocus: () => void;
  onCitation: (ref: number) => void;
  onFollowUp?: (q: string) => void;
}) {
  // A plain (polling) query: the inspector panel owns the SSE stream for the focused run.
  const run = useQuery({
    queryKey: ["run", summary.id],
    queryFn: () => api.research.get(summary.id),
    refetchInterval: (q) => (isRunActive(q.state.data?.status ?? summary.status) ? 4000 : false),
  });

  return (
    <div className={cx("group relative", focused && "before:absolute before:top-1 before:bottom-1 before:-left-4 before:w-px before:bg-ember/50 sm:before:-left-5")}>
      <button type="button" onClick={onFocus} className="mb-4 flex w-full items-start gap-3 text-left" aria-label={`Inspect run ${index}`} aria-pressed={focused}>
        <span className="mt-1.5 font-mono text-[10.5px] text-paper-faint">Q{index}</span>
        <h2 className="font-serif text-[22px] leading-snug text-paper">{summary.question}</h2>
      </button>
      <div className="pl-7">
        {run.data ? (
          <RunAnswer run={run.data} activeCitation={activeCitation} onCitation={onCitation} onFollowUp={onFollowUp} />
        ) : run.isError ? (
          <ErrorState error={run.error} onRetry={() => void run.refetch()} title="Could not load this run" />
        ) : (
          <div className="space-y-2.5">
            <Skeleton className="h-4 w-[90%]" />
            <Skeleton className="h-4 w-[75%]" />
          </div>
        )}
      </div>
    </div>
  );
}

function NewSessionIntro({ onSuggestion }: { onSuggestion: (question: string, mode: ResearchMode) => void }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-[780px] flex-col px-5 pt-[12vh] pb-10 sm:px-8">
        <p className="eyebrow">New research session</p>
        <h1 className="mt-3 font-serif text-[40px] leading-tight font-light text-paper">
          What do you want to <em>find out</em>?
        </h1>
        <p className="mt-3 max-w-xl text-[14px] leading-relaxed text-paper-mute">
          The agent plans the question, searches your indexed documents, re-searches when evidence is thin, verifies each claim and cites the exact page. Watch every step in the trace.
        </p>
        <DemoSuggestions onPick={onSuggestion} />
        <dl className="mt-10 grid gap-px overflow-hidden rounded-xl border hairline bg-[var(--line)] sm:grid-cols-2">
          {MODES.map(({ value, label, icon: Icon, body }) => (
            <div key={value} className="bg-ink-900 p-4">
              <dt className="flex items-center gap-2 text-[13px] text-paper">
                <Icon className="size-3.5 text-ember" aria-hidden />
                {label}
              </dt>
              <dd className="mt-1 text-[12.5px] text-paper-mute">{body}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}

function ThreadSkeleton() {
  return (
    <div className="min-h-0 flex-1 overflow-hidden">
      <div className="mx-auto max-w-[780px] space-y-4 px-8 py-8" role="status" aria-label="Loading session">
        <Skeleton className="h-7 w-2/3" />
        <Skeleton className="h-4 w-[92%]" />
        <Skeleton className="h-4 w-[86%]" />
        <Skeleton className="h-4 w-[60%]" />
      </div>
    </div>
  );
}

// ── composer ──────────────────────────────────────────────────────────────────────
type Scope = { kind: "all" } | { kind: "collection"; id: string } | { kind: "documents"; ids: string[] };

export function Composer({ conversation, draft, onDraftConsumed, onCreated }: { conversation: ConversationDetail | null; draft: Draft | null; onDraftConsumed: () => void; onCreated: (run: Run) => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { user } = useAuth();
  const demo = useDemoInfo();
  // A new demo workspace indexes its sample documents in the background: poll while any of them is still
  // pending or processing. Waiting for the number of sample files instead never ended once one failed or
  // was deleted: the banner stayed up and /documents and /collections were polled every 2 s for good.
  const demoDocCount = user?.is_demo ? (demo.data?.documents.length ?? 0) : 0;
  const inProgress = useQuery({
    queryKey: ["documents", "in-progress"],
    queryFn: documentsInProgress,
    enabled: demoDocCount > 0,
    refetchInterval: (q) => ((q.state.data ?? 0) > 0 ? 2000 : false),
  });
  const stillIndexing = demoDocCount > 0 && (inProgress.data ?? 0) > 0;
  const docs = useQuery({
    queryKey: ["documents", INDEXED_COUNT_QUERY],
    queryFn: () => api.documents.list(INDEXED_COUNT_QUERY),
    refetchInterval: stillIndexing ? 2000 : false,
  });
  // Collection counts in the scope menu ("Sample documents (9)") follow the indexing progress.
  const collections = useQuery({ queryKey: ["collections"], queryFn: api.collections.list, refetchInterval: stillIndexing ? 2000 : false });
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<ResearchMode>("auto");
  const [scope, setScope] = useState<Scope>(conversation?.collection_id ? { kind: "collection", id: conversation.collection_id } : { kind: "all" });
  const [engine, setEngine] = useState("");
  const [picker, setPicker] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (draft) {
      setQuestion(draft.question);
      if (draft.mode) setMode(draft.mode);
      onDraftConsumed();
      input.current?.focus();
    }
  }, [draft, onDraftConsumed]);

  // Grow the textarea with its content, up to a limit.
  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [question]);

  const create = useMutation({
    mutationFn: () => {
      const [provider, model] = engine ? engine.split("::") : [null, null];
      return api.research.create({
        question: question.trim(),
        mode,
        conversation_id: conversation?.id ?? null,
        collection_id: scope.kind === "collection" ? scope.id : null,
        document_ids: scope.kind === "documents" ? scope.ids : [],
        provider,
        model,
      });
    },
    onSuccess: (run) => {
      qc.setQueryData(["run", run.id], run);
      setQuestion("");
      onCreated(run);
      void qc.invalidateQueries({ queryKey: ["conversations"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      if (conversation) void qc.invalidateQueries({ queryKey: ["conversation", conversation.id] });
      else if (run.conversation_id) navigate(`/app/research/${run.conversation_id}`, { replace: true });
    },
  });

  const indexedCount = docs.data?.total ?? null;
  const noDocs = indexedCount === 0;
  const demoIndexing = stillIndexing && indexedCount !== null;
  const canSubmit = question.trim().length >= 3 && !create.isPending && !noDocs;
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (canSubmit) create.mutate();
  };

  return (
    <div className="shrink-0 border-t hairline bg-ink-950/80 px-4 pt-3 pb-4 backdrop-blur sm:px-8">
      <form onSubmit={submit} className="mx-auto max-w-[780px]" aria-label="Ask the research agent">
        {demoIndexing ? (
          <p role="status" className="mb-2 rounded-lg border border-ochre/25 bg-ochre/[0.06] px-3 py-2 text-[12.5px] text-ochre">
            Indexing the sample documents: {indexedCount} of {indexedCount + (inProgress.data ?? 0)} ready. {noDocs ? "You can ask once the first one is indexed." : "Questions only search indexed documents."}
          </p>
        ) : noDocs && (
          <p className="mb-2 rounded-lg border border-ochre/25 bg-ochre/[0.06] px-3 py-2 text-[12.5px] text-ochre">
            No indexed documents yet.{" "}
            <Link to="/app/upload" className="underline underline-offset-2">
              Upload a file
            </Link>{" "}
            to start researching.
          </p>
        )}
        <div className="rounded-2xl border hairline-strong bg-ink-900 shadow-[0_-12px_40px_-24px_rgb(0_0_0/0.8)] focus-within:border-ember/50">
          <textarea
            ref={input}
            name="question"
            aria-label="Research question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
            rows={1}
            maxLength={4000}
            placeholder={conversation ? "Ask a follow-up…" : "Ask a question about your documents…"}
            className="block max-h-[220px] w-full resize-none bg-transparent px-4 pt-3.5 pb-2 font-serif text-[16.5px] leading-relaxed text-paper outline-none placeholder:text-paper-faint"
          />
          <div className="flex flex-wrap items-center gap-2 px-2.5 pb-2.5">
            <label className="sr-only" htmlFor="mode">
              Mode
            </label>
            <Select id="mode" value={mode} onChange={(e) => setMode(e.target.value as ResearchMode)} className="!h-7 !w-auto !rounded-md !text-[12px]" title={MODES.find((m) => m.value === mode)?.body}>
              {MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </Select>
            <ScopeSelect scope={scope} onScope={setScope} collections={collections.data ?? []} onPickDocuments={() => setPicker(true)} />
            <EngineSelect value={engine} onChange={setEngine} />
            {/* Hint and send button stay together at the end of the row, even when the selects wrap. */}
            <div className="ml-auto flex shrink-0 items-center gap-2">
              <span className="hidden font-mono text-[10.5px] text-paper-faint sm:inline">
                {indexedCount !== null && `${formatNumber(indexedCount)} indexed docs · `}⏎ to send
              </span>
              <Button type="submit" variant="primary" size="sm" className="!h-8 !w-8 !rounded-lg !px-0" disabled={!canSubmit} loading={create.isPending} aria-label="Send question">
                {!create.isPending && <ArrowUp className="size-4" />}
              </Button>
            </div>
          </div>
        </div>
        {create.isError && (
          <div className="mt-2">
            <InlineError error={create.error} />
          </div>
        )}
      </form>
      {picker && (
        <DocumentPicker
          onClose={() => setPicker(false)}
          initial={scope.kind === "documents" ? scope.ids : []}
          onApply={(ids) => {
            setScope(ids.length ? { kind: "documents", ids } : { kind: "all" });
            setPicker(false);
          }}
        />
      )}
    </div>
  );
}

function ScopeSelect({ scope, onScope, collections, onPickDocuments }: { scope: Scope; onScope: (s: Scope) => void; collections: Collection[]; onPickDocuments: () => void }) {
  const value = scope.kind === "all" ? "all" : scope.kind === "collection" ? `c:${scope.id}` : "docs";
  return (
    <>
      <label className="sr-only" htmlFor="scope">
        Search scope
      </label>
      <Select
        id="scope"
        value={value}
        onChange={(e) => {
          const v = e.target.value;
          if (v === "all") onScope({ kind: "all" });
          else if (v === "pick") onPickDocuments();
          else if (v.startsWith("c:")) onScope({ kind: "collection", id: v.slice(2) });
        }}
        className="!h-7 !w-auto max-w-[180px] !rounded-md !text-[12px]"
      >
        <option value="all">All documents</option>
        {collections.length > 0 && (
          <optgroup label="Collection">
            {collections.map((c) => (
              <option key={c.id} value={`c:${c.id}`}>
                {c.name} ({c.indexed_count})
              </option>
            ))}
          </optgroup>
        )}
        {scope.kind === "documents" && <option value="docs">{scope.ids.length} selected document{scope.ids.length === 1 ? "" : "s"}</option>}
        <option value="pick">Choose documents…</option>
      </Select>
    </>
  );
}

/** Provider/model choice. Providers without a server-side key are listed but disabled, never faked. */
export function EngineSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const settings = useServerSettings();
  const server = settings.data?.server;
  const prefs = settings.data?.user;
  if (!server || !prefs) return null;
  const defaultLabel = prefs.llm_provider === "demo" ? "Extractive demo" : prefs.llm_model;
  const missing = (["anthropic", "openai"] as const).filter((p) => !server.providers_configured[p]);
  return (
    <>
      <label className="sr-only" htmlFor="engine">
        Reasoning engine
      </label>
      <Select id="engine" value={value} onChange={(e) => onChange(e.target.value)} className="!h-7 !w-auto max-w-[200px] !rounded-md !text-[12px]">
        <option value="">Default · {defaultLabel}</option>
        {Object.entries(server.available_models).map(([provider, models]) => (
          <optgroup key={provider} label={provider === "demo" ? "Demo (no LLM)" : provider === "anthropic" ? "Anthropic" : provider === "openai" ? "OpenAI" : provider}>
            {models.map((m) => (
              <option key={m} value={`${provider}::${m}`}>
                {m}
              </option>
            ))}
          </optgroup>
        ))}
        {missing.map((p) => (
          <option key={p} disabled value="">
            {p === "anthropic" ? "Anthropic" : "OpenAI"} — unavailable (no API key on server)
          </option>
        ))}
      </Select>
    </>
  );
}

export function DocumentPicker({ onClose, initial, onApply }: { onClose: () => void; initial: string[]; onApply: (ids: string[]) => void }) {
  // Mounted only while open, so the selection starts from `initial` each time it opens.
  const [chosen, setChosen] = useState<Set<string>>(() => new Set(initial));
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQ(filter.trim()), 250);
    return () => clearTimeout(t);
  }, [filter]);
  // The server filters by file name or title and pages the result, so every indexed document can be
  // found, not only the newest 200 that a single request returns.
  const list = useInfiniteQuery({
    queryKey: ["documents", "picker", q],
    queryFn: ({ pageParam }) => api.documents.list({ status: "indexed", q: q || undefined, limit: PAGE_SIZE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => nextPagedOffset(last, pages),
    placeholderData: keepPreviousData,
  });
  const visible = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const noDocuments = !q && list.data?.pages[0]?.total === 0;
  const toggle = (id: string) =>
    setChosen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else if (next.size < 50) next.add(id);
      return next;
    });

  return (
    <Modal
      open
      onClose={onClose}
      title="Limit the search to documents"
      width="max-w-lg"
      footer={
        <>
          <Button variant="ghost" onClick={() => onApply([])}>
            Search everything
          </Button>
          <Button variant="primary" onClick={() => onApply([...chosen])} disabled={chosen.size === 0}>
            Use {chosen.size || ""} selected
          </Button>
        </>
      }
    >
      {list.isError && !list.isFetchNextPageError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} title="Could not load documents" />
      ) : !list.data ? (
        <SkeletonRows rows={4} />
      ) : noDocuments ? (
        <EmptyState className="py-8" icon={<FileStack className="size-5" />} title="No indexed documents" body="Only fully indexed documents can be searched." />
      ) : (
        <div className="space-y-3">
          <Input name="filter" type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by name…" aria-label="Filter documents" />
          <ul className="max-h-[50vh] space-y-px overflow-y-auto">
            {visible.map((d) => {
              const on = chosen.has(d.id);
              return (
                <li key={d.id}>
                  <button type="button" role="checkbox" aria-checked={on} onClick={() => toggle(d.id)} className={cx("flex w-full items-center gap-3 rounded-md px-2.5 py-2 text-left", on ? "bg-ink-750" : "hover:bg-ink-800")}>
                    <span className={cx("grid size-4 shrink-0 place-items-center rounded border", on ? "border-ember bg-ember text-ink-950" : "hairline-strong")}>{on && <Check className="size-3" />}</span>
                    <span className="min-w-0 flex-1 truncate text-[13px] text-paper-dim">{d.title || d.filename}</span>
                    <span className="font-mono text-[10.5px] text-paper-faint">{d.page_count}p</span>
                  </button>
                </li>
              );
            })}
            {visible.length === 0 && <li className="py-4 text-center text-[12.5px] text-paper-faint">No documents match.</li>}
            {(list.hasNextPage || list.isFetchNextPageError) && (
              <li>
                <LoadMore
                  hasMore={list.hasNextPage}
                  loading={list.isFetchingNextPage}
                  onMore={() => void list.fetchNextPage()}
                  error={list.isFetchNextPageError ? list.error : undefined}
                  shown={visible.length}
                  className="!pt-2"
                />
              </li>
            )}
          </ul>
          <p className="font-mono text-[10.5px] text-paper-faint">{chosen.size} selected · max 50</p>
        </div>
      )}
    </Modal>
  );
}

// ── inspector panel ───────────────────────────────────────────────────────────────
function RunPanel({ runId, tab, onTab, activeCitation, onCitation }: { runId: string | null; tab: "trace" | "sources"; onTab: (t: "trace" | "sources") => void; activeCitation: number | null; onCitation: (ref: number) => void }) {
  const { run, active, stream } = useLiveRun(runId);
  const tabs: { id: "trace" | "sources"; label: string; count?: number }[] = [
    { id: "trace", label: "Agent trace", count: run?.steps.length },
    { id: "sources", label: "Sources", count: run?.citations.length },
  ];
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-12 shrink-0 items-center gap-1 border-b hairline px-3" role="tablist" aria-label="Inspector">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => onTab(t.id)}
            className={cx("flex h-8 items-center gap-1.5 rounded-md px-2.5 text-[12.5px] transition-colors", tab === t.id ? "bg-ink-750 text-paper" : "text-paper-mute hover:text-paper")}
          >
            {t.label}
            {t.count ? <span className="font-mono text-[10.5px] text-paper-faint">{t.count}</span> : null}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-2">
          {active && <StreamIndicator state={stream} />}
          {run && (
            <Link to={`/app/runs/${run.id}`} className="font-mono text-[10.5px] text-paper-mute hover:text-paper">
              full view ↗
            </Link>
          )}
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" role="tabpanel">
        {!runId ? (
          <PanelEmpty />
        ) : !run ? (
          <div className="space-y-3">
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
          </div>
        ) : tab === "trace" ? (
          <AgentTimeline steps={run.steps} active={active} dense />
        ) : (
          <SourceList citations={run.citations} active={activeCitation} onSelect={onCitation} />
        )}
      </div>
    </div>
  );
}

function StreamIndicator({ state }: { state: StreamState }) {
  const map: Record<StreamState, { label: string; cls: string } | null> = {
    idle: null,
    connecting: { label: "connecting", cls: "text-paper-mute" },
    open: { label: "live", cls: "text-ember" },
    reconnecting: { label: "reconnecting", cls: "text-ochre" },
    closed: null,
    error: { label: "polling", cls: "text-ochre" },
  };
  const s = map[state];
  if (!s) return null;
  return (
    <span className={cx("flex items-center gap-1.5 font-mono text-[10.5px]", s.cls)} title={state === "error" ? "Live stream unavailable; refreshing every few seconds instead" : undefined}>
      <span className={cx("size-1.5 rounded-full bg-current", state === "open" && "animate-pulse")} />
      {s.label}
    </span>
  );
}

function PanelEmpty(): ReactNode {
  return (
    <div className="flex h-full flex-col items-center justify-center px-6 text-center">
      <ListTree className="size-5 text-paper-faint" aria-hidden />
      <p className="mt-3 text-[13px] text-paper-dim">The agent's trace appears here</p>
      <p className="mt-1 text-[12px] text-paper-faint">Planning, tool calls, evidence checks and verification stream in live as the run executes.</p>
    </div>
  );
}
