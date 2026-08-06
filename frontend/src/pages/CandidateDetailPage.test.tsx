import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { CandidateDetailPage, CandidateReports, EvidenceBlock } from "./CandidateDetailPage";
import { mockFetch } from "../test/mockFetch";
import { candidateDetailResponse, reportResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/candidates/cand-5"]}>
      <Routes>
        <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const fullCandidate = candidateDetailResponse({
  oos_result: {
    id: 1,
    campaign_id: 1,
    candidate_id: 5,
    backtest_id: 1,
    passed: true,
    metrics: { sharpe: 1.1 },
    recorded_at_utc: "2026-01-01T00:00:00Z",
  },
  walk_forward_result: {
    id: 1,
    candidate_id: 5,
    fold_windows: [],
    fold_metrics: [],
    profitable_fold_fraction: 0.8,
    max_fold_profit_share: 0.3,
    passed: true,
    recorded_at_utc: "2026-01-01T00:00:00Z",
  },
  sensitivity_result: {
    id: 1,
    candidate_id: 5,
    base_params: {},
    grid_points: [],
    grid_metrics: [],
    robust_point_fraction: 0.9,
    baseline_net_profit: 100,
    evaluation_from_utc: "2026-01-01T00:00:00Z",
    evaluation_to_utc: "2026-01-02T00:00:00Z",
    passed: true,
    recorded_at_utc: "2026-01-01T00:00:00Z",
  },
  monte_carlo_result: null,
});

/** `phase-8-round2` R2-F1: the persisted optimization stage the detail
 * page never surfaced — the selected point, its objective score, and the
 * grid the gate actually evaluated. */
const optimizationResult = {
  id: 11,
  candidate_id: 5,
  pass_number: 2,
  base_params: { period: 14 },
  grid_points: [{ period: 14 }, { period: 21 }],
  grid_metrics: [{ net_profit: 10 }, { net_profit: 25 }],
  scores: [0.5, 2.5],
  objective_name: "net_profit_over_max_drawdown",
  best_index: 1,
  best_params: { period: 21 },
  best_score: 7.5,
  evaluation_from_utc: "2026-01-01T00:00:00Z",
  evaluation_to_utc: "2026-06-30T00:00:00Z",
  passed: true,
  recorded_at_utc: "2026-01-01T00:00:00Z",
};

describe("CandidateDetailPage", () => {
  it("renders a partial evidence chain: 3 populated blocks, 1 marked not reached", async () => {
    mockFetch(200, fullCandidate);
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "OOS result" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Walk-forward result" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sensitivity result" })).toBeInTheDocument();

    const monteCarloSection = screen.getByRole("heading", { name: "Monte Carlo result" }).closest("section");
    expect(monteCarloSection).toHaveTextContent("not reached");
  });

  it("pre-fills the audit link with the numeric row id, not the string candidateId", async () => {
    mockFetch(200, fullCandidate);
    renderPage();
    const link = await screen.findByRole("link", { name: "Run audit" });
    expect(link).toHaveAttribute("href", "/audits/run?candidate_id=5");
  });

  it("shows a not-found error for an unknown candidate id", async () => {
    mockFetch(404, { detail: "candidate_id 'cand-5' not found", error: "KeyError" });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });

  it("marks all 5 evidence blocks as not reached when every evidence result is null", async () => {
    mockFetch(200, candidateDetailResponse());
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    for (const title of [
      "Optimization result",
      "OOS result",
      "Walk-forward result",
      "Sensitivity result",
      "Monte Carlo result",
    ]) {
      const section = screen.getByRole("heading", { name: title }).closest("section");
      expect(section).toHaveTextContent("not reached");
    }
  });

  // `phase-8-round2` R2-F1: before this change the optimization stage was
  // persisted by the backend but had NO projection and NO block here, so a
  // human auditing an APPROVED_FOR_DEMO candidate saw only the
  // `optimization_passes` count and never the evidence behind it.
  it("renders the optimization evidence block with its selected point, score and grid", async () => {
    mockFetch(200, candidateDetailResponse({ optimization_result: optimizationResult }));
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    const section = screen.getByRole("heading", { name: "Optimization result" }).closest("section");
    expect(section).not.toHaveTextContent("not reached");
    // Scalars land in the key/value table...
    expect(screen.getByRole("row", { name: /pass_number/ })).toHaveTextContent("2");
    expect(screen.getByRole("row", { name: /best_score/ })).toHaveTextContent("7.5");
    expect(screen.getByRole("row", { name: /best_index/ })).toHaveTextContent("1");
    expect(screen.getByRole("row", { name: /objective_name/ })).toHaveTextContent(
      "net_profit_over_max_drawdown",
    );
    // ...and the JSON blobs are shown as-is, like every other block's.
    for (const key of ["base_params", "best_params", "grid_points", "grid_metrics", "scores"]) {
      expect(screen.getByRole("heading", { name: key })).toBeInTheDocument();
    }
  });

  it("marks the optimization block not reached while the other four are populated", async () => {
    mockFetch(200, { ...fullCandidate, monte_carlo_result: null, optimization_result: null });
    renderPage();

    expect(await screen.findByRole("heading", { name: "cand-5" })).toBeInTheDocument();
    const section = screen.getByRole("heading", { name: "Optimization result" }).closest("section");
    expect(section).toHaveTextContent("not reached");
    expect(
      screen.getByRole("heading", { name: "OOS result" }).closest("section"),
    ).not.toHaveTextContent("not reached");
  });

  it("shows an error banner when the response omits the optimization evidence key", async () => {
    const withoutOptimization: Record<string, unknown> = { ...candidateDetailResponse() };
    delete withoutOptimization.optimization_result;
    mockFetch(200, withoutOptimization);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  // `phase-8-round2`: the fetch-boundary contract guard now rejects a body
  // that OMITS an evidence key, so the page can no longer be driven into
  // this state through the network. The guard is the first line of defense,
  // not the only one — a `null`-only check here used to fall through to
  // `Object.entries(undefined)` and throw, unmounting the entire tree via
  // `AppErrorBoundary`. This is the honest way to prove the second line.
  it("shows an error banner instead of rendering when the response omits an evidence key", async () => {
    const withoutOosResult: Record<string, unknown> = { ...candidateDetailResponse() };
    delete withoutOosResult.oos_result;
    mockFetch(200, withoutOosResult);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });
});

