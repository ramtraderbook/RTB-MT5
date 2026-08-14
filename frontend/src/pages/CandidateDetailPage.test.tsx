import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CandidateDetailPage } from "./CandidateDetailPage";
import { candidateResponse } from "../test/fixtures";

const dossier = {
  candidate: candidateResponse({ id: 5, candidate_id: "cand-5", state: "CANDIDATE_REJECTED" }),
  outcome: "CANDIDATE_REJECTED",
  outcome_reason: "optimization:no_selectable_point",
  timeline: [
    { key: "optimization", status: "failed", label: "Optimization", reason: "No selectable point", occurred_at_utc: "2026-01-01Z", source: "persisted_gate_result", metrics: [
      { label: "Highest observed objective score", value: -1, unit: null, provenance: "optimization_results.best_score", unavailable_reason: null },
      { label: "Optimization pass 1 · base parameters · period", value: 14, unit: null, provenance: "optimization_results.pass[1].base_params_json.period", unavailable_reason: null },
      { label: "Optimization pass 1 · grid metrics · item 1 · net profit", value: 20, unit: null, provenance: "optimization_results.pass[1].grid_metrics_json[0].net_profit", unavailable_reason: null },
    ], thresholds: [] },
    { key: "oos", status: "not_reached", label: "Out-of-sample", reason: "Pipeline stopped", occurred_at_utc: null, source: "pipeline_order", metrics: [], thresholds: [] },
    { key: "walk_forward", status: "passed", label: "Walk-forward", reason: "Persisted", occurred_at_utc: "2026", source: "persisted_gate_result", metrics: [{ label: "Fold windows · item 1 · start", value: "2020", unit: null, provenance: "walk_forward_results.fold_windows_json[0].start", unavailable_reason: null }], thresholds: [] },
    { key: "sensitivity", status: "passed", label: "Parameter sensitivity", reason: "Persisted", occurred_at_utc: "2026", source: "persisted_gate_result", metrics: [{ label: "Per-point sensitivity metrics · item 1 · net profit", value: 18, unit: null, provenance: "sensitivity_results.grid_metrics_json[0].net_profit", unavailable_reason: null }], thresholds: [] },
    { key: "monte_carlo", status: "passed", label: "Monte Carlo", reason: "Persisted", occurred_at_utc: "2026", source: "persisted_gate_result", metrics: [
      { label: "Observed maximum drawdown", value: 18, unit: "account currency", provenance: "monte_carlo_results.real_max_drawdown", unavailable_reason: null },
      { label: "Simulation summary · dd p90", value: 25, unit: null, provenance: "monte_carlo_results.result_json.dd_p90", unavailable_reason: null },
    ], thresholds: [{ label: "Enforced: observed maximum drawdown ≤ simulated dd_p90", value: 25, unit: "account currency" }] },
  ],
  optimization_attempts: [
    { pass_number: 1, verdict: "failed", objective_name: "profit_over_drawdown", top_observed_score: -1, top_observed_index: 0, grid_points_evaluated: 3, evaluation_from_utc: "2020", evaluation_to_utc: "2021", recorded_at_utc: "2026", top_observed_parameters: [{ label: "period", value: 14, unit: null, provenance: "optimization_results.best_params_json", unavailable_reason: null }] },
  ],
  design: { design_id: "design/one", campaign_id: "camp-1", status: "GENERATED", candidate_id: "cand-5", failure_stage: null, created_at_utc: "2026", finalized_at_utc: "2026" },
  report_slugs: ["design/one", "cand-5"],
  limitations: [
    { key: "balance_not_equity", title: "Realized balance is not intratrade equity", explanation: "No intratrade equity." },
    { key: "monte_carlo_summary_only", title: "Monte Carlo paths are not persisted", explanation: "Percentiles are summaries." },
  ],
};

