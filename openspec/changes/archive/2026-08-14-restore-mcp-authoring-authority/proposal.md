# Proposal: Restore MCP Authoring Authority

## Intent

Correct dual-authoring drift. Any terminal/TUI LLM SHALL be the sole reasoning and authoring authority through MCP. API and React remain provider-free monitoring/control surfaces.

## Scope

### In Scope
- Preserve append-only request storage, validation, checkpoints, evidence, and instruction hashing.
- Add research-only MCP tools to submit, get, list, and advance requests, including immutable request-to-design attribution.
- Define `AUTOMATIC` as the terminal agent continuing the MCP sequence and `STAGED` as stopping at persisted checkpoints.
- Remove `ResearchPipelineComposition`, `--research-composition`, application-side interpretation, API mutation routes, and browser authoring actions.
- Keep read-only API projections and frontend monitoring; preserve legacy design registration and the structural no-trade boundary.

### Out of Scope
- Application-side LLM adapters, credentials, provider selection, or model requirements.
- Live trading, order mutation, terminal-permission changes, schema rewrites, or altered approval gates.

## Capabilities

### New Capabilities

None.

### Modified Capabilities
- `natural-language-research-request`: Make MCP-supplied typed artifacts authoritative while retaining validation and evidence.
- `rtb-mcp`, `mcp-stdio-entrypoint`: Register the request lifecycle only for research mode and keep audit mode structurally absent.
- `rtb-flow-authoring`: Bind an optional validated request to its design without breaking legacy registration.
- `autonomous-research-loop`, `authoring-guidance`: Assign automatic/staged sequencing to the terminal agent.
- `web-api`, `frontend-api-client`, `frontend-shell`: Remove mutations while retaining request projections and monitoring.

## Approach

Move request mutations from FastAPI to MCP, reusing existing repositories and deterministic services. The terminal LLM supplies typed request/design data; RTB-MT5 validates and persists it before unchanged authoring, verification, minting, and campaign gates.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/{mcp,requests,flow}/` | Modified | MCP lifecycle tools and attribution |
| `backend/src/rtb/api/` | Removed/Modified | Provider composition and mutations removed; projections retained |
| `frontend/src/` | Modified | Monitoring replaces browser authoring |
| `docs/`, tests, OpenSpec | Modified | Product boundary and regressions |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Existing browser workflow breaks | High | Replace actions with truthful projections and guidance |
| MCP attribution bypasses campaign binding | Medium | Reuse server-side campaign checks and fail closed |
| Legacy callers regress | Medium | Keep request attribution optional and test old registration |

## Rollback Plan

Revert adapters. No destructive migration is planned; request rows remain readable and append-only.

## Dependencies

- MCP SDK, request repository, and deterministic validators only.

## Success Criteria

- [ ] API startup requires no LLM composition, provider, model, or key.
- [ ] Research MCP supports submit/get/list/advance with idempotency, campaign binding, and request-to-design lineage.
- [ ] API/frontend cannot interpret prompts or advance request state, but can monitor it.
- [ ] Legacy design registration, approval fidelity, and structural no-trade tests remain green.
