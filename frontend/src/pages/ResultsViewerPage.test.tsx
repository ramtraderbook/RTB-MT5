import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { InterpretationFor, ResultsViewerPage } from "./ResultsViewerPage";

describe("ResultsViewerPage", () => {
  it("does not classify a positive inconclusive OOS as rejection", () => {
    expect(InterpretationFor("CANDIDATE_POSITIVE_INCONCLUSIVE", [
      { key: "oos", status: "failed", reason: "oos:failed" },
    ] as never)).toContain("Positivo no concluyente");
  });
  it("distinguishes an economic gate rejection from software failure", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ candidate: { candidate_id: "candidate", id: 1, campaign_id: 1, state: "CANDIDATE_REJECTED", params: {}, lineage_strategy_id: null, generation: 1, optimization_passes: 0, parameter_count: 0, complexity_score: 0, created_at_utc: "now" }, outcome: "REJECTED_BY_GATE", outcome_reason: "oos:failed", timeline: [{ key: "oos", label: "OOS", status: "failed", reason: "oos:failed", occurred_at_utc: null, source: "stored", metrics: [], thresholds: [] }], report_slugs: [], optimization_attempts: [], design: null, limitations: [], screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null, optimization_trials: [] }), { status: 200 }));
    render(<MemoryRouter initialEntries={["/candidates/candidate"]}><Routes><Route path="*" element={<ResultsViewerPage source={{ mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText(/Economic gate rejection/)).toBeInTheDocument();
    expect(screen.getByText(/Read-only results viewer/)).toBeInTheDocument();
  });

  it.each([
    [
      "preparation/authoring failure",
      "CANDIDATE_REJECTED",
      undefined,
      [{ key: "static", status: "failed", reason: "static:rule-violation" }],
      /Preparation or authoring failure: persisted generation, compilation, static, smoke, or semantic evidence failed before pipeline measurement\./,
    ],
    [
      "preparation failure beats a compile exception reason",
      "CANDIDATE_REJECTED",
      "compile exception: compiler did not complete",
      [{ key: "compile", status: "failed", reason: "compile exception: compiler did not complete" }],
      /Preparation or authoring failure: persisted generation, compilation, static, smoke, or semantic evidence failed before pipeline measurement\./,
    ],
    [
      "pipeline technical failure",
      "CANDIDATE_REJECTED",
      "failed-drive: terminal launch failed",
      [{ key: "in_sample", status: "failed", reason: "failed-drive: terminal launch failed" }],
      /Pipeline technical failure: persisted technical, infrastructure, lost, exception, or failed-drive evidence stopped measurement; this is not an economic gate rejection\./,
    ],
    [
      "insufficient or inconclusive evidence",
      "INCONCLUSIVE",
      "insufficient trades",
      [
        { key: "optimization", status: "inconclusive", reason: "insufficient trades" },
        { key: "oos", status: "not_reached", reason: "Optimization did not reach a decision" },
      ],
      /Insufficient or inconclusive evidence: persisted evidence does not support approval or an economic gate rejection\./,
    ],
    [
      "persisted insufficient reason without an inconclusive stage",
      "CANDIDATE_REJECTED",
      "insufficient evidence to evaluate this candidate",
      [],
      /Insufficient or inconclusive evidence: persisted evidence does not support approval or an economic gate rejection\./,
    ],
    [
      "optimized candidate with unavailable later economic evidence",
      "OPTIMIZED",
      "funnel-selection:model1:pass=1",
      [
        { key: "optimization", status: "passed", reason: "funnel-selection:model1:pass=1" },
        { key: "walk_forward", status: "unavailable", reason: null },
        { key: "monte_carlo", status: "unavailable", reason: null },
        { key: "oos", status: "unavailable", reason: null },
      ],
      /Insufficient or inconclusive evidence: persisted evidence does not support approval or an economic gate rejection\./,
    ],
    [
      "economic gate rejection wins over technical evidence",
      "CANDIDATE_REJECTED",
      "failed-drive: retry exhausted",
      [
        { key: "in_sample", status: "failed", reason: "failed-drive: retry exhausted" },
        { key: "oos", status: "failed", reason: "oos:failed" },
      ],
      /Economic gate rejection: persisted gate evidence failed; this is not an infrastructure or software failure\./,
    ],
    [
      "approval only from the persisted approved outcome",
      "APPROVED_FOR_DEMO",
      "oos:passed",
      [{ key: "oos", status: "passed", reason: "oos:passed" }],
      /Approved for demo: the persisted candidate outcome is APPROVED_FOR_DEMO\./,
    ],
    [
      "ambiguous rejection",
      "CANDIDATE_REJECTED",
      undefined,
      [],
      /Outcome evidence is unavailable or non-terminal; no economic rejection is inferred\./,
    ],
  ])("classifies %s", (_name, outcome, reason, stages, expected) => {
    expect(InterpretationFor(outcome, stages as never, reason)).toMatch(expected);
  });

  it("does not treat unavailable preparation alone as economic insufficiency", () => {
    expect(InterpretationFor("GENERATED", [
      { key: "compile", status: "unavailable", reason: null },
    ] as never)).toMatch(/Outcome evidence is unavailable or non-terminal; no economic rejection is inferred\./);
  });

  it("explains later stages not reached without turning them into an economic rejection", () => {
    expect(InterpretationFor("CANDIDATE_REJECTED", [
      { key: "optimization", status: "not_reached", reason: "Earlier stage did not complete" },
    ] as never)).toMatch(/Later pipeline stages were not executed: no terminal economic gate rejection or approval is persisted\./);
  });

  it("renders not_reached stages as Not executed", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ candidate: { candidate_id: "candidate", id: 1, campaign_id: 1, state: "CANDIDATE_REJECTED", params: {}, lineage_strategy_id: null, generation: 1, optimization_passes: 0, parameter_count: 0, complexity_score: 0, created_at_utc: "now" }, outcome: "CANDIDATE_REJECTED", outcome_reason: "No later evidence was persisted.", timeline: [{ key: "oos", label: "OOS", status: "not_reached", reason: "Earlier stage did not complete", occurred_at_utc: null, source: "stored", metrics: [], thresholds: [] }], report_slugs: [], optimization_attempts: [], design: null, limitations: [], screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null, optimization_trials: [] }), { status: 200 }));
    render(<MemoryRouter initialEntries={["/candidates/candidate"]}><Routes><Route path="*" element={<ResultsViewerPage source={{ mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("OOS: Not executed")).toBeInTheDocument();
    expect(screen.getByText(/Later pipeline stages were not executed/)).toBeInTheDocument();
  });

  it("does not construct a selected-campaign link for a null source campaign", () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({}), { status: 200 }));
    render(<MemoryRouter><ResultsViewerPage source={{ mode: "read_only", source_id: "archive", campaign_id: null, database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }} /></MemoryRouter>);
    expect(screen.queryByRole("link", { name: "Selected campaign" })).not.toBeInTheDocument();
  });

  it("keeps the viewer header around the read-only design route", () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({}), { status: 200 }));
    render(<MemoryRouter initialEntries={["/designs/design"]}><Routes><Route path="*" element={<ResultsViewerPage source={{ mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }} />} /></Routes></MemoryRouter>);
    expect(screen.getByText("Read-only results viewer")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Results viewer navigation" })).toBeInTheDocument();
  });

  it.each([
    ["/final-results/candidate", "/api/final-results/sources/operational/candidate"],
    ["/final-results/pilot/candidate", "/api/final-results/sources/pilot/candidate"],
  ])("routes %s to that source's typed detail", async (route, expected) => {
    const fetch = vi.fn(async (url: string) => new Response(JSON.stringify(String(url).includes("/dossier") ? {
      candidate: { candidate_id: "candidate", id: 1, campaign_id: 1, state: "CANDIDATE_REJECTED", params: {}, lineage_strategy_id: null, generation: 1, optimization_passes: 0, parameter_count: 0, complexity_score: 0, created_at_utc: "now" },
      outcome: "CANDIDATE_REJECTED", outcome_reason: "oos failed", timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [], screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null, optimization_trials: [],
    } : {
      candidate_id: "candidate", campaign_id: "camp", verdict: "rejected", completion: "complete",
      evidence_integrity: "inconclusive", final_oos_recorded_at_utc: "2026-01-01", strategy_id: "design",
      strategy_version: 2, symbol: "EURUSD", timeframe: "H1", total_net_profit: -15, profit_factor: null,
      return_to_max_drawdown: null, max_drawdown: null, max_drawdown_percent: null, total_trades: 3,
      final_oos_metrics: null,
      artifacts: { approved_package: { available: false }, final_oos_metrics: { available: false } },
    }), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    render(<MemoryRouter initialEntries={[route]}><Routes><Route path="*" element={<ResultsViewerPage source={{ mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }} />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("Recorded final evaluation")).toBeInTheDocument();
    expect(screen.getByText("Read-only results viewer")).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith(expected, undefined);
    if (route.split("/").length === 4) {
      expect(fetch.mock.calls.map(([url]) => String(url)).some((url) => url.includes("/dossier"))).toBe(false);
    }
  });
});
