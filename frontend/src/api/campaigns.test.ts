import { describe, expect, it } from "vitest";
import { getCampaign, getCampaignCandidates, getCampaigns } from "./campaigns";
import { mockFetch } from "../test/mockFetch";
import { campaignResponse, candidateResponse } from "../test/fixtures";

describe("campaigns API", () => {
  it("getCampaigns fetches the campaigns list", async () => {
    mockFetch(200, []);
    await getCampaigns();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns", undefined);
  });

  it("getCampaign fetches a single campaign by id", async () => {
    mockFetch(200, campaignResponse());
    await getCampaign("camp-1");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns/camp-1", undefined);
  });

  it("getCampaignCandidates fetches a campaign's candidates", async () => {
    mockFetch(200, []);
    await getCampaignCandidates("camp-1");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns/camp-1/candidates", undefined);
  });

  it("getCampaigns returns ok with the list intact when the 200 body is a proper array", async () => {
    const body = [campaignResponse({ id: 1, campaign_id: "camp-1", state: "IDEA" })];
    mockFetch(200, body);
    const result = await getCampaigns();
    expect(result).toEqual({ kind: "ok", data: body });
  });

  it("getCampaigns reports an error when a 200 body is an object where the list is expected", async () => {
    mockFetch(200, campaignResponse());
    const result = await getCampaigns();
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("getCampaignCandidates reports an error when a 200 body is not a list", async () => {
    mockFetch(200, candidateResponse());
    const result = await getCampaignCandidates("camp-1");
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("getCampaign returns ok for a proper object body and errors on a list body", async () => {
    const body = campaignResponse({ id: 1, campaign_id: "camp-1", state: "IDEA" });
    mockFetch(200, body);
    expect(await getCampaign("camp-1")).toEqual({ kind: "ok", data: body });

    mockFetch(200, [body]);
    expect(await getCampaign("camp-1")).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  // `phase-8-round2`: these endpoints are wired to CONTRACT guards, so a 200
  // that is the right container but the wrong content is an error result, not
  // an `ok` that crashes a view one field-read later. A shape-only guard
  // accepted both of the bodies below.
  it("getCampaign rejects a 200 object that is missing required campaign fields", async () => {
    mockFetch(200, { id: 1, campaign_id: "camp-1", state: "IDEA" });
    expect(await getCampaign("camp-1")).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  it("getCampaigns rejects a 200 list whose element is missing required campaign fields", async () => {
    mockFetch(200, [campaignResponse(), { id: 2, campaign_id: "camp-2" }]);
    expect(await getCampaigns()).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
