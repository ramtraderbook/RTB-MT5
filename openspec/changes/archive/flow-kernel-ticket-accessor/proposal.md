# Proposal: Kernel bulk close — `Trade_CloseAllOwn`

## Intent

Generated strategies can open positions but never close one. `Trade_CloseOwn(ctx, ticket)` requires a ticket; no kernel function returns one, and all eight position-access natives are in `staticcheck._POSITION_BYPASS_NAMES`. Reproduced on a real EURUSD H1 run (2026-04-01..2026-06-30): 1536 evaluated bars -> 1 short, 1535 `none` — the strategy latches at `max_positions` forever. No reversal/exit strategy can clear the 2-distinct-bar mint evidence floor until this closes.

## Decision (made by user)

Add `int Trade_CloseAllOwn(const SStrategyContext &ctx)` to `backend/mql5/kernel/TradeManagement.mqh`: iterates own positions inside the kernel, closes each, returns the count closed.

**Rejected**: `Ownership_GetOwnTicket(ctx, index)` — an index accessor hands every LLM-authored strategy the mutate-while-iterating-by-index bug. Kernel-internal iteration is audited once (`PositionOwnership.mqh`: "own position has exactly ONE definition").

## Scope

**In**: the wrapper; `RTB_KERNEL_VERSION` `1.3.0` -> `1.4.0` + changelog; text-only updates; tests.
**Out**: exit verifiability (below); staticcheck logic; per-ticket accessor; Python `Capability`/`permissions/` untouched — safety invariant holds (change lives in `backend/mql5/`, not `backend/src/rtb/`).

## Capabilities

### New Capabilities
- `flow-kernel-trade-surface`: the kernel's sanctioned trade entry points and versioning. No promoted spec pins the wrapper list today (verified).

### Modified Capabilities
- None.

## Approach (verified facts)

- **Zero staticcheck logic**: allowlist inversion — denylist-only over bypass shapes, kernel `.mqh` never scanned. A new kernel call yields zero findings.
- **Version pins**: exactly TWO current-version literals — `StrategyContext.mqh:51`, `test_flow_kernel_layout.py:75`. `diagnostics.py`'s changelog covers wire-format bumps only; wire format unchanged, no edit. (Corrects exploration's "three places".)
- **Text-only enumerations**: `staticcheck.py` docstring "four trade-management entry points" becomes five; message strings at 2422, 2447, 2467, 2869, 2887 — all `message=` f-strings, no logic.

## Affected Areas

| Area | Impact |
|---|---|
| `backend/mql5/kernel/TradeManagement.mqh` | +1 wrapper (~20 lines) |
| `backend/mql5/kernel/StrategyContext.mqh` | version define + changelog |
| `backend/tests/test_flow_kernel_layout.py:75` | version pin |
| `backend/src/rtb/flow/staticcheck.py` | docstring + 5 messages (text) |

## Migration window

`_copy_or_verify_kernel()` raises `KernelIntegrityError` on kernel-hash mismatch, so the single `DRAFTED` row (`rtb-sma-cross-h1-001`) cannot progress after the bump. Handling: accept; re-register a fresh design — the error message's own remedy. No migration code. Cost grows with each future registration; cheapest now.

## Explicit NON-GOAL

Exits stay UNVERIFIABLE. `SignalDecision` remains `none|long|short`; `AcceptanceExample` gains no exit expectation. A bar where the EA closes emits `signal=none` — a non-event to the semantic layer. Closing that is a separate future change. Do not fold it in.

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Partial bulk close mid-loop | Med | Return count closed; per-failure `Signal_Log`; spec pins semantics |
| Stale-workspace confusion post-bump | Low | Error message prescribes re-registration |

## Rollback Plan

Revert one commit — kernel, pins, and text travel together; no DB migration, no wire-format change.

## Success Criteria

- [ ] Generated `.mq5` calling `Trade_CloseAllOwn(ctx)` passes static checks; zero staticcheck logic changed.
- [ ] `pytest` green; pin test asserts `1.4.0`.
- [ ] Reversal strategy on the same window yields multiple signal bars (not 1/1536).
- [ ] Forbidden-symbol scan passes; `Capability` enum diff empty.
