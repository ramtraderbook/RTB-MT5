import { apiFetch, type ApiResult } from "./client";
import { isCandidateDetailResponse, isCandidateDossierResponse, isMonteCarloVisualizationResponse } from "./guards";
import type {
  CandidateDetailResponse,
  CandidateDossierResponse,
  MetricProjection,
  MonteCarloVisualizationResponse,
  StageProjection,
} from "./types";

/** `candidateId` is the STRING business id (`Candidate.candidate_id`),
 * used to navigate `GET /candidates/{id}` — distinct from the NUMERIC
 * row id (`CandidateResponse.id`) the audit-trigger form submits as
 * `AuditRunRequest.candidate_id` (design decision "Candidate IDs"). */
export function getCandidate(candidateId: string): Promise<ApiResult<CandidateDetailResponse>> {
  return apiFetch<CandidateDetailResponse>(
    `/candidates/${encodeURIComponent(candidateId)}`,
    undefined,
    isCandidateDetailResponse,
  );
}

export function getMonteCarloVisualization(
  candidateId: string,
): Promise<ApiResult<MonteCarloVisualizationResponse>> {
  return apiFetch(
    `/candidates/${encodeURIComponent(candidateId)}/monte-carlo-visualization`,
    undefined,
    isMonteCarloVisualizationResponse,
  );
}

const LEGACY_STAGES = [
  "generation",
  "compilation",
  "smoke",
  "in_sample",
  "optimization",
  "walk_forward",
  "sensitivity",
  "monte_carlo",
  "oos",
  "approval",
];

const METRIC_LABELS: Record<string, string> = {
  total_net_profit: "Net profit",
  profit_factor: "Profit factor",
  max_drawdown: "Maximum drawdown",
  real_max_drawdown: "Observed maximum drawdown",
  total_trades: "Trades",
  profitable_fold_fraction: "Profitable folds",
  max_fold_profit_share: "Largest fold profit share",
  robust_point_fraction: "Robust neighboring points",
  baseline_net_profit: "Baseline net profit",
  dd_p90: "90th percentile simulated drawdown",
};

function legacyMetrics(payload: Record<string, unknown>, source: string): MetricProjection[] {
  return Object.entries(payload)
    .filter((entry): entry is [string, string | number | boolean | null] =>
      entry[1] === null || ["string", "number", "boolean"].includes(typeof entry[1]))
    .map(([key, value]) => ({
      label: METRIC_LABELS[key] ?? key.replaceAll("_", " "),
      value,
      unit: null,
      provenance: `${source}.${key}`,
      unavailable_reason: null,
    }));
}

function legacyEvidenceMetrics(value: unknown, label: string, source: string): MetricProjection[] {
  if (Array.isArray(value)) {
    return [
      { label: `${label} item count`, value: value.length, unit: "items", provenance: `${source}.__count`, unavailable_reason: null },
      ...value.flatMap((child, index) => legacyEvidenceMetrics(child, `${label} · item ${index + 1}`, `${source}[${index}]`)),
    ];
  }
  if (typeof value === "object" && value !== null) {
    const entries = Object.entries(value);
    return [
      { label: `${label} item count`, value: entries.length, unit: "items", provenance: `${source}.__count`, unavailable_reason: null },
      ...entries.flatMap(([key, child]) => legacyEvidenceMetrics(child, `${label} · ${key.replaceAll("_", " ")}`, `${source}.${key}`)),
    ];
  }
  if (value === null || ["string", "number", "boolean"].includes(typeof value)) {
    return [{ label, value: value as string | number | boolean | null, unit: null, provenance: source, unavailable_reason: null }];
  }
  return [];
}

