import { Link, useParams } from "react-router-dom";
import { useDesignDossier } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { ReportCatalogue } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";
import { displayEnum } from "../components/display";
import "../styles/design-detail.css";

export function DesignDetailPage() {
  const { designId } = useParams<{ designId: string }>();
  const state = useDesignDossier(designId ?? "");
  // Loading and failure render inside the page root so they share its theme and region.
  if (state.loading) return <article className="page-stack design-detail"><Loading /></article>;
  if (state.kind !== "ok") return <article className="page-stack design-detail"><ErrorMessage result={state} /></article>;
  const dossier = state.data;
  return (
    <article className="page-stack design-detail">
      <header className="design-heading">
        <p className="eyebrow">Design</p>
        <h2><code>{dossier.design.design_id}</code></h2>
      </header>
      <dl className="design-facts">
        <div><dt>Outcome:</dt><dd>{displayEnum(dossier.outcome)}</dd></div>
        <div><dt>Reason:</dt><dd>{dossier.outcome_reason}</dd></div>
      </dl>
      <div className="design-lineage">
        <p>Campaign: <Link to={`/campaigns/${encodeURIComponent(dossier.design.campaign_id)}`}><code>{dossier.design.campaign_id}</code></Link></p>
        {dossier.candidate_id ? <p>Candidate: <Link to={`/candidates/${encodeURIComponent(dossier.candidate_id)}`}><code>{dossier.candidate_id}</code></Link></p> : <p>No candidate was minted.</p>}
      </div>
      <section className="design-lifecycle">
        <h3 id="design-lifecycle-heading">Pre-candidate lifecycle</h3>
        <ol aria-labelledby="design-lifecycle-heading">
          {dossier.timeline.map((stage) => (
            <li key={stage.key} data-status={stage.status}>
              <h4>{stage.label}: {displayEnum(stage.status)}</h4>
              <p>{stage.reason}</p>
            </li>
          ))}
        </ol>
      </section>
      <section className="design-reports">
        <h3>Reports</h3>
        <ReportCatalogue slugs={dossier.report_slugs} />
      </section>
    </article>
  );
}
