import { describe, expect, it } from "vitest";
import { getPackageAudits, getPackages } from "./packages";
import { mockFetch } from "../test/mockFetch";

describe("packages API", () => {
  it("getPackages fetches the approved packages list", async () => {
    mockFetch(200, []);
    await getPackages();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/approved-packages", undefined);
  });

  it("getPackageAudits fetches audits for a package id", async () => {
    mockFetch(200, []);
    await getPackageAudits(7);
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/approved-packages/7/audits", undefined);
  });
});
