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
});