describe("EvidenceBlock", () => {
  it("renders 'not reached' for a null block", () => {
    render(<EvidenceBlock title="OOS result" data={null} />);
    expect(screen.getByRole("heading", { name: "OOS result" })).toBeInTheDocument();
    expect(screen.getByText("not reached")).toBeInTheDocument();
  });

  // Defense in depth: an ABSENT block arrives as `undefined`, which is
  // `!== null`. Before this fix it reached `Object.entries(undefined)` and
  // threw a TypeError.
  it("renders 'not reached' for an undefined block instead of throwing", () => {
    render(<EvidenceBlock title="Monte Carlo result" data={undefined} />);
    expect(screen.getByRole("heading", { name: "Monte Carlo result" })).toBeInTheDocument();
    expect(screen.getByText("not reached")).toBeInTheDocument();
  });

  it("still renders a populated block's scalar fields", () => {
    render(<EvidenceBlock title="OOS result" data={{ id: 1, passed: true }} />);
    expect(screen.getByRole("row", { name: /passed/ })).toHaveTextContent("true");
  });
});

/* THE LINK BETWEEN THE TWO SURFACES.
 *
 * Before this, the shell and the generated reports were disconnected: an
 * operator drove a campaign here and then had to know that a separate
 * static page existed elsewhere to see any measurement. Nothing in the
 * app pointed at it. */
