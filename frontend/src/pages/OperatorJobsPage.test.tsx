import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getOperatorJob, listOperatorJobs, type OperatorJobListItem } from "../api/workflow";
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

function ok(items: OperatorJobListItem[]) {
  return { kind: "ok" as const, data: { items, next_cursor: null } };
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

    await waitFor(() => expect(screen.getAllByText("Not recorded")).toHaveLength(2));
    expect(screen.getByText("No progress recorded")).toBeInTheDocument();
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
