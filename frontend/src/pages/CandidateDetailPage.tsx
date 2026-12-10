import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useCandidate, useCandidateDossier } from "../api/hooks";
import { getCandidate, getCandidateDossier } from "../api/candidates";
import type { ApiResult } from "../api/client";
import type { CandidateDetailResponse, CandidateDossierResponse, DivergenceIncidentResponse } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { EvaluationDossier, MetricTable } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";
import { decideScreening, decideTickDivergence, driveCandidate, getOperatorJob, getReadiness, listOperatorJobs, type OperatorJobResponse, type ReadinessResponse } from "../api/workflow";
import "../styles/table-captions.css";
import "../styles/candidate-detail.css";

function isOosConsentPause(job: OperatorJobResponse | null, candidateId: string): boolean {
  if (job?.kind !== "drive" || job.state !== "succeeded" || job.exit_code !== 0 || !job.stdout) return false;
  try {
    const outcome: unknown = JSON.parse(job.stdout);
    if (typeof outcome !== "object" || outcome === null) return false;
    const value = outcome as Record<string, unknown>;
    return value.candidate_id === candidateId && value.exit_code === 0 &&
      value.kind === "OPERATOR_DECISION_REQUIRED" && value.final_state === "OPTIMIZED" &&
      value.retry_hint === "confirm-oos-spend";
  } catch { return false; }
}

function isTrueWalkForwardBudgetPause(job: OperatorJobResponse | null, candidateId: string): boolean {
  if (job?.kind !== "drive" || job.state !== "succeeded" || job.exit_code !== 0 || !job.stdout) return false;
  try {
    const outcome: unknown = JSON.parse(job.stdout);
    if (typeof outcome !== "object" || outcome === null) return false;
    const value = outcome as Record<string, unknown>;
    return value.candidate_id === candidateId && value.exit_code === 0 &&
      value.kind === "OPERATOR_DECISION_REQUIRED" && value.retry_hint === "true-walk-forward-budget-unavailable";
  } catch { return false; }
}

interface RouteValue<T> {
  candidateId: string;
  value: T;
}

function unattendedPreview(readiness: ReadinessResponse | null) {
  return readiness?.preview?.predeclared.unattended ?? null;
}

function displayEvidence(value: unknown): string {
  if (value === null) return "Not recorded";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return "Not recorded";
}

function exposureFacts(incident: DivergenceIncidentResponse) {
  return incident.active_facts.flatMap((fact, factIndex) => {
    const operations = Array.isArray(fact.operations) ? fact.operations : [];
    return operations.map((operation, operationIndex) => {
      const row = typeof operation === "object" && operation !== null ? operation as Record<string, unknown> : {};
      const levels = typeof row.active_levels === "object" && row.active_levels !== null
        ? row.active_levels as Record<string, unknown> : {};
      return {
        key: `${factIndex}:${operationIndex}`,
        day: fact.divergent_day, operation: row.operation_id, entry: levels.entry, exit: levels.exit,
        stopLoss: levels.stop_loss, takeProfit: levels.take_profit, complete: row.evidence_complete,
        reachability: row.reachability, extrema: fact.owned_extrema, independentExtrema: fact.independent_extrema,
      };
    });
  });
}

