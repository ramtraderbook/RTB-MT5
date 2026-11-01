import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { ApiResult } from "../api/client";
import {
  listOperatorJobs,
  type OperatorJobKind,
  type OperatorJobListItem,
  type OperatorJobListOptions,
  type OperatorJobListResponse,
  type OperatorJobResearchOutcome,
  type OperatorJobState,
} from "../api/workflow";
import { EmptyState } from "../components/EmptyState";
import { ErrorMessage } from "../components/ErrorMessage";
import "../styles/operator-jobs.css";

const POLL_INTERVAL_MS = 5_000;
const ACTIVE_STATES = new Set<OperatorJobState>(["queued", "running"]);
const FILTER_STATES: OperatorJobState[] = ["queued", "running", "succeeded", "refused", "failed", "lost"];
const FILTER_KINDS: OperatorJobKind[] = ["drive", "export", "staged_execution"];
const FILTER_OUTCOMES: OperatorJobResearchOutcome[] = ["oos_passed", "oos_failed", "oos_positive_inconclusive", "insufficient_evidence", "unknown"];

type JobListError = Exclude<ApiResult<OperatorJobListResponse>, { kind: "ok" }>;

function label(value: string): string {
  const words = value.toLowerCase().replaceAll("_", " ").replaceAll("-", " ");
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

function canonicalUtc(value: string): string | undefined {
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::(\d{2}))?$/.exec(value);
  return match ? `${match[1]}T${match[2]}:${match[3] ?? "00"}Z` : undefined;
}

function rate(value: number | null): string {
  return value === null ? "N/A" : `${value}%`;
}

function researchOutcome(job: OperatorJobListItem): string {
  if (job.research_outcome === "oos_passed") return "OOS passed";
  if (job.research_outcome === "oos_failed") return "OOS failed";
  if (job.research_outcome === "oos_positive_inconclusive") return "Positivo no concluyente";
  if (job.research_outcome === "insufficient_evidence") return "Insufficient evidence";
  return "Unknown";
}

function scopeKey(
  state: OperatorJobState | "",
  kind: OperatorJobKind | "",
  research: OperatorJobResearchOutcome | "",
  createdFrom: string,
  createdTo: string,
  reload: number,
): string {
  return JSON.stringify([state, kind, research, createdFrom, createdTo, reload]);
}

function listOptions(
  kind: OperatorJobKind | "",
  research: OperatorJobResearchOutcome | "",
  createdFrom: string,
  createdTo: string,
): OperatorJobListOptions {
  const from = canonicalUtc(createdFrom);
  const to = canonicalUtc(createdTo);
  return {
    ...(kind ? { kind } : {}),
    ...(research ? { research } : {}),
    ...(from ? { created_from_utc: from } : {}),
    ...(to ? { created_to_utc: to } : {}),
  };
}

