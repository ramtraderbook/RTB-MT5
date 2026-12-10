import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMonteCarloVisualization, useReports } from "../api/hooks";
import { reportHref } from "../api/reports";
import type {
  CandidateDossierResponse,
  MetricProjection,
  FunnelSearchCostProjection,
  ReportFunnelSearchCostProjection,
  ReportResponse,
} from "../api/types";
import { ErrorMessage } from "./ErrorMessage";
import { Loading } from "./Loading";
import { MonteCarloDrawdownChart } from "./MonteCarloDrawdownChart";
import "../styles/table-captions.css";
import { MonteCarloVisualizationState } from "./MonteCarloFanChart";
import { MetricValue } from "./MetricValue";
import { OosEvidence, outcomeLabel } from "./OosEvidence";
import { RoleSnapshot } from "./RoleSnapshot";
import {
  displayEnum,
  displayMetricLabel,
  displayThresholdLabel,
} from "./display";

export function MetricTable({ metrics }: { metrics: MetricProjection[] }) {
  if (metrics.length === 0) return <p>No scalar measurements were persisted for this stage.</p>;
  return (
    /* The same named focusable scroll region as the role tables: `role="group"`
     * because `aria-label` on a generic `div` is not exposed, and because this
     * wrapper repeats per timeline stage and per optimization attempt. */
    <div className="metric-table-wrap" role="group" tabIndex={0} aria-label="Persisted metric values">
      <table className="metric-table">
        <caption className="table-caption-hidden">Persisted metric values</caption>
        <thead><tr><th scope="col">Measurement</th><th scope="col">Value</th><th scope="col">Source</th></tr></thead>
        <tbody>
          {metrics.map((metric, index) => (
            <tr key={`${metric.label}-${metric.provenance}-${index}`}>
              <th scope="row">{displayMetricLabel(metric)}</th>
              <td>
                {metric.value === null
                  ? metric.unavailable_reason ?? "Unavailable"
                  : <MetricValue value={metric.value} unit={metric.unit} />}
              </td>
              <td>{metric.provenance}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const funnelLabels: Record<string, string> = {
  screening_model1_m1_ohlc: "M1 screening (grid points)",
  winner_revalidation_model4: "Model 4 winner revalidation",
  wfo_selection_model4: "Model 4 true walk-forward training",
  wfo_training_model4: "Model 4 true walk-forward training",
  wfo_validation_model4: "Model 4 true walk-forward validation",
  final_oos_model4: "Model 4 final OOS",
};

function FunnelSearchCost({ cost, report = false }: { cost: FunnelSearchCostProjection | ReportFunnelSearchCostProjection; report?: boolean }) {
  const significance = cost as ReportFunnelSearchCostProjection;
  return <section>
    <h4>Funnel grid</h4>
    {cost.status === "unavailable" ? <p>Unavailable — {cost.reason ?? "Reason unavailable"}</p> : <>
      {report && <dl><div><dt>Trial count</dt><dd>{cost.trial_count ?? "Unavailable"}</dd></div></dl>}
      <h5>Selection counts</h5>
      <ul>{Object.entries(cost.selection_counts).map(([key, count]) => <li key={key}>{funnelLabels[key] ?? displayEnum(key)}: {count}</li>)}</ul>
      <h5>Validation counts</h5>
      <ul>{Object.entries(cost.validation_counts).map(([key, count]) => <li key={key}>{funnelLabels[key] ?? displayEnum(key)}: {count}</li>)}</ul>
      {report && <p>Undeflated confidence: {significance.undeflated_confidence ?? "Unavailable"} · Deflated confidence: {significance.deflated_confidence ?? "Unavailable"}</p>}
    </>}
    <p>Approximate search-cost evidence — not a gate</p>
  </section>;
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
          {report.funnel_search_cost && <FunnelSearchCost cost={report.funnel_search_cost} report />}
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

function explainReason(reason: string): string {
  if (reason.includes("true-walk-forward-budget-unavailable")) return `True walk-forward Model4 dispatch budget unavailable; operator decision required — ${reason}`;
  return reason;
}

function parsedRejection(reason: string): string[] | null {
  const prefix = "true_walk_forward:rejected:";
  if (!reason.startsWith(prefix)) return null;
  const descriptions: Record<string, [string, string, boolean]> = {
    total_forward_net_profit: ["Forward net profit", "required: greater than", false],
    profitable_forward_fraction: ["Profitable windows", "required: at least", true],
    max_forward_profit_share: ["Largest window profit share", "maximum", true],
  };
  const result: string[] = [];
  for (const part of reason.slice(prefix.length).split(";")) {
    const match = /^quantity=([^:;]+):value=(-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?):threshold=(-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$/.exec(part);
    if (!match || !descriptions[match[1]]) return null;
    const [label, requirement, percent] = descriptions[match[1]];
    const value = Number(match[2]);
    const threshold = Number(match[3]);
    if (!Number.isFinite(value) || !Number.isFinite(threshold)) return null;
    const format = (number: number) => percent ? `${Number((number * 100).toPrecision(12))} %` : String(number);
    result.push(`${label}: ${format(value)} (${requirement} ${format(threshold)})`);
  }
  return result;
}

function Reason({ reason, label = false }: { reason: string; label?: boolean }) {
  const parsed = parsedRejection(reason);
  return <>
    <p>{label && <strong>Reason: </strong>}{parsed ? parsed.join("; ") : explainReason(reason)}</p>
    {parsed && <details><summary>Technical details</summary><code>{reason}</code></details>}
  </>;
}

function TrueWalkForwardResult({ dossier }: { dossier: CandidateDossierResponse }) {
  const evidence = dossier.professional_evidence;
  const reference = evidence?.true_walk_forward;
  if (!evidence || !reference) return null;
  const windows = evidence.walk_forward_checkpoints.flatMap((checkpoint) => {
    if (checkpoint.kind !== "VALIDATION") return [];
    const metrics = checkpoint.payload.metrics;
    if (!metrics || typeof metrics !== "object" || Array.isArray(metrics)) return [];
    const values = metrics as Record<string, unknown>;
    if (typeof values.net_profit !== "number" || !Number.isFinite(values.net_profit) ||
        typeof values.total_trades !== "number" || !Number.isFinite(values.total_trades)) return [];
    return [{ index: checkpoint.fold_index, profit: values.net_profit, trades: values.total_trades }];
  });
  return <section aria-label="True walk-forward result">
    <h3>True walk-forward result</h3>
    <p>Evidence integrity: {reference.status} · record {reference.record_id}</p>
    <details><summary>Technical details</summary><code>{reference.sha256}</code></details>
    {windows.length > 0 && <>
      <table className="wfo-windows-table"><caption>Forward validation windows</caption>
        <thead><tr><th scope="col">Window</th><th scope="col">Net profit</th><th scope="col">Trades</th></tr></thead>
        <tbody>{windows.map((window) => <tr key={window.index}><th scope="row">Window {window.index + 1}</th><td>{window.profit >= 0 ? "+" : ""}{window.profit.toFixed(2)}</td><td>{window.trades}</td></tr>)}</tbody>
      </table>
    </>}
  </section>;
}

function EvidenceOverview({ dossier }: { dossier: CandidateDossierResponse }) {
  if (!dossier.professional_evidence) return null;
  const evidence = dossier.professional_evidence;
  return (
    <section className="evidence-overview" aria-labelledby="evidence-overview-heading">
      <h2 id="evidence-overview-heading">Evidence overview</h2>
      <dl>
        <div><dt>Integrity</dt><dd>{evidence.integrity}</dd></div>
        <div><dt>Staged-search integrity</dt><dd>{evidence.staged_search.integrity}</dd></div>
        <div><dt>Next action</dt><dd>{evidence.next_action}</dd></div>
        <div><dt>OOS</dt><dd>{evidence.oos_status}</dd></div>
        <div><dt>Total search cost</dt><dd>{evidence.total_search_cost}</dd></div>
        {evidence.funnel_search_cost?.status === "complete" && <div><dt>Trial count</dt><dd>{evidence.funnel_search_cost.trial_count ?? "Unavailable"}</dd></div>}
      </dl>
      {evidence.funnel_search_cost && <FunnelSearchCost cost={evidence.funnel_search_cost} />}
    </section>
  );
}

function TechnicalEvidence({ dossier }: { dossier: CandidateDossierResponse }) {
  if (!dossier.professional_evidence) return null;
  const evidence = dossier.professional_evidence;
  return (
    <details className="technical-evidence">
      <summary>Technical evidence and lineage</summary>
      <section>
        <h3>Staged search cost</h3>
        <ul>{Object.entries(evidence.staged_search.categories).map(([key, count]) => (
          <li key={key}>{displayEnum(key)}: {count}</li>
        ))}</ul>
        <h4>Validation executions</h4>
        <ul>{Object.entries(evidence.staged_search.validation_counts).map(([key, count]) => (
          <li key={key}>{displayEnum(key)}: {count}</li>
        ))}</ul>
        <h4>Staged evidence roots</h4>
        <dl>{Object.entries(evidence.staged_search.roots).map(([key, root]) => (
          <div key={key}><dt>{displayEnum(key)}</dt><dd>{root ? <code>{root}</code> : "Unavailable"}</dd></div>
        ))}</dl>
        {evidence.profile && <>
          <h3>Execution profile</h3>
          <p>Profile {evidence.profile.profile_id} · Model {evidence.profile.model}</p>
          <p>{String((evidence.profile.fields.terminal_id as { value?: unknown } | undefined)?.value ?? "Terminal unavailable")}</p>
          <code>{evidence.profile.profile_sha256}</code>
        </>}
        {evidence.causality && <p>
          <strong>Causal evidence:</strong> record {evidence.causality.record_id} · {evidence.causality.status} · <code>{evidence.causality.sha256}</code>
        </p>}
        {evidence.true_walk_forward && <p>
          <strong>True walk-forward:</strong> record {evidence.true_walk_forward.record_id} · {evidence.true_walk_forward.status} · <code>{evidence.true_walk_forward.sha256}</code>
        </p>}
        {evidence.summary_lineage_sha256 && <p><strong>Summary lineage:</strong> <code>{evidence.summary_lineage_sha256}</code></p>}
        <h3>Authenticated attempts</h3>
        {evidence.attempts.length === 0 ? <p>No professional attempts are persisted.</p> : <ul>{evidence.attempts.map((attempt) => <li key={attempt.attempt_id}>
          <strong>{attempt.attempt_id}</strong> · {attempt.stage} · {attempt.state} · evidence {attempt.evidence_valid ? "verified" : "inconclusive"}
        </li>)}</ul>}
        <h3>Walk-forward checkpoints</h3>
        {evidence.walk_forward_checkpoints.length === 0 ? <p>No walk-forward checkpoints are persisted.</p> : <ul>{evidence.walk_forward_checkpoints.map((checkpoint) => <li key={`${checkpoint.kind}-${checkpoint.fold_index}-${checkpoint.ordinal}`}>
          {checkpoint.kind} fold {checkpoint.fold_index} ordinal {checkpoint.ordinal}
        </li>)}</ul>}
      </section>
    </details>
  );
}

export function EvaluationDossier({ dossier }: { dossier: CandidateDossierResponse }) {
  const visualization = useMonteCarloVisualization(dossier.candidate.candidate_id);
  const professionalSummary = dossier.professional_summary;
  const [trialPage, setTrialPage] = useState(0);
  const trialPageCount = Math.max(1, Math.ceil(dossier.optimization_trials.length / 25));
  const currentTrialPage = Math.min(trialPage, trialPageCount - 1);
  const trialStart = currentTrialPage * 25;
  const visibleTrials = dossier.optimization_trials.slice(trialStart, trialStart + 25);
  useEffect(() => {
    setTrialPage(0);
  }, [dossier.optimization_trials]);
  return (
    <article className="candidate-dossier">
      <header className="dossier-outcome">
        <h2>{dossier.candidate.candidate_id}</h2>
        <p><strong>Outcome:</strong> {outcomeLabel(dossier.candidate.state === "CANDIDATE_POSITIVE_INCONCLUSIVE" ? dossier.candidate.state : dossier.outcome, dossier.oos_outcome ?? dossier.candidate.oos_outcome)}</p>
        <Reason reason={dossier.outcome_reason} label />
        <OosEvidence positive={dossier.candidate.state === "CANDIDATE_POSITIVE_INCONCLUSIVE" || dossier.outcome === "CANDIDATE_POSITIVE_INCONCLUSIVE"} outcome={dossier.oos_outcome ?? dossier.candidate.oos_outcome} advisory={dossier.oos_sample_advisory ?? dossier.candidate.oos_sample_advisory} />
        {dossier.design ? (
          <>
            <p>Campaign: <Link to={`/campaigns/${encodeURIComponent(dossier.design.campaign_id)}`}>{dossier.design.campaign_id}</Link></p>
            <p>Design: <Link to={`/designs/${encodeURIComponent(dossier.design.design_id)}`}>{dossier.design.design_id}</Link></p>
          </>
        ) : <p>Design lineage unavailable for this legacy candidate.</p>}
      </header>

      {professionalSummary && <section className="decision-summary">
        <h2>Decision summary</h2>
        <p><strong>Professional evidence:</strong> {professionalSummary.status}</p>
        <dl>{(["profile_conformance", "statistical_sufficiency", "causality", "true_walk_forward", "reproducibility"] as const).map((field) => <div key={field}><dt>{displayEnum(field)}</dt><dd>{professionalSummary[field]}</dd></div>)}</dl>
        {professionalSummary.blockers.length > 0 && <><h3>Blockers</h3><ul>{professionalSummary.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}</ul></>}
      </section>}

      <aside className="analytical-limitations">
        <h2>Analytical limitations</h2>
        {dossier.limitations.map((limitation) => (
          <section key={limitation.key}>
            <h3>{limitation.title}</h3><p>{limitation.explanation}</p>
          </section>
        ))}
      </aside>

      <EvidenceOverview dossier={dossier} />
      <TrueWalkForwardResult dossier={dossier} />

      {/* Additive: a dossier served without the retained-extension read model renders
          exactly as it did before, and never invents a role table. */}
      {dossier.role_snapshots && <RoleSnapshot snapshots={dossier.role_snapshots} />}

      <section>
        <h3>Evaluation timeline</h3>
        <ol>
          {dossier.timeline.map((stage) => (
            <li key={stage.key}>
              <h4>{stage.label}: {displayEnum(stage.status)}</h4>
              {stage.reason ? <Reason reason={stage.reason} /> : <p>No reason was persisted.</p>}
              <p><small>Source: {stage.source}{stage.occurred_at_utc ? ` · ${stage.occurred_at_utc}` : ""}</small></p>
              {stage.key === "monte_carlo" && <MonteCarloDrawdownChart stage={stage} />}
              {stage.key === "monte_carlo" && <MonteCarloVisualizationState state={visualization} />}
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

      <section><h3>Reports</h3><ReportCatalogue slugs={dossier.report_slugs} /></section>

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
        {dossier.optimization_trials.length === 0 ? <p>No optimization trials are persisted.</p> : <>
          <p aria-live="polite">
            Showing {trialStart + 1}{visibleTrials.length > 1 ? `-${trialStart + visibleTrials.length}` : ""} of {dossier.optimization_trials.length} optimization trials.
          </p>
          <div className="optimization-trials-wrap" role="group" tabIndex={0} aria-label="Optimization trials">
            <table className="optimization-trials-table">
              <caption className="table-caption-hidden">Optimization trials</caption>
              <thead><tr><th scope="col">Pass</th><th scope="col">Ordinal</th><th scope="col">Verdict</th><th scope="col">Parameters</th><th scope="col">Receipt</th></tr></thead>
              <tbody>{visibleTrials.map((trial) => <tr key={`${trial.pass_number}-${trial.ordinal}`}>
                <td>{trial.pass_number}</td><td>{trial.ordinal}</td><td>{trial.verdict}</td>
                <td><code>{JSON.stringify(trial.parameters)}</code></td><td><code>{trial.tester_receipt_sha256}</code></td>
              </tr>)}</tbody>
            </table>
          </div>
          <div className="optimization-trials-pagination">
            <button type="button" onClick={() => setTrialPage((page) => Math.max(0, page - 1))} disabled={currentTrialPage === 0}>Previous optimization trials page</button>
            <span>Page {currentTrialPage + 1} of {trialPageCount}</span>
            <button type="button" onClick={() => setTrialPage((page) => Math.min(trialPageCount - 1, page + 1))} disabled={currentTrialPage >= trialPageCount - 1}>Next optimization trials page</button>
          </div>
        </>}
      </section>

      <TechnicalEvidence dossier={dossier} />
    </article>
  );
}