export function CandidateDetailPage() {
  const [terminal, setTerminal] = useState("research_01");
  const [profile, setProfile] = useState("config/pipeline.json");
  const [readinessState, setReadinessState] = useState<RouteValue<ReadinessResponse> | null>(null);
  const [jobState, setJobState] = useState<RouteValue<OperatorJobResponse> | null>(null);
  const [refreshedDossierState, setRefreshedDossierState] =
    useState<RouteValue<CandidateDossierResponse> | null>(null);
  const [refreshedCandidateState, setRefreshedCandidateState] = useState<RouteValue<CandidateDetailResponse> | null>(null);
  const [decisionDrafts, setDecisionDrafts] = useState<Record<string, { justification: string }>>({});
  // Deliberately in component memory only: never localStorage/sessionStorage.
  const [operatorToken, setOperatorToken] = useState("");
  const [decisionBusy, setDecisionBusy] = useState<string | null>(null);
  const [screeningBusy, setScreeningBusy] = useState(false);
  const [screeningError, setScreeningError] = useState<RouteValue<Exclude<ApiResult<unknown>, { kind: "ok" }>> | null>(null);
  const [screeningSuccess, setScreeningSuccess] = useState<RouteValue<"resumable" | "rejected"> | null>(null);
  const [decisionError, setDecisionError] = useState<RouteValue<Exclude<ApiResult<unknown>, { kind: "ok" }>> | null>(null);
  const [decisionSuccess, setDecisionSuccess] = useState<RouteValue<"resumable" | "rejected"> | null>(null);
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
  const candidateState = useCandidate(routeCandidateId);
  const readiness = readinessState?.candidateId === routeCandidateId
    ? readinessState.value : null;
  const job = jobState?.candidateId === routeCandidateId ? jobState.value : null;
  const unattended = unattendedPreview(readiness);
  const awaitingOosConsent = readiness?.candidate_state === "OPTIMIZED" &&
    isOosConsentPause(job, routeCandidateId);
  const refreshedDossier = refreshedDossierState?.candidateId === routeCandidateId &&
    refreshedDossierState.value.candidate.candidate_id === routeCandidateId
    ? refreshedDossierState.value : null;
  const actionError = actionErrorState?.candidateId === routeCandidateId
    ? actionErrorState.value : null;
  const refreshedCandidate = refreshedCandidateState?.candidateId === routeCandidateId && refreshedCandidateState.value.candidate_id === routeCandidateId ? refreshedCandidateState.value : null;
  const decisionFailure = decisionError?.candidateId === routeCandidateId ? decisionError.value : null;
  const decisionOutcome = decisionSuccess?.candidateId === routeCandidateId ? decisionSuccess.value : null;
  const screeningFailure = screeningError?.candidateId === routeCandidateId ? screeningError.value : null;
  const screeningOutcome = screeningSuccess?.candidateId === routeCandidateId ? screeningSuccess.value : null;
  useEffect(() => {
    setReadinessState(null);
    setJobState(null);
    setRefreshedDossierState(null);
    setRefreshedCandidateState(null);
    setDecisionDrafts({});
    setDecisionBusy(null);
    setScreeningBusy(false);
    setScreeningError(null);
    setScreeningSuccess(null);
    setDecisionError(null);
    setDecisionSuccess(null);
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
  const divergenceDetail = refreshedCandidate ?? (!candidateState.loading && candidateState.kind === "ok" ? candidateState.data : null);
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
    <div className="page-stack candidate-detail">
      <p className="eyebrow">Candidate</p>
      <EvaluationDossier dossier={dossier} />
      <section><h3>Candidate parameters</h3><MetricTable metrics={parameters} /></section>
      {dossier.screening?.state === "pending" && <section aria-labelledby="screening-heading">
        <h3 id="screening-heading">Pre-Model4 screening checkpoint</h3>
        <p>M1 in-sample metrics, selected optimization point, and sensitivity, walk-forward, and Monte Carlo verdicts are shown in the evaluation timeline above with their recorded UTC timestamps. OOS has not run and is not concealed here.</p>
        <p><strong>Continuation cost:</strong> {dossier.screening.continuation_cost} Continuing permits two Model4 runs; the first covers the full training window.</p>
        <fieldset disabled={screeningBusy}><legend>Record screening decision</legend>
          <p>The server records the bearer principal. The token stays in this page's memory only.</p>
          <label>Operator token<input type="password" autoComplete="off" aria-label="Screening operator token" value={operatorToken} onChange={(event) => setOperatorToken(event.target.value)} /></label>
          {(["continue", "reject"] as const).map((decision) => <button key={decision} disabled={!operatorToken.trim() || screeningBusy} aria-busy={screeningBusy} onClick={async () => {
            if (screeningBusy || !operatorToken.trim()) return;
            setScreeningBusy(true); setScreeningError(null); setScreeningSuccess(null);
            const result = await decideScreening(routeCandidateId, { decision }, operatorToken);
            if (result.kind === "ok") {
              setScreeningSuccess({ candidateId: routeCandidateId, value: result.data.disposition });
              const refreshed = await getCandidateDossier(routeCandidateId);
              if (refreshed.kind === "ok" && refreshed.data.candidate.candidate_id === routeCandidateId) setRefreshedDossierState({ candidateId: routeCandidateId, value: refreshed.data });
              else if (refreshed.kind !== "ok") setScreeningError({ candidateId: routeCandidateId, value: refreshed });
            } else setScreeningError({ candidateId: routeCandidateId, value: result });
            setScreeningBusy(false);
          }}>{screeningBusy ? "Recording decision..." : decision === "continue" ? "Continue screening" : "Reject screening"}</button>)}
        </fieldset>
        {screeningOutcome === "resumable" && <p>Screening decision recorded. The next authorized drive resumes the frozen Model4 work.</p>}
        {screeningOutcome === "rejected" && <p>Screening decision recorded: candidate is rejected; no calibration row is created.</p>}
        {screeningFailure && <ErrorMessage result={screeningFailure} />}
      </section>}
      {dossier.funnel_calibration && <section aria-labelledby="calibration-heading">
        <h3 id="calibration-heading">Policy-scoped calibration</h3>
        <p>GLOBAL across campaigns sharing this policy_sha256. Operator screening creates selection bias; compare M1 with Model4 while allowing for current-swap drift. Discarded candidates create no calibration row, and M1 never approves.</p>
        <dl><dt>Status</dt><dd>{dossier.funnel_calibration.status}</dd><dt>Observations</dt><dd>{dossier.funnel_calibration.observations}</dd><dt>First passes</dt><dd>{dossier.funnel_calibration.first_passes}</dd><dt>Second passes</dt><dd>{dossier.funnel_calibration.second_passes}</dd><dt>Failures</dt><dd>{dossier.funnel_calibration.failures}</dd></dl>
        {dossier.funnel_calibration.status === "CALIBRATING" ? <p>Not enough evidence; raw counts only.</p> : <dl>{(["first_choice_pass_rate", "second_choice_pass_rate", "no_pass_rate"] as const).map((rate) => dossier.funnel_calibration![rate] !== null && <div key={rate}><dt>{rate.replaceAll("_", " ")}</dt><dd>{dossier.funnel_calibration![rate]}</dd></div>)}</dl>}
      </section>}
      {divergenceDetail && divergenceDetail.tick_divergences.length > 0 && <section aria-labelledby="tick-divergences-heading">
        <h3 id="tick-divergences-heading">Tick divergence history</h3>
        <p>Potentially exposed operations are conservative upper bounds, not proof that a trade was changed.</p>
        {divergenceDetail.tick_divergences.map((incident) => {
          const key = `${routeCandidateId}:${incident.id}`;
          const draft = decisionDrafts[key] ?? { justification: "" };
          const busy = decisionBusy === key;
          return <article key={incident.id}>
            <h4>Incident {incident.id}: {incident.status.replaceAll("_", " ")}</h4>
            <p>Stage: {incident.stage}; attempt: {incident.professional_attempt_id}; recorded: {incident.recorded_at_utc}</p>
            {incident.projection_kind === "oos" ? <p>Out-of-sample performance is write-once and intentionally hidden; no performance derivation is shown.</p> : <dl><dt>Net-profit weight</dt><dd>{displayEvidence(incident.weights.net_profit_fraction)}</dd><dt>Gross-profit weight</dt><dd>{displayEvidence(incident.weights.gross_profit_fraction)}</dd><dt>Gross-loss weight</dt><dd>{displayEvidence(incident.weights.gross_loss_fraction)}</dd></dl>}
            {exposureFacts(incident).map((fact) => <dl key={fact.key}>
              <dt>Operation</dt><dd>{displayEvidence(fact.operation)}</dd><dt>Day</dt><dd>{displayEvidence(fact.day)}</dd><dt>Entry</dt><dd>{displayEvidence(fact.entry)}</dd><dt>Exit</dt><dd>{displayEvidence(fact.exit)}</dd><dt>SL</dt><dd>{displayEvidence(fact.stopLoss)}</dd><dt>TP</dt><dd>{displayEvidence(fact.takeProfit)}</dd><dt>Owned extrema</dt><dd>{JSON.stringify(fact.extrema ?? {})}</dd><dt>Independent extrema</dt><dd>{JSON.stringify(fact.independentExtrema ?? {})}</dd><dt>Evidence complete</dt><dd>{displayEvidence(fact.complete)}</dd><dt>Reachability</dt><dd>{displayEvidence(fact.reachability)}</dd>
            </dl>)}
            {incident.decision && <p>Decision: {displayEvidence(incident.decision.decision)} by {displayEvidence(incident.decision.actor)} — {displayEvidence(incident.decision.justification)}</p>}
            {incident.status === "auto_continued" && <p>This incident was automatically continued; no operator decision is available.</p>}
            {incident.actionable && <fieldset disabled={busy}><legend>Record operator decision</legend>
              <p>The server records the configured operator principal. This token is kept only until this page is closed.</p>
              <label>Operator token<input type="password" autoComplete="off" aria-label="Operator token" value={operatorToken} onChange={(event) => setOperatorToken(event.target.value)} /></label>
              <label>Justification<textarea aria-label={`Justification for divergence ${incident.id}`} value={draft.justification} onChange={(event) => setDecisionDrafts((drafts) => ({ ...drafts, [key]: { ...draft, justification: event.target.value } }))} /></label>
              {(["continue", "reject"] as const).map((decision) => <button key={decision} disabled={busy || !operatorToken.trim() || !draft.justification.trim()} aria-busy={busy} onClick={async () => {
                if (decisionBusy || !operatorToken.trim() || !draft.justification.trim()) return; setDecisionBusy(key); setDecisionError(null); setDecisionSuccess(null);
                const result = await decideTickDivergence(routeCandidateId, incident.id, { decision, justification: draft.justification }, operatorToken);
                if (result.kind === "ok") { setDecisionSuccess({ candidateId: routeCandidateId, value: result.data.disposition }); const refreshed = await getCandidate(routeCandidateId); if (refreshed.kind === "ok" && refreshed.data.candidate_id === routeCandidateId) setRefreshedCandidateState({ candidateId: routeCandidateId, value: refreshed.data }); else if (refreshed.kind !== "ok") setDecisionError({ candidateId: routeCandidateId, value: refreshed }); } else setDecisionError({ candidateId: routeCandidateId, value: result });
                setDecisionBusy(null);
              }}>{busy ? "Recording decision..." : decision === "continue" ? "Continue" : "Reject"}</button>)}
            </fieldset>}
          </article>;
        })}
        {decisionOutcome === "resumable" && <p>Decision recorded: continuation is resumable.</p>}
        {decisionOutcome === "rejected" && <p>Decision recorded: candidate is rejected.</p>}
        {decisionFailure && <ErrorMessage result={decisionFailure} />}
      </section>}
      <section>
        <h3>Can I run?</h3>
        {dossier.screening?.state === "not_enabled" && <p role="alert"><strong>Warning:</strong> Model4 can run without a screening checkpoint. OOS still requires separate explicit authorization. screening_opt_in is write-once; recovery requires a NEW campaign.</p>}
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
          {readiness.preview && <section aria-labelledby="readiness-preview-heading">
            <h4 id="readiness-preview-heading">Current preview</h4>
            <p>Complexity: {readiness.preview.complexity.observed} / {readiness.preview.complexity.limit ?? "unknown"} ({readiness.preview.complexity.status})</p>
            <p>Tick coverage: {readiness.preview.tick_coverage.status}</p>
            {readiness.preview.tick_coverage.reason && <p>{readiness.preview.tick_coverage.reason}</p>}
            {readiness.preview.requested.status !== "known" ?
              <p>Requested scope: unknown; a compatible selected terminal and pipeline profile are required.</p> : <>
                <p>Requested: {readiness.preview.requested.symbol ?? "unknown"} {readiness.preview.requested.period ?? "unknown"}; {readiness.preview.requested.windows.length} evaluation windows.</p>
                <ol>{readiness.preview.requested.windows.map((window, index) =>
                  <li key={`${window.start_utc}:${window.end_exclusive_utc}:${index}`}>{window.start_utc} → {window.end_exclusive_utc} (end exclusive)</li>)}</ol>
              </>}
            {readiness.preview.tick_coverage.windows.length > 0 && <div className="candidate-table-wrap" role="region" tabIndex={0} aria-label="Tick coverage windows"><table>
              <caption className="table-caption-hidden">Tick coverage windows</caption>
              <thead><tr><th scope="col">Coverage start</th><th scope="col">Coverage end (exclusive)</th><th scope="col">Covered minutes</th></tr></thead>
              <tbody>{readiness.preview.tick_coverage.windows.map((window, index) => <tr key={`${window.start_utc}:${window.end_exclusive_utc}:${index}`}>
                <td>{window.start_utc}</td><td>{window.end_exclusive_utc}</td><td>Covered minutes: {window.covered_minutes} / {window.tradable_minutes} tradable minutes</td>
              </tr>)}</tbody>
            </table></div>}
            <p>Predeclared policy: {readiness.preview.predeclared.real_tick_admission_policy ?? "unknown"}; immutable robustness-config pin: {String(readiness.preview.predeclared.immutable_robustness_config_pin)}.</p>
            {unattended && <section aria-labelledby="unattended-prerequisites-heading">
              <h5 id="unattended-prerequisites-heading">Unattended prerequisites</h5>
              <p>Overall unattended declaration: {unattended.status}</p>
              <p>Execution fidelity: {unattended.execution_fidelity.status}</p>
              <p>Campaign policy: {unattended.execution_fidelity.campaign_policy.name ?? "not recorded"} ({unattended.execution_fidelity.campaign_policy.status}); selected profile: {unattended.execution_fidelity.selected_profile.name ?? "not declared"} ({unattended.execution_fidelity.selected_profile.status}).</p>
              {unattended.execution_fidelity.reason && <p>{unattended.execution_fidelity.reason}</p>}
              <p>OOS authorization: {unattended.oos_spend_authorization.status}. {unattended.oos_spend_authorization.reason}</p>
              <p>Required operator decisions: {unattended.required_operator_decisions.status}. {unattended.required_operator_decisions.reason}</p>
            </section>}
            <p>Preview only. Dispatch rechecks authoritative conditions.</p>
          </section>}
          {readiness.processes.length > 0 && <div className="candidate-table-wrap" role="region" tabIndex={0} aria-label="Terminal processes"><table>
            <caption className="table-caption-hidden">Terminal processes</caption>
            <thead><tr>
            <th scope="col">PID</th><th scope="col">Executable</th><th scope="col">Command line</th><th scope="col">Launch guard</th>
          </tr></thead><tbody>{readiness.processes.map((process) => <tr key={process.pid}>
            <td>{process.pid}</td><td>{process.executable_path}</td>
            <td>{process.command_line || "Unavailable"}</td><td>{process.guard_classification}</td>
          </tr>)}</tbody></table></div>}
          {readiness.powershell_command && <pre>{readiness.powershell_command}</pre>}
          {awaitingOosConsent && <p>Pre-OOS work completed. Review the evidence before authorizing the campaign's single OOS look.</p>}
          <button disabled={!readiness.ready || driveBusy || readinessBusy || (!!job && ["queued", "running"].includes(job.state))} aria-busy={driveBusy} onClick={async () => {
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
            const requiresOosConfirmation = awaitingOosConsent;
            if (requiresOosConfirmation &&
                !window.confirm("This can spend the campaign's one OOS look. Continue?")) { actionLock.current = null; setDriveBusy(false); return; }
            const intent = `${routeCandidateId}:${terminal}:${profile}:${requiresOosConfirmation}:${job?.job_id ?? "initial"}`;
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
          }}>{driveBusy ? "Starting pipeline…" : awaitingOosConsent ? "Authorize OOS and resume" : "Drive pipeline"}</button>
        </div>}
        {job && <div role="status">
          <p>Job {job.job_id}: {job.state}</p>
          {isTrueWalkForwardBudgetPause(job, routeCandidateId) && <p>True walk-forward Model4 dispatch budget unavailable; operator decision required (true-walk-forward-budget-unavailable).</p>}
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
