import { ArrowRight, Check, Fingerprint, GitBranch, Layers, Quote, ShieldCheck, Workflow } from "lucide-react";
import { Link } from "react-router";
import { Logo } from "../components/Logo";
import { useAuth } from "../lib/auth";
import { API_ORIGIN } from "../lib/api";

const STEPS = [
  { n: "01", title: "Ingest", body: "PDF, DOCX and TXT are parsed page by page, cleaned, split into section-aware chunks and embedded into Qdrant." },
  { n: "02", title: "Plan", body: "The agent restates the question, decomposes it into sub-questions and picks a search tool for each." },
  { n: "03", title: "Retrieve", body: "Vector and BM25 search are fused, reranked and compressed. Thin evidence triggers a follow-up search." },
  { n: "04", title: "Verify", body: "Each claim is checked against the passage it cites; unsupported or uncited claims lower confidence." },
  { n: "05", title: "Cite", body: "References are renumbered and mapped to real chunks — document, page range and the verbatim quote." },
];

const FEATURES = [
  { icon: Quote, title: "Citations that cannot be invented", body: "A citation is only kept if it maps to a passage the agent actually retrieved. Anything else is stripped and the answer's confidence is lowered." },
  { icon: Layers, title: "Hybrid retrieval", body: "Semantic vectors and BM25 keyword search fused with Reciprocal Rank Fusion, then reranked and compressed to a token budget." },
  { icon: Workflow, title: "A bounded agent", body: "A code-owned state machine drives seven typed tools with validation, retries and cancellation — the model never runs open-ended loops." },
  { icon: GitBranch, title: "A live trace of every step", body: "Planning, tool calls, evidence checks and verification stream to the browser over Server-Sent Events as they happen." },
  { icon: ShieldCheck, title: "Hardened against prompt injection", body: "Document text is fenced as untrusted data; instruction-like passages are detected, flagged and neutralised before any model sees them." },
  { icon: Fingerprint, title: "Private by design", body: "Every query is scoped to its owner in both the database and the vector store. Provider API keys never leave the server." },
];

