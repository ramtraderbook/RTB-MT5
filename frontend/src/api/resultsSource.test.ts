import { describe, expect, it, vi } from "vitest";
import { getResultsSource } from "./resultsSource";

describe("getResultsSource", () => {
  it("recognizes the isolated viewer identity", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "ok", data: { mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 } });
  });
});
