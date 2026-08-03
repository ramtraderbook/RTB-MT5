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

### Requirement: Continue-on-Failure With a Position-Recount-Derived Closed Count

`Trade_CloseAllOwn(ctx)` MUST attempt every own position even when an
earlier close fails. The return value MUST be derived from a post-pass
recount of own positions (`own_count` captured before the loop, minus
`Ownership_CountOwn(ctx)` evaluated after the loop, clamped to `>= 0`),
never from summing individual `Trade_CloseOwn` success results and never
from the count attempted. This is a deliberate departure from
"server-confirmed closes only": `Trade_ResultIsSuccess` treats
`TRADE_RETCODE_DONE_PARTIAL` as success, so a per-attempt tally would
count a partially-filled close as a full close while the reduced
position still exists, defeating the caller's documented reversal gate
(`if(Trade_CloseAllOwn(ctx) == had) open opposite;`) and risking an
unintended hedge against live remaining exposure.

#### Scenario: All own positions close successfully

- GIVEN 3 own positions and no server-side failures or partial fills
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN all 3 close and the return value equals 3
- AND it equals `Ownership_CountOwn(ctx)` captured before the call minus
  `Ownership_CountOwn(ctx)` recounted after the call

#### Scenario: One close fails mid-loop

- GIVEN 3 own positions, one of which returns a non-success retcode and
  is left untouched
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN the remaining positions are still attempted and closed
- AND the return value is 2, not 3 and not 0
- AND the failure is logged via `Signal_Log`

#### Scenario: A partial fill is not counted as closed

- GIVEN 1 own position whose close reports a success retcode
  (`TRADE_RETCODE_DONE_PARTIAL`) but the position survives, reduced, in
  the position book
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN the return value is 0, not 1
- AND a caller comparing the return value against the pre-call
  `Ownership_CountOwn(ctx)` correctly refuses to treat the account as
  flat

#### Scenario: A concurrent own-magic open clamps the negative subtraction to zero

- GIVEN 0 own positions at snapshot time (nothing for the close loop to
  attempt) and a same-magic/same-symbol position that opens after the
  snapshot but is visible to the post-loop `Ownership_CountOwn(ctx)`
  recount
- WHEN `Trade_CloseAllOwn(ctx)` is called
- THEN the raw subtraction (`own_count - Ownership_CountOwn(ctx)` =
  `0 - 1` = `-1`) is negative
- AND the return value is clamped to 0, never a negative number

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
short`). A bar on which the EA closes a position via `Trade_CloseAllOwn`
MUST still evaluate to `signal=none` -- closing a position is never
itself a fourth `SignalDecision` value.

(Change `rtb-flow-exit-verification` supersedes ONLY the other half this
requirement previously stated -- "or add an exit-expectation field to
`AcceptanceExample`", and that a closing bar's `SIGNAL_EVAL` line carries
"no exit-specific field ... present or expected." See the ADDED
`AcceptanceExample.expected_exit` field and the optional reserved `exit`
SIGNAL_EVAL key in the `rtb-flow-authoring`/`rtb-flow-verification`
deltas that change shipped. The `SignalDecision`-vocabulary half stated
above is retained verbatim and unaffected.)

#### Scenario: A closing bar is a semantic non-event

- GIVEN a generated EA calls `Trade_CloseAllOwn(ctx)` on a given bar,
  whose `SIGNAL_EVAL` diagnostic line now carries `exit=1`
- WHEN that bar's `SIGNAL_EVAL` diagnostic line is parsed
- THEN `signal` is `none` exactly as before
- AND `exit`'s presence never implies a fourth `SignalDecision` value

#### Scenario: SignalDecision vocabulary is unchanged

- GIVEN the change has landed
- WHEN `SignalDecision` is diffed against `main`
- THEN it still has exactly three members: `none`, `long`, `short`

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
