import { keepPreviousData, useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { History as HistoryIcon, MessageSquareText, Pencil, Search, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { PageHeader } from "../components/AppShell";
import { RunStatusBadge } from "../components/status";
import { Button, ButtonLink, ConfirmModal, EmptyState, ErrorState, IconButton, InlineError, Input, LoadMore, Modal, Segmented, SkeletonRows } from "../components/ui";
import { api } from "../lib/api";
import { formatDate, formatDuration, pluralize, timeAgo } from "../lib/format";
import { PAGE_SIZE, nextArrayOffset, uniqueById } from "../lib/paging";
import type { Conversation } from "../lib/types";

/** Bucket items by recency relative to `now` (local time). */
export function groupByDate<T>(items: T[], getDate: (item: T) => string, now = new Date()): { label: string; items: T[] }[] {
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const day = 86_400_000;
  const buckets: { label: string; test: (t: number) => boolean }[] = [
    { label: "Today", test: (t) => t >= startOfToday },
    { label: "Yesterday", test: (t) => t >= startOfToday - day },
    { label: "Previous 7 days", test: (t) => t >= startOfToday - 7 * day },
    { label: "Previous 30 days", test: (t) => t >= startOfToday - 30 * day },
    { label: "Older", test: () => true },
  ];
  const groups = buckets.map((b) => ({ label: b.label, items: [] as T[] }));
  for (const item of items) {
    const t = new Date(getDate(item)).getTime();
    const index = buckets.findIndex((b) => b.test(t));
    groups[index].items.push(item);
  }
  return groups.filter((g) => g.items.length > 0);
}

/**
 * A new session is titled with its first question (whitespace collapsed, cut to 120 characters with "…"),
 * so the "Last:" line only adds information once the user renamed it or asked a different follow-up.
 */
export function showLastQuestion(c: Pick<Conversation, "title" | "last_question">): boolean {
  if (!c.last_question) return false;
  const question = c.last_question.split(/\s+/).filter(Boolean).join(" ");
  const stem = c.title.endsWith("…") ? c.title.slice(0, -1) : c.title;
  return c.title.endsWith("…") ? !question.startsWith(stem) : question !== c.title;
}

export default function HistoryPage() {
  const [tab, setTab] = useState<"sessions" | "runs">("sessions");
  return (
    <div className="pb-16">
      <PageHeader
        eyebrow="History"
        title="Research history"
        description="Every session and every agent run, with its trace. Delete anything you no longer need."
        actions={
          <Segmented
            ariaLabel="History view"
            value={tab}
            onChange={setTab}
            options={[
              { value: "sessions", label: "Sessions" },
              { value: "runs", label: "Runs" },
            ]}
          />
        }
      />
      <div className="px-6 pt-6 lg:px-10">{tab === "sessions" ? <Sessions /> : <Runs />}</div>
    </div>
  );
}

function Sessions() {
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);
  const conversations = useInfiniteQuery({
    queryKey: ["conversations", "list", q],
    queryFn: ({ pageParam }) => api.conversations.list({ q: q || undefined, limit: PAGE_SIZE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => nextArrayOffset(last, pages),
    placeholderData: keepPreviousData,
  });
  const sessions = conversations.data ? uniqueById(conversations.data.pages) : undefined;
  const [renaming, setRenaming] = useState<Conversation | null>(null);
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: (id: string) => api.conversations.remove(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["conversations"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      setDeleting(null);
    },
  });

  return (
    <>
      <div className="relative mb-5 max-w-md">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-paper-faint" aria-hidden />
        <Input name="q" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search sessions and questions…" aria-label="Search sessions" className="pl-8" maxLength={200} />
      </div>
      {conversations.isError && !conversations.isFetchNextPageError ? (
        <ErrorState error={conversations.error} onRetry={() => void conversations.refetch()} title="Could not load sessions" />
      ) : !sessions ? (
        <SkeletonRows rows={6} />
      ) : sessions.length === 0 ? (
        q ? (
          <p className="py-10 text-center text-[13px] text-paper-faint">No sessions match “{q}”.</p>
        ) : (
          <EmptyState
            icon={<HistoryIcon className="size-5" />}
            title="No research sessions yet"
            body="Each question you ask starts a session; follow-ups stay in the same thread."
            action={
              <ButtonLink to="/app/research" variant="primary">
                Ask a question
              </ButtonLink>
            }
          />
        )
      ) : (
        <div className="space-y-8">
          {groupByDate(sessions, (c) => c.updated_at).map((group) => (
            <section key={group.label} aria-label={group.label}>
              <h2 className="eyebrow mb-2">{group.label}</h2>
              <ul className="divide-y divide-[var(--line)] overflow-hidden rounded-xl border hairline">
                {group.items.map((c) => (
                  <li key={c.id} className="group flex items-center gap-4 bg-ink-900/40 px-4 py-3 hover:bg-ink-900">
                    <MessageSquareText className="size-4 shrink-0 text-paper-faint" aria-hidden />
                    <Link to={`/app/research/${c.id}`} className="min-w-0 flex-1">
                      <p className="truncate text-[13.5px] text-paper group-hover:text-ember">{c.title}</p>
                      {showLastQuestion(c) && <p className="mt-0.5 truncate text-[12px] text-paper-mute">Last: {c.last_question}</p>}
                    </Link>
                    <span className="hidden shrink-0 font-mono text-[10.5px] text-paper-faint sm:inline">
                      {c.run_count} {c.run_count === 1 ? "run" : "runs"} · {timeAgo(c.updated_at)}
                    </span>
                    <div className="flex shrink-0 gap-0.5">
                      <IconButton label="Rename session" onClick={() => setRenaming(c)}>
                        <Pencil className="size-3.5" />
                      </IconButton>
                      <IconButton label="Delete session" className="hover:!text-rose" onClick={() => setDeleting(c)}>
                        <Trash2 className="size-3.5" />
                      </IconButton>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <LoadMore
            hasMore={conversations.hasNextPage}
            loading={conversations.isFetchingNextPage}
            onMore={() => void conversations.fetchNextPage()}
            error={conversations.isFetchNextPageError ? conversations.error : undefined}
            shown={sessions.length}
            className="!pt-0"
          />
        </div>
      )}
      {renaming && <RenameModal conversation={renaming} onClose={() => setRenaming(null)} />}
      <ConfirmModal
        open={Boolean(deleting)}
        onClose={() => {
          remove.reset();
          setDeleting(null);
        }}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
        loading={remove.isPending}
        error={remove.error}
        title="Delete session?"
        body={
          <p>
            <span className="text-paper">{deleting?.title}</span> and its {pluralize(deleting?.run_count ?? 0, "run")} and traces will be deleted. Saved reports are kept.
          </p>
        }
      />
    </>
  );
}

function RenameModal({ conversation, onClose }: { conversation: Conversation; onClose: () => void }) {
  const [title, setTitle] = useState(conversation.title);
  const qc = useQueryClient();
  const rename = useMutation({
    mutationFn: () => api.conversations.rename(conversation.id, title.trim()),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["conversations"] });
      void qc.invalidateQueries({ queryKey: ["conversation", conversation.id] });
      onClose();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (title.trim()) rename.mutate();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title="Rename session"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form="rename-form" variant="primary" loading={rename.isPending} disabled={!title.trim() || title.trim() === conversation.title}>
            Save
          </Button>
        </>
      }
    >
      <form id="rename-form" onSubmit={submit} className="space-y-3">
        <Input name="title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} aria-label="Session title" />
        <InlineError error={rename.error} />
      </form>
    </Modal>
  );
}

function Runs() {
  const runs = useInfiniteQuery({
    queryKey: ["runs", "history"],
    queryFn: ({ pageParam }) => api.research.list({ limit: PAGE_SIZE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => nextArrayOffset(last, pages),
    refetchInterval: (q) => (q.state.data?.pages.some((page) => page.some((r) => r.status === "queued" || r.status === "running")) ? 4000 : false),
  });
  const items = runs.data ? uniqueById(runs.data.pages) : undefined;
  if (runs.isError && !runs.isFetchNextPageError) return <ErrorState error={runs.error} onRetry={() => void runs.refetch()} title="Could not load runs" />;
  if (!items) return <SkeletonRows rows={6} />;
  if (items.length === 0) return <EmptyState icon={<HistoryIcon className="size-5" />} title="No runs yet" body="Runs appear here with their status, engine and timing." />;
  return (
    <>
      <div className="overflow-x-auto rounded-xl border hairline">
        <table className="w-full min-w-[720px] text-[13px]">
          <thead>
            <tr className="border-b hairline bg-ink-900/70 text-left text-[11.5px] text-paper-mute">
              {/* The question column takes the spare width; the others shrink to their content. */}
              <th className="w-full px-4 py-2.5 font-normal">Question</th>
              <th className="px-3 py-2.5 font-normal whitespace-nowrap">Status</th>
              <th className="px-3 py-2.5 font-normal whitespace-nowrap">Mode</th>
              <th className="px-3 py-2.5 font-normal whitespace-nowrap">Engine</th>
              <th className="px-3 py-2.5 text-right font-normal whitespace-nowrap">Time</th>
              <th className="px-3 py-2.5 font-normal whitespace-nowrap">Started</th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <tr key={r.id} className="border-b hairline last:border-0 hover:bg-ink-900/60">
                <td className="max-w-0 px-4 py-2.5">
                  <Link to={`/app/runs/${r.id}`} className="block truncate text-paper hover:text-ember" title={r.question}>
                    {r.question}
                  </Link>
                </td>
                <td className="px-3 py-2.5 whitespace-nowrap">
                  <RunStatusBadge status={r.status} />
                </td>
                <td className="px-3 py-2.5 text-[12px] whitespace-nowrap text-paper-dim">{r.mode}</td>
                <td className="px-3 py-2.5 font-mono text-[11px] text-paper-mute">
                  {/* max-width is ignored on table cells, so the cap lives on an inner block. */}
                  <span className="block max-w-[180px] truncate" title={r.provider === "demo" ? undefined : r.model}>
                    {r.provider === "demo" ? "extractive demo" : r.model}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right font-mono text-[11.5px] whitespace-nowrap text-paper-dim">{formatDuration(r.latency_ms)}</td>
                <td className="px-3 py-2.5 text-[12px] whitespace-nowrap text-paper-mute" title={formatDate(r.created_at)}>
                  {timeAgo(r.created_at)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <LoadMore
        hasMore={runs.hasNextPage}
        loading={runs.isFetchingNextPage}
        onMore={() => void runs.fetchNextPage()}
        error={runs.isFetchNextPageError ? runs.error : undefined}
        shown={items.length}
      />
    </>
  );
}
