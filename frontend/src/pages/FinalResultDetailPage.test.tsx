import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FinalResultDetailPage } from "./FinalResultDetailPage";

const result = { candidate_id: "cand", campaign_id: "camp", verdict: "rejected", completion: "complete", evidence_integrity: "inconclusive", final_oos_recorded_at_utc: "2026-01-01", strategy_id: "design", strategy_version: 2, symbol: "EURUSD", timeframe: "H1", total_net_profit: -15, profit_factor: null, return_to_max_drawdown: null, max_drawdown: null, max_drawdown_percent: null, total_trades: 3, final_oos_metrics: null, artifacts: { approved_package: { available: false }, final_oos_metrics: { available: false } } };
const dossier = { candidate: { candidate_id: "cand", id: 1, campaign_id: 1, state: "CANDIDATE_REJECTED", params: {}, lineage_strategy_id: null, generation: 1, optimization_passes: 0, parameter_count: 0, complexity_score: 0, created_at_utc: "now" }, outcome: "CANDIDATE_REJECTED", outcome_reason: "oos failed", timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [], screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null, optimization_trials: [] };

function renderAt(entry: string) {
  return render(<MemoryRouter initialEntries={[entry]}><Routes><Route path="/final-results/:sourceId/:candidateId" element={<FinalResultDetailPage />} /><Route path="/final-results/:candidateId" element={<FinalResultDetailPage />} /></Routes></MemoryRouter>);
}

/** Deterministic barrier: resolves only after the superseded request's WHOLE
 * promise chain has settled.
 *
 * The guarantee is the TASK boundary, not elapsed time: the next task cannot
 * start until the microtask queue is completely drained, so every continuation
 * the chain still owed -- mocked fetch, `apiFetch`'s status checks, `safeJson`,
 * the response contract guard, and `useApi`'s `.then` -- has run by the time
 * this resolves. Nothing here is a sleep: the delay is zero and no assertion
 * depends on a duration, only on the queue being empty.
 *
 * A fixed number of `await Promise.resolve()` ticks would instead ASSUME how
 * many hops the chain has, and that assumption is exactly what let an earlier
 * version of this test assert the stale value was absent before the response
 * had been handled at all. */
function settlePendingPromises(): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, 0);
  });
}

