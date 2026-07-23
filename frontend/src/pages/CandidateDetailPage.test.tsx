import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { CandidateDetailPage, EvidenceBlock } from "./CandidateDetailPage";
import { mockFetch } from "../test/mockFetch";
import { candidateDetailResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/candidates/cand-5"]}>
      <Routes>
        <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const fullCandidate = candidateDetailResponse({
  oos_result: {
    id: 1,
    campaign_id: 1,
    candidate_id: 5,
    backtest_id: 1,
    passed: true,
    metrics: { sharpe: 1.1 },
    recorded_at_utc: "2026-01-01T00:00:00Z",
  },
  walk_forward_result: {
    id: 1,
    candidate_id: 5,
    fold_windows: [],
    fold_metrics: [],
    profitable_fold_fraction: 0.8,
    max_fold_profit_share: 0.3,
    passed: true,
    recorded_at_utc: "2026-01-01T00:00:00Z",
  },
  sensitivity_result: {
    id: 1,
    candidate_id: 5,
    base_params: {},
    grid_points: [],
    grid_metrics: [],
    robust_point_fraction: 0.9,
    baseline_net_profit: 100,
    evaluation_from_utc: "2026-01-01T00:00:00Z",
    evaluation_to_utc: "2026-01-02T00:00:00Z",
    passed: true,
    recorded_at_utc: "2026-01-01T00:00:00Z",
  },
  monte_carlo_result: null,
});

/** `phase-8-round2` R2-F1: the persisted optimization stage the detail
 * page never surfaced — the selected point, its objective score, and the
 * grid the gate actually evaluated. */
const optimizationResult = {
  id: 11,
  candidate_id: 5,
  pass_number: 2,
  base_params: { period: 14 },
  grid_points: [{ period: 14 }, { period: 21 }],
  grid_metrics: [{ net_profit: 10 }, { net_profit: 25 }],
  scores: [0.5, 2.5],
  objective_name: "net_profit_over_max_drawdown",
  best_index: 1,
  best_params: { period: 21 },
  best_score: 7.5,
  evaluation_from_utc: "2026-01-01T00:00:00Z",
  evaluation_to_utc: "2026-06-30T00:00:00Z",
  passed: true,
  recorded_at_utc: "2026-01-01T00:00:00Z",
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

  it("marks all 5 evidence blocks as not reached when every evidence result is null", async () => {
    mockFetch(200, candidateDetailResponse());
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    for (const title of [
      "Optimization result",
      "OOS result",
      "Walk-forward result",
      "Sensitivity result",
      "Monte Carlo result",
    ]) {
      const section = screen.getByRole("heading", { name: title }).closest("section");
      expect(section).toHaveTextContent("not reached");
    }
  });

  // `phase-8-round2` R2-F1: before this change the optimization stage was
  // persisted by the backend but had NO projection and NO block here, so a
  // human auditing an APPROVED_FOR_DEMO candidate saw only the
  // `optimization_passes` count and never the evidence behind it.
  it("renders the optimization evidence block with its selected point, score and grid", async () => {
    mockFetch(200, candidateDetailResponse({ optimization_result: optimizationResult }));
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    const section = screen.getByRole("heading", { name: "Optimization result" }).closest("section");
    expect(section).not.toHaveTextContent("not reached");
    // Scalars land in the key/value table...
    expect(screen.getByRole("row", { name: /pass_number/ })).toHaveTextContent("2");
    expect(screen.getByRole("row", { name: /best_score/ })).toHaveTextContent("7.5");
    expect(screen.getByRole("row", { name: /best_index/ })).toHaveTextContent("1");
    expect(screen.getByRole("row", { name: /objective_name/ })).toHaveTextContent(
      "net_profit_over_max_drawdown",
    );
    // ...and the JSON blobs are shown as-is, like every other block's.
    for (const key of ["base_params", "best_params", "grid_points", "grid_metrics", "scores"]) {
      expect(screen.getByRole("heading", { name: key })).toBeInTheDocument();
    }
  });

  it("marks the optimization block not reached while the other four are populated", async () => {
    mockFetch(200, { ...fullCandidate, monte_carlo_result: null, optimization_result: null });
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    const section = screen.getByRole("heading", { name: "Optimization result" }).closest("section");
    expect(section).toHaveTextContent("not reached");
    expect(
      screen.getByRole("heading", { name: "OOS result" }).closest("section"),
    ).not.toHaveTextContent("not reached");
  });

  it("shows an error banner when the response omits the optimization evidence key", async () => {
    const withoutOptimization: Record<string, unknown> = { ...candidateDetailResponse() };
    delete withoutOptimization.optimization_result;
    mockFetch(200, withoutOptimization);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  // `phase-8-round2`: the fetch-boundary contract guard now rejects a body
  // that OMITS an evidence key, so the page can no longer be driven into
  // this state through the network. The guard is the first line of defense,
  // not the only one — a `null`-only check here used to fall through to
  // `Object.entries(undefined)` and throw, unmounting the entire tree via
  // `AppErrorBoundary`. This is the honest way to prove the second line.
  it("shows an error banner instead of rendering when the response omits an evidence key", async () => {
    const withoutOosResult: Record<string, unknown> = { ...candidateDetailResponse() };
    delete withoutOosResult.oos_result;
    mockFetch(200, withoutOosResult);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });
});

describe("EvidenceBlock", () => {
  it("renders 'not reached' for a null block", () => {
    render(<EvidenceBlock title="OOS result" data={null} />);
    expect(screen.getByRole("heading", { name: "OOS result" })).toBeInTheDocument();
    expect(screen.getByText("not reached")).toBeInTheDocument();
  });

  // Defense in depth: an ABSENT block arrives as `undefined`, which is
  // `!== null`. Before this fix it reached `Object.entries(undefined)` and
  // threw a TypeError.
  it("renders 'not reached' for an undefined block instead of throwing", () => {
    render(<EvidenceBlock title="Monte Carlo result" data={undefined} />);
    expect(screen.getByRole("heading", { name: "Monte Carlo result" })).toBeInTheDocument();
    expect(screen.getByText("not reached")).toBeInTheDocument();
  });

  it("still renders a populated block's scalar fields", () => {
    render(<EvidenceBlock title="OOS result" data={{ id: 1, passed: true }} />);
    expect(screen.getByRole("row", { name: /passed/ })).toHaveTextContent("true");
  });
});
