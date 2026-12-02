import { ArrowRight, Square } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { LivePanel } from "../components/LivePanel";
import { LogViewer } from "../components/LogViewer";
import { Button, Card, ErrorBox, PageHeader, Spinner, StatusPill } from "../components/ui";
import { q, useApi } from "../lib/api";
import { isActive, when } from "../lib/format";
import { useStore } from "../lib/store";
import type { Job, RunStatus } from "../lib/types";
import { jobActive, jobName, useCancel } from "./Monitor";

export default function JobDetail() {
  const { id = "" } = useParams();
  const { reloadRuns } = useStore();
  const { data: job, error, reload } = useApi<Job>(`/api/job?${q({ id })}`, (d) => (d && jobActive(d) ? 2000 : undefined));
  const status = useApi<RunStatus>(job?.run_id ? `/api/run/status?${q({ id: job.run_id })}` : null, (d) => (d && isActive(d.state) ? 3000 : undefined));
  const { cancel, err } = useCancel(() => { reload(); reloadRuns(); });

  if (error) return <ErrorBox error={error} />;
  if (!job) return <Spinner />;
  const active = jobActive(job);
  return (
    <>
      <PageHeader
        back={{ to: "/monitor", label: "Monitor" }}
        title={<>{jobName(job)}<StatusPill state={job.state} /></>}
        meta={<><span>Created {when(job.created_utc)}</span>{job.finished_utc && <span>Finished {when(job.finished_utc)}</span>}{job.returncode !== null && <span>Exit code {job.returncode}</span>}</>}
        actions={
          <>
            {active && job.state !== "cancelling" && <Button variant="danger" size="sm" icon={<Square size={12} />} onClick={() => cancel(job.id)}>Cancel</Button>}
            {job.run_id && <Link to={`/runs/${job.run_id}`}><Button size="sm" icon={<ArrowRight size={14} />}>Results</Button></Link>}
          </>
        }
      />
      <ErrorBox error={err} />
      {job.note && <div className="mb-4 text-sm text-warn">{job.note}</div>}
      {status.data && job.run_id && (isActive(status.data.state) || active) && (
        <div className="mb-6"><LivePanel status={status.data} engines={Object.keys(status.data.progress ?? {})} /></div>
      )}
      <Card title="Console" subtitle={<code className="break-all font-mono text-[11px]">{job.argv.join(" ")}</code>}>
        <LogViewer url={`/api/job/log?${q({ id: job.id })}`} live={active} height={520} />
      </Card>
    </>
  );
}