describe("CandidateReports", () => {
  function renderReports(candidateId = "20260805-eurusd-h4-turtle-donchian-c001") {
    return render(
      <MemoryRouter>
        <CandidateReports candidateId={candidateId} />
      </MemoryRouter>,
    );
  }

  it("lists only the reports filed under this candidate", async () => {
    /* EXACT DIRECTORY MATCH. `GET /reports` returns the whole tree --
     * there is no per-candidate route -- so the filter is the only thing
     * standing between this operator and another candidate's numbers.
     * The design-phase directory differs by ONE character (`-001` vs
     * `-c001`) and must not be swept in by a prefix match. */
    mockFetch(200, [
      reportResponse({
        name: "mine.html",
        url: "/reports/20260805-eurusd-h4-turtle-donchian-c001/mine.html",
        stage: "in-sample",
        stage_base: "in-sample",
      }),
      reportResponse({
        slug: "20260805-eurusd-h4-turtle-donchian-001",
        name: "theirs.html",
        stage: "smoke",
        stage_base: "smoke",
      }),
      reportResponse({
        slug: "some-other-candidate-c001",
        name: "other.html",
        stage: "smoke",
        stage_base: "smoke",
      }),
    ]);
    renderReports();
    /* COUNT THE LINKS, not just the absence of a word. A first version
       overrode `stage` on the foreign fixtures but not `stage_base` --
       which is the field actually rendered -- so "smoke" was never in the
       DOM whether the filter ran or not, and the negative assertion could
       not fail. */
    const links = await screen.findAllByRole("link");
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", expect.stringContaining("mine.html"));
  });

  it("points the link through the same prefix every fetch uses", async () => {
    /* The backend composes `url` against ITS route space (`/reports/...`)
     * while the browser reaches the backend through the dev proxy's
     * `/api`. Getting this wrong yields a link that 404s against Vite's
     * own server while every fetch beside it works -- silent, and only
     * visible by clicking. */
    mockFetch(200, [reportResponse()]);
    renderReports();
    const link = await screen.findByRole("link", { name: "in-sample" });
    expect(link).toHaveAttribute(
      "href",
      "/api/reports/20260805-eurusd-h4-turtle-donchian-c001/in-sample-20260805-120000.html",
    );
  });

  it("opens the report beside the candidate, not over it", async () => {
    /* A report is a self-contained page served by the backend, not a view
     * in this app: a same-tab navigation would drop the operator out of
     * the shell. `noreferrer` because `_blank` otherwise hands the opened
     * page a live `window.opener`. */
    mockFetch(200, [reportResponse()]);
    renderReports();
    const link = await screen.findByRole("link", { name: "in-sample" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });

  it("says so when the candidate has no reports yet", async () => {
    mockFetch(200, [reportResponse({ slug: "someone-else-c001" })]);
    renderReports();
    expect(
      await screen.findByText("No reports are filed under this candidate id."),
    ).toBeInTheDocument();
  });

  it("shows the variant when one was recorded", async () => {
    mockFetch(200, [
      reportResponse({ stage: "in-sample-ec50", stage_base: "in-sample", variant: "ec50" }),
    ]);
    renderReports();
    /* The link names the STAGE and the variant sits beside it -- not
       `in-sample-ec50 · ec50`, which repeats itself. */
    const link = await screen.findByRole("link", { name: "in-sample" });
    expect(link).toBeInTheDocument();
    expect(screen.getByText("· ec50")).toBeInTheDocument();
  });
});

describe("the reports section degrades without blocking the page", () => {
  it("still renders the candidate's evidence when the listing fails", async () => {
    /* THE PROPERTY THAT MATTERS. The reports listing is supplementary;
     * an unreachable or malformed one must never replace the evidence
     * the operator opened this page for. `mockFetch` answers BOTH calls
     * with the same body, so the reports request receives a candidate
     * object and fails its array guard -- which is exactly the shape of
     * the failure being pinned. */
    mockFetch(200, fullCandidate);
    renderPage();
    expect(await screen.findByText("cand-5")).toBeInTheDocument();
    /* ASSERT THE MECHANISM, not merely that the page survived: the
       reports request receives a candidate OBJECT, fails `isArrayOf`, and
       must surface as a local alert INSIDE this section. Without this the
       test passed identically had the request SUCCEEDED.
       Awaited, because the candidate resolves first -- a synchronous read
       catches the section still showing `Loading…`. */
    const alert = await screen.findByText(/Invalid response body/);
    expect(alert.closest("section")).toContainElement(
      screen.getByRole("heading", { name: "Reports" }),
    );
    /* And the evidence the operator came for is still on the page. */
    expect(screen.getByText("Params")).toBeInTheDocument();
  });
});

describe("the two kinds of report are not drawn alike", () => {
  function renderReports(candidateId = "20260805-eurusd-h4-turtle-donchian-c001") {
    return render(
      <MemoryRouter>
        <CandidateReports candidateId={candidateId} />
      </MemoryRouter>,
    );
  }

  it("puts the gated stage above the hand-driven tanteos", async () => {
    /* `kind` exists precisely for this. Measured on the operator's tree:
       one candidate holds 66 reports of which exactly ONE is a pipeline
       stage, and the listing arrives newest-first -- so a flat list would
       have rendered the single gated measurement below 65 tanteos, which
       is the reading `rtb.api.models.ReportResponse.kind` says the shell
       must not produce. */
    mockFetch(200, [
      reportResponse({ name: "t.html", stage: "sig-h4", stage_base: "sig-h4", kind: "exploratory" }),
      reportResponse({ name: "g.html", stage: "in-sample", kind: "pipeline" }),
    ]);
    renderReports();
    expect(await screen.findByRole("heading", { name: "From the pipeline" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Exploration" })).toBeInTheDocument();
    const body = document.body.textContent ?? "";
    expect(body.indexOf("From the pipeline")).toBeLessThan(body.indexOf("Exploration"));
  });

  it("omits a block that has no reports rather than drawing an empty one", async () => {
    mockFetch(200, [reportResponse({ kind: "pipeline" })]);
    renderReports();
    expect(await screen.findByRole("heading", { name: "From the pipeline" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Exploration" })).not.toBeInTheDocument();
  });
});
