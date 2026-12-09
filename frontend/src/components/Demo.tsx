import { useQuery } from "@tanstack/react-query";
import { FlaskConical, Lightbulb } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { ResearchMode, SuggestedQuestion } from "../lib/types";
import { Button, InlineError, cx } from "./ui";

/** Whether this server offers the public demo, and what the demo workspace contains. */
export function useDemoInfo() {
  return useQuery({ queryKey: ["demo-info"], queryFn: api.auth.demoInfo, staleTime: 5 * 60_000, retry: false });
}

export function formatDuration(minutes: number): string {
  const total = Math.max(1, Math.round(minutes)); // round first, so 239.9 minutes is "4 h", not "3 h 60 min"
  if (total < 60) return `${total} min`;
  const hours = Math.floor(total / 60);
  const rest = total % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

/**
 * Starts a real, temporary workspace on the server (sample documents, extractive engine, no API key)
 * and signs into it. Renders nothing when the server has the demo switched off.
 */
export function StartDemoButton({ className, size = "lg", variant = "outline", label = "Try the live demo" }: { className?: string; size?: "md" | "lg"; variant?: "outline" | "secondary" | "primary"; label?: string }) {
  const info = useDemoInfo();
  const { startDemo } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<unknown>(null);
  const [starting, setStarting] = useState(false);
  if (!info.data?.enabled) return null;

  const start = async () => {
    setStarting(true);
    setError(null);
    try {
      await startDemo();
      navigate("/app/research", { replace: true });
    } catch (err) {
      setError(err);
      setStarting(false);
    }
  };

  return (
    <div className={cx("flex flex-col items-start gap-2", className)}>
      <Button variant={variant} size={size} loading={starting} onClick={() => void start()} icon={starting ? undefined : <FlaskConical className="size-4" aria-hidden />}>
        {label}
      </Button>
      <InlineError error={error} />
    </div>
  );
}

/** Shown on every app page while signed into a demo workspace: what it is, and when it is deleted. */
export function DemoBanner() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const now = useNow(30_000);
  if (!user?.is_demo) return null;
  const expires = user.demo_expires_at ? new Date(user.demo_expires_at) : null;
  const minutesLeft = expires ? (expires.getTime() - now) / 60_000 : null;

  return (
    <div role="note" aria-label="Demo workspace" className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-ochre/25 bg-ochre/[0.06] px-4 py-2 text-[12.5px] sm:px-6">
      <FlaskConical className="size-3.5 shrink-0 text-ochre" aria-hidden />
      <p className="min-w-0 flex-1 text-paper-dim">
        <span className="font-medium text-ochre">Demo workspace</span> · sample documents, extractive engine, no API key.{" "}
        {expires && minutesLeft !== null && (
          <span>
            It and anything you upload are deleted at{" "}
            <time dateTime={expires.toISOString()} className="text-paper">
              {expires.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </time>{" "}
            ({minutesLeft > 0 ? `in ${formatDuration(minutesLeft)}` : "expired"}).
          </span>
        )}
      </p>
      <button
        type="button"
        onClick={() => {
          logout();
          navigate("/register");
        }}
        className="shrink-0 rounded-md px-2 py-0.5 text-[12px] text-paper underline decoration-paper-faint underline-offset-4 hover:decoration-ember"
      >
        Create an account to keep your work
      </button>
    </div>
  );
}

/** Sample questions for the demo corpus, each chosen to show one behaviour of the agent. */
export function DemoSuggestions({ onPick }: { onPick: (question: string, mode: ResearchMode) => void }) {
  const { user } = useAuth();
  const info = useDemoInfo();
  const items: SuggestedQuestion[] = info.data?.suggested_questions ?? [];
  if (!user?.is_demo || !items.length) return null;
  return (
    <section className="mt-9" aria-labelledby="demo-suggestions">
      <h2 id="demo-suggestions" className="eyebrow flex items-center gap-1.5">
        <Lightbulb className="size-3 text-ochre" aria-hidden />
        Try a sample question
      </h2>
      <ul className="mt-3 grid gap-2 sm:grid-cols-2">
        {items.map((s) => (
          <li key={s.label}>
            <button
              type="button"
              onClick={() => onPick(s.question, s.mode)}
              className="group h-full w-full rounded-xl border hairline bg-ink-900 px-3.5 py-3 text-left transition-colors hover:border-ember/40 hover:bg-ink-850"
            >
              <span className="font-mono text-[10.5px] text-paper-faint uppercase group-hover:text-ember">{s.label}</span>
              <span className="mt-1 block font-serif text-[15px] leading-snug text-paper-dim group-hover:text-paper">{s.question}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[12px] text-paper-faint">Picking a question puts it in the box below; nothing is sent until you press enter.</p>
    </section>
  );
}

function useNow(intervalMs: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}
