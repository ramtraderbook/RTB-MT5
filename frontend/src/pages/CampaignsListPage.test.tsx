import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CampaignsListPage, ResearchBinding } from "./CampaignsListPage";
import { mockFetch, mockFetchByPath, mockFetchPending } from "../test/mockFetch";
import { campaignResponse, researchBindingResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter>
      <CampaignsListPage />
    </MemoryRouter>,
  );
}

describe("CampaignsListPage", () => {
  it("shows a loading state before the fetch resolves", () => {
    mockFetchPending();
    renderPage();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("renders supported campaign context in true response order without per-row requests", async () => {
    const campaigns = [
      campaignResponse({ id: 1, campaign_id: "20260805-eurusd-h4-alpha-001", state: "IDEA" }),
      campaignResponse({
        id: 2,
        campaign_id: "20260806-eurusd-h4-beta-001",
        state: "BACKTESTED",
        train_start_utc: "2025-01-01T00:00:00Z",
        train_end_utc: "2025-02-01T00:00:00Z",
      }),
    ];
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: campaigns },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();

    expect(await screen.findByRole("link", { name: campaigns[0].campaign_id })).toBeInTheDocument();
    expect(screen.getByText("Created (UTC)")).toBeInTheDocument();
    expect(screen.getByText("Training (UTC)")).toBeInTheDocument();
    expect(screen.getByText("Validation (UTC)")).toBeInTheDocument();
    expect(screen.getByText("OOS (UTC)")).toBeInTheDocument();
    expect(screen.getAllByText(campaigns[0].created_at_utc)).not.toHaveLength(0);
    expect(screen.getByText(`${campaigns[0].train_start_utc} → ${campaigns[0].train_end_utc}`)).toBeInTheDocument();
    expect(screen.getAllByRole("link").map((link) => link.textContent)).toEqual(
      campaigns.map((campaign) => campaign.campaign_id),
    );
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(2);
  });

  it("renders long encoded IDs and preserves their encoded detail URL", async () => {
    const campaign = campaignResponse({
      campaign_id: "20260805-eurusd-h4-a very long/encoded?campaign=1&state=IDEA-001",
    });
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: [campaign] },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();

    const link = await screen.findByRole("link", { name: campaign.campaign_id });
    expect(link).toHaveAttribute("href", `/campaigns/${encodeURIComponent(campaign.campaign_id)}`);
  });

  it("keeps successful campaign results visible when the independent binding request fails", async () => {
    const campaign = campaignResponse({ campaign_id: "camp-1" });
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: [campaign] },
      "/api/research/binding": { status: 503, body: { detail: "unavailable" } },
    });
    renderPage();

    expect(await screen.findByRole("link", { name: campaign.campaign_id })).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("distinguishes an empty source from filters with no matches", async () => {
    mockFetch(200, []);
    renderPage();
    expect(await screen.findByText("No campaigns are available.")).toBeInTheDocument();

    mockFetch(200, [campaignResponse({ campaign_id: "camp-1", state: "IDEA" })]);
    renderPage();
    await screen.findByRole("link", { name: "camp-1" });
    await userEvent.type(screen.getByLabelText("Campaign ID search"), "missing");
    expect(screen.getByText("No campaigns match the current filters.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Clear filters" })).toBeInTheDocument();
  });

  it("filters locally, resets filters, and clamps pagination while preserving order", async () => {
    const campaigns = Array.from({ length: 26 }, (_, index) =>
      campaignResponse({
        id: index + 1,
        campaign_id: `20260805-eurusd-h4-${String(index + 1).padStart(3, "0")}`,
        state: index < 25 ? "IDEA" : "BACKTESTED",
      }),
    );
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: campaigns },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();
    const user = userEvent.setup();

    expect(await screen.findByText("Showing 1-25 of 26 matching campaigns (26 loaded)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: campaigns[0].campaign_id })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("Showing 26-26 of 26 matching campaigns (26 loaded)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: campaigns[25].campaign_id })).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("State"), "IDEA");
    expect(screen.getByText("Showing 1-25 of 25 matching campaigns (26 loaded)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: campaigns[0].campaign_id })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: campaigns[25].campaign_id })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByText("Showing 1-25 of 26 matching campaigns (26 loaded)")).toBeInTheDocument();
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(2);
  });

  it("shows a backend-unavailable error on 5xx", async () => {
    mockFetchByPath({
      "/api/campaigns": { status: 503, body: { detail: "leaked", error: "TerminalNotInstalledError" } },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Audit service unavailable");
  });

  it("shows an error banner, not a crash, when a 200 body is an object instead of a list", async () => {
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: campaignResponse() },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  it("shows an error banner when the 200 list contains objects that are not campaigns", async () => {
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: [{ unrelated: true }] },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });
});

describe("ResearchBinding", () => {
  it("names the bound campaign, its window and the file it came from", async () => {
    mockFetch(200, researchBindingResponse());
    render(<ResearchBinding />);
    const text = await screen.findByText(/will bind to/);
    expect(text).toHaveTextContent("20260805-eurusd-h4-turtle-donchian-001");
    expect(text).toHaveTextContent("EURUSD H4");
    expect(text).toHaveTextContent("2017-10-10 → 2025-01-01");
    expect(text).toHaveTextContent("config/active-research.json");
  });

  it("scopes the claim to a session that does not name its own campaign", async () => {
    mockFetch(200, researchBindingResponse());
    render(<ResearchBinding />);
    expect(
      await screen.findByText(/A research session that does not name its own campaign/),
    ).toBeInTheDocument();
  });

  it("prescribes no remedy for a session already running", async () => {
    mockFetch(200, researchBindingResponse());
    render(<ResearchBinding />);
    await screen.findByText(/will bind to/);
    const body = document.body.textContent ?? "";
    expect(body).not.toMatch(/reopen|respawn|restart/i);
  });

  it("says which file is empty when nothing is declared, and what that costs", async () => {
    mockFetch(200, researchBindingResponse({ campaign_id: null }));
    render(<ResearchBinding />);
    const text = await screen.findByText(/No campaign is declared/);
    expect(text).toHaveTextContent("config/active-research.json");
    expect(text).toHaveTextContent("--campaign-id");
  });

  it("omits the window when the binding is partial", async () => {
    mockFetch(200, researchBindingResponse({ from_date: null, to_date: null }));
    render(<ResearchBinding />);
    const text = await screen.findByText(/will bind to/);
    expect(text).not.toHaveTextContent("evidence window");
  });
});
