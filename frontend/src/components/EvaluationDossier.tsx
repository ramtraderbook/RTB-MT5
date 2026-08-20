import { Link } from "react-router-dom";
import { useMonteCarloVisualization, useReports } from "../api/hooks";
import { reportHref } from "../api/reports";
import type {
  CandidateDossierResponse,
  MetricProjection,
  ReportResponse,
} from "../api/types";
import { ErrorMessage } from "./ErrorMessage";
import { Loading } from "./Loading";
import { MonteCarloDrawdownChart } from "./MonteCarloDrawdownChart";
import { MonteCarloVisualizationState } from "./MonteCarloFanChart";
import {
  displayEnum,
  displayMetricLabel,
  displayThresholdLabel,
} from "./display";

export function MetricTable({ metrics }: { metrics: MetricProjection[] }) {
  if (metrics.length === 0) return <p>No scalar measurements were persisted for this stage.</p>;
  return (
    <table>
      <thead><tr><th>Measurement</th><th>Value</th><th>Source</th></tr></thead>
      <tbody>
        {metrics.map((metric, index) => (
          <tr key={`${metric.label}-${metric.provenance}-${index}`}>
            <th>{displayMetricLabel(metric)}</th>
            <td>
              {metric.value === null
                ? metric.unavailable_reason ?? "Unavailable"
                : `${String(metric.value)}${metric.unit ? ` ${metric.unit}` : ""}`}
            </td>
            <td>{metric.provenance}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ReportList({ reports }: { reports: ReportResponse[] }) {
  return (
    <ul>
      {reports.map((report) => (
        <li key={`${report.slug}/${report.name}`}>
          <a href={reportHref(report)} target="_blank" rel="noreferrer">
            {report.title ?? report.stage ?? report.name}
          </a>{" "}
          <small>({report.slug}; {displayEnum(report.kind)})</small>
        </li>
      ))}
    </ul>
  );
}

export function ReportCatalogue({ slugs }: { slugs: string[] }) {
  const state = useReports();
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  if (state.data.length === 0) return <p>No reports are available in the catalogue.</p>;
  const exact = new Set(slugs);
  const reports = state.data.filter((report: ReportResponse) => exact.has(report.slug));
  if (reports.length === 0) return <p>No reports match the persisted design or candidate identifiers.</p>;
  const pipeline = reports.filter((report) => report.kind === "pipeline");
  const auxiliary = reports.filter((report) => report.kind !== "pipeline");
  return (
    <>
      {pipeline.length > 0 && <section><h4>Pipeline reports</h4><ReportList reports={pipeline} /></section>}
      {auxiliary.length > 0 && <section><h4>Exploratory and auxiliary reports</h4><ReportList reports={auxiliary} /></section>}
    </>
  );
}

export function EvaluationDossier({ dossier }: { dossier: CandidateDossierResponse }) {
  const visualization = useMonteCarloVisualization(dossier.candidate.candidate_id);
  return (
    <article>
      {dossier.professional_summary && <section className="decision-summary">
        <h2>Decision summary</h2>
        <p><strong>Professional evidence:</strong> {dossier.professional_summary.status}</p>
        <dl>{(["profile_conformance", "statistical_sufficiency", "causality", "true_walk_forward", "reproducibility"] as const).map((field) => <div key={field}><dt>{displayEnum(field)}</dt><dd>{dossier.professional_summary![field]}</dd></div>)}</dl>
        {dossier.professional_summary.blockers.length > 0 && <><h3>Blockers</h3><ul>{dossier.professional_summary.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}</ul></>}
      </section>}
      {dossier.professional_evidence && <section className="evidence-lineage">
        <h2>Evidence lineage</h2>
        <p><strong>Integrity:</strong> {dossier.professional_evidence.integrity}</p>
        <p><strong>Next action:</strong> {dossier.professional_evidence.next_action}</p>
        <p><strong>OOS:</strong> {dossier.professional_evidence.oos_status}</p>
        <p><strong>Total search cost:</strong> {dossier.professional_evidence.total_search_cost}</p>
        <h3>Staged search cost</h3>
        <p><strong>Integrity:</strong> {dossier.professional_evidence.staged_search.integrity}</p>
        <ul>{Object.entries(dossier.professional_evidence.staged_search.categories).map(([key, count]) => (
          <li key={key}>{displayEnum(key)}: {count}</li>
        ))}</ul>
        <h4>Validation executions</h4>
        <ul>{Object.entries(dossier.professional_evidence.staged_search.validation_counts).map(([key, count]) => (
          <li key={key}>{displayEnum(key)}: {count}</li>
        ))}</ul>
        <h4>Staged evidence roots</h4>
        <dl>{Object.entries(dossier.professional_evidence.staged_search.roots).map(([key, root]) => (
          <div key={key}><dt>{displayEnum(key)}</dt><dd>{root ? <code>{root}</code> : "Unavailable"}</dd></div>
        ))}</dl>
        {dossier.professional_evidence.profile && <>
          <h3>Execution profile</h3>
          <p>Profile {dossier.professional_evidence.profile.profile_id} · Model {dossier.professional_evidence.profile.model}</p>
          <p>{String((dossier.professional_evidence.profile.fields.terminal_id as { value?: unknown } | undefined)?.value ?? "Terminal unavailable")}</p>
          <code>{dossier.professional_evidence.profile.profile_sha256}</code>
        </>}
        {dossier.professional_evidence.causality && <p>
          <strong>Causal evidence:</strong> record {dossier.professional_evidence.causality.record_id} · {dossier.professional_evidence.causality.status} · <code>{dossier.professional_evidence.causality.sha256}</code>
        </p>}
        {dossier.professional_evidence.true_walk_forward && <p>
          <strong>True walk-forward:</strong> record {dossier.professional_evidence.true_walk_forward.record_id} · {dossier.professional_evidence.true_walk_forward.status} · <code>{dossier.professional_evidence.true_walk_forward.sha256}</code>
        </p>}
        {dossier.professional_evidence.summary_lineage_sha256 && <p><strong>Summary lineage:</strong> <code>{dossier.professional_evidence.summary_lineage_sha256}</code></p>}
        <h3>Authenticated attempts</h3>
        {dossier.professional_evidence.attempts.length === 0 ? <p>No professional attempts are persisted.</p> : <ul>{dossier.professional_evidence.attempts.map((attempt) => <li key={attempt.attempt_id}>
          <strong>{attempt.attempt_id}</strong> · {attempt.stage} · {attempt.state} · evidence {attempt.evidence_valid ? "verified" : "inconclusive"}
        </li>)}</ul>}
        <h3>Walk-forward checkpoints</h3>
        {dossier.professional_evidence.walk_forward_checkpoints.length === 0 ? <p>No walk-forward checkpoints are persisted.</p> : <ul>{dossier.professional_evidence.walk_forward_checkpoints.map((checkpoint) => <li key={`${checkpoint.kind}-${checkpoint.fold_index}-${checkpoint.ordinal}`}>
          {checkpoint.kind} fold {checkpoint.fold_index} ordinal {checkpoint.ordinal}
        </li>)}</ul>}
      </section>}
      <header>
        <h2>{dossier.candidate.candidate_id}</h2>
        <p><strong>Outcome:</strong> {displayEnum(dossier.outcome)}</p>
        <p><strong>Reason:</strong> {dossier.outcome_reason}</p>
        {dossier.design ? (
          <>
            <p>Campaign: <Link to={`/campaigns/${encodeURIComponent(dossier.design.campaign_id)}`}>{dossier.design.campaign_id}</Link></p>
            <p>Design: {" "}<Link to={`/designs/${encodeURIComponent(dossier.design.design_id)}`}>{dossier.design.design_id}</Link></p>
          </>
        ) : <p>Design lineage unavailable for this legacy candidate.</p>}
      </header>

      <section>
        <h3>Evaluation timeline</h3>
        <ol>
          {dossier.timeline.map((stage) => (
            <li key={stage.key}>
              <h4>{stage.label}: {displayEnum(stage.status)}</h4>
              <p>{stage.reason ?? "No reason was persisted."}</p>
              <p><small>Source: {stage.source}{stage.occurred_at_utc ? ` · ${stage.occurred_at_utc}` : ""}</small></p>
              {stage.key === "monte_carlo" && <MonteCarloDrawdownChart stage={stage} />}
              {stage.key === "monte_carlo" && (
                <MonteCarloVisualizationState state={visualization} />
              )}
              <MetricTable metrics={stage.metrics} />
              {stage.thresholds.length > 0 && (
                <ul>
                  {stage.thresholds.map((threshold) => (
                    <li key={threshold.label}>
                      Threshold — {displayThresholdLabel(threshold.label)}: {String(threshold.value)}{threshold.unit ? ` ${threshold.unit}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      </section>

      <section>
        <h3>Optimization attempts</h3>
        {dossier.optimization_attempts.length === 0 ? <p>No optimization attempts are persisted.</p> : (
          dossier.optimization_attempts.map((attempt) => (
            <article key={attempt.pass_number}>
              <h4>Pass {attempt.pass_number}: {displayEnum(attempt.verdict)}</h4>
              <p>{displayEnum(attempt.objective_name)}: {attempt.top_observed_score}</p>
              <p>
                {attempt.grid_points_evaluated} grid points · highest-scoring observed index {attempt.top_observed_index}
                {attempt.verdict === "failed" ? " (not selectable)" : ""}
              </p>
              <p>{attempt.evaluation_from_utc} — {attempt.evaluation_to_utc}</p>
              <h5>Highest-scoring observed parameters{attempt.verdict === "failed" ? " — unselectable" : ""}</h5>
              <MetricTable metrics={attempt.top_observed_parameters} />
            </article>
          ))
        )}
      </section>

      <section>
        <h3>Optimization trials</h3>
        {dossier.optimization_trials.length === 0 ? <p>No optimization trials are persisted.</p> : <table>
          <thead><tr><th>Pass</th><th>Ordinal</th><th>Verdict</th><th>Parameters</th><th>Receipt</th></tr></thead>
          <tbody>{dossier.optimization_trials.map((trial) => <tr key={`${trial.pass_number}-${trial.ordinal}`}>
            <td>{trial.pass_number}</td><td>{trial.ordinal}</td><td>{trial.verdict}</td>
            <td><code>{JSON.stringify(trial.parameters)}</code></td><td><code>{trial.tester_receipt_sha256}</code></td>
          </tr>)}</tbody>
        </table>}
      </section>

      <section><h3>Reports</h3><ReportCatalogue slugs={dossier.report_slugs} /></section>

      <aside>
        <h3>Analytical limitations</h3>
        {dossier.limitations.map((limitation) => (
          <section key={limitation.key}>
            <h4>{limitation.title}</h4><p>{limitation.explanation}</p>
          </section>
        ))}
      </aside>
    </article>
  );
}
