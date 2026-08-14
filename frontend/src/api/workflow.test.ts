import { describe, expect, it } from "vitest";
import { mockFetch } from "../test/mockFetch";
import { getOperatorJob } from "./workflow";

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
});
