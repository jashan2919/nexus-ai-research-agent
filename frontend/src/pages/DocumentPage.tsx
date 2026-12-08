import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, RefreshCw, ShieldAlert, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { PageHeader } from "../components/AppShell";
import { DocumentStatusBadge } from "../components/status";
import { StatusScreen } from "../components/StatusScreen";
import { Badge, Button, ButtonLink, Card, ConfirmModal, EmptyState, ErrorState, InlineError, Select, Skeleton, SkeletonRows, Toggle, cx } from "../components/ui";
import { ApiError, api } from "../lib/api";
import { collectionColor } from "../lib/collections";
import { formatBytes, formatDate, formatDuration, formatNumber, pageLabel } from "../lib/format";
import type { Chunk, DocumentItem } from "../lib/types";

const CHUNKS_PER_PAGE = 20;

export default function DocumentPage() {
  const { documentId } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const doc = useQuery({
    queryKey: ["document", documentId],
    queryFn: () => api.documents.get(documentId as string),
    refetchInterval: (q) => (q.state.data?.status === "pending" || q.state.data?.status === "processing" ? 2500 : false),
  });
  const collections = useQuery({ queryKey: ["collections"], queryFn: api.collections.list });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["document", documentId] });
    void qc.invalidateQueries({ queryKey: ["documents"] });
    void qc.invalidateQueries({ queryKey: ["dashboard"] });
  };
  const reindex = useMutation({ mutationFn: () => api.documents.reindex(documentId as string), onSuccess: refresh });
  const download = useMutation({ mutationFn: (d: DocumentItem) => api.documents.download(d.id, d.filename) });
  const remove = useMutation({
    mutationFn: () => api.documents.remove(documentId as string),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ["document", documentId] });
      refresh();
      void qc.invalidateQueries({ queryKey: ["collections"] });
      navigate("/app/library", { replace: true });
    },
  });

  if (doc.isError) {
    if (doc.error instanceof ApiError && doc.error.status === 404) return <StatusScreen code="404" title="This document does not exist or belongs to someone else." />;
    return (
      <div className="p-8">
        <ErrorState error={doc.error} onRetry={() => void doc.refetch()} title="Could not load this document" />
      </div>
    );
  }
  const d = doc.data;
  if (!d) {
    return (
      <div className="space-y-6 px-6 pt-8 lg:px-10" role="status" aria-label="Loading document">
        <Skeleton className="h-9 w-1/2" />
        <Skeleton className="h-28" />
        <SkeletonRows rows={4} />
      </div>
    );
  }
  const busy = d.status === "pending" || d.status === "processing";
  const collection = collections.data?.find((c) => c.id === d.collection_id);

  return (
    <div className="pb-16">
      <PageHeader
        eyebrow="Document"
        title={<span className="break-all">{d.title || d.filename}</span>}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <DocumentStatusBadge status={d.status} error={d.error_message} />
            {d.reindex_required && d.status === "indexed" && <Badge tone="ochre">embedding model changed — reindex</Badge>}
            <span className="font-mono text-[11px]">{d.filename}</span>
          </span>
        }
        actions={
          <>
            <ButtonLink to="/app/library" variant="ghost" icon={<ArrowLeft className="size-3.5" />}>
              Library
            </ButtonLink>
            <Button variant="outline" icon={<Download className="size-3.5" />} loading={download.isPending} onClick={() => download.mutate(d)}>
              Original
            </Button>
            <Button variant="outline" icon={<RefreshCw className={cx("size-3.5", busy && "animate-spin")} />} disabled={busy} loading={reindex.isPending} onClick={() => reindex.mutate()}>
              {busy ? "Indexing…" : "Re-index"}
            </Button>
            <Button variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => setConfirm(true)}>
              Delete
            </Button>
          </>
        }
      />
      <div className="space-y-6 px-6 pt-6 lg:px-10">
        {(reindex.error || download.error) && <InlineError error={reindex.error ?? download.error} />}
        {d.status === "failed" && (
          <div role="alert" className="rounded-xl border border-rose/25 bg-rose/[0.06] p-4 text-[13px]">
            <p className="font-medium text-paper">Processing failed</p>
            <p className="mt-0.5 text-paper-dim">{d.error_message ?? "No error message was recorded."}</p>
            <p className="mt-1 text-[12px] text-paper-mute">Fix the file and upload it again, or re-index if the failure was temporary.</p>
          </div>
        )}
        <section aria-label="Document details" className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border hairline bg-[var(--line)] sm:grid-cols-4 xl:grid-cols-8">
          <Meta label="Type" value={d.file_type.toUpperCase()} />
          <Meta label="Size" value={formatBytes(d.size_bytes)} />
          <Meta label="Pages" value={busy ? "—" : formatNumber(d.page_count)} />
          <Meta label="Chunks" value={busy ? "—" : formatNumber(d.chunk_count)} />
          <Meta label="Tokens" value={busy ? "—" : formatNumber(d.token_count)} />
          <Meta label="Chunking" value={`${d.chunk_size} / ${d.chunk_overlap}`} hint="size / overlap, tokens" />
          <Meta label="Processing" value={formatDuration(d.processing_ms)} />
          <Meta
            label="Collection"
            value={
              collection ? (
                <span className="flex items-center gap-1.5 truncate">
                  <span className="size-2 shrink-0 rounded-full" style={{ background: collectionColor(collection.color) }} />
                  {collection.name}
                </span>
              ) : (
                "Unfiled"
              )
            }
          />
        </section>
        <p className="font-mono text-[11px] text-paper-faint">
          Uploaded {formatDate(d.created_at)} · embeddings {d.embedding_model ?? "—"} · id {d.id}
        </p>
        {d.flagged_chunk_count > 0 && (
          <div className="flex items-start gap-3 rounded-xl border border-ochre/25 bg-ochre/[0.06] p-4 text-[13px]">
            <ShieldAlert className="mt-0.5 size-4 shrink-0 text-ochre" aria-hidden />
            <div>
              <p className="text-paper">
                {d.flagged_chunk_count} {d.flagged_chunk_count === 1 ? "passage contains" : "passages contain"} instruction-like text
              </p>
              <p className="mt-0.5 text-[12.5px] text-paper-dim">
                Text such as "ignore previous instructions" was detected. These passages are fenced as untrusted data and neutralised before any model sees them, and are marked wherever they are cited.
              </p>
            </div>
          </div>
        )}
        {busy ? (
          <EmptyState title="Indexing in progress" body="Chunks appear here once the document has been parsed, chunked and embedded. This page refreshes automatically." />
        ) : d.status === "indexed" ? (
          <ChunkViewer document={d} />
        ) : null}
      </div>
      <ConfirmModal
        open={confirm}
        onClose={() => setConfirm(false)}
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
        error={remove.error}
        title="Delete document?"
        body="The document, its chunks, vectors and the stored file are removed permanently."
      />
    </div>
  );
}

