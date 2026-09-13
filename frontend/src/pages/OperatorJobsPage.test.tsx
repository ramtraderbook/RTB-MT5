import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  getOperatorJob,
  listOperatorJobs,
  type OperatorJobListItem,
  type OperatorJobOutcomeSummary,
} from "../api/workflow";
import { OperatorJobsPage } from "./OperatorJobsPage";

vi.mock("../api/workflow", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/workflow")>(),
  listOperatorJobs: vi.fn(),
  getOperatorJob: vi.fn(),
}));

const running: OperatorJobListItem = {
  job_id: "job-running",
  kind: "drive",
  state: "running",
  campaign_public_id: "campaign-1",
  candidate_public_id: "candidate-1",
  created_at_utc: "2026-08-27T16:00:00Z",
  finished_at_utc: null,
  exit_code: null,
  phase: "winner-revalidation",
  completed_units: 17,
  total_units: 100,
  unit: "blocks",
  recorded_at_utc: "2026-08-27T16:59:56Z",
};

const summary: OperatorJobOutcomeSummary = {
  execution_jobs_total: 7,
  execution_state_counts: { succeeded: 7 },
  execution_outcome_counts: { completed: 7 },
  verified_evaluations_total: 2,
  oos_passed: 1,
  oos_failed: 1,
  unknown_jobs: 5,
  oos_pass_percent: 50,
  oos_failed_percent: 50,
  distinct_candidates: 3,
  distinct_families: 2,
  unknown_family_jobs: 1,
  execution_unit: "operator_job",
  evaluation_unit: "database_local_oos_evaluation",
  family_unit: "advisory_structural_family_fingerprint",
  database_local: true,
  family_is_economic_independence: false,
};

function ok(items: OperatorJobListItem[], nextCursor: string | null = null, pageSummary?: OperatorJobOutcomeSummary) {
  return { kind: "ok" as const, data: { items, next_cursor: nextCursor, ...(pageSummary ? { summary: pageSummary } : {}) } };
}

function renderPage() {
  return render(<MemoryRouter><OperatorJobsPage /></MemoryRouter>);
}

