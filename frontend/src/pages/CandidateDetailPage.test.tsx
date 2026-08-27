import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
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
});
