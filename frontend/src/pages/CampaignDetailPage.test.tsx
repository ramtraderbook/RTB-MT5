import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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
    expect(screen.getByText("Source: strategy_designs")).toBeInTheDocument();
    expect(screen.getByText("GENERATION FAILED")).toBeInTheDocument();
    const rows = screen.getAllByRole("row").filter((row) => row.textContent?.includes("design"));
    expect(rows[0]).toHaveTextContent("failed-design");
    expect(rows[1]).toHaveTextContent("good-design");
  });

  it("uses measured OOS drawdown provenance for a heterogeneous column header without imputing unavailable rows", async () => {
    const comparison = { campaign_id: "camp-1", rows: [
      { design_id: "measured-design", candidate_id: "cand-1", outcome: "APPROVED_FOR_DEMO", reason: "approved", metrics: [{ label: "Maximum drawdown", value: 120, unit: "account currency", provenance: "oos_results.metrics_json.max_drawdown", unavailable_reason: null }], report_slugs: [] },
      { design_id: "unavailable-design", candidate_id: null, outcome: "GENERATION_FAILED", reason: "compile", metrics: [{ label: "Maximum drawdown", value: null, unit: "account currency", provenance: "strategy_designs", unavailable_reason: "No OOS drawdown was measured." }], report_slugs: [] },
    ] };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).endsWith("/comparison") ? comparison : String(input).endsWith("/reports") ? [] : campaignResponse({ campaign_id: "camp-1" })),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    render(<MemoryRouter initialEntries={["/campaigns/camp-1"]}><Routes><Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} /></Routes></MemoryRouter>);

    expect(await screen.findByRole("columnheader", { name: "Maximum balance drawdown" })).toBeInTheDocument();
    const measuredRow = screen.getByRole("row", { name: /measured-design/ });
    const unavailableRow = screen.getByRole("row", { name: /unavailable-design/ });
    expect(measuredRow).toHaveTextContent("120 account currency");
    expect(unavailableRow).toHaveTextContent("No OOS drawdown was measured.");
    expect(unavailableRow).not.toHaveTextContent("120 account currency");
  });

  it("states next-start binding and creates only a copyable MCP brief", async () => {
    const comparison = { campaign_id: "camp-1", rows: [] };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = url.endsWith("/comparison") ? comparison
        : url.endsWith("/reports") ? []
          : url.includes("authoring-guidance?recipe=rsi2")
            ? { binding_matches: true, checklist: [], recipes: [{ id: "rsi2", summary: "RSI2" }],
                brief: "Use MCP and check_prior_attempts." }
            : url.endsWith("/authoring-guidance")
              ? { binding_matches: true, checklist: [
                  { label: "Agent MCP session confirmed this campaign with bind_campaign", complete: false },
                ], recipes: [{ id: "rsi2", summary: "RSI2" }], brief: null }
              : init?.method === "POST"
                ? { file_campaign_id: "camp-1", ready_for_next_start: true,
                    open_session_cannot_be_updated: true }
                : campaignResponse({ campaign_id: "camp-1" });
      return new Response(JSON.stringify(body), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/campaigns/camp-1"]}><Routes>
      <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "camp-1" });

    await user.click(screen.getByRole("button", { name: "Work on this campaign" }));
    expect(await screen.findByRole("status")).toHaveTextContent("next MCP start");
    expect(screen.getByRole("status")).toHaveTextContent("open session cannot be updated");
    await user.click(screen.getByRole("button", { name: "Load checklist" }));
    await user.selectOptions(screen.getByLabelText("Bounded recipe"), "rsi2");
    await user.click(screen.getByRole("button", { name: "Prepare MCP brief" }));

    expect(await screen.findByText(/Use MCP and check_prior_attempts/)).toBeInTheDocument();
    expect(screen.getByText(/creates no candidate and authors no MQL5/)).toBeInTheDocument();
  });

  it("frames the campaign with an eyebrow, folds declared JSON and keeps scalar facts visible", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).endsWith("/comparison") ? { campaign_id: "camp-1", rows: [] }
        : String(input).endsWith("/reports") ? []
          : campaignResponse({ campaign_id: "camp-1", spec: { symbol: "GBPJPY", timeframe: "H1" }, limits: { max_candidates: 3 } })),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    const { container } = render(<MemoryRouter initialEntries={["/campaigns/camp-1"]}><Routes>
      <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
    </Routes></MemoryRouter>);

    const heading = await screen.findByRole("heading", { name: "camp-1" });
    expect(heading.querySelector("code")).toHaveTextContent("camp-1");
    const root = container.querySelector(".campaign-detail")!;
    expect(root).toHaveClass("page-stack");
    expect(within(root as HTMLElement).getByText("Campaign", { selector: ".eyebrow" })).toBeInTheDocument();

    expect(screen.getByRole("rowheader", { name: "state" })).toBeVisible();
    expect(screen.queryByRole("rowheader", { name: "spec" })).not.toBeInTheDocument();
    expect(screen.queryByRole("rowheader", { name: "limits" })).not.toBeInTheDocument();
    const spec = screen.getByText("Declared spec");
    const limits = screen.getByText("Declared limits");
    expect(spec.tagName).toBe("SUMMARY");
    expect(limits.tagName).toBe("SUMMARY");
    expect(spec.parentElement!.querySelector(".campaign-json pre")).toHaveTextContent("\"symbol\": \"GBPJPY\"");
    expect(limits.parentElement!.querySelector(".campaign-json pre")).toHaveTextContent("\"max_candidates\": 3");
    expect(screen.getByText(/"symbol": "GBPJPY"/)).not.toBeVisible();

    for (const name of ["Work on this campaign", "Load checklist"]) {
      expect(screen.getByRole("button", { name })).toHaveAttribute("type", "button");
    }
  });

  it("scrolls the comparison inside a named focusable region and shows one loading status", async () => {
    let releaseComparison: (value: Response) => void = () => {};
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/comparison")) return new Promise<Response>((resolve) => { releaseComparison = resolve; });
      return Promise.resolve(new Response(JSON.stringify(url.endsWith("/reports") ? [] : campaignResponse({ campaign_id: "camp-1" })),
        { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    render(<MemoryRouter initialEntries={["/campaigns/camp-1"]}><Routes>
      <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
    </Routes></MemoryRouter>);

    await screen.findByRole("heading", { name: "camp-1" });
    expect(screen.getAllByRole("status")).toHaveLength(1);
    releaseComparison(new Response(JSON.stringify({ campaign_id: "camp-1", rows: [
      { design_id: "design-1", candidate_id: "cand-1", outcome: "APPROVED_FOR_DEMO", reason: "approved", metrics: [], report_slugs: [] },
    ] }), { status: 200, headers: { "Content-Type": "application/json" } }));

    const region = await screen.findByRole("region", { name: "Campaign comparison results" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(within(region).getByRole("link", { name: "design-1" })).toHaveAttribute("href", "/designs/design-1");
    expect(within(region).getByRole("link", { name: "cand-1" })).toHaveAttribute("href", "/candidates/cand-1");
    expect(within(region).getByRole("columnheader", { name: "Reason" })).toHaveClass("campaign-reason");
  });

  it("shows a binding mutation failure instead of silently doing nothing", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = url.endsWith("/comparison") ? { campaign_id: "camp-1", rows: [] }
        : url.endsWith("/reports") ? []
          : init?.method === "POST" ? { detail: "binding file is not writable" }
            : campaignResponse({ campaign_id: "camp-1" });
      return new Response(JSON.stringify(body), {
        status: init?.method === "POST" ? 409 : 200,
        headers: { "Content-Type": "application/json" },
      });
    }));
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/campaigns/camp-1"]}><Routes>
      <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: "camp-1" });

    await user.click(screen.getByRole("button", { name: "Work on this campaign" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("binding file is not writable");
  });

  it("announces loading and failure inside the themed campaign root", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => undefined)));
    const pending = render(<MemoryRouter initialEntries={["/campaigns/camp-x"]}><Routes><Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} /></Routes></MemoryRouter>);
    expect(screen.getAllByRole("status")[0].closest(".page-stack.campaign-detail")).not.toBeNull();
    pending.unmount();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "campaign not found" }), { status: 404, headers: { "Content-Type": "application/json" } })));
    render(<MemoryRouter initialEntries={["/campaigns/camp-x"]}><Routes><Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} /></Routes></MemoryRouter>);
    expect((await screen.findAllByRole("alert"))[0].closest(".page-stack.campaign-detail")).not.toBeNull();
  });
});
