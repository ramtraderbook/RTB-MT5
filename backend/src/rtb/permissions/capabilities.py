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
Compile/Backtest/Optimize, No Execution"). The generic MCP tools stay
declaration-only; real execution goes through the specific authoring
and verification tools and the orchestrator (see CLAUDE.md).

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

    # Research-analysis capabilities — permission declarations only.
    # The generic tools never execute; the specific authoring and
    # verification tools own real compile/backtest work.
    COMPILE = "compile"
    BACKTEST = "backtest"
    OPTIMIZE = "optimize"

    # Research-side generation authoring (change `rtb-flow-generation-
    # front`, Slice 4b-i) — permission for the four workspace-authoring
    # MCP tools (register_strategy_design/list_project_files/
    # read_project_file/write_project_file). NON-TRADE: writes are
    # confined to a per-design generation workspace under
    # backend/var/generation/, never a terminal/order-mutation surface.
    # One capability, not four: register/list/read/write are a single
    # indivisible authoring workflow over one design's own workspace —
    # a caller that may register a design must be able to list/read/
    # write it too, so splitting this into four separately-grantable
    # capabilities would add configuration surface without a real
    # independent-grant use case.
    AUTHOR_STRATEGY = "author_strategy"

    # Research-side generation VERIFICATION (change rtb-flow-generation-
    # front, Slice 4b-ii) — permission for the four verify tools
    # (compile_project/run_static_checks/run_smoke/run_semantic) over
    # one design's already-authored workspace. NON-TRADE: compile/
    # backtest research computation on a research-mode terminal only;
    # produces feedback data, never an order/position surface.
    VERIFY_STRATEGY = "verify_strategy"
    # Research-side candidate MINTING (Slice 4b-ii) — permission for the
    # single freeze_and_mint tool, which re-validates authoritatively
    # then calls 4a's sanctioned mint writer to create a GENERATED
    # candidate. NON-TRADE: writes a candidates row via the golden-
    # hardened state machine; never a terminal/order surface.
    MINT_CANDIDATE = "mint_candidate"

    # Research workflow READ tools project selectable profiles, durable job
    # progress, and persisted screening review. NON-TRADE: they only read
    # campaign/evidence state and never reach a terminal order surface.
    #
    # Research workflow WRITE tools create/bind campaigns, submit durable
    # candidate drives, and record immutable screening decisions. NON-TRADE:
    # those writes are campaign/job records through existing authorities,
    # never order or position mutations. READ and WRITE stay separately
    # grantable because projection authority must not imply durable mutation,
    # following the AUTHOR_STRATEGY/MINT_CANDIDATE trust-boundary split.
    RESEARCH_WORKFLOW_READ = "research_workflow_read"
    RESEARCH_WORKFLOW_WRITE = "research_workflow_write"

    # Durable unattended mission preview/admission/progress tools. They are
    # research-only planning and evidence records, not terminal mutation.
    UNATTENDED_MISSION = "unattended_mission"


_READ_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.READ_ACCOUNT, Capability.READ_HISTORY, Capability.READ_MARKET}
)

_RESEARCH_ANALYSIS_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.COMPILE, Capability.BACKTEST, Capability.OPTIMIZE}
)

_GENERATION_AUTHORING_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.AUTHOR_STRATEGY}
)

# The verify/mint surface (change rtb-flow-generation-front, Slice
# 4b-ii): two capabilities, not one — verify (four tools, a read/
# compute/compile-only unit) is split from mint (the single tool that
# WRITES durable candidate state) on the read-vs-write trust boundary
# (design-slice4b-ii.md § "Permission-model extension").
_GENERATION_VERIFICATION_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.VERIFY_STRATEGY, Capability.MINT_CANDIDATE}
)

_RESEARCH_WORKFLOW_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.RESEARCH_WORKFLOW_READ, Capability.RESEARCH_WORKFLOW_WRITE,
     Capability.UNATTENDED_MISSION}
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
        Mode.RESEARCH: (
            _RESEARCH_ANALYSIS_CAPABILITIES
            | _READ_CAPABILITIES
            | _GENERATION_AUTHORING_CAPABILITIES
            | _GENERATION_VERIFICATION_CAPABILITIES
            | _RESEARCH_WORKFLOW_CAPABILITIES
        ),
        # UNCHANGED — stays read-only. Every capability above belongs to
        # `research`; `audit_readonly` has been granted exactly the three
        # read capabilities since Phase 4 and still is.
        #
        # The known candidate for changing that is a System-B MCP audit
        # tool (a `RUN_AUDIT` member granted here). It was carried as
        # "deferred" from Phase 7 and is now DECIDED AGAINST — see
        # `docs/ARCHITECTURE.md` § "Why System B's audit is not an MCP
        # tool" for the four reasons and the reopen condition. The short
        # version, for whoever arrives here intending to add it: the audit
        # trigger already exists as `POST /audits/run`, whose
        # `_MT5_EXECUTION_LOCK` is a `threading.Lock` that a SECOND
        # process cannot participate in, and a second audit-recording
        # process is exactly what migration 009's `one_per_id` trigger is
        # documented as not covering. Adding the member here is the small
        # part; those two are the actual change.
        Mode.AUDIT_READONLY: _READ_CAPABILITIES,
    }
)
