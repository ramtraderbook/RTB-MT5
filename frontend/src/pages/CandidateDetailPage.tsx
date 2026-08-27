import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useCandidateDossier } from "../api/hooks";
import { getCandidateDossier } from "../api/candidates";
import type { ApiResult } from "../api/client";
import type { CandidateDossierResponse } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { EvaluationDossier, MetricTable } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";
import { driveCandidate, getOperatorJob, getReadiness, listOperatorJobs, type OperatorJobResponse, type ReadinessResponse } from "../api/workflow";

const PRE_OOS_STATES = new Set([
  "IDEA", "GENERATED", "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED", "OPTIMIZED",
]);

interface RouteValue<T> {
  candidateId: string;
  value: T;
}

export function CandidateDetailPage() {
  const [terminal, setTerminal] = useState("research_01");
  const [profile, setProfile] = useState("config/pipeline.json");
  const [readinessState, setReadinessState] = useState<RouteValue<ReadinessResponse> | null>(null);
  const [jobState, setJobState] = useState<RouteValue<OperatorJobResponse> | null>(null);
  const [refreshedDossierState, setRefreshedDossierState] =
    useState<RouteValue<CandidateDossierResponse> | null>(null);
  const [actionErrorState, setActionErrorState] =
    useState<RouteValue<Exclude<ApiResult<unknown>, { kind: "ok" }>> | null>(null);
  const [pollFailures, setPollFailures] = useState(0);
  const [pollRetry, setPollRetry] = useState(0);
  const [readinessBusy, setReadinessBusy] = useState(false);
  const [driveBusy, setDriveBusy] = useState(false);
  const actionLock = useRef<"readiness" | "drive" | null>(null);
  const driveKeys = useRef(new Map<string, string>());
  const { candidateId } = useParams<{ candidateId: string }>();
  const routeCandidateId = candidateId ?? "";
  const state = useCandidateDossier(routeCandidateId);
  const readiness = readinessState?.candidateId === routeCandidateId
    ? readinessState.value : null;
  const job = jobState?.candidateId === routeCandidateId ? jobState.value : null;
  const refreshedDossier = refreshedDossierState?.candidateId === routeCandidateId &&
    refreshedDossierState.value.candidate.candidate_id === routeCandidateId
    ? refreshedDossierState.value : null;
  const actionError = actionErrorState?.candidateId === routeCandidateId
    ? actionErrorState.value : null;
  useEffect(() => {
    setReadinessState(null);
    setJobState(null);
    setRefreshedDossierState(null);
    setActionErrorState(null);
    setPollFailures(0);
    setPollRetry(0);
  }, [routeCandidateId]);
  useEffect(() => {
    if (!routeCandidateId) return;
    const controller = new AbortController();
    void Promise.all([
      listOperatorJobs(routeCandidateId, "running", controller.signal),
      listOperatorJobs(routeCandidateId, "queued", controller.signal),
    ]).then((results) => {
      if (controller.signal.aborted) return;
      const discovered = results.flatMap((result) =>
        result.kind === "ok" ? result.data.items : [],
      ).find((item) => ["queued", "running"].includes(item.state));
      if (!discovered) return;
      setJobState({
        candidateId: routeCandidateId,
        value: {
          job_id: discovered.job_id,
          kind: discovered.kind,
          state: discovered.state,
          stdout: null,
          stderr: null,
          error: null,
          result_path: null,
          candidate_id: discovered.candidate_public_id,
          campaign_id: discovered.campaign_public_id,
          exit_code: discovered.exit_code,
        },
      });
    });
    return () => controller.abort();
  }, [routeCandidateId]);
  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.state)) return;
    if (pollFailures >= 3) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      // The job response is the causal boundary.  A terminal response may be
      // persisted just before the candidate/dossier projection catches up, so
      // never start those reads before observing the latest job state.
      const jobResult = await getOperatorJob(job.job_id, controller.signal);
      if (controller.signal.aborted) return;
      if (jobResult.kind !== "ok") {
        setActionErrorState({ candidateId: routeCandidateId, value: jobResult });
        setPollFailures((count) => count + 1);
        return;
      }
      const isTerminal = !["queued", "running"].includes(jobResult.data.state);
      if (!isTerminal) {
        setJobState({ candidateId: routeCandidateId, value: jobResult.data });
      }
      const [dossierResult, readinessResult] = await Promise.all([
        getCandidateDossier(routeCandidateId, controller.signal),
        getReadiness(routeCandidateId, terminal, profile, controller.signal),
      ]);
      if (controller.signal.aborted) return;
      if (dossierResult.kind === "ok" &&
          dossierResult.data.candidate.candidate_id === routeCandidateId) {
        setRefreshedDossierState({ candidateId: routeCandidateId, value: dossierResult.data });
      }
      if (readinessResult.kind === "ok") {
        setReadinessState({ candidateId: routeCandidateId, value: readinessResult.data });
      }
      const projectionMismatch: Exclude<ApiResult<unknown>, { kind: "ok" }> | null =
        dossierResult.kind === "ok" &&
        dossierResult.data.candidate.candidate_id !== routeCandidateId
          ? {
            kind: "backendError",
            status: 0,
            message: "Candidate dossier projection returned a different candidate.",
          }
          : null;
      const failed = projectionMismatch ??
        (dossierResult.kind !== "ok" ? dossierResult
          : readinessResult.kind !== "ok" ? readinessResult : null);
      if (failed) {
        setActionErrorState({ candidateId: routeCandidateId, value: failed });
        setPollFailures((count) => count + 1);
      } else {
        setActionErrorState(null);
        setPollFailures(0);
        // Publishing terminality stops polling, so it must be the final state
        // update after both terminal projections have succeeded.
        if (isTerminal) {
          setJobState({ candidateId: routeCandidateId, value: jobResult.data });
        }
      }
    }, 1000);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [job, pollFailures, pollRetry, profile, routeCandidateId, terminal]);
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  const dossier = refreshedDossier ?? state.data;
  const parameters = Object.entries(dossier.candidate.params).map(([label, value]) => {
    const scalar = typeof value === "string" || typeof value === "number" || typeof value === "boolean";
    return {
      label,
      value: scalar ? value : null,
      unit: null,
      provenance: "candidates.params_json",
      unavailable_reason: scalar ? null : value === null ? "Parameter value is null." : "Parameter value is not scalar.",
    };
  });
  return (
    <div>
      <EvaluationDossier dossier={dossier} />
      <section><h3>Candidate parameters</h3><MetricTable metrics={parameters} /></section>
      <section>
        <h3>Can I run?</h3>
        <label>Research terminal<input value={terminal} onChange={(event) => setTerminal(event.target.value)} /></label>
        <label>Pipeline profile<input value={profile} onChange={(event) => setProfile(event.target.value)} /></label>
        <button disabled={readinessBusy || driveBusy} aria-busy={readinessBusy} onClick={async () => {
          if (actionLock.current) return; actionLock.current = "readiness"; setReadinessBusy(true);
          setActionErrorState(null);
          const result = await getReadiness(routeCandidateId, terminal, profile);
          if (result.kind === "ok") {
            setReadinessState({ candidateId: routeCandidateId, value: result.data });
          } else {
            setActionErrorState({ candidateId: routeCandidateId, value: result });
          }
          actionLock.current = null; setReadinessBusy(false);
        }}>{readinessBusy ? "Checking readiness…" : "Check readiness"}</button>
        {readiness && <div role="status">
          <p>Current: {readiness.candidate_state}; next: {readiness.next_stage ?? "none"}</p>
          {readiness.blockers.map((blocker) => <p key={blocker}>{blocker}</p>)}
          {readiness.processes.length > 0 && <table><thead><tr>
            <th>PID</th><th>Executable</th><th>Command line</th><th>Launch guard</th>
          </tr></thead><tbody>{readiness.processes.map((process) => <tr key={process.pid}>
            <td>{process.pid}</td><td>{process.executable_path}</td>
            <td>{process.command_line || "Unavailable"}</td><td>{process.guard_classification}</td>
          </tr>)}</tbody></table>}
          {readiness.powershell_command && <pre>{readiness.powershell_command}</pre>}
          <button disabled={!readiness.ready || driveBusy || readinessBusy} aria-busy={driveBusy} onClick={async () => {
            if (actionLock.current) return; actionLock.current = "drive"; setDriveBusy(true);
            if (dossier.candidate.candidate_id !== routeCandidateId) {
              setActionErrorState({ candidateId: routeCandidateId, value: {
                kind: "backendError", status: 0,
                message: "Candidate data changed; check readiness again.",
              } });
              setReadinessState(null);
              actionLock.current = null; setDriveBusy(false);
              return;
            }
            const requiresOosConfirmation = PRE_OOS_STATES.has(readiness.candidate_state);
            if (requiresOosConfirmation &&
                !window.confirm("This can spend the campaign's one OOS look. Continue?")) { actionLock.current = null; setDriveBusy(false); return; }
            const intent = `${routeCandidateId}:${terminal}:${profile}:${requiresOosConfirmation}`;
            let idempotencyKey = driveKeys.current.get(intent);
            if (!idempotencyKey) { idempotencyKey = `ui:drive:${crypto.randomUUID()}`; driveKeys.current.set(intent, idempotencyKey); }
            const result = await driveCandidate(
              routeCandidateId, terminal, profile, requiresOosConfirmation, idempotencyKey,
            );
            if (result.kind === "ok" && (result.data.candidate_id == null || result.data.candidate_id === routeCandidateId)) {
              setJobState({ candidateId: routeCandidateId, value: result.data });
              setPollFailures(0);
            } else if (result.kind === "ok") {
              setActionErrorState({ candidateId: routeCandidateId, value: { kind: "backendError", status: 0, message: "Drive job attribution returned a different candidate." } });
            } else {
              setActionErrorState({ candidateId: routeCandidateId, value: result });
            }
            actionLock.current = null; setDriveBusy(false);
          }}>{driveBusy ? "Starting pipeline…" : "Drive pipeline"}</button>
        </div>}
        {job && <div role="status">
          <p>Job {job.job_id}: {job.state}</p>
          {job.state === "refused" && <p>The orchestrator refused this run before completion.
            Review the output and readiness blockers, then correct the cause.</p>}
          {job.error && <p>{job.error}</p>}
          {job.stderr && <pre>{job.stderr}</pre>}
        </div>}
        {actionError && <ErrorMessage result={actionError} />}
        {job && ["queued", "running"].includes(job.state) && pollFailures >= 3 && <div>
          <p role="alert">Automatic status refresh paused after three failures.</p>
          <button onClick={() => {
            setActionErrorState(null);
            setPollFailures(0);
            setPollRetry((value) => value + 1);
          }}>Retry status refresh</button>
        </div>}
      </section>
      <Link to={`/audits/run?candidate_id=${dossier.candidate.id}`}>Run audit</Link>
    </div>
  );
}
