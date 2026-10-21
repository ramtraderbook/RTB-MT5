import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { strategyLibraryResponse, strategyVersionDetailResponse } from "./test/fixtures";
import { mockFetchByPath, mockFetchPending } from "./test/mockFetch";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

/** The paired backend's explicit answer: this is the NORMAL case. */
const operatorMode = { status: 200, body: { mode: "operator" } };

/** The isolated results viewer's source-specific answer. */
const readOnlyMode = {
  status: 200,
  body: {
    mode: "read_only", source_id: "archive", campaign_id: "campaign",
    database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1,
  },
};

describe("App routing", () => {
  it("renders the not-found screen for an unmatched URL in normal operator mode", async () => {
    mockFetchByPath({ "/api/results-source": operatorMode });
    renderAt("/does-not-exist");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found: no page matches /does-not-exist");
  });

  it("renders the not-found screen for a known path with a trailing typo", async () => {
    mockFetchByPath({ "/api/results-source": operatorMode });
    renderAt("/packagez");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found: no page matches /packagez");
  });

  it("offers a way back to the campaigns screen from the not-found screen", async () => {
    mockFetchByPath({ "/api/results-source": operatorMode });
    renderAt("/does-not-exist");
    expect(await screen.findByRole("link", { name: "Back to campaigns" })).toHaveAttribute("href", "/");
  });

  it("shows a passive loading shell while results-source is pending", () => {
    mockFetchPending();
    renderAt("/");
    expect(screen.queryByRole("banner")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading application");
  });

  it("renders a source-probe error for network or server failures", async () => {
    mockFetchByPath({ "/api/results-source": { status: 500, body: { detail: "nope" } } });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Results source probe failed: Backend error");
  });

  it("renders a source-probe error for a network failure", async () => {
    vi.stubGlobal("fetch", async () => { throw new TypeError("offline"); });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Results source probe failed: Network error");
  });

  it("renders a source-probe error for an unknown mode instead of choosing a shell", async () => {
    mockFetchByPath({ "/api/results-source": { status: 200, body: { mode: "unknown" } } });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Results source probe failed: Invalid response body");
  });

  it("renders a source-probe error for a malformed viewer body", async () => {
    mockFetchByPath({ "/api/results-source": { status: 200, body: { mode: "read_only", source_id: "archive" } } });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Results source probe failed: Invalid response body");
  });

  it("mounts the viewer shell only after a valid source response", async () => {
    mockFetchByPath({ "/api/results-source": readOnlyMode });
    renderAt("/");
    expect(await screen.findByText("Read-only results viewer")).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Research workflow" })).not.toBeInTheDocument();
  });
});

/* THE 404 COMPATIBILITY FALLBACK.
 *
 * A backend started before the explicit probe existed answers 404 here,
 * and that absence must still mean "normal operator shell" -- the frontend
 * may be reloaded against a not-yet-restarted API. It is a FALLBACK, not
 * the contract: the paired backend answers 200 `{"mode":"operator"}`, which
 * the normal-mode tests below pin. */
describe("a stale backend that predates the explicit mode probe", () => {
  it("still resolves to the normal operator shell on a 404", async () => {
    mockFetchByPath({ "/api/results-source": { status: 404, body: { detail: "Not found" } } });
    renderAt("/");
    expect(await screen.findByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Research workflow" })).toBeInTheDocument();
    expect(screen.queryByText("Read-only results viewer")).not.toBeInTheDocument();
  });
});

/* THE WHOLE REPORT TREE, from the menu.
 *
 * The per-candidate links reach a candidate's own reports; only the
 * index reaches a robustness page or a run predating the naming
 * convention. Without this entry the tree was unreachable unless you
 * were standing on a candidate or knew the URL. */
describe("the reports entry in the navigation", () => {
  it("points at the backend-served index, through the proxy prefix", async () => {
    mockFetchByPath({ "/api/results-source": operatorMode });
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );
    const link = await screen.findByRole("link", { name: "Reports" });
    expect(link).toHaveAttribute("href", "/api/reports/index.html");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });
});

describe("the pipeline map entry in the navigation", () => {
  it("opens the backend-served atlas separately from Reports", async () => {
    mockFetchByPath({ "/api/results-source": operatorMode });
    renderAt("/");

    const mapLink = await screen.findByRole("link", { name: "Mapa del pipeline" });
    expect(mapLink).toHaveAttribute("href", "/api/pipeline-map/pipeline-atlas.html");
    expect(mapLink).toHaveAttribute("target", "_blank");
    expect(mapLink).toHaveAttribute("rel", "noreferrer");
    expect(screen.getByRole("link", { name: "Reports" })).toHaveAttribute(
      "href", "/api/reports/index.html",
    );
  });
});

describe("the approved results report entry in the navigation", () => {
  it("opens the backend HTML directly, separately from the app and other reports", async () => {
    mockFetchByPath({ "/api/results-source": operatorMode });
    renderAt("/");

    const link = await screen.findByRole("link", { name: "Approved results report" });
    expect(link).toHaveAttribute("href", "/api/reports/final-results.html?verdict=approved");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
    expect(screen.getByRole("link", { name: "Final results" })).toHaveAttribute("href", "/final-results");
    expect(screen.getByRole("link", { name: "Reports" })).toHaveAttribute("href", "/api/reports/index.html");
    expect(screen.getByRole("link", { name: "Mapa del pipeline" })).toHaveAttribute(
      "href", "/api/pipeline-map/pipeline-atlas.html",
    );
  });
});

describe("strategy library navigation", () => {
  it("opens a version dossier by clicking a published version from the catalogue", async () => {
    mockFetchByPath({
      "/api/results-source": operatorMode,
      "/api/strategy-library?include_sources=true": { status: 200, body: [strategyLibraryResponse()] },
      "/api/strategy-library/library-turtle/versions/version-1": {
        status: 200,
        body: strategyVersionDetailResponse(),
      },
    });
    const user = userEvent.setup();
    renderAt("/strategies");
    await user.click(await screen.findByRole("link", { name: "Version version-1" }));
    expect(await screen.findByRole("heading", { name: "Turtle · version-1" })).toBeInTheDocument();
  });
});

describe("professional workflow shell", () => {
  it("preserves normal navigation after an explicit operator mode", async () => {
    mockFetchByPath({ "/api/results-source": operatorMode });
    renderAt("/");
    expect(await screen.findByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Research workflow" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.queryByText("Read-only results viewer")).not.toBeInTheDocument();
    const routes = {
      "Request monitoring": "/research-requests",
      Jobs: "/operator-jobs",
      Campaigns: "/",
      Authoring: "/create-campaign",
      "Approved for demo": "/packages",
      Audits: "/audit-results",
      "Strategy library": "/strategies",
    };
    for (const [name, href] of Object.entries(routes)) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
    }
    expect(screen.queryByRole("link", { name: "Evaluation" })).not.toBeInTheDocument();
  });
});
