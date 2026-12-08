import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FileDown, FileText, GitBranch, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { PageHeader } from "../components/AppShell";
import { Markdown } from "../components/Markdown";
import { SourceList } from "../components/Sources";
import { StatusScreen } from "../components/StatusScreen";
import { Badge, Button, ButtonLink, Card, ConfirmModal, ErrorState, InlineError, Skeleton } from "../components/ui";
import { ApiError, api } from "../lib/api";
import { formatDate, percent } from "../lib/format";
import { reportMeta } from "../lib/reports";

export default function ReportPage() {
  const { reportId } = useParams();
  const report = useQuery({ queryKey: ["report", reportId], queryFn: () => api.reports.get(reportId as string) });
  const [activeCitation, setActiveCitation] = useState<number | null>(null);
  const [confirm, setConfirm] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const exporter = useMutation({ mutationFn: (format: "md" | "pdf") => api.reports.export(reportId as string, format, report.data?.title ?? "report") });
  const remove = useMutation({
    mutationFn: () => api.reports.remove(reportId as string),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ["report", reportId] });
      void qc.invalidateQueries({ queryKey: ["reports"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
      navigate("/app/reports", { replace: true });
    },
  });
  const refs = useMemo(() => new Set(report.data?.citations.map((c) => c.ref) ?? []), [report.data]);

  if (report.isError) {
    if (report.error instanceof ApiError && report.error.status === 404) return <StatusScreen code="404" title="This report does not exist or belongs to someone else." />;
    return (
      <div className="p-8">
        <ErrorState error={report.error} onRetry={() => void report.refetch()} title="Could not load this report" />
      </div>
    );
  }
  const r = report.data;
  if (!r) {
    return (
      <div className="mx-auto max-w-3xl space-y-4 px-6 pt-10" role="status" aria-label="Loading report">
        <Skeleton className="h-10 w-3/4" />
        <Skeleton className="h-4" />
        <Skeleton className="h-4 w-5/6" />
        <Skeleton className="h-64" />
      </div>
    );
  }
  const m = reportMeta(r.meta);

  return (
    <div className="pb-16">
      <PageHeader
        eyebrow="Report"
        title={r.title}
        description={
          <span className="flex flex-wrap items-center gap-2">
            {m.mode && <Badge>{m.mode}</Badge>}
            {m.confidence && <Badge tone={m.confidence === "high" ? "mint" : m.confidence === "medium" ? "ochre" : "rose"}>{m.confidence} confidence</Badge>}
            <span className="font-mono text-[11px]">
              {m.engine && `${m.engine} · `}
              {m.support !== null && m.support !== undefined && `support ${percent(m.support)} · `}
              {formatDate(r.created_at)}
            </span>
          </span>
        }
        actions={
          <>
            <ButtonLink to="/app/reports" variant="ghost" icon={<ArrowLeft className="size-3.5" />}>
              Reports
            </ButtonLink>
            {r.run_id && (
              <ButtonLink to={`/app/runs/${r.run_id}`} variant="outline" icon={<GitBranch className="size-3.5" />}>
                Source run
              </ButtonLink>
            )}
            <Button variant="outline" icon={<FileText className="size-3.5" />} loading={exporter.isPending && exporter.variables === "md"} onClick={() => exporter.mutate("md")}>
              Markdown
            </Button>
            <Button variant="primary" icon={<FileDown className="size-3.5" />} loading={exporter.isPending && exporter.variables === "pdf"} onClick={() => exporter.mutate("pdf")}>
              PDF
            </Button>
            <Button variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => setConfirm(true)} aria-label="Delete report" />
          </>
        }
      />
      {exporter.error && (
        <div className="px-6 pt-4 lg:px-10">
          <InlineError error={exporter.error} />
        </div>
      )}
      <div className="grid gap-8 px-6 pt-8 lg:px-10 xl:grid-cols-[minmax(0,1fr)_380px]">
        <article className="mx-auto w-full max-w-[760px] min-w-0">
          <Markdown citations={refs} activeCitation={activeCitation} onCitationClick={setActiveCitation} className="report-body">
            {r.content_markdown}
          </Markdown>
        </article>
        <aside className="min-w-0 xl:sticky xl:top-6 xl:max-h-[calc(100vh-3rem)] xl:self-start xl:overflow-y-auto">
          <Card className="p-5">
            <h2 className="eyebrow mb-3">Sources</h2>
            <SourceList citations={r.citations} active={activeCitation} onSelect={setActiveCitation} />
          </Card>
        </aside>
      </div>
      <ConfirmModal
        open={confirm}
        onClose={() => setConfirm(false)}
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
        error={remove.error}
        title="Delete report?"
        body="The report is deleted permanently. The research run it came from is not affected."
      />
    </div>
  );
}
