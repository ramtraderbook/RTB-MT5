import { useEffect, useRef, useState } from "react";
import { Link, Route, Routes, useParams } from "react-router-dom";
import { getCampaign, getCampaignCandidates, getCampaigns } from "../api/campaigns";
import { getCandidateDossier } from "../api/candidates";
import { apiHref, type ApiResult } from "../api/client";
import type { CandidateDossierResponse, CandidateResponse, CampaignResponse } from "../api/types";
import { EvaluationDossier } from "../components/EvaluationDossier";
import { OosEvidence, outcomeLabel } from "../components/OosEvidence";
import { ResultsStageTimeline } from "../components/ResultsStageTimeline";
import { DesignDetailPage } from "./DesignDetailPage";
import { FinalResultsPage } from "./FinalResultsPage";
import { FinalResultDetailPage } from "./FinalResultDetailPage";
import type { ReadOnlyResultsSource } from "../api/resultsSource";

function outcomeText(value: string) {
  if (value === "CANDIDATE_POSITIVE_INCONCLUSIVE") return "Positivo no concluyente";
  if (value === "APPROVED_FOR_DEMO") return "Approved for demo";
  return value.replaceAll("_", " ");
}

function useLoaded<T>(key: string, load: () => Promise<ApiResult<T>>) {
  const [result, setResult] = useState<ApiResult<T> | null>(null);
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    let active = true;
    void loadRef.current().then((value) => active && setResult(value));
    return () => { active = false; };
  }, [key]);
  return result;
}

function ViewerHeader({ source }: { source: ReadOnlyResultsSource }) {
  return <><Banner source={source} /><nav aria-label="Results viewer navigation">
    <Link to="/">Campaign history</Link> · {source.campaign_id !== null && <><Link to={`/campaigns/${encodeURIComponent(source.campaign_id)}`}>Selected campaign</Link> · </>}<Link to="/final-results">Final results</Link> · <a href={apiHref("/reports/index.html")} target="_blank" rel="noreferrer">Reports index</a>
  </nav></>;
}

function Banner({ source }: { source: ReadOnlyResultsSource }) {
  return <aside className="results-source-banner">
    <strong>Read-only results viewer</strong> · Source: {source.source_id} · Campaign: {source.campaign_id ?? "Unavailable"}
    <br />Database: {source.database_path} · Reports: {source.reports_root} · Schema: {source.schema_version}
  </aside>;
}

function CampaignList({ source }: { source: ReadOnlyResultsSource }) {
  const campaigns = useLoaded("campaigns", () => getCampaigns());
  if (campaigns?.kind !== "ok") return <p>{campaigns ? "Campaign history is unavailable." : "Loading campaign history…"}</p>;
  return <section><ViewerHeader source={source} /><h2>Campaign history</h2><ul>{campaigns.data.map((campaign) => <li key={campaign.campaign_id}><Link to={`/campaigns/${encodeURIComponent(campaign.campaign_id)}`}>{campaign.campaign_id}</Link> — {campaign.oos_outcome?.positive_inconclusive ? outcomeLabel(campaign.state, campaign.oos_outcome) : outcomeText(campaign.state)}<OosEvidence outcome={campaign.oos_outcome} advisory={campaign.oos_sample_advisory} /></li>)}</ul><a href={apiHref("/reports/index.html")} target="_blank" rel="noreferrer">Reports index</a></section>;
}

function CampaignDetail({ source }: { source: ReadOnlyResultsSource }) {
  const { campaignId = "" } = useParams();
  const campaign = useLoaded(`campaign:${campaignId}`, () => getCampaign(campaignId));
  const candidates = useLoaded(`candidates:${campaignId}`, () => getCampaignCandidates(campaignId));
  if (campaign?.kind !== "ok" || candidates?.kind !== "ok") return <p>Persisted campaign is unavailable.</p>;
  const value: CampaignResponse = campaign.data;
  return <section><ViewerHeader source={source} /><h2>{value.campaign_id}</h2><p>Outcome: {value.oos_outcome?.positive_inconclusive ? outcomeLabel(value.state, value.oos_outcome) : outcomeText(value.state)}</p><OosEvidence outcome={value.oos_outcome} advisory={value.oos_sample_advisory} /><p>Development: {value.train_start_utc} → {value.train_end_utc}; OOS: {value.oos_start_utc} → {value.oos_end_utc}.</p><h3>Candidates</h3><ul>{candidates.data.map((candidate: CandidateResponse) => <li key={candidate.candidate_id}><Link to={`/candidates/${encodeURIComponent(candidate.candidate_id)}`}>{candidate.candidate_id}</Link> — {candidate.oos_outcome?.positive_inconclusive ? outcomeLabel(candidate.state, candidate.oos_outcome) : outcomeText(candidate.state)}<OosEvidence positive={candidate.state === "CANDIDATE_POSITIVE_INCONCLUSIVE"} outcome={candidate.oos_outcome} advisory={candidate.oos_sample_advisory} /></li>)}</ul></section>;
}

