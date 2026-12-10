import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { reportResponse } from "../test/fixtures";
import { EvaluationDossier, MetricTable, ReportCatalogue } from "./EvaluationDossier";
import { candidateResponse } from "../test/fixtures";
import type {
  CandidateDossierResponse,
  RoleSnapshotGroupProjection,
  RoleSnapshotMetricProjection,
  RoleSnapshotProjection,
  RoleSnapshotRoleEntryProjection,
  RoleSnapshotsProjection,
} from "../api/types";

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
  it("explains true walk-forward rejection and budget pause without hiding the persisted reasons", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]))));
    render(<MemoryRouter><EvaluationDossier dossier={{
      candidate: candidateResponse({ state: "CANDIDATE_REJECTED" }), outcome: "CANDIDATE_REJECTED",
      outcome_reason: "true_walk_forward:rejected:quantity=total_forward_net_profit:value=-5:threshold=0.0",
      timeline: [{ key: "test", label: "Pipeline", status: "failed", reason: "true-walk-forward-budget-unavailable",
        occurred_at_utc: null, source: "transition_log", metrics: [], thresholds: [] }],
      optimization_attempts: [], optimization_trials: [], design: null, report_slugs: [], limitations: [],
      screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null,
    }} /></MemoryRouter>);
    expect(screen.getByText(/Forward net profit: -5 \(required: greater than 0\)/)).toBeInTheDocument();
    const details = screen.getByText("Technical details").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(details).toHaveTextContent("quantity=total_forward_net_profit:value=-5:threshold=0.0");
    expect(screen.getByText(/Model4 dispatch budget unavailable/)).toHaveTextContent("true-walk-forward-budget-unavailable");
    expect(screen.queryByRole("region", { name: "True walk-forward result" })).not.toBeInTheDocument();
  });
  it("formats multiple rejection quantities and leaves unknown reasons raw", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]))));
    const dossier = {
      candidate: candidateResponse(), outcome: "CANDIDATE_REJECTED",
      outcome_reason: "true_walk_forward:rejected:quantity=profitable_forward_fraction:value=0.5:threshold=0.75;quantity=max_forward_profit_share:value=0.62:threshold=0.5",
      timeline: [], optimization_attempts: [], optimization_trials: [], design: null, report_slugs: [], limitations: [],
      screening: null, funnel_calibration: null, professional_summary: null, professional_evidence: null,
    } as CandidateDossierResponse;
    const { rerender } = render(<MemoryRouter><EvaluationDossier dossier={dossier} /></MemoryRouter>);
    expect(screen.getByText(/Profitable windows: 50 % \(required: at least 75 %\)/)).toHaveTextContent("Largest window profit share: 62 % (maximum 50 %)");
    const raw = "true_walk_forward:rejected:quantity=unknown:value=1:threshold=0";
    rerender(<MemoryRouter><EvaluationDossier dossier={{...dossier, outcome_reason: raw}} /></MemoryRouter>);
    expect(screen.getByText(raw)).toBeInTheDocument();
    expect(screen.queryByText("Technical details")).not.toBeInTheDocument();
  });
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
        walk_forward_checkpoints: [
          { kind: "TRIAL", fold_index: 0, ordinal: 1, payload: { metrics: { net_profit: 999, total_trades: 99 } }, payload_sha256: "f".repeat(64) },
          { kind: "VALIDATION", fold_index: 0, ordinal: 0, payload: { metrics: { net_profit: 42, total_trades: 12 } }, payload_sha256: "a".repeat(64) },
          { kind: "VALIDATION", fold_index: 1, ordinal: 0, payload: { metrics: { net_profit: -5, total_trades: 0 } }, payload_sha256: "b".repeat(64) },
        ],
      }, optimization_trials: [],
    }} /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Evidence overview" })).toBeInTheDocument();
    expect(screen.getByText("Review approved package and reproducibility lineage.")).toBeInTheDocument();
    const wfo = screen.getByRole("region", { name: "True walk-forward result" });
    expect(wfo).toHaveTextContent("Evidence integrity: PASS");
    expect(wfo).not.toHaveTextContent("Gate verdict:");
    expect(within(wfo).getByText("Technical details").closest("details")).not.toHaveAttribute("open");
    expect(wfo).toHaveTextContent("record 9");
    expect(within(wfo).getByRole("table")).toHaveTextContent("Window 1");
    expect(within(wfo).getByRole("table")).toHaveTextContent("Window 2");
    expect(within(wfo).getByRole("table")).toHaveTextContent("+42.00");
    expect(within(wfo).getByRole("table")).toHaveTextContent("-5.00");
    expect(within(wfo).getByRole("table")).toHaveTextContent("12");
    expect(within(wfo).getByRole("table")).not.toHaveTextContent("999");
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

