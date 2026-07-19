"""Terminal capability model.

`Capability` is the fail-closed enum of everything a terminal's MCP
toolset may expose. It intentionally has NO trade/order-mutation
member — placing, modifying, or closing a position is not a
`Capability` value that exists anywhere in this codebase (design's
"Permissions" decision: "absent code cannot run"; spec
`terminal-permissions`, requirement "Trade Mutation Capability Is
Structurally Absent, Not Flag-Disabled").

`research`-only capabilities (`COMPILE`, `BACKTEST`, `OPTIMIZE`) are
declared here as PERMISSIONS ONLY in this phase — they are not wired
to any tester/compiler/optimizer implementation yet (spec
`terminal-permissions`, requirement "research Mode Declares
Compile/Backtest/Optimize, No Execution"). Wiring them to a real
tester runner is deferred to a later phase (see docs/ROADMAP.md).

`MODE_CAPABILITIES` MUST always be looked up with direct `mapping[key]`
indexing — NEVER `.get(mode, default)`. An unmapped mode must raise,
never silently fall back to a "safe" default (design's "Fail closed"
decision; `rtb.permissions.factory.build_toolset` is the only place
this lookup happens in production code).

`MODE_CAPABILITIES` is a `MappingProxyType` (read-only view), not a
plain `dict` — defense in depth (risk-review finding
`rtb-mt5/safety-readonly-runtime-enforcement`): no code anywhere,
including a future PR5 MCP wiring mistake, can mutate this mapping in
place (`MODE_CAPABILITIES[mode] = ...` raises `TypeError`).
"""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType

from rtb.registry.models import Mode

__all__ = ["Capability", "MODE_CAPABILITIES"]


class Capability(StrEnum):
    """Everything a terminal's toolset may expose.

    No member of this enum places, modifies, or closes an order or
    position. Adding such a member would be the ONLY way to
    reintroduce trade capability into this system — the mandatory
    structural source-scan test
    (`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
    fails the build the moment one is added; it is a standing
    acceptance gate, not a one-time check.
    """

    # Read-only capabilities — available to every mode in this phase.
    READ_ACCOUNT = "read_account"
    READ_HISTORY = "read_history"
    READ_MARKET = "read_market"

    # Research-analysis capabilities — permission declarations only in
    # this phase. Not wired to any compiler/tester/optimizer execution
    # path yet; see docs/ROADMAP.md for when that lands.
    COMPILE = "compile"
    BACKTEST = "backtest"
    OPTIMIZE = "optimize"


_READ_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.READ_ACCOUNT, Capability.READ_HISTORY, Capability.READ_MARKET}
)

_RESEARCH_ANALYSIS_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.COMPILE, Capability.BACKTEST, Capability.OPTIMIZE}
)

# Mode -> allowed capability set, derived structurally at construction
# time by `rtb.permissions.factory.build_toolset`. Every `Mode` member
# MUST have an entry here; `build_toolset` indexes this dict directly
# and lets `KeyError` propagate (wrapped as `ConfigError`) for any mode
# without one — it never defaults to a permissive OR restrictive
# fallback (spec `terminal-permissions`, requirement "Permissions Are
# Derived From Mode via a Single Factory").
MODE_CAPABILITIES: MappingProxyType[Mode, frozenset[Capability]] = MappingProxyType(
    {
        Mode.RESEARCH: _RESEARCH_ANALYSIS_CAPABILITIES | _READ_CAPABILITIES,
        Mode.AUDIT_READONLY: _READ_CAPABILITIES,
    }
)
