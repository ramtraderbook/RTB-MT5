import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { StrategyLibraryPage } from "./StrategyLibraryPage";
import { strategyLibraryResponse } from "../test/fixtures";
import { mockFetch, mockFetchByPath, mockFetchPending } from "../test/mockFetch";

const EXTERNAL_ORIGIN = "0123456789abcdef".repeat(4);

/** Both catalogue URLs the client may issue: the legacy array path and the
 * canonical opt-in. The page must be driven the same way whichever it uses. */
function catalogueRoutes(body: unknown) {
  return {
    "/api/strategy-library": { status: 200, body },
    "/api/strategy-library?include_sources=true": { status: 200, body },
  };
}

describe("StrategyLibraryPage", () => {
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
    expect(reads).toBe(3);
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
    expect(await screen.findByText("2 published versions · 0 pending registrations")).toBeInTheDocument();
    expect(screen.getByText("Primary catalogue")).toBeInTheDocument();
    expect(screen.getByText("External catalogue")).toBeInTheDocument();
    expect(screen.getAllByText("Source evidence")).toHaveLength(2);
    expect(screen.getByText("not technically qualified for compatibility execution")).toBeInTheDocument();
    expect(screen.getByText(/A library version is not market approval/)).toBeInTheDocument();
  });

  it("renders the pending state and makes exact version links without inventing metadata", async () => {
    const strategy = strategyLibraryResponse({
      name: null,
      description: null,
      pending_registrations: [{
        pending_id: "pending-1", library_strategy_id: "library-turtle", design_id: "design-1",
        campaign_id: "campaign-1", candidate_id: "candidate-1", provenance_sha256: "c".repeat(64),
        authored_source_sha256: "a".repeat(64), missing_metadata: ["name", "supported_inputs"],
        reason: "Human publication metadata is incomplete.", created_at_utc: "2026-09-23T00:00:00Z",
        resolved_version_id: null,
      }],
    });
    // The page reads the canonical catalogue contract, so the fixture answers it
    // with a COMPLETE envelope: the assertions below are the same, and a complete
    // list is what makes them a statement about a healthy catalogue.
    mockFetchByPath(catalogueRoutes({ strategies: [strategy], unavailable_origins: [], partial: false }));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("Registration pending")).toBeInTheDocument();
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
    mockFetchByPath({ "/api/strategy-library": unavailable, "/api/strategy-library?include_sources=true": unavailable });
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

  it("keeps one group per catalogue origin and scopes each version link to its own source", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const primary = strategyLibraryResponse();
    const external = {
      ...strategyLibraryResponse({ name: "Turtle mirror", origin_key: EXTERNAL_ORIGIN }),
      versions: [{ ...primary.versions[0], version_id: "version-ext" }],
    };
    mockFetchByPath(catalogueRoutes([primary, external]));
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Turtle" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Turtle mirror" })).toBeInTheDocument();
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
