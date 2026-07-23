import { describe, expect, it } from "vitest";
import { getPackageAudits, getPackages } from "./packages";
import { mockFetch } from "../test/mockFetch";
import { approvedPackageResponse, auditResultResponse } from "../test/fixtures";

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

  it("getPackages returns ok with the list intact for a contract-complete body", async () => {
    const body = [approvedPackageResponse({ id: 3, candidate_id: 9 })];
    mockFetch(200, body);
    expect(await getPackages()).toEqual({ kind: "ok", data: body });
  });

  it("getPackageAudits returns ok with the list intact for a contract-complete body", async () => {
    const body = [auditResultResponse({ id: 1, terminal_id: "audit-1" })];
    mockFetch(200, body);
    expect(await getPackageAudits(7)).toEqual({ kind: "ok", data: body });
  });

  // `phase-8-round2`: contract guards, not shape guards.
  it("getPackages rejects a 200 list element that is missing required package fields", async () => {
    mockFetch(200, [{ id: 3, candidate_id: 9 }]);
    expect(await getPackages()).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  it("getPackageAudits rejects a 200 list element that is missing required audit fields", async () => {
    mockFetch(200, [{ id: 1, verdict: "OK", terminal_id: "audit-1" }]);
    expect(await getPackageAudits(7)).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
