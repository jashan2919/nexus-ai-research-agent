import { CircleAlert, LoaderCircle, RotateCcw, X } from "lucide-react";
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { createPortal } from "react-dom";
import { Link, type LinkProps } from "react-router";
import { errorMessage } from "../lib/api";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

// ── buttons ─────────────────────────────────────────────────────────────────────
type Variant = "primary" | "secondary" | "ghost" | "danger" | "outline";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-ember text-ink-950 hover:bg-[#ff7d55] shadow-[0_0_0_1px_rgb(255_107_61/0.5),0_8px_24px_-10px_rgb(255_107_61/0.6)] font-medium",
  secondary: "bg-ink-750 text-paper hover:bg-ink-700 border hairline-strong",
  outline: "border hairline-strong text-paper-dim hover:text-paper hover:bg-ink-800",
  ghost: "text-paper-dim hover:text-paper hover:bg-ink-800",
  danger: "text-rose border border-rose/30 hover:bg-rose/10",
};

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: "sm" | "md" | "lg";
  loading?: boolean;
  icon?: ReactNode;
}

const SIZES = { sm: "h-7 px-2.5 text-[12px] gap-1.5 rounded-md", md: "h-9 px-3.5 text-[13px] gap-2 rounded-lg", lg: "h-11 px-5 text-[14px] gap-2 rounded-xl" };

export function buttonClass(variant: Variant = "secondary", size: "sm" | "md" | "lg" = "md", className?: string): string {
  return cx("inline-flex shrink-0 items-center justify-center whitespace-nowrap transition-all duration-150 disabled:opacity-45", SIZES[size], VARIANTS[variant], className);
}

export function Button({ variant = "secondary", size = "md", loading, icon, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      disabled={disabled || loading}
      className={buttonClass(variant, size, className)}
    >
      {loading ? <LoaderCircle className="size-3.5 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

/** A router link styled as a button (never nest a <button> inside an <a>). */
export function ButtonLink({ variant = "secondary", size = "md", icon, className, children, ...rest }: LinkProps & { variant?: Variant; size?: "sm" | "md" | "lg"; icon?: ReactNode }) {
  return (
    <Link {...rest} className={buttonClass(variant, size, className)}>
      {icon}
      {children}
    </Link>
  );
}

export function IconButton({ label, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      {...rest}
      className={cx("inline-flex size-8 items-center justify-center rounded-md text-paper-mute transition-colors hover:bg-ink-800 hover:text-paper disabled:opacity-40", className)}
    >
      {children}
    </button>
  );
}

// ── form controls ───────────────────────────────────────────────────────────────
const field = "w-full rounded-lg border hairline-strong bg-ink-900 px-3 text-[13.5px] text-paper outline-none transition-colors focus:border-ember/60 focus:bg-ink-850";

export function Input({ className, ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...rest} className={cx(field, "h-9", className)} />;
}

export function Textarea({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...rest} className={cx(field, "py-2.5 leading-relaxed", className)} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select {...rest} className={cx(field, "h-9 cursor-pointer appearance-none bg-[length:10px] bg-[right_0.8rem_center] bg-no-repeat pr-8", className)}
      style={{ backgroundImage: "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 6'%3E%3Cpath d='M1 1l4 4 4-4' stroke='%23847d70' fill='none' stroke-width='1.4'/%3E%3C/svg%3E\")" }}>
      {children}
    </select>
  );
}

export function Field({ label, hint, error, children, htmlFor }: { label: string; hint?: ReactNode; error?: string | null; children: ReactNode; htmlFor?: string }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-[12.5px] font-medium text-paper-dim">
        {label}
      </label>
      {children}
      {error ? <p className="text-[12px] text-rose">{error}</p> : hint ? <p className="text-[12px] text-paper-mute">{hint}</p> : null}
    </div>
  );
}

export function Toggle({ checked, onChange, label, description, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; description?: string; disabled?: boolean }) {
  const id = useId();
  return (
    <div className="flex items-start justify-between gap-6">
      <div>
        <label htmlFor={id} className="text-[13.5px] text-paper">
          {label}
        </label>
        {description && <p className="mt-0.5 text-[12.5px] text-paper-mute">{description}</p>}
      </div>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cx("relative mt-0.5 h-5 w-9 shrink-0 rounded-full border transition-colors disabled:opacity-40", checked ? "border-ember/60 bg-ember/80" : "hairline-strong bg-ink-750")}
      >
        <span className={cx("absolute top-[2px] size-3.5 rounded-full bg-paper shadow transition-all", checked ? "left-[18px]" : "left-[2px]")} />
      </button>
    </div>
  );
}

