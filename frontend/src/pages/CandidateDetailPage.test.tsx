import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { CandidateDetailPage } from "./CandidateDetailPage";
import { mockFetch } from "../test/mockFetch";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/candidates/cand-5"]}>
      <Routes>
        <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const fullCandidate = {
  id: 5,
  campaign_id: 1,
  candidate_id: "cand-5",
  state: "APPROVED_FOR_DEMO",
  params: { fast_ma: 10 },
  lineage_strategy_id: null,
  generation: 0,
  optimization_passes: 1,
  parameter_count: 2,
  complexity_score: 1.5,
  created_at_utc: "2026-01-01T00:00:00Z",
  oos_result: { id: 1, campaign_id: 1, candidate_id: 5, backtest_id: 1, passed: true, metrics: { sharpe: 1.1 }, recorded_at_utc: "2026-01-01T00:00:00Z" },
  walk_forward_result: { id: 1, candidate_id: 5, fold_windows: [], fold_metrics: [], profitable_fold_fraction: 0.8, max_fold_profit_share: 0.3, passed: true, recorded_at_utc: "2026-01-01T00:00:00Z" },
  sensitivity_result: { id: 1, candidate_id: 5, base_params: {}, grid_points: [], grid_metrics: [], robust_point_fraction: 0.9, baseline_net_profit: 100, evaluation_from_utc: "2026-01-01T00:00:00Z", evaluation_to_utc: "2026-01-02T00:00:00Z", passed: true, recorded_at_utc: "2026-01-01T00:00:00Z" },
  monte_carlo_result: null,
};

describe("CandidateDetailPage", () => {
  it("renders a partial evidence chain: 3 populated blocks, 1 marked not reached", async () => {
    mockFetch(200, fullCandidate);
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "OOS result" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Walk-forward result" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sensitivity result" })).toBeInTheDocument();

    const monteCarloSection = screen.getByRole("heading", { name: "Monte Carlo result" }).closest("section");
    expect(monteCarloSection).toHaveTextContent("not reached");
  });

  it("pre-fills the audit link with the numeric row id, not the string candidateId", async () => {
    mockFetch(200, fullCandidate);
    renderPage();
    const link = await screen.findByRole("link", { name: "Run audit" });
    expect(link).toHaveAttribute("href", "/audits/run?candidate_id=5");
  });

  it("shows a not-found error for an unknown candidate id", async () => {
    mockFetch(404, { detail: "candidate_id 'cand-5' not found", error: "KeyError" });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });

  it("marks all 4 evidence blocks as not reached when every evidence result is null", async () => {
    mockFetch(200, {
      ...fullCandidate,
      oos_result: null,
      walk_forward_result: null,
      sensitivity_result: null,
      monte_carlo_result: null,
    });
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    for (const title of [
      "OOS result",
      "Walk-forward result",
      "Sensitivity result",
      "Monte Carlo result",
    ]) {
      const section = screen.getByRole("heading", { name: title }).closest("section");
      expect(section).toHaveTextContent("not reached");
    }
  });
});
