# Design: Kernel bulk close — `Trade_CloseAllOwn`

Change `flow-kernel-ticket-accessor`. Implements the DECIDED contract (obs #3487) against spec `flow-kernel-trade-surface`. All line numbers verified against `main@61c68253`.

## Technical Approach

Add one kernel wrapper to `backend/mql5/kernel/TradeManagement.mqh` that snapshots own tickets first, then closes by ticket through the existing audited `Trade_CloseOwn`. Bump `RTB_KERNEL_VERSION` to `1.4.0` in its two pinned places, update five text-only staticcheck strings, and mirror-test the new traversal logic in Python. Zero staticcheck logic changes (allowlist inversion). Estimated diff well under the 400-line review budget; single PR.

## Architecture Decisions

### Decision: Traversal — collect-then-close by ticket

**Choice**: Two phases. Phase 1 snapshots own tickets into a local array using exactly the read-only walk `Ownership_CountOwn()` already uses (`PositionOwnership.mqh:41-54`: `PositionsTotal()` + `PositionGetTicket(i)`, skip `ticket == 0`, filter with `Ownership_IsOwn`). Phase 2 iterates that fixed array and calls `Trade_CloseOwn(ctx, ticket)` per entry.

| Alternative | Why rejected |
|---|---|
| Reverse index iteration (`i = PositionsTotal()-1; i >= 0; i--`) | Correct for self-caused removals, but keeps index/mutation coupling alive inside the kernel and needs a subtle ordering argument — the exact class of reasoning this change exists to eliminate. It would also duplicate close/retcode/logging logic or call `Trade_CloseOwn` anyway. |
| Re-scan-until-stable loop with iteration cap | Termination interacts with continue-on-failure: a persistently failing close forces a cap plus progress tracking. Retry policy is strategy-level, not kernel-level; an unbounded retry against a rejecting server would stall `OnTick`. |

**Rationale**: Tickets are stable identifiers; indices are not. Snapshotting removes the mutate-while-iterating hazard structurally instead of managing it. Phase 2 reuses `Trade_CloseOwn` (`TradeManagement.mqh:108`), so ownership is re-checked at close time (fail-closed for tickets that vanished between phases — no order sent, not counted, no spurious log), retcode checking goes through `Trade_ResultIsSuccess`, and failure logging (`Signal_Log(ctx, "trade_error", "Trade_CloseOwn retcode=%u")`) is inherited, not duplicated. Log attribution reads `Trade_CloseOwn`; spec req 2 requires only that the failure is logged.

**Termination**: exactly one pass over a fixed-size snapshot; no re-scan. A failed close costs one attempt and leaves the position open, reported via the return count — never a loop condition.

### Decision: Return count = closes confirmed in THIS call

**Choice**: `closed` increments only when `Trade_CloseOwn` returns `true` (server retcode DONE/DONE_PARTIAL/PLACED), counted at the moment each retcode is read. Excludes foreign positions, snapshot tickets that vanished pre-attempt, and failed closes. It is neither "attempts" nor "own positions remaining" — the caller compares it against a pre-call `Ownership_CountOwn()` (the composable gate obs #3487 pins).

**Known inherited residual**: `TRADE_RETCODE_DONE_PARTIAL` counts as success while a reduced position survives — pre-existing `Trade_ResultIsSuccess` semantics shared with every wrapper; not widened here.

### Decision: Version bump placement

`StrategyContext.mqh:51` `#define RTB_KERNEL_VERSION "1.3.0"` → `"1.4.0"`, plus a `// 1.4.0 --` changelog comment following the 1.1.0-1.3.0 pattern (lines 16-50), stating this is a kernel behaviour-surface addition, not a wire-format change. `test_flow_kernel_layout.py:75` pin → `"1.4.0"`. `diagnostics.py` untouched: its changelog records wire-format bumps only.

### Decision: Discard the stranded DRAFTED row via `finalize_failed()` — nothing automated

The one `DRAFTED` row (`rtb-sma-cross-h1-001`) is closed with a one-time operator invocation of the existing `StrategyDesignRepository.finalize_failed(design_id, failure_stage="kernel_version_bump_discard", ...)` (`storage/strategy_designs.py:178-208`), then a fresh design is registered. Rationale: the status CHECK admits only `DRAFTED|GENERATED|GENERATION_FAILED` (`schema.py:1576`) — no delete path, no `DISCARDED` status. Leaving it `DRAFTED` would keep `write_project_file` accepting writes (authoring requires DRAFTED, `authoring.py:525`); `GENERATION_FAILED` is terminal and write-once. `failure_stage` is unconstrained TEXT bound only to status. No migration script for one row; a script would outlive its single use.

## Data Flow

    Generated EA ──→ Trade_CloseAllOwn(ctx)
                        │ phase 1: PositionsTotal/PositionGetTicket ──→ Ownership_IsOwn filter ──→ tickets[]
                        │ phase 2: per ticket ──→ Trade_CloseOwn ──→ CTrade.PositionClose ──→ retcode
                        └──→ int closed (confirmed only)

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/mql5/kernel/TradeManagement.mqh` | Modify | +`Trade_CloseAllOwn` (~25 lines incl. header comment) |
| `backend/mql5/kernel/StrategyContext.mqh` | Modify | Version define + 1.4.0 changelog comment |
| `backend/tests/test_flow_kernel_layout.py` | Modify | Line 75 pin → `1.4.0` |
| `backend/src/rtb/flow/staticcheck.py` | Modify | Text only: docstring 24-34 ("four" → five entry points, add name); `message=` strings at 2420-2423, 2446-2447, 2466-2467, 2868-2869, 2886-2887 gain `Trade_CloseAllOwn` as the sanctioned close route. No regex/pattern change. |
| `backend/tests/test_flow_kernel_close_all.py` | Create | Mirror + source-pin suite (below) |

## Interfaces / Contracts

```mql5
int Trade_CloseAllOwn(const SStrategyContext &ctx)
// phase 1: snapshot own tickets (Ownership_CountOwn walk pattern)
// phase 2: for each ticket: if(Trade_CloseOwn(ctx, ticket)) closed++;
```

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit (Python mirror) | Snapshot-then-close ordering, continue-on-failure, exact count, no-op (0 own → 0 CTrade calls, 0 logs), foreign positions untouched, vanished-ticket skip | `test_flow_kernel_close_all.py` follows `test_flow_kernel_arithmetic.py`'s established pattern: hand-transcribed pure-Python mirror over a fake position book + fake close outcomes, plus source-substring pins on `TradeManagement.mqh` to catch drift. Stated plainly: this tests a model of the traversal logic, never the compiled kernel — MQL5 is never compiled/executed in CI. |
| Unit (existing) | Version pin, layout, forbidden-symbol scan, `Capability` diff empty | Existing suites; only the `:75` literal changes |
| Static | Generated `.mq5` calling `Trade_CloseAllOwn(ctx)` yields zero findings | Staticcheck fixture test (spec req 5) |
| E2E | Real close behaviour, reversal run clearing the 2-bar mint floor | Gated real-terminal run only; no CI claim |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary.

## Migration / Rollout

No DB migration, no wire-format change. Post-merge operator steps: (1) `finalize_failed` the stranded row as above; (2) register a fresh design (the `KernelIntegrityError` message at `generation.py:251-260` prescribes exactly this). Rollback: revert one commit.

**Non-goal (explicit)**: exit verifiability. `SignalDecision` stays `none|long|short`; a close bar still evaluates `signal=none`. **Safety invariant untouched**: no `Capability` member, no `permissions/` change; kernel edit lives in `backend/mql5/`.

## Open Questions

None.
