import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CandidateDetailPage } from "./CandidateDetailPage";
import type { DivergenceIncidentResponse } from "../api/types";
import { candidateDetailResponse, candidateResponse } from "../test/fixtures";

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
  screening: null,
  funnel_calibration: null,
  professional_summary: null,
  professional_evidence: null,
  optimization_trials: [],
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
  it("discovers a preexisting running job through the list route and then polls it", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      let body: unknown;
      if (url.startsWith("/api/operator-jobs?")) {
        body = { items: [{
          job_id: "external-job", kind: "drive", state: "running",
          campaign_public_id: "camp-1", candidate_public_id: "cand-5",
          created_at_utc: "2026-01-01T00:00:00Z", finished_at_utc: null,
          exit_code: null, phase: null, completed_units: null, total_units: null,
          unit: null, recorded_at_utc: null,
        }], next_cursor: null };
      } else if (url === "/api/operator-jobs/external-job") {
        body = { job_id: "external-job", kind: "drive", state: "succeeded",
          stdout: "", stderr: "", error: null, result_path: null };
      } else if (url.includes("/readiness?")) {
        body = { candidate_state: "CANDIDATE_REJECTED", next_stage: null,
          binding_matches: true, ready: false, blockers: [], powershell_command: null,
          processes: [] };
      } else if (url.endsWith("/reports")) body = [];
      else if (url.endsWith("/monte-carlo-visualization")) {
        body = { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." };
      } else body = dossier;
      return new Response(JSON.stringify(body), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    }));

    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);

    expect(await screen.findByText("Job external-job: running")).toBeInTheDocument();
    expect(await screen.findByText("Job external-job: succeeded", {}, { timeout: 3000 }))
      .toBeInTheDocument();
    const calls = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    expect(calls.some((call) => String(call[0]).startsWith("/api/operator-jobs?"))).toBe(true);
    expect(calls.some((call) => String(call[0]) === "/api/operator-jobs/external-job"))
      .toBe(true);
  });

  it.each([
    ["terminal", [{
      job_id: "finished-job", kind: "drive", state: "failed",
      campaign_public_id: "camp-1", candidate_public_id: "cand-5",
      created_at_utc: "2026-01-01T00:00:00Z", finished_at_utc: "2026-01-01T01:00:00Z",
      exit_code: 1, phase: null, completed_units: null, total_units: null,
      unit: null, recorded_at_utc: null,
    }]],
    ["none", []],
  ])("mount discovery with %s jobs never calls individual job GET", async (_case, items) => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.startsWith("/api/operator-jobs?")
        ? { items, next_cursor: null }
        : url.endsWith("/reports") ? []
          : url.endsWith("/monte-carlo-visualization")
            ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
            : dossier;
      return new Response(JSON.stringify(body), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    }));

    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    await new Promise((resolve) => window.setTimeout(resolve, 1100));

    const calls = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    expect(calls.some((call) => String(call[0]).startsWith("/api/operator-jobs?"))).toBe(true);
    expect(calls.some((call) => /^\/api\/operator-jobs\//.test(String(call[0])))).toBe(false);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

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
    const drawdownChart = screen.getByRole("img", { name: "Monte Carlo realized-balance drawdown percentiles" });
    // The chart's own frame scrolls locally and is reachable by keyboard, and each
    // label anchors to the edge its marker sits on instead of running past the viewBox.
    const drawdownScroller = drawdownChart.closest(".monte-carlo-drawdown-scroll");
    expect(drawdownScroller).not.toBeNull();
    expect(drawdownScroller?.getAttribute("role")).toBe("group");
    expect(drawdownScroller).toHaveAttribute("tabindex", "0");
    expect(drawdownScroller).toHaveAttribute("aria-label", "Retained drawdown percentile chart");
    const observedLabel = [...drawdownChart.querySelectorAll("text")].find((node) => node.textContent?.startsWith("Observed"));
    expect(observedLabel?.textContent).toBe("Observed 18");
    expect(observedLabel?.getAttribute("text-anchor")).toBe("middle");
    const percentileLabel = [...drawdownChart.querySelectorAll("text")].find((node) => node.textContent?.startsWith("p90"));
    expect(percentileLabel?.getAttribute("text-anchor")).toBe("end");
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

  it("anchors the leftmost retained-percentile labels inside the plot", async () => {
    // Every marker sits at the left extreme: a centred label would lose its leading
    // characters at the viewBox edge, so the anchor follows the marker. All four
    // retained percentiles are present and coincident, so the group label must carry
    // every key, and the observed marker is at the same extreme.
    const zeroStage = {
      key: "monte_carlo", status: "passed", label: "Monte Carlo", reason: "Persisted",
      occurred_at_utc: "2026", source: "persisted_gate_result", thresholds: [],
      metrics: [
        { label: "Observed maximum drawdown", value: 0, unit: "account currency", provenance: "monte_carlo_results.real_max_drawdown", unavailable_reason: null },
        { label: "Simulation summary · dd p50", value: 0, unit: null, provenance: "monte_carlo_results.result_json.dd_p50", unavailable_reason: null },
        { label: "Simulation summary · dd p80", value: 0, unit: null, provenance: "monte_carlo_results.result_json.dd_p80", unavailable_reason: null },
        { label: "Simulation summary · dd p90", value: 0, unit: null, provenance: "monte_carlo_results.result_json.dd_p90", unavailable_reason: null },
        { label: "Simulation summary · dd p95", value: 0, unit: null, provenance: "monte_carlo_results.result_json.dd_p95", unavailable_reason: null },
      ],
    };
    const zeroDossier = { ...dossier, timeline: [zeroStage, ...dossier.timeline.filter((stage) => stage.key !== "monte_carlo")] };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).endsWith("/reports") ? []
        : String(input).endsWith("/monte-carlo-visualization")
          ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
          : String(input).startsWith("/api/operator-jobs?") ? { items: [], next_cursor: null }
            : zeroDossier),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);

    const chart = await screen.findByRole("img", { name: "Monte Carlo realized-balance drawdown percentiles" });
    const scroller = chart.closest(".monte-carlo-drawdown-scroll");
    expect(scroller?.getAttribute("role")).toBe("group");
    expect(scroller).toHaveAttribute("tabindex", "0");
    expect(scroller).toHaveAttribute("aria-label", "Retained drawdown percentile chart");
    const labels = [...chart.querySelectorAll("text")].map((node) => node.textContent);
    expect(labels).toContain("p50 / p80 / p90 / p95");
    expect(labels).toContain("0");
    expect(labels).toContain("Observed 0");
    for (const label of chart.querySelectorAll("text")) {
      expect(label.getAttribute("text-anchor")).toBe("start");
    }
    // The markers stay where the measurement put them: four coincident zeros and an
    // observed zero share the left extreme, and no value is substituted.
    for (const marker of chart.querySelectorAll("line")) {
      expect(marker.getAttribute("x1")).toBe("35");
    }
  });

  it("renders pending M1 screening, calibration counts without rates, and records authenticated continuation", async () => {
    const pending = { ...dossier, screening: { state: "pending" as const, actionable: true, decision: null,
      recorded_at_utc: null, continuation_cost: "Two Model4 runs; first over the full training window." },
      funnel_calibration: { scope: "global_by_policy" as const, observations: 3, first_passes: 1,
        second_passes: 1, failures: 1, first_choice_pass_rate: null, second_choice_pass_rate: null,
        no_pass_rate: null, status: "CALIBRATING" as const } };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = init?.method === "POST" ? { candidate_id: "cand-5", decision: "continue", disposition: "resumable" }
        : url.endsWith("/reports") ? [] : url.endsWith("/monte-carlo-visualization")
          ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
          : url.startsWith("/api/operator-jobs?") ? { items: [], next_cursor: null } : pending;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes><Route path="/candidates/:candidateId" element={<CandidateDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Pre-Model4 screening checkpoint" })).toBeInTheDocument();
    expect(screen.getByText(/OOS has not run and is not concealed here/)).toBeInTheDocument();
    expect(screen.getByText(/first covers the full training window/)).toBeInTheDocument();
    expect(screen.getByText("Not enough evidence; raw counts only.")).toBeInTheDocument();
    expect(screen.queryByText("first choice pass rate")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Screening operator token"), "operator-token");
    await user.click(screen.getByRole("button", { name: "Continue screening" }));
    expect(await screen.findByText(/next authorized drive resumes the frozen Model4 work/)).toBeInTheDocument();
    const post = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.find((call) => (call[1] as RequestInit | undefined)?.method === "POST");
    if (!post) throw new Error("expected the screening decision POST call to have been made");
    const init = post[1] as RequestInit;
    expect(post[0]).toBe("/api/candidates/cand-5/screening/decision");
    expect(JSON.parse(init.body as string)).toEqual({ decision: "continue" });
    expect(init.headers).toEqual({ "Content-Type": "application/json", "Authorization": "Bearer operator-token" });
  });

  it("warns in drive authorization when screening was not enabled", async () => {
    const notEnabled = {
      ...dossier,
      screening: {
        state: "not_enabled" as const,
        actionable: false,
        decision: null,
        recorded_at_utc: null,
        continuation_cost: "Screening was not enabled.",
      },
    };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.endsWith("/reports") ? []
        : url.endsWith("/monte-carlo-visualization")
          ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
          : url.startsWith("/api/operator-jobs?") ? { items: [], next_cursor: null } : notEnabled;
      return new Response(JSON.stringify(body), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    }));
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes><Route path="/candidates/:candidateId" element={<CandidateDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByText(/Model4 can run without a screening checkpoint/i)).toBeInTheDocument();
    expect(screen.getByText(/OOS still requires separate explicit authorization/i)).toBeInTheDocument();
    expect(screen.getByText(/screening_opt_in is write-once/i)).toBeInTheDocument();
    expect(screen.getByText(/recovery requires a new campaign/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /enable screening/i })).not.toBeInTheDocument();
  });

  it("encodes design lineage navigation", async () => {
    renderPage();
    expect(await screen.findByRole("link", { name: "design/one" })).toHaveAttribute("href", "/designs/design%2Fone");
    expect(screen.getByRole("link", { name: "camp-1" })).toHaveAttribute("href", "/campaigns/camp-1");
  });

  it.each([false, true])("runs prework without consent and requires an explicit OOS decision (%s)", async (accepted) => {
    const confirm = vi.fn(() => accepted);
    vi.stubGlobal("confirm", confirm);
    const requests: Record<string, unknown>[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      let body: unknown = dossier;
      if (url.endsWith("/reports")) body = [];
      else if (url.endsWith("/monte-carlo-visualization")) body = { status: "legacy_absent", artifact: null };
      else if (url.startsWith("/api/operator-jobs?")) body = { items: [], next_cursor: null };
      else if (url.includes("/readiness?")) body = { candidate_state: "OPTIMIZED", next_stage: "OUT_OF_SAMPLE_PASSED", powershell_command: null, ready: true, blockers: [], processes: [] };
      else if (init?.method === "POST") {
        requests.push(JSON.parse(String(init.body)));
        body = { job_id: `job-${requests.length}`, kind: "drive", state: "succeeded", candidate_id: "cand-5",
          stdout: JSON.stringify({ kind: "OPERATOR_DECISION_REQUIRED", candidate_id: "cand-5", final_state: "OPTIMIZED", exit_code: 0, retry_hint: "confirm-oos-spend" }),
          stderr: "", error: null, result_path: null, exit_code: 0 };
      }
      return new Response(JSON.stringify(body), { status: init?.method === "POST" ? 202 : 200, headers: { "Content-Type": "application/json" } });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });
    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    await user.click(await screen.findByRole("button", { name: "Drive pipeline" }));
    expect(requests).toHaveLength(1);
    expect(requests[0].oos_spend_confirmed).toBe(false);
    expect(confirm).not.toHaveBeenCalled();
    await user.click(await screen.findByRole("button", { name: "Authorize OOS and resume" }));
    expect(confirm).toHaveBeenCalledOnce();
    expect(requests).toHaveLength(accepted ? 2 : 1);
    if (accepted) {
      expect(requests[1].oos_spend_confirmed).toBe(true);
      expect(requests[1].idempotency_key).not.toBe(requests[0].idempotency_key);
    }
  });

  it("explains a true walk-forward budget pause from the candidate's drive result", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      let body: unknown = dossier;
      if (url.endsWith("/reports")) body = [];
      else if (url.endsWith("/monte-carlo-visualization")) body = { status: "legacy_absent", artifact: null };
      else if (url.startsWith("/api/operator-jobs?")) body = { items: [], next_cursor: null };
      else if (url.includes("/readiness?")) body = { candidate_state: "OPTIMIZED", next_stage: "OUT_OF_SAMPLE_PASSED", powershell_command: null, ready: true, blockers: [], processes: [] };
      else if (init?.method === "POST") body = { job_id: "budget-job", kind: "drive", state: "succeeded", candidate_id: "cand-5", exit_code: 0,
        stdout: JSON.stringify({ kind: "OPERATOR_DECISION_REQUIRED", candidate_id: "cand-5", exit_code: 0, retry_hint: "true-walk-forward-budget-unavailable" }),
        stderr: "", error: null, result_path: null };
      return new Response(JSON.stringify(body), { status: init?.method === "POST" ? 202 : 200 });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });
    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    await user.click(await screen.findByRole("button", { name: "Drive pipeline" }));
    expect(await screen.findByText(/true walk-forward Model4 dispatch budget unavailable/i)).toHaveTextContent("operator decision");
    expect(screen.queryByRole("button", { name: "Authorize OOS and resume" })).not.toBeInTheDocument();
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
                processes: [], preview: {
                  complexity: { observed: 49, limit: 50, status: "below" },
                  tick_coverage: { status: "covered", windows: [
                    { start_utc: "2025-01-01T00:00:00Z", end_exclusive_utc: "2025-02-01T00:00:00Z", tradable_minutes: 120, covered_minutes: 120, missing_ranges: [] },
                  ], reason: null },
                  requested: { status: "known", terminal_id: "research_01", profile: "config/pipeline.json", symbol: "EURUSD", period: "H1", windows: [
                    { start_utc: "2025-01-01T00:00:00Z", end_exclusive_utc: "2025-02-01T00:00:00Z" },
                  ] },
                  predeclared: { immutable_robustness_config_pin: true, real_tick_admission_policy: "real-ticks-only", screening_opt_in: false,
                    unattended: { status: "unknown",
                      oos_spend_authorization: { status: "unknown", reason: "campaign-scoped unattended OOS authorization is not persisted; oos_spend_confirmed is supplied to each drive" },
                      required_operator_decisions: { status: "unknown", reason: "creation-time unattended operator decisions and their applicability are not persisted as campaign facts" },
                      execution_fidelity: { status: "ready", reason: null,
                        campaign_policy: { status: "ready", name: "funnel-v1" },
                        selected_profile: { status: "ready", name: "funnel-v1" } },
                    } },
                } }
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
        expect(screen.getByRole("heading", { name: "Current preview" })).toBeInTheDocument();
        expect(screen.getByText("Complexity: 49 / 50 (below)")).toBeInTheDocument();
        expect(screen.getByText("Tick coverage: covered")).toBeInTheDocument();
            expect(screen.getByText(/immutable robustness-config pin: true/)).toBeInTheDocument();
        expect(screen.getByText("2025-01-01T00:00:00Z → 2025-02-01T00:00:00Z (end exclusive)")).toBeInTheDocument();
        expect(screen.getByText("Covered minutes: 120 / 120 tradable minutes")).toBeInTheDocument();
        expect(screen.getByRole("heading", { name: "Unattended prerequisites" })).toBeInTheDocument();
        expect(screen.getByText("Overall unattended declaration: unknown")).toBeInTheDocument();
        expect(screen.getByText("Execution fidelity: ready")).toBeInTheDocument();
        expect(screen.getByText(/campaign-scoped unattended OOS authorization is not persisted/)).toBeInTheDocument();
        expect(screen.getByText(/creation-time unattended operator decisions.*are not persisted/)).toBeInTheDocument();
        expect(screen.getByText(/Preview only\. Dispatch rechecks authoritative conditions/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Drive pipeline" }));

    expect(await screen.findByText(/Job job-1: refused/)).toBeInTheDocument();
    expect(screen.getByText(/refused this run before completion/)).toBeInTheDocument();
    expect(screen.getByText("foreign terminal")).toBeInTheDocument();
  });

  it("contains every table: captions, column scope and named focusable readiness regions", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.endsWith("/reports") ? []
        : url.endsWith("/monte-carlo-visualization")
          ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
          : url.includes("/readiness?")
            ? { candidate_state: "GENERATED", next_stage: "COMPILED", binding_matches: true,
                ready: false, blockers: [], powershell_command: "python -m rtb.orchestrator --period H1",
                processes: [{ pid: 4242, executable_path: "C:/MT5/Research-01/terminal64.exe", command_line: "terminal64.exe /portable", blocks_selected_terminal: true, registered_terminal_id: null, guard_classification: "FOREIGN" }],
                preview: {
                  complexity: { observed: 49, limit: 50, status: "below" },
                  tick_coverage: { status: "covered", windows: [
                    { start_utc: "2025-01-01T00:00:00Z", end_exclusive_utc: "2025-02-01T00:00:00Z", tradable_minutes: 120, covered_minutes: 120, missing_ranges: [] },
                  ], reason: null },
                  requested: { status: "unknown", terminal_id: "research_01", profile: null, symbol: "EURUSD", period: "H1", windows: [] },
                  predeclared: { immutable_robustness_config_pin: true, real_tick_admission_policy: "real-ticks-only", screening_opt_in: false },
                } }
            : { ...dossier, optimization_trials: [{ pass_number: 1, ordinal: 1, parameters: {}, metrics: {}, verdict: "observed", tester_receipt_sha256: "receipt-1" }] };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    const user = userEvent.setup();
    const { container } = render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });
    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    await screen.findByText("Covered minutes: 120 / 120 tradable minutes");

    const root = container.querySelector(".candidate-detail")!;
    expect(within(root as HTMLElement).getByText("Candidate", { selector: ".eyebrow" })).toBeInTheDocument();
    for (const [name, caption] of [["Tick coverage windows", "Tick coverage windows"], ["Terminal processes", "Terminal processes"]]) {
      const region = screen.getByRole("region", { name });
      expect(region).toHaveAttribute("tabindex", "0");
      expect(within(region).getByRole("table").querySelector("caption")).toHaveTextContent(caption);
    }
    const tables = container.querySelectorAll("table");
    expect(tables.length).toBeGreaterThanOrEqual(4);
    for (const table of tables) {
      expect(table.querySelector("caption"), table.outerHTML.slice(0, 80)).not.toBeNull();
      for (const header of table.querySelectorAll("thead th")) expect(header).toHaveAttribute("scope", "col");
      for (const header of table.querySelectorAll("tbody th")) expect(header).toHaveAttribute("scope", "row");
    }
  });

  it("does not describe an unknown requested scope as zero windows", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.endsWith("/reports") ? []
        : url.endsWith("/monte-carlo-visualization")
          ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
          : url.includes("/readiness?")
            ? { candidate_state: "GENERATED", next_stage: "COMPILED", binding_matches: true,
                ready: false, blockers: [], powershell_command: null, processes: [], preview: {
                  complexity: { observed: 49, limit: 50, status: "below" },
                  tick_coverage: { status: "unknown", windows: [], reason: "A compatible profile is required." },
                  requested: { status: "unknown", terminal_id: "research_01", profile: null, symbol: "EURUSD", period: "H1", windows: [] },
                  predeclared: { immutable_robustness_config_pin: true, real_tick_admission_policy: "real-ticks-only", screening_opt_in: false },
                } }
            : dossier;
      return new Response(JSON.stringify(body), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });

    await user.click(screen.getByRole("button", { name: "Check readiness" }));

    expect(await screen.findByText("Requested scope: unknown; a compatible selected terminal and pipeline profile are required.")).toBeInTheDocument();
    expect(screen.queryByText(/0 evaluation windows/)).not.toBeInTheDocument();
  });

  it("shows readiness failures returned by the API", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const isReadiness = url.includes("/readiness?");
      const body = isReadiness ? { detail: "readiness inventory unavailable" }
        : url.endsWith("/reports") ? []
          : url.endsWith("/monte-carlo-visualization")
            ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
            : dossier;
      return new Response(JSON.stringify(body), {
        status: isReadiness ? 409 : 200,
        headers: { "Content-Type": "application/json" },
      });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });

    await user.click(screen.getByRole("button", { name: "Check readiness" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("readiness inventory unavailable");
  });

  it("refreshes job, dossier, and readiness while a drive is active", async () => {
    vi.stubGlobal("confirm", vi.fn(() => true));
    let readinessCalls = 0;
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      let body: unknown;
      if (url.endsWith("/reports")) body = [];
      else if (url.endsWith("/monte-carlo-visualization")) {
        body = { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." };
      } else if (url.includes("/readiness?")) {
        readinessCalls += 1;
        body = { candidate_state: readinessCalls > 1 ? "COMPILED" : "GENERATED",
          next_stage: "SMOKE_TEST_PASSED", binding_matches: true, ready: true,
          blockers: [], powershell_command: "python -m rtb.orchestrator", processes: [] };
      } else if (url.includes("/operator-jobs/")) {
        body = { job_id: "job-1", kind: "drive", state: "succeeded", stdout: "",
          stderr: "", error: null, result_path: null };
      } else if (init?.method === "POST") {
        body = { job_id: "job-1", kind: "drive", state: "queued", stdout: "",
          stderr: "", error: null, result_path: null };
      } else body = dossier;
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
    await user.click(await screen.findByRole("button", { name: "Drive pipeline" }));

    expect(await screen.findByText("Job job-1: succeeded", {}, { timeout: 3000 }))
      .toBeInTheDocument();
    expect(screen.getByText(/Current: COMPILED/)).toBeInTheDocument();
    const calls = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    expect(calls.filter((call) => String(call[0]).includes("/dossier")).length).toBeGreaterThan(1);
    expect(calls.filter((call) => (call[1] as RequestInit | undefined)?.method === "POST"))
      .toHaveLength(1);
    const jobPoll = calls.findIndex((call) => String(call[0]).includes("/operator-jobs/"));
    const terminalReadiness = calls.findIndex(
      (call, index) => index > jobPoll && String(call[0]).includes("/readiness?"),
    );
    expect(jobPoll).toBeGreaterThan(-1);
    expect(terminalReadiness).toBeGreaterThan(jobPoll);
  });

  it("retries a failed terminal projection without publishing stale terminal state", async () => {
    vi.stubGlobal("confirm", vi.fn(() => true));
    let terminalReadinessCalls = 0;
    let jobPolls = 0;
    let releaseRetry: (() => void) | undefined;
    const retryGate = new Promise<void>((resolve) => { releaseRetry = resolve; });
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      let body: unknown;
      let status = init?.method === "POST" ? 202 : 200;
      if (url.endsWith("/reports")) body = [];
      else if (url.endsWith("/monte-carlo-visualization")) {
        body = { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." };
      } else if (url.includes("/operator-jobs/")) {
        jobPolls += 1;
        if (jobPolls > 1) await retryGate;
        body = { job_id: "job-1", kind: "drive", state: "succeeded", stdout: "",
          stderr: "", error: null, result_path: null };
      } else if (url.includes("/readiness?")) {
        terminalReadinessCalls += 1;
        if (terminalReadinessCalls === 2) {
          status = 409;
          body = { detail: "projection temporarily unavailable" };
        } else {
          body = { candidate_state: terminalReadinessCalls > 2 ? "COMPILED" : "GENERATED",
            next_stage: "SMOKE_TEST_PASSED", binding_matches: true, ready: true,
            blockers: [], powershell_command: "command", processes: [] };
        }
      } else if (init?.method === "POST") {
        body = { job_id: "job-1", kind: "drive", state: "queued", stdout: "",
          stderr: "", error: null, result_path: null };
      } else body = dossier;
      return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });
    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    await user.click(screen.getByRole("button", { name: "Drive pipeline" }));

    expect(await screen.findByText("projection temporarily unavailable", {}, { timeout: 3000 }))
      .toBeInTheDocument();
    expect(screen.getByText("Job job-1: queued")).toBeInTheDocument();
    expect(screen.queryByText("Job job-1: succeeded")).not.toBeInTheDocument();

    releaseRetry?.();
    expect(await screen.findByText("Job job-1: succeeded", {}, { timeout: 3000 }))
      .toBeInTheDocument();
    expect(screen.getByText(/Current: COMPILED/)).toBeInTheDocument();
  });

  it("retries when a terminal dossier response belongs to another candidate", async () => {
    vi.stubGlobal("confirm", vi.fn(() => true));
    let dossierCalls = 0;
    let jobPolls = 0;
    let releaseRetry: (() => void) | undefined;
    const retryGate = new Promise<void>((resolve) => { releaseRetry = resolve; });
    const wrongDossier = {
      ...dossier,
      candidate: candidateResponse({ id: 6, candidate_id: "cand-6", state: "COMPILED" }),
    };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      let body: unknown;
      if (url.endsWith("/reports")) body = [];
      else if (url.endsWith("/monte-carlo-visualization")) {
        body = { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." };
      } else if (url.startsWith("/api/operator-jobs?")) {
        body = { items: [], next_cursor: null };
      } else if (url.includes("/operator-jobs/")) {
        jobPolls += 1;
        if (jobPolls > 1) await retryGate;
        body = { job_id: "job-1", kind: "drive", state: "succeeded", stdout: "",
          stderr: "", error: null, result_path: null };
      } else if (url.includes("/readiness?")) {
        body = { candidate_state: "COMPILED", next_stage: "SMOKE_TEST_PASSED",
          binding_matches: true, ready: true, blockers: [],
          powershell_command: "command", processes: [] };
      } else if (init?.method === "POST") {
        body = { job_id: "job-1", kind: "drive", state: "queued", stdout: "",
          stderr: "", error: null, result_path: null };
      } else if (url === "/api/candidates/cand-5") {
        body = candidateDetailResponse();
      } else {
        dossierCalls += 1;
        body = dossierCalls === 2 ? wrongDossier : dossier;
      }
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
    await user.click(screen.getByRole("button", { name: "Drive pipeline" }));

    expect(await screen.findByRole("alert", {}, { timeout: 3000 })).toHaveTextContent(
      "Candidate dossier projection returned a different candidate.",
    );
    expect(screen.getByText("Job job-1: queued")).toBeInTheDocument();
    expect(screen.queryByText("Job job-1: succeeded")).not.toBeInTheDocument();

    releaseRetry?.();
    expect(await screen.findByText("Job job-1: succeeded", {}, { timeout: 3000 }))
      .toBeInTheDocument();
  });

  it("binds workflow state and drive requests to the current candidate route", async () => {
    vi.stubGlobal("confirm", vi.fn(() => true));
    const dossierTwo = {
      ...dossier,
      candidate: candidateResponse({ id: 6, candidate_id: "cand-6", state: "GENERATED" }),
      design: { ...dossier.design, candidate_id: "cand-6" },
      report_slugs: ["design/one", "cand-6"],
    };
    let candidateFiveReadinessCalls = 0;
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const routeId = url.includes("cand-6") ? "cand-6" : "cand-5";
      let body: unknown;
      let status = init?.method === "POST" ? 202 : 200;
      if (url.endsWith("/reports")) body = [];
      else if (url.endsWith("/monte-carlo-visualization")) {
        body = { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." };
      } else if (url.includes("/readiness?")) {
        if (routeId === "cand-5" && ++candidateFiveReadinessCalls > 1) {
          status = 409;
          body = { detail: "cand-5 readiness failed" };
        } else {
          body = { candidate_state: "GENERATED", next_stage: "COMPILED",
            binding_matches: true, ready: true, blockers: [],
            powershell_command: `command-${routeId}`, processes: [] };
        }
      } else if (init?.method === "POST") {
        body = { job_id: `job-${routeId}`, kind: "drive", state: "refused", stdout: "",
          stderr: "", error: null, result_path: null };
      } else body = routeId === "cand-6" ? dossierTwo : dossier;
      return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }));
    function NavigationHarness() {
      const navigate = useNavigate();
      return <>
        <button onClick={() => navigate("/candidates/cand-6")}>Next candidate</button>
        <Routes><Route path="/candidates/:candidateId" element={<CandidateDetailPage />} /></Routes>
      </>;
    }
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}>
      <NavigationHarness />
    </MemoryRouter>);
    await screen.findByRole("heading", { name: "cand-5" });
    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    expect(await screen.findByText("command-cand-5")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Drive pipeline" }));
    expect(await screen.findByText("Job job-cand-5: refused")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cand-5 readiness failed");

    await user.click(screen.getByRole("button", { name: "Next candidate" }));
    expect(await screen.findByRole("heading", { name: "cand-6" })).toBeInTheDocument();
    expect(screen.queryByText("command-cand-5")).not.toBeInTheDocument();
    expect(screen.queryByText(/Job job-cand-5/)).not.toBeInTheDocument();
    expect(screen.queryByText("cand-5 readiness failed")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check readiness" }));
    await user.click(await screen.findByRole("button", { name: "Drive pipeline" }));

    const calls = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    const posts = calls.filter(
      (call) => (call[1] as RequestInit | undefined)?.method === "POST",
    );
    expect(posts.map((post) => String(post[0]))).toEqual([
      "/api/candidates/cand-5/drive",
      "/api/candidates/cand-6/drive",
    ]);
  });

  it("keeps a long retained identity whole inside its named, focusable table region", async () => {
    /* The page COMPOSES the dossier, so both corrections have to survive that
     * composition and not only the components in isolation: every identity printed
     * in full, and each locally scrolling table reachable by keyboard and named. */
    const longIdentity = "20260804-eurusd-d1-rsi2-connors-001-winner-revalidation-attempt-0f9c";
    const withSnapshots = {
      ...dossier,
      role_snapshots: {
        available: true,
        label: "Contexto y extensión retenida por rol",
        note: "Cada rol responde con la extensión que su propia ejecución retuvo.",
        columns: { metric: "Métrica" },
        identity_labels: { role: "Rol" },
        context_labels: {},
        roles: [{
          role: "selected_is",
          label: "IS revalidado",
          stage: "winner-revalidation",
          scoped_candidate_db_id: 5,
          scoped_candidate_id: "cand-5",
          backtest_id: 41,
          run_identity: `${longIdentity}-run`,
          attempt_identity: longIdentity,
          scoped_attempt_identity: `${longIdentity}-scoped`,
          availability: "available",
          unavailable_reason: null,
          unavailable_detail: null,
          authentication: { available: false, status: "unavailable", limitation: null },
          snapshot: {
            available: true,
            unavailable_reason: null,
            unavailable_detail: null,
            identity: {
              candidate_id: "cand-5",
              run_identity: `${longIdentity}-run`,
              stage: "winner-revalidation",
              role: "selected_is",
              attempt_identity: longIdentity,
              schema_version: 1,
              calculation_version: "backtest-snapshot-v1",
              rich_calculation_version: "backtest-rich-v1",
            },
            evidence: null,
            context: null,
            groups: [{
              key: "economy",
              label: "Economía",
              metrics: [{
                registry: "rich",
                identifier: "net_profit",
                meaning: "Net profit over the full report window",
                unit: "account_currency",
                source: "rtb_derived",
                basis: "signed_economics",
                formula_version: "performance-summary-v1",
                curve_basis: "balance",
                count_basis: "closing_deal_rows",
                window_basis: "full_report_window",
                value: 0,
                status: "available",
                reason: "reused_rtb_derivation",
                currency: "USD",
                sample_size: 1,
                sample_basis: "closing_deal_rows",
                quality_flags: [],
              }],
            }],
            panels: [],
            summary: {
              available: false,
              unavailable_reason: "this_extension_version_predates_the_summary_section",
              values: [],
              timestamps: [],
              time_context: null,
            },
            notes: [],
          },
        }],
      },
    };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.endsWith("/reports") ? []
        : url.endsWith("/monte-carlo-visualization")
          ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
          : url.startsWith("/api/operator-jobs?") ? { items: [], next_cursor: null }
            : withSnapshots;
      return new Response(JSON.stringify(body), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    }));
    render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes>
      <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
    </Routes></MemoryRouter>);

    const heading = await screen.findByRole("heading", { name: "IS revalidado" });
    const article = heading.closest("article") as HTMLElement;
    expect(within(article).getByText(`${longIdentity}-run`)).toBeInTheDocument();
    expect(within(article).getAllByText(longIdentity).length).toBeGreaterThan(0);
    expect(within(article).getByText(`${longIdentity}-scoped`)).toBeInTheDocument();
    expect(article.textContent).not.toContain("…");

    const roleRegion = screen.getByRole("group", { name: "Economía · IS revalidado" });
    expect(roleRegion).toHaveAttribute("tabindex", "0");
    expect(within(roleRegion).getByRole("table")).toBeInTheDocument();

    // Every timeline table this page scrolls is focusable and named too, and each
    // region carries the table it announces.
    const timelineRegions = screen.getAllByRole("group", { name: "Persisted metric values" });
    expect(timelineRegions.length).toBeGreaterThan(0);
    for (const region of timelineRegions) {
      expect(region).toHaveAttribute("tabindex", "0");
      expect(within(region).getByRole("table")).toBeInTheDocument();
    }
  });

  describe("tick divergence decisions", () => {
    const nonOosIncident = {
      id: 17, professional_attempt_id: "attempt-1", stage: "final-in-sample", ordinal: 1,
      is_oos: false, status: "pending" as const, receipt_sha256: "a".repeat(64),
      payload_sha256: "b".repeat(64), actionable: true, recorded_at_utc: "2026-01-01T00:00:00Z",
      source_evidence: {}, projection_kind: "non_oos" as const,
      weights: { net_profit_fraction: 0.125, gross_profit_fraction: 0.25, gross_loss_fraction: 0.5 },
      active_facts: [{ divergent_day: "2026-01-02", owned_extrema: { high: 12 }, independent_extrema: { high: 13 }, operations: [{ operation_id: "op-7", active_levels: { entry: 10, exit: 11, stop_loss: 9, take_profit: 14 }, evidence_complete: true, reachability: "potentially_exposed" }] }],
      decision: null,
    };
    const { weights: _nonOosWeights, ...oosBase } = nonOosIncident;
    const oosIncident = {
      ...oosBase, is_oos: true, projection_kind: "oos" as const,
    };

    function renderDivergence(incident: DivergenceIncidentResponse, postBody: unknown = { incident_id: 17, decision: "continue", disposition: "resumable", actionable: false }) {
      const detail = candidateDetailResponse({ tick_divergences: [incident] });
      vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const body = init?.method === "POST" ? postBody
          : url.endsWith("/reports") ? []
            : url.endsWith("/monte-carlo-visualization") ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." }
              : url.startsWith("/api/operator-jobs?") ? { items: [], next_cursor: null }
                : url.endsWith("/dossier") ? { ...dossier, candidate: detail }
                  : detail;
        return new Response(JSON.stringify(body), { status: init?.method === "POST" && postBody === "conflict" ? 409 : 200, headers: { "Content-Type": "application/json" } });
      }));
      return render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes><Route path="/candidates/:candidateId" element={<CandidateDetailPage />} /></Routes></MemoryRouter>);
    }

    it("renders non-OOS potentially-exposed upper-bound evidence without calling an operation affected", async () => {
      renderDivergence(nonOosIncident);
      await screen.findByText("Potentially exposed operations are conservative upper bounds, not proof that a trade was changed.");
      for (const label of ["Operation", "Day", "Entry", "Exit", "SL", "TP", "Owned extrema", "Independent extrema", "Evidence complete", "Net-profit weight", "Gross-profit weight", "Gross-loss weight"]) {
        expect(screen.getByText(label)).toBeInTheDocument();
      }
      for (const value of ["op-7", "2026-01-02", "0.125", "0.25", "0.5"]) expect(screen.getByText(value)).toBeInTheDocument();
      expect(screen.queryByText(/affected operation/i)).not.toBeInTheDocument();
    });

    it("hides all OOS performance values and labels behind the write-once explanation", async () => {
      renderDivergence(oosIncident);
      expect(await screen.findByText("Out-of-sample performance is write-once and intentionally hidden; no performance derivation is shown.")).toBeInTheDocument();
      for (const hidden of ["Net-profit weight", "Gross-profit weight", "Gross-loss weight", "0.125", "0.25", "0.5"]) expect(screen.queryByText(hidden)).not.toBeInTheDocument();
    });

    it("notifies for auto-continued incidents without rendering decision controls", async () => {
      renderDivergence({ ...nonOosIncident, status: "auto_continued" as const, actionable: false });
      expect(await screen.findByText("This incident was automatically continued; no operator decision is available.")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Continue" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
    });

    it("requires a session token and justification, sends no caller-authored identity, and reports resumability", async () => {
      let first = true;
      const release = { resolve: undefined as (() => void) | undefined };
      const pending = new Promise<void>((resolve) => { release.resolve = resolve; });
      const detail = candidateDetailResponse({ tick_divergences: [nonOosIncident] });
      vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (init?.method === "POST") {
          if (first) { first = false; return new Response(JSON.stringify({ detail: "decision conflict" }), { status: 409, headers: { "Content-Type": "application/json" } }); }
          await pending;
          return new Response(JSON.stringify({ incident_id: 17, decision: "continue", disposition: "resumable", actionable: false }), { status: 200, headers: { "Content-Type": "application/json" } });
        }
        const body = url.endsWith("/reports") ? [] : url.endsWith("/monte-carlo-visualization") ? { status: "legacy_absent", artifact: null, reason: "Artifact was not recorded." } : url.startsWith("/api/operator-jobs?") ? { items: [], next_cursor: null } : url.endsWith("/dossier") ? { ...dossier, candidate: detail } : detail;
        return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
      }));
      const user = userEvent.setup();
      render(<MemoryRouter initialEntries={["/candidates/cand-5"]}><Routes><Route path="/candidates/:candidateId" element={<CandidateDetailPage />} /></Routes></MemoryRouter>);
      const continueButton = await screen.findByRole("button", { name: "Continue" });
      expect(continueButton).toBeDisabled();
      await user.type(screen.getByLabelText("Operator token"), "operator-token");
      expect(continueButton).toBeDisabled();
      await user.type(screen.getByLabelText("Justification for divergence 17"), "Reviewed bars");
      await user.click(continueButton);
      expect(await screen.findByRole("alert")).toHaveTextContent("decision conflict");
      await user.click(continueButton);
      expect(continueButton).toBeDisabled();
      release.resolve?.();
      await waitFor(() => expect(screen.getByText("Decision recorded: continuation is resumable.")).toBeInTheDocument());
      const calls = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls;
      const posts = calls.filter((call) => (call[1] as RequestInit | undefined)?.method === "POST");
      expect(posts).toHaveLength(2);
      const bodies = posts.map((call) => JSON.parse((call[1] as RequestInit).body as string));
      expect(bodies[0]).toEqual({ decision: "continue", justification: "Reviewed bars" });
      expect(bodies[1]).toEqual(bodies[0]);
      expect((posts[0][1] as RequestInit).headers).toEqual({
        "Content-Type": "application/json", "Authorization": "Bearer operator-token",
      });
      const firstPost = calls.findIndex((call) => (call[1] as RequestInit | undefined)?.method === "POST");
      expect(calls.slice(firstPost + 1).some((call) =>
        call[0] === "/api/candidates/cand-5" && !(call[1] as RequestInit | undefined)?.method,
      )).toBe(true);
    });

    it("posts the exact Reject payload", async () => {
      renderDivergence(nonOosIncident, { incident_id: 17, decision: "reject", disposition: "rejected", actionable: false });
      const user = userEvent.setup();
      await user.type(await screen.findByLabelText("Operator token"), "operator-token");
      await user.type(screen.getByLabelText("Justification for divergence 17"), "Unsafe divergence");
      await user.click(screen.getByRole("button", { name: "Reject" }));
      await waitFor(() => {
        const post = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.find(
          (call) => (call[1] as RequestInit | undefined)?.method === "POST",
        );
        if (!post) throw new Error("expected the tick-divergence decision POST call to have been made");
        const init = post[1] as RequestInit;
        expect(post[0]).toBe("/api/candidates/cand-5/tick-divergences/17/decision");
        expect(JSON.parse(init.body as string)).toEqual({
          decision: "reject", justification: "Unsafe divergence",
        });
        expect(init.headers).toEqual({
          "Content-Type": "application/json", "Authorization": "Bearer operator-token",
        });
      });
    });
  });
});
