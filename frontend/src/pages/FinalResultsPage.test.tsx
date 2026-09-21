import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FinalResultsPage } from "./FinalResultsPage";

function item(candidateId: string) {
  return { candidate_id: candidateId, campaign_id: "camp", verdict: "approved", completion: "complete", evidence_integrity: "verified", final_oos_recorded_at_utc: "2026-01-01", strategy_id: "design", strategy_version: 2, symbol: "EURUSD", timeframe: "H1", total_net_profit: 15, profit_factor: null, return_to_max_drawdown: null, max_drawdown: null, max_drawdown_percent: null, total_trades: 3 };
}

function Location() {
  const location = useLocation();
  return <output data-testid="location">{location.search}</output>;
}

function renderPage(entry = "/final-results?verdict=approved") {
  return render(<MemoryRouter initialEntries={[entry]}><FinalResultsPage /><Location /></MemoryRouter>);
}

describe("FinalResultsPage", () => {
  it("uses backend counters rather than page length and exposes labelled URL-backed filters", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ items: [item("cand")], total: 8, counters: { approved: 6, rejected: 2, total: 8 }, asset_counts: [{ symbol: "EURUSD", timeframe: "H1", count: 8 }], limit: 25, offset: 0 }), { status: 200 }));
    renderPage();
    expect(await screen.findByLabelText("Catalogue totals")).toHaveTextContent("8 completed final evaluations");
    expect(screen.getByLabelText("Verdict")).toHaveValue("approved");
    expect(screen.getAllByText("Approved for demo")).toHaveLength(2);
    expect(screen.getByText("EURUSD H1 (8)")).toBeInTheDocument();
  });

  it("keeps explicit pagination offsets in the URL and fetches each page", async () => {
    const fetch = vi.fn(async (url: string) => {
      const offset = new URL(url, "http://example.test").searchParams.get("offset");
      const page = offset === "25" ? item("second-page") : item("first-page");
      return new Response(JSON.stringify({ items: [page], total: 50, counters: { approved: 50, rejected: 0, total: 50 }, asset_counts: [], limit: 25, offset: Number(offset ?? 0) }), { status: 200 });
    });
    vi.stubGlobal("fetch", fetch);
    const user = userEvent.setup();
    renderPage("/final-results?offset=0");
    expect(await screen.findByRole("link", { name: "design v2" })).toHaveAttribute("href", "/final-results/first-page");
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByRole("link", { name: "design v2" })).toHaveAttribute("href", "/final-results/second-page");
    expect(screen.getByTestId("location")).toHaveTextContent("?offset=25");
    await user.click(screen.getByRole("button", { name: "Previous" }));
    expect(await screen.findByRole("link", { name: "design v2" })).toHaveAttribute("href", "/final-results/first-page");
    expect(screen.getByTestId("location")).toHaveTextContent("?offset=0");
    expect(fetch).toHaveBeenCalledWith("/api/final-results?limit=25&offset=25", undefined);
  });

  it("resets pagination when a filter changes", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ items: [item("filtered")], total: 50, counters: { approved: 50, rejected: 0, total: 50 }, asset_counts: [], limit: 25, offset: 25 }), { status: 200 }));
    const user = userEvent.setup();
    renderPage("/final-results?offset=25");
    await screen.findByLabelText("Catalogue totals");
    await user.selectOptions(screen.getByLabelText("Verdict"), "approved");
    expect(screen.getByTestId("location")).toHaveTextContent("?verdict=approved");
  });
});