export function Segmented<T extends string>({ value, onChange, options, size = "md", ariaLabel }: { value: T; onChange: (v: T) => void; options: { value: T; label: string; title?: string }[]; size?: "sm" | "md"; ariaLabel: string }) {
  return (
    <div role="radiogroup" aria-label={ariaLabel} className="inline-flex rounded-lg border hairline-strong bg-ink-900 p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          title={o.title}
          onClick={() => onChange(o.value)}
          className={cx(
            "rounded-md transition-colors",
            size === "sm" ? "px-2 py-1 text-[11.5px]" : "px-3 py-1.5 text-[12.5px]",
            value === o.value ? "bg-ink-700 text-paper shadow-[inset_0_0_0_1px_var(--line-strong)]" : "text-paper-mute hover:text-paper",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ── display ─────────────────────────────────────────────────────────────────────
export type Tone = "neutral" | "ember" | "mint" | "ochre" | "rose" | "sky";
const TONES: Record<Tone, string> = {
  neutral: "text-paper-dim bg-ink-750 border-[var(--line-strong)]",
  ember: "text-ember bg-ember/10 border-ember/25",
  mint: "text-mint bg-mint/10 border-mint/25",
  ochre: "text-ochre bg-ochre/10 border-ochre/25",
  rose: "text-rose bg-rose/10 border-rose/25",
  sky: "text-sky bg-sky/10 border-sky/25",
};

export function Badge({ tone = "neutral", children, className, dot, pulse, title }: { tone?: Tone; children: ReactNode; className?: string; dot?: boolean; pulse?: boolean; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex h-[21px] items-center gap-1.5 rounded-full border px-2 font-mono text-[10.5px] tracking-wide whitespace-nowrap uppercase", TONES[tone], className)}>
      {dot && <span className={cx("size-1.5 rounded-full bg-current", pulse && "animate-pulse")} />}
      {children}
    </span>
  );
}

export function Card({ className, children, ...rest }: { className?: string; children: ReactNode } & HTMLAttributes<HTMLDivElement>) {
  return (
    <div {...rest} className={cx("panel", className)}>
      {children}
    </div>
  );
}

export function SectionTitle({ eyebrow, title, action }: { eyebrow?: string; title: string; action?: ReactNode }) {
  return (
    <div className="mb-3 flex items-end justify-between gap-4">
      <div>
        {eyebrow && <div className="eyebrow mb-1">{eyebrow}</div>}
        <h2 className="text-[15px] font-medium text-paper">{title}</h2>
      </div>
      {action}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cx("skeleton", className)} />;
}

export function SkeletonRows({ rows = 5, className }: { rows?: number; className?: string }) {
  return (
    <div className={cx("space-y-2.5", className)} role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-11" />
      ))}
    </div>
  );
}

export function Spinner({ className, label = "Loading" }: { className?: string; label?: string }) {
  return <LoaderCircle role="status" aria-label={label} className={cx("size-4 animate-spin text-paper-mute", className)} />;
}

export function EmptyState({ icon, title, body, action, className }: { icon?: ReactNode; title: string; body?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cx("flex flex-col items-center justify-center rounded-2xl border border-dashed hairline-strong px-6 py-14 text-center", className)}>
      {icon && <div className="mb-4 grid size-11 place-items-center rounded-xl border hairline-strong bg-ink-850 text-paper-mute">{icon}</div>}
      <h3 className="font-serif text-[21px] text-paper">{title}</h3>
      {body && <p className="mt-1.5 max-w-md text-[13px] text-paper-mute">{body}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry, title = "Could not load this", className }: { error: unknown; onRetry?: () => void; title?: string; className?: string }) {
  return (
    <div role="alert" className={cx("flex items-start gap-3 rounded-xl border border-rose/25 bg-rose/[0.06] p-4", className)}>
      <CircleAlert className="mt-0.5 size-4 shrink-0 text-rose" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-[13.5px] font-medium text-paper">{title}</p>
        <p className="mt-0.5 text-[12.5px] break-words text-paper-dim">{errorMessage(error)}</p>
      </div>
      {onRetry && (
        <Button size="sm" variant="outline" icon={<RotateCcw className="size-3" />} onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function InlineError({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="flex items-center gap-1.5 text-[12.5px] text-rose">
      <CircleAlert className="size-3.5" aria-hidden />
      {errorMessage(error)}
    </p>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="rounded border hairline-strong bg-ink-800 px-1.5 py-px font-mono text-[10.5px] text-paper-mute">{children}</kbd>;
}

export function Meter({ value, tone = "ember", label }: { value: number; tone?: Tone; label: string }) {
  const color = { neutral: "bg-paper-dim", ember: "bg-ember", mint: "bg-mint", ochre: "bg-ochre", rose: "bg-rose", sky: "bg-sky" }[tone];
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={1} aria-valuenow={value} className="h-1 w-full overflow-hidden rounded-full bg-ink-700">
      <div className={cx("h-full rounded-full transition-all duration-500", color)} style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
    </div>
  );
}

// ── modal ───────────────────────────────────────────────────────────────────────
export function Modal({ open, onClose, title, children, footer, width = "max-w-md" }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode; width?: string }) {
  const panel = useRef<HTMLDivElement>(null);
  // Latest onClose without re-running the focus effect (callers often pass inline functions).
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLElement>("input, textarea, select, button:not([data-close])")?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close.current();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      previous?.focus();
    };
  }, [open]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center bg-ink-950/70 p-4 backdrop-blur-sm animate-fade" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={panel} role="dialog" aria-modal="true" aria-label={title} className={cx("panel w-full animate-rise shadow-2xl shadow-black/60", width)}>
        <div className="flex items-center justify-between border-b hairline px-5 py-3.5">
          <h2 className="font-serif text-[19px]">{title}</h2>
          <IconButton label="Close" data-close onClick={onClose}>
            <X className="size-4" />
          </IconButton>
        </div>
        <div className="px-5 py-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t hairline px-5 py-3">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function ConfirmModal({ open, onClose, onConfirm, title, body, confirmLabel = "Delete", loading, error }: { open: boolean; onClose: () => void; onConfirm: () => void; title: string; body: ReactNode; confirmLabel?: string; loading?: boolean; error?: unknown }) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="danger" loading={loading} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-[13.5px] text-paper-dim">
        {body}
        <InlineError error={error} />
      </div>
    </Modal>
  );
}

/** "Load more" under a list fetched in pages; renders nothing once every page is loaded. */
export function LoadMore({ hasMore, loading, onMore, error, shown, className }: { hasMore: boolean; loading: boolean; onMore: () => void; error?: unknown; shown: number; className?: string }) {
  if (!hasMore && !error) return null;
  return (
    <div className={cx("flex flex-col items-center gap-2 pt-4", className)}>
      {error ? <InlineError error={error} /> : null}
      {hasMore && (
        <Button variant="ghost" size="sm" loading={loading} onClick={onMore}>
          Load more <span className="font-mono text-[10.5px] text-paper-faint">({shown} shown)</span>
        </Button>
      )}
    </div>
  );
}
