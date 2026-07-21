import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ApprovedPackagesPage } from "./ApprovedPackagesPage";
import { mockFetch } from "../test/mockFetch";

function renderPage() {
  return render(
    <MemoryRouter>
      <ApprovedPackagesPage />
    </MemoryRouter>,
  );
}

describe("ApprovedPackagesPage", () => {
  it("renders packages once loaded", async () => {
    mockFetch(200, [{ id: 3, candidate_id: 9 }]);
    renderPage();
    expect(await screen.findByText("Package #3 (candidate 9)")).toBeInTheDocument();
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