function renderPage() {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
    JSON.stringify(String(input).endsWith("/reports") ? []
      : String(input).endsWith("/monte-carlo-visualization")
        ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
        : dossier),
    { status: 200, headers: { "Content-Type": "application/json" } },
  )));
  return render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes><Route path="/candidates/:candidateId" element={<CandidateDetailPage />} /></Routes></MemoryRouter>);
}

describe("CandidateDetailPage", () => {
  it("explains rejection, all attempts, not-reached stages and analytical limitations", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    expect(screen.getByText(/optimization:no_selectable_point/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Optimization: failed" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Out-of-sample: not reached" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Pass 1: failed" })).toBeInTheDocument();
    expect(screen.getByText(/highest-scoring observed index 0 \(not selectable\)/i)).toBeInTheDocument();
    expect(screen.queryByText(/selected index/i)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Highest-scoring observed parameters — unselectable" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /selected parameters/i })).not.toBeInTheDocument();
    expect(screen.getByText("Realized balance is not intratrade equity")).toBeInTheDocument();
    expect(screen.getByText("Monte Carlo paths are not persisted")).toBeInTheDocument();
    expect(screen.getByText("Optimization pass 1 · base parameters · period")).toBeInTheDocument();
    expect(screen.getByText("Fold windows · item 1 · start")).toBeInTheDocument();
    expect(screen.getByText("Per-point sensitivity metrics · item 1 · net profit")).toBeInTheDocument();
    expect(screen.getByText(/Enforced: observed realized-balance maximum drawdown ≤ simulated realized-balance dd_p90/)).toBeInTheDocument();
    expect(screen.getByText("Observed realized-balance maximum drawdown")).toBeInTheDocument();
    expect(screen.getByText("90th percentile simulated realized-balance drawdown")).toBeInTheDocument();
    expect(screen.getByText("p90")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Monte Carlo realized-balance drawdown percentiles" })).toBeInTheDocument();
    expect(screen.getByText(/Partial summary: only persisted percentile rungs are shown/)).toBeInTheDocument();
    expect(await screen.findByText(/legacy absent.*not recorded/i)).toBeInTheDocument();
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/candidates/cand-5/monte-carlo-visualization",
      undefined,
    );
    expect(screen.getByText(/profit over drawdown: -1/)).toBeInTheDocument();
    expect(screen.getByText("monte_carlo_results.result_json.dd_p90")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Run audit" })).toHaveAttribute("href", "/audits/run?candidate_id=5");
  });

  it("encodes design lineage navigation", async () => {
    renderPage();
    expect(await screen.findByRole("link", { name: "design/one" })).toHaveAttribute("href", "/designs/design%2Fone");
    expect(screen.getByRole("link", { name: "camp-1" })).toHaveAttribute("href", "/campaigns/camp-1");
  });

  it("shows the server command and renders a refused drive truthfully", async () => {
    vi.stubGlobal("confirm", vi.fn(() => true));
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = url.endsWith("/reports") ? []
        : url.endsWith("/monte-carlo-visualization")
          ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
          : url.includes("/readiness?")
            ? { candidate_state: "GENERATED", next_stage: "COMPILED", binding_matches: true,
                ready: true, blockers: [], powershell_command: "python -m rtb.orchestrator --period H1",
                processes: [] }
            : init?.method === "POST"
              ? { job_id: "job-1", kind: "drive", state: "refused", stdout: "",
                  stderr: "foreign terminal", error: null, result_path: null }
              : dossier;
      return new Response(JSON.stringify(body), {
        status: init?.method === "POST" ? 202 : 200,
        headers: { "Content-Type": "application/json" },
      });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });

    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    expect(await screen.findByText(/python -m rtb.orchestrator/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Drive pipeline" }));

    expect(await screen.findByText(/Job job-1: refused/)).toBeInTheDocument();
    expect(screen.getByText(/refused this run before completion/)).toBeInTheDocument();
    expect(screen.getByText("foreign terminal")).toBeInTheDocument();
  });
});