function legacyEvidence(candidate: CandidateDetailResponse): Partial<Record<string, {
  passed: boolean;
  occurredAt: string;
  metrics: MetricProjection[];
}>> {
  const evidence: ReturnType<typeof legacyEvidence> = {};
  if (candidate.optimization_result) {
    const value = candidate.optimization_result;
    evidence.optimization = {
      passed: value.passed,
      occurredAt: value.recorded_at_utc,
      metrics: legacyMetrics({
        objective_name: value.objective_name,
        top_observed_score: value.best_score,
        grid_points_evaluated: value.grid_points.length,
      }, "legacy.optimization_result")
        .concat(legacyEvidenceMetrics(value.base_params, "Base parameters", "legacy.optimization_result.base_params"))
        .concat(legacyEvidenceMetrics(value.grid_points, "Grid points", "legacy.optimization_result.grid_points"))
        .concat(legacyEvidenceMetrics(value.grid_metrics, "Grid metrics", "legacy.optimization_result.grid_metrics"))
        .concat(legacyEvidenceMetrics(value.scores, "Objective scores", "legacy.optimization_result.scores"))
        .concat(legacyMetrics({ evaluation_from_utc: value.evaluation_from_utc, evaluation_to_utc: value.evaluation_to_utc }, "legacy.optimization_result")),
    };
  }
  if (candidate.oos_result) {
    const value = candidate.oos_result;
    evidence.oos = { passed: value.passed, occurredAt: value.recorded_at_utc, metrics: legacyMetrics(value.metrics, "legacy.oos_result.metrics") };
  }
  if (candidate.walk_forward_result) {
    const value = candidate.walk_forward_result;
    const netProfit = value.fold_metrics.reduce<number>((sum, item) =>
      typeof item === "object" && item !== null && typeof (item as Record<string, unknown>).net_profit === "number"
        ? sum + ((item as Record<string, unknown>).net_profit as number)
        : sum, 0);
    evidence.walk_forward = {
      passed: value.passed,
      occurredAt: value.recorded_at_utc,
      metrics: legacyMetrics({ profitable_fold_fraction: value.profitable_fold_fraction, max_fold_profit_share: value.max_fold_profit_share, total_net_profit: netProfit }, "legacy.walk_forward_result")
        .concat(legacyEvidenceMetrics(value.fold_windows, "Fold windows", "legacy.walk_forward_result.fold_windows"))
        .concat(legacyEvidenceMetrics(value.fold_metrics, "Individual fold metrics", "legacy.walk_forward_result.fold_metrics")),
    };
  }
  if (candidate.sensitivity_result) {
    const value = candidate.sensitivity_result;
    evidence.sensitivity = {
      passed: value.passed,
      occurredAt: value.recorded_at_utc,
      metrics: legacyMetrics({ robust_point_fraction: value.robust_point_fraction, baseline_net_profit: value.baseline_net_profit, evaluation_from_utc: value.evaluation_from_utc, evaluation_to_utc: value.evaluation_to_utc }, "legacy.sensitivity_result")
        .concat(legacyEvidenceMetrics(value.base_params, "Base parameters", "legacy.sensitivity_result.base_params"))
        .concat(legacyEvidenceMetrics(value.grid_points, "Sensitivity grid points", "legacy.sensitivity_result.grid_points"))
        .concat(legacyEvidenceMetrics(value.grid_metrics, "Per-point sensitivity metrics", "legacy.sensitivity_result.grid_metrics")),
    };
  }
  if (candidate.monte_carlo_result) {
    const value = candidate.monte_carlo_result;
    evidence.monte_carlo = {
      passed: value.passed,
      occurredAt: value.recorded_at_utc,
      metrics: legacyMetrics({ real_max_drawdown: value.real_max_drawdown }, "legacy.monte_carlo_result")
        .concat(legacyEvidenceMetrics(value.result, "Simulation summary", "legacy.monte_carlo_result.result")),
    };
  }
  return evidence;
}

