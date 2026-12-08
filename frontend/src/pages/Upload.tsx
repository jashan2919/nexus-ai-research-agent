import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, FileText, FileUp, LoaderCircle, Plus, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { PageHeader, useServerSettings } from "../components/AppShell";
import { Button, ButtonLink, Card, IconButton, Select, Skeleton, cx } from "../components/ui";
import { api, errorMessage, uploadDocument } from "../lib/api";
import { formatBytes, percent, pluralize } from "../lib/format";
import type { DocumentItem } from "../lib/types";
import { validateFile, type UploadRules } from "../lib/upload";
import { CollectionModal } from "../components/CollectionModal";

type ItemState = "invalid" | "queued" | "uploading" | "processing" | "indexed" | "failed" | "cancelled";

interface UploadItem {
  key: string;
  file: File;
  state: ItemState;
  progress: number;
  error: string | null;
  document: DocumentItem | null;
}

const CONCURRENCY = 2;
let counter = 0;

export default function UploadPage() {
  const settings = useServerSettings();
  const server = settings.data?.server;
  const [params] = useSearchParams();
  const collections = useQuery({ queryKey: ["collections"], queryFn: api.collections.list });
  const [collectionId, setCollectionId] = useState(params.get("collection") ?? "");
  const [creating, setCreating] = useState(false);
  const [items, setItems] = useState<UploadItem[]>([]);
  const [dragging, setDragging] = useState(false);
  const controllers = useRef(new Map<string, AbortController>());
  const input = useRef<HTMLInputElement>(null);
  const qc = useQueryClient();

  const rules: UploadRules | null = server ? { maxMb: server.max_upload_mb, allowed: server.allowed_file_types } : null;
  const patch = useCallback((key: string, p: Partial<UploadItem>) => setItems((prev) => prev.map((i) => (i.key === key ? { ...i, ...p } : i))), []);

  const addFiles = (files: FileList | File[]) => {
    if (!rules) return;
    const next = Array.from(files).map<UploadItem>((file) => {
      const error = validateFile(file, rules);
      counter += 1;
      return { key: `u${counter}`, file, state: error ? "invalid" : "queued", progress: 0, error, document: null };
    });
    setItems((prev) => [...next, ...prev]);
  };

  // Upload scheduler: keep up to CONCURRENCY uploads in flight.
  useEffect(() => {
    const inFlight = items.filter((i) => i.state === "uploading").length;
    const waiting = items.filter((i) => i.state === "queued").reverse(); // oldest first
    for (const item of waiting.slice(0, Math.max(0, CONCURRENCY - inFlight))) {
      const controller = new AbortController();
      controllers.current.set(item.key, controller);
      patch(item.key, { state: "uploading", progress: 0 });
      uploadDocument(item.file, collectionId || null, (f) => patch(item.key, { progress: f }), controller.signal)
        .then((doc) => {
          patch(item.key, { state: doc.status === "indexed" ? "indexed" : doc.status === "failed" ? "failed" : "processing", progress: 1, document: doc, error: doc.error_message });
          void qc.invalidateQueries({ queryKey: ["documents"] });
          void qc.invalidateQueries({ queryKey: ["dashboard"] });
          void qc.invalidateQueries({ queryKey: ["collections"] });
        })
        .catch((e: unknown) => {
          if (e instanceof DOMException && e.name === "AbortError") patch(item.key, { state: "cancelled", error: null });
          else patch(item.key, { state: "failed", error: errorMessage(e) });
        })
        .finally(() => controllers.current.delete(item.key));
    }
  }, [items, collectionId, patch, qc]);

  // Poll documents that are still being indexed by the backend.
  const processingIds = items.filter((i) => i.state === "processing" && i.document).map((i) => i.document!.id);
  useQuery({
    queryKey: ["upload-status", processingIds],
    enabled: processingIds.length > 0,
    refetchInterval: 2000,
    queryFn: async () => {
      const docs = await Promise.all(processingIds.map((id) => api.documents.get(id).catch(() => null)));
      for (const doc of docs) {
        if (!doc || doc.status === "pending" || doc.status === "processing") continue;
        setItems((prev) => prev.map((i) => (i.document?.id === doc.id ? { ...i, document: doc, state: doc.status === "indexed" ? "indexed" : "failed", error: doc.error_message } : i)));
        void qc.invalidateQueries({ queryKey: ["documents"] });
        void qc.invalidateQueries({ queryKey: ["dashboard"] });
        void qc.invalidateQueries({ queryKey: ["collections"] });
      }
      return docs.length;
    },
  });

  useEffect(() => {
    const map = controllers.current;
    return () => map.forEach((c) => c.abort());
  }, []);

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  };

  const done = items.filter((i) => i.state === "indexed").length;
  const active = items.filter((i) => i.state === "queued" || i.state === "uploading" || i.state === "processing").length;

  return (
    <div className="pb-16">
      <PageHeader eyebrow="Ingestion" title="Upload documents" description="Files are parsed page by page, cleaned, split into section-aware chunks and embedded. Only you can search them." />
      <div className="grid gap-8 px-6 pt-6 lg:grid-cols-[1fr_300px] lg:px-10">
        <div className="min-w-0 space-y-6">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-full max-w-xs space-y-1.5">
              <label htmlFor="upload-collection" className="block text-[12.5px] font-medium text-paper-dim">
                Add to collection
              </label>
              <Select id="upload-collection" value={collectionId} onChange={(e) => setCollectionId(e.target.value)}>
                <option value="">Unfiled</option>
                {collections.data?.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </div>
            <Button variant="ghost" icon={<Plus className="size-3.5" />} onClick={() => setCreating(true)}>
              New collection
            </Button>
          </div>

          {!rules ? (
            <Skeleton className="h-56" />
          ) : (
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
              className={cx(
                "relative flex flex-col items-center justify-center overflow-hidden rounded-2xl border border-dashed px-6 py-14 text-center transition-colors",
                dragging ? "border-ember bg-ember/[0.05]" : "hairline-strong bg-ink-900/40",
              )}
            >
              <div aria-hidden className="ledger pointer-events-none absolute inset-0 opacity-40" />
              <div className="relative">
                <div className="mx-auto grid size-12 place-items-center rounded-xl border hairline-strong bg-ink-850 text-paper-dim">
                  <FileUp className="size-5" />
                </div>
                <p className="mt-4 font-serif text-[22px] text-paper">{dragging ? "Drop to upload" : "Drag files here"}</p>
                <p className="mt-1 text-[13px] text-paper-mute">
                  or{" "}
                  <button type="button" onClick={() => input.current?.click()} className="text-ember underline-offset-4 hover:underline">
                    browse your computer
                  </button>
                </p>
                <p className="mt-4 font-mono text-[11px] text-paper-faint">
                  {rules.allowed.map((a) => `.${a}`).join("  ")} · up to {rules.maxMb} MB each
                </p>
              </div>
              <input
                ref={input}
                type="file"
                multiple
                accept={rules.allowed.map((a) => `.${a}`).join(",")}
                className="sr-only"
                aria-label="Choose files to upload"
                onChange={(e) => {
                  if (e.target.files) addFiles(e.target.files);
                  e.target.value = "";
                }}
              />
            </div>
          )}

          {items.length > 0 && (
            <section aria-label="Uploads">
              <div className="mb-2 flex items-center justify-between">
                <p className="text-[12.5px] text-paper-mute">
                  {done} of {items.filter((i) => i.state !== "invalid" && i.state !== "cancelled").length} indexed{active ? ` · ${active} in progress` : ""}
                </p>
                {!active && (
                  <button type="button" onClick={() => setItems([])} className="text-[12px] text-paper-mute hover:text-paper">
                    Clear list
                  </button>
                )}
              </div>
              <ul className="space-y-2">
                {items.map((item) => (
                  <UploadRow
                    key={item.key}
                    item={item}
                    onCancel={() => controllers.current.get(item.key)?.abort()}
                    onRemove={() => setItems((prev) => prev.filter((i) => i.key !== item.key))}
                    onRetry={() => patch(item.key, { state: "queued", error: null, progress: 0 })}
                  />
                ))}
              </ul>
              {done > 0 && !active && (
                <div className="mt-4 flex flex-wrap gap-2">
                  <ButtonLink to="/app/research" variant="primary">
                    Ask a question
                  </ButtonLink>
                  <ButtonLink to="/app/library" variant="outline">
                    Open library
                  </ButtonLink>
                </div>
              )}
            </section>
          )}
        </div>

        <aside className="space-y-4">
          <Card className="p-5">
            <h2 className="text-[14px] font-medium text-paper">What happens next</h2>
            <ol className="mt-3 space-y-3 text-[12.5px] text-paper-mute">
              {[
                ["Validate", "Type, size and file signature are checked on the server."],
                ["Parse", "Text is extracted per page and cleaned of headers, footers and artifacts."],
                ["Chunk", "Split into section-aware passages with overlap, keeping page numbers."],
                ["Screen", "Instruction-like passages are flagged as untrusted."],
                ["Embed", "Passages are embedded into your private vector space."],
              ].map(([t, b], i) => (
                <li key={t} className="grid grid-cols-[20px_1fr] gap-2">
                  <span className="font-mono text-[11px] text-ember">{i + 1}</span>
                  <span>
                    <span className="text-paper-dim">{t}.</span> {b}
                  </span>
                </li>
              ))}
            </ol>
          </Card>
          {server && (
            <p className="px-1 font-mono text-[11px] leading-relaxed text-paper-faint">
              Embeddings: {server.embedding_model}
              <br />
              Ingestion runs on: {server.task_backend}
              <br />
              Chunking: per your <Link to="/app/settings" className="underline underline-offset-2 hover:text-paper-dim">settings</Link>
            </p>
          )}
        </aside>
      </div>
      {creating && <CollectionModal collection={null} onClose={() => setCreating(false)} onSaved={(c) => setCollectionId(c.id)} />}
    </div>
  );
}

