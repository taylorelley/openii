import { useNavigate } from "react-router-dom";

export interface MBar { id: string; name: string; value: number; label: string; color: string; title?: string }

/** Run bar chart: hairline grid every 50px, mono value
 * labels above rounded bar tops, names under the baseline. Bars are links to
 * their run. */
export function RunBars({ bars, height = 200 }: { bars: MBar[]; height?: number }) {
  const nav = useNavigate();
  const max = Math.max(...bars.map((b) => b.value), 0) || 1;
  return (
    <div>
      <div
        className="flex items-end gap-2 border-b border-line"
        style={{ height, background: "repeating-linear-gradient(to top, transparent 0, transparent 49px, var(--surface-3) 49px, var(--surface-3) 50px)" }}
      >
        {bars.map((b) => (
          <button
            key={b.id}
            onClick={() => nav(`/runs/${b.id}`)}
            title={b.title ?? `${b.name}: ${b.label}`}
            aria-label={`${b.name}: ${b.label}`}
            className="group flex h-full min-w-0 flex-1 flex-col items-center justify-end"
          >
            <span className="fig mb-1 text-[11px] text-ink">{b.label}</span>
            <span
              className="block w-full rounded-t-[6px] transition-opacity group-hover:opacity-80"
              style={{ height: `${Math.max(1.5, (b.value / max) * 85)}%`, background: b.color }}
            />
          </button>
        ))}
      </div>
      <div className="mt-2 flex gap-2">
        {bars.map((b) => (
          <span key={b.id} className="line-clamp-2 min-w-0 flex-1 text-center text-[10.5px] leading-[13px] text-ink-2 [overflow-wrap:anywhere]" title={b.name}>
            {/* allow line breaks after hyphens and spaces, not mid-word */}
            {b.name.replace(/-/g, "-\u200b")}
          </span>
        ))}
      </div>
    </div>
  );
}
