import clsx from "clsx";
import { AlertTriangle, CheckCircle2, ChevronLeft, CircleDashed, Loader2, PauseCircle, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Job, RunStatus } from "../lib/types";

/* Layout primitives. Panels are flat (hairline border, no shadow); hierarchy
   comes from type weight, spacing and one accent, not from elevation. */

/** Card: surface, 1px border, radius-md, space-6 padding, serif
 * title, a subtitle that says what is measured. */
export function Card({ title, subtitle, actions, children, className, pad = true, swatch }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean; swatch?: string;
}) {
  return (
    <section className={clsx("min-w-0 rounded-xl border border-line bg-surface", className)}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 px-6 pt-6">
          <div className="min-w-0">
            {title && (
              <h2 className="serif flex items-center gap-2.5 text-[26px] leading-8 text-ink">
                {swatch && <span className="h-2.5 w-2.5 shrink-0 rounded-[3px]" style={{ background: swatch }} />}
                {title}
              </h2>
            )}
            {subtitle && <p className="mt-1 text-[13px] leading-5 text-ink-2">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={clsx(pad && "p-6", pad && (title || actions) && "pt-5")}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions, back, meta }: {
  title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; back?: { to: string; label: string }; meta?: ReactNode;
}) {
  return (
    <div className="mb-10">
      {back && (
        <Link to={back.to} className="mb-3 inline-flex items-center gap-0.5 text-[14px] font-medium text-accent hover:text-accent-strong">
          <ChevronLeft size={16} /> {back.label}
        </Link>
      )}
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-5">
        <div className="min-w-0">
          <h1 className="serif flex flex-wrap items-center gap-x-4 gap-y-2 text-[40px] leading-[1] tracking-[-0.015em] text-ink sm:text-[56px]">{title}</h1>
          {subtitle && <p className="mt-4 max-w-[560px] text-[16px] leading-6 text-ink-2 sm:text-[18px] sm:leading-7">{subtitle}</p>}
          {meta && <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-[14px] text-ink-2">{meta}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
      </div>
    </div>
  );
}

export function SectionTitle({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mb-5 mt-20 flex flex-wrap items-end justify-between gap-3">
      <h2 className="serif text-[30px] leading-9 text-ink">{children}</h2>
      {aside && <div className="text-[14px] text-ink-2">{aside}</div>}
    </div>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md"; icon?: ReactNode };
export function Button({ variant = "secondary", size = "md", icon, className, children, ...rest }: BtnProps) {
  return (
    <button
      {...rest}
      className={clsx(
        "inline-flex select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-full font-semibold transition-[background-color,color,transform] active:scale-[0.98] disabled:pointer-events-none disabled:opacity-45",
        size === "sm" ? "h-9 px-4 text-[13px]" : "h-11 px-5 text-[14px]",
        variant === "primary" && "bg-accent text-accent-ink hover:bg-accent-strong",
        variant === "secondary" && "border border-line bg-surface text-ink hover:bg-surface-2",
        variant === "ghost" && "text-ink-2 hover:bg-surface-2 hover:text-ink",
        variant === "danger" && "border border-line bg-surface text-bad hover:bg-bad-soft",
        className,
      )}
    >
      {icon}
      {children}
    </button>
  );
}

/** Segmented control: a surface-raised pill track. "ink": the
 * selected option is an ink pill (primary choices); "soft": a white pill
 * with a border (secondary choices). */
export function Segmented<T extends string>({ value, onChange, options, size = "md", label, tone = "ink" }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: ReactNode; disabled?: boolean }[]; size?: "sm" | "md"; label?: string; tone?: "ink" | "soft";
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex max-w-full gap-1 overflow-x-auto rounded-full bg-surface-2 p-1 scroll-thin">
      {options.map((o) => {
        const on = value === o.value;
        return (
          <button
            key={o.value}
            role="radio"
            aria-checked={on}
            disabled={o.disabled}
            onClick={() => onChange(o.value)}
            className={clsx(
              "shrink-0 whitespace-nowrap rounded-full border transition-colors disabled:opacity-40",
              size === "sm" ? "px-3.5 py-1.5 text-[13px]" : "px-5 py-2.5 text-[14px]",
              on && tone === "ink" && "border-transparent bg-ink font-semibold text-bg",
              on && tone === "soft" && "border-line bg-surface font-semibold text-ink",
              !on && "border-transparent font-medium text-ink-2 hover:text-ink",
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

export function Select({ value, onChange, children, className, label }: { value: string; onChange: (v: string) => void; children: ReactNode; className?: string; label?: string }) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={clsx("h-10 rounded-full border border-line bg-surface pl-4 pr-8 text-[13.5px] font-medium text-ink outline-none focus:border-accent", className)}
    >
      {children}
    </select>
  );
}

export function Field({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="grid gap-1.5">
      <span className="text-[14px] font-medium text-ink">{label}</span>
      {children}
      {hint && <span className="text-xs text-ink-3">{hint}</span>}
    </label>
  );
}

export const inputCls =
  "h-11 w-full rounded-xl border border-line bg-surface-3 px-4 text-[14px] text-ink outline-none placeholder:text-ink-2 focus:border-accent focus:bg-surface";

export function Toggle({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; hint?: ReactNode }) {
  return (
    <label className="flex cursor-pointer items-start gap-3">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={clsx("relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition-colors", checked ? "bg-accent" : "bg-surface-3")}
      >
        <span className={clsx("absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all", checked ? "left-[18px]" : "left-0.5")} />
      </button>
      <span>
        <span className="block text-[13px] font-medium text-ink">{label}</span>
        {hint && <span className="block text-xs text-ink-3">{hint}</span>}
      </span>
    </label>
  );
}

/** One panel of key figures split by hairlines, instead of a row of equal
 * cards. The first item may be emphasised. */
export function StatStrip({ items, className }: { items: { label: ReactNode; value: ReactNode; sub?: ReactNode; strong?: boolean }[]; className?: string }) {
  return (
    <div className={clsx("overflow-hidden rounded-xl border border-line", className)}>
      <div className="grid grid-cols-2 gap-px bg-line sm:flex">
        {items.map((it, i) => (
          <div key={i} className={clsx("min-w-0 bg-surface px-6 py-5 sm:flex-1", items.length % 2 === 1 && i === items.length - 1 && "col-span-2")}>
            <div className="truncate text-[13px] text-ink-2">{it.label}</div>
            <div className={clsx("serif tnum mt-1.5 truncate leading-none text-ink", it.strong ? "text-[40px]" : "text-[32px]")}>{it.value}</div>
            {it.sub && <div className="mt-2 truncate text-[12.5px] text-ink-2">{it.sub}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

export function Badge({ children, tone = "neutral", className }: { children: ReactNode; tone?: "neutral" | "accent" | "good" | "warn" | "bad"; className?: string }) {
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-[6px] px-2 py-0.5 font-sans text-[12px] font-semibold leading-5 tracking-normal",
        tone === "neutral" && "bg-surface-2 text-ink-2",
        tone === "accent" && "bg-accent-soft text-accent-strong",
        tone === "good" && "bg-good-soft text-good",
        tone === "warn" && "bg-warn-soft text-warn",
        tone === "bad" && "bg-bad-soft text-bad",
        className,
      )}
    >
      {children}
    </span>
  );
}

const STATE: Record<string, { label: string; tone: "neutral" | "accent" | "good" | "warn" | "bad"; icon: ReactNode }> = {
  running: { label: "Running", tone: "accent", icon: <span className="pulse-dot h-1.5 w-1.5 rounded-full bg-accent" /> },
  cancelling: { label: "Cancelling", tone: "warn", icon: <Loader2 size={12} className="animate-spin" /> },
  queued: { label: "Queued", tone: "neutral", icon: <CircleDashed size={12} /> },
  stale: { label: "No heartbeat", tone: "warn", icon: <AlertTriangle size={12} /> },
  done: { label: "Complete", tone: "good", icon: <CheckCircle2 size={12} /> },
  done_with_errors: { label: "Completed with errors", tone: "warn", icon: <AlertTriangle size={12} /> },
  failed: { label: "Failed", tone: "bad", icon: <XCircle size={12} /> },
  cancelled: { label: "Cancelled", tone: "neutral", icon: <PauseCircle size={12} /> },
  detached: { label: "Detached", tone: "warn", icon: <AlertTriangle size={12} /> },
  incomplete: { label: "Incomplete", tone: "neutral", icon: <CircleDashed size={12} /> },
  error: { label: "Unreadable", tone: "bad", icon: <XCircle size={12} /> },
};

export function StatusPill({ state }: { state: RunStatus["state"] | Job["state"] }) {
  const s = STATE[state] ?? { label: state, tone: "neutral" as const, icon: null };
  return (
    <Badge tone={s.tone}>
      {s.icon}
      {s.label}
    </Badge>
  );
}

export function Progress({ value, className, tone = "accent" }: { value: number | null | undefined; className?: string; tone?: "accent" | "good" | "bad" }) {
  const v = Math.max(0, Math.min(1, value ?? 0));
  return (
    <div className={clsx("h-1.5 w-full overflow-hidden rounded-full bg-surface-3", className)}>
      <div
        className={clsx("h-full rounded-full transition-[width] duration-500", tone === "accent" && "bg-accent", tone === "good" && "bg-good", tone === "bad" && "bg-bad")}
        style={{ width: `${v * 100}%` }}
      />
    </div>
  );
}

export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-line-strong px-6 py-16 text-center">
      {icon && <div className="mb-3 text-ink-3">{icon}</div>}
      <div className="serif text-[26px] leading-8 text-ink">{title}</div>
      {children && <div className="mt-1 max-w-md text-sm text-ink-2">{children}</div>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

/** Loading placeholder shaped like a page: header, a figure strip, a panel. */
export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div aria-busy="true" aria-label={label}>
      <div className="skeleton mb-4 h-12 w-80 max-w-full" />
      <div className="skeleton mb-10 h-5 w-[480px] max-w-full" />
      <div className="skeleton mb-6 h-20 w-full rounded-xl" />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="skeleton h-80 rounded-xl" />
        <div className="skeleton h-80 rounded-xl" />
      </div>
    </div>
  );
}

export function InlineLoading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-12 text-[13px] text-ink-3">
      <Loader2 size={14} className="animate-spin" /> {label}
    </div>
  );
}

export function ErrorBox({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <div role="alert" className="mb-6 flex items-start gap-2 rounded-xl bg-bad-soft px-4 py-3 text-[14px] text-bad">
      <XCircle size={15} className="mt-0.5 shrink-0" />
      <span>{error.message}</span>
    </div>
  );
}

export function Callout({ tone = "warn", children }: { tone?: "warn" | "accent"; children: ReactNode }) {
  return (
    <div className={clsx("flex items-start gap-2 rounded-xl px-4 py-3 text-[14px] leading-relaxed", tone === "warn" ? "bg-warn-soft text-warn" : "bg-accent-soft text-accent-strong")}>
      <AlertTriangle size={15} className="mt-0.5 shrink-0" />
      <div>{children}</div>
    </div>
  );
}

/** A 95% interval as [lo, hi]. */
export function CI({ ci, nd = 1 }: { ci: [number, number] | null | undefined; nd?: number }) {
  if (!ci) return <span className="text-ink-3">-</span>;
  return (
    <span className="fig text-ink-2">
      [{ci[0].toFixed(nd)}, {ci[1].toFixed(nd)}]
    </span>
  );
}