export function OperatorJobsPage() {
  const [stateFilter, setStateFilter] = useState<OperatorJobState | "">("");
  const [kindFilter, setKindFilter] = useState<OperatorJobKind | "">("");
  const [outcomeFilter, setOutcomeFilter] = useState<OperatorJobResearchOutcome | "">("");
  const [createdFrom, setCreatedFrom] = useState("");
  const [createdTo, setCreatedTo] = useState("");
  const [jobs, setJobs] = useState<OperatorJobListItem[] | null>(null);
  const [summary, setSummary] = useState<OperatorJobListResponse["summary"]>();
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [error, setError] = useState<JobListError | null>(null);
  const [reload, setReload] = useState(0);
  const pollingPausedRef = useRef(false);
  const pollTimerRef = useRef<number | undefined>(undefined);
  const currentScope = scopeKey(stateFilter, kindFilter, outcomeFilter, createdFrom, createdTo, reload);
  const scopeGenerationRef = useRef({ key: currentScope, value: 0 });
  if (scopeGenerationRef.current.key !== currentScope) {
    scopeGenerationRef.current = { key: currentScope, value: scopeGenerationRef.current.value + 1 };
  }
  const currentGeneration = scopeGenerationRef.current.value;
  const loadMoreGenerationRef = useRef<number | null>(null);
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  useEffect(() => {
    pollingPausedRef.current = false;
    loadMoreGenerationRef.current = null;
    setIsLoadingMore(false);
    const requestGeneration = currentGeneration;
    const filters = listOptions(kindFilter, outcomeFilter, createdFrom, createdTo);
    const controller = new AbortController();
    let timer: number | undefined;

    async function loadFirstPage() {
      const result = await listOperatorJobs(undefined, stateFilter || undefined, controller.signal, 200, filters);
      if (
        controller.signal.aborted
        || pollingPausedRef.current
        || scopeGenerationRef.current.value !== requestGeneration
      ) return;
      if (result.kind !== "ok") {
        setError(result);
        return;
      }
      setError(null);
      setJobs(result.data.items);
      setSummary(result.data.summary);
      setNextCursor(result.data.next_cursor);
      if (!pollingPausedRef.current && result.data.items.some((job) => ACTIVE_STATES.has(job.state))) {
        timer = window.setTimeout(() => void loadFirstPage(), POLL_INTERVAL_MS);
        pollTimerRef.current = timer;
      }
    }

    setJobs(null);
    setSummary(undefined);
    setError(null);
    setNextCursor(null);
    void loadFirstPage();
    return () => {
      controller.abort();
      if (timer !== undefined) window.clearTimeout(timer);
      if (pollTimerRef.current !== undefined) window.clearTimeout(pollTimerRef.current);
    };
  }, [stateFilter, kindFilter, outcomeFilter, createdFrom, createdTo, reload, currentGeneration]);

  async function loadMore() {
    if (nextCursor === null || loadMoreGenerationRef.current !== null) return;
    const requestGeneration = scopeGenerationRef.current.value;
    loadMoreGenerationRef.current = requestGeneration;
    setIsLoadingMore(true);
    pollingPausedRef.current = true;
    if (pollTimerRef.current !== undefined) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = undefined;
    }
    const filters = listOptions(kindFilter, outcomeFilter, createdFrom, createdTo);
    const result = await listOperatorJobs(undefined, stateFilter || undefined, undefined, 200, {
      ...filters,
      cursor: nextCursor,
    });
    if (scopeGenerationRef.current.value !== requestGeneration) return;
    if (result.kind !== "ok") {
      setError(result);
    } else {
      setError(null);
      setJobs((current) => [...(current ?? []), ...result.data.items]);
      setNextCursor(result.data.next_cursor);
    }
    if (loadMoreGenerationRef.current === requestGeneration) {
      loadMoreGenerationRef.current = null;
      setIsLoadingMore(false);
    }
  }

  return (
    <div className="page-stack operator-jobs">
      <header className="jobs-heading">
        <p className="eyebrow">Operations</p>
        <h2>Operator jobs</h2>
        <p className="jobs-intro">
          Read-only progress from the job list. Recent progress distinguishes active work from a
          stalled process without reconciling or mutating job state.
        </p>
      </header>

      <div className="monitor-toolbar jobs-toolbar">
        <label>
          State
          <select value={stateFilter} onChange={(event) => setStateFilter(event.target.value as OperatorJobState | "")}>
            <option value="">All states</option>
            {FILTER_STATES.map((state) => <option key={state} value={state}>{label(state)}</option>)}
          </select>
        </label>
        <label>
          Kind
          <select value={kindFilter} onChange={(event) => setKindFilter(event.target.value as OperatorJobKind | "")}>
            <option value="">All kinds</option>
            {FILTER_KINDS.map((kind) => <option key={kind} value={kind}>{label(kind)}</option>)}
          </select>
        </label>
        <label>
          Research outcome
          <select value={outcomeFilter} onChange={(event) => setOutcomeFilter(event.target.value as OperatorJobResearchOutcome | "")}>
            <option value="">All outcomes</option>
            {FILTER_OUTCOMES.map((outcome) => <option key={outcome} value={outcome}>{label(outcome)}</option>)}
          </select>
        </label>
        <label>
          Created from (inclusive, UTC)
          <input type="datetime-local" step="1" value={createdFrom} onChange={(event) => setCreatedFrom(event.target.value)} />
        </label>
        <label>
          Created to (exclusive, UTC)
          <input type="datetime-local" step="1" value={createdTo} onChange={(event) => setCreatedTo(event.target.value)} />
        </label>
      </div>

      {summary ? (
        <section className="jobs-summary" aria-label="Outcome summary">
          {/* Each tile keeps its whole sentence as one text node: no split term/value. */}
          <ul className="jobs-kpis">
            <li className="jobs-kpi">Execution jobs: {summary.execution_jobs_total}</li>
            <li className="jobs-kpi">Verified database-local OOS evaluations: {summary.verified_evaluations_total}</li>
            <li className="jobs-kpi">OOS passed: {summary.oos_passed} ({rate(summary.oos_pass_percent)})</li>
            <li className="jobs-kpi">OOS failed: {summary.oos_failed} ({rate(summary.oos_failed_percent)})</li>
            <li className="jobs-kpi">Positivo no concluyente: {summary.oos_positive_inconclusive ?? "no disponible"}</li>
            <li className="jobs-kpi">Unknown jobs: {summary.unknown_jobs}</li>
            <li className="jobs-kpi">Distinct candidates: {summary.distinct_candidates}</li>
            <li className="jobs-kpi jobs-kpi-wide">Structural family fingerprints: {summary.distinct_families}; advisory only, not independent economic strategies.</li>
          </ul>
        </section>
      ) : jobs !== null && <p className="jobs-note">Outcome summary unavailable from this server.</p>}

      {error && <ErrorMessage result={error} onRetry={() => setReload((value) => value + 1)} className="jobs-alert" />}
      {jobs !== null && jobs.length === 0 && <EmptyState message="No operator jobs recorded." className="jobs-empty" announce />}
      {jobs !== null && jobs.length > 0 && (
        <div className="job-table-wrap jobs-table-wrap" role="region" tabIndex={0} aria-label="Operator job results">
          <table className="job-table jobs-table">
            <caption>Latest operator jobs and their recorded outcomes</caption>
            <thead>
              <tr>
                <th scope="col">Job ID</th>
                <th scope="col">Execution status</th>
                <th scope="col">Execution outcome</th>
                <th scope="col">OOS result</th>
                <th scope="col" className="last-progress">Last progress</th>
                <th scope="col">Type</th>
                <th scope="col">Candidate</th>
                <th scope="col">OOS stage and reason</th>
                <th scope="col">Structural family</th>
                <th scope="col">Evaluation</th>
                <th scope="col">Diagnostic</th>
                <th scope="col">Progress</th>
                <th scope="col">Exit code</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.job_id}>
                  <th scope="row"><code className="jobs-id">{job.job_id}</code></th>
                  <td><span className="status-badge">{label(job.state)}</span></td>
                  <td>{job.execution_outcome ? label(job.execution_outcome) : "Unknown"}</td>
                  <td>{researchOutcome(job)}</td>
                  <td className="last-progress">
                    {job.recorded_at_utc === null
                      ? "No progress recorded"
                      : <time dateTime={job.recorded_at_utc}>{elapsedSince(job.recorded_at_utc)}</time>}
                  </td>
                  <td>{label(job.kind)}</td>
                  <td>
                    {job.candidate_public_id === null
                      ? <span className="jobs-absent">Unknown</span>
                      : <Link className="jobs-candidate" to={`/candidates/${encodeURIComponent(job.candidate_public_id)}`}><code>{job.candidate_public_id}</code></Link>}
                  </td>
                  <td>{job.research_stage ? `${label(job.research_stage)}: ${job.research_reason ?? "Not recorded"}` : "Not recorded"}</td>
                  <td>{job.family_fingerprint ?? "Unknown"}</td>
                  <td>{job.evaluation_identity ? `OOS evaluation #${job.evaluation_identity.id}` : "Not recorded"}</td>
                  <td>{job.diagnostic_category === "present" ? "Diagnostic available" : "No diagnostic recorded"}</td>
                  <td>{progress(job)}</td>
                  <td>{job.exit_code ?? "N/A"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {nextCursor !== null && <button type="button" className="jobs-more" onClick={() => void loadMore()} disabled={isLoadingMore}>Load more</button>}
    </div>
  );
}
