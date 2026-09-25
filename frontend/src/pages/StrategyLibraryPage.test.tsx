import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { StrategyLibraryPage } from "./StrategyLibraryPage";
import { strategyLibraryResponse } from "../test/fixtures";
import { mockFetchByPath, mockFetchPending } from "../test/mockFetch";

describe("StrategyLibraryPage", () => {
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
    mockFetchByPath({ "/api/strategy-library": { status: 200, body: [strategy] } });
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("Registration pending")).toBeInTheDocument();
    expect(screen.getByText("Missing metadata: name, supported_inputs")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Version version-1" })).toHaveAttribute(
      "href", "/strategies/library-turtle/versions/version-1",
    );
    expect(screen.getByRole("link", { name: "candidate-1" })).toHaveAttribute("href", "/candidates/candidate-1");
  });

  it("distinguishes a genuinely empty catalogue", async () => {
    mockFetchByPath({ "/api/strategy-library": { status: 200, body: [] } });
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByText("No strategies or pending registrations are recorded.")).toBeInTheDocument();
  });

  it("renders the shared loading state", () => {
    mockFetchPending();
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("localizes a server error", async () => {
    mockFetchByPath({ "/api/strategy-library": { status: 503, body: { detail: "private" } } });
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Audit service unavailable");
    expect(screen.queryByText("private")).not.toBeInTheDocument();
  });

  it("rejects malformed list contracts instead of rendering a false empty state", async () => {
    mockFetchByPath({ "/api/strategy-library": { status: 200, body: [{ library_strategy_id: "broken" }] } });
    render(<MemoryRouter><StrategyLibraryPage /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
    expect(screen.queryByText("No strategies or pending registrations are recorded")).not.toBeInTheDocument();
  });
});
