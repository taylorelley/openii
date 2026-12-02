import { ArrowRight, Square } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button, Card, Empty, ErrorBox, PageHeader, Progress, Spinner, StatusPill } from "../components/ui";
import { api, useApi } from "../lib/api";
import { ago, compact, ENGINE_LABELS, isActive, runName, when } from "../lib/format";
import { useStore } from "../lib/store";
import type { Job } from "../lib/types";

export const jobName = (j: Job) => String(j.request.label ?? j.request.profile ?? j.request.model ?? "run");
export const jobActive = (j: Job) => ["queued", "running", "cancelling"].includes(j.state);

export function useCancel(after: () => void) {
  const [err, setErr] = useState<Error | null>(null);
  const cancel = async (id: string) => {
    if (!window.confirm("Cancel this run? The engine that is running is stopped; finished parts are kept and can be resumed.")) return;
    try {
      await api.post("/api/job/cancel", { id });
      after();
    } catch (e) {
      setErr(e as Error);
    }
  };
  return { cancel, err };
}

export default function Monitor() {
  const { runs, meta } = useStore();
  const jobs = useApi<{ jobs: Job[] }>("/api/jobs", (d) => (d?.jobs.some(jobActive) ? 3000 : 15000));
  const { cancel, err } = useCancel(jobs.reload);
  const nav = useNavigate();
  const live = (runs ?? []).filter((r) => isActive(r.status.state));
  const jobByRun = new Map((jobs.data?.jobs ?? []).filter((j) => j.run_id).map((j) => [j.run_id!, j]));
  const queued = (jobs.data?.jobs ?? []).filter((j) => j.state === "queued");

  if (!runs) return <Spinner />;
  return (
    <>
      <PageHeader title="Monitor" subtitle="Runs in progress, whether started here or with bin/run, and the queue." />
      <ErrorBox error={err ?? jobs.error} />

      <h2 className="serif mb-5 text-[30px] leading-9">In progress</h2>
      {live.length ? (
        <div className="mb-8 grid gap-4 lg:grid-cols-2">
          {live.map((r) => {
            const j = jobByRun.get(r.id);
            const lu = Object.values(r.status.live_usage ?? {});
            const req = lu.reduce((s, u) => s + (u.requests ?? 0), 0);
            const out = lu.reduce((s, u) => s + (u.output_tokens ?? 0), 0);
            return (
              <Card key={r.id}>
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <Link to={`/runs/${r.id}`} className="block truncate text-[15px] font-semibold hover:text-accent">{runName(r)}</Link>
                    <div className="text-xs text-ink-3"><span className="capitalize">{r.tier}</span>, started {ago(r.status.started_utc ?? r.started)}</div>
                  </div>
                  <StatusPill state={r.status.state} />
                </div>
                <div className="mt-4 flex items-center gap-3">
                  <Progress value={r.status.fraction} className="h-2" />
                  <span className="tnum w-10 text-right text-sm font-semibold">{Math.round((r.status.fraction ?? 0) * 100)}%</span>
                </div>
                <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
                  <div><div className="text-ink-3">Now</div><div className="truncate font-medium">{r.status.current?.step?.name ?? ENGINE_LABELS[r.status.current?.engine ?? ""] ?? "starting"}</div></div>
                  <div><div className="text-ink-3">Requests</div><div className="tnum font-medium">{compact(req)}</div></div>
                  <div><div className="text-ink-3">Output tokens</div><div className="tnum font-medium">{compact(out)}</div></div>
                </div>
                <div className="mt-4 flex justify-end gap-2">
                  {j && jobActive(j) && !meta?.read_only && <Button size="sm" variant="danger" icon={<Square size={12} />} onClick={() => cancel(j.id)}>Cancel</Button>}
                  {j && <Link to={`/jobs/${j.id}`}><Button size="sm">Console</Button></Link>}
                  <Link to={`/runs/${r.id}`}><Button size="sm" icon={<ArrowRight size={14} />}>Details</Button></Link>
                </div>
              </Card>
            );
          })}
        </div>
      ) : (
        <div className="mb-8">
          <Empty title="Nothing running" action={meta && !meta.read_only ? <Link to="/launch"><Button variant="primary">Start a run</Button></Link> : undefined}>
            {queued.length ? `${queued.length} queued.` : "Runs started from this UI or from the command line show up here while they run."}
          </Empty>
        </div>
      )}

      {!meta?.read_only && (
        <Card className="mt-4" title="Started from the web UI" subtitle="Queue and history" pad={false}>
          {!jobs.data ? (
            <Spinner />
          ) : !jobs.data.jobs.length ? (
            <div className="px-5 py-10 text-center text-sm text-ink-3">No runs started here yet.</div>
          ) : (
            <div className="overflow-x-auto scroll-thin">
              <table className="w-full text-[13px]">
                <thead className="border-y border-line text-left text-[13px] text-ink-2">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Model</th>
                    <th className="px-3 py-2.5 font-medium">State</th>
                    <th className="px-3 py-2.5 font-medium">Tier</th>
                    <th className="px-3 py-2.5 font-medium">Created</th>
                    <th className="px-3 py-2.5 font-medium">Run</th>
                    <th className="px-4 py-2.5" />
                  </tr>
                </thead>
                <tbody>
                  {jobs.data.jobs.map((j) => (
                    <tr key={j.id} className="cursor-pointer border-b border-line last:border-0 hover:bg-surface-2" onClick={() => nav(`/jobs/${j.id}`)}>
                      <td className="px-4 py-2.5">
                        <div className="font-medium">{jobName(j)}</div>
                        <div className="font-mono text-[11px] text-ink-3">{j.id}</div>
                      </td>
                      <td className="px-3 py-2.5"><StatusPill state={j.state} /></td>
                      <td className="px-3 py-2.5 capitalize text-ink-2">{j.request.tier}{j.request.reasoning ? `, ${String(j.request.reasoning)}` : ""}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-ink-2" title={when(j.created_utc)}>{ago(j.created_utc)}</td>
                      <td className="px-3 py-2.5" onClick={(e) => e.stopPropagation()}>
                        {j.run_id ? <Link className="font-mono text-[11px] text-accent hover:underline" to={`/runs/${j.run_id}`}>{j.run_id.split("/").pop()}</Link> : <span className="text-ink-3">-</span>}
                      </td>
                      <td className="px-4 py-2.5 text-right" onClick={(e) => e.stopPropagation()}>
                        {jobActive(j) && j.state !== "cancelling" && <Button size="sm" variant="danger" onClick={() => cancel(j.id)}>Cancel</Button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </>
  );
}
