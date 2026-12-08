import type { DocumentStatus, RunStatus } from "../lib/types";
import { Badge, type Tone } from "./ui";

const DOC: Record<DocumentStatus, { tone: Tone; label: string; pulse?: boolean }> = {
  pending: { tone: "sky", label: "Queued", pulse: true },
  processing: { tone: "ochre", label: "Indexing", pulse: true },
  indexed: { tone: "mint", label: "Indexed" },
  failed: { tone: "rose", label: "Failed" },
};

const RUN: Record<RunStatus, { tone: Tone; label: string; pulse?: boolean }> = {
  queued: { tone: "sky", label: "Queued", pulse: true },
  running: { tone: "ember", label: "Running", pulse: true },
  completed: { tone: "mint", label: "Complete" },
  failed: { tone: "rose", label: "Failed" },
  cancelled: { tone: "neutral", label: "Cancelled" },
};

export function DocumentStatusBadge({ status, error }: { status: DocumentStatus; error?: string | null }) {
  const s = DOC[status] ?? { tone: "neutral" as Tone, label: status };
  return (
    <Badge tone={s.tone} dot pulse={s.pulse} title={error ?? undefined}>
      {s.label}
    </Badge>
  );
}

export function RunStatusBadge({ status }: { status: RunStatus }) {
  const s = RUN[status] ?? { tone: "neutral" as Tone, label: status };
  return (
    <Badge tone={s.tone} dot pulse={s.pulse}>
      {s.label}
    </Badge>
  );
}

export function ConfidenceBadge({ confidence }: { confidence: "high" | "medium" | "low" | null }) {
  if (!confidence) return null;
  const tone: Tone = confidence === "high" ? "mint" : confidence === "medium" ? "ochre" : "rose";
  return (
    <Badge tone={tone} title="Agent's confidence after source verification">
      {confidence} confidence
    </Badge>
  );
}

export function isRunActive(status: RunStatus | undefined): boolean {
  return status === "queued" || status === "running";
}