describe("funnel search-cost evidence", () => {
  it("shows selection and validation counts without inventing significance in the dossier", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), { status: 200 })));
    const dossier = {
      candidate: candidateResponse(), outcome: "CANDIDATE_REJECTED", outcome_reason: "Persisted.",
      timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
      screening: null, funnel_calibration: null, professional_summary: null, optimization_trials: [],
      professional_evidence: {
        integrity: "PASS", next_action: "Review", oos_status: "PASS", total_search_cost: 4,
        staged_search: { integrity: "PASS", selection_total: 4, categories: {}, validation_counts: {}, roots: {}, policy: {}, shortlist: null, attempts: [] },
        profile: null, causality: null, true_walk_forward: null, attempts: [], walk_forward_checkpoints: [], summary_lineage_sha256: null,
        funnel_search_cost: { source: "funnel-grid", status: "complete", reason: null, trial_count: 4, selection_counts: { screening_model1_m1_ohlc: 3, winner_revalidation_model4: 1, wfo_selection_model4: 2, wfo_training_model4: 1, unknown_category: 7 }, validation_counts: { final_oos_model4: 1, wfo_validation_model4: 2 } },
      },
    } as CandidateDossierResponse;
    const { rerender } = render(<MemoryRouter><EvaluationDossier dossier={dossier} /></MemoryRouter>);
    expect(screen.getByText("Funnel grid")).toBeInTheDocument();
    expect(screen.getByText("Trial count").nextElementSibling).toHaveTextContent("4");
    expect(screen.getByText("M1 screening (grid points): 3")).toBeInTheDocument();
    expect(screen.getByText("Model 4 final OOS: 1")).toBeInTheDocument();
    expect(screen.getByText("Model 4 winner revalidation: 1")).toBeInTheDocument();
    expect(screen.getByText("Model 4 true walk-forward training: 2")).toBeInTheDocument();
    expect(screen.getByText("Model 4 true walk-forward training: 1")).toBeInTheDocument();
    expect(screen.getByText("Model 4 true walk-forward validation: 2")).toBeInTheDocument();
    expect(screen.getByText("unknown category: 7")).toBeInTheDocument();
    expect(screen.getByText("Approximate search-cost evidence — not a gate")).toBeInTheDocument();
    rerender(<MemoryRouter><EvaluationDossier dossier={{ ...dossier, professional_evidence: { ...dossier.professional_evidence!, funnel_search_cost: { source: "funnel-grid", status: "unavailable", reason: "Missing receipts", trial_count: null, selection_counts: {}, validation_counts: {} } } }} /></MemoryRouter>);
    expect(screen.getByText("Unavailable — Missing receipts")).toBeInTheDocument();
    expect(screen.queryByText("Trial count")).not.toBeInTheDocument();
    rerender(<MemoryRouter><EvaluationDossier dossier={{ ...dossier, professional_evidence: { ...dossier.professional_evidence!, funnel_search_cost: null } }} /></MemoryRouter>);
    expect(screen.queryByText("Funnel grid")).not.toBeInTheDocument();
  });

  it("shows report-specific undeflated and deflated confidence together", async () => {
    const report = { ...reportResponse(), slug: "candidate-1", funnel_search_cost: { source: "funnel-grid", status: "complete", reason: null, trial_count: 4, selection_counts: { screening_model1_m1_ohlc: 4 }, validation_counts: {}, undeflated_confidence: 0.8, deflated_confidence: 0.3 } };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([report]), { status: 200, headers: { "Content-Type": "application/json" } })));
    render(<MemoryRouter><ReportCatalogue slugs={["candidate-1"]} /></MemoryRouter>);
    expect(await screen.findByText("Undeflated confidence: 0.8 · Deflated confidence: 0.3")).toBeInTheDocument();
    expect(screen.getByText("Trial count").nextElementSibling).toHaveTextContent("4");
    expect(screen.getByText("Approximate search-cost evidence — not a gate")).toBeInTheDocument();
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