describe("FinalResultDetailPage", () => {
  it("reuses the candidate dossier and distinguishes unavailable rejected packages", async () => {
    vi.stubGlobal("fetch", async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : result), { status: 200 }));
    renderAt("/final-results/operational/cand");
    expect(await screen.findByText("Recorded final evaluation")).toBeInTheDocument();
    expect(screen.getByText("Approved package").parentElement).toHaveTextContent("Unavailable");
    expect(screen.getByText("Evaluation dossier")).toBeInTheDocument();
  });

  it("keeps the legacy operational direct URL valid through the operational source", async () => {
    const fetch = vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : result), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    renderAt("/final-results/cand");
    expect(await screen.findByText("Recorded final evaluation")).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith("/api/final-results/sources/operational/cand", undefined);
    expect(fetch).toHaveBeenCalledWith("/api/candidates/cand/dossier", undefined);
  });

  it("requests the selected source and never an operational-only dossier for another source", async () => {
    const fetch = vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : result), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    renderAt("/final-results/pilot/cand");
    expect(await screen.findByText("Recorded final evaluation")).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith("/api/final-results/sources/pilot/cand", undefined);
    const requested = fetch.mock.calls.map(([url]) => String(url));
    expect(requested.some((url) => url.includes("/dossier"))).toBe(false);
    expect(requested.some((url) => url.includes("monte-carlo"))).toBe(false);
  });

  it("explains the source and links the authoritative narrative instead of the operational dossier", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(result), { status: 200 }));
    renderAt("/final-results/pilot/cand");
    expect(await screen.findByText(/Source: pilot\./)).toBeInTheDocument();
    expect(screen.queryByText("Evaluation dossier")).not.toBeInTheDocument();
    expect(screen.queryByText("Recorded stage evidence")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the authoritative final-results narrative for this source" }))
      .toHaveAttribute("href", "/api/reports/final-results.html?source=pilot&candidate=cand");
  });

  it("surfaces a refused source as a localized error state", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ detail: "completed final evaluation not found" }), { status: 404 }));
    renderAt("/final-results/pilot/cand");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found: completed final evaluation not found");
  });

  it("keys the source-aware request on the route params and never renders a superseded response", async () => {
    const pending: Array<(response: Response) => void> = [];
    const fetch = vi.fn((url: string) => {
      if (String(url).includes("/sources/pilot/")) {
        return new Promise<Response>((resolve) => pending.push(resolve));
      }
      return Promise.resolve(new Response(JSON.stringify({ ...result, strategy_id: "second-source" }), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetch);

    function Harness() {
      const navigate = useNavigate();
      return <><button type="button" onClick={() => navigate("/final-results/second/cand")}>Switch source</button><Routes><Route path="/final-results/:sourceId/:candidateId" element={<FinalResultDetailPage />} /></Routes></>;
    }

    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/final-results/pilot/cand"]}><Harness /></MemoryRouter>);
    expect(fetch.mock.calls.map(([url]) => String(url))).toEqual(["/api/final-results/sources/pilot/cand"]);

    await user.click(screen.getByRole("button", { name: "Switch source" }));
    expect(await screen.findByText(/second-source/)).toBeInTheDocument();
    // The source AND the candidate are both part of the request key.
    expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([
      "/api/final-results/sources/pilot/cand",
      "/api/final-results/sources/second/cand",
    ]);

    // The superseded response lands LAST. Resolving it inside `act` and then
    // crossing a task boundary settles its work AND flushes the React state/
    // effects it queued before anything is asserted, so the absence below is a
    // real absence rather than an assertion made too early.
    const staleResponse = new Response(JSON.stringify({ ...result, strategy_id: "stale-pilot" }), { status: 200 });
    await act(async () => {
      pending[0](staleResponse);
      await settlePendingPromises();
    });
    // Anti-vacuity, and the reason this test cannot pass by doing nothing: the
    // superseded body was really decoded, so the barrier did let the stale
    // chain run past its first await instead of cutting the test short.
    expect(staleResponse.bodyUsed).toBe(true);
    expect(screen.queryByText(/stale-pilot/)).not.toBeInTheDocument();
    expect(screen.getByText(/second-source/)).toBeInTheDocument();
  });
});

describe("FinalResultDetailPage demo package", () => {
  const approved = { ...result, verdict: "approved", evidence_integrity: "verified" };

  it("shows the exported folder and preset of an approved result", async () => {
    const detail = { ...approved, demo_package: { exported: true, directory: "backend/var/approved/cand", absolute_directory: "C:/RTB/backend/var/approved/cand", preset_file: "Presets/design.set", export_command: "python -m rtb.approved --candidate-id cand --db research.db" } };
    vi.stubGlobal("fetch", async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : detail), { status: 200 }));
    renderAt("/final-results/operational/cand");
    const section = (await screen.findByRole("heading", { name: "Demo package" })).parentElement as HTMLElement;
    expect(section).toHaveTextContent("Ready to copy into a demo MT5 terminal");
    expect(screen.getByText("backend/var/approved/cand", { exact: true }))
      .toBeInTheDocument();
    expect(section).toHaveTextContent("C:/RTB/backend/var/approved/cand");
    expect(section).toHaveTextContent("Presets/design.set");
    expect(section).not.toHaveTextContent("python -m rtb.approved");
  });

  it("shows where an approved result will be exported and the exact command", async () => {
    const detail = { ...approved, demo_package: { exported: false, directory: "backend/var/approved/cand", absolute_directory: "C:/RTB/backend/var/approved/cand", preset_file: null, export_command: "python -m rtb.approved --candidate-id cand --db backend/var/missions/m/research.db --generation-root backend/var/missions/m/generation" } };
    vi.stubGlobal("fetch", async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : detail), { status: 200 }));
    renderAt("/final-results/operational/cand");
    const section = (await screen.findByRole("heading", { name: "Demo package" })).parentElement as HTMLElement;
    expect(section).toHaveTextContent("Not exported yet");
    expect(screen.getByText("backend/var/approved/cand", { exact: true }))
      .toBeInTheDocument();
    expect(section).toHaveTextContent("C:/RTB/backend/var/approved/cand");
    expect(section).toHaveTextContent("python -m rtb.approved --candidate-id cand --db backend/var/missions/m/research.db --generation-root backend/var/missions/m/generation");
  });

  it("never shows a command when the source path cannot be written portably", async () => {
    const detail = { ...approved, demo_package: { exported: false, directory: "backend/var/approved/cand", absolute_directory: "C:/RTB/backend/var/approved/cand", preset_file: null, export_command: null } };
    vi.stubGlobal("fetch", async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : detail), { status: 200 }));
    renderAt("/final-results/operational/cand");
    const section = (await screen.findByRole("heading", { name: "Demo package" })).parentElement as HTMLElement;
    expect(section).toHaveTextContent("no ready-made command is shown");
    expect(section.querySelector("pre")).toBeNull();
  });

  it("shows no demo package for a rejected result or an older API", async () => {
    vi.stubGlobal("fetch", async (url: string) => new Response(JSON.stringify(url.includes("dossier") ? dossier : { ...result, demo_package: null }), { status: 200 }));
    renderAt("/final-results/operational/cand");
    expect(await screen.findByText("Recorded final evaluation")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Demo package" })).not.toBeInTheDocument();
  });
});
