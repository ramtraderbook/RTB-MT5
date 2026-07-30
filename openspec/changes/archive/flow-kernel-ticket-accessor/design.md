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

**Rationale**: Tickets are stable identifiers; indices are not. Snapshotting removes the mutate-while-iterating hazard structurally instead of managing it. Phase 2 reuses `Trade_CloseOwn` (`TradeManagement.mqh:108`), so ownership is re-checked at close time (fail-closed for tickets that vanished between phases — no order sent, no spurious log), retcode checking goes through `Trade_ResultIsSuccess`, and failure logging (`Signal_Log(ctx, "trade_error", "Trade_CloseOwn retcode=%u")`) is inherited, not duplicated. Log attribution reads `Trade_CloseOwn`; spec req 2 requires only that the failure is logged. Note the "not counted" framing from the per-attempt derivation no longer applies: under the recount-based derivation (below), a vanished ticket IS reflected in the returned count — it contributes to the post-pass recount dropping even though this call never itself attempted to close it.

**Termination**: exactly one pass over a fixed-size snapshot; no re-scan. A failed close costs one attempt and leaves the position open, reported via the return count — never a loop condition.

### Decision: Return count = own positions that disappeared (post-pass ownership recount)

**Choice**: `closed = own_count (pre-call snapshot size) - Ownership_CountOwn(ctx) (post-loop recount)`, clamped to `>= 0`. The close loop is unchanged (collect-then-close, continue past failures); only the quantity returned changed. It answers "am I flat?", never "how many orders did the server accept?".

**Decision revised (bounded follow-up round, post-initial-Judgment-Day).** The originally shipped derivation summed `Trade_CloseOwn` successes (`closed++` on each `true` return). Two independent adversarial review lenses confirmed the same defect: `Trade_ResultIsSuccess` treats `TRADE_RETCODE_DONE_PARTIAL` as success, so a partially-filled close incremented the old counter while the reduced position kept existing. The caller pattern this function's own doc comment prescribes — `if(Trade_CloseAllOwn(ctx) == had) open opposite;` — would then pass while exposure remained open, and the generated strategy could open an unintended hedge on a real account. The fix changes what the return is derived FROM (a post-pass ownership recount) without touching `Trade_ResultIsSuccess` itself, which stays shared with the open path and out of scope. Three race outcomes under the revised derivation, each landing on the safe side:
- Partial fill → the position survives → the recount stays higher → `closed` comes out lower than `own_count` → the caller's equality gate correctly REFUSES to reverse. This is the fix.
- An external actor (SL/TP, another process) closes an own position during the pass → the recount is lower for a reason this call did not itself cause, so `closed` can include a position this call never attempted — but that position genuinely is gone, "flat" is genuinely true, and reversing is correct.
- A new own position opens concurrently → the recount includes it, so `closed` comes out lower than it would without that open. In the common subcase (every snapshotted close fully succeeds, one concurrent open) this is `closed = own_count - 1`, which is `>= 0` for any `own_count >= 1` — the clamp does not fire here; the gate refuses purely because `closed < had`. The clamp is the active mechanism only when the concurrent-open count exceeds what this pass itself removed (e.g. `own_count == 0` with one concurrent open, giving `0 - 1 = -1` before the clamp maps it to 0). Fail-closed either way: the returned value never exceeds `own_count`.

**Follow-up round 2 (this change, `flow-kernel-followups`) — a fourth, composed case disclosed, not claimed away.** Two independent review lenses found a case the three-outcome list above does not cover: if a same-magic/same-symbol position opens between the CALLER's pre-call capture (`had = Ownership_CountOwn(ctx)`) and this function's OWN snapshot phase (so `own_count == had + 1`), and exactly one close in the pass then partially fills and survives while every other close in the pass fully succeeds, the post-pass recount is 1 and `closed = (had + 1) - 1 = had` — the documented `== had` equality gate PASSES, and the caller opens an opposite position against exposure that is still open. The precondition is a second EA instance sharing this context's magic on this symbol — the single-owner ownership model this kernel is built on assumes that never happens, but nothing at the broker enforces it. The trade is accepted anyway: the retired per-attempt derivation failed DETERMINISTICALLY on the far commoner single-partial-fill case (no concurrent opener required at all), which this derivation closes unconditionally; this composed case additionally needs an own-magic opener outside this call's control, and no derivation of a single integer return value from one `Trade_CloseAllOwn` call can distinguish "these positions existed all along" from "one appeared mid-call" without a separate, independently time-stamped signal this function does not have. Mirrored verbatim (in kernel-comment form) into `TradeManagement.mqh`'s own doc comment on `Trade_CloseAllOwn`.

