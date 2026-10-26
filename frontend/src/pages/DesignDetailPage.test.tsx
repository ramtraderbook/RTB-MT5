import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { DesignDetailPage } from "./DesignDetailPage";
import { reportResponse } from "../test/fixtures";

describe("DesignDetailPage", () => {
  it("explains a pre-candidate compile failure and later not-reached stages", async () => {
    const dossier = {
      design: { design_id: "design-failed", campaign_id: "camp-1", status: "GENERATION_FAILED", candidate_id: null, failure_stage: "compile", created_at_utc: "t0", finalized_at_utc: "t1" },
      outcome: "GENERATION_FAILED",
      outcome_reason: "Generation stopped at compile.",
      timeline: [
        { key: "generation", status: "passed", label: "Code generation", reason: "preceded", occurred_at_utc: null, source: "strategy_designs", metrics: [], thresholds: [] },
        { key: "compilation", status: "failed", label: "Compilation", reason: "compile", occurred_at_utc: "t1", source: "strategy_designs", metrics: [], thresholds: [] },
        { key: "smoke", status: "not_reached", label: "Smoke test", reason: "stopped", occurred_at_utc: null, source: "strategy_designs", metrics: [], thresholds: [] },
      ],
      report_slugs: ["design-failed"], candidate_id: null,
    };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).endsWith("/reports") ? [] : dossier),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    render(<MemoryRouter initialEntries={["/designs/design-failed"]}><Routes><Route path="/designs/:designId" element={<DesignDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("Generation stopped at compile.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Compilation: failed" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Smoke test: not reached" })).toBeInTheDocument();
    expect(screen.getByText(/Outcome:/).parentElement).toHaveTextContent("GENERATION FAILED");
    expect(screen.getByText("No candidate was minted.")).toBeInTheDocument();
  });

  it("frames the design with an eyebrow, a term list and a muted compact lifecycle", async () => {
    const dossier = {
      design: { design_id: "design-ok", campaign_id: "camp-1", status: "VERIFIED", candidate_id: "cand-1", failure_stage: null, created_at_utc: "t0", finalized_at_utc: "t1" },
      outcome: "VERIFIED", outcome_reason: "Minted.",
      timeline: [
        { key: "generation", status: "passed", label: "Code generation", reason: "preceded", occurred_at_utc: null, source: "strategy_designs", metrics: [], thresholds: [] },
        { key: "smoke", status: "unavailable", label: "Smoke test", reason: "No smoke record.", occurred_at_utc: null, source: "strategy_designs", metrics: [], thresholds: [] },
      ],
      report_slugs: [], candidate_id: "cand-1",
    };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).endsWith("/reports") ? [] : dossier),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    const { container } = render(<MemoryRouter initialEntries={["/designs/design-ok"]}><Routes><Route path="/designs/:designId" element={<DesignDetailPage />} /></Routes></MemoryRouter>);

    const heading = await screen.findByRole("heading", { name: "design-ok" });
    expect(heading.querySelector("code")).toHaveTextContent("design-ok");
    const root = container.querySelector(".design-detail")!;
    expect(root).toHaveClass("page-stack");
    expect(within(root as HTMLElement).getByText("Design", { selector: ".eyebrow" })).toBeInTheDocument();
    expect(screen.getByText("Outcome:").tagName).toBe("DT");
    expect(screen.getByText("Reason:").tagName).toBe("DT");
    expect(screen.getByText("Minted.").tagName).toBe("DD");
    const stages = within(screen.getByRole("list", { name: "Pre-candidate lifecycle" })).getAllByRole("listitem");
    expect(stages.map((stage) => stage.getAttribute("data-status"))).toEqual(["passed", "unavailable"]);
    expect(within(stages[1]).getByRole("heading", { name: "Smoke test: unavailable" })).toBeInTheDocument();
    expect(within(stages[1]).getByText("No smoke record.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "camp-1" })).toHaveAttribute("href", "/campaigns/camp-1");
    expect(screen.getByRole("link", { name: "cand-1" })).toHaveAttribute("href", "/candidates/cand-1");
  });

  it("renders an exact-slug pre-candidate report as a safe reachable link", async () => {
    const dossier = {
      design: { design_id: "design-failed", campaign_id: "camp-1", status: "GENERATION_FAILED", candidate_id: null, failure_stage: "compile", created_at_utc: "t0", finalized_at_utc: "t1" },
      outcome: "GENERATION_FAILED", outcome_reason: "Generation stopped at compile.",
      timeline: [{ key: "compilation", status: "failed", label: "Compilation", reason: "compile", occurred_at_utc: "t1", source: "strategy_designs", metrics: [], thresholds: [] }],
      report_slugs: ["design-failed"], candidate_id: null,
    };
    const report = reportResponse({ slug: "design-failed", title: "Compilation failure report", stage: "compile", url: "/reports/design-failed/compile.html" });
    const unrelated = reportResponse({ slug: "design-other", title: "Unrelated report", url: "/reports/design-other/report.html" });
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).endsWith("/reports") ? [unrelated, report] : dossier),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    render(<MemoryRouter initialEntries={["/designs/design-failed"]}><Routes><Route path="/designs/:designId" element={<DesignDetailPage />} /></Routes></MemoryRouter>);
    const link = await screen.findByRole("link", { name: "Compilation failure report" });
    expect(link).toHaveAttribute("href", "/api/reports/design-failed/compile.html");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
    expect(screen.queryByRole("link", { name: "Unrelated report" })).not.toBeInTheDocument();
  });

  it("announces loading and failure inside the themed design root", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => undefined)));
    const pending = render(<MemoryRouter initialEntries={["/designs/design-x"]}><Routes><Route path="/designs/:designId" element={<DesignDetailPage />} /></Routes></MemoryRouter>);
    expect(screen.getByRole("status").closest(".page-stack.design-detail")).not.toBeNull();
    pending.unmount();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "design not found" }), { status: 404, headers: { "Content-Type": "application/json" } })));
    render(<MemoryRouter initialEntries={["/designs/design-x"]}><Routes><Route path="/designs/:designId" element={<DesignDetailPage />} /></Routes></MemoryRouter>);
    expect((await screen.findByRole("alert")).closest(".page-stack.design-detail")).not.toBeNull();
  });
});
