import { Activity, Clock, Cpu } from "lucide-react";
import { compact, duration, ENGINE_LABELS } from "../lib/format";
import type { RunStatus } from "../lib/types";
import { Badge, Card, Progress, StatusPill } from "./ui";

export function LivePanel({ status, engines }: { status: RunStatus; engines: string[] }) {
  const live = status.live_usage ?? {};
  const tot = Object.values(live).reduce(
    (a, u) => ({ req: a.req + (u.requests ?? 0), err: a.err + (u.errors ?? 0), out: a.out + (u.output_tokens ?? 0), inp: a.inp + (u.input_tokens ?? 0) }),
    { req: 0, err: 0, out: 0, inp: 0 },
  );
  const elapsed = status.started_utc ? (Date.now() - new Date(status.started_utc).getTime()) / 1000 : null;
  return (
    <Card
      title={<span className="flex items-center gap-2"><Activity size={15} className="text-accent" /> Live progress</span>}
      subtitle={status.state === "stale" ? "No heartbeat for a while: the run may have been killed, or its host is unreachable." : "Updates every few seconds."}
      actions={<StatusPill state={status.state} />}
    >
      <div className="mb-4 flex items-center gap-3">
        <Progress value={status.fraction} className="h-2" />
        <span className="tnum w-12 shrink-0 text-right text-sm font-semibold">{Math.round((status.fraction ?? 0) * 100)}%</span>
      </div>
      <div className="grid gap-x-8 gap-y-3 md:grid-cols-2">
        <ul className="space-y-2.5">
          {engines.map((e) => {
            const p = status.progress?.[e];
            const current = status.current?.engine === e;
            return (
              <li key={e}>
                <div className="mb-1 flex items-center justify-between text-[13px]">
                  <span className="flex items-center gap-2">
                    <span className={current ? "font-semibold text-ink" : "text-ink-2"}>{ENGINE_LABELS[e] ?? e}</span>
                    {current && <Badge tone="accent"><span className="pulse-dot h-1.5 w-1.5 rounded-full bg-accent" />now</Badge>}
                    {p?.failed && <Badge tone="bad">failed</Badge>}
                  </span>
                  <span className="tnum text-xs text-ink-3">{p ? `${p.done}/${p.total}` : "-"}</span>
                </div>
                <Progress value={p ? p.done / p.total : 0} tone={p?.failed ? "bad" : p?.finished ? "good" : "accent"} />
              </li>
            );
          })}
        </ul>
        <div className="grid grid-cols-2 gap-3 self-start">
          <Mini icon={<Cpu size={13} />} label="Current step" value={status.current?.step?.name ?? status.current?.engine ?? "starting"} />
          <Mini icon={<Clock size={13} />} label="Elapsed" value={duration(elapsed)} />
          <Mini label="Requests" value={`${compact(tot.req)}${tot.err ? ` (${tot.err} errors)` : ""}`} />
          <Mini label="Tokens in / out" value={`${compact(tot.inp)} / ${compact(tot.out)}`} />
        </div>
      </div>
      {status.heartbeat_age_s !== null && status.heartbeat_age_s !== undefined && (
        <div className="mt-4 text-[11px] text-ink-3">Last heartbeat {Math.round(status.heartbeat_age_s)}s ago{status.current?.step ? `, log updated ${Math.round(status.current.step.updated_s_ago)}s ago` : ""}</div>
      )}
    </Card>
  );
}

function Mini({ icon, label, value }: { icon?: React.ReactNode; label: string; value: React.ReactNode }) {
  return (
    <div className="min-w-0 rounded-lg bg-surface-2 px-3 py-2">
      <div className="flex items-center gap-1 text-[11px] text-ink-3">{icon}{label}</div>
      <div className="mt-0.5 truncate text-[13px] font-semibold text-ink">{value}</div>
    </div>
  );
}