describe("retained-extension metrics with a foreign or hostile payload", () => {
  const hostile = "<script>alert('registry')</script>";

  function metric(
    overrides: Partial<RoleSnapshotMetricProjection> = {},
  ): RoleSnapshotMetricProjection {
    return {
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
      ...overrides,
    };
  }

  function snapshot(role: string, groups: RoleSnapshotGroupProjection[]): RoleSnapshotProjection {
    return {
      available: true,
      unavailable_reason: null,
      unavailable_detail: null,
      identity: {
        candidate_id: "cand/exact",
        run_identity: "run-identity-1",
        stage: "in-sample",
        role,
        attempt_identity: null,
        schema_version: 1,
        calculation_version: "calc-v1",
        rich_calculation_version: "rich-v1",
      },
      evidence: null,
      context: null,
      groups,
      panels: [],
      summary: {
        available: false,
        unavailable_reason: "this_extension_version_predates_the_summary_section",
        values: [],
        timestamps: [],
        time_context: null,
      },
      notes: [],
    };
  }

  function entry(
    role: string,
    label: string,
    scopedCandidateId: string,
    scopedRow: number,
    groups: RoleSnapshotGroupProjection[],
  ): RoleSnapshotRoleEntryProjection {
    return {
      role,
      label,
      stage: "in-sample",
      scoped_candidate_db_id: scopedRow,
      scoped_candidate_id: scopedCandidateId,
      backtest_id: null,
      run_identity: "run-identity-1",
      attempt_identity: null,
      scoped_attempt_identity: null,
      availability: "available",
      unavailable_reason: null,
      unavailable_detail: null,
      authentication: { available: false, status: "not_applicable", limitation: null },
      snapshot: snapshot(role, groups),
    };
  }

  function articleFor(label: string): HTMLElement {
    const heading = screen.getByRole("heading", { level: 4, name: label });
    const article = heading.closest("article");
    if (!article) throw new Error(`no article for role ${label}`);
    return article as HTMLElement;
  }

  it("escapes hostile text and keeps each role's own scope, registry and sample", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    const snapshots: RoleSnapshotsProjection = {
      available: true,
      label: "Contexto y extensión retenida por rol",
      note: "Cada rol responde con la extensión que su propia ejecución retuvo.",
      columns: { metric: "Métrica" },
      identity_labels: { role: "Rol" },
      context_labels: {},
      roles: [
        entry("initial_is", "IS inicial M1", "cand/exact", 1, [
          {
            key: "economy",
            label: "Economía",
            metrics: [
              metric({
                registry: "native_snapshot",
                source: "native_mt5",
                meaning: `Native label ${hostile}`,
                quality_flags: ["partner_side_missing"],
                sample_size: null,
                sample_basis: "not_applicable",
                count_basis: "not_applicable",
                formula_version: "native-label-v1",
                value: null,
                status: "unavailable",
                reason: "native_label_missing",
              }),
            ],
          },
        ]),
        entry("final_oos", "OOS final", "cand/other", 9, [
          {
            key: "economy",
            label: "Economía",
            metrics: [
              metric({
                identifier: "trade_count",
                meaning: "Closing deals the summary counts as trades",
                value: 42,
              }),
            ],
          },
        ]),
      ],
    };
    const { container } = render(
      <MemoryRouter>
        <EvaluationDossier dossier={{
          candidate: candidateResponse({ candidate_id: "cand/exact" }),
          outcome: "CANDIDATE_REJECTED", outcome_reason: "Persisted.",
          timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
          screening: null, funnel_calibration: null, professional_summary: null,
          professional_evidence: null, optimization_trials: [], role_snapshots: snapshots,
        } as CandidateDossierResponse} />
      </MemoryRouter>,
    );

    // Hostile text is rendered as text: no element is created from it.
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(`Native label ${hostile}`)).toBeInTheDocument();

    const nativeArticle = articleFor("IS inicial M1");
    expect(within(nativeArticle).getByText("cand/exact (row 1)")).toBeInTheDocument();
    expect(within(nativeArticle).getByText("native mt5 · native snapshot")).toBeInTheDocument();
    expect(within(nativeArticle).getByText("unavailable · not applicable")).toBeInTheDocument();
    expect(within(nativeArticle).getByText("native-label-v1")).toBeInTheDocument();
    expect(within(nativeArticle).getByText("account_currency · USD")).toBeInTheDocument();
    // A flagged measurement keeps its flag in words, and a null keeps its own reason.
    expect(within(nativeArticle).getByText("unavailable · partner side missing"))
      .toBeInTheDocument();
    // The sibling role's scope and measurement never appear under this label.
    expect(within(nativeArticle).queryByText("cand/other (row 9)")).toBeNull();
    expect(
      within(nativeArticle).queryByText("Closing deals the summary counts as trades"),
    ).toBeNull();

    const derivedArticle = articleFor("OOS final");
    expect(within(derivedArticle).getByText("cand/other (row 9)")).toBeInTheDocument();
    expect(within(derivedArticle).getByText("rtb derived · rich")).toBeInTheDocument();
    expect(within(derivedArticle).getByText("1 · closing deal rows")).toBeInTheDocument();
    expect(within(derivedArticle).getByText("performance-summary-v1")).toBeInTheDocument();
    expect(within(derivedArticle).queryByText(`Native label ${hostile}`)).toBeNull();
  });

  it("names and focuses every table region it scrolls, and lists an attempt identity whole", () => {
    /* Each of these tables scrolls LOCALLY (`overflow-x: auto`), so each one has to
     * be reachable by keyboard and has to say which table it is. The tab stop was
     * already there; what was missing was the role -- an `aria-label` on a bare
     * `div` is not exposed at all, so the region was unnamed to a screen reader. */
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    const attemptId = "20260804-eurusd-d1-rsi2-connors-001-winner-revalidation-attempt-0f9c";
    const snapshots: RoleSnapshotsProjection = {
      available: true,
      label: "Contexto y extensión retenida por rol",
      note: "Cada rol responde con la extensión que su propia ejecución retuvo.",
      columns: { metric: "Métrica" },
      identity_labels: { role: "Rol" },
      context_labels: {},
      roles: [entry("initial_is", "IS inicial M1", "cand/exact", 1, [
        { key: "economy", label: "Economía", metrics: [metric()] },
      ])],
    };
    render(
      <MemoryRouter>
        <EvaluationDossier dossier={{
          candidate: candidateResponse({ candidate_id: "cand/exact" }),
          outcome: "CANDIDATE_REJECTED", outcome_reason: "Persisted.",
          timeline: [{
            key: "oos", label: "OOS", status: "failed", reason: null,
            occurred_at_utc: null, source: "persisted",
            metrics: [{
              label: "Net profit", value: 1, unit: null,
              provenance: "persisted.net_profit", unavailable_reason: null,
            }],
            thresholds: [],
          }],
          optimization_attempts: [], design: null, report_slugs: [], limitations: [],
          screening: null, funnel_calibration: null, professional_summary: null,
          professional_evidence: {
            integrity: "PASS", next_action: "Review the persisted conflict.",
            oos_status: "NOT_SPENT", total_search_cost: 1, summary_lineage_sha256: null,
            staged_search: {
              integrity: "PASS", selection_total: 0, categories: {},
              validation_counts: {}, roots: {}, policy: {},
              shortlist: { shortlist: [] }, attempts: [],
            },
            profile: null, causality: null, true_walk_forward: null,
            attempts: [{
              attempt_id: attemptId, stage: "winner-revalidation", ordinal: 1,
              state: "COMMITTED", verdict: "PASS", receipt_sha256: "e".repeat(64),
              evidence_valid: true, dispatched_at_utc: "2026-01-01T00:00:00Z",
              committed_at_utc: "2026-01-01T01:00:00Z",
            }],
            walk_forward_checkpoints: [],
          },
          optimization_trials: [{
            pass_number: 1, ordinal: 1, parameters: {}, metrics: {},
            verdict: "observed", tester_receipt_sha256: "receipt-1",
          }],
          role_snapshots: snapshots,
        } as CandidateDossierResponse} />
      </MemoryRouter>,
    );

    const timelineRegion = screen.getByRole("group", { name: "Persisted metric values" });
    expect(timelineRegion).toHaveAttribute("tabindex", "0");
    expect(within(timelineRegion).getByRole("table")).toBeInTheDocument();

    const roleRegion = screen.getByRole("group", { name: "Economía · IS inicial M1" });
    expect(roleRegion).toHaveAttribute("tabindex", "0");
    expect(within(roleRegion).getByRole("table")).toBeInTheDocument();

    const trialsRegion = screen.getByRole("group", { name: "Optimization trials" });
    expect(trialsRegion).toHaveAttribute("tabindex", "0");
    expect(within(trialsRegion).getByRole("table")).toBeInTheDocument();

    // The authenticated attempt list prints the identifier it was given, whole: a
    // shortened identity would be an unverifiable one, since it is the value a
    // reader takes to the receipt.
    const attempt = screen.getByText(attemptId);
    expect(attempt.tagName).toBe("STRONG");
    expect(attempt.closest("li")?.textContent).toContain(attemptId);
  });
});
