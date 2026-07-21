import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { PackageAuditsPage } from "./PackageAuditsPage";
import { mockFetch } from "../test/mockFetch";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/packages/3/audits"]}>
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
    mockFetch(200, [{ id: 1, verdict: "OK", terminal_id: "audit-1" }]);
    renderPage();
    expect(await screen.findByText("audit-1")).toBeInTheDocument();
  });
});
