# Archive Report: Restore MCP Authoring Authority

## Closure

- Date: 2026-08-14 (America/Los_Angeles)
- Artifact store: hybrid (OpenSpec + Engram)
- Implementation revision: `94d4d17380584e7045bd21c5c8ab4b40977af949`
- Tasks: 10/10 complete; no unchecked implementation tasks
- Verification: PASS; 0 blockers, 0 critical findings; 12/12 requirements and 36/36 scenarios
- Regression evidence: backend 5720 passed with 9 gated tests deselected; focused MCP/no-trade 461 passed with 1 gated test deselected; frontend 384 passed; Playwright 2 passed
- Static/build evidence: lock check, Ruff, Pyright, frontend lint/build, dependency audit, and diff check passed
- Review: Judgment Day `jd-restore-mcp-authority-prearchive` allowed the pre-archive implementation target after one bounded correction round. Confirmed finding `JD-P1` was fixed; no corroborated severe finding remained.

## Final Behavior

- Any compatible terminal/TUI LLM is the sole natural-language reasoning and authoring authority through research MCP.
- Research MCP exposes the validated request submit/get/list/advance lifecycle under the existing research authoring capability.
- FastAPI and React expose read-only research-request projections and require no provider, model, key, or application-side LLM composition.
- `AUTOMATIC` and `STAGED` describe continuation by the external agent, never hidden server-side LLM sequencing.
- Request-to-design attribution is optional for legacy callers and atomic, campaign-bound, and immutable when supplied.
- The structural no-trade boundary, schema version 36, and existing approval gates are unchanged.

## Specification Sync

| Domain | Action | Requirement delta |
|---|---|---:|
| `authoring-guidance` | Updated | 0 added, 1 modified, 0 removed |
| `autonomous-research-loop` | Updated | 0 added, 2 modified, 0 removed |
| `frontend-api-client` | Updated | 1 added, 0 modified, 0 removed |
| `frontend-shell` | Updated | 0 added, 1 modified, 0 removed |
| `mcp-stdio-entrypoint` | Updated | 0 added, 1 modified, 0 removed |
| `natural-language-research-request` | Updated | 0 added, 2 modified, 0 removed |
| `rtb-flow-authoring` | Updated | 1 added, 0 modified, 0 removed |
| `rtb-mcp` | Updated | 1 added, 0 modified, 0 removed |
| `web-api` | Updated | 1 added, 0 modified, 1 removed |

The removed `Research Request API Is Resumable` requirement carried both a reason and migration note in the delta. Unrelated requirements in all nine main specifications were preserved.

## Traceability

- Proposal: Engram observation #4281
- Consolidated nine-domain delta spec: Engram observation #4282
- Design: Engram observation #4283
- Tasks: Engram observation #4284
- Verification report: Engram observation #4295
- Judgment Day transaction record: Engram observation #4291
- Frozen Judgment Day ledger: Engram observation #4292
- Approved Judgment Day receipt/final gate outcome: Engram observation #4294

The structured archive status supplied `reviewGate.result: allow` for transaction `jd-restore-mcp-authority-prearchive` and target `94d4d173`. No separate Engram observation under the exact `review/gate-context` topic was discoverable; the supplied structured gate and approved receipt are the final gate evidence used here.

## Mechanical Archive Evidence

The active change directory was recursively snapshotted before the move. Native `diff -r` between that snapshot and `openspec/changes/archive/2026-08-14-restore-mcp-authoring-authority/` returned exit code 0 with empty output. This report was added only after that byte-identity readback and is therefore intentionally excluded from it.

## Delivery Boundary

The pre-archive Judgment Day receipt covers implementation target `94d4d173`, not this post-archive documentation/specification tree. Parent delivery must treat the archive mutations as a new target under ordinary repository delivery policy and must not claim the pre-archive receipt covers it.

## Rollback Boundary

Rollback is limited to the nine synchronized `openspec/specs/*/spec.md` files and moving this archived directory back to `openspec/changes/restore-mcp-authoring-authority/`. No runtime code, SQLite schema/data, provider configuration, live terminal, or MT5 state was changed by archival.
