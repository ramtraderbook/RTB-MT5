import { apiFetch, type ApiResult } from "./client";
import { isResearchBindingResponse } from "./guards";
import type { ResearchBindingResponse } from "./types";

/** Which campaign the NEXT research MCP server start will bind to.
 *
 * The only backend route this shell did not consume. It answers a
 * question that has misled real work: an MCP stdio server is spawned by
 * its CLIENT, which fixes the argument vector when the agent session
 * opens and never re-reads it -- so creating a campaign does not move a
 * session that is already running, and the only way to see what the NEXT
 * one will use was to read a JSON file by hand. */
export function getResearchBinding(): Promise<ApiResult<ResearchBindingResponse>> {
  return apiFetch<ResearchBindingResponse>("/research/binding", undefined, isResearchBindingResponse);
}