**Superseded residual note (no longer accurate, retained for audit history only — no "design text below" exists in this document; the per-attempt derivation it referred to was removed entirely, not relocated)**: earlier drafts of this document recorded `TRADE_RETCODE_DONE_PARTIAL`-counts-as-success as an "inherited, not widened" residual under the per-attempt derivation. That framing is retired along with the derivation it described — the revised derivation does not inherit the gap at all, because a surviving position is still visible to `Ownership_CountOwn()` regardless of what retcode its close attempt reported.

### Decision: Version bump placement

`StrategyContext.mqh:51` `#define RTB_KERNEL_VERSION "1.3.0"` → `"1.4.0"`, plus a `// 1.4.0 --` changelog comment following the 1.1.0-1.3.0 pattern (lines 16-50), stating this is a kernel behaviour-surface addition, not a wire-format change. `test_flow_kernel_layout.py:75` pin → `"1.4.0"`. `diagnostics.py` untouched: its changelog records wire-format bumps only.

### Decision: Discard the stranded DRAFTED row via `finalize_failed()` — nothing automated

The one `DRAFTED` row (`rtb-sma-cross-h1-001`) is closed with a one-time operator invocation of the existing `StrategyDesignRepository.finalize_failed(design_id, failure_stage="kernel_version_bump_discard", ...)` (`storage/strategy_designs.py:178-208`), then a fresh design is registered. Rationale: the status CHECK admits only `DRAFTED|GENERATED|GENERATION_FAILED` (`schema.py:1576`) — no delete path, no `DISCARDED` status. Leaving it `DRAFTED` would keep `write_project_file` accepting writes (authoring requires DRAFTED, `authoring.py:525`); `GENERATION_FAILED` is terminal and write-once. `failure_stage` is unconstrained TEXT bound only to status. No migration script for one row; a script would outlive its single use.

## Data Flow

    Generated EA ──→ Trade_CloseAllOwn(ctx)
                        │ phase 1: PositionsTotal/PositionGetTicket ──→ Ownership_IsOwn filter ──→ tickets[] (own_count)
                        │ phase 2: per ticket ──→ Trade_CloseOwn ──→ CTrade.PositionClose ──→ retcode
                        └──→ int closed = own_count - Ownership_CountOwn(ctx), clamped >= 0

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
// phase 1: snapshot own tickets (Ownership_CountOwn walk pattern) -> own_count
// phase 2: for each ticket: Trade_CloseOwn(ctx, ticket) (return value not summed)
// return: own_count - Ownership_CountOwn(ctx), clamped >= 0
```

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit (Python mirror) | Snapshot-then-close ordering, continue-on-failure, recount-derived closed count including the negative-subtraction clamp, no-op (0 own → 0 CTrade calls), foreign positions untouched, vanished-ticket skip | `test_flow_kernel_close_all.py` follows `test_flow_kernel_arithmetic.py`'s established pattern: hand-transcribed pure-Python mirror over a fake position book + fake per-ticket close outcomes, plus source-substring pins on `TradeManagement.mqh` to catch drift. Stated plainly: this tests a model of the traversal logic, never the compiled kernel — MQL5 is never compiled/executed in CI. The mirror models NO log channel at all: it makes no claim about `Signal_Log` calls (the no-op scenario's "no diagnostic line" behaviour is a kernel-source claim, not something this suite asserts). |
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
