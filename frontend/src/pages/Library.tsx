import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileStack, FolderInput, Pencil, Plus, RefreshCw, Search, ShieldAlert, Trash2, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { PageHeader } from "../components/AppShell";
import { DocumentStatusBadge } from "../components/status";
import { Badge, Button, ButtonLink, ConfirmModal, EmptyState, ErrorState, Field, IconButton, InlineError, Input, Modal, Segmented, Select, SkeletonRows, cx } from "../components/ui";
import { api } from "../lib/api";
import { collectionColor } from "../lib/collections";
import { CollectionModal } from "../components/CollectionModal";
import { formatBytes, formatNumber, pluralize, timeAgo } from "../lib/format";
import type { Collection, DocumentItem } from "../lib/types";

const PAGE_SIZE = 25;
type StatusFilter = "all" | "indexed" | "processing" | "pending" | "failed";

export default function Library() {
  const [params, setParams] = useSearchParams();
  const collection = params.get("collection"); // null = all, "none" = unfiled, else id
  const status = (params.get("status") as StatusFilter | null) ?? "all";
  const page = Math.max(0, Number(params.get("page") ?? 0) || 0);
  const [search, setSearch] = useState(params.get("q") ?? "");
  const q = params.get("q") ?? "";

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === "" || v === "all") next.delete(k);
      else next.set(k, v);
    }
    if (!("page" in patch)) next.delete("page");
    setParams(next, { replace: true });
  };

  // Debounce the search box into the URL.
  useEffect(() => {
    const t = setTimeout(() => {
      if (search.trim() !== q) update({ q: search.trim() || null });
    }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const collections = useQuery({ queryKey: ["collections"], queryFn: api.collections.list });
  const query = { collection_id: collection, status: status === "all" ? null : status, q: q || undefined, limit: PAGE_SIZE, offset: page * PAGE_SIZE };
  const docs = useQuery({
    queryKey: ["documents", query],
    queryFn: () => api.documents.list(query),
    placeholderData: keepPreviousData,
    refetchInterval: (qr) => (qr.state.data?.items.some((d) => d.status === "pending" || d.status === "processing") ? 3000 : false),
  });

  const [editing, setEditing] = useState<Collection | "new" | null>(null);
  const [deletingCollection, setDeletingCollection] = useState<Collection | null>(null);
  const activeCollection = collections.data?.find((c) => c.id === collection) ?? null;

  return (
    <div className="pb-16">
      <PageHeader
        eyebrow="Library"
        title="Documents"
        description="Everything the agent can search. Only you can see or retrieve these files."
        actions={
          <>
            <Button variant="outline" icon={<Plus className="size-3.5" />} onClick={() => setEditing("new")}>
              New collection
            </Button>
            <ButtonLink to={collection && collection !== "none" ? `/app/upload?collection=${collection}` : "/app/upload"} variant="primary" icon={<Upload className="size-3.5" />}>
              Upload
            </ButtonLink>
          </>
        }
      />
      <div className="grid gap-8 px-6 pt-6 lg:grid-cols-[220px_1fr] lg:px-10">
        <nav aria-label="Collections" className="space-y-0.5">
          <p className="eyebrow mb-2 px-2">Collections</p>
          <CollectionLink label="All documents" active={!collection} onClick={() => update({ collection: null })} />
          {collections.data?.map((c) => (
            <CollectionLink key={c.id} label={c.name} color={collectionColor(c.color)} count={c.document_count} active={collection === c.id} onClick={() => update({ collection: c.id })} />
          ))}
          <CollectionLink label="Unfiled" active={collection === "none"} onClick={() => update({ collection: "none" })} muted />
          {collections.isError && <InlineError error={collections.error} />}
        </nav>

        <section className="min-w-0">
          {activeCollection && (
            <div className="mb-5 flex flex-wrap items-start justify-between gap-3 rounded-xl border hairline bg-ink-900/60 px-4 py-3">
              <div className="min-w-0">
                <p className="flex items-center gap-2 text-[14px] text-paper">
                  <span className="size-2 rounded-full" style={{ background: collectionColor(activeCollection.color) }} />
                  {activeCollection.name}
                </p>
                <p className="mt-0.5 text-[12.5px] text-paper-mute">
                  {activeCollection.description || "No description."} · {formatNumber(activeCollection.indexed_count)} of {formatNumber(activeCollection.document_count)} indexed
                </p>
              </div>
              <div className="flex gap-1">
                <Button size="sm" variant="ghost" icon={<Pencil className="size-3" />} onClick={() => setEditing(activeCollection)}>
                  Edit
                </Button>
                <Button size="sm" variant="ghost" icon={<Trash2 className="size-3" />} onClick={() => setDeletingCollection(activeCollection)}>
                  Delete
                </Button>
              </div>
            </div>
          )}

          <div className="mb-4 flex flex-wrap items-center gap-3">
            <div className="relative min-w-[220px] flex-1">
              <Search className="pointer-events-none absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-paper-faint" aria-hidden />
              <Input name="q" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by file name or title…" aria-label="Search documents" className="pl-8" maxLength={200} />
            </div>
            <Segmented<StatusFilter>
              ariaLabel="Filter by status"
              size="sm"
              value={status}
              onChange={(v) => update({ status: v })}
              options={[
                { value: "all", label: "All" },
                { value: "indexed", label: "Indexed" },
                { value: "processing", label: "Indexing" },
                { value: "pending", label: "Queued" },
                { value: "failed", label: "Failed" },
              ]}
            />
          </div>

          {docs.isError ? (
            <ErrorState error={docs.error} onRetry={() => void docs.refetch()} title="Could not load documents" />
          ) : !docs.data ? (
            <SkeletonRows rows={6} />
          ) : docs.data.items.length === 0 ? (
            <EmptyState
              icon={<FileStack className="size-5" />}
              title={q || status !== "all" ? "No documents match" : collection ? "This collection is empty" : "No documents yet"}
              body={q || status !== "all" ? "Try a different search or status filter." : "Upload PDF, DOCX or TXT files and they will be parsed, chunked and embedded for search."}
              action={
                q || status !== "all" ? (
                  <Button
                    variant="outline"
                    onClick={() => {
                      setSearch("");
                      update({ q: null, status: null });
                    }}
                  >
                    Clear filters
                  </Button>
                ) : (
                  <ButtonLink to="/app/upload" variant="primary" icon={<Upload className="size-3.5" />}>
                    Upload documents
                  </ButtonLink>
                )
              }
            />
          ) : (
            <>
              <DocumentTable items={docs.data.items} collections={collections.data ?? []} />
              <Pager page={page} total={docs.data.total} onPage={(p) => update({ page: p ? String(p) : null })} fetching={docs.isFetching} />
            </>
          )}
        </section>
      </div>

      {editing && <CollectionModal collection={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      <DeleteCollection collection={deletingCollection} onClose={() => setDeletingCollection(null)} onDeleted={() => update({ collection: null })} />
    </div>
  );
}

function CollectionLink({ label, color, count, active, onClick, muted }: { label: string; color?: string; count?: number; active: boolean; onClick: () => void; muted?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={cx("flex h-8 w-full items-center gap-2.5 rounded-md px-2 text-left text-[13px] transition-colors", active ? "bg-ink-750 text-paper" : muted ? "text-paper-faint hover:bg-ink-800 hover:text-paper-dim" : "text-paper-mute hover:bg-ink-800 hover:text-paper")}
    >
      <span className="size-2 shrink-0 rounded-full" style={{ background: color ?? "transparent", boxShadow: color ? undefined : "inset 0 0 0 1px var(--line-strong)" }} />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {count !== undefined && <span className="font-mono text-[10.5px] text-paper-faint">{count}</span>}
    </button>
  );
}

// ── table ─────────────────────────────────────────────────────────────────────────
function DocumentTable({ items, collections }: { items: DocumentItem[]; collections: Collection[] }) {
  const qc = useQueryClient();
  const [moving, setMoving] = useState<DocumentItem | null>(null);
  const [deleting, setDeleting] = useState<DocumentItem | null>(null);
  const [rowError, setRowError] = useState<{ id: string; error: unknown } | null>(null);
  const byId = new Map(collections.map((c) => [c.id, c]));
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["documents"] });
    void qc.invalidateQueries({ queryKey: ["collections"] });
    void qc.invalidateQueries({ queryKey: ["dashboard"] });
  };
  const reindex = useMutation({
    mutationFn: (id: string) => api.documents.reindex(id),
    onSuccess: refresh,
    onError: (error, id) => setRowError({ id, error }),
  });
  const download = useMutation({
    mutationFn: (d: DocumentItem) => api.documents.download(d.id, d.filename),
    onError: (error, d) => setRowError({ id: d.id, error }),
  });

  return (
    <div className="overflow-x-auto rounded-xl border hairline">
      <table className="w-full min-w-[760px] text-[13px]">
        <thead>
          <tr className="border-b hairline bg-ink-900/70 text-left text-[11.5px] text-paper-mute">
            {/* The document column takes the spare width; the others shrink to their content. */}
            <th className="w-full px-4 py-2.5 font-normal">Document</th>
            <th className="px-3 py-2.5 font-normal whitespace-nowrap">Status</th>
            <th className="px-3 py-2.5 text-right font-normal whitespace-nowrap">Pages</th>
            <th className="px-3 py-2.5 text-right font-normal whitespace-nowrap">Chunks</th>
            <th className="px-3 py-2.5 text-right font-normal whitespace-nowrap">Size</th>
            <th className="px-3 py-2.5 font-normal whitespace-nowrap">Added</th>
            <th className="w-[132px] px-3 py-2.5">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((d) => {
            const col = d.collection_id ? byId.get(d.collection_id) : null;
            const busy = d.status === "pending" || d.status === "processing";
            return (
              <tr key={d.id} className="group border-b hairline last:border-0 hover:bg-ink-900/60">
                <td className="max-w-0 px-4 py-2.5">
                  <Link to={`/app/library/${d.id}`} className="block truncate text-paper hover:text-ember" title={d.filename}>
                    {d.title || d.filename}
                  </Link>
                  <div className="mt-0.5 flex items-center gap-2 text-[11.5px] text-paper-faint">
                    <span className="font-mono uppercase">{d.file_type}</span>
                    {d.title && <span className="truncate">{d.filename}</span>}
                    {col && (
                      <span className="flex shrink-0 items-center gap-1">
                        <span className="size-1.5 rounded-full" style={{ background: collectionColor(col.color) }} />
                        {col.name}
                      </span>
                    )}
                  </div>
                  {rowError?.id === d.id && (
                    <div className="mt-1">
                      <InlineError error={rowError.error} />
                    </div>
                  )}
                </td>
                <td className="px-3 py-2.5">
                  <div className="flex items-center gap-1.5">
                    <DocumentStatusBadge status={d.status} error={d.error_message} />
                    {d.reindex_required && d.status === "indexed" && (
                      <Badge tone="ochre" title="Indexed with a different embedding model than the server now uses; reindex to search it reliably">
                        reindex
                      </Badge>
                    )}
                    {d.flagged_chunk_count > 0 && (
                      <span title={`${pluralize(d.flagged_chunk_count, "passage")} ${d.flagged_chunk_count === 1 ? "contains" : "contain"} instruction-like text and ${d.flagged_chunk_count === 1 ? "is" : "are"} treated as untrusted`} className="text-ochre">
                        <ShieldAlert className="size-3.5" aria-label="Contains flagged passages" />
                      </span>
                    )}
                  </div>
                  {d.status === "failed" && d.error_message && <p className="mt-1 max-w-[220px] truncate text-[11.5px] text-rose" title={d.error_message}>{d.error_message}</p>}
                </td>
                <td className="px-3 py-2.5 text-right font-mono text-[12px] whitespace-nowrap text-paper-dim">{busy ? "—" : formatNumber(d.page_count)}</td>
                <td className="px-3 py-2.5 text-right font-mono text-[12px] whitespace-nowrap text-paper-dim">{busy ? "—" : formatNumber(d.chunk_count)}</td>
                <td className="px-3 py-2.5 text-right font-mono text-[12px] whitespace-nowrap text-paper-dim">{formatBytes(d.size_bytes)}</td>
                <td className="px-3 py-2.5 text-[12px] whitespace-nowrap text-paper-mute">{timeAgo(d.created_at)}</td>
                <td className="px-3 py-2.5">
                  <div className="flex justify-end gap-0.5 opacity-100 transition-opacity lg:opacity-40 lg:group-focus-within:opacity-100 lg:group-hover:opacity-100">
                    <IconButton label="Move to collection" onClick={() => setMoving(d)}>
                      <FolderInput className="size-3.5" />
                    </IconButton>
                    <IconButton label={busy ? "Already processing" : "Re-index"} disabled={busy || (reindex.isPending && reindex.variables === d.id)} onClick={() => reindex.mutate(d.id)}>
                      <RefreshCw className={cx("size-3.5", reindex.isPending && reindex.variables === d.id && "animate-spin")} />
                    </IconButton>
                    <IconButton label="Download original" onClick={() => download.mutate(d)}>
                      <Download className="size-3.5" />
                    </IconButton>
                    <IconButton label="Delete" className="hover:!text-rose" onClick={() => setDeleting(d)}>
                      <Trash2 className="size-3.5" />
                    </IconButton>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {moving && <MoveModal document={moving} collections={collections} onClose={() => setMoving(null)} onDone={refresh} />}
      <DeleteDocument document={deleting} onClose={() => setDeleting(null)} onDone={refresh} />
    </div>
  );
}

function Pager({ page, total, onPage, fetching }: { page: number; total: number; onPage: (p: number) => void; fetching: boolean }) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  return (
    <div className="mt-3 flex items-center justify-between text-[12px] text-paper-mute">
      <span>
        {formatNumber(total)} document{total === 1 ? "" : "s"}
        {fetching && <span className="ml-2 text-paper-faint">refreshing…</span>}
      </span>
      {pages > 1 && (
        <div className="flex items-center gap-2">
          <Button size="sm" variant="ghost" disabled={page === 0} onClick={() => onPage(page - 1)}>
            Previous
          </Button>
          <span className="font-mono text-[11px]">
            {page + 1} / {pages}
          </span>
          <Button size="sm" variant="ghost" disabled={page + 1 >= pages} onClick={() => onPage(page + 1)}>
            Next
          </Button>
        </div>
      )}
    </div>
  );
}

// ── modals ────────────────────────────────────────────────────────────────────────
function MoveModal({ document: d, collections, onClose, onDone }: { document: DocumentItem; collections: Collection[]; onClose: () => void; onDone: () => void }) {
  const [target, setTarget] = useState(d.collection_id ?? "");
  const move = useMutation({
    mutationFn: () => api.documents.move(d.id, target || null),
    onSuccess: () => {
      onDone();
      onClose();
    },
  });
  return (
    <Modal
      open
      onClose={onClose}
      title="Move document"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={move.isPending} disabled={target === (d.collection_id ?? "")} onClick={() => move.mutate()}>
            Move
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="truncate text-[13px] text-paper-dim">{d.title || d.filename}</p>
        <Field label="Collection" htmlFor="move-target">
          <Select id="move-target" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">Unfiled</option>
            {collections.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </Field>
        <InlineError error={move.error} />
      </div>
    </Modal>
  );
}

function DeleteDocument({ document: d, onClose, onDone }: { document: DocumentItem | null; onClose: () => void; onDone: () => void }) {
  const remove = useMutation({
    mutationFn: (id: string) => api.documents.remove(id),
    onSuccess: () => {
      onDone();
      onClose();
    },
  });
  return (
    <ConfirmModal
      open={Boolean(d)}
      onClose={() => {
        remove.reset();
        onClose();
      }}
      onConfirm={() => d && remove.mutate(d.id)}
      loading={remove.isPending}
      error={remove.error}
      title="Delete document?"
      body={
        <p>
          <span className="text-paper">{d?.title || d?.filename}</span> will be removed with its chunks, vectors and stored file. Past answers keep their quotes, but the citation links will no longer open.
        </p>
      }
    />
  );
}

function DeleteCollection({ collection, onClose, onDeleted }: { collection: Collection | null; onClose: () => void; onDeleted: () => void }) {
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: (id: string) => api.collections.remove(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["collections"] });
      void qc.invalidateQueries({ queryKey: ["documents"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDeleted();
      onClose();
    },
  });
  return (
    <ConfirmModal
      open={Boolean(collection)}
      onClose={() => {
        remove.reset();
        onClose();
      }}
      onConfirm={() => collection && remove.mutate(collection.id)}
      loading={remove.isPending}
      error={remove.error}
      title="Delete collection?"
      confirmLabel="Delete collection"
      body={
        <p>
          <span className="text-paper">{collection?.name}</span> will be deleted. Its {pluralize(collection?.document_count ?? 0, "document")} {(collection?.document_count ?? 0) === 1 ? "is" : "are"} kept and moved to Unfiled.
        </p>
      }
    />
  );
}
