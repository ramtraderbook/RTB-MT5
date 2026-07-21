# Delta for terminal-permissions

The main spec's forbidden-symbol structural source-scan already targets the
WHOLE `backend/src/rtb` tree via `rglob("*.py")` (no target-list change
needed), mirroring how Phase 7 covered `rtb/audit/`. This delta ADDS explicit
proof requirements pinning that `rtb/api/` is included and that it never
imports `rtb.tester`. No existing requirement's text changes, so ADDED is
used instead of MODIFIED.

## ADDED Requirements

### Requirement: Structural Source-Scan Explicitly Covers rtb.api

The forbidden-symbol structural source-scan test MUST be proven to include
every file under `rtb/api/`, and `rtb.api` MUST introduce no forbidden
trade/order-mutation symbol and no `Capability`/`MODE_CAPABILITIES` change.

#### Scenario: rtb.api package files are included in the scanned set

- GIVEN the structural scan's target directory (`backend/src/rtb`)
- WHEN its scanned file set is computed
- THEN every `.py` file under `rtb/api/` is present in that set

#### Scenario: rtb.api defines no forbidden symbol

- GIVEN the `rtb/api/` module tree
- WHEN scanned for forbidden trade/order-mutation patterns
  (`order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(`, etc.)
- THEN no match is found

#### Scenario: rtb.api introduces no Capability/MODE_CAPABILITIES change

- GIVEN `Capability` and `MODE_CAPABILITIES` after `rtb.api` is imported
- WHEN inspected for a trade/order-mutation-named member or value
- THEN none exists and neither structure differs from its pre-`rtb.api`
  definition

### Requirement: rtb.api Never Imports rtb.tester

`rtb.api` MUST NOT import `rtb.tester` — the sole process-launch surface —
anywhere in its module tree, structurally proven rather than assumed.

#### Scenario: No rtb.tester import anywhere under rtb/api

- GIVEN every `.py` file under `rtb/api/`
- WHEN scanned for `from rtb.tester` or `import rtb.tester`
- THEN no such import is found in any file
