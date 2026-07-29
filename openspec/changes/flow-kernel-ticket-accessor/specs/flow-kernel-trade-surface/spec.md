# Flow Kernel Trade Surface Specification

## Purpose

Defines the audited kernel's sanctioned trade entry points
(`backend/mql5/kernel/TradeManagement.mqh`) and their versioning
contract. This is a new capability: no promoted spec currently pins the
wrapper list. This delta adds `Trade_CloseAllOwn`, the kernel's first
bulk-close entry point, closing the gap where generated strategies could
open positions but never close them.

## Requirements

### Requirement: Bulk Close Targets Only Own Positions

`Trade_CloseAllOwn(ctx)` MUST close only positions for which
`Ownership_IsOwn(ctx, ticket)` is true (`POSITION_MAGIC == ctx.magic`
AND `POSITION_SYMBOL == ctx.symbol`), and MUST NOT close any position
failing that check.

#### Scenario: Foreign position survives a bulk close

- GIVEN two own positions and one foreign-magic position are open
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN both own positions are closed and the foreign position remains open
- AND the return value is 2

### Requirement: Continue-on-Failure With an Exact Closed Count

`Trade_CloseAllOwn(ctx)` MUST attempt every own position even when an
earlier close fails, and MUST return the exact count of positions
confirmed closed via `Trade_ResultIsSuccess`, never the count attempted.

#### Scenario: All own positions close successfully

- GIVEN 3 own positions and no server-side failures
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN all 3 close and the return value equals 3
- AND it equals `Ownership_CountOwn(ctx)` captured before the call

#### Scenario: One close fails mid-loop

- GIVEN 3 own positions, one of which returns a non-success retcode
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN the remaining positions are still attempted and closed
- AND the return value is 2, not 3 and not 0
- AND the failure is logged via `Signal_Log`

### Requirement: No Own Positions Is a Clean No-Op

`Trade_CloseAllOwn(ctx)` MUST return 0 and perform no `CTrade` calls and
no `Signal_Log` writes when no own position exists.

#### Scenario: Empty position set

- GIVEN `Ownership_CountOwn(ctx)` is 0
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN the return value is 0
- AND no order is sent and no diagnostic line is emitted

### Requirement: Kernel Version Pinned in Exactly Two Places

The kernel version MUST move from `"1.3.0"` to `"1.4.0"` in
`StrategyContext.mqh:51`'s `RTB_KERNEL_VERSION` define (with an added
changelog entry) and in `test_flow_kernel_layout.py:75`'s assertion, and
MUST NOT be touched anywhere else — `diagnostics.py`'s changelog records
wire-format bumps only, and this change alters no wire format.

#### Scenario: Version pins agree

- GIVEN the kernel change has landed
- WHEN `StrategyContext.mqh` and `test_flow_kernel_layout.py` are read
- THEN both report `"1.4.0"` and no other version literal changed

### Requirement: Zero Static-Check Logic Change for the New Wrapper

Generated `.mq5` text calling `Trade_CloseAllOwn(ctx)` MUST produce zero
`TRADE_BYPASS`/`POSITION_BYPASS` findings, through the existing
allowlist-inversion mechanism alone (`staticcheck.py` never scans kernel
`.mqh` files and holds no positive allowlist regex). Only docstring and
`message=` text enumerating sanctioned entry points may change; detection
patterns MUST NOT change.

#### Scenario: Generated code calling the new wrapper passes cleanly

- GIVEN a generated `.mq5` file that calls `Trade_CloseAllOwn(ctx)` and
  no other position/trade native
- WHEN `run_static_checks()` runs
- THEN it reports zero `TRADE_BYPASS` and zero `POSITION_BYPASS` findings

### Requirement: Kernel Integrity Enforcement Survives the Bump

An already-scaffolded workspace whose copied kernel file hash predates
the version bump MUST cause `_copy_or_verify_kernel()` to raise
`KernelIntegrityError` on next verification, rather than silently
re-copying over the mismatched file.

#### Scenario: Stale scaffolded workspace re-verifies after the bump

- GIVEN a workspace scaffolded against kernel `1.3.0`
- WHEN generation re-verifies its kernel copy against the `1.4.0` source
- THEN `KernelIntegrityError` is raised and no file is silently overwritten
- AND the remedy is registering a fresh `design_id`

### Requirement: Exit Signal Vocabulary Stays Unchanged (Non-Goal)

This change MUST NOT alter `SignalDecision` (remains `none | long |
short`) or add an exit-expectation field to `AcceptanceExample`. A bar on
which the EA closes a position via `Trade_CloseAllOwn` MUST still
evaluate to `signal=none`, a non-event to the semantic layer.

#### Scenario: A closing bar is a semantic non-event

- GIVEN a generated EA calls `Trade_CloseAllOwn(ctx)` on a given bar
- WHEN that bar's `SIGNAL_EVAL` diagnostic line is parsed
- THEN `signal` is `none` and no exit-specific field is present or expected

### Requirement: Safety Invariant Preserved

This change MUST NOT add, rename, or modify any `Capability` enum member
and MUST NOT touch `backend/src/rtb/**/permissions/`. The structural
source scan over `backend/src/rtb` for forbidden trade-mutation symbols
MUST continue to pass unchanged.

#### Scenario: Capability surface is untouched

- GIVEN the change has landed
- WHEN the `Capability` enum and `permissions/` are diffed against `main@61c68253`
- THEN the diff is empty
- AND the forbidden-symbol structural scan test still passes
