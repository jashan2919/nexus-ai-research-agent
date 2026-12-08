import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, LogOut } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { PageHeader, useServerSettings } from "../components/AppShell";
import { Badge, Button, Card, ErrorState, Field, InlineError, Input, Segmented, Select, Skeleton, Toggle } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDate } from "../lib/format";
import type { SearchMode, ServerCapabilities, UserSettings } from "../lib/types";

const PROVIDER_LABEL: Record<string, string> = { demo: "Extractive demo (no LLM)", anthropic: "Anthropic", openai: "OpenAI" };

/** Mirrors the API's bounds (backend/app/schemas/api.py UserSettingsUpdate and the overlap rule). */
export function settingsProblems(s: Pick<UserSettings, "top_k" | "chunk_size" | "chunk_overlap">): string[] {
  const problems: string[] = [];
  if (!Number.isInteger(s.top_k) || s.top_k < 1 || s.top_k > 25) problems.push("Passages per search must be between 1 and 25.");
  if (!Number.isInteger(s.chunk_size) || s.chunk_size < 128 || s.chunk_size > 1500) problems.push("Chunk size must be between 128 and 1500 tokens.");
  if (!Number.isInteger(s.chunk_overlap) || s.chunk_overlap < 0 || s.chunk_overlap > 400) problems.push("Chunk overlap must be between 0 and 400 tokens.");
  else if (s.chunk_overlap > Math.floor(s.chunk_size / 2)) problems.push("Chunk overlap can be at most half of the chunk size.");
  return problems;
}

