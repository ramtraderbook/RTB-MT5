import { describe, expect, it, vi } from "vitest";
import { getResearchRequest, listResearchRequests } from "./researchRequests";
import * as requestApi from "./researchRequests";
import { mockFetch } from "../test/mockFetch";

const projection = {
  request_id: "req-1",
  campaign_id: "20260814-eurusd-h1-natural-001",
  candidate_id: null,
  design_id: null,
  execution_mode: "STAGED",
  stage: "REQUEST_VALIDATED",
  outcome: "CHECKPOINT_COMMITTED",
  assumptions: ["Closed bars only"],
  ambiguities: [],
  instruction_sha256: "a".repeat(64),
  job_id: null,
  action_id: "action-1",
  action: "CREATE",
} as const;

describe("research request projection API", () => {
  it("exports only read operations and performs a detail GET", async () => {
    expect(Object.keys(requestApi).sort()).toEqual(["getResearchRequest", "listResearchRequests"]);
    mockFetch(200, projection);

    expect(await getResearchRequest("req-1")).toEqual({ kind: "ok", data: projection });
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/research-requests/req-1", undefined);
  });

  it("lists MCP-created requests through a campaign-scoped GET", async () => {
    mockFetch(200, [projection]);

    expect(await listResearchRequests(projection.campaign_id)).toEqual({
      kind: "ok",
      data: [projection],
    });
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/campaigns/20260814-eurusd-h1-natural-001/research-requests",
      undefined,
    );
    expect(vi.mocked(globalThis.fetch).mock.calls[0][1]).toBeUndefined();
  });

  it("preserves absent legacy attribution instead of synthesizing it", async () => {
    mockFetch(200, projection);
    const result = await getResearchRequest("req-1");

    expect(result.kind).toBe("ok");
    if (result.kind === "ok") {
      expect(result.data.design_id).toBeNull();
      expect(result.data.candidate_id).toBeNull();
      expect(result.data.job_id).toBeNull();
    }
  });

  it.each([
    ["stage", "MAGIC_UNKNOWN_STAGE"],
    ["outcome", "SERVER_CONTINUING"],
    ["execution_mode", "BACKGROUND"],
    ["action", "RETRY"],
  ])("fails closed on unsupported %s lifecycle data", async (field, value) => {
    mockFetch(200, { ...projection, [field]: value });

    expect(await getResearchRequest("req-1")).toEqual({
      kind: "backendError", status: 0, message: "Invalid response body",
    });
  });

  it("fails closed when one item in a list is malformed", async () => {
    mockFetch(200, [projection, { ...projection, request_id: 42 }]);

    expect(await listResearchRequests(projection.campaign_id)).toEqual({
      kind: "backendError", status: 0, message: "Invalid response body",
    });
  });
});
