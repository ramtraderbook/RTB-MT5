import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { mockFetch, mockFetchPending } from "./test/mockFetch";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("App routing", () => {
  it("renders the not-found screen for an unmatched URL", () => {
    mockFetch(200, []);
    renderAt("/does-not-exist");
    expect(screen.getByRole("alert")).toHaveTextContent("Not found: no page matches /does-not-exist");
  });

  it("renders the not-found screen for a known path with a trailing typo", () => {
    mockFetch(200, []);
    renderAt("/packagez");
    expect(screen.getByRole("alert")).toHaveTextContent("Not found: no page matches /packagez");
  });

  it("offers a way back to the campaigns screen from the not-found screen", () => {
    mockFetch(200, []);
    renderAt("/does-not-exist");
    expect(screen.getByRole("link", { name: "Back to campaigns" })).toHaveAttribute("href", "/");
  });

  it("still renders a matched route rather than the not-found screen", () => {
    mockFetchPending();
    renderAt("/");
    expect(screen.queryByText(/no page matches/)).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });
});

/* THE WHOLE REPORT TREE, from the menu.
 *
 * The per-candidate links reach a candidate's own reports; only the
 * index reaches a robustness page or a run predating the naming
 * convention. Without this entry the tree was unreachable unless you
 * were standing on a candidate or knew the URL. */
describe("the reports entry in the navigation", () => {
  it("points at the backend-served index, through the proxy prefix", () => {
    // Every sibling test stubs fetch first; without it this render drives
    // CampaignsListPage's real fetches against the ambient global.
    mockFetchPending();
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: "Reports" });
    expect(link).toHaveAttribute("href", "/api/reports/index.html");
    /* Opened, not routed: the index is a static page the BACKEND serves,
       not a view in this app. */
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });
});

describe("professional workflow shell", () => {
  it("exposes workflow navigation and semantic landmarks", () => {
    mockFetchPending();
    renderAt("/");
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Research workflow" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    for (const name of ["Request monitoring", "Jobs", "Campaigns", "Authoring", "Evaluation", "Approved for demo", "Audits"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "Jobs" })).toHaveAttribute("href", "/operator-jobs");
  });
});
