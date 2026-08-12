import { Link, useParams } from "react-router-dom";
import { useCandidateDossier } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { EvaluationDossier, MetricTable } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";

export function CandidateDetailPage() {
  const { candidateId } = useParams<{ candidateId: string }>();
  const state = useCandidateDossier(candidateId ?? "");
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
      <Link to={`/audits/run?candidate_id=${dossier.candidate.id}`}>Run audit</Link>
    </div>
  );
}
