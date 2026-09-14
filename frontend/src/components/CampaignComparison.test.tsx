import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CampaignComparison } from "./CampaignComparison";
import { reportResponse } from "../test/fixtures";
import type { CampaignComparisonResponse, ReportResponse } from "../api/types";

function comparisonRows(count = 3): CampaignComparisonResponse {
  return {
    campaign_id: "camp-1",
    rows: Array.from({ length: count }, (_, index) => ({
      design_id: `design-${index + 1}`,
      candidate_id: index === 0 ? "candidate-1" : null,
      outcome: index === 1 ? "GENERATION_FAILED" : "APPROVED_FOR_DEMO",
      reason: index === 1 ? "compile" : "approved",
      metrics: index === 0
        ? [{ label: "Maximum drawdown", value: 120, unit: "account currency", provenance: "oos_results.metrics_json.max_drawdown", unavailable_reason: null }]
        : [{ label: "Maximum drawdown", value: null, unit: "account currency", provenance: "strategy_designs", unavailable_reason: "No OOS drawdown was measured." }],
      report_slugs: index === 0 ? ["candidate-1"] : ["candidate-10"],
    })),
  };
}

function renderComparison(comparison: CampaignComparisonResponse, reports: ReportResponse[] = []) {
  const fetch = vi.fn(async () => new Response(JSON.stringify(reports), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  }));
  vi.stubGlobal("fetch", fetch);
  return {
    fetch,
    user: userEvent.setup(),
    ...render(<MemoryRouter><CampaignComparison comparison={comparison} /></MemoryRouter>),
  };
}