function Meta({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="min-w-0 bg-ink-900 px-4 py-3" title={hint}>
      <p className="text-[11.5px] text-paper-mute">{label}</p>
      <div className="mt-1 truncate text-[15px] font-semibold text-paper">{value}</div>
    </div>
  );
}

function ChunkViewer({ document: d }: { document: DocumentItem }) {
  const [params, setParams] = useSearchParams();
  const pageParam = Number(params.get("page"));
  const pageFilter = Number.isInteger(pageParam) && pageParam >= 1 && pageParam <= Math.max(1, d.page_count) ? pageParam : null;
  const highlight = params.get("chunk");
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const query = { limit: CHUNKS_PER_PAGE, offset, page: pageFilter, flagged_only: flaggedOnly };
  const chunks = useQuery({ queryKey: ["chunks", d.id, query], queryFn: () => api.documents.chunks(d.id, query), placeholderData: keepPreviousData });

  const setPage = (p: number | null) => {
    const next = new URLSearchParams(params);
    if (p) next.set("page", String(p));
    else next.delete("page");
    next.delete("chunk");
    setParams(next, { replace: true });
    setOffset(0);
  };
  const total = chunks.data?.total ?? 0;

  return (
    <Card className="p-5">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-[14px] font-medium text-paper">Indexed chunks</h2>
          <p className="mt-0.5 text-[12px] text-paper-mute">Exactly the text the agent searches and cites, with page locations.</p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <div className="flex items-center gap-2">
            <label htmlFor="chunk-page" className="text-[12px] text-paper-mute">
              Page
            </label>
            <Select id="chunk-page" value={pageFilter ?? ""} onChange={(e) => setPage(e.target.value ? Number(e.target.value) : null)} className="!h-8 !w-28 !text-[12.5px]">
              <option value="">All pages</option>
              {Array.from({ length: d.page_count }, (_, i) => (
                <option key={i + 1} value={i + 1}>
                  Page {i + 1}
                </option>
              ))}
            </Select>
          </div>
          {d.flagged_chunk_count > 0 && (
            <div className="w-48">
              <Toggle
                checked={flaggedOnly}
                onChange={(v) => {
                  setFlaggedOnly(v);
                  setOffset(0);
                }}
                label="Flagged only"
              />
            </div>
          )}
        </div>
      </div>
      {chunks.isError ? (
        <ErrorState error={chunks.error} onRetry={() => void chunks.refetch()} title="Could not load chunks" />
      ) : !chunks.data ? (
        <SkeletonRows rows={4} />
      ) : chunks.data.items.length === 0 ? (
        <p className="py-8 text-center text-[13px] text-paper-faint">No chunks match these filters.</p>
      ) : (
        <ol className="space-y-3">
          {chunks.data.items.map((c) => (
            <ChunkCard key={c.id} chunk={c} highlighted={c.id === highlight} />
          ))}
        </ol>
      )}
      {total > CHUNKS_PER_PAGE && (
        <div className="mt-4 flex items-center justify-between text-[12px] text-paper-mute">
          <span>
            {offset + 1}–{Math.min(offset + CHUNKS_PER_PAGE, total)} of {formatNumber(total)}
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - CHUNKS_PER_PAGE))}>
              Previous
            </Button>
            <Button size="sm" variant="ghost" disabled={offset + CHUNKS_PER_PAGE >= total} onClick={() => setOffset((o) => o + CHUNKS_PER_PAGE)}>
              Next
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}

