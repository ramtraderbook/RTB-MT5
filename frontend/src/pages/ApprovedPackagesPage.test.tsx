import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApprovedPackagesPage } from "./ApprovedPackagesPage";
import { approvalReportFor, candidateIdFromManifest } from "../api/reports";
import { mockFetch, mockFetchByPath } from "../test/mockFetch";
import {
  approvedPackageResponse,
  reportResponse,
} from "../test/fixtures";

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

  it("shows the verified copyable path without claiming installation", async () => {
    mockFetchByPath({
      "/api/approved-packages": {
        status: 200, body: [approvedPackageResponse({ id: 3, candidate_id: 9 })],
      },
      "/api/reports": { status: 200, body: [] },
      "/api/approved-packages/3/export": {
        status: 202,
        body: { job_id: "export-1", kind: "export", state: "succeeded", stdout: "",
          stderr: "", error: null, result_path: "C:/approved/cand-9" },
      },
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Package #3 (candidate 9)");

    await user.click(screen.getByRole("button", { name: "Prepare folder for terminal" }));

    expect(await screen.findByText(/Copyable bundle: C:\/approved\/cand-9/)).toBeInTheDocument();
    expect(screen.getByText(/did not install or run/)).toBeInTheDocument();
  });

  it("shows an export refusal returned by the API", async () => {
    mockFetchByPath({
      "/api/approved-packages": {
        status: 200, body: [approvedPackageResponse({ id: 3, candidate_id: 9 })],
      },
      "/api/reports": { status: 200, body: [] },
      "/api/approved-packages/3/export": {
        status: 409, body: { detail: "bundle conflicts with existing content" },
      },
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Package #3 (candidate 9)");

    await user.click(screen.getByRole("button", { name: "Prepare folder for terminal" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "bundle conflicts with existing content",
    );
  });

  it("pauses bounded polling and retries only the status GET", async () => {
    let jobReads = 0;
    let exportWrites = 0;
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/approved-packages")) return new Response(JSON.stringify([
        approvedPackageResponse({ id: 3, candidate_id: 9 }),
      ]), { status: 200, headers: { "Content-Type": "application/json" } });
      if (url.endsWith("/reports")) return new Response("[]", {
        status: 200, headers: { "Content-Type": "application/json" },
      });
      if (init?.method === "POST") {
        exportWrites += 1;
        return new Response(JSON.stringify({ job_id: "export-1", kind: "export",
          state: "queued", stdout: "", stderr: "", error: null, result_path: null }),
        { status: 202, headers: { "Content-Type": "application/json" } });
      }
      jobReads += 1;
      const failed = jobReads <= 3;
      return new Response(JSON.stringify(failed ? { detail: "temporary" }
        : { job_id: "export-1", kind: "export", state: "succeeded", stdout: "",
            stderr: "", error: null, result_path: "C:/approved/cand-9" }), {
        status: failed ? 500 : 200,
        headers: { "Content-Type": "application/json" },
      });
    }));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Package #3 (candidate 9)");
    await user.click(screen.getByRole("button", { name: "Prepare folder for terminal" }));

    const retry = await screen.findByRole("button", { name: "Retry status refresh" },
      { timeout: 5000 });
    await user.click(retry);

    expect(await screen.findByText("Export job: succeeded", {}, { timeout: 3000 }))
      .toBeInTheDocument();
    expect(exportWrites).toBe(1);
    expect(jobReads).toBe(4);
  }, 10000);
});

/* THE LAST ARTEFACT BEFORE A DEMO ACCOUNT.
 *
 * `approved-for-demo` is the terminal stage the driver writes when a
 * candidate is approved, and the packages page had no way to reach it. */
