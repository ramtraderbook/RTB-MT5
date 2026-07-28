"""MCP adapter for the `VERIFY_STRATEGY`/`MINT_CANDIDATE` capabilities
(change `rtb-flow-generation-front`, Slice 4b-ii, design-slice4b-ii.md §
"The five tools").

`VerificationContext` is the composition-root context: the pure
`VerificationWorkspace` + `VerificationDeps` plus TWO injected seams --
`now_fn` (the ONLY wall clock this slice introduces; a fixed fake in
tests) and `usage_fn` (freeze-only; builds the `CampaignUsage`
`mint_generated_candidate()` requires, deterministic and fakeable rather
than pushing usage-counter arithmetic onto the operator).
`build_verify_tool_definitions(ctx)` returns the four `compile_project`/
`run_static_checks`/`run_smoke`/`run_semantic` tool definitions;
`build_mint_tool_definitions(ctx)` returns the single `freeze_and_mint`
definition -- schemas plus handler closures shaped
`(connection, arguments) -> list[TextContent]` that NEVER reference
`connection` (explicit attribute access only: `ctx.workspace`,
`ctx.deps`, `ctx.now_fn()`, `ctx.usage_fn` -- no dynamic-attribute-
lookup builtin, no callable-object attribute-getter from the standard
`operator` module), mirroring `rtb.mcp.authoring`'s own discipline of
ignoring the MT5 connection entirely.

Every `FlowError`/`pydantic.ValidationError` the delegated
`rtb.flow.verification` call raises is caught here and mapped to a
structured `{"status": "error", "error": "<ErrorType>", "message":
"..."}` result -- no raw exception ever crosses the MCP tool boundary,
and no partial success is ever returned. A missing required `arguments`
key (`KeyError`) and an `OSError`/`UnicodeError`/`ValueError` a delegated
call can still raise are mapped the same way. `CompileLaunchError` (an
ENVIRONMENT/infrastructure fault, never a candidate defect) is mapped
by the cross-cutting wrapper to the same structured MCP error envelope,
preserving its concrete type for callers without disguising it as a
candidate verdict.

`_make_freeze_and_mint_handler`'s handler ALSO catches
`rtb.campaign.errors.CampaignError` and `rtb.storage.errors.StorageError`
(fix round, CRITICAL 1): `freeze_and_mint` -> `mint_generated_candidate`
(Slice 4a) can raise `CampaignClosedError`/`CampaignLimitExceededError`/
`StaleCandidateStateError` (`rtb.campaign.errors`) or
`OOSWriteOnceViolationError`/`InvalidCandidateStateError` (`rtb.storage.
errors`) -- none of those subclass `FlowError`, so without this extra
`except` clause a raw exception would cross the tool boundary on a
reachable path (e.g. freezing against a `CAMPAIGN_REJECTED`/`COMPLETED`
campaign, or one already at its limits). Mapped via the SAME
`_error_result()` helper every other caught type uses, so the structured
shape is identical.

Nothing in this module issues an MT5 trade-mutation call; the whole-tree
structural source scan
(`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
covers this file like every other file under `backend/src/rtb`."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from mcp import types
from pydantic import ValidationError

from rtb.campaign.errors import CampaignError
from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.flow.errors import FlowError
from rtb.flow.models import StrategyDesign
from rtb.flow.verification import (
    VerificationDeps,
    VerificationWorkspace,
    freeze_and_mint,
    verify_compile,
    verify_semantic,
    verify_smoke,
    verify_static,
)
from rtb.mcp.sqlite_errors import is_expected_sqlite_error
from rtb.mt5client.connection import MT5Connection
from rtb.storage.campaigns import Campaign
from rtb.storage.errors import StorageError
from rtb.tester.errors import (
    BacktestError,
    CompileLaunchError,
    GuardRefusal,
    ProcessLaunchError,
    ReportParseError,
)

__all__ = ["VerificationContext", "build_mint_tool_definitions", "build_verify_tool_definitions"]

_VerificationToolHandler = Callable[[MT5Connection, dict[str, object]], list[types.TextContent]]


class _VerificationToolDefinition(NamedTuple):
    """Structurally identical to `rtb.mcp.server._ToolDefinition`
    (`tool`/`handler` fields) -- duplicated here, not imported, so this
    ADAPTER module never imports `rtb.mcp.server` (which imports THIS
    module) -- avoiding an import cycle, mirroring `rtb.mcp.authoring.
    _AuthoringToolDefinition`."""

    tool: types.Tool
    handler: _VerificationToolHandler


@dataclass(frozen=True, slots=True)
class VerificationContext:
    """The MCP composition-root context for the verify/mint capabilities:
    the pure `VerificationWorkspace` + `VerificationDeps` plus the wall
    clock (`now_fn`) and the freeze-only usage seam (`usage_fn`) --
    the ONLY two effects this slice introduces at the adapter boundary."""

    workspace: VerificationWorkspace
    deps: VerificationDeps
    now_fn: Callable[[], str]
    usage_fn: Callable[[Campaign, StrategyDesign, CampaignUsageInputs], CampaignUsage]


def _text_result(payload: object) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=json.dumps(payload, default=str))]


def _error_result(exc: Exception) -> list[types.TextContent]:
    return _text_result({"status": "error", "error": type(exc).__name__, "message": str(exc)})


def _missing_argument_result(exc: KeyError) -> list[types.TextContent]:
    return _text_result(
        {
            "status": "error",
            "error": "MissingArgumentError",
            "message": f"missing required argument: {exc.args[0]!r}",
        }
    )


def _database_error_result(exc: sqlite3.DatabaseError) -> list[types.TextContent]:
    if is_expected_sqlite_error(exc):
        return _error_result(exc)
    return _text_result(
        {
            "status": "error",
            "error": "DatabaseError",
            "message": "database operation failed",
        }
    )


def _map_database_error(handler: _VerificationToolHandler) -> _VerificationToolHandler:
    def wrapped(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            return handler(connection, arguments)
        except (
            CompileLaunchError,
            GuardRefusal,
            ProcessLaunchError,
            BacktestError,
            ReportParseError,
        ) as exc:
            return _error_result(exc)
        except sqlite3.DatabaseError as exc:
            return _database_error_result(exc)

    return wrapped


def _make_compile_handler(ctx: VerificationContext) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection  # verify/mint handlers never touch the MT5 connection
        try:
            result = verify_compile(ctx.workspace, ctx.deps, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_static_handler(ctx: VerificationContext) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        try:
            result = verify_static(ctx.workspace, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_smoke_handler(ctx: VerificationContext) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        try:
            result = verify_smoke(ctx.workspace, ctx.deps, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_semantic_handler(ctx: VerificationContext) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        try:
            result = verify_semantic(ctx.workspace, ctx.deps, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_freeze_and_mint_handler(ctx: VerificationContext) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        try:
            result = freeze_and_mint(
                ctx.workspace,
                ctx.deps,
                design_id=arguments["design_id"],
                campaign_id=arguments["campaign_id"],
                candidate_id=arguments["candidate_id"],
                generation=arguments["generation"],
                complexity_score=arguments["complexity_score"],
                now_utc=ctx.now_fn(),
                usage_fn=ctx.usage_fn,
            )
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (CampaignError, StorageError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


_COMPILE_TOOL = types.Tool(
    name="compile_project",
    description=(
        "Compile a registered design's currently-authored entry/exit logic source into a "
        ".ex5 artifact (research compile computation). NON-TRADE: reads/compiles a "
        "per-design workspace file, never a terminal/order-mutation surface."
    ),
    inputSchema={
        "type": "object",
        "properties": {"design_id": {"type": "string"}},
        "required": ["design_id"],
    },
)

_STATIC_TOOL = types.Tool(
    name="run_static_checks",
    description=(
        "Run pure static analysis over a registered design's currently-authored entry/exit "
        "logic source (no terminal effect) -- returns findings as data, never raises for a "
        "failing source."
    ),
    inputSchema={
        "type": "object",
        "properties": {"design_id": {"type": "string"}},
        "required": ["design_id"],
    },
)

_SMOKE_TOOL = types.Tool(
    name="run_smoke",
    description=(
        "Run one sanity smoke backtest (research backtest computation) over a registered "
        "design's compiled artifact -- requires compile_project to have run first. "
        "Advisory triage, not a minting gate."
    ),
    inputSchema={
        "type": "object",
        "properties": {"design_id": {"type": "string"}},
        "required": ["design_id"],
    },
)

_SEMANTIC_TOOL = types.Tool(
    name="run_semantic",
    description=(
        "Run one diagnostic-mode backtest (research backtest computation) over a registered "
        "design's compiled artifact and evaluate the observed entry/exit evidence against its "
        "declared acceptance examples -- requires compile_project to have run first."
    ),
    inputSchema={
        "type": "object",
        "properties": {"design_id": {"type": "string"}},
        "required": ["design_id"],
    },
)

_FREEZE_AND_MINT_TOOL = types.Tool(
    name="freeze_and_mint",
    description=(
        "Authoritatively re-validate a DRAFTED design's currently-authored entry/exit logic "
        "(a fresh static check plus a fresh diagnostic-mode research backtest -- never trusts "
        "a prior run_static_checks/run_semantic call), then mint a GENERATED candidate via the "
        "sole sanctioned candidate writer. Any rejection mints nothing and leaves the design "
        "DRAFTED. NON-TRADE: writes a candidates row via the golden-hardened state machine, "
        "never a terminal/order-mutation surface."
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design_id": {"type": "string"},
            "campaign_id": {"type": "string"},
            "candidate_id": {"type": "string"},
            "generation": {"type": "integer"},
            "complexity_score": {"type": "number"},
        },
        "required": ["design_id", "campaign_id", "candidate_id", "generation", "complexity_score"],
    },
)


def build_verify_tool_definitions(
    ctx: VerificationContext,
) -> tuple[_VerificationToolDefinition, ...]:
    """Build the four `VERIFY_STRATEGY` tool definitions -- schema +
    handler closure -- for one MCP server's `verification_context`."""
    return (
        _VerificationToolDefinition(
            tool=_COMPILE_TOOL, handler=_map_database_error(_make_compile_handler(ctx))
        ),
        _VerificationToolDefinition(
            tool=_STATIC_TOOL, handler=_map_database_error(_make_static_handler(ctx))
        ),
        _VerificationToolDefinition(
            tool=_SMOKE_TOOL, handler=_map_database_error(_make_smoke_handler(ctx))
        ),
        _VerificationToolDefinition(
            tool=_SEMANTIC_TOOL, handler=_map_database_error(_make_semantic_handler(ctx))
        ),
    )


def build_mint_tool_definitions(
    ctx: VerificationContext,
) -> tuple[_VerificationToolDefinition, ...]:
    """Build the single `MINT_CANDIDATE` tool definition -- schema +
    handler closure -- for one MCP server's `verification_context`."""
    return (
        _VerificationToolDefinition(
            tool=_FREEZE_AND_MINT_TOOL,
            handler=_map_database_error(_make_freeze_and_mint_handler(ctx)),
        ),
    )
