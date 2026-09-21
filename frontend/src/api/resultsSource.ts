import { apiFetch, type ApiResult } from "./client";

export interface ResultsSource {
  mode: "read_only";
  source_id: string;
  campaign_id: string | null;
  database_path: string;
  reports_root: string;
  schema_version: number;
}

function isResultsSource(value: unknown): value is ResultsSource {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
  const item = value as Record<string, unknown>;
  return item.mode === "read_only" && typeof item.source_id === "string" &&
    (item.campaign_id === null || typeof item.campaign_id === "string") && typeof item.database_path === "string" &&
    typeof item.reports_root === "string" && Number.isInteger(item.schema_version);
}

/** A normal API returns 404; that absence preserves its established shell. */
export function getResultsSource(): Promise<ApiResult<ResultsSource>> {
  return apiFetch("/results-source", undefined, isResultsSource);
}