function UploadRow({ item, onCancel, onRemove, onRetry }: { item: UploadItem; onCancel: () => void; onRemove: () => void; onRetry: () => void }) {
  const icon = {
    invalid: <CircleAlert className="size-4 text-rose" aria-hidden />,
    queued: <FileText className="size-4 text-paper-faint" aria-hidden />,
    uploading: <LoaderCircle className="size-4 animate-spin text-sky" aria-hidden />,
    processing: <LoaderCircle className="size-4 animate-spin text-ochre" aria-hidden />,
    indexed: <CircleCheck className="size-4 text-mint" aria-hidden />,
    failed: <CircleAlert className="size-4 text-rose" aria-hidden />,
    cancelled: <X className="size-4 text-paper-faint" aria-hidden />,
  }[item.state];
  const label = {
    invalid: "Not uploaded",
    queued: "Waiting",
    uploading: `Uploading ${percent(item.progress)}`,
    processing: item.document?.status === "processing" ? "Indexing" : "Queued for indexing",
    indexed: `Indexed · ${pluralize(item.document?.chunk_count ?? 0, "chunk")}`,
    failed: "Failed",
    cancelled: "Cancelled",
  }[item.state];
  const retryable = item.state === "failed" && !item.document;

  return (
    <li className="rounded-xl border hairline bg-ink-900/50 px-4 py-3">
      <div className="flex items-center gap-3">
        {icon}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {item.document && item.state !== "failed" ? (
              <Link to={`/app/library/${item.document.id}`} className="truncate text-[13px] text-paper hover:text-ember">
                {item.file.name}
              </Link>
            ) : (
              <span className="truncate text-[13px] text-paper-dim">{item.file.name}</span>
            )}
            <span className="shrink-0 font-mono text-[10.5px] text-paper-faint">{formatBytes(item.file.size)}</span>
          </div>
          <p className={cx("mt-0.5 text-[12px]", item.error ? "text-rose" : "text-paper-mute")} role={item.error ? "alert" : undefined}>
            {item.error ?? label}
          </p>
        </div>
        {item.state === "uploading" ? (
          <Button size="sm" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        ) : retryable ? (
          <Button size="sm" variant="ghost" onClick={onRetry}>
            Retry
          </Button>
        ) : null}
        {item.state !== "uploading" && item.state !== "processing" && (
          <IconButton label="Remove from list" onClick={onRemove}>
            <X className="size-3.5" />
          </IconButton>
        )}
      </div>
      {(item.state === "uploading" || item.state === "processing") && (
        <div className="mt-2.5 h-1 overflow-hidden rounded-full bg-ink-700">
          <div
            className={cx("h-full rounded-full transition-all duration-300", item.state === "uploading" ? "bg-sky" : "animate-pulse bg-ochre/70")}
            style={{ width: item.state === "uploading" ? `${Math.max(2, item.progress * 100)}%` : "100%" }}
          />
        </div>
      )}
    </li>
  );
}
