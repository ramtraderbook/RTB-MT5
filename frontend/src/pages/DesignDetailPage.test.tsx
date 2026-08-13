import { render, screen } from "@testing-library/react";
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
});
