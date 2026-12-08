import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileDown, FileText, Search, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { PageHeader } from "../components/AppShell";
import { Badge, ButtonLink, ConfirmModal, EmptyState, ErrorState, IconButton, InlineError, Input, SkeletonRows } from "../components/ui";
import { api } from "../lib/api";
import { formatDate, percent } from "../lib/format";
import { reportMeta } from "../lib/reports";
import type { ReportSummary } from "../lib/types";

export default function Reports() {
  const reports = useQuery({ queryKey: ["reports"], queryFn: api.reports.list });
  const [filter, setFilter] = useState("");
  const [deleting, setDeleting] = useState<ReportSummary | null>(null);
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: (id: string) => api.reports.remove(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["reports"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      setDeleting(null);
    },
  });
  const exporter = useMutation({ mutationFn: ({ r, format }: { r: ReportSummary; format: "md" | "pdf" }) => api.reports.export(r.id, format, r.title) });

  const visible = useMemo(() => {
    const f = filter.trim().toLowerCase();
    const all = reports.data ?? [];
    return f ? all.filter((r) => r.title.toLowerCase().includes(f) || r.summary.toLowerCase().includes(f)) : all;
  }, [reports.data, filter]);

  return (
    <div className="pb-16">
      <PageHeader eyebrow="Outputs" title="Reports" description="Research runs saved as standalone, cited documents. Export them as Markdown or PDF." />
      <div className="px-6 pt-6 lg:px-10">
        {reports.isError ? (
          <ErrorState error={reports.error} onRetry={() => void reports.refetch()} title="Could not load reports" />
        ) : !reports.data ? (
          <SkeletonRows rows={4} />
        ) : reports.data.length === 0 ? (
          <EmptyState
            icon={<FileText className="size-5" />}
            title="No reports yet"
            body="Open a completed research run and choose “Save as report”. The report keeps the answer, every citation with its quote, and the verification summary."
            action={
              <ButtonLink to="/app/research" variant="primary">
                Start researching
              </ButtonLink>
            }
          />
        ) : (
          <>
            <div className="relative mb-4 max-w-md">
              <Search className="pointer-events-none absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-paper-faint" aria-hidden />
              <Input name="filter" type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter reports…" aria-label="Filter reports" className="pl-8" />
            </div>
            {exporter.error && (
              <div className="mb-3">
                <InlineError error={exporter.error} />
              </div>
            )}
            {visible.length === 0 ? (
              <p className="py-10 text-center text-[13px] text-paper-faint">No reports match “{filter}”.</p>
            ) : (
              <ul className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
                {visible.map((r) => {
                  const m = reportMeta(r.meta);
                  return (
                    <li key={r.id} className="group panel flex flex-col p-5 transition-colors hover:border-[var(--line-strong)]">
                      <div className="flex items-start justify-between gap-3">
                        <Link to={`/app/reports/${r.id}`} className="font-serif text-[19px] leading-snug text-paper hover:text-ember">
                          {r.title}
                        </Link>
                        <div className="-mt-1 -mr-2 flex shrink-0">
                          <IconButton label="Export Markdown" onClick={() => exporter.mutate({ r, format: "md" })}>
                            <FileText className="size-3.5" />
                          </IconButton>
                          <IconButton label="Export PDF" onClick={() => exporter.mutate({ r, format: "pdf" })}>
                            <FileDown className="size-3.5" />
                          </IconButton>
                          <IconButton label="Delete report" className="hover:!text-rose" onClick={() => setDeleting(r)}>
                            <Trash2 className="size-3.5" />
                          </IconButton>
                        </div>
                      </div>
                      <p className="mt-2 line-clamp-3 flex-1 text-[13px] leading-relaxed text-paper-mute">{r.summary || "No summary."}</p>
                      <div className="mt-4 flex flex-wrap items-center gap-2 border-t hairline pt-3">
                        {m.mode && <Badge>{m.mode}</Badge>}
                        {m.confidence && <Badge tone={m.confidence === "high" ? "mint" : m.confidence === "medium" ? "ochre" : "rose"}>{m.confidence}</Badge>}
                        {m.support !== null && m.support !== undefined && <span className="font-mono text-[10.5px] text-paper-faint">support {percent(m.support)}</span>}
                        <span className="ml-auto font-mono text-[10.5px] text-paper-faint">{formatDate(r.created_at)}</span>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </>
        )}
      </div>
      <ConfirmModal
        open={Boolean(deleting)}
        onClose={() => {
          remove.reset();
          setDeleting(null);
        }}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
        loading={remove.isPending}
        error={remove.error}
        title="Delete report?"
        body={
          <p>
            <span className="text-paper">{deleting?.title}</span> will be deleted. The research run it came from is not affected.
          </p>
        }
      />
    </div>
  );
}
