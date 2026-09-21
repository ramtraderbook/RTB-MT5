import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FinalResultDetailPage } from "./FinalResultDetailPage";

const result = { candidate_id: "cand", campaign_id: "camp", verdict: "rejected", completion: "complete", evidence_integrity: "inconclusive", final_oos_recorded_at_utc: "2026-01-01", strategy_id: "design", strategy_version: 2, symbol: "EURUSD", timeframe: "H1", total_net_profit: -15, profit_factor: null, return_to_max_drawdown: null, max_drawdown: null, max_drawdown_percent: null, total_trades: 3, final_oos_metrics: null, artifacts: { approved_package: { available: false }, final_oos_metrics: { available: false } } };
const dossier = { candidate: { candidate_id: "cand", id: 1, campaign_id: 1, state: "CANDIDATE_REJECTED", params: {}, lineage_strategy_id: null, generation: 1, optimization_passes: 0, parameter_count: 0, complexity_score: 0, created_at_utc: "now" }, outcome: "CANDIDATE_REJECTED", outcome_reason: "oos failed", timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [], screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null, optimization_trials: [] };

describe("FinalResultDetailPage", () => {
  it("reuses the candidate dossier and distinguishes unavailable rejected packages", async () => {
    vi.stubGlobal("fetch", async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : result), { status: 200 }));
    render(<MemoryRouter initialEntries={["/final-results/cand"]}><Routes><Route path="/final-results/:candidateId" element={<FinalResultDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("Recorded final evaluation")).toBeInTheDocument();
    expect(screen.getByText("Approved package").parentElement).toHaveTextContent("Unavailable");
    expect(screen.getByText("Evaluation dossier")).toBeInTheDocument();
  });
});