export function InterpretationFor(
  outcome: string,
  stages: CandidateDossierResponse["timeline"],
  outcomeReason?: string | null,
): string {
  const economicStages = new Set(["in_sample", "optimization", "walk_forward", "sensitivity", "monte_carlo", "oos"]);
  const requiredEconomicEvidenceStages = new Set(["in_sample", "optimization", "walk_forward", "sensitivity", "monte_carlo", "oos"]);
  const preparationStages = new Set(["generation", "compile", "compilation", "static", "smoke", "semantic"]);
  const isTechnicalReason = (reason?: string | null) =>
    /\b(?:technical|infrastructure|lost|exception|failed[-_ ]drive)\b/i.test(reason ?? "");
  const failedEconomicGate = stages.some(
    (stage) => stage.status === "failed" && economicStages.has(stage.key) && !isTechnicalReason(stage.reason),
  );
  const technicalEvidence = [outcomeReason, ...stages.map((stage) => stage.reason)]
    .some(isTechnicalReason);
  const enteredEconomicPipeline = stages.some(
    (stage) => economicStages.has(stage.key) && ["passed", "failed", "inconclusive"].includes(stage.status),
  );
  const unavailableRequiredEconomicEvidence = stages.some(
    (stage) => stage.status === "unavailable" && requiredEconomicEvidenceStages.has(stage.key),
  );
  const insufficientEvidence = outcome === "INCONCLUSIVE"
    || stages.some((stage) => stage.status === "inconclusive")
    || [outcomeReason, ...stages.map((stage) => stage.reason)]
      .some((reason) => /\b(?:insufficient|inconclusive)\b/i.test(reason ?? ""))
    || (enteredEconomicPipeline && unavailableRequiredEconomicEvidence);

  if (outcome === "CANDIDATE_POSITIVE_INCONCLUSIVE") {
    return "Positivo no concluyente";
  }
  if (outcome === "APPROVED_FOR_DEMO") {
    return "Approved for demo: the persisted candidate outcome is APPROVED_FOR_DEMO.";
  }
  if (failedEconomicGate) {
    return "Economic gate rejection: persisted gate evidence failed; this is not an infrastructure or software failure.";
  }
  if (stages.some((stage) => stage.status === "failed" && preparationStages.has(stage.key))) {
    return "Preparation or authoring failure: persisted generation, compilation, static, smoke, or semantic evidence failed before pipeline measurement.";
  }
  if (technicalEvidence) {
    return "Pipeline technical failure: persisted technical, infrastructure, lost, exception, or failed-drive evidence stopped measurement; this is not an economic gate rejection.";
  }
  if (insufficientEvidence) {
    return "Insufficient or inconclusive evidence: persisted evidence does not support approval or an economic gate rejection.";
  }
  if (stages.some((stage) => stage.status === "not_reached")) {
    return "Later pipeline stages were not executed: no terminal economic gate rejection or approval is persisted.";
  }
  return "Outcome evidence is unavailable or non-terminal; no economic rejection is inferred.";
}

function CandidateDetail({ source }: { source: ReadOnlyResultsSource }) {
  const { candidateId = "" } = useParams();
  const dossier = useLoaded(`candidate:${candidateId}`, () => getCandidateDossier(candidateId));
  if (dossier?.kind !== "ok") return <p>{dossier ? "Candidate evidence is unavailable." : "Loading candidate evidence…"}</p>;
  const value: CandidateDossierResponse = dossier.data;
  const fidelity = value.professional_evidence?.profile?.model;
  const interpretation = InterpretationFor(value.oos_outcome?.positive_inconclusive || value.candidate.oos_outcome?.positive_inconclusive || value.candidate.state === "CANDIDATE_POSITIVE_INCONCLUSIVE" ? "CANDIDATE_POSITIVE_INCONCLUSIVE" : value.outcome, value.timeline, value.outcome_reason);
  return <section><ViewerHeader source={source} /><h2>Result interpretation</h2><p><strong>Raw outcome:</strong> {value.outcome}</p><p><strong>Raw reason:</strong> {value.outcome_reason || "Unavailable"}</p><p>{interpretation}</p>{fidelity === undefined ? <p>Professional model fidelity: unavailable.</p> : <p>Professional model fidelity: Model {fidelity}.</p>}<ResultsStageTimeline stages={value.timeline} /><EvaluationDossier dossier={value} /></section>;
}

function DesignDetail({ source }: { source: ReadOnlyResultsSource }) {
  return <section><ViewerHeader source={source} /><DesignDetailPage /></section>;
}

export function ResultsViewerPage({ source }: { source: ReadOnlyResultsSource }) {
  return <main className="results-viewer"><Routes>
    <Route path="/" element={<CampaignList source={source} />} />
    <Route path="/campaigns/:campaignId" element={<CampaignDetail source={source} />} />
    <Route path="/candidates/:candidateId" element={<CandidateDetail source={source} />} />
    <Route path="/designs/:designId" element={<DesignDetail source={source} />} />
    <Route path="/final-results" element={<><ViewerHeader source={source} /><FinalResultsPage /></>} />
    <Route path="/final-results/:sourceId/:candidateId" element={<><ViewerHeader source={source} /><FinalResultDetailPage /></>} />
    <Route path="/final-results/:candidateId" element={<><ViewerHeader source={source} /><FinalResultDetailPage /></>} />
    <Route path="*" element={<CampaignList source={source} />} />
  </Routes></main>;
}
