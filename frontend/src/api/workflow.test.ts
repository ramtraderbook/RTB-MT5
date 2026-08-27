import { describe, expect, it } from "vitest";
import { mockFetch } from "../test/mockFetch";
import { getOperatorJob, listOperatorJobs } from "./workflow";

describe("operator workflow API", () => {
  it("fails closed when a successful job response carries an unsupported state", async () => {
    mockFetch(200, {
      job_id: "job-from-future",
      kind: "drive",
      state: "paused",
      stdout: null,
      stderr: null,
      error: null,
      result_path: null,
    });

    const result = await getOperatorJob("job-from-future");

    expect(result).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/operator-jobs/job-from-future",
      undefined,
    );
  });

  it("lists all jobs without inventing candidate or state filters", async () => {
    mockFetch(200, { items: [], next_cursor: null });

    const result = await listOperatorJobs(undefined, undefined, undefined, 200);

    expect(result).toEqual({ kind: "ok", data: { items: [], next_cursor: null } });
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/operator-jobs?limit=200", undefined);
  });
});
