import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { PackageAuditsPage } from "./PackageAuditsPage";
import { mockFetch, mockFetchPending } from "../test/mockFetch";
import { auditResultResponse } from "../test/fixtures";

function renderPage(initialEntry = "/packages/3/audits") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route path="/packages/:approvedPackageId/audits" element={<PackageAuditsPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("PackageAuditsPage", () => {
  it("shows a not-found error for an unknown package id", async () => {
    mockFetch(404, { detail: "approved_package_id 3 not found", error: "HTTPException" });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });

  it("renders audits once loaded", async () => {
    mockFetch(200, [auditResultResponse({ id: 1, verdict: "OK", terminal_id: "audit-1" })]);
    renderPage();
    expect(await screen.findByText("audit-1")).toBeInTheDocument();
  });

  // `phase-8-round2`: an audit row rendered from a body that does not honour
  // `AuditResultResponse` would show a table of blanks and imply a recorded
  // verdict that was never validated. It must be an error banner instead.
  it("shows an error banner when the 200 list contains objects that are not audit results", async () => {
    mockFetch(200, [{ id: 1, verdict: "OK", terminal_id: "audit-1" }]);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  it("shows a loading state while the fetch is in flight", () => {
    mockFetchPending();
    renderPage();
    // Loading is synchronous first render, before the mocked promise resolves.
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("shows an empty state for a known package with a legitimate 200 [] response (distinct from 404)", async () => {
    mockFetch(200, []);
    renderPage();
    expect(await screen.findByText("No data")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a client-side invalid-id state for a non-numeric route param, without fetching", async () => {
    mockFetch(200, [auditResultResponse()]);
    renderPage("/packages/not-a-number/audits");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid package id");
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });
});
