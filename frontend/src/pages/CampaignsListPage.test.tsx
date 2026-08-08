import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { CampaignsListPage, ResearchBinding } from "./CampaignsListPage";
import { mockFetch, mockFetchByPath, mockFetchPending } from "../test/mockFetch";
import { campaignResponse, researchBindingResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter>
      <CampaignsListPage />
    </MemoryRouter>,
  );
}

describe("CampaignsListPage", () => {
  it("shows a loading state before the fetch resolves", () => {
    mockFetchPending();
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
    /* THE BINDING PANEL ANSWERS HEALTHILY, so the single alert this
       asserts on can only be the campaign list's. A first version drove
       BOTH fetches to the same failure and relaxed the assertion to
       `alerts.some(...)` -- which the sibling panel satisfied on its own,
       so deleting the list's entire error branch left the test green. */
    mockFetchByPath({
      "/api/campaigns": { status: 503, body: { detail: "leaked", error: "TerminalNotInstalledError" } },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Audit service unavailable");
  });

  // A 200 whose body violates the backend's own `response_model` used to
  // reach `.map()` and throw, with no error state and no boundary to catch
  // it. It must surface as an ordinary error banner instead.
  it("shows an error banner, not a crash, when a 200 body is an object instead of a list", async () => {
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: campaignResponse() },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  // `phase-8-round2`: same requirement one level deeper. A LIST of objects
  // that are not campaigns passed the shape-only guard and reached the view,
  // which then rendered blank `<Link>` entries built from `undefined`
  // fields. The contract guard makes it an honest error banner.
  it("shows an error banner when the 200 list contains objects that are not campaigns", async () => {
    mockFetchByPath({
      "/api/campaigns": { status: 200, body: [{ unrelated: true }] },
      "/api/research/binding": { status: 200, body: researchBindingResponse() },
    });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });
});

/* WHICH CAMPAIGN THE NEXT RESEARCH SESSION WILL USE.
 *
 * The one backend route this shell did not consume, and it answers a
 * question that misled real work: an MCP stdio server is spawned
 * by its CLIENT and never re-reads its arguments, so creating a campaign
 * does not move a session already open. */
describe("ResearchBinding", () => {
  it("names the bound campaign, its window and the file it came from", async () => {
    mockFetch(200, researchBindingResponse());
    render(<ResearchBinding />);
    const text = await screen.findByText(/will bind to/);
    expect(text).toHaveTextContent("20260805-eurusd-h4-turtle-donchian-001");
    expect(text).toHaveTextContent("EURUSD H4");
    expect(text).toHaveTextContent("2017-10-10 → 2025-01-01");
    /* The file is the SUBJECT of the claim, so it is named. A first
       version fetched `path`, guarded it, and rendered it nowhere. */
    expect(text).toHaveTextContent("config/active-research.json");
  });

  it("scopes the claim to a session that does not name its own campaign", async () => {
    /* THE CORRECTNESS OF THE WORDING. The binding supplies DEFAULTS for
       flags an invocation OMITS -- `_apply_active_binding_or_exit()`
       returns without opening the file when nothing is missing, and
       `merge_into()` never overwrites a flag that was passed. A first
       version said "Next research session binds to X" flatly, which is
       false for any `.mcp.json` carrying its own `--campaign-id`. */
    mockFetch(200, researchBindingResponse());
    render(<ResearchBinding />);
    expect(
      await screen.findByText(/A research session that does not name its own campaign/),
    ).toBeInTheDocument();
  });

  it("prescribes no remedy for a session already running", async () => {
    /* Whether a respawn suffices or the session must be reopened depends
       on whether THAT session's `.mcp.json` carries the flags, which this
       panel cannot see -- and the two backend docs describing it each
       assume a different answer. Saying nothing is the only honest
       option, so this pins the absence. */
    mockFetch(200, researchBindingResponse());
    render(<ResearchBinding />);
    await screen.findByText(/will bind to/);
    const body = document.body.textContent ?? "";
    expect(body).not.toMatch(/reopen|respawn|restart/i);
  });

  it("says which file is empty when nothing is declared, and what that costs", async () => {
    /* NOT "the next session will refuse to start", which a first version
       claimed: an invocation that passes the seven research flags never
       reads this file and starts normally. The refusal is real only for
       a session that does NOT name its own campaign. */
    mockFetch(200, researchBindingResponse({ campaign_id: null }));
    render(<ResearchBinding />);
    const text = await screen.findByText(/No campaign is declared/);
    expect(text).toHaveTextContent("config/active-research.json");
    expect(text).toHaveTextContent("--campaign-id");
  });

  it("omits the window when the binding is partial", async () => {
    mockFetch(200, researchBindingResponse({ from_date: null, to_date: null }));
    render(<ResearchBinding />);
    const text = await screen.findByText(/will bind to/);
    expect(text).not.toHaveTextContent("evidence window");
  });
});
