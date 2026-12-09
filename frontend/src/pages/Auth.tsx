import { ArrowRight } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { StartDemoButton, formatDuration, useDemoInfo } from "../components/Demo";
import { Logo } from "../components/Logo";
import { Button, Field, InlineError, Input } from "../components/ui";
import { useAuth } from "../lib/auth";

const MIN_PASSWORD = 10;

/** Mirrors the API's rules (backend/app/core/security.py) so users get feedback before submitting. */
export function passwordProblems(password: string): string[] {
  const problems: string[] = [];
  if (password.length < MIN_PASSWORD) problems.push(`at least ${MIN_PASSWORD} characters`);
  if (!/[A-Za-z]/.test(password)) problems.push("a letter");
  if (!/\d/.test(password)) problems.push("a digit");
  return problems;
}

export function safeNext(next: string | null): string {
  // Only allow in-app relative paths (prevents open redirects via ?next=https://evil).
  return next && next.startsWith("/app") && !next.startsWith("//") ? next : "/app";
}

export function AuthPage({ mode }: { mode: "login" | "register" }) {
  const { login, register, notice, clearNotice } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [submitting, setSubmitting] = useState(false);
  const [touched, setTouched] = useState(false);
  const isRegister = mode === "register";
  const problems = isRegister ? passwordProblems(password) : [];

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (isRegister && problems.length) return;
    setSubmitting(true);
    setError(null);
    clearNotice();
    try {
      if (isRegister) await register(email.trim(), password, name.trim());
      else await login(email.trim(), password);
      navigate(safeNext(params.get("next")), { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="grid min-h-full lg:grid-cols-[1fr_1.05fr]">
      <div className="flex flex-col px-6 py-8 sm:px-12">
        <Link to="/" aria-label="NEXUS home">
          <Logo />
        </Link>
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-12">
          <p className="eyebrow">{isRegister ? "Create your workspace" : "Welcome back"}</p>
          <h1 className="mt-3 font-serif text-[38px] leading-tight font-light">{isRegister ? "Start a research workspace" : "Sign in to NEXUS"}</h1>
          {notice && !isRegister && (
            <p role="status" className="mt-5 rounded-lg border border-ochre/30 bg-ochre/[0.07] px-3 py-2 text-[12.5px] text-ochre">
              {notice}
            </p>
          )}
          <form onSubmit={submit} noValidate className="mt-8 space-y-4" aria-label={isRegister ? "Create account" : "Sign in"}>
            {isRegister && (
              <Field label="Name" htmlFor="name">
                <Input id="name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Ada Lovelace" />
              </Field>
            )}
            <Field label="Email" htmlFor="email">
              <Input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
            </Field>
            <Field
              label="Password"
              htmlFor="password"
              error={isRegister && touched && problems.length ? `Password needs ${problems.join(", ")}.` : null}
              hint={isRegister ? `At least ${MIN_PASSWORD} characters, with a letter and a digit.` : undefined}
            >
              <Input
                id="password"
                type="password"
                autoComplete={isRegister ? "new-password" : "current-password"}
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                maxLength={256}
              />
            </Field>
            <InlineError error={error} />
            <Button type="submit" variant="primary" size="lg" className="w-full" loading={submitting} disabled={!email || !password}>
              {isRegister ? "Create account" : "Sign in"}
              {!submitting && <ArrowRight className="size-4" />}
            </Button>
          </form>
          <p className="mt-6 text-[13px] text-paper-mute">
            {isRegister ? "Already have an account? " : "New to NEXUS? "}
            <Link to={isRegister ? "/login" : "/register"} className="text-paper underline decoration-paper-faint underline-offset-4 hover:decoration-ember">
              {isRegister ? "Sign in" : "Create an account"}
            </Link>
          </p>
          <DemoOption />
        </div>
      </div>
      <aside className="relative hidden overflow-hidden border-l hairline bg-ink-900 lg:block">
        <div aria-hidden className="ledger absolute inset-0 opacity-70" />
        <div className="relative flex h-full flex-col justify-end p-14">
          <p className="font-serif text-[42px] leading-[1.1] font-light text-paper">
            Every answer
            <br />
            comes with its <em>receipts</em>
            <span className="cite ml-1 !translate-y-[-18px]">1</span>
          </p>
          <dl className="mt-10 grid max-w-md grid-cols-3 gap-6 border-t hairline pt-6 font-mono text-[11px]">
            {[
              ["Isolation", "per-user, enforced in SQL and Qdrant"],
              ["Passwords", "Argon2id hashed"],
              ["Sessions", "signed JWT, this tab only"],
            ].map(([k, v]) => (
              <div key={k}>
                <dt className="text-paper-faint uppercase">{k}</dt>
                <dd className="mt-1 text-paper-dim">{v}</dd>
              </div>
            ))}
          </dl>
        </div>
      </aside>
    </div>
  );
}

/** The no-sign-up path: a temporary workspace with sample documents. Hidden when the server disables it. */
function DemoOption() {
  const info = useDemoInfo();
  if (!info.data?.enabled) return null;
  return (
    <div className="mt-8 border-t hairline pt-6">
      <p className="text-[13px] text-paper-dim">Just looking?</p>
      <p className="mt-1 text-[12.5px] leading-relaxed text-paper-mute">
        Open a temporary workspace with {info.data.documents.length} sample documents. No sign-up and no API key; it is deleted after {formatDuration(info.data.ttl_minutes)}.
      </p>
      <StartDemoButton className="mt-3" size="md" variant="secondary" label="Explore the demo workspace" />
    </div>
  );
}
