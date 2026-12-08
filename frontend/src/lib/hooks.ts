import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "./api";
import { followRun } from "./sse";
import { mergeSteps } from "./steps";
import type { Run } from "./types";

export type StreamState = "idle" | "connecting" | "open" | "reconnecting" | "closed" | "error";

const isActive = (run: Run | undefined) => run?.status === "queued" || run?.status === "running";

/**
 * A research run kept live: the run is fetched once, then agent steps stream in over SSE and are
 * merged into the cached run. When the stream reports completion the run is refetched for its
 * answer and citations. A slow poll remains as a safety net if streaming is blocked by a proxy.
 */
export function useLiveRun(runId: string | null | undefined) {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api.research.get(runId as string),
    enabled: Boolean(runId),
    refetchInterval: (q) => (isActive(q.state.data) ? 5000 : false),
  });
  const active = isActive(query.data);
  const [stream, setStream] = useState<StreamState>("idle");
  const [streamError, setStreamError] = useState<string | null>(null);

  useEffect(() => {
    if (!runId || !active) return;
    const cached = qc.getQueryData<Run>(["run", runId]);
    const after = cached?.steps.reduce((m, s) => Math.max(m, s.seq), 0) ?? 0;
    setStreamError(null);
    const stop = followRun(
      runId,
      {
        onStep: (step) =>
          qc.setQueryData<Run>(["run", runId], (old) =>
            old ? { ...old, status: old.status === "queued" ? "running" : old.status, steps: mergeSteps(old.steps, [step]) } : old,
          ),
        onDone: () => {
          void qc.invalidateQueries({ queryKey: ["run", runId] });
          void qc.invalidateQueries({ queryKey: ["conversation"] });
          void qc.invalidateQueries({ queryKey: ["conversations"] });
          void qc.invalidateQueries({ queryKey: ["dashboard"] });
          void qc.invalidateQueries({ queryKey: ["reports"] });
        },
        onError: (message) => {
          setStreamError(message);
          setStream("error");
        },
        onConnectionChange: (state) => setStream(state),
      },
      after,
    );
    return () => {
      stop();
      setStream("idle");
    };
  }, [runId, active, qc]);

  return { ...query, run: query.data, active, stream, streamError };
}

/** Tracks a CSS media query (false where matchMedia is unavailable, e.g. tests). */
export function useMediaQuery(query: string): boolean {
  const get = () => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(query).matches;
  const [matches, setMatches] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mql = window.matchMedia(query);
    const onChange = () => setMatches(mql.matches);
    onChange();
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, [query]);
  return matches;
}
