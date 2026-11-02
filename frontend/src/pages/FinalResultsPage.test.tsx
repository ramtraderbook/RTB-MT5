import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { FinalResultsPage } from "./FinalResultsPage";

function reportItem(overrides: Record<string, unknown> = {}) {
  return {
    candidate_id: "cand",
    campaign_id: "camp",
    verdict: "approved",
    symbol: "EURUSD",
    timeframe: "H1",
    strategy_id: "design",
    display_name: "Design",
    design_id: "design-1",
    completed_at_utc: "2026-01-01T00:00:00Z",
    metrics: {
      total_net_profit: 15,
      return_to_max_drawdown: null,
      max_drawdown: null,
      max_drawdown_percent: null,
      profit_factor: null,
      total_trades: 3,
    },
    source: { id: "operational", label: "Operational database", campaign_id: null },
    result_key: "operational:cand",
    detail_url: "/final-results-report/sources/operational/cand",
    ...overrides,
  };
}

function catalogue(overrides: Record<string, unknown> = {}) {
  return {
    items: [reportItem()],
    total: 8,
    counters: { approved: 6, rejected: 2, total: 8 },
    groups: [{ symbol: "EURUSD", timeframe: "H1", count: 8 }],
    limit: 25,
    offset: 0,
    source_coverage: [{
      source_id: "operational", label: "Operational database", available: true,
      count: 8, schema: 64, cause: null,
    }],
    ...overrides,
  };
}

function Location() {
  const location = useLocation();
  return <output data-testid="location">{location.search}</output>;
}

function renderPage(entry = "/final-results?verdict=approved") {
  return render(<MemoryRouter initialEntries={[entry]}><FinalResultsPage /><Location /></MemoryRouter>);
}