export function Landing() {
  const { user } = useAuth();
  return (
    <div className="min-h-full overflow-x-hidden">
      <nav className="mx-auto flex h-16 max-w-[1180px] items-center justify-between px-6">
        <Logo />
        <div className="flex items-center gap-1 text-[13px]">
          <a href="#how" className="hidden rounded-md px-3 py-1.5 text-paper-mute hover:text-paper sm:block">How it works</a>
          <a href={`${API_ORIGIN}/docs`} className="hidden rounded-md px-3 py-1.5 text-paper-mute hover:text-paper sm:block">API</a>
          {user ? (
            <Link to="/app" className="ml-2 rounded-lg bg-ember px-3.5 py-1.5 font-medium text-ink-950 hover:bg-[#ff7d55]">Open workspace</Link>
          ) : (
            <>
              <Link to="/login" className="rounded-md px-3 py-1.5 text-paper-dim hover:text-paper">Sign in</Link>
              <Link to="/register" className="ml-1 rounded-lg bg-ember px-3.5 py-1.5 font-medium text-ink-950 hover:bg-[#ff7d55]">Get started</Link>
            </>
          )}
        </div>
      </nav>

      {/* ── hero ─────────────────────────────────────────────────────────────── */}
      <section className="relative mx-auto grid max-w-[1180px] gap-14 px-6 pt-16 pb-24 lg:grid-cols-[1.15fr_0.85fr] lg:pt-24">
        <div aria-hidden className="ledger pointer-events-none absolute inset-x-0 -top-16 bottom-0 -z-10 opacity-60 mask-fade-b" />
        <div>
          <p className="eyebrow animate-rise">Autonomous research agent · private documents</p>
          <h1 className="mt-6 font-serif text-[54px] leading-[1.02] font-light tracking-[-0.025em] text-paper animate-rise sm:text-[76px]" style={{ animationDelay: "60ms" }}>
            Research that
            <br />
            <em className="font-normal">shows its work</em>
            <span className="cite ml-2 !h-[26px] !min-w-[26px] !translate-y-[-28px] !text-[14px] sm:!translate-y-[-38px]">1</span>
          </h1>
          <p className="mt-7 max-w-[34rem] text-[16px] leading-relaxed text-paper-dim animate-rise" style={{ animationDelay: "120ms" }}>
            NEXUS reads your PDFs, Word files and notes, plans how to answer a question, searches and cross-checks the sources, and replies with citations
            to the exact page — while you watch every step it takes.
          </p>
          <div className="mt-9 flex flex-wrap items-center gap-3 animate-rise" style={{ animationDelay: "180ms" }}>
            <Link to={user ? "/app/research" : "/register"} className="group inline-flex h-11 items-center gap-2 rounded-xl bg-ember px-5 text-[14px] font-medium text-ink-950 shadow-[0_10px_30px_-12px_rgb(255_107_61/0.8)] hover:bg-[#ff7d55]">
              Start researching
              <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" />
            </Link>
            {!user && (
              <Link to="/login" className="inline-flex h-11 items-center rounded-xl border hairline-strong px-5 text-[14px] text-paper-dim hover:bg-ink-850 hover:text-paper">
                Sign in
              </Link>
            )}
          </div>
          <p className="mt-12 max-w-md border-t hairline pt-4 font-mono text-[11.5px] leading-relaxed text-paper-mute animate-fade" style={{ animationDelay: "400ms" }}>
            <span className="cite mr-2">1</span>
            Every claim links to the passage it came from — document, page and verbatim quote. Runs with no API keys in an extractive demo mode; plug in Claude or OpenAI for synthesized answers.
          </p>
        </div>
        <Specimen />
      </section>

      {/* ── pipeline ─────────────────────────────────────────────────────────── */}
      <section id="how" className="border-y hairline bg-ink-900/50">
        <div className="mx-auto max-w-[1180px] px-6 py-20">
          <p className="eyebrow">How it works</p>
          <h2 className="mt-3 max-w-xl font-serif text-[38px] leading-tight font-light">From a pile of files to an answer you can audit.</h2>
          <ol className="mt-12 grid gap-px overflow-hidden rounded-2xl border hairline bg-[var(--line)] sm:grid-cols-2 lg:grid-cols-5">
            {STEPS.map((s) => (
              <li key={s.n} className="bg-ink-900 p-5">
                <span className="font-mono text-[11px] text-ember">{s.n}</span>
                <h3 className="mt-6 font-serif text-[22px]">{s.title}</h3>
                <p className="mt-2 text-[13px] leading-relaxed text-paper-mute">{s.body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* ── features ─────────────────────────────────────────────────────────── */}
      <section className="mx-auto max-w-[1180px] px-6 py-24">
        <div className="grid gap-12 lg:grid-cols-[0.8fr_1.2fr]">
          <div className="lg:sticky lg:top-10 lg:self-start">
            <p className="eyebrow">Engineered for trust</p>
            <h2 className="mt-3 font-serif text-[38px] leading-tight font-light">An agent you can check, not just believe.</h2>
            <p className="mt-4 text-[14px] leading-relaxed text-paper-mute">
              Retrieval quality and citation integrity are measured by a reproducible evaluation harness that ships with the project. On its bundled 45-question synthetic benchmark,
              every one of 135 agent runs produced only valid, page-accurate citations.
            </p>
            <ul className="mt-6 space-y-2 text-[13px] text-paper-dim">
              {["Hybrid + rerank: recall@5 of 1.000 with bge-small embeddings", "Citation validity 1.000 across all evaluated runs", "Small synthetic corpus — see evaluation/README for caveats"].map((t) => (
                <li key={t} className="flex gap-2">
                  <Check className="mt-0.5 size-3.5 shrink-0 text-mint" aria-hidden />
                  {t}
                </li>
              ))}
            </ul>
          </div>
          <div className="grid gap-px overflow-hidden rounded-2xl border hairline bg-[var(--line)] sm:grid-cols-2">
            {FEATURES.map(({ icon: Icon, title, body }) => (
              <div key={title} className="bg-ink-950 p-6 transition-colors hover:bg-ink-900">
                <Icon className="size-[18px] text-ember" aria-hidden />
                <h3 className="mt-5 text-[15px] font-medium text-paper">{title}</h3>
                <p className="mt-1.5 text-[13px] leading-relaxed text-paper-mute">{body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <footer className="border-t hairline">
        <div className="mx-auto flex max-w-[1180px] flex-wrap items-center justify-between gap-4 px-6 py-8 text-[12px] text-paper-mute">
          <Logo />
          <span className="font-mono">FastAPI · Qdrant · React · MIT License</span>
        </div>
      </footer>
    </div>
  );
}

/** A static, clearly labelled illustration of the answer format (not live data). */
function Specimen() {
  const trace = ["Planning", "Decomposition", "document_search ×2", "Comparison", "Source verification", "Final"];
  return (
    <figure className="relative animate-rise self-start" style={{ animationDelay: "220ms" }}>
      <div aria-hidden className="absolute -inset-10 -z-10 rounded-full bg-[radial-gradient(closest-side,rgb(255_107_61/0.13),transparent)] blur-2xl" />
      <div className="panel overflow-hidden shadow-2xl shadow-black/50">
        <div className="flex items-center justify-between border-b hairline px-4 py-2.5">
          <span className="eyebrow">Specimen</span>
          <span className="font-mono text-[10px] text-paper-faint">illustration of the answer format</span>
        </div>
        <div className="space-y-4 p-5">
          <p className="font-serif text-[17px] text-paper-dim italic">Do the operator report and the audit agree on battery efficiency?</p>
          <p className="font-serif text-[16.5px] leading-[1.6] text-paper">
            No. The operator reports a round-trip efficiency of 86.4 percent<span className="cite">1</span>, while the independent audit measured 84.1 percent because the operator
            excluded the battery cooling system's auxiliary load<span className="cite" data-active="true">2</span>.
          </p>
          <div className="rounded-lg border border-ember/40 bg-ember/[0.05] p-3">
            <p className="font-mono text-[10.5px] text-paper-mute">
              <span className="text-ember">[2]</span> audit_2024.txt · p. 2 · chunk 1
            </p>
            <p className="mt-1.5 border-l border-ember/50 pl-2.5 font-serif text-[13.5px] leading-snug text-paper-dim">“The operator's figure excluded auxiliary consumption for the battery cooling system.”</p>
          </div>
          <ol className="relative space-y-1.5 border-t hairline pt-4">
            <span aria-hidden className="absolute top-5 bottom-1 left-[3px] w-px bg-[var(--line-strong)]" />
            {trace.map((t, i) => (
              <li key={t} className="relative flex items-center gap-3 font-mono text-[11px] text-paper-mute">
                <span className={`relative z-10 size-[7px] rounded-full ${i === trace.length - 1 ? "bg-ember" : "bg-mint"}`} />
                {t}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </figure>
  );
}
