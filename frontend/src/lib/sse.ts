import { ApiError, buildUrl, errorFromResponse, getAuthToken, notifyUnauthorized } from "./api";
import type { AgentStep, RunStatus } from "./types";

export interface SSEMessage {
  event: string;
  data: string;
  id: string | null;
}

/**
 * Incremental parser for the text/event-stream format (WHATWG HTML §9.2).
 * Feed it arbitrary chunks; it returns every complete message. Handles CRLF/CR/LF line endings,
 * multi-line `data:`, comments, `id:` and `retry:`.
 */
export class SSEParser {
  private buffer = "";
  private event = "";
  private data: string[] = [];
  private id: string | null = null;
  lastEventId: string | null = null;
  retry: number | null = null;

  feed(chunk: string): SSEMessage[] {
    this.buffer += chunk;
    const out: SSEMessage[] = [];
    // A trailing "\r" might be the first half of "\r\n": keep it until more data arrives.
    const lines = this.buffer.split(/\r\n|\n|\r(?!$)/);
    this.buffer = lines.pop() ?? "";
    for (const line of lines) {
      if (line === "") {
        if (this.data.length) {
          out.push({ event: this.event || "message", data: this.data.join("\n"), id: this.id });
        }
        this.event = "";
        this.data = [];
        continue;
      }
      if (line.startsWith(":")) continue;
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      let value = colon === -1 ? "" : line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
      if (field === "event") this.event = value;
      else if (field === "data") this.data.push(value);
      else if (field === "id" && !value.includes("\0")) {
        this.id = value;
        this.lastEventId = value;
      } else if (field === "retry" && /^\d+$/.test(value)) this.retry = Number(value);
    }
    return out;
  }
}

export interface RunStreamHandlers {
  onStep: (step: AgentStep) => void;
  onDone: (status: RunStatus) => void;
  onError?: (message: string) => void;
  onConnectionChange?: (state: "connecting" | "open" | "reconnecting" | "closed") => void;
}

/**
 * Follow a research run's agent steps over SSE. Uses fetch (not EventSource) so the bearer token
 * goes in the Authorization header instead of the URL. Reconnects with Last-Event-ID semantics
 * (via `?after=`) so no step is lost or duplicated. Returns a function that stops the stream.
 */
export function followRun(runId: string, handlers: RunStreamHandlers, startAfter = 0): () => void {
  const controller = new AbortController();
  let after = startAfter;
  let failures = 0;

  const run = async () => {
    while (!controller.signal.aborted) {
      handlers.onConnectionChange?.(failures ? "reconnecting" : "connecting");
      const parser = new SSEParser();
      try {
        const token = getAuthToken();
        const res = await fetch(buildUrl(`/research/runs/${runId}/events`, { after }), {
          headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
          signal: controller.signal,
          cache: "no-store",
        });
        if (!res.ok || !res.body) {
          const err = res.ok ? new ApiError(0, "no_stream", "Streaming is not supported here") : await errorFromResponse(res);
          if (err.status === 401) notifyUnauthorized();
          if ([401, 403, 404].includes(err.status)) {
            handlers.onError?.(err.message);
            handlers.onConnectionChange?.("closed");
            return;
          }
          throw err;
        }
        handlers.onConnectionChange?.("open");
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          for (const msg of parser.feed(value)) {
            if (msg.event === "step") {
              const step = JSON.parse(msg.data) as AgentStep;
              after = Math.max(after, step.seq);
              failures = 0;
              handlers.onStep(step);
            } else if (msg.event === "done") {
              handlers.onDone((JSON.parse(msg.data) as { status: RunStatus }).status);
              handlers.onConnectionChange?.("closed");
              return;
            } else if (msg.event === "error") {
              handlers.onError?.((JSON.parse(msg.data) as { message?: string }).message ?? "Stream error");
              handlers.onConnectionChange?.("closed");
              return;
            }
            // "timeout": the server closes the stream; loop around and resume from `after`.
          }
        }
      } catch (e) {
        if (controller.signal.aborted) return;
        failures += 1;
        if (failures > 6) {
          handlers.onError?.(e instanceof Error ? e.message : "Lost connection to the agent stream");
          handlers.onConnectionChange?.("closed");
          return;
        }
      }
      if (controller.signal.aborted) return;
      const delay = Math.min(parser.retry ?? 2000, 2000) * Math.max(1, failures);
      await new Promise((r) => setTimeout(r, delay));
    }
  };
  void run();
  return () => controller.abort();
}