describe("the approval report link", () => {
  const manifest = { candidate: { candidate_id: "20260805-xauusd-h4-macd-rsi-c001" } };

  it("digs the TEXT candidate id out of the manifest", () => {
    /* `ApprovedPackageResponse.candidate_id` is the NUMERIC row id while
       a report directory is named after the TEXT business id, and
       `GET /candidates/{id}` takes the text one too -- so the number
       cannot be resolved through the API at all. The manifest is the only
       place both live together. */
    expect(candidateIdFromManifest(approvedPackageResponse({ manifest }))).toBe(
      "20260805-xauusd-h4-macd-rsi-c001",
    );
  });

  it("returns null rather than guessing when the manifest lacks it", () => {
    /* `manifest` is deliberately untyped on both sides -- it is owned by
       `rtb.campaign`. A wrong link into another candidate's evidence is
       far worse than an absent one. */
    for (const shape of [{}, { candidate: null }, { candidate: { candidate_id: 7 } }]) {
      expect(candidateIdFromManifest(approvedPackageResponse({ manifest: shape }))).toBeNull();
    }
  });

  it("matches the approval report by STAGE, not by recency", () => {
    /* A candidate directory routinely also holds hand-driven tanteos, and
       linking the newest of those from a package would misrepresent it as
       the approval evidence. */
    const pkg = approvedPackageResponse({ manifest });
    const approval = reportResponse({
      slug: "20260805-xauusd-h4-macd-rsi-c001",
      stage: "approved-for-demo",
      stage_base: "approved-for-demo",
      name: "approved.html",
    });
    const tanteo = reportResponse({
      slug: "20260805-xauusd-h4-macd-rsi-c001",
      stage: "sig-h4",
      stage_base: "sig-h4",
      name: "tanteo.html",
    });
    expect(approvalReportFor(pkg, [tanteo, approval])).toBe(approval);
  });

  it("finds nothing when the approval report belongs to another candidate", () => {
    const pkg = approvedPackageResponse({ manifest });
    const foreign = reportResponse({
      slug: "some-other-candidate-c001",
      stage: "approved-for-demo",
      stage_base: "approved-for-demo",
    });
    expect(approvalReportFor(pkg, [foreign])).toBeNull();
  });

  it("renders the anchor, with the href the backend composed", async () => {
    /* THE WIRING, not just the matcher. A first version of this test only
       asserted the link was ABSENT -- which passes unchanged against the
       page that has no link code at all, so the anchor, its href, its
       target and its label were pinned by nothing. */
    mockFetchByPath({
      "/api/approved-packages": { status: 200, body: [approvedPackageResponse({ manifest })] },
      "/api/reports": {
        status: 200,
        body: [
          reportResponse({
            slug: "20260805-xauusd-h4-macd-rsi-c001",
            stage: "approved-for-demo",
            stage_base: "approved-for-demo",
            kind: "pipeline",
            name: "approved-for-demo-20260805-083129.html",
            url: "/reports/20260805-xauusd-h4-macd-rsi-c001/approved-for-demo-20260805-083129.html",
          }),
        ],
      },
    });
    renderPage();
    const link = await screen.findByRole("link", { name: "Approval report" });
    expect(link).toHaveAttribute(
      "href",
      "/api/reports/20260805-xauusd-h4-macd-rsi-c001/approved-for-demo-20260805-083129.html",
    );
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });

  it("draws no link when the candidate has no approval report", async () => {
    mockFetchByPath({
      "/api/approved-packages": { status: 200, body: [approvedPackageResponse({ manifest })] },
      "/api/reports": { status: 200, body: [] },
    });
    renderPage();
    await screen.findByText(/Package #/);
    expect(screen.queryByRole("link", { name: "Approval report" })).not.toBeInTheDocument();
  });

  it("draws no link for a hand-driven stage that merely starts with the reserved name", async () => {
    /* `stage_base` is the reserved-name PREFIX, so `approved-for-demo-v2`
       splits to `approved-for-demo`. Matching on it would label a tanteo
       as the approval evidence; `kind` is what tells them apart. */
    mockFetchByPath({
      "/api/approved-packages": { status: 200, body: [approvedPackageResponse({ manifest })] },
      "/api/reports": {
        status: 200,
        body: [
          reportResponse({
            slug: "20260805-xauusd-h4-macd-rsi-c001",
            stage: "approved-for-demo-v2",
            stage_base: "approved-for-demo",
            variant: "v2",
            kind: "exploratory",
          }),
        ],
      },
    });
    renderPage();
    await screen.findByText(/Package #/);
    expect(screen.queryByRole("link", { name: "Approval report" })).not.toBeInTheDocument();
  });
});