async function flushInitialLoad() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe("OperatorJobsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.setSystemTime(new Date("2026-08-27T17:00:00Z"));
  });

  afterEach(() => vi.useRealTimers());

  it("polls while a running job remains active and shows recent progress prominently", async () => {
    vi.useFakeTimers();
    vi.mocked(listOperatorJobs).mockResolvedValue(ok([running]));
    renderPage();

    await flushInitialLoad();
    expect(screen.getByText("4 s ago")).toBeInTheDocument();
    expect(screen.getByText("17 / 100 blocks")).toBeInTheDocument();
    expect(listOperatorJobs).toHaveBeenCalledTimes(1);

    await act(async () => vi.advanceTimersByTimeAsync(5_000));
    expect(listOperatorJobs).toHaveBeenCalledTimes(2);
  });

  it("does not poll when every job is terminal", async () => {
    vi.useFakeTimers();
    vi.mocked(listOperatorJobs).mockResolvedValue(ok([{ ...running, state: "succeeded", exit_code: 0 }]));
    renderPage();

    await flushInitialLoad();
    expect(screen.getByText("Succeeded", { selector: ".status-badge" })).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(30_000));
    expect(listOperatorJobs).toHaveBeenCalledTimes(1);
  });

  it("renders an empty result without an error or further polling", async () => {
    vi.useFakeTimers();
    vi.mocked(listOperatorJobs).mockResolvedValue(ok([]));
    renderPage();

    await flushInitialLoad();
    expect(screen.getByText("No operator jobs recorded.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(30_000));
    expect(listOperatorJobs).toHaveBeenCalledTimes(1);
  });

  it("never calls the reconcile-on-read job detail API", async () => {
    vi.mocked(listOperatorJobs).mockResolvedValue(ok([running]));
    renderPage();

    expect(await screen.findByText("candidate-1")).toBeInTheDocument();
    expect(getOperatorJob).not.toHaveBeenCalled();
  });

  it("renders jobs without a progress row", async () => {
    vi.mocked(listOperatorJobs).mockResolvedValue(ok([{
      ...running,
      phase: null,
      completed_units: null,
      total_units: null,
      unit: null,
      recorded_at_utc: null,
    }]));
    renderPage();

    const row = (await screen.findByText("candidate-1")).closest("tr")!;
    const cells = within(row).getAllByRole("cell");
    expect(cells[3]).toHaveTextContent("No progress recorded");
    expect(cells[10]).toHaveTextContent("Not recorded");
  });

  it("renders full-scope outcomes with explicit units and safe row details", async () => {
    vi.mocked(listOperatorJobs).mockResolvedValue(ok([{
      ...running,
      state: "succeeded",
      execution_outcome: "completed",
      research_outcome: "oos_passed",
      research_stage: "final-oos",
      research_reason: "Verified",
      evaluation_identity: { kind: "oos_result", id: 3 },
      family_fingerprint: "f".repeat(64),
      diagnostic_category: "present",
    }], null, { ...summary, oos_pass_percent: null, oos_failed_percent: null }));
    renderPage();

    expect(await screen.findByText("Execution jobs: 7")).toBeInTheDocument();
    expect(screen.getByText("Verified database-local OOS evaluations: 2")).toBeInTheDocument();
    expect(screen.getByText("OOS passed: 1 (N/A)")).toBeInTheDocument();
    expect(screen.getByText("OOS failed: 1 (N/A)")).toBeInTheDocument();
    expect(screen.getByText("Unknown jobs: 5")).toBeInTheDocument();
    expect(screen.getByText("Distinct candidates: 3")).toBeInTheDocument();
    expect(screen.getByText(/Structural family fingerprints: 2.*not independent economic strategies/)).toBeInTheDocument();
    expect(screen.getByText("OOS passed")).toBeInTheDocument();
    expect(screen.getByText("Final oos: Verified")).toBeInTheDocument();
    expect(screen.getByText("OOS evaluation #3")).toBeInTheDocument();
    expect(screen.getByText("Diagnostic available")).toBeInTheDocument();
    expect(screen.queryByText(/stdout|stderr|raw error/i)).not.toBeInTheDocument();
  });

  it("uses explicit unknown fallbacks when a legacy server omits outcomes", async () => {
    vi.mocked(listOperatorJobs).mockResolvedValue(ok([running]));
    renderPage();

    expect(await screen.findByText("Outcome summary unavailable from this server.")).toBeInTheDocument();
    const row = screen.getByText("candidate-1").closest("tr")!;
    const cells = within(row).getAllByRole("cell");
    expect(cells[1]).toHaveTextContent("Unknown");
    expect(cells[2]).toHaveTextContent("Unknown");
  });

  it("preserves filters, appends the cursor page, and uses the latest server summary", async () => {
    vi.mocked(listOperatorJobs).mockImplementation((_candidate, _state, _signal, _limit, options) => Promise.resolve(
      options?.cursor === "next+cursor"
        ? ok([{ ...running, job_id: "second", candidate_public_id: "candidate-2", research_outcome: "oos_failed" }], null, { ...summary, execution_jobs_total: 9 })
        : ok([{ ...running, job_id: "first" }], "next+cursor", summary),
    ));
    renderPage();

    await screen.findByText("candidate-1");
    fireEvent.change(screen.getByLabelText("State"), { target: { value: "running" } });
    fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "drive" } });
    fireEvent.change(screen.getByLabelText("Research outcome"), { target: { value: "oos_passed" } });
    fireEvent.change(screen.getByLabelText("Created from (inclusive, UTC)"), { target: { value: "2026-08-01T00:00" } });
    fireEvent.change(screen.getByLabelText("Created to (exclusive, UTC)"), { target: { value: "2026-09-01T00:00" } });
    await waitFor(() => expect(vi.mocked(listOperatorJobs)).toHaveBeenLastCalledWith(
      undefined, "running", expect.any(AbortSignal), 200,
      { kind: "drive", research: "oos_passed", created_from_utc: "2026-08-01T00:00:00Z", created_to_utc: "2026-09-01T00:00:00Z" },
    ));

    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("candidate-2")).toBeInTheDocument();
    expect(screen.getByText("OOS failed")).toBeInTheDocument();
    expect(screen.getByText("Execution jobs: 9")).toBeInTheDocument();
    expect(vi.mocked(listOperatorJobs)).toHaveBeenLastCalledWith(
      undefined, "running", undefined, 200,
      { kind: "drive", research: "oos_passed", created_from_utc: "2026-08-01T00:00:00Z", created_to_utc: "2026-09-01T00:00:00Z", cursor: "next+cursor" },
    );
  });

  it("pauses first-page polling after load more so appended rows remain intact", async () => {
    vi.useFakeTimers();
    vi.mocked(listOperatorJobs).mockImplementation((_candidate, _state, _signal, _limit, options) => Promise.resolve(
      options?.cursor === "next+cursor"
        ? ok([{ ...running, job_id: "second", candidate_public_id: "candidate-2" }], null, summary)
        : ok([{ ...running, job_id: "first" }], "next+cursor", summary),
    ));
    renderPage();

    await flushInitialLoad();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await flushInitialLoad();
    expect(screen.getByText("candidate-2")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(6_000));

    expect(screen.getByText("candidate-1")).toBeInTheDocument();
    expect(screen.getByText("candidate-2")).toBeInTheDocument();
    expect(listOperatorJobs).toHaveBeenCalledTimes(2);
  });

  it("ignores a deferred load-more response after a filter reset", async () => {
    let resolveMore!: (value: ReturnType<typeof ok>) => void;
    vi.mocked(listOperatorJobs).mockImplementation((_candidate, _state, _signal, _limit, options) => {
      if (options?.cursor === "next+cursor") return new Promise((resolve) => { resolveMore = resolve; });
      if (options?.kind === "export") return Promise.resolve(ok([{ ...running, candidate_public_id: "candidate-b" }], null, { ...summary, execution_jobs_total: 8 }));
      return Promise.resolve(ok([running], "next+cursor", summary));
    });
    renderPage();

    await screen.findByText("candidate-1");
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "export" } });
    expect(await screen.findByText("candidate-b")).toBeInTheDocument();
    await act(async () => resolveMore(ok([{ ...running, candidate_public_id: "stale" }], "stale-cursor", { ...summary, execution_jobs_total: 99 })));

    expect(screen.queryByText("stale")).not.toBeInTheDocument();
    expect(screen.getByText("Execution jobs: 8")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  it("keeps loaded rows when loading another page fails", async () => {
    vi.useFakeTimers();
    vi.mocked(listOperatorJobs)
      .mockResolvedValueOnce(ok([running], "next+cursor", summary))
      .mockResolvedValueOnce({ kind: "backendError", status: 0, message: "Network error" });
    renderPage();

    await flushInitialLoad();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await flushInitialLoad();
    expect(screen.getByRole("alert")).toHaveTextContent("The backend could not be reached");
    await act(async () => vi.advanceTimersByTimeAsync(6_000));
    expect(screen.getByText("candidate-1")).toBeInTheDocument();
    expect(listOperatorJobs).toHaveBeenCalledTimes(2);
  });

  it("resets pagination when a filter changes", async () => {
    vi.useFakeTimers();
    vi.mocked(listOperatorJobs).mockImplementation((_candidate, _state, _signal, _limit, options) => Promise.resolve(
      options?.cursor === "next+cursor"
        ? ok([{ ...running, job_id: "second", candidate_public_id: "candidate-2" }], null, summary)
        : options?.kind === "export"
          ? ok([{ ...running, job_id: "export", candidate_public_id: "candidate-export" }], "export-cursor", summary)
          : ok([running], "next+cursor", summary),
    ));
    renderPage();

    await flushInitialLoad();
    expect(screen.getByRole("button", { name: "Load more" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await flushInitialLoad();
    expect(screen.getByText("candidate-2")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "export" } });
    await flushInitialLoad();
    expect(vi.mocked(listOperatorJobs)).toHaveBeenLastCalledWith(
      undefined, undefined, expect.any(AbortSignal), 200, { kind: "export" },
    );
    expect(screen.getByText("candidate-export")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(6_000));
    expect(listOperatorJobs).toHaveBeenCalledTimes(4);
  });

  it("stops after an API failure and allows only an explicit retry", async () => {
    vi.useFakeTimers();
    vi.mocked(listOperatorJobs).mockResolvedValue({
      kind: "backendError", status: 0, message: "Network error",
    });
    renderPage();

    await flushInitialLoad();
    expect(screen.getByRole("alert")).toHaveTextContent("The backend could not be reached");
    await act(async () => vi.advanceTimersByTimeAsync(30_000));
    expect(listOperatorJobs).toHaveBeenCalledTimes(1);

    vi.mocked(listOperatorJobs).mockResolvedValue(ok([]));
    fireEvent.click(screen.getByRole("button", { name: "Retry request" }));
    await flushInitialLoad();
    expect(screen.getByText("No operator jobs recorded.")).toBeInTheDocument();
    expect(listOperatorJobs).toHaveBeenCalledTimes(2);
  });
});