export default function SettingsPage() {
  const settings = useServerSettings();
  return (
    <div className="pb-16">
      <PageHeader eyebrow="Settings" title="Preferences" description="How the agent reasons and retrieves for you, and what this server is configured with." />
      <div className="px-6 pt-6 lg:px-10">
        {settings.isError ? (
          <ErrorState error={settings.error} onRetry={() => void settings.refetch()} title="Could not load settings" />
        ) : !settings.data ? (
          <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
            <Skeleton className="h-[520px]" />
            <Skeleton className="h-[420px]" />
          </div>
        ) : (
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
            <PreferencesForm initial={settings.data.user} server={settings.data.server} />
            <div className="space-y-6">
              <ServerCard server={settings.data.server} />
              <AccountCard />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function PreferencesForm({ initial, server }: { initial: UserSettings; server: ServerCapabilities }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<UserSettings>(initial);
  const [saved, setSaved] = useState(false);
  useEffect(() => setForm(initial), [initial]);
  const set = <K extends keyof UserSettings>(key: K, value: UserSettings[K]) => {
    setSaved(false);
    setForm((f) => ({ ...f, [key]: value }));
  };
  const save = useMutation({
    mutationFn: () => {
      const body: Partial<UserSettings> = {};
      for (const key of Object.keys(form) as (keyof UserSettings)[]) {
        if (form[key] !== initial[key]) (body as Record<string, unknown>)[key] = form[key];
      }
      // The API requires the provider whenever the model changes.
      if (body.llm_model && !body.llm_provider) body.llm_provider = form.llm_provider;
      return api.settings.update(body);
    },
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      setSaved(true);
    },
  });
  const dirty = (Object.keys(form) as (keyof UserSettings)[]).some((k) => form[k] !== initial[k]);
  const problems = settingsProblems(form);
  const chunkingChanged = form.chunk_size !== initial.chunk_size || form.chunk_overlap !== initial.chunk_overlap;
  const providers = ["demo", "anthropic", "openai"];
  const models = server.available_models[form.llm_provider] ?? [];

  return (
    <form
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (dirty && !problems.length) save.mutate();
      }}
    >
      <Section title="Reasoning engine" description="Which model plans, synthesizes and verifies answers. Keys live only on the server; providers without one cannot be selected.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Provider" htmlFor="provider">
            <Select
              id="provider"
              value={form.llm_provider}
              onChange={(e) => {
                const p = e.target.value;
                setSaved(false);
                setForm((f) => ({ ...f, llm_provider: p, llm_model: server.available_models[p]?.[0] ?? f.llm_model }));
              }}
            >
              {providers.map((p) => (
                <option key={p} value={p} disabled={!server.available_models[p]}>
                  {PROVIDER_LABEL[p]}
                  {!server.available_models[p] ? " — unavailable (no API key)" : ""}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Model" htmlFor="model" hint={form.llm_provider === "demo" ? "Assembles answers from retrieved sentences without an LLM." : undefined}>
            <Select id="model" value={form.llm_model} onChange={(e) => set("llm_model", e.target.value)} disabled={models.length <= 1}>
              {models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </Section>

      <Section title="Retrieval" description="Defaults for every research run and search.">
        <div className="space-y-5">
          <div className="space-y-1.5">
            <p className="text-[12.5px] font-medium text-paper-dim">Search mode</p>
            <Segmented<SearchMode>
              ariaLabel="Search mode"
              value={form.search_mode}
              onChange={(v) => set("search_mode", v)}
              options={[
                { value: "hybrid", label: "Hybrid", title: "Vector + BM25 fused with reciprocal rank fusion" },
                { value: "semantic", label: "Semantic", title: "Vector similarity only" },
                { value: "keyword", label: "Keyword", title: "BM25 only" },
              ]}
            />
            {!server.embedding_semantic && form.search_mode !== "keyword" && (
              <p className="text-[12px] text-ochre">This server uses a lexical hashing embedder, so "semantic" search matches words rather than meaning.</p>
            )}
          </div>
          <Field label="Passages per search" htmlFor="top_k" hint="1–25. More passages give the agent more evidence but cost more tokens.">
            <Input id="top_k" type="number" min={1} max={25} value={form.top_k} onChange={(e) => set("top_k", Number(e.target.value))} className="max-w-[120px]" />
          </Field>
          <Toggle checked={form.rerank_enabled} onChange={(v) => set("rerank_enabled", v)} label="Rerank results" description={`Re-scores fused candidates with the ${server.reranker} reranker before they reach the agent.`} />
          <Toggle checked={form.compression_enabled} onChange={(v) => set("compression_enabled", v)} label="Contextual compression" description="Keeps only the sentences of each passage that relate to the question, so more evidence fits the context budget." />
        </div>
      </Section>

      <Section title="Chunking" description="How new uploads are split. Existing documents keep their chunking until you re-index them.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Chunk size (tokens)" htmlFor="chunk_size" hint="128–1500">
            {/* No step: the server accepts any integer in range, and a step would make its defaults (350/60) invalid. */}
            <Input id="chunk_size" type="number" min={128} max={1500} value={form.chunk_size} onChange={(e) => set("chunk_size", Number(e.target.value))} />
          </Field>
          <Field label="Overlap (tokens)" htmlFor="chunk_overlap" hint="0–400, at most half the chunk size">
            <Input id="chunk_overlap" type="number" min={0} max={400} value={form.chunk_overlap} onChange={(e) => set("chunk_overlap", Number(e.target.value))} />
          </Field>
        </div>
        {chunkingChanged && !problems.length && <p className="mt-3 text-[12px] text-paper-mute">Applies to documents uploaded or re-indexed after saving.</p>}
      </Section>

      <div className="sticky bottom-0 -mx-1 flex flex-wrap items-center gap-3 border-t hairline bg-ink-950/90 px-1 py-3 backdrop-blur">
        <Button type="submit" variant="primary" disabled={!dirty || problems.length > 0} loading={save.isPending}>
          Save changes
        </Button>
        {dirty && (
          <Button
            variant="ghost"
            onClick={() => {
              setForm(initial);
              save.reset();
            }}
          >
            Discard
          </Button>
        )}
        {saved && !dirty && (
          <span className="flex items-center gap-1.5 text-[12.5px] text-mint" role="status">
            <Check className="size-3.5" aria-hidden /> Saved
          </span>
        )}
        <div className="min-w-0 flex-1 space-y-1">
          {problems.map((p) => (
            <p key={p} className="text-[12px] text-rose">
              {p}
            </p>
          ))}
          <InlineError error={save.error} />
        </div>
      </div>
    </form>
  );
}

function Section({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <Card className="p-6">
      <h2 className="text-[15px] font-medium text-paper">{title}</h2>
      <p className="mt-1 mb-5 text-[12.5px] text-paper-mute">{description}</p>
      {children}
    </Card>
  );
}

function ServerCard({ server }: { server: ServerCapabilities }) {
  const rows: [string, ReactNode][] = [
    [
      "Mode",
      server.demo_mode ? (
        <Badge tone="ochre">Demo — no LLM key</Badge>
      ) : (
        <Badge tone="mint">LLM available</Badge>
      ),
    ],
    ["Providers", Object.entries(server.providers_configured).map(([p, ok]) => `${p} ${ok ? "✓" : "✗"}`).join("  ")],
    ["Embeddings", `${server.embedding_model}${server.embedding_semantic ? "" : " (lexical)"}`],
    ["Reranker", server.reranker],
    ["Vector store", server.vector_store],
    ["Task queue", server.task_backend],
    ["Uploads", `${server.allowed_file_types.map((t) => `.${t}`).join(" ")} · ≤ ${server.max_upload_mb} MB`],
    ["Injection policy", server.injection_policy],
  ];
  return (
    <Card className="p-5">
      <h2 className="text-[14px] font-medium text-paper">Server configuration</h2>
      <p className="mt-0.5 text-[12px] text-paper-mute">Read-only. Set through environment variables on the server; secrets are never sent to the browser.</p>
      <dl className="mt-4 space-y-2">
        {rows.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[110px_1fr] items-center gap-3 text-[12px]">
            <dt className="text-paper-faint">{k}</dt>
            <dd className="min-w-0 font-mono text-[11.5px] break-words text-paper-dim">{v}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function AccountCard() {
  const { user, logout } = useAuth();
  if (!user) return null;
  return (
    <Card className="p-5">
      <h2 className="text-[14px] font-medium text-paper">Account</h2>
      <dl className="mt-4 space-y-2 text-[12.5px]">
        <div className="grid grid-cols-[110px_1fr] gap-3">
          <dt className="text-paper-faint">Name</dt>
          <dd className="text-paper-dim">{user.full_name || "—"}</dd>
        </div>
        <div className="grid grid-cols-[110px_1fr] gap-3">
          <dt className="text-paper-faint">Email</dt>
          <dd className="break-all text-paper-dim">{user.email}</dd>
        </div>
        <div className="grid grid-cols-[110px_1fr] gap-3">
          <dt className="text-paper-faint">Member since</dt>
          <dd className="text-paper-dim">{formatDate(user.created_at)}</dd>
        </div>
      </dl>
      <p className="mt-4 text-[12px] text-paper-faint">Changing your password or deleting the account is not available in this version.</p>
      <Button className="mt-4" variant="outline" icon={<LogOut className="size-3.5" />} onClick={() => logout()}>
        Sign out
      </Button>
    </Card>
  );
}
