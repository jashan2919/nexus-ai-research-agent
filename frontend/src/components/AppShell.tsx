import { useQuery } from "@tanstack/react-query";
import { FileStack, FileText, History, LayoutGrid, LogOut, Menu, MessageSquareText, Settings, Upload, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { DemoBanner } from "./Demo";
import { Logo } from "./Logo";
import { cx } from "./ui";

const NAV = [
  { to: "/app", label: "Dashboard", icon: LayoutGrid, end: true },
  { to: "/app/research", label: "Research", icon: MessageSquareText },
  { to: "/app/library", label: "Library", icon: FileStack },
  { to: "/app/upload", label: "Upload", icon: Upload },
  { to: "/app/reports", label: "Reports", icon: FileText },
  { to: "/app/history", label: "History", icon: History },
  { to: "/app/settings", label: "Settings", icon: Settings },
];

export function useServerSettings() {
  return useQuery({ queryKey: ["settings"], queryFn: api.settings.get, staleTime: 60_000 });
}

export function AppShell() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setMobileOpen(false), [location.pathname]);

  return (
    <div className="flex h-full">
      <aside className="hidden w-[232px] shrink-0 border-r hairline bg-ink-900/70 md:flex md:flex-col">
        <Sidebar />
      </aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div className="w-[260px] border-r hairline bg-ink-900 animate-rise">
            <Sidebar onClose={() => setMobileOpen(false)} />
          </div>
          <button type="button" aria-label="Close navigation" className="flex-1 bg-ink-950/70" onClick={() => setMobileOpen(false)} />
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-12 items-center gap-3 border-b hairline px-4 md:hidden">
          <button type="button" aria-label="Open navigation" onClick={() => setMobileOpen(true)} className="text-paper-dim">
            <Menu className="size-5" />
          </button>
          <Logo />
        </div>
        <DemoBanner />
        <main className="min-h-0 flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

function Sidebar({ onClose }: { onClose?: () => void }) {
  const { user, logout } = useAuth();
  const settings = useServerSettings();
  // Keys carry the request parameters: History lists up to 200 sessions under ["conversations", "list", q],
  // so sharing a key with this 6-item list made History show only the six most recent.
  const conversations = useQuery({ queryKey: ["conversations", "recent", 6], queryFn: () => api.conversations.list({ limit: 6 }), staleTime: 15_000 });
  const server = settings.data?.server;
  const prefs = settings.data?.user;

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center justify-between px-4">
        <Link to="/app" aria-label="NEXUS dashboard">
          <Logo />
        </Link>
        {onClose && (
          <button type="button" aria-label="Close navigation" onClick={onClose} className="text-paper-mute">
            <X className="size-4" />
          </button>
        )}
      </div>
      <nav className="space-y-0.5 px-2.5 pt-2" aria-label="Main">
        {NAV.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cx(
                "group relative flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[13px] transition-colors",
                isActive ? "bg-ink-750 text-paper" : "text-paper-mute hover:bg-ink-800 hover:text-paper",
              )
            }
          >
            {({ isActive }) => (
              <>
                {isActive && <span aria-hidden className="absolute top-2 bottom-2 -left-2.5 w-[2px] rounded-full bg-ember" />}
                <Icon className="size-[15px]" aria-hidden />
                {label}
              </>
            )}
          </NavLink>
        ))}
      </nav>

      <div className="mt-6 min-h-0 flex-1 overflow-y-auto px-2.5">
        <div className="eyebrow mb-1.5 px-2.5">Recent sessions</div>
        {conversations.data?.length ? (
          <ul className="space-y-px">
            {conversations.data.map((c) => (
              <li key={c.id}>
                <NavLink
                  to={`/app/research/${c.id}`}
                  className={({ isActive }) => cx("block truncate rounded-md px-2.5 py-1.5 text-[12.5px]", isActive ? "bg-ink-800 text-paper" : "text-paper-mute hover:bg-ink-800 hover:text-paper-dim")}
                  title={c.title}
                >
                  {c.title}
                </NavLink>
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-2.5 text-[12px] text-paper-faint">{conversations.isLoading ? "Loading…" : "No sessions yet."}</p>
        )}
      </div>

      <div className="space-y-2 border-t hairline p-3">
        {server && (
          <Link to="/app/settings" className="block rounded-lg border hairline bg-ink-850 px-2.5 py-2 transition-colors hover:border-[var(--line-strong)]">
            <EngineLine label="Engine">
              {server.demo_mode || prefs?.llm_provider === "demo" ? <span className="text-ochre">Extractive demo</span> : <span className="text-mint">{prefs?.llm_model}</span>}
            </EngineLine>
            <EngineLine label="Embeddings">{server.embedding_model.replace(/^fastembed:|^openai:/, "")}</EngineLine>
          </Link>
        )}
        <div className="flex items-center gap-2 px-1">
          <div className="grid size-7 shrink-0 place-items-center rounded-full bg-ink-700 font-mono text-[11px] text-paper-dim uppercase">{(user?.full_name || user?.email || "?").slice(0, 1)}</div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[12.5px] text-paper">{user?.full_name || "Researcher"}</p>
            <p className="truncate text-[11px] text-paper-mute">{user?.email}</p>
          </div>
          <button
            type="button"
            onClick={() => logout()}
            aria-label={user?.is_demo ? "Leave the demo" : "Sign out"}
            title={user?.is_demo ? "Leave the demo (the demo workspace cannot be reopened)" : "Sign out"}
            className="rounded p-1.5 text-paper-mute hover:bg-ink-800 hover:text-paper">
            <LogOut className="size-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}

function EngineLine({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2 font-mono text-[10.5px]">
      <span className="text-paper-faint uppercase">{label}</span>
      <span className="truncate text-right text-paper-dim">{children}</span>
    </div>
  );
}

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: string; title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b hairline px-6 pt-8 pb-5 lg:px-10">
      <div className="min-w-0">
        {eyebrow && <div className="eyebrow mb-2">{eyebrow}</div>}
        <h1 className="font-serif text-[30px] leading-tight font-normal tracking-[-0.01em] text-paper">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-[13.5px] text-paper-mute">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </header>
  );
}
