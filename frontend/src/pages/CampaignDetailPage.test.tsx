import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CampaignDetailPage } from "./CampaignDetailPage";
import { campaignResponse } from "../test/fixtures";

describe("CampaignDetailPage", () => {
  it("shows persisted-order mixed outcomes without ranking or imputing missing values", async () => {
    const comparison = { campaign_id: "camp-1", rows: [
      { design_id: "failed-design", candidate_id: null, outcome: "GENERATION_FAILED", reason: "compile", metrics: [{ label: "Evaluation metrics", value: null, unit: null, provenance: "strategy_designs", unavailable_reason: "No candidate was minted for this design." }], report_slugs: ["failed-design"] },
      { design_id: "good-design", candidate_id: "cand-1", outcome: "APPROVED_FOR_DEMO", reason: "approved", metrics: [{ label: "Profit factor", value: 1.4, unit: null, provenance: "oos_results.metrics_json", unavailable_reason: null }], report_slugs: ["good-design", "cand-1"] },
    ] };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).endsWith("/comparison") ? comparison : String(input).endsWith("/reports") ? [] : campaignResponse({ campaign_id: "camp-1" })),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    render(<MemoryRouter initialEntries={["/campaigns/camp-1"]}><Routes><Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Campaign comparison" })).toBeInTheDocument();
    expect(screen.getByText(/No ranking/)).toBeInTheDocument();
    expect(screen.getByText("No candidate was minted for this design.")).toBeInTheDocument();
    const rows = screen.getAllByRole("row").filter((row) => row.textContent?.includes("design"));
    expect(rows[0]).toHaveTextContent("failed-design");
    expect(rows[1]).toHaveTextContent("good-design");
  });
});
