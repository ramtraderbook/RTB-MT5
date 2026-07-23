import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { CampaignsListPage } from "./CampaignsListPage";
import { mockFetch } from "../test/mockFetch";
import { campaignResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter>
      <CampaignsListPage />
    </MemoryRouter>,
  );
}

describe("CampaignsListPage", () => {
  it("shows a loading state before the fetch resolves", () => {
    mockFetch(200, []);
    renderPage();
    // Assertion runs synchronously, before the mocked fetch promise settles.
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("renders campaigns once loaded", async () => {
    mockFetch(200, [campaignResponse({ id: 1, campaign_id: "camp-1", state: "IDEA" })]);
    renderPage();
    expect(await screen.findByText("camp-1 (IDEA)")).toBeInTheDocument();
  });

  it("shows an empty state when the list is empty", async () => {
    mockFetch(200, []);
    renderPage();
    expect(await screen.findByText("No data")).toBeInTheDocument();
  });

  it("shows a backend-unavailable error on 5xx", async () => {
    mockFetch(503, { detail: "leaked", error: "TerminalNotInstalledError" });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Audit service unavailable");
  });

  // A 200 whose body violates the backend's own `response_model` used to
  // reach `.map()` and throw, with no error state and no boundary to catch
  // it. It must surface as an ordinary error banner instead.
  it("shows an error banner, not a crash, when a 200 body is an object instead of a list", async () => {
    mockFetch(200, campaignResponse());
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  // `phase-8-round2`: same requirement one level deeper. A LIST of objects
  // that are not campaigns passed the shape-only guard and reached the view,
  // which then rendered blank `<Link>` entries built from `undefined`
  // fields. The contract guard makes it an honest error banner.
  it("shows an error banner when the 200 list contains objects that are not campaigns", async () => {
    mockFetch(200, [{ unrelated: true }]);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });
});