describe("FinalResultsPage", () => {
  it("renders and filters the positive inconclusive result from the API", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(catalogue({ items: [reportItem({ verdict: "positive_inconclusive", oos_outcome: { positive_inconclusive: true, reason_es: "Razón persistida", trade_count: 84 }, oos_sample_advisory: { status: "likely_inconclusive", expected_oos_trades: 40, trades_needed: 330, caveat: "IS optimista" } })] })), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    renderPage("/final-results?verdict=positive_inconclusive");
    expect(await screen.findByText("Razón persistida")).toBeInTheDocument();
    expect(screen.getByText(/Operaciones OOS esperadas 40 · necesarias 330/)).toBeInTheDocument();
    expect(screen.getByLabelText("Verdict")).toHaveValue("positive_inconclusive");
    expect(fetch).toHaveBeenCalledWith("/api/final-results-report?verdict=positive_inconclusive&limit=25&offset=0", undefined);
  });
  it("reads the multi-source report catalogue rather than the operational-only list", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(catalogue()), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    renderPage("/final-results");
    expect(await screen.findByLabelText("Catalogue totals")).toHaveTextContent("8 completed final evaluations");
    expect(fetch).toHaveBeenCalledWith("/api/final-results-report?limit=25&offset=0", undefined);
    expect(fetch).not.toHaveBeenCalledWith("/api/final-results?limit=25&offset=0", undefined);
  });

  it("uses backend counters and groups rather than page length", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue()), { status: 200 }));
    renderPage();
    expect(await screen.findByLabelText("Catalogue totals")).toHaveTextContent("8 completed final evaluations");
    expect(screen.getByLabelText("Catalogue totals")).toHaveTextContent("6 approved");
    expect(screen.getByText("EURUSD H1 (8)")).toBeInTheDocument();
    expect(screen.getByLabelText("Verdict")).toHaveValue("approved");
  });

  it("keeps colliding candidate ids as distinct source-qualified rows", async () => {
    const shared = { candidate_id: "collision", campaign_id: "camp", display_name: "Shared" };
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue({
      items: [
        reportItem({ ...shared, result_key: "operational:collision", source: { id: "operational", label: "Operational database", campaign_id: null } }),
        reportItem({ ...shared, result_key: "pilot:collision", source: { id: "pilot", label: "Pilot", campaign_id: "camp" } }),
      ],
      total: 2,
    })), { status: 200 }));
    renderPage("/final-results");
    const links = await screen.findAllByRole("link", { name: "Shared" });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/final-results/operational/collision",
      "/final-results/pilot/collision",
    ]);
    expect(screen.getByText("Operational database")).toBeInTheDocument();
    expect(screen.getByText("Pilot")).toBeInTheDocument();
  });

  it("warns about declared sources whose results are unavailable", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue({
      source_coverage: [
        { source_id: "operational", label: "Operational database", available: true, count: 1, schema: 64, cause: null },
        { source_id: "pilot", label: "Pilot 006", available: false, count: 0, schema: null, cause: "unreadable" },
      ],
    })), { status: 200 }));
    renderPage("/final-results");
    const warnings = await screen.findByLabelText("Unavailable final results sources");
    expect(warnings).toHaveTextContent("Pilot 006");
    expect(warnings).toHaveTextContent("unreadable");
  });

  it("groups older-format sources into one plain-language upgrade notice", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue({
      source_coverage: [
        { source_id: "operational", label: "Operational database", available: true, count: 1, schema: 97, cause: null },
        { source_id: "a", label: "Mission A", available: false, count: 0, schema: 96, cause: "incompatible_schema" },
        { source_id: "b", label: "Mission B", available: false, count: 0, schema: 85, cause: "incompatible_schema" },
        { source_id: "c", label: "Pilot C", available: false, count: 0, schema: null, cause: "missing" },
      ],
      latest_schema: 97,
    })), { status: 200 }));
    renderPage("/final-results");
    const notice = await screen.findByRole("status", { name: "Older-format sources" });
    expect(notice).toHaveTextContent(
      "2 saved runs use an older database format and are upgraded automatically the next time the program restarts (scripts/dev.py); their results appear after that.",
    );
    expect(notice).not.toHaveTextContent("incompatible_schema");
    expect(notice).not.toHaveTextContent("Mission A");
    const warnings = screen.getByLabelText("Unavailable final results sources");
    expect(warnings).toHaveTextContent("Pilot C is unavailable (missing)");
    expect(warnings).not.toHaveTextContent("Mission A");
  });

  it("uses the singular for one older-format source and omits the empty warning list", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue({
      source_coverage: [
        { source_id: "a", label: "Mission A", available: false, count: 0, schema: 96, cause: "incompatible_schema" },
      ],
      latest_schema: 97,
    })), { status: 200 }));
    renderPage("/final-results");
    const notice = await screen.findByRole("status", { name: "Older-format sources" });
    expect(notice).toHaveTextContent("1 saved run uses an older database format and is upgraded automatically");
    expect(screen.queryByLabelText("Unavailable final results sources")).not.toBeInTheDocument();
  });

  it("tells a newer-format source to update the program instead of promising an upgrade", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue({
      source_coverage: [
        { source_id: "n", label: "Newer build", available: false, count: 0, schema: 98, cause: "incompatible_schema" },
      ],
      latest_schema: 97,
    })), { status: 200 }));
    renderPage("/final-results");
    const warnings = await screen.findByLabelText("Unavailable final results sources");
    expect(warnings).toHaveTextContent(
      "Newer build uses a newer database format than this program; update the program to see its results.",
    );
    expect(screen.queryByRole("status", { name: "Older-format sources" })).not.toBeInTheDocument();
  });

  it("never promises an upgrade when the API does not state its schema", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue({
      source_coverage: [
        { source_id: "a", label: "Mission A", available: false, count: 0, schema: 96, cause: "incompatible_schema" },
      ],
    })), { status: 200 }));
    renderPage("/final-results");
    const warnings = await screen.findByLabelText("Unavailable final results sources");
    expect(warnings).toHaveTextContent("Mission A is unavailable (incompatible_schema)");
    expect(screen.queryByRole("status", { name: "Older-format sources" })).not.toBeInTheDocument();
  });

  it("keeps explicit pagination offsets in the URL and fetches each page", async () => {
    const fetch = vi.fn(async (url: string) => {
      const offset = new URL(url, "http://example.test").searchParams.get("offset");
      const page = offset === "25"
        ? reportItem({ candidate_id: "second-page", display_name: "Second", result_key: "operational:second-page" })
        : reportItem({ candidate_id: "first-page", display_name: "First", result_key: "operational:first-page" });
      return new Response(JSON.stringify(catalogue({ items: [page], total: 50, counters: { approved: 50, rejected: 0, total: 50 }, groups: [], offset: Number(offset ?? 0) })), { status: 200 });
    });
    vi.stubGlobal("fetch", fetch);
    const user = userEvent.setup();
    renderPage("/final-results?offset=0");
    expect(await screen.findByRole("link", { name: "First" })).toHaveAttribute("href", "/final-results/operational/first-page");
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByRole("link", { name: "Second" })).toHaveAttribute("href", "/final-results/operational/second-page");
    expect(screen.getByTestId("location")).toHaveTextContent("?offset=25");
    await user.click(screen.getByRole("button", { name: "Previous" }));
    expect(await screen.findByRole("link", { name: "First" })).toHaveAttribute("href", "/final-results/operational/first-page");
    expect(screen.getByTestId("location")).toHaveTextContent("?offset=0");
    expect(fetch).toHaveBeenCalledWith("/api/final-results-report?limit=25&offset=25", undefined);
  });

  it("resets pagination when a filter changes and forwards it to the report endpoint", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(catalogue()), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const user = userEvent.setup();
    renderPage("/final-results?offset=25");
    await screen.findByLabelText("Catalogue totals");
    await user.selectOptions(screen.getByLabelText("Verdict"), "approved");
    expect(screen.getByTestId("location")).toHaveTextContent("?verdict=approved");
    expect(fetch).toHaveBeenLastCalledWith("/api/final-results-report?verdict=approved&limit=25&offset=0", undefined);
  });

  it("renders the reported metrics for every row", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue({
      items: [reportItem({ metrics: { total_net_profit: -12.5, return_to_max_drawdown: 1.25, max_drawdown: 10, max_drawdown_percent: 4.5, profit_factor: 0.75, total_trades: 42 } })],
    })), { status: 200 }));
    renderPage("/final-results");
    const row = (await screen.findByRole("row", { name: /Design/ })).textContent ?? "";
    expect(row).toContain("-12.5");
    expect(row).toContain("1.25");
    expect(row).toContain("4.5");
    expect(row).toContain("0.75");
    expect(row).toContain("42");
  });
  it("keeps each mobile metric label identical to its desktop column header", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(catalogue()), { status: 200 }));
    renderPage("/final-results");
    const row = await screen.findByRole("row", { name: /Design/ });
    const headers = screen.getAllByRole("columnheader").slice(1).map((cell) => cell.textContent);
    const labels = [...row.querySelectorAll("td")].map((cell) => cell.getAttribute("data-label"));
    expect(labels).toEqual(headers);
  });

});
