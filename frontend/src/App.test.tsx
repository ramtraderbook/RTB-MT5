import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { mockFetch } from "./test/mockFetch";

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
    mockFetch(200, []);
    renderAt("/");
    expect(screen.queryByText(/no page matches/)).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });
});
