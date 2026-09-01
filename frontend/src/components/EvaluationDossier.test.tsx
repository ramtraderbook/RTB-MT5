import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { reportResponse } from "../test/fixtures";
import { EvaluationDossier, ReportCatalogue } from "./EvaluationDossier";
import { candidateResponse } from "../test/fixtures";

function renderCatalogue(slugs = ["cand-5"]) {
  return render(<MemoryRouter><ReportCatalogue slugs={slugs} /></MemoryRouter>);
}

describe("ReportCatalogue", () => {
  it("renders its loading state while the catalogue request is pending", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => undefined)));
    renderCatalogue();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("renders the shared error state when the catalogue request fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", {
      status: 500,
      headers: { "Content-Type": "application/json" },
    })));
    renderCatalogue();
    expect(await screen.findByRole("alert")).toHaveTextContent("Backend error");
  });

  it("distinguishes an empty catalogue from a catalogue with no matching reports", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("[]", {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })));
    const view = renderCatalogue();
    expect(await screen.findByText("No reports are available in the catalogue.")).toBeInTheDocument();

    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([reportResponse({ slug: "other" })]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })));
    view.unmount();
    renderCatalogue();
    expect(await screen.findByText("No reports match the persisted design or candidate identifiers.")).toBeInTheDocument();
  });

  it("visually groups pipeline reports apart from exploratory and auxiliary reports", async () => {
    const reports = [
      reportResponse({ slug: "cand-5", name: "pipeline.html", title: "Pipeline result" }),
      reportResponse({ slug: "cand-5", name: "explore.html", title: "Exploratory result", kind: "exploratory" }),
    ];
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(reports), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })));
    renderCatalogue();
    expect(await screen.findByRole("heading", { name: "Pipeline reports" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Exploratory and auxiliary reports" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Pipeline result" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Exploratory result" })).toBeInTheDocument();
  });
});

describe("professional decision summary", () => {
  it("renders independently verified lineage and the next operator action without controls", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    render(<MemoryRouter><EvaluationDossier dossier={{
      candidate: candidateResponse({ state: "APPROVED_FOR_DEMO" }),
      outcome: "APPROVED_FOR_DEMO", outcome_reason: "Authenticated approval.",
      timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
      screening: null, funnel_calibration: null,
      professional_summary: {
        status: "PASS", profile_conformance: "PASS", statistical_sufficiency: "PASS",
        causality: "PASS", true_walk_forward: "PASS", reproducibility: "PASS", blockers: [],
      },
      professional_evidence: {
        integrity: "PASS", next_action: "Review approved package and reproducibility lineage.",
        oos_status: "PASS", total_search_cost: 2, summary_lineage_sha256: "d".repeat(64),
        staged_search: {
          integrity: "PASS", selection_total: 9,
          categories: { screening_model1_m1_ohlc: 3, decisive_model4: 3, wfo_selection_model4: 3 },
          validation_counts: { wfo_validation_model4: 1, final_oos_model4: 1 },
          roots: { staged_plan_sha256: "1".repeat(64), promotion_sha256: "2".repeat(64) },
          policy: { objective_name: "net_profit" },
          shortlist: { shortlist: [{ ordinal: 1 }] },
          attempts: [{ attempt_ordinal: 1, category: "screening_model1_m1_ohlc",
            dispatch_id: "3".repeat(64), identity_sha256: "4".repeat(64), point_ordinal: 0,
            outcome_sha256: "5".repeat(64), receipt_sha256: "6".repeat(64),
            search_cost_charge: 1, status: "PASS" }],
        },
        profile: { profile_id: 7, profile_sha256: "a".repeat(64), model: 4, status: "PASS", fields: { terminal_id: { value: "research-1" } } },
        causality: { record_id: 8, status: "PASS", sha256: "b".repeat(64), recorded_at_utc: "2026-01-01T00:00:00Z" },
        true_walk_forward: { record_id: 9, status: "PASS", sha256: "c".repeat(64), recorded_at_utc: "2026-01-02T00:00:00Z" },
        attempts: [{ attempt_id: "attempt-wfo", stage: "true_walk_forward", ordinal: 1, state: "COMMITTED", verdict: "PASS", receipt_sha256: "e".repeat(64), evidence_valid: true, dispatched_at_utc: "2026-01-01T00:00:00Z", committed_at_utc: "2026-01-01T01:00:00Z" }],
        walk_forward_checkpoints: [{ kind: "TRIAL", fold_index: 0, ordinal: 1, payload: { score: 2 }, payload_sha256: "f".repeat(64) }],
      }, optimization_trials: [],
    }} /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Evidence lineage" })).toBeInTheDocument();
    expect(screen.getByText("Review approved package and reproducibility lineage.")).toBeInTheDocument();
    expect(screen.getByText("research-1")).toBeInTheDocument();
    expect(screen.getByText("attempt-wfo")).toBeInTheDocument();
    expect(screen.getByText("TRIAL fold 0 ordinal 1")).toBeInTheDocument();
    expect(screen.getByText(/screening model1 m1 ohlc: 3/i)).toBeInTheDocument();
    expect(screen.getByText(/decisive model4: 3/i)).toBeInTheDocument();
    expect(screen.getByText(/wfo selection model4: 3/i)).toBeInTheDocument();
    expect(screen.getByText(/wfo validation model4: 1/i)).toBeInTheDocument();
    expect(screen.getByText(/final oos model4: 1/i)).toBeInTheDocument();
    expect(screen.getByText(/staged plan sha256/i)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("leads with legacy evidence without inferring a pass", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    render(<MemoryRouter><EvaluationDossier dossier={{
      candidate: candidateResponse({ state: "APPROVED_FOR_DEMO" }),
      outcome: "APPROVED_FOR_DEMO", outcome_reason: "Legacy approval.",
      timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
      screening: null, funnel_calibration: null,
      professional_summary: {
        status: "LEGACY", profile_conformance: "LEGACY", statistical_sufficiency: "LEGACY",
        causality: "LEGACY", true_walk_forward: "LEGACY", reproducibility: "LEGACY",
        blockers: ["Legacy candidate predates professional evidence."],
      }, professional_evidence: null, optimization_trials: [],
    }} /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Decision summary" })).toBeInTheDocument();
    expect(screen.getByText("Legacy candidate predates professional evidence.")).toBeInTheDocument();
    expect(screen.queryByText("Professional evidence: PASS")).not.toBeInTheDocument();
  });
});
