import { afterEach, describe, expect, it, vi } from "vitest";
import { getCandidateDossier } from "./candidates";
import { isCandidateDossierResponse } from "./guards";
import { candidateDetailResponse, candidateResponse } from "../test/fixtures";

const valid = {
  candidate: candidateResponse(),
  outcome: "GENERATED",
  outcome_reason: "minted",
  timeline: [{ key: "optimization", status: "unavailable", label: "Optimization", reason: "No evidence", occurred_at_utc: null, source: "persisted_evidence", metrics: [{ label: "Profit factor", value: null, unit: null, provenance: "oos_results", unavailable_reason: "Not reached" }], thresholds: [] }],
  optimization_attempts: [],
  design: null,
  report_slugs: ["cand-5"],
  limitations: [{ key: "balance_not_equity", title: "Balance", explanation: "Not equity" }],
  professional_summary: null,
  professional_evidence: null,
  screening: null,
  funnel_calibration: null,
  optimization_trials: [],
};

afterEach(() => vi.unstubAllGlobals());

describe("dossier contracts", () => {
  it("accepts explicit nullable evidence and rejects malformed enums", () => {
    expect(isCandidateDossierResponse(valid)).toBe(true);
    expect(isCandidateDossierResponse({ ...valid, timeline: [{ ...valid.timeline[0], status: "maybe" }] })).toBe(false);
    expect(isCandidateDossierResponse({ ...valid, timeline: [{ ...valid.timeline[0], metrics: [{ ...valid.timeline[0].metrics[0], provenance: "" }] }] })).toBe(false);
    expect(isCandidateDossierResponse({ ...valid, limitations: [{ ...valid.limitations[0], key: "unknown" }] })).toBe(false);
  });

  it("falls back only when the dossier route returns 404", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Not found" }), { status: 404, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify(candidateDetailResponse({ state: "IDEA" })), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    const result = await getCandidateDossier("cand-5");
    expect(result.kind).toBe("ok");
    if (result.kind === "ok") {
      expect(result.data.timeline.map((stage) => stage.key)).toEqual([
        "generation", "compilation", "smoke", "in_sample", "optimization", "walk_forward", "sensitivity", "monte_carlo", "oos", "approval",
      ]);
      expect(result.data.timeline[0].status).toBe("inconclusive");
      expect(result.data.timeline.at(-1)?.status).toBe("unavailable");
    }
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("translates every populated legacy gate into domain-readable evidence", async () => {
    const legacy = candidateDetailResponse({
      state: "MONTE_CARLO_PASSED",
      optimization_result: { id: 1, candidate_id: 5, pass_number: 2, base_params: { period: 14 }, grid_points: [{ period: 10 }, { period: 20 }], grid_metrics: [{ net_profit: 12 }, { net_profit: 42 }], scores: [1, 2], objective_name: "net_profit", best_index: 1, best_params: { period: 20 }, best_score: 42, evaluation_from_utc: "a", evaluation_to_utc: "b", passed: true, recorded_at_utc: "t1" },
      oos_result: { id: 2, campaign_id: 1, candidate_id: 5, backtest_id: 8, passed: true, metrics: { total_net_profit: 30, profit_factor: 1.4 }, recorded_at_utc: "t2" },
      walk_forward_result: { id: 3, candidate_id: 5, fold_windows: [{ start: "a", end: "b" }], fold_metrics: [{ net_profit: 20 }, { net_profit: -5 }], profitable_fold_fraction: 0.5, max_fold_profit_share: 0.8, passed: true, recorded_at_utc: "t3" },
      sensitivity_result: { id: 4, candidate_id: 5, base_params: { period: 14 }, grid_points: [{ period: 12 }], grid_metrics: [{ net_profit: 45 }], robust_point_fraction: 0.75, baseline_net_profit: 55, evaluation_from_utc: "a", evaluation_to_utc: "b", passed: true, recorded_at_utc: "t4" },
      monte_carlo_result: { id: 5, candidate_id: 5, backtest_id: 8, passed: true, real_max_drawdown: 18, result: { dd_p90: 25, risk_of_ruin: 0.01, confidence: { lower: 0.8 } }, recorded_at_utc: "t5" },
    });
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Not found" }), { status: 404, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify(legacy), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await getCandidateDossier("cand-5");
    expect(result.kind).toBe("ok");
    if (result.kind === "ok") {
      const stages = Object.fromEntries(result.data.timeline.map((stage) => [stage.key, stage]));
      expect(stages.optimization.metrics.map((metric) => metric.value)).toContain(42);
      expect(stages.oos.metrics.map((metric) => metric.value)).toContain(1.4);
      expect(stages.walk_forward.metrics.map((metric) => metric.value)).toContain(15);
      expect(stages.sensitivity.metrics.map((metric) => metric.value)).toContain(55);
      expect(stages.monte_carlo.metrics.map((metric) => metric.value)).toEqual(expect.arrayContaining([18, 25, 0.01]));
      expect(stages.optimization.metrics.map((metric) => metric.provenance)).toEqual(expect.arrayContaining([
        "legacy.optimization_result.base_params.period",
        "legacy.optimization_result.grid_points[1].period",
        "legacy.optimization_result.grid_metrics[1].net_profit",
        "legacy.optimization_result.scores[1]",
        "legacy.optimization_result.evaluation_from_utc",
      ]));
      expect(stages.walk_forward.metrics.map((metric) => metric.provenance)).toContain("legacy.walk_forward_result.fold_windows[0].start");
      expect(stages.sensitivity.metrics.map((metric) => metric.provenance)).toEqual(expect.arrayContaining([
        "legacy.sensitivity_result.base_params.period",
        "legacy.sensitivity_result.grid_points[0].period",
        "legacy.sensitivity_result.grid_metrics[0].net_profit",
        "legacy.sensitivity_result.evaluation_to_utc",
      ]));
      expect(stages.monte_carlo.metrics.map((metric) => metric.provenance)).toContain("legacy.monte_carlo_result.result.confidence.lower");
      // T8: the legacy endpoint carries no pinned rule, so the fallback keeps dd_p90 as a
      // recorded metric only and never claims which criterion was enforced.
      expect(stages.monte_carlo.thresholds).toEqual([]);
      expect(stages.monte_carlo.metrics.find((metric) => metric.provenance === "legacy.monte_carlo_result.result.dd_p90")?.value).toBe(25);
      expect(result.data.optimization_attempts[0].top_observed_parameters[0].value).toBe(20);
    }
  });

  it("does not mask malformed dossier payloads with the legacy endpoint", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ outcome: "bad" }), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await getCandidateDossier("cand-5")).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
