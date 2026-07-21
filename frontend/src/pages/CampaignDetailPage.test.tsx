import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CampaignDetailPage } from "./CampaignDetailPage";
import { mockFetch } from "../test/mockFetch";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/campaigns/camp-1"]}>
      <Routes>
        <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("CampaignDetailPage", () => {
  it("renders campaign detail and candidates", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/candidates")) {
          return new Response(
            JSON.stringify([{ id: 5, candidate_id: "cand-5", state: "APPROVED_FOR_DEMO" }]),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response(JSON.stringify({ id: 1, campaign_id: "camp-1", state: "IDEA" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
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
});
