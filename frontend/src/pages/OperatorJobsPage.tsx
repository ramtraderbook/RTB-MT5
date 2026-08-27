import { useEffect, useState } from "react";
import type { ApiResult } from "../api/client";
import {
  listOperatorJobs,
  type OperatorJobListItem,
  type OperatorJobListResponse,
  type OperatorJobState,
} from "../api/workflow";
import { EmptyState } from "../components/EmptyState";
import { ErrorMessage } from "../components/ErrorMessage";

const POLL_INTERVAL_MS = 5_000;
const ACTIVE_STATES = new Set<OperatorJobState>(["queued", "running"]);
const FILTER_STATES: OperatorJobState[] = [
  "queued", "running", "succeeded", "refused", "failed", "lost",
];

type JobListError = Exclude<ApiResult<OperatorJobListResponse>, { kind: "ok" }>;

function label(value: string): string {
  const words = value.toLowerCase().replaceAll("_", " ");
  return words[0].toUpperCase() + words.slice(1);
}

function elapsedSince(recordedAt: string | null, now = Date.now()): string {
  if (recordedAt === null) return "No progress recorded";
  const recorded = Date.parse(recordedAt);
  if (!Number.isFinite(recorded)) return "Unknown";
  const seconds = Math.max(0, Math.floor((now - recorded) / 1_000));
  if (seconds < 60) return `${seconds} s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

function progress(job: OperatorJobListItem): string {
  if (job.completed_units === null && job.total_units === null && job.unit === null) {
    return "Not recorded";
  }
  const units = job.completed_units === null
    ? "?"
    : job.total_units === null
      ? String(job.completed_units)
      : `${job.completed_units} / ${job.total_units}`;
  return job.unit === null ? units : `${units} ${job.unit}`;
}

export function OperatorJobsPage() {
  const [stateFilter, setStateFilter] = useState<OperatorJobState | "">("");
  const [jobs, setJobs] = useState<OperatorJobListItem[] | null>(null);
  const [error, setError] = useState<JobListError | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;

    async function load() {
      const result = await listOperatorJobs(undefined, stateFilter || undefined, controller.signal, 200);
      if (controller.signal.aborted) return;
      if (result.kind !== "ok") {
        setError(result);
        return;
      }
      setError(null);
      setJobs(result.data.items);
      if (result.data.items.some((job) => ACTIVE_STATES.has(job.state))) {
        timer = window.setTimeout(() => void load(), POLL_INTERVAL_MS);
      }
    }

    setJobs(null);
    setError(null);
    void load();
    return () => {
      controller.abort();
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [stateFilter, reload]);

  return (
    <div className="page-stack">
      <header>
        <p className="eyebrow">Operations</p>
        <h2>Operator jobs</h2>
        <p>
          Read-only progress from the job list. Recent progress distinguishes active work from a
          stalled process without reconciling or mutating job state.
        </p>
      </header>

      <div className="monitor-toolbar">
        <label>
          State
          <select
            value={stateFilter}
            onChange={(event) => setStateFilter(event.target.value as OperatorJobState | "")}
          >
            <option value="">All states</option>
            {FILTER_STATES.map((state) => <option key={state} value={state}>{label(state)}</option>)}
          </select>
        </label>
      </div>

      {error && <ErrorMessage result={error} onRetry={() => setReload((value) => value + 1)} />}
      {jobs !== null && jobs.length === 0 && <EmptyState message="No operator jobs recorded." />}
      {jobs !== null && jobs.length > 0 && (
        <div className="job-table-wrap">
          <table className="job-table">
            <caption>Latest operator jobs and their most recent recorded progress</caption>
            <thead>
              <tr>
                <th scope="col">State</th>
                <th scope="col" className="last-progress">Last progress</th>
                <th scope="col">Type</th>
                <th scope="col">Candidate</th>
                <th scope="col">Phase</th>
                <th scope="col">Progress</th>
                <th scope="col">Exit code</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.job_id}>
                  <td><span className="status-badge">{label(job.state)}</span></td>
                  <td className="last-progress">
                    {job.recorded_at_utc === null
                      ? "No progress recorded"
                      : <time dateTime={job.recorded_at_utc}>{elapsedSince(job.recorded_at_utc)}</time>}
                  </td>
                  <td>{label(job.kind)}</td>
                  <td><code>{job.candidate_public_id}</code></td>
                  <td>{job.phase === null ? "Not recorded" : label(job.phase)}</td>
                  <td>{progress(job)}</td>
                  <td>{job.exit_code ?? "N/A"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
