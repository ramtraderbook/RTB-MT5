import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CampaignDetailPage } from "./CampaignDetailPage";
import { mockFetch } from "../test/mockFetch";
import { campaignResponse, candidateResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/campaigns/camp-1"]}>
      <Routes>
        <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** The detail page issues TWO requests; this routes each URL to its own
 * contract-complete body. */
function mockCampaignAndCandidates(candidatesResponse: () => Response): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith("/candidates")) return candidatesResponse();
      return jsonResponse(campaignResponse({ id: 1, campaign_id: "camp-1", state: "IDEA" }));
    }),
  );
}

describe("CampaignDetailPage", () => {
  it("renders campaign detail and candidates", async () => {
    mockCampaignAndCandidates(() =>
      jsonResponse([
        candidateResponse({ id: 5, candidate_id: "cand-5", state: "APPROVED_FOR_DEMO" }),
      ]),
    );
    renderPage();
    expect(await screen.findByRole("heading", { name: "camp-1" })).toBeInTheDocument();
    expect(await screen.findByText("cand-5 (APPROVED_FOR_DEMO)")).toBeInTheDocument();
  });

  it("shows a not-found error and no partial candidate data on 404", async () => {
    mockFetch(404, { detail: "campaign_id 'camp-1' not found", error: "KeyError" });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
    expect(screen.queryByText(/APPROVED_FOR_DEMO/)).not.toBeInTheDocument();
  });

  it("renders the campaign detail plus a candidates-section error when the candidates sub-fetch 5xxs", async () => {
    mockCampaignAndCandidates(() =>
      jsonResponse({ detail: "internal", error: "Exception" }, 500),
    );
    renderPage();
    expect(await screen.findByRole("heading", { name: "camp-1" })).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent("Backend error");
  });

  it("renders the campaign detail plus an empty-state candidates section when there are no candidates", async () => {
    mockCampaignAndCandidates(() => jsonResponse([]));
    renderPage();
    expect(await screen.findByRole("heading", { name: "camp-1" })).toBeInTheDocument();
    expect(await screen.findByText("No data")).toBeInTheDocument();
  });

  // `phase-8-round2`: the two sections fail independently. A candidates list
  // that violates its contract must degrade only the candidates section —
  // the campaign it belongs to is still valid and still renders.
  it("keeps the campaign section intact when only the candidates body violates its contract", async () => {
    mockCampaignAndCandidates(() => jsonResponse([{ id: 5, candidate_id: "cand-5" }]));
    renderPage();
    expect(await screen.findByRole("heading", { name: "camp-1" })).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });
});
