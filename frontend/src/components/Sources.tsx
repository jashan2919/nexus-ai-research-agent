import { ExternalLink, ShieldAlert } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { pageLabel } from "../lib/format";
import type { Citation } from "../lib/types";
import { cx, EmptyState } from "./ui";

export function SourceCard({ citation, active, onSelect }: { citation: Citation; active?: boolean; onSelect?: (ref: number) => void }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (active) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [active]);
  return (
    <article
      ref={ref}
      id={`source-${citation.ref}`}
      onClick={() => onSelect?.(citation.ref)}
      className={cx(
        "group relative cursor-pointer rounded-xl border p-3.5 transition-all duration-200",
        active ? "border-ember/50 bg-ember/[0.06] shadow-[0_0_0_3px_rgb(255_107_61/0.08)]" : "hairline bg-ink-900 hover:border-[var(--line-strong)]",
      )}
    >
      <header className="flex items-start gap-2.5">
        <span className="cite mt-[2px]" data-active={active}>
          {citation.ref}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13px] font-medium text-paper" title={citation.document_name}>
            {citation.document_name}
          </p>
          <p className="mt-0.5 font-mono text-[10.5px] text-paper-mute">
            {pageLabel(citation.page_start, citation.page_end)} · chunk {citation.chunk_index}
            {citation.section ? ` · ${citation.section}` : ""}
          </p>
        </div>
        <Link
          to={`/app/library/${citation.document_id}?page=${citation.page_start}&chunk=${citation.chunk_id}`}
          onClick={(e) => e.stopPropagation()}
          className="rounded p-1 text-paper-faint opacity-0 transition-opacity group-hover:opacity-100 hover:text-paper focus-visible:opacity-100"
          aria-label={`Open ${citation.document_name} at ${pageLabel(citation.page_start, citation.page_end)}`}
          title="Open in document"
        >
          <ExternalLink className="size-3.5" />
        </Link>
      </header>
      <blockquote className={cx("mt-2.5 border-l pl-3 font-serif text-[14px] leading-[1.55] text-paper-dim", active ? "border-ember/60" : "hairline-strong", !active && "line-clamp-5")}>
        {citation.quote}
      </blockquote>
      {citation.injection_flag && (
        <p className="mt-2 flex items-center gap-1.5 text-[11.5px] text-ochre">
          <ShieldAlert className="size-3.5 shrink-0" aria-hidden />
          Instruction-like text in this passage was neutralised before the model saw it.
        </p>
      )}
    </article>
  );
}

export function SourceList({ citations, active, onSelect }: { citations: Citation[]; active: number | null; onSelect: (ref: number) => void }) {
  if (!citations.length) {
    return <EmptyState className="py-10" title="No sources yet" body="Citations appear here once the agent has answered. Each one points to a stored chunk and page." />;
  }
  const docs = new Set(citations.map((c) => c.document_id)).size;
  return (
    <div className="space-y-2.5">
      <p className="font-mono text-[10.5px] text-paper-mute">
        {citations.length} citation{citations.length === 1 ? "" : "s"} · {docs} document{docs === 1 ? "" : "s"} · quotes are verbatim from the indexed text
      </p>
      {citations.map((c) => (
        <SourceCard key={c.ref} citation={c} active={active === c.ref} onSelect={onSelect} />
      ))}
    </div>
  );
}
