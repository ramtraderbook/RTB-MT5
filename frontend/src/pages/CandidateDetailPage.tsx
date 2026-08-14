import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useCandidateDossier } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { EvaluationDossier, MetricTable } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";
import { driveCandidate, getOperatorJob, getReadiness, type OperatorJobResponse, type ReadinessResponse } from "../api/workflow";

const PRE_OOS_STATES = new Set([
  "IDEA", "GENERATED", "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED", "OPTIMIZED",
]);

export function CandidateDetailPage() {
  const [terminal, setTerminal] = useState("research_01");
  const [profile, setProfile] = useState("config/pipeline.json");
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [job, setJob] = useState<OperatorJobResponse | null>(null);
  const { candidateId } = useParams<{ candidateId: string }>();
  const state = useCandidateDossier(candidateId ?? "");
  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.state)) return;
    const timer = window.setTimeout(async () => {
      const result = await getOperatorJob(job.job_id);
      if (result.kind === "ok") setJob(result.data);
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [job]);
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  const dossier = state.data;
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
        <button onClick={async () => {
          const result = await getReadiness(dossier.candidate.candidate_id, terminal, profile);
          if (result.kind === "ok") setReadiness(result.data);
        }}>Check readiness</button>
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
          <button disabled={!readiness.ready} onClick={async () => {
            const requiresOosConfirmation = PRE_OOS_STATES.has(readiness.candidate_state);
            if (requiresOosConfirmation &&
                !window.confirm("This can spend the campaign's one OOS look. Continue?")) return;
            const result = await driveCandidate(
              dossier.candidate.candidate_id, terminal, profile, requiresOosConfirmation,
            );
            if (result.kind === "ok") setJob(result.data);
          }}>Drive pipeline</button>
        </div>}
        {job && <div role="status">
          <p>Job {job.job_id}: {job.state}</p>
          {job.state === "refused" && <p>The orchestrator refused this run before completion.
            Review the output and readiness blockers, then correct the cause.</p>}
          {job.error && <p>{job.error}</p>}
          {job.stderr && <pre>{job.stderr}</pre>}
        </div>}
      </section>
      <Link to={`/audits/run?candidate_id=${dossier.candidate.id}`}>Run audit</Link>
    </div>
  );
}
