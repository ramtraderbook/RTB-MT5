import { describe, expect, it } from "vitest";
import { getCampaign, getCampaignCandidates, getCampaigns } from "./campaigns";
import { mockFetch } from "../test/mockFetch";

describe("campaigns API", () => {
  it("getCampaigns fetches the campaigns list", async () => {
    mockFetch(200, []);
    await getCampaigns();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns", undefined);
  });

  it("getCampaign fetches a single campaign by id", async () => {
    mockFetch(200, {});
    await getCampaign("camp-1");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns/camp-1", undefined);
  });

  it("getCampaignCandidates fetches a campaign's candidates", async () => {
    mockFetch(200, []);
    await getCampaignCandidates("camp-1");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns/camp-1/candidates", undefined);
  });

  it("getCampaigns returns ok with the list intact when the 200 body is a proper array", async () => {
    mockFetch(200, [{ id: 1, campaign_id: "camp-1", state: "IDEA" }]);
    const result = await getCampaigns();
    expect(result).toEqual({
      kind: "ok",
      data: [{ id: 1, campaign_id: "camp-1", state: "IDEA" }],
    });
  });

  it("getCampaigns reports an error when a 200 body is an object where the list is expected", async () => {
    mockFetch(200, { id: 1, campaign_id: "camp-1" });
    const result = await getCampaigns();
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("getCampaignCandidates reports an error when a 200 body is not a list", async () => {
    mockFetch(200, { id: 5 });
    const result = await getCampaignCandidates("camp-1");
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("getCampaign returns ok for a proper object body and errors on a list body", async () => {
    mockFetch(200, { id: 1, campaign_id: "camp-1", state: "IDEA" });
    expect(await getCampaign("camp-1")).toEqual({
      kind: "ok",
      data: { id: 1, campaign_id: "camp-1", state: "IDEA" },
    });

    mockFetch(200, [{ id: 1 }]);
    expect(await getCampaign("camp-1")).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
