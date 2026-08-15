# Design: Restore MCP Authoring Authority

## Technical Approach

Keep `rtb.requests` as the single deterministic domain: it validates terminal-supplied `StrategyRequest`/`StrategyDesign` artifacts, hashes the exact instruction, and owns append-only checkpoints/idempotency. Add thin MCP adapters under the existing `AUTHOR_STRATEGY` capability; remove application interpretation and HTTP/browser mutations. Existing authoring, verification, minting, campaign gates, and no-trade structure remain unchanged.

## Architecture Decisions

| Decision | Alternatives | Rationale |
|---|---|---|
| External TUI agent owns reasoning and sequencing | Backend LLM loop; dual authoring | Any MCP-capable LLM works without keys or provider drift. `AUTOMATIC` means the agent immediately follows returned next actions; `STAGED` means it stops after each committed checkpoint. The server never chains calls. |
| Reuse `rtb.requests` through `rtb.mcp.requests` | Rules duplicated in handlers | MCP parses wire inputs; domain services validate campaign/artifact equality, transitions, and idempotency. |
| Register request tools inside `AUTHOR_STRATEGY` expansion | Add/change `Capability` | Preserves `Capability` and `MODE_CAPABILITIES`; research receives submit/get/list/advance, while audit structurally cannot construct them. Missing request context fails server construction. |
| Optional `request_id` on design registration | Separate best-effort bind | Legacy calls remain valid. Attributed calls prevalidate request eligibility, exact bound campaign, and immutable design equality, then use outer `transaction()` for design draft plus CAS attribution. `BEGIN IMMEDIATE` makes incompatible races single-winner. |
| HTTP and React are projection-only | Keep disabled POST routes | Route absence is clearer and safer than runtime provider configuration. |

## Data Flow

```text
TUI LLM -> submit_research_request -> request validators -> SQLite checkpoint
        <- persisted state + next MCP action
        -> advance_research_request -> exact design revalidation -> checkpoint
        -> register_strategy_design(request_id?) -> transaction[draft + attribution]
        -> existing write/verify/mint tools -> unchanged research pipeline

React -> GET campaign requests / GET request -> persisted projection only
```

Every MCP write requires the launcher-bound campaign row identity. Get/advance for another campaign returns a non-disclosing typed refusal; list is SQL-scoped to that campaign. Replays return the committed result; the same key with different canonical intent fails without mutation.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/mcp/requests.py` | Create | Request context, four MCP tool definitions, wire/error mapping, next-action guidance. |
| `backend/src/rtb/mcp/{server.py,__main__.py,authoring.py}` | Modify | Capability-derived registration/context and optional attributed design registration. |
| `backend/src/rtb/requests/{models.py,service.py,repository.py,__init__.py}` | Modify | Remove interpreter protocol/automatic chaining; add typed submission, scoped reads/listing, exact-design advance, and transaction-safe CAS attribution. |
| `backend/src/rtb/flow/authoring.py` | Modify | Validate optional request and atomically commit draft plus immutable link. |
| `backend/src/rtb/api/{deps.py,__main__.py,routes/requests.py}` | Modify | Delete composition/flags and POSTs; retain detail and add campaign-scoped list GET. |
| `backend/src/rtb/orchestrator/autonomous.py` | Modify | Remove instruction/interpreter wrapper; preserve typed design pipeline. |
| `frontend/src/api/researchRequests.ts`, `frontend/src/pages/ResearchRequestsPage.tsx` | Modify | Remove mutation clients/forms; validate and render monitoring projections with TUI/MCP guidance. |
| `scripts/dev.py`, `README.md`, `CLAUDE.md`, `docs/{ARCHITECTURE.md,GUIA_DE_USO.md,ROADMAP.md}` | Modify | Provider-free startup and authoritative operator flow. |
| `backend/tests/test_{research_requests,mcp_requests,mcp_server,mcp_launcher,flow_authoring,api_research_requests,production_path_integration}.py`, `frontend/src/**/*ResearchRequest*.test.ts*` | Create/Modify | Contract and regression coverage. |

## Interfaces / Contracts

MCP tools are `submit_research_request`, `get_research_request`, `list_research_requests`, and `advance_research_request`. Submit carries campaign identity, exact instruction, typed request, assumptions/ambiguities, mode, optional provenance, idempotency key, and a validated design unless at least one material ambiguity remains unresolved. Advance carries request, campaign, immutable design, and key. `register_strategy_design` adds optional `request_id`; omission preserves its current response and behavior. HTTP exposes only `GET /campaigns/{campaign_id}/research-requests` and `GET /research-requests/{request_id}`.

## Testing Strategy

| Layer | Approach |
|---|---|
| Unit | RED tests for typed validation, exact hashes/design equality, modes without server continuation, replay/key conflict, scoped list/get, and CAS attribution rollback/race. |
| Integration | Exact research toolset and audit structural absence; launcher context; HTTP POST route absence/provider-free startup; legacy registration; full dispatch coverage and no-trade scan. |
| Frontend/E2E | Projection parsing fails closed, no mutation exports or controls, monitoring refresh/lineage/ambiguities, and terminal-agent guidance. |

## Threat Matrix

| Boundary | Applicability |
|---|---|
| Documentation-like paths | N/A: no executable classification changes. |
| Git repository selection | N/A: no VCS commands. |
| Commit state | N/A: no VCS automation. |
| Push state | N/A: no push logic. |
| PR commands | N/A: no PR process integration. |

The applicable MCP stdio boundary fails closed on unknown tools, malformed payloads, missing context, audit mode, campaign mismatch, and concurrent conflicting intent; the integration tests above are the planned RED boundary tests.

## Migration / Rollout

No schema migration or downgrade. Schema-36 rows remain readable and append-only. Rollout removes provider flags and browser mutations in one release; rollback reverts adapters/UI while retaining all rows. Work units: (1) domain atomicity, (2) MCP tools/composition, (3) API/orchestrator removal, (4) frontend/docs, (5) full regression and structural gates.

## Open Questions

None.