function legacyDossier(candidate: CandidateDetailResponse): CandidateDossierResponse {
  const evidence = legacyEvidence(candidate);
  const legacyDdP90 = candidate.monte_carlo_result?.result.dd_p90;
  let stopped = false;
  const timeline: StageProjection[] = LEGACY_STAGES.map((key) => {
    const persisted = evidence[key];
    const status = persisted
      ? persisted.passed ? "passed" : "failed"
      : stopped ? "not_reached"
        : key === "generation" && candidate.state === "IDEA" ? "inconclusive"
          : key === "approval" && candidate.state === "APPROVED_FOR_DEMO" ? "passed"
            : "unavailable";
    if (persisted && !persisted.passed) stopped = true;
    return ({
    key,
    status,
    label: key.replaceAll("_", " "),
    reason: persisted
      ? `Legacy ${key.replaceAll("_", " ")} evidence records a ${persisted.passed ? "pass" : "failure"}.`
      : status === "not_reached"
        ? "A prior legacy gate failed; no later-stage evidence was persisted."
        : key === "generation" && candidate.state === "IDEA"
      ? "Legacy candidate remains at IDEA; generation has no terminal outcome."
      : key === "approval" && candidate.state === "APPROVED_FOR_DEMO"
        ? "Legacy candidate state records demo approval."
        : "The dossier endpoint is unavailable; this legacy response cannot prove a stage verdict.",
    occurred_at_utc: persisted?.occurredAt ?? null,
    source: "legacy_candidate_detail",
    metrics: persisted?.metrics ?? [],
    thresholds: key === "monte_carlo" && typeof legacyDdP90 === "number"
      ? [{ label: "Enforced: observed maximum drawdown ≤ simulated dd_p90", value: legacyDdP90, unit: "account currency" }]
      : [],
    });
  });
  const optimization = candidate.optimization_result;
  return {
    candidate,
    outcome: candidate.state,
    outcome_reason: "Legacy response: no persisted transition reason was projected.",
    timeline,
    optimization_attempts: optimization ? [{
      pass_number: optimization.pass_number,
      verdict: optimization.passed ? "passed" : "failed",
      objective_name: optimization.objective_name,
      top_observed_score: optimization.best_score,
      top_observed_index: optimization.best_index,
      grid_points_evaluated: optimization.grid_points.length,
      evaluation_from_utc: optimization.evaluation_from_utc,
      evaluation_to_utc: optimization.evaluation_to_utc,
      recorded_at_utc: optimization.recorded_at_utc,
      top_observed_parameters: legacyMetrics(optimization.best_params, "legacy.optimization_result.best_params"),
    }] : [],
    design: null,
    report_slugs: [candidate.candidate_id],
    professional_summary: {
      status: "LEGACY", profile_conformance: "LEGACY", statistical_sufficiency: "LEGACY",
      causality: "LEGACY", true_walk_forward: "LEGACY", reproducibility: "LEGACY",
      blockers: ["Legacy candidate predates professional evidence."],
    },
    professional_evidence: null,
    optimization_trials: [],
    screening: null,
    funnel_calibration: null,
    limitations: [
      {
        key: "balance_not_equity",
        title: "Realized balance is not intratrade equity",
        explanation: "Intratrade equity was not captured and is not synthesized.",
      },
      {
        key: "monte_carlo_summary_only",
        title: "Monte Carlo paths are not persisted",
        explanation: "Persisted percentiles are summaries, not complete simulation paths.",
      },
    ],
  };
}

export async function getCandidateDossier(
  candidateId: string,
  signal?: AbortSignal,
): Promise<ApiResult<CandidateDossierResponse>> {
  const result = await apiFetch<CandidateDossierResponse>(
    `/candidates/${encodeURIComponent(candidateId)}/dossier`,
    signal ? { signal } : undefined,
    isCandidateDossierResponse,
  );
  if (result.kind !== "notFound") return result;
  const legacy = await getCandidate(candidateId);
  return legacy.kind === "ok" ? { kind: "ok", data: legacyDossier(legacy.data) } : legacy;
}
