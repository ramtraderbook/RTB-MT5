import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { reportResponse } from "../test/fixtures";
import { EvaluationDossier, MetricTable, ReportCatalogue } from "./EvaluationDossier";
import { candidateResponse } from "../test/fixtures";
import type { CandidateDossierResponse } from "../api/types";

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
    expect(screen.getByRole("heading", { name: "Evidence overview" })).toBeInTheDocument();
    expect(screen.getByText("Review approved package and reproducibility lineage.")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByText("Technical evidence and lineage"));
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

  it("places outcome context and visible caveats before technical lineage", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    const user = userEvent.setup();
    const { container } = render(<MemoryRouter><EvaluationDossier dossier={{
      candidate: candidateResponse({ id: 9, candidate_id: "candidate/exact", state: "CANDIDATE_REJECTED" }),
      outcome: "CANDIDATE_REJECTED", outcome_reason: "Persisted outcome differs from evidence.",
      timeline: [], optimization_attempts: [], report_slugs: [], screening: null, funnel_calibration: null,
      design: { design_id: "design/exact", campaign_id: "campaign/exact", status: "GENERATED", candidate_id: "candidate/exact", failure_stage: null, created_at_utc: "2026", finalized_at_utc: null },
      limitations: [{ key: "balance_not_equity", title: "Balance limitation", explanation: "Persisted limitation explanation." }],
      professional_summary: {
        status: "PASS", profile_conformance: "PASS", statistical_sufficiency: "FAIL",
        causality: "INCONCLUSIVE", true_walk_forward: "PASS", reproducibility: "PASS", blockers: ["Persisted blocker."],
      },
      professional_evidence: {
        integrity: "INCONCLUSIVE", next_action: "Review the persisted conflict.", oos_status: "NOT_SPENT",
        total_search_cost: 4, summary_lineage_sha256: "d".repeat(64),
        staged_search: {
          integrity: "INCONCLUSIVE", selection_total: 2, categories: { decisive_model4: 2 },
          validation_counts: { final_oos_model4: 1 }, roots: { staged_plan_sha256: "1".repeat(64) },
          policy: { objective_name: "net_profit" }, shortlist: { shortlist: [{ ordinal: 1 }] }, attempts: [],
        },
        profile: { profile_id: 7, profile_sha256: "a".repeat(64), model: 4, status: "PASS", fields: { terminal_id: { value: "research-1" } } },
        causality: null, true_walk_forward: null, attempts: [], walk_forward_checkpoints: [],
      }, optimization_trials: [],
    }} /></MemoryRouter>);

    const orderedSections = [
      "candidate/exact", "Outcome:", "Reason:", "Campaign:", "Design:", "Decision summary",
      "Analytical limitations", "Evidence overview", "Evaluation timeline", "Reports",
      "Optimization attempts", "Optimization trials", "Technical evidence and lineage",
    ];
    const text = container.textContent ?? "";
    for (let index = 1; index < orderedSections.length; index += 1) {
      expect(text.indexOf(orderedSections[index - 1])).toBeLessThan(text.indexOf(orderedSections[index]));
    }
    expect(text.indexOf("Persisted outcome differs from evidence.")).toBeLessThan(text.indexOf("Decision summary"));
    expect(text.indexOf("Balance limitation")).toBeLessThan(text.indexOf("Technical evidence and lineage"));
    expect(text.indexOf("Persisted limitation explanation.")).toBeLessThan(text.indexOf("Technical evidence and lineage"));
    expect(text.indexOf("Persisted limitation explanation.")).toBeLessThan(text.indexOf("1".repeat(64)));
    expect(screen.getByRole("link", { name: "campaign/exact" })).toHaveAttribute("href", "/campaigns/campaign%2Fexact");
    expect(screen.getByRole("link", { name: "design/exact" })).toHaveAttribute("href", "/designs/design%2Fexact");

    const decisionSummary = screen.getByRole("heading", { name: "Decision summary" }).parentElement!;
    expect([...decisionSummary.querySelectorAll("dt")].map((term) => term.textContent)).toEqual([
      "profile conformance", "statistical sufficiency", "causality", "true walk forward", "reproducibility",
    ]);
    expect([...decisionSummary.querySelectorAll("dd")].map((definition) => definition.textContent)).toEqual([
      "PASS", "FAIL", "INCONCLUSIVE", "PASS", "PASS",
    ]);
    expect(decisionSummary).toHaveTextContent("Persisted blocker.");

    const evidenceOverview = screen.getByRole("region", { name: "Evidence overview" });
    expect(evidenceOverview).toHaveTextContent("IntegrityINCONCLUSIVE");
    expect(evidenceOverview).toHaveTextContent("Staged-search integrityINCONCLUSIVE");
    expect(evidenceOverview).toHaveTextContent("Next actionReview the persisted conflict.");
    expect(evidenceOverview).toHaveTextContent("OOSNOT_SPENT");
    expect(evidenceOverview).toHaveTextContent("Total search cost4");

    const disclosure = container.querySelector("details.technical-evidence");
    const summary = disclosure?.querySelector("summary") as HTMLElement | null;
    expect(disclosure).not.toHaveAttribute("open");
    expect(summary?.tagName).toBe("SUMMARY");
    expect(disclosure?.firstElementChild).toBe(summary);
    const keysReachingSummary: string[] = [];
    summary?.addEventListener("keydown", (event) => {
      keysReachingSummary.push(event.key);
    });
    // jsdom does not include native summary elements in sequential tab navigation
    // or model their built-in Enter/Space toggle behavior.
    summary?.focus();
    expect(summary).toHaveFocus();
    await user.keyboard("{Enter} ");
    expect(keysReachingSummary).toContain("Enter");
    expect(keysReachingSummary).toContain(" ");
    expect(disclosure).not.toHaveAttribute("open");
  });

  it("shows evidence overview when no professional summary was persisted", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    render(<MemoryRouter><EvaluationDossier dossier={{
      candidate: candidateResponse({ candidate_id: "candidate-no-summary" }),
      outcome: "CANDIDATE_REJECTED", outcome_reason: "Persisted rejection.",
      timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
      screening: null, funnel_calibration: null, professional_summary: null, optimization_trials: [],
      professional_evidence: {
        integrity: "INCONCLUSIVE", next_action: "Await persisted evidence.", oos_status: "NOT_SPENT",
        total_search_cost: 0, summary_lineage_sha256: null,
        staged_search: { integrity: "INCONCLUSIVE", selection_total: 0, categories: {}, validation_counts: {}, roots: {}, policy: {}, shortlist: { shortlist: [] }, attempts: [] },
        profile: null, causality: null, true_walk_forward: null, attempts: [], walk_forward_checkpoints: [],
      },
    }} /></MemoryRouter>);

    expect(screen.queryByRole("heading", { name: "Decision summary" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Evidence overview" })).toHaveTextContent("Await persisted evidence.");
    expect(screen.getByText("Design lineage unavailable for this legacy candidate.")).toBeInTheDocument();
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

describe("dossier metric values and optimization trials", () => {
  it("keeps unavailable reasons and source while formatting metric values without converting ratios", () => {
    render(<MetricTable metrics={[
      { label: "Profit factor", value: 1.234567, unit: "ratio", provenance: "persisted.source", unavailable_reason: null },
      { label: "Maximum drawdown", value: null, unit: "account currency", provenance: "persisted.missing", unavailable_reason: "Not measured." },
    ]} />);

    expect(screen.getByText("1.2346 ratio")).toBeInTheDocument();
    expect(screen.queryByText("123.46%")).not.toBeInTheDocument();
    expect(screen.getByText("persisted.source")).toBeInTheDocument();
    expect(screen.getByText("Not measured.")).toBeInTheDocument();
    expect(screen.getByText("persisted.missing")).toBeInTheDocument();
  });

  it("keeps dossier thresholds exact instead of applying metric rounding", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    render(<MemoryRouter><EvaluationDossier dossier={{
      candidate: candidateResponse(), outcome: "CANDIDATE_REJECTED", outcome_reason: "Persisted.",
      timeline: [{
        key: "oos", label: "OOS", status: "failed", reason: null, occurred_at_utc: null,
        source: "persisted", metrics: [],
        thresholds: [{ label: "Profit factor", value: 1.234567, unit: "ratio" }],
      }],
      optimization_attempts: [], design: null, report_slugs: [], limitations: [], screening: null,
      funnel_calibration: null, professional_summary: null, professional_evidence: null, optimization_trials: [],
    } as CandidateDossierResponse} /></MemoryRouter>);

    expect(screen.getByText("Threshold — Profit factor: 1.234567 ratio")).toBeInTheDocument();
    expect(screen.queryByText("Threshold — Profit factor: 1.2346 ratio")).not.toBeInTheDocument();
  });

  it("paginates optimization trials and resets when dossier trials change", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    const trials = Array.from({ length: 26 }, (_, index) => ({
      pass_number: 1, ordinal: index + 1, parameters: { period: index + 1 }, metrics: {},
      verdict: "observed", tester_receipt_sha256: `receipt-${index + 1}`,
    }));
    const dossier = {
      candidate: candidateResponse(), outcome: "CANDIDATE_REJECTED", outcome_reason: "Persisted.",
      timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
      screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null,
      optimization_trials: trials,
    } as CandidateDossierResponse;
    const user = userEvent.setup();
    const { rerender } = render(<MemoryRouter><EvaluationDossier dossier={dossier} /></MemoryRouter>);

    expect(screen.getByText("Showing 1-25 of 26 optimization trials.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next optimization trials page" }));
    expect(screen.getByText("Showing 26 of 26 optimization trials.")).toBeInTheDocument();
    expect(screen.getByText("receipt-26")).toBeInTheDocument();

    rerender(<MemoryRouter><EvaluationDossier dossier={{ ...dossier, optimization_trials: trials.slice(0, 1) }} /></MemoryRouter>);
    expect(screen.getByText("Showing 1 of 1 optimization trials.")).toBeInTheDocument();
    expect(screen.getByText("receipt-1")).toBeInTheDocument();
  });
});
