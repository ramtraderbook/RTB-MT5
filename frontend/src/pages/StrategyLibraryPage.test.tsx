import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { StrategyLibraryPage } from "./StrategyLibraryPage";
import { strategyLibraryResponse } from "../test/fixtures";
import { mockFetch, mockFetchByPath, mockFetchPending } from "../test/mockFetch";

const EXTERNAL_ORIGIN = "0123456789abcdef".repeat(4);
const SECOND_ORIGIN = "fedcba9876543210".repeat(4);

/** Both catalogue URLs the client may issue: the legacy array path and the
 * canonical opt-in. The page must be driven the same way whichever it uses. */
function catalogueRoutes(body: unknown) {
  return {
    "/api/strategy-library/summary": { status: 404, body: { detail: "Not Found" } },
    "/api/strategy-library": { status: 200, body },
    "/api/strategy-library?include_sources=true": { status: 200, body },
  };
}

describe("StrategyLibraryPage", () => {
  it("renders saved verdicts first and qualifies only the EA the operator opens", async () => {
    const turtle = strategyLibraryResponse({ runs: [{
      campaign_id: "recent-turtle", candidate_id: "recent-turtle-candidate", symbol: "XAUUSD",
      timeframe: "H1", final_verdict: "rejected", final_results_source: "source-1",
    }] });
    const other = strategyLibraryResponse({ library_strategy_id: "library-other", name: "Other" });
    other.versions[0] = { ...other.versions[0], library_strategy_id: "library-other",
      version_id: "version-other", source_sha256: "different-source" };
    const summary = [turtle, other].map((strategy) => ({
      ...strategy, origin_key: strategy.origin_key ?? null,
      versions: strategy.versions.map(({ version_id, library_strategy_id, created_at_utc,
        manifest_sha256, source_sha256 }) => ({ version_id, library_strategy_id, created_at_utc,
        manifest_sha256, source_sha256 })),
    }));
    const qualification = "/api/strategy-library/library-turtle/versions/version-1/qualification";
    mockFetchByPath({
      "/api/strategy-library/summary": { status: 200, body: {
        strategies: summary, unavailable_origins: [], partial: false,
      } },
      [qualification]: { status: 200, body: { version_id: "version-1", qualified: true } },
    });
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    const turtleButton = await screen.findByRole("button", { name: "Turtle" });
    expect(screen.getByText("1 rejected")).toBeInTheDocument();
    expect(screen.queryByText("technically qualified for compatibility preview")).toBeNull();
    expect(vi.mocked(fetch).mock.calls.map(([url]) => String(url))).toEqual([
      expect.stringContaining("/api/strategy-library/summary"),
    ]);

    fireEvent.click(turtleButton);
    expect(await screen.findByText("technically qualified for compatibility preview")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Version version-1" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Other" })).toBeNull();
    expect(vi.mocked(fetch).mock.calls.map(([url]) => String(url))).toEqual([
      expect.stringContaining("/api/strategy-library/summary"), expect.stringContaining(qualification),
    ]);
  });
  it("shows an authored draft and its source workspace without implying publication", async () => {
    const folder = "C:\\Research\\draft-001";
    const draft = strategyLibraryResponse({
      name: null, description: null, versions: [], pending_registrations: [],
      authorship: "authored_draft", workspace_directory: folder,
    });
    mockFetchByPath(catalogueRoutes({ strategies: [draft], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Authored draft" })).toBeInTheDocument();
    expect(screen.getByText(folder)).toBeInTheDocument();
    expect(screen.getByText("Source written; no published version or technical qualification.")).toBeInTheDocument();
    expect(screen.getByText("No published version is available.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: folder })).not.toBeInTheDocument();
  });

  it("refreshes catalogue reads on demand and window focus without restarting a service", async () => {
    const routes = catalogueRoutes({ strategies: [], unavailable_origins: [], partial: false });
    mockFetchByPath(routes);
    const view = render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("No strategies or pending registrations are recorded.")).toBeInTheDocument();
    routes["/api/strategy-library?include_sources=true"].body = {
      strategies: [strategyLibraryResponse({ name: "Newly registered" })], unavailable_origins: [], partial: false,
    };
    fireEvent.click(screen.getByRole("button", { name: "Refresh catalogue" }));
    expect(await screen.findByRole("heading", { name: "Newly registered" })).toBeInTheDocument();
    routes["/api/strategy-library?include_sources=true"].body = {
      strategies: [strategyLibraryResponse({ name: "Registered while away" })], unavailable_origins: [], partial: false,
    };
    fireEvent.focus(window);
    expect(await screen.findByRole("heading", { name: "Registered while away" })).toBeInTheDocument();
    const reads = vi.mocked(fetch).mock.calls.length;
    expect(reads).toBe(6); // Each refresh tries the summary, then falls back on the legacy 404.
    view.unmount();
    await act(async () => { fireEvent.focus(window); });
    expect(vi.mocked(fetch).mock.calls).toHaveLength(reads);
  });

  it("labels source and evidence groups without implying approval", async () => {
    const primary = strategyLibraryResponse();
    const external = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN, name: "Mirror" });
    external.versions[0] = { ...external.versions[0], eligible_for_compatibility_execution: false };
    mockFetchByPath(catalogueRoutes({ strategies: [primary, external], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("1 published version · 0 pending registrations")).toBeInTheDocument();
    expect(screen.getAllByText("Primary catalogue").length).toBeGreaterThan(0);
    expect(screen.getByText("RUN catalogue")).toBeInTheDocument();
    expect(screen.getAllByText("Source evidence")).toHaveLength(1);
    // The primary copy decides the card; the RUN copy keeps its own honest state.
    expect(screen.getByText("technically qualified for compatibility preview")).toBeInTheDocument();
    expect(screen.getByText("not technically qualified in this catalogue")).toBeInTheDocument();
    expect(screen.getByText(/A library version is not market approval/)).toBeInTheDocument();
  });

  it("shows one card per strategy and links its version to the primary copy", async () => {
    const primary = strategyLibraryResponse();
    const originRun = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN });
    const reuseRun = strategyLibraryResponse({ origin_key: SECOND_ORIGIN });
    reuseRun.versions[0] = { ...reuseRun.versions[0], eligible_for_compatibility_execution: false,
      qualified: false, subject_symbol: null, subject_timeframe: null };
    mockFetchByPath(catalogueRoutes({ strategies: [originRun, primary, reuseRun], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findAllByRole("heading", { name: "Turtle" })).toHaveLength(1);
    expect(screen.getByRole("heading", { name: /Catalogue entries/ })).toHaveTextContent("Catalogue entries 1");
    expect(screen.getByText("1 published version · 0 pending registrations")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Version version-1" })).toHaveAttribute(
      "href", "/strategies/library-turtle/versions/version-1",
    );
    expect(screen.getByText("Available in 3 catalogues")).toBeInTheDocument();
    expect(screen.getByText("Catalogues and RUNs (3)")).toBeInTheDocument();
    expect(screen.getAllByText("RUN catalogue")).toHaveLength(2);
    const scoped = screen.getAllByRole("link", { name: "Open in this catalogue" }).map((link) => link.getAttribute("href"));
    expect(scoped).toEqual([
      "/strategies/library-turtle/versions/version-1",
      `/strategies/library-turtle/versions/version-1?origin_key=${EXTERNAL_ORIGIN}`,
      `/strategies/library-turtle/versions/version-1?origin_key=${SECOND_ORIGIN}`,
    ]);
  });

  it("orders strategies newest first and keeps undated entries last", async () => {
    const oldest = strategyLibraryResponse({ library_strategy_id: "library-old", name: "Old EA",
      created_at_utc: "2026-09-01T00:00:00Z", versions: [] });
    const newest = strategyLibraryResponse({ library_strategy_id: "library-new", name: "New EA",
      created_at_utc: "2026-10-01T00:00:00Z", versions: [] });
    const undated = strategyLibraryResponse({ library_strategy_id: "library-undated", name: "Undated EA",
      created_at_utc: null, versions: [], origin_key: EXTERNAL_ORIGIN });
    const versionLater = strategyLibraryResponse({ library_strategy_id: "library-mid", name: "Updated EA",
      created_at_utc: "2026-08-01T00:00:00Z" });
    versionLater.versions[0] = { ...versionLater.versions[0], library_strategy_id: "library-mid",
      created_at_utc: "2026-09-15T00:00:00Z" };
    mockFetchByPath(catalogueRoutes({ strategies: [undated, oldest, versionLater, newest],
      unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    await screen.findByRole("heading", { name: "New EA" });
    const cards = screen.getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent)
      .filter((text) => text !== null && !text.startsWith("Catalogue entries"));
    expect(cards).toEqual(["New EA", "Updated EA", "Old EA", "Undated EA"]);
  });

  it("summarizes every strategy in a dated table that links to its card", async () => {
    const qualified = strategyLibraryResponse({ created_at_utc: "2026-10-02T00:00:00Z" });
    qualified.versions[0] = { ...qualified.versions[0], created_at_utc: "2026-10-02T00:00:00Z" };
    const runCopy = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN, created_at_utc: "2026-10-02T00:00:00Z" });
    runCopy.versions[0] = { ...qualified.versions[0] };
    const pendingOnly = strategyLibraryResponse({
      library_strategy_id: "library-pending", name: null, description: null, created_at_utc: null, versions: [],
      pending_registrations: [{
        pending_id: "pending-9", library_strategy_id: "library-pending", design_id: "design-9",
        campaign_id: "campaign-9", candidate_id: "candidate-9", provenance_sha256: "9".repeat(64),
        authored_source_sha256: "8".repeat(64), missing_metadata: ["name"], reason: "Metadata missing.",
        created_at_utc: "2026-10-05T12:00:00Z", resolved_version_id: null,
      }],
    });
    mockFetchByPath(catalogueRoutes({ strategies: [qualified, runCopy, pendingOnly], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    const table = await screen.findByRole("table", { name: "Strategy summary" });
    const rows = within(table).getAllByRole("row").slice(1).map((row) =>
      within(row).getAllByRole("cell").map((cell) => cell.textContent));
    expect(rows).toEqual([
      ["2026-10-05", "Registration pending", "Pending registration", "—", "—", "—", "0"],
      ["2026-10-02", "Turtle", "Qualified", "—", "—", "—", "1"],
    ]);
    expect(within(table).getByRole("link", { name: "Turtle" })).toHaveAttribute("href", "#strategy-library-turtle");
    expect(document.getElementById("strategy-library-turtle")).not.toBeNull();
  });

  it("summarizes RUN usage, markets and final verdict links across catalogue copies", async () => {
    const primary = strategyLibraryResponse({ runs: [] });
    const originRun = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN, runs: [
      { campaign_id: "camp-eurusd", candidate_id: "cand-eurusd", symbol: "EURUSD", timeframe: "H1",
        final_verdict: "rejected", final_results_source: "discovered-abc" },
    ] });
    const reuseRun = strategyLibraryResponse({ origin_key: SECOND_ORIGIN, runs: [
      { campaign_id: "camp-xti", candidate_id: "cand-xti", symbol: "XTIUSD", timeframe: "H1",
        final_verdict: null, final_results_source: null },
      { campaign_id: "camp-eurusd-2", candidate_id: "cand-e2", symbol: "EURUSD", timeframe: "H1",
        final_verdict: "approved", final_results_source: "operational" },
    ] });
    mockFetchByPath(catalogueRoutes({ strategies: [primary, originRun, reuseRun], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    const table = await screen.findByRole("table", { name: "Strategy summary" });
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["Date", "EA", "Status", "RUNs", "Markets", "Final verdict", "Versions"]);
    const [row] = within(table).getAllByRole("row").slice(1);
    const cells = within(row).getAllByRole("cell");
    expect(cells[3]).toHaveTextContent("3");
    expect(within(cells[4]).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["EURUSD·H1", "XTIUSD·H1"]);
    expect(cells[5]).toHaveTextContent("1 approved · 1 rejected");
    const links = within(cells[5]).getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")]);
    expect(links).toEqual([
      ["EURUSD·H1 · approved", "/api/reports/final-results.html?source=operational&candidate=cand-e2"],
      ["EURUSD·H1 · rejected", "/api/reports/final-results.html?source=discovered-abc&candidate=cand-eurusd"],
    ]);
  });

  it("counts a positive-inconclusive final evaluation separately from approvals and rejections", async () => {
    const strategy = strategyLibraryResponse({ runs: [
      { campaign_id: "camp-a", candidate_id: "cand-a", symbol: "EURUSD", timeframe: "H4",
        final_verdict: "rejected", final_results_source: null },
      { campaign_id: "camp-b", candidate_id: "cand-b", symbol: "GBPUSD", timeframe: "H1",
        final_verdict: "positive_inconclusive", final_results_source: null },
    ] });
    mockFetchByPath(catalogueRoutes({ strategies: [strategy], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    const table = await screen.findByRole("table", { name: "Strategy summary" });
    const [row] = within(table).getAllByRole("row").slice(1);
    const cells = within(row).getAllByRole("cell");
    expect(cells[5]).toHaveTextContent("1 positive inconclusive · 1 rejected");
    expect(within(cells[5]).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "GBPUSD·H1 · positive inconclusive", "EURUSD·H4 · rejected",
    ]);
  });

  it("shows unknown RUN usage as a dash and lists a final verdict without a report source as text", async () => {
    const legacy = strategyLibraryResponse();
    const unlinked = strategyLibraryResponse({ library_strategy_id: "library-two", name: "Second", runs: [
      { campaign_id: "camp-1", candidate_id: "cand-1", symbol: "XAUUSD", timeframe: "H4",
        final_verdict: "rejected", final_results_source: null },
    ] });
    unlinked.versions[0] = { ...unlinked.versions[0], library_strategy_id: "library-two", source_sha256: "7".repeat(64) };
    mockFetchByPath(catalogueRoutes({ strategies: [legacy, unlinked], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    const table = await screen.findByRole("table", { name: "Strategy summary" });
    const rows = within(table).getAllByRole("row").slice(1);
    const byName = Object.fromEntries(rows.map((row) => [within(row).getAllByRole("cell")[1].textContent,
      within(row).getAllByRole("cell")]));
    expect(byName.Turtle[3]).toHaveTextContent("—");
    expect(byName.Turtle[5]).toHaveTextContent("—");
    expect(byName.Second[5]).toHaveTextContent("XAUUSD·H4 · rejected");
    expect(within(byName.Second[5]).queryByRole("link")).not.toBeInTheDocument();
  });

  it("filters the table and the cards by search text, status and market", async () => {
    const turtle = strategyLibraryResponse({ runs: [
      { campaign_id: "c1", candidate_id: null, symbol: "XAUUSD", timeframe: "H1", final_verdict: null, final_results_source: null },
    ] });
    const kumo = strategyLibraryResponse({ library_strategy_id: "library-kumo", name: "Kumo Breakout", runs: [
      { campaign_id: "c2", candidate_id: null, symbol: "XTIUSD", timeframe: "H1", final_verdict: null, final_results_source: null },
    ] });
    kumo.versions[0] = { ...kumo.versions[0], library_strategy_id: "library-kumo", source_sha256: "6".repeat(64),
      eligible_for_compatibility_execution: false, qualified: false };
    mockFetchByPath(catalogueRoutes({ strategies: [turtle, kumo], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    await screen.findByRole("table", { name: "Strategy summary" });
    const visibleCards = () => screen.queryAllByRole("heading", { level: 3 }).map((h) => h.textContent)
      .filter((text) => text !== null && !text.startsWith("Catalogue entries"));
    fireEvent.change(screen.getByRole("searchbox", { name: "Search EA" }), { target: { value: "kumo" } });
    expect(visibleCards()).toEqual(["Kumo Breakout"]);
    expect(screen.getByText("Showing 1 of 2")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search EA" }), { target: { value: "" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "Qualified" } });
    expect(visibleCards()).toEqual(["Turtle"]);
    fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Market" }), { target: { value: "XTIUSD·H1" } });
    expect(visibleCards()).toEqual(["Kumo Breakout"]);
    expect(within(screen.getByRole("table", { name: "Strategy summary" })).getAllByRole("row")).toHaveLength(2);
  });

  it("merges entries that publish the same source and labels duplicate pending registrations", async () => {
    const first = strategyLibraryResponse({ library_strategy_id: "library-pivot-a", name: "Pivot",
      created_at_utc: "2026-09-29T00:00:00Z" });
    first.versions[0] = { ...first.versions[0], library_strategy_id: "library-pivot-a", version_id: "v-a" };
    const second = strategyLibraryResponse({ library_strategy_id: "library-pivot-b", name: "Pivot",
      created_at_utc: "2026-09-30T00:00:00Z" });
    second.versions[0] = { ...second.versions[0], library_strategy_id: "library-pivot-b", version_id: "v-b",
      manifest_sha256: "8".repeat(64) };
    const duplicatePending = strategyLibraryResponse({
      library_strategy_id: "library-pivot-c", name: null, description: null, versions: [], origin_key: EXTERNAL_ORIGIN,
      pending_registrations: [{
        pending_id: "pending-dup", library_strategy_id: "library-pivot-c", design_id: "d", campaign_id: "camp-dup",
        candidate_id: "cand-dup", provenance_sha256: "9".repeat(64), authored_source_sha256: "a".repeat(64),
        missing_metadata: ["name"], reason: "Metadata missing.", created_at_utc: "2026-10-01T00:00:00Z",
        resolved_version_id: null,
      }],
    });
    mockFetchByPath(catalogueRoutes({ strategies: [first, second, duplicatePending], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findAllByRole("heading", { name: "Pivot" })).toHaveLength(1);
    expect(screen.getByRole("heading", { name: /Catalogue entries/ })).toHaveTextContent("Catalogue entries 1");
    expect(screen.getByText("2 published versions · 0 pending registrations")).toBeInTheDocument();
    expect(screen.getByText("Also registered as library-pivot-b, library-pivot-c")).toBeInTheDocument();
    expect(screen.getByText("Same source as Version v-a")).toBeInTheDocument();
    expect(screen.getByText("1 duplicate registration of a published source")).toBeInTheDocument();
    expect(screen.queryByText("Awaiting publication metadata")).not.toBeInTheDocument();
  });

  it("shows where each version is exported and offers its zip download", async () => {
    const external = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN });
    mockFetchByPath(catalogueRoutes({ strategies: [external], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("strategies/library-turtle/version-1/")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download EA (.zip)" })).toHaveAttribute(
      "href", `/api/strategy-library/library-turtle/versions/version-1/export.zip?origin_key=${EXTERNAL_ORIGIN}`,
    );
  });

  it("shows revisions published under the same confirmed name as one EA", async () => {
    const revision1 = strategyLibraryResponse({ library_strategy_id: "library-ema-h1", name: "EMA Cross",
      created_at_utc: "2026-10-27T00:00:00Z" });
    revision1.versions[0] = { ...revision1.versions[0], library_strategy_id: "library-ema-h1", version_id: "v-1",
      source_sha256: "1".repeat(64), created_at_utc: "2026-10-27T00:00:00Z" };
    const revision2 = strategyLibraryResponse({ library_strategy_id: "library-ema-portable", name: "EMA Cross",
      created_at_utc: "2026-11-01T00:00:00Z" });
    revision2.versions[0] = { ...revision2.versions[0], library_strategy_id: "library-ema-portable", version_id: "v-2",
      source_sha256: "2".repeat(64), created_at_utc: "2026-11-01T00:00:00Z" };
    const other = strategyLibraryResponse({ library_strategy_id: "library-other", name: "Other EA" });
    other.versions[0] = { ...other.versions[0], library_strategy_id: "library-other", source_sha256: "3".repeat(64) };
    mockFetchByPath(catalogueRoutes({ strategies: [revision1, revision2, other], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findAllByRole("heading", { name: "EMA Cross" })).toHaveLength(1);
    expect(screen.getByRole("heading", { name: /Catalogue entries/ })).toHaveTextContent("Catalogue entries 2");
    expect(screen.getByText("Also registered as library-ema-portable")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: /^Version v-/ }).map((link) => link.getAttribute("href"));
    expect(links).toEqual([
      "/strategies/library-ema-h1/versions/v-1",
      "/strategies/library-ema-portable/versions/v-2",
    ]);
    expect(screen.queryByText(/Same source as/)).not.toBeInTheDocument();
  });

  it("labels name-only aliases as revisions, not as the same source", async () => {
    const first = strategyLibraryResponse({ library_strategy_id: "library-a", name: "Same Name" });
    first.versions[0] = { ...first.versions[0], library_strategy_id: "library-a", version_id: "v-a", source_sha256: "1".repeat(64) };
    const second = strategyLibraryResponse({ library_strategy_id: "library-b", name: "Same Name" });
    second.versions[0] = { ...second.versions[0], library_strategy_id: "library-b", version_id: "v-b", source_sha256: "2".repeat(64) };
    mockFetchByPath(catalogueRoutes({ strategies: [first, second], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    await screen.findByRole("heading", { name: "Same Name" });
    expect(screen.queryByText("Same source")).not.toBeInTheDocument();
    expect(screen.getByText("Other library identities")).toBeInTheDocument();
    expect(screen.getByText("Also registered as library-b")).toBeInTheDocument();
  });

  it("keeps a completed verdict when an alias with the same campaign reports it later", async () => {
    const first = strategyLibraryResponse({ library_strategy_id: "library-a", name: "Shared", runs: [
      { campaign_id: "camp-1", candidate_id: "cand-1", symbol: "EURUSD", timeframe: "H1", final_verdict: null, final_results_source: null },
    ] });
    first.versions[0] = { ...first.versions[0], library_strategy_id: "library-a", source_sha256: "1".repeat(64) };
    const second = strategyLibraryResponse({ library_strategy_id: "library-b", name: "Shared", runs: [
      { campaign_id: "camp-1", candidate_id: "cand-1", symbol: "EURUSD", timeframe: "H1", final_verdict: "approved", final_results_source: "operational" },
    ] });
    second.versions[0] = { ...second.versions[0], library_strategy_id: "library-b", version_id: "v-b", source_sha256: "2".repeat(64) };
    mockFetchByPath(catalogueRoutes({ strategies: [first, second], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    const table = await screen.findByRole("table", { name: "Strategy summary" });
    const cells = within(within(table).getAllByRole("row")[1]).getAllByRole("cell");
    expect(cells[3]).toHaveTextContent("1");
    expect(within(cells[5]).getByRole("link", { name: "EURUSD·H1 · approved" })).toHaveAttribute(
      "href", "/api/reports/final-results.html?source=operational&candidate=cand-1");
  });

  it("shows the external catalogue origin on a single-source card", async () => {
    mockFetchByPath(catalogueRoutes({ strategies: [strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN })],
      unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    await screen.findByRole("heading", { name: "Turtle" });
    expect(screen.getByText("External catalogue origin")).toBeInTheDocument();
    expect(screen.getByText(EXTERNAL_ORIGIN)).toBeInTheDocument();
  });

  it("hides a pending registration once its version is published", async () => {
    const pending = {
      pending_id: "pending-old", library_strategy_id: "library-turtle", design_id: "design-1",
      campaign_id: "campaign-1", candidate_id: "candidate-1", provenance_sha256: "c".repeat(64),
      authored_source_sha256: "a".repeat(64), missing_metadata: ["name"],
      reason: "Human publication metadata is incomplete.", created_at_utc: "2026-09-23T00:00:00Z",
      resolved_version_id: "version-1",
    };
    const unresolved = { ...pending, pending_id: "pending-new", provenance_sha256: "f".repeat(64),
      authored_source_sha256: "f".repeat(64), resolved_version_id: null, candidate_id: "candidate-2" };
    const primary = strategyLibraryResponse();
    const originRun = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN, pending_registrations: [pending, unresolved] });
    mockFetchByPath(catalogueRoutes({ strategies: [primary, originRun], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("1 published version · 1 pending registration")).toBeInTheDocument();
    expect(screen.queryByText("candidate-1")).not.toBeInTheDocument();
    expect(screen.getByText("candidate-2")).toBeInTheDocument();
  });

  it("never merges copies whose content differs under one version identity", async () => {
    const primary = strategyLibraryResponse();
    const conflicting = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN });
    conflicting.versions[0] = { ...conflicting.versions[0], manifest_sha256: "9".repeat(64) };
    mockFetchByPath(catalogueRoutes({ strategies: [primary, conflicting], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("2 published versions · 0 pending registrations")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: "Version version-1" }).map((link) => link.getAttribute("href"));
    expect(links).toEqual([
      "/strategies/library-turtle/versions/version-1",
      `/strategies/library-turtle/versions/version-1?origin_key=${EXTERNAL_ORIGIN}`,
    ]);
  });

  it("links to a qualified RUN copy when no primary copy exists", async () => {
    const stale = strategyLibraryResponse({ origin_key: EXTERNAL_ORIGIN });
    stale.versions[0] = { ...stale.versions[0], eligible_for_compatibility_execution: false, qualified: false };
    const qualified = strategyLibraryResponse({ origin_key: SECOND_ORIGIN });
    mockFetchByPath(catalogueRoutes({ strategies: [stale, qualified], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("link", { name: "Version version-1" })).toHaveAttribute(
      "href", `/strategies/library-turtle/versions/version-1?origin_key=${SECOND_ORIGIN}`,
    );
    expect(screen.getByText("External catalogue")).toBeInTheDocument();
  });

  it("renders the pending state and makes exact version links without inventing metadata", async () => {
    const strategy = strategyLibraryResponse({
      name: null,
      description: null,
      pending_registrations: [{
        pending_id: "pending-1", library_strategy_id: "library-turtle", design_id: "design-1",
        campaign_id: "campaign-1", candidate_id: "candidate-1", provenance_sha256: "c".repeat(64),
        authored_source_sha256: "e".repeat(64), missing_metadata: ["name", "supported_inputs"],
        reason: "Human publication metadata is incomplete.", created_at_utc: "2026-09-23T00:00:00Z",
        resolved_version_id: null,
      }],
    });
    // The page reads the canonical catalogue contract, so the fixture answers it
    // with a COMPLETE envelope: the assertions below are the same, and a complete
    // list is what makes them a statement about a healthy catalogue.
    mockFetchByPath(catalogueRoutes({ strategies: [strategy], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Registration pending" })).toBeInTheDocument();
    expect(screen.getByText("Missing metadata: name, supported_inputs")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Version version-1" })).toHaveAttribute(
      "href", "/strategies/library-turtle/versions/version-1",
    );
    expect(screen.getByRole("link", { name: "candidate-1" })).toHaveAttribute("href", "/candidates/candidate-1");
  });

  it("distinguishes a genuinely empty catalogue", async () => {
    mockFetchByPath(catalogueRoutes({ strategies: [], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("No strategies or pending registrations are recorded.")).toBeInTheDocument();
  });

  it("renders the shared loading state", () => {
    mockFetchPending();
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("localizes a server error", async () => {
    const unavailable = { status: 503, body: { detail: "private" } };
    mockFetchByPath({ "/api/strategy-library/summary": unavailable });
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Audit service unavailable");
    expect(screen.queryByText("private")).not.toBeInTheDocument();
  });

  it("rejects malformed list contracts instead of rendering a false empty state", async () => {
    const malformed = { status: 200, body: [{ library_strategy_id: "broken" }] };
    mockFetchByPath({ "/api/strategy-library": malformed, "/api/strategy-library?include_sources=true": malformed });
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
    expect(screen.queryByText("No strategies or pending registrations are recorded")).not.toBeInTheDocument();
  });

  it("groups catalogue origins into one card and scopes each version link to its own source", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const primary = strategyLibraryResponse();
    const external = {
      ...strategyLibraryResponse({ name: "Turtle mirror", origin_key: EXTERNAL_ORIGIN }),
      versions: [{ ...primary.versions[0], version_id: "version-ext" }],
    };
    mockFetchByPath(catalogueRoutes([primary, external]));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Turtle" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Turtle mirror" })).not.toBeInTheDocument();
    expect(screen.getByText("Some strategy catalogues are unavailable. This list may be incomplete.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Version version-1" })).toHaveAttribute(
      "href", "/strategies/library-turtle/versions/version-1",
    );
    expect(screen.getByRole("link", { name: "Version version-ext" })).toHaveAttribute(
      "href", `/strategies/library-turtle/versions/version-ext?origin_key=${EXTERNAL_ORIGIN}`,
    );
    expect(consoleError.mock.calls.map((call) => call.join(" ")).some((text) => text.includes("same key"))).toBe(false);
    consoleError.mockRestore();
  });

  it("warns and refuses a definitive empty claim when a canonical catalogue is partial", async () => {
    mockFetchByPath(catalogueRoutes({
      strategies: [],
      unavailable_origins: [{ origin_key: EXTERNAL_ORIGIN, reason: "origin_unreadable" }],
      partial: true,
    }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("Some strategy catalogues are unavailable. This list may be incomplete.")).toBeInTheDocument();
    expect(screen.getByText("No catalogue entries were returned.")).toBeInTheDocument();
    expect(screen.queryByText(/No strategies or pending registrations are recorded/)).not.toBeInTheDocument();
  });

  it("does not invent an unavailable warning for a complete canonical catalogue", async () => {
    mockFetchByPath(catalogueRoutes({
      strategies: [strategyLibraryResponse()],
      unavailable_origins: [],
      partial: false,
    }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Turtle" })).toBeInTheDocument();
    expect(screen.queryByText("Some strategy catalogues are unavailable. This list may be incomplete.")).not.toBeInTheDocument();
  });

  it("announces loading and failure inside the themed page root", async () => {
    mockFetchPending();
    const { container, unmount } = render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(screen.getByRole("status").closest(".page-stack.strategy-library")).not.toBeNull();
    unmount();
    mockFetch(500, { detail: "catalogue unavailable" });
    const failed = render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect((await screen.findByRole("alert")).closest(".page-stack.strategy-library")).not.toBeNull();
    expect(container.isConnected || failed.container.isConnected).toBe(true);
  });
});
