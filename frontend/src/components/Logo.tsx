import { cx } from "./ui";

/** The NEXUS mark: an N drawn as a single path whose terminal is the ember "evidence" dot. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cx("size-7", className)} aria-hidden>
      <rect width="32" height="32" rx="8" className="fill-ink-800" />
      <rect x="0.5" y="0.5" width="31" height="31" rx="7.5" fill="none" stroke="rgb(237 230 214 / 0.12)" />
      <path d="M9.5 22.5v-13l13 13v-13" fill="none" stroke="#ede6d6" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="22.5" cy="9.5" r="2.5" fill="#ff6b3d" />
    </svg>
  );
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-2.5", className)}>
      <LogoMark />
      <span className="font-mono text-[13px] font-medium tracking-[0.28em] text-paper">NEXUS</span>
    </span>
  );
}
