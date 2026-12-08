/** Typed view of a report's free-form `meta` (set by the API when the report is created). */
export function reportMeta(meta: Record<string, unknown>): { mode?: string; engine?: string; confidence?: string; support?: number | null } {
  const provider = typeof meta.provider === "string" ? meta.provider : undefined;
  const model = typeof meta.model === "string" ? meta.model : undefined;
  return {
    mode: typeof meta.mode === "string" ? meta.mode : undefined,
    engine: provider === "demo" ? "extractive demo" : model,
    confidence: typeof meta.confidence === "string" ? meta.confidence : undefined,
    support: typeof meta.support_score === "number" ? meta.support_score : null,
  };
}
