# terminal-permissions Specification

## Purpose

Mode-based capability model. Tool/capability registration for a terminal's MCP server/client is derived structurally from its declared mode. Safety-critical: no `audit_readonly` (demo/real) or `research` terminal may ever get a trade/order-mutation capability in this phase.

## Requirements

### Requirement: Permissions Are Derived From Mode via a Single Factory

The system MUST derive a terminal's registered tool/capability set from its declared mode through one factory function. No flag, override, or config field MAY add capabilities outside what the mode defines.

#### Scenario: Factory output matches mode

- GIVEN a terminal with mode `research`
- WHEN its tool registry is built via the factory
- THEN the result equals the `research` capability set with no manual override applied

### Requirement: `research` Mode Declares Compile/Backtest/Optimize, No Execution

`research` mode MUST declare compile, backtest, and optimize permissions and MUST NOT wire any execution/trade tool in this phase.

#### Scenario: research_01 has no trade tool

- GIVEN `research_01` (mode `research`)
- WHEN its MCP server is constructed
- THEN compile/backtest/optimize tools are registered and no order-placement/trade-execution tool exists in the registry

### Requirement: `audit_readonly` Mode Declares Only Reads

`audit_readonly` mode MUST declare only account/history/market/position read permissions.

#### Scenario: darwinex_demo has only read tools

- GIVEN `darwinex_demo` (mode `audit_readonly`)
- WHEN its MCP server is constructed
- THEN only read-backed tools appear in the registry

### Requirement: Trade Mutation Capability Is Structurally Absent, Not Flag-Disabled

No order-placement, position-modification, or trade-execution tool/method MUST be constructed, imported, or registered for any `audit_readonly` or `research` terminal. Absence MUST result from the tool never being built, not from a runtime permission check.

#### Scenario: No trade tool reachable on demo

- GIVEN `darwinex_demo` MCP server is running
- WHEN a client calls any trade-like tool name (e.g., `place_order`)
- THEN the call fails with "tool not found", proving the tool was never registered, not "permission denied"

#### Scenario: No trade tool reachable on real

- GIVEN `darwinex_real` (mode `audit_readonly`) MCP server is running
- WHEN a client calls any trade-like tool name
- THEN the call fails with "tool not found" for the same structural reason

#### Scenario: research mode also cannot place live trades

- GIVEN `research_01` or `research_02` MCP server is running
- WHEN a client calls any trade-execution tool name
- THEN the call fails with "tool not found"; compile/backtest/optimize tools remain available

#### Scenario: Parametrized proof across all registered terminals

- GIVEN all 4 registered terminals (`research_01`, `research_02`, `darwinex_demo`, `darwinex_real`)
- WHEN a pytest suite introspects each constructed tool registry
- THEN it asserts zero trade/order-mutation tool objects exist for every terminal, and the suite fails the build if one is found

### Requirement: Capability-Name Trade Tripwire Covers Alternate Spellings

The test-only forbidden capability-name tripwire MUST reject `position`, `delete_position`, `place_position`, `hedge`, and `close_all`, in addition to the order/trade/execute/buy/sell spellings it already scans. It MUST NOT change runtime capabilities or dispatch — it is a structural guard over NAMES, protecting the requirement above from being circumvented by a capability that avoids the obvious vocabulary.

#### Scenario: Alternate trade capability spelling

- GIVEN one of the prohibited alternate spellings is scanned as a capability name
- WHEN the structural tripwire runs
- THEN it reports that name as forbidden

#### Scenario: No legitimate capability is caught by the tripwire

- GIVEN the full set of `Capability` members this codebase actually defines
- WHEN the same tripwire scans their names and values
- THEN none of them matches, so the guard costs no false positives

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
