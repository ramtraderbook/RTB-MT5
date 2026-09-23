import { describe, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import type { ResultsViewerPage } from "../pages/ResultsViewerPage";
import { getResultsSource, type OperatorResultsSource } from "./resultsSource";

type ViewerSourceProp = ComponentProps<typeof ResultsViewerPage>["source"];

describe("getResultsSource", () => {
  it("recognizes the paired backend's explicit operator mode", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "operator" }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "ok", data: { mode: "operator" } });
  });

  it("recognizes the isolated viewer identity", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "ok", data: { mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 } });
  });

  it("accepts a viewer source with no selected campaign", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "read_only", source_id: "archive", campaign_id: null, database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }), { status: 200 }));
    await expect(getResultsSource()).resolves.toMatchObject({ kind: "ok", data: { campaign_id: null } });
  });

  it("refuses an operator body that carries viewer and path fields", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "operator", source_id: "operational", campaign_id: null, database_path: "C:/research.db", reports_root: "C:/reports", schema_version: 61 }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("refuses an operator body carrying any single extra field", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "operator", database_path: "C:/research.db" }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("refuses an unknown mode instead of guessing an application", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "unknown" }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("refuses a read_only body that is missing its viewer identity", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "read_only", source_id: "archive" }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("refuses a read_only body carrying a key the contract does not define", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "read_only", source_id: "archive", campaign_id: "camp", database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1, mission_results: [] }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("refuses a read_only body carrying an operator-only or path field", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "read_only", source_id: "archive", campaign_id: null, database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1, operator_token: "secret" }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("refuses a read_only body whose campaign is neither a string nor null", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ mode: "read_only", source_id: "archive", campaign_id: 7, database_path: "C:/archive.db", reports_root: "C:/reports", schema_version: 1 }), { status: 200 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("keeps a 404 a distinct absence result for the stale-backend fallback", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ detail: "Not found" }), { status: 404 }));
    await expect(getResultsSource()).resolves.toEqual({ kind: "notFound", detail: "Not found" });
  });
});

/* THE VIEWER MOUNTS ONLY THE READ-ONLY MEMBER.
 *
 * `ResultsViewerPage`'s source prop is `ReadOnlyResultsSource`, so mounting it
 * with operator mode is a TYPE error rather than only a runtime branch. The
 * `@ts-expect-error` below IS the assertion: `tsc` fails with an unused
 * directive the day operator mode becomes assignable to that prop again. */
describe("the results viewer's source prop", () => {
  it("does not accept operator mode", () => {
    const operatorSource: OperatorResultsSource = { mode: "operator" };
    // @ts-expect-error operator mode is not a read-only results source
    const viewerSource: ViewerSourceProp = operatorSource;
    expect(viewerSource).toEqual({ mode: "operator" });
  });
});
