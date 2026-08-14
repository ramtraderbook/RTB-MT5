import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { reportResponse } from "../test/fixtures";
import { EvaluationDossier, ReportCatalogue } from "./EvaluationDossier";
import { candidateResponse } from "../test/fixtures";

function renderCatalogue(slugs = ["cand-5"]) {
  return render(<MemoryRouter><ReportCatalogue slugs={slugs} /></MemoryRouter>);
}

describe("ReportCatalogue", () => {
  it("renders its loading state while the catalogue request is pending", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => undefined)));
    renderCatalogue();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("renders the shared error state when the catalogue request fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", {
      status: 500,
      headers: { "Content-Type": "application/json" },
    })));
    renderCatalogue();
    expect(await screen.findByRole("alert")).toHaveTextContent("Backend error");
  });

  it("distinguishes an empty catalogue from a catalogue with no matching reports", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("[]", {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })));
    const view = renderCatalogue();
    expect(await screen.findByText("No reports are available in the catalogue.")).toBeInTheDocument();

    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([reportResponse({ slug: "other" })]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })));
    view.unmount();
    renderCatalogue();
    expect(await screen.findByText("No reports match the persisted design or candidate identifiers.")).toBeInTheDocument();
  });

  it("visually groups pipeline reports apart from exploratory and auxiliary reports", async () => {
    const reports = [
      reportResponse({ slug: "cand-5", name: "pipeline.html", title: "Pipeline result" }),
      reportResponse({ slug: "cand-5", name: "explore.html", title: "Exploratory result", kind: "exploratory" }),
    ];
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(reports), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })));
    renderCatalogue();
    expect(await screen.findByRole("heading", { name: "Pipeline reports" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Exploratory and auxiliary reports" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Pipeline result" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Exploratory result" })).toBeInTheDocument();
  });
});

describe("professional decision summary", () => {
  it("leads with legacy evidence without inferring a pass", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    render(<MemoryRouter><EvaluationDossier dossier={{
      candidate: candidateResponse({ state: "APPROVED_FOR_DEMO" }),
      outcome: "APPROVED_FOR_DEMO", outcome_reason: "Legacy approval.",
      timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
      professional_summary: {
        status: "LEGACY", profile_conformance: "LEGACY", statistical_sufficiency: "LEGACY",
        causality: "LEGACY", true_walk_forward: "LEGACY", reproducibility: "LEGACY",
        blockers: ["Legacy candidate predates professional evidence."],
      }, optimization_trials: [],
    }} /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Decision summary" })).toBeInTheDocument();
    expect(screen.getByText("Legacy candidate predates professional evidence.")).toBeInTheDocument();
    expect(screen.queryByText("Professional evidence: PASS")).not.toBeInTheDocument();
  });
});
