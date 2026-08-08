# Design: Close Priority Backlog 1–6

## Technical Approach

Harden the existing single orchestrator path rather than add a second executor. Complete the partial branch work: atomic `CandidateStageBinding`, OOS reuse, closed-campaign preflights, sensitivity point persistence/resume, and a live-database-copy schema hasher. Then make tick-source declaration mandatory, repair rowid guards in a superseding migration, pass prior drawdown peak context, offload MCP dispatch, and remove only measured actionable warnings.

## Architecture Decisions

| Decision | Alternatives | Rationale |
|---|---|---|
| Keep provenance in `candidate_backtests`; add canonical input/window columns and stages `out-of-sample` / `sensitivity:{index}` | New sensitivity evidence table | The existing write-once `(candidate_id, stage)` identity already models this fact and supports atomic ingestion. |
| Include sensitivity execution context in `run_hash`; reload persisted metrics before gating | Trust serialized point metrics | Identical metrics from different parameters are not identical executions; the gate must derive its verdict from canonical storage. |
| Require `tick_pin_terminal_dir: Path` at the public driver boundary | Optional pin or ambient terminal lookup | Explicit caller authority fails before launch and keeps dataset choice reviewable; the composition root already owns the terminal directory. |
| Hash superseding DDL by backing up the live database to memory and applying DDL there | Replay-and-merge `sqlite_master` rows | A copy preserves blessed deviations and captures SQLite's exact ALTER/DROP/recreate result without mutating live state. |
| Offload only the MCP SDK handler with `asyncio.to_thread`; retain synchronous `dispatch()` and serialize per-server connection access | Make every handler async | Existing direct-call contracts and envelopes remain unchanged while the SDK event loop stays responsive. |
| Add optional `prior_peak_balance` beside `opening_balance` | Synthesize a deal | Context affects drawdown only; deal hashes, counts, and profit analytics remain unchanged. |

## Data Flow

```text
driver preflights → tester → parse report → ingest transaction
                                      ├→ backtests/deals/opening
                                      └→ candidate_backtests(context)
resume → stage evidence → reload canonical metrics → gate → state transition
```

```text
MCP SDK call → async per-server serialization → worker thread → sync dispatch
event loop  → list/other request continues
```

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/orchestrator/{driver.py,__main__.py}` | Modify | Mandatory source declaration, preflights, OOS/sensitivity reuse. |
| `backend/src/rtb/{sensitivity,storage,campaign}` | Modify | Point callbacks/models, atomic contextual binding, gate revalidation, migrations 027–029 and derived guard audit. |
| `backend/src/rtb/{analytics/deals.py,audit/runner.py}` | Modify | Carry opening level plus pre-window peak. |
| `backend/src/rtb/mcp/server.py` | Modify | Thread-offloaded SDK dispatch with connection serialization. |
| `backend/tests/test_{orchestrator_driver,sensitivity_gate,storage_ingest,storage_schema_migration_019,storage_rowid_audit,analytics_deals,audit_runner,mcp_server}.py` | Modify/Create | Regression, migration, crash/retry, and concurrency proofs. |
| `frontend/src/**/*.test.{ts,tsx}`, `docs/ROADMAP.md`, affected module docs/OpenSpec | Modify | Fix measured `act` ownership and align contracts/status; no blanket warning suppression. |

## Interfaces / Contracts

- `CandidateStageBinding` carries candidate, stage, time, and optional canonical `inputs_json` plus evaluation bounds; conflicting backtest or context raises `CandidateBacktestConflictError`.
- `GridPointResult.backtest_id` is required for gated production evidence; runner load/persist callbacks reuse completed points and execute only missing ones.
- `compute_deal_analytics(..., opening_balance=None, prior_peak_balance=None)` validates finite context and seeds only the running drawdown peak.
- MCP wire results and direct `dispatch()` exception behavior remain byte-compatible.

## Testing Strategy

| Layer | Coverage |
|---|---|
| Unit | Context conflicts, metric tampering, partial-grid reuse, drawdown isolation, missing source, async outcome parity. |
| Integration | Crash after ingest then resume; closed campaign at every process state; v26→latest and fresh migration replay; planted rowids; MCP responsiveness. |
| Full | Backend pytest/ruff, frontend Vitest/build, explicit attestation and rowid audits; real-terminal suites remain gated. |

## Threat Matrix

| Boundary | Applicability | Safe / failure behavior | Planned RED test |
|---|---|---|---|
| Documentation-like paths | N/A: no executable classification | No classifier changes | None |
| Git repository selection | N/A: no VCS automation | No Git invocation | None |
| Commit state | N/A: no VCS automation | No index mutation | None |
| Push state | N/A: no VCS automation | No remote operation | None |
| PR commands | N/A: no PR automation | No command composition | None |
| MT5 process dispatch | Applicable | Closed campaign, missing source, invalid window: zero launch and no candidate mutation | One prelaunch test per reachable state/refusal |
| Crash/retry boundary | Applicable | Committed evidence is reused; conflicting/partial evidence fails closed | OOS crash-resume and missing-only sensitivity rerun |
| MCP async boundary | Applicable | Event loop progresses; same envelopes/exceptions; terminal access serialized | Blocking-handler concurrency ticker plus parity cases |

## Migration / Rollout

Migration 027 adds sensitivity context with completeness guards. Migration 028 drops/recreates every derived vulnerable rowid trigger with `NEW.<pk> > 0`. Migration 029 derives every INTEGER PRIMARY KEY and UNIQUE identity for guarded tables, creates any missing arm, and refuses identities that cannot be represented safely before schema or ledger mutation. Back up before rollout; test fresh replay, v26 upgrade, blessed lineage, tamper detection, and rollback restoration. No feature flag.

## Open Questions

None.