describe("CampaignComparison", () => {
  it("filters by exact local identity/outcome while retaining the unfiltered first-row header and missing evidence", async () => {
    const { user } = renderComparison(comparisonRows());
    expect(await screen.findByRole("columnheader", { name: "Maximum balance drawdown" })).toBeInTheDocument();

    await user.type(screen.getByLabelText("Candidate or design ID"), "design-2");
    expect(screen.getByText("Showing 1 of 1 matching rows (3 persisted).")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /design-2/ })).toHaveTextContent("No OOS drawdown was measured.");
    expect(screen.queryByRole("row", { name: /design-1/ })).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Outcome"), "GENERATION_FAILED");
    expect(screen.getByRole("row", { name: /design-2/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reset filters" }));
    expect(screen.getByText("Showing 1-3 of 3 persisted rows.")).toBeInTheDocument();
  });

  it("keeps persisted order and resets pagination when filters change", async () => {
    const { user } = renderComparison(comparisonRows(26));
    expect(await screen.findByText("Showing 1-25 of 26 persisted rows.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByText("Showing 26 of 26 persisted rows.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Candidate or design ID"), "candidate-1");
    expect(screen.getByText("Showing 1 of 1 matching rows (26 persisted).")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /design-1/ })).toBeInTheDocument();
  });

  it("uses one global catalogue request, rejects near slug matches, and keeps the API-prefixed exact report URL", async () => {
    const reports = [
      reportResponse({ slug: "candidate-10", title: "Near match", url: "/reports/candidate-10/near.html" }),
      reportResponse({ slug: "candidate-1", title: "Exact report", kind: "pipeline", url: "/reports/candidate-1/exact.html" }),
    ];
    const comparison = comparisonRows();
    comparison.rows[1].report_slugs = ["unrelated-2"];
    comparison.rows[2].report_slugs = ["unrelated-3"];
    const { fetch } = renderComparison(comparison, reports);
    const report = await screen.findByRole("link", { name: /Exact report/ });
    expect(report).toHaveAttribute("href", "/api/reports/candidate-1/exact.html");
    expect(screen.queryByRole("link", { name: /Near match/ })).toBeNull();
    expect(report).toHaveTextContent("pipeline");
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("keeps first-row headers and relative order when a filter shows later heterogeneous rows", async () => {
    const comparison = comparisonRows();
    comparison.rows[0].metrics = [{ label: "Maximum drawdown", value: 120, unit: "account currency", provenance: "oos", unavailable_reason: null }];
    comparison.rows[1].metrics = [{ label: "Profit factor", value: 1.4, unit: null, provenance: "oos", unavailable_reason: null }];
    comparison.rows[2].metrics = [{ label: "Profit factor", value: 1.2, unit: null, provenance: "oos", unavailable_reason: null }];
    comparison.rows[1].design_id = "later-match-a";
    comparison.rows[2].design_id = "later-match-b";
    const { user } = renderComparison(comparison);
    await screen.findByRole("columnheader", { name: "Maximum drawdown" });

    await user.type(screen.getByLabelText("Candidate or design ID"), "later-match");
    expect(screen.getByRole("columnheader", { name: "Maximum drawdown" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Profit factor" })).not.toBeInTheDocument();
    const filteredRows = screen.getAllByRole("row").filter((row) => row.textContent?.includes("later-match"));
    expect(filteredRows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("later-match-a"),
      expect.stringContaining("later-match-b"),
    ]);
  });

  it("keeps comparison rows usable while the catalogue loads or fails", async () => {
    const pending = new Promise<Response>(() => undefined);
    vi.stubGlobal("fetch", vi.fn(() => pending));
    const { unmount } = render(<MemoryRouter><CampaignComparison comparison={comparisonRows()} /></MemoryRouter>);
    expect(screen.getByRole("row", { name: /design-1/ })).toBeInTheDocument();
    expect(screen.getAllByText("Report catalogue loading.")).toHaveLength(1);
    expect(screen.queryByText("Catalogue loading.")).toBeNull();
    unmount();

    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "catalogue unavailable" }), {
      status: 503,
      headers: { "Content-Type": "application/json" },
    })));
    render(<MemoryRouter><CampaignComparison comparison={comparisonRows()} /></MemoryRouter>);
    expect(screen.getByRole("row", { name: /design-1/ })).toBeInTheDocument();
    expect(await screen.findByText(/Report catalogue unavailable:/)).toBeInTheDocument();
    expect(screen.getAllByText(/Report catalogue unavailable:/)).toHaveLength(1);
    expect(screen.queryByText("Report catalogue unavailable.")).toBeNull();
  });

  it("separates the Reports header from its one global catalogue status", async () => {
    renderComparison(comparisonRows());

    const header = screen.getByRole("columnheader", { name: "Reports" });
    expect(header).toHaveAttribute("aria-labelledby", "comparison-reports-heading");
    expect(header.querySelector(".comparison-report-heading")).toHaveTextContent("Reports");
    expect(await screen.findByRole("alert", { name: "Report catalogue status" })).toHaveTextContent("Report catalogue is empty.");
    expect(screen.getAllByRole("alert", { name: "Report catalogue status" })).toHaveLength(1);
  });

  it("distinguishes an empty catalogue from a row without matching reports", async () => {
    const { unmount } = renderComparison(comparisonRows());
    expect(await screen.findByText("Report catalogue is empty.")).toBeInTheDocument();
    expect(screen.queryByText("No matching reports.")).toBeNull();
    unmount();

    renderComparison(comparisonRows(), [reportResponse({ slug: "unrelated", title: "Other report" })]);
    expect(await screen.findAllByText("No matching reports.")).toHaveLength(3);
    expect(screen.queryByText("Report catalogue is empty.")).toBeNull();
  });

  it("resets a stale page when comparison rows change", async () => {
    const { user, rerender } = renderComparison(comparisonRows(26));
    await screen.findByText("Showing 1-25 of 26 persisted rows.");
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByText("Page 2 of 2")).toBeInTheDocument();

    rerender(<MemoryRouter><CampaignComparison comparison={comparisonRows(1)} /></MemoryRouter>);
    expect(screen.getByText("Page 1 of 1")).toBeInTheDocument();
    rerender(<MemoryRouter><CampaignComparison comparison={comparisonRows(26)} /></MemoryRouter>);
    expect(screen.getByText("Page 1 of 2")).toBeInTheDocument();
  });
});