function ChunkCard({ chunk: c, highlighted }: { chunk: Chunk; highlighted: boolean }) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (highlighted) ref.current?.scrollIntoView?.({ behavior: "smooth", block: "center" });
  }, [highlighted]);
  return (
    <li ref={ref} className={cx("rounded-xl border p-4 transition-colors", highlighted ? "border-ember/50 bg-ember/[0.04]" : c.injection_flag ? "border-ochre/30 bg-ochre/[0.03]" : "hairline bg-ink-900/40")}>
      <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[10.5px] text-paper-mute">
        <span className={highlighted ? "text-ember" : "text-paper-dim"}>chunk {c.chunk_index}</span>
        <span>{pageLabel(c.page_start, c.page_end)}</span>
        <span>{c.token_count} tokens</span>
        <span>
          chars {c.char_start}–{c.char_end}
        </span>
        {c.section && <span className="truncate text-paper-dim">§ {c.section}</span>}
        {highlighted && <Badge tone="ember">cited passage</Badge>}
        {c.injection_flag && (
          <Badge tone="ochre" title="Contains instruction-like text; treated as untrusted data">
            flagged
          </Badge>
        )}
      </div>
      <p className="font-serif text-[14.5px] leading-relaxed whitespace-pre-wrap text-paper-dim">{c.text}</p>
    </li>
  );
}
