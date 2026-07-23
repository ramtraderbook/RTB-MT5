import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ApprovedPackagesPage } from "./ApprovedPackagesPage";
import { mockFetch } from "../test/mockFetch";
import { approvedPackageResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter>
      <ApprovedPackagesPage />
    </MemoryRouter>,
  );
}

describe("ApprovedPackagesPage", () => {
  it("renders packages once loaded", async () => {
    mockFetch(200, [approvedPackageResponse({ id: 3, candidate_id: 9 })]);
    renderPage();
    expect(await screen.findByText("Package #3 (candidate 9)")).toBeInTheDocument();
  });

  // `phase-8-round2`: a list of objects that are not approved packages used
  // to reach `.map()` and render links built from `undefined`. It must be an
  // error banner instead.
  it("shows an error banner when the 200 list contains objects that are not packages", async () => {
    mockFetch(200, [{ id: 3, candidate_id: 9 }]);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  it("shows an empty state when there are no approved packages", async () => {
    mockFetch(200, []);
    renderPage();
    expect(await screen.findByText("No data")).toBeInTheDocument();
  });

  it("shows a backend-unavailable error on 5xx", async () => {
    mockFetch(500, { detail: "internal", error: "Exception" });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Backend error");
  });
});
