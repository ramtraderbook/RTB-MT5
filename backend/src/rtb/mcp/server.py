"""MCP server skeleton.

`RtbMcpServer` registers MCP tools EXCLUSIVELY from
`permissions.factory.build_toolset()`'s output, keyed by `Capability`
enum members. Every `Capability` a terminal's toolset grants maps to
one specific, explicitly-written handler function that either calls a
concrete read method on the read-only `mt5client` package (for
`READ_ACCOUNT`/`READ_HISTORY`/`READ_MARKET`), or returns a declared
"not implemented" result (for `COMPILE`/`BACKTEST`/`OPTIMIZE` —
permission declarations only, per spec `terminal-permissions`
requirement "`research` Mode Declares Compile/Backtest/Optimize, No
Execution"; never wired to any compiler/tester/optimizer execution
path). See `_declaration_only_handler` for why that is a standing
architectural decision rather than unfinished wiring.

Safety wiring (adversarial risk-review requirement, and spec
`mt5-readonly-client` requirement "MCP Server Skeleton Exposes Only
Read Tools" / spec `terminal-permissions` requirement "Trade Mutation
Capability Is Structurally Absent, Not Flag-Disabled"):

- `dispatch()` is a CLOSED dict lookup (`self._tool_definitions.get(name)`)
  over the handlers built from this server's own `ToolSet`. There is NO
  generic-forwarding call — one built on Python's built-in dynamic
  attribute-lookup facility, keyed by an arbitrary tool/method name,
  reaching `connection`'s API object — anywhere in this module. This
  applies to every spelling of that facility (the builtin form, the
  dunder form, and `operator`'s callable-object form), not just one.
  `TestNoGenericDispatchEntryPoint` in `backend/tests/test_mcp_server.py`
  scans the whole `rtb.mcp` package's source for those patterns and
  fails the build if one is ever introduced. That scan is a SECONDARY
  source tripwire, not a soundness proof — it can be evaded by an
  attacker willing to write obfuscated code; the PRIMARY runtime
  enforcement is `ReadOnlyMT5Proxy`'s allowlist (`mt5client/connection.py`),
  which makes trade methods structurally unreachable through
  `connection.api` regardless of how a caller tries to reach them.
- A server built for a terminal whose mode grants only read capabilities
  (`audit_readonly`) therefore has no trade tool registered — there is no
  trade `Capability` member (see `permissions/capabilities.py`) and thus
  no trade handler exists to be registered, for ANY mode.
- `ReadOnlyMT5Proxy` (`mt5client/connection.py`, PR4.5) remains the last
  line of defense even if this module's registration discipline is ever
  violated: `connection.api` structurally cannot reach a trade/order-
  mutation method regardless of what name a caller requests.

`authoring_context` (change `rtb-flow-generation-front`, Slice 4b-i-b,
design-slice4b-i.md § "The context-injection seam") is an optional,
keyword-only, SEPARATE injected context -- disjoint from the MT5
`connection` -- carrying a DB connection + workspace roots for the four
`AUTHOR_STRATEGY` authoring tools. `AUTHOR_STRATEGY` is routed to
`rtb.mcp.authoring.build_authoring_tool_definitions(authoring_context)`
instead of the static `_CAPABILITY_TOOL_DEFINITIONS` table (one
capability -> four tools). Fail-closed: a server whose granted
capabilities include `AUTHOR_STRATEGY` but was constructed with
`authoring_context=None` raises `AuthoringContextMissingError` at
`__init__` time rather than silently registering zero authoring tools.
The authoring handlers ignore `connection` exactly like the
declaration-only handlers -- the MT5 proxy and the authoring context are
two disjoint, non-crossing capability paths.

Lazy MT5 attach (end-to-end audit finding, "the research-mode MCP server
cold-starts the terminal it then refuses to use"): the three read
handlers each call `connection.ensure_connected()` before touching
`mt5client`, rather than assuming the launcher already connected.
`python -m rtb.mcp` used to `connect()` at bootstrap for EVERY mode,
which cold-starts `terminal64.exe` inside the `MetaTrader5` C extension;
that process is FOREIGN to the tester launch guard (it tracks only PIDs
its own `SubprocessRunner.run()` spawned), so `run_smoke`/`run_semantic`
-- and therefore `freeze_and_mint`, which re-runs the semantic stage
authoritatively -- were refused fail-closed against the very terminal the
server had just started. Research mode therefore no longer connects at
bootstrap, and these calls are what keep the read tools working
identically in BOTH modes. `ensure_connected()` is idempotent, so in
`audit_readonly` (still eager) they are no-ops.

This does NOT eliminate the collision, and must not be read as doing so:
a read tool invoked in research mode still attaches an IPC session and
still leaves `terminal64.exe` running, after which backtests against that
same terminal are refused again until it is closed. What changed is that
the collision is now caller-initiated, warned about at the moment it
happens, and diagnosable -- instead of unconditional at startup.

SDK dispatch is asynchronous only at the transport boundary. The MCP
`call_tool` handler sends the existing synchronous `dispatch()` through
`asyncio.to_thread`, so terminal and SQLite work cannot block the SDK
event loop. A per-server lock serializes that synchronous dispatch path
because one server owns one terminal/SQLite connection; different server
instances remain independent. Direct `dispatch()` return envelopes and
exception behavior are unchanged.

`verification_context` (change `rtb-flow-generation-front`, Slice 4b-ii,
design-slice4b-ii.md § "The context-injection seam") is the SAME kind of
optional, keyword-only, disjoint injected context, for the
`VERIFY_STRATEGY` (four verify tools) and `MINT_CANDIDATE` (the single
`freeze_and_mint` tool) capabilities. `VERIFY_STRATEGY` routes to
`rtb.mcp.verification.build_verify_tool_definitions(verification_context)`;
`MINT_CANDIDATE` routes to `rtb.mcp.verification.
build_mint_tool_definitions(verification_context)`. Fail-closed,
identically to `authoring_context`: a server granted either capability
but constructed with `verification_context=None` raises
`VerificationContextMissingError` at `__init__` time. The verify/mint
handlers likewise ignore `connection` entirely.

`strategy_library_context` (feature `reusable-strategy-library`, work units
T2/T3/T4b) is the OPTIONAL registration and materialization authority behind
the library's WRITE tools, `register_strategy_version` and
`materialize_strategy_version`, which ride the EXISTING
`Capability.AUTHOR_STRATEGY` grant -- no new capability member, so an
`audit_readonly` terminal cannot represent them and never constructs them. The
grant also covers the library's read-only projections. It is
resolved per dispatch from the LIVE session when one exists, so an open
session that switches campaign through its own `bind_campaign` publishes AND
materializes against the campaign current at DISPATCH; a non-live composition
may inject one explicitly. Neither is a hard requirement, and that is a
deliberate departure from the two seams above: a server built without either
simply does NOT register the tools (visible in `tool_names`), and a live bundle
that carries no library context gets a structured
`StrategyLibraryContextMissingError` refusal rather than an `AttributeError`
from inside the handler. The production research composition root always
provides one (`rtb.mcp.session.build_live_research_session()`).
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from mcp import types
from mcp.server.lowlevel import Server

from rtb.flow.authoring import AuthoringWorkspace
from rtb.mcp.authoring import AuthoringContext, build_authoring_tool_definitions
from rtb.mcp.mission import mission_tool_definitions
from rtb.mcp.outcome import OK_CONTRACT_NOTE, with_ok
from rtb.mcp.professional_claim_recovery import (
    ProfessionalClaimRecoveryContext,
    build_professional_claim_recovery_tool,
)
from rtb.mcp.requests import ResearchRequestContext, build_request_tool_definitions
from rtb.mcp.research_workflow import (
    ResearchWorkflowContext,
    ResearchWorkflowContextMissingError,
    build_research_workflow_tool_definitions,
)
from rtb.mcp.session import LiveResearchSession, LiveResearchSessionRef
from rtb.mcp.strategy_library import (
    StrategyLibraryContext,
    build_strategy_library_tool_definitions,
)
from rtb.mcp.verification import (
    VerificationContext,
    build_mint_tool_definitions,
    build_post_mint_validation_tool_definitions,
    build_verify_tool_definitions,
)
from rtb.mt5client import account, history, market
from rtb.mt5client.connection import MT5Connection
from rtb.permissions.capabilities import Capability
from rtb.permissions.factory import build_toolset
from rtb.registry.models import TerminalConfig

__all__ = [
    "AuthoringContextMissingError",
    "InvalidArgumentsError",
    "RtbMcpServer",
    "ResearchWorkflowContextMissingError",
    "ToolNotFoundError",
    "VerificationContextMissingError",
]

_ToolHandler = Callable[[MT5Connection, dict[str, object]], list[types.TextContent]]


class InvalidArgumentsError(ValueError):
    """Direct dispatch received an argument container that is not a mapping.

    DELIBERATELY NEVER RAISED, and that is not an oversight. The
    asymmetry with `ToolNotFoundError` (which IS raised, `dispatch`
    below) is specified, not accidental, and the two halves live in two
    SEPARATE requirements of spec `rtb-mcp` -- do not look for both
    under one heading. "Direct Dispatch Rejects Malformed Argument
    Containers" requires THIS condition to be RETURNED as a structured
    result before any handler runs; "Dispatch Remains Closed for Unknown
    Tools" is what requires an unknown tool name to RAISE. A client
    therefore cannot `except InvalidArgumentsError`; it inspects the
    result payload's `error` field instead.

    This class exists so that field has a single source of truth.
    `dispatch` emits `InvalidArgumentsError.__name__` rather than a
    duplicated string literal, so the payload cannot silently drift
    from the name exported in `__all__` if this class is ever renamed.
    `TestDirectDispatchArguments` pins the resulting equality; the
    derivation itself is held by `dispatch`'s own line, not by a test.
    """


class ToolNotFoundError(LookupError):
    """Raised when a client calls a tool name that was never registered
    for this server.

    Structural, not permission-based: the tool object simply does not
    exist in `self._tool_definitions` — there is no permission check to
    fail, because nothing was ever built to reach (spec
    `terminal-permissions`, requirement "Trade Mutation Capability Is
    Structurally Absent, Not Flag-Disabled": "the call fails with 'tool
    not found', proving the tool was never registered, not 'permission
    denied'")."""


class AuthoringContextMissingError(RuntimeError):
    """Raised by `RtbMcpServer.__init__` when the server's granted
    capabilities include `Capability.AUTHOR_STRATEGY` but no
    `authoring_context` was supplied -- a dedicated fail-closed error
    (design-slice4b-i.md § "The context-injection seam", Open Question
    resolved: a dedicated error, not a reused `factory.ConfigError`), so
    a research server wired without its authoring context refuses to
    construct rather than silently registering zero authoring tools."""


class VerificationContextMissingError(RuntimeError):
    """Raised by `RtbMcpServer.__init__` when the server's granted
    capabilities include `Capability.VERIFY_STRATEGY` or
    `Capability.MINT_CANDIDATE` but no `verification_context` was
    supplied -- a dedicated fail-closed error mirroring
    `AuthoringContextMissingError`, so a research server wired without
    its verification context refuses to construct rather than silently
    registering zero verify/mint tools."""


class _ToolDefinition(NamedTuple):
    tool: types.Tool
    handler: _ToolHandler


def _text_result(payload: object) -> list[types.TextContent]:
    """Wrap a JSON-serializable payload as a single MCP text content
    block, stamping the uniform `ok` success discriminator on the way
    out (`rtb.mcp.outcome.with_ok()` -- see that module for what `ok`
    means and why it is derived here rather than in each handler). This
    is the ONLY place this module builds a `TextContent`, so every
    payload it emits carries `ok`, including the ones built inside
    `dispatch()` itself."""
    return [types.TextContent(type="text", text=json.dumps(with_ok(payload), default=str))]


def _handle_read_account(
    connection: MT5Connection, arguments: dict[str, object]
) -> list[types.TextContent]:
    """Concrete read handler for `Capability.READ_ACCOUNT` — calls
    `mt5client.account.get_account_info()`. No other code path reaches
    this handler."""
    connection.ensure_connected()  # see "Lazy MT5 attach" in the module docstring
    info = account.get_account_info(connection)
    return _text_result(asdict(info))


def _parse_date(arguments: dict[str, object], key: str, default: datetime) -> datetime:
    value = arguments.get(key)
    if value is None:
        return default
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def _handle_read_history(
    connection: MT5Connection, arguments: dict[str, object]
) -> list[types.TextContent]:
    """Concrete read handler for `Capability.READ_HISTORY` — calls
    `mt5client.history.get_deals()` / `get_orders_history()`. Optional
    `date_from`/`date_to` ISO-8601 arguments; defaults to the Unix epoch
    (a fixed `datetime(1970, 1, 1)`, never `datetime.fromtimestamp(0)`,
    which raises `OSError` on Windows hosts in UTC-negative timezones)
    through now plus one day. The upper bound is padded by a day so a
    local-vs-broker timezone skew can never silently drop the most recent
    deals from an audit window."""
    connection.ensure_connected()  # see "Lazy MT5 attach" in the module docstring
    date_from = _parse_date(arguments, "date_from", datetime(1970, 1, 1))
    date_to = _parse_date(arguments, "date_to", datetime.now() + timedelta(days=1))
    deals = history.get_deals(connection, date_from, date_to)
    orders = history.get_orders_history(connection, date_from, date_to)
    return _text_result(
        {
            "deals": [asdict(d) for d in deals],
            "orders": [asdict(o) for o in orders],
        }
    )


def _handle_read_market(
    connection: MT5Connection, arguments: dict[str, object]
) -> list[types.TextContent]:
    """Concrete read handler for `Capability.READ_MARKET` — calls
    `mt5client.market.list_symbols()`, `list_open_positions()`, and
    `list_open_orders()`. A read-only market/positions snapshot."""
    connection.ensure_connected()  # see "Lazy MT5 attach" in the module docstring
    return _text_result(
        {
            "symbols": market.list_symbols(connection),
            "open_positions": [asdict(p) for p in market.list_open_positions(connection)],
            "open_orders": [asdict(o) for o in market.list_open_orders(connection)],
        }
    )


def _current_library_context(
    live_session: LiveResearchSessionRef[LiveResearchSession],
) -> Callable[[], StrategyLibraryContext | None]:
    """Bind the library registration tool to the CURRENT live session bundle.

    A function returning the accessor, rather than an inline lambda assigned in
    `__init__`: the returned callable is invoked per DISPATCH, so an open
    research session that switches campaign through its own `bind_campaign`
    tool is immediately publishing against the new campaign. `None` is a
    truthful answer (a bundle assembled without a library context), and the
    adapter turns it into a structured refusal.
    """
    return lambda: live_session.current().strategy_library_context


def _injected_library_context(
    context: StrategyLibraryContext,
) -> Callable[[], StrategyLibraryContext | None]:
    """Bind the tool to a context injected for a NON-live composition."""
    return lambda: context


def _declaration_only_handler(capability_name: str) -> _ToolHandler:
    """Build the declaration-only handler for a research-analysis
    capability (`COMPILE`/`BACKTEST`/`OPTIMIZE`).

    Returns a fixed "not implemented" result — it never calls any
    compiler, tester, or optimizer, and never touches `connection` or
    `connection.api`.

    NOT unfinished wiring, and NOT a Phase-1 leftover awaiting a later
    phase — read this before "finishing" it. The compiler, tester, and
    optimizer engines all EXIST and are wired; they are simply not
    reachable through MCP, and that is the architecture:

    - Execution lives in `rtb.tester.compile.compile_ea()`,
      `rtb.tester.backtest.run_backtest()`, and `rtb.optimization`,
      driven state-by-state by `rtb.orchestrator.driver.
      run_candidate_pipeline()`. System A is an UNATTENDED factory; its
      execution surface is that driver, not an operator-driven tool
      protocol. Routing the same engines through an interactive MCP verb
      would create a second, unsupervised entry point into the campaign
      state machine that bypasses the driver's gate chain.
    - The design-scoped compile/backtest activities that DO belong to an
      operator are already on this MCP surface, under a different
      capability: `compile_project`/`run_smoke`/`run_semantic`
      (`Capability.VERIFY_STRATEGY`, `rtb.mcp.verification`). Change
      `rtb-flow-generation-front` considered and REJECTED overloading
      these three members to carry them — see
      `openspec/changes/archive/2026-07-27-rtb-flow-generation-front/
      design-slice4b-ii.md` § "Why NOT wire the existing placeholders":
      no 1:1 fit exists (`run_static_checks` has no compile/backtest/
      optimize semantics, `BACKTEST` would have to fan out to two tools,
      `OPTIMIZE` maps to nothing), and the two registration paths
      (one-capability-to-one-static-tool here vs. one-capability-to-many
      through the per-server factory seam) would be conflated.

    The members therefore stay REGISTERED and INERT. Registration is
    required, not optional: spec `terminal-permissions`, requirement
    "`research` Mode Declares Compile/Backtest/Optimize, No Execution",
    scenario "research_01 has no trade tool" asserts these three tools
    are present in a `research` registry. Deleting them fails that
    scenario and needs a spec delta, not a code cleanup.
    """

    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection, arguments  # unused: this handler never executes anything
        return _text_result(
            {
                "status": "not_implemented",
                "message": (
                    f"{capability_name} is a permission declaration only and is not "
                    "implemented as an MCP tool, by design. The engine exists but is "
                    "not exposed here: research compile/backtest/optimize execution "
                    "runs through rtb.orchestrator.driver.run_candidate_pipeline() "
                    "over rtb.tester / rtb.optimization. For operator-driven, "
                    "design-scoped compilation and test runs use the "
                    "VERIFY_STRATEGY tools (compile_project / run_smoke / "
                    "run_semantic)."
                ),
            }
        )

    return _handler


# Capability -> (tool definition), built ONCE at import time. This is the
# ONLY table `RtbMcpServer` consults to turn a granted `Capability` into a
# registered tool + handler. There is no other registration path. Wrapped
# in `MappingProxyType` (mirroring `MODE_CAPABILITIES`) so this read-only
# registry cannot be mutated in place at runtime — a future wiring mistake
# that tried `_CAPABILITY_TOOL_DEFINITIONS[x] = ...` fails loudly with
# `TypeError` instead of silently altering the registered tool set.
_CAPABILITY_TOOL_DEFINITIONS: MappingProxyType[Capability, _ToolDefinition] = MappingProxyType({
    Capability.READ_ACCOUNT: _ToolDefinition(
        tool=types.Tool(
            name="read_account",
            description=(
                "Read the connected terminal's current account info (read-only)."
                + OK_CONTRACT_NOTE
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        handler=_handle_read_account,
    ),
    Capability.READ_HISTORY: _ToolDefinition(
        tool=types.Tool(
            name="read_history",
            description=(
                "Read closed-deal and historical-order records for a date range (read-only)."
                + OK_CONTRACT_NOTE
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "date_from": {"type": "string", "format": "date-time"},
                    "date_to": {"type": "string", "format": "date-time"},
                },
            },
        ),
        handler=_handle_read_history,
    ),
    Capability.READ_MARKET: _ToolDefinition(
        tool=types.Tool(
            name="read_market",
            description=(
                "Read tradable symbols, open positions, and open orders (read-only snapshot)."
                + OK_CONTRACT_NOTE
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        handler=_handle_read_market,
    ),
    Capability.COMPILE: _ToolDefinition(
        tool=types.Tool(
            name="compile",
            description=(
                "Permission declaration only — not implemented as an MCP tool by "
                "design. Research compilation runs through rtb.orchestrator.driver; "
                "for design-scoped compilation use compile_project."
                + OK_CONTRACT_NOTE
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        handler=_declaration_only_handler("compile"),
    ),
    Capability.BACKTEST: _ToolDefinition(
        tool=types.Tool(
            name="backtest",
            description=(
                "Permission declaration only — not implemented as an MCP tool by "
                "design. Research backtests run through rtb.orchestrator.driver; "
                "for design-scoped test runs use run_smoke / run_semantic."
                + OK_CONTRACT_NOTE
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        handler=_declaration_only_handler("backtest"),
    ),
    Capability.OPTIMIZE: _ToolDefinition(
        tool=types.Tool(
            name="optimize",
            description=(
                "Permission declaration only — not implemented as an MCP tool by "
                "design. Research optimization runs through rtb.orchestrator.driver "
                "over rtb.optimization; there is no design-scoped equivalent."
                + OK_CONTRACT_NOTE
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        handler=_declaration_only_handler("optimize"),
    ),
})


class RtbMcpServer:
    """MCP server skeleton for one terminal.

    Registers exactly one tool per `Capability` present in
    `build_toolset(cfg).capabilities` — nothing more, nothing derived
    from anywhere else. A terminal whose mode grants only read
    capabilities (`audit_readonly`) ends up with only read tools
    registered; there is no trade `Capability` member in this codebase,
    so no trade tool can ever be registered for any mode.
    """

    def __init__(
        self,
        cfg: TerminalConfig,
        connection: MT5Connection,
        *,
        authoring_context: AuthoringContext | None = None,
        request_context: ResearchRequestContext | None = None,
        verification_context: VerificationContext | None = None,
        strategy_library_context: StrategyLibraryContext | None = None,
        research_workflow_context: ResearchWorkflowContext | None = None,
        professional_claim_recovery_context: ProfessionalClaimRecoveryContext | None = None,
        live_session: LiveResearchSessionRef[LiveResearchSession] | None = None,
        prior_sources_path: Path | None = None,
        prior_sources_repo_root: Path | None = None,
        operational_db_path: Path | None = None,
    ) -> None:
        self._cfg = cfg
        self._connection = connection
        self._live_session = live_session
        toolset = build_toolset(cfg)

        unbound_research = live_session is not None and live_session.current() is None
        if (
            toolset.has(Capability.AUTHOR_STRATEGY)
            and authoring_context is None
            and not unbound_research
        ):
            raise AuthoringContextMissingError(
                f"terminal {cfg.id!r} (mode {cfg.mode!r}) is granted AUTHOR_STRATEGY, but no "
                "authoring_context was supplied; refusing to construct a server that would "
                "silently drop its authoring tools."
            )

        if (
            toolset.has(Capability.VERIFY_STRATEGY) or toolset.has(Capability.MINT_CANDIDATE)
        ) and verification_context is None and not unbound_research:
            raise VerificationContextMissingError(
                f"terminal {cfg.id!r} (mode {cfg.mode!r}) is granted VERIFY_STRATEGY and/or "
                "MINT_CANDIDATE, but no verification_context was supplied; refusing to "
                "construct a server that would silently drop its verify/mint tools."
            )

        if (
            toolset.has(Capability.RESEARCH_WORKFLOW_READ)
            or toolset.has(Capability.RESEARCH_WORKFLOW_WRITE)
        ) and research_workflow_context is None:
            if authoring_context is None:
                raise ResearchWorkflowContextMissingError(
                    "research workflow capabilities require their shared context"
                )
            research_workflow_context = ResearchWorkflowContext(
                conn=authoring_context.workspace.conn,
                now_fn=authoring_context.now_fn,
            )

        workflow_definitions = build_research_workflow_tool_definitions(research_workflow_context)
        if live_session is not None:
            current_authoring_context = lambda: live_session.current().authoring_context  # noqa: E731
            current_request_context = lambda: live_session.current().request_context  # noqa: E731
            current_verification_context = lambda: live_session.current().verification_context  # noqa: E731
            # Read from the LIVE bundle, never captured once: an open session that
            # switches campaign through its own `bind_campaign` tool publishes a
            # new `LiveResearchSession`, and the library tool must record against
            # the campaign that is current at DISPATCH, not the one at startup.
            current_strategy_library_context = _current_library_context(live_session)
        else:
            current_authoring_context = lambda: authoring_context  # type: ignore[return-value]  # noqa: E731
            current_request_context = lambda: request_context  # type: ignore[return-value]  # noqa: E731
            current_verification_context = lambda: verification_context  # type: ignore[return-value]  # noqa: E731
            # An explicitly injected context is the non-live composition's whole
            # library authority; with none, the tool is simply NOT registered --
            # visible in `tool_names` rather than silently inert, and impossible in
            # `audit_readonly`, which is never granted `AUTHOR_STRATEGY`.
            current_strategy_library_context = (
                None
                if strategy_library_context is None
                else _injected_library_context(strategy_library_context)
            )
        def require_bound(handler: _ToolHandler) -> _ToolHandler:
            def refusing_handler(
                connection: MT5Connection, arguments: dict[str, object]
            ) -> list[types.TextContent]:
                if live_session is not None and live_session.current() is None:
                    return _text_result({
                        "status": "error",
                        "error": "CampaignBindingError",
                        "message": "bind_campaign must succeed before campaign-dependent work",
                    })
                return handler(connection, arguments)
            return refusing_handler

        tool_definitions: dict[str, _ToolDefinition] = {}
        for capability in toolset.capabilities:
            if capability is Capability.AUTHOR_STRATEGY:
                # The resolver is first called by handlers while dispatch owns its lock.
                prior_attempts_workspace = (
                    authoring_context.workspace
                    if authoring_context is not None
                    else AuthoringWorkspace(
                        research_workflow_context.conn,
                        research_workflow_context.session_infrastructure.workspace_root,
                        research_workflow_context.session_infrastructure.kernel_root,
                    )
                )
                for definition in build_authoring_tool_definitions(
                    current_authoring_context,
                    prior_attempts_workspace=prior_attempts_workspace,
                    sources_path=prior_sources_path,
                    repo_root=prior_sources_repo_root,
                    operational_db_path=operational_db_path,
                ):
                    tool_definitions[definition.tool.name] = _ToolDefinition(
                        definition.tool, require_bound(definition.handler)
                    )
                if current_strategy_library_context is not None:
                    for definition in build_strategy_library_tool_definitions(
                        current_strategy_library_context
                    ):
                        tool_definitions[definition.tool.name] = _ToolDefinition(
                            definition.tool, require_bound(definition.handler)
                        )
                if live_session is not None:
                    request_resolver = current_request_context
                else:
                    resolved_request_context = request_context or ResearchRequestContext(
                        conn=authoring_context.workspace.conn,  # type: ignore[union-attr]
                        now_fn=authoring_context.now_fn,  # type: ignore[union-attr]
                        campaign=authoring_context.campaign,  # type: ignore[union-attr]
                    )
                    request_resolver = resolved_request_context
                for definition in build_request_tool_definitions(request_resolver):
                    tool_definitions[definition.tool.name] = _ToolDefinition(
                        definition.tool, require_bound(definition.handler)
                    )
                continue
            if capability is Capability.VERIFY_STRATEGY:
                for definition in (
                    *build_verify_tool_definitions(current_verification_context),
                    *build_post_mint_validation_tool_definitions(current_verification_context),
                ):
                    tool_definitions[definition.tool.name] = _ToolDefinition(
                        definition.tool, require_bound(definition.handler)
                    )
                continue
            if capability is Capability.MINT_CANDIDATE:
                for definition in build_mint_tool_definitions(current_verification_context):
                    tool_definitions[definition.tool.name] = _ToolDefinition(
                        definition.tool, require_bound(definition.handler)
                    )
                continue
            if capability is Capability.UNATTENDED_MISSION:
                if authoring_context is None and research_workflow_context is None:
                    raise AuthoringContextMissingError(
                        "unattended mission tools require research database authority"
                    )
                mission_conn = (
                    authoring_context.workspace.conn
                    if authoring_context is not None
                    else research_workflow_context.conn
                )
                mission_now = (
                    authoring_context.now_fn
                    if authoring_context is not None
                    else research_workflow_context.now_fn
                )
                for tool, handler in mission_tool_definitions(mission_conn, mission_now):
                    tool_definitions[tool.name] = _ToolDefinition(tool, handler)
                continue
            if capability in {
                Capability.RESEARCH_WORKFLOW_READ, Capability.RESEARCH_WORKFLOW_WRITE,
            }:
                definitions = (
                    workflow_definitions[:1]
                    if capability is Capability.RESEARCH_WORKFLOW_READ
                    else workflow_definitions[1:]
                )
                for definition in definitions:
                    if unbound_research and definition.tool.name == "create_campaign":
                        continue
                    handler = definition.handler
                    if unbound_research and definition.tool.name not in {
                        "list_selectable_execution_profiles", "bind_campaign",
                    }:
                        handler = require_bound(handler)  # type: ignore[arg-type]
                    tool_definitions[definition.tool.name] = _ToolDefinition(
                        definition.tool, handler  # type: ignore[arg-type]
                    )
                continue
            definition = _CAPABILITY_TOOL_DEFINITIONS[capability]
            tool_definitions[definition.tool.name] = definition
        if (
                professional_claim_recovery_context is not None
                and toolset.has(Capability.RESEARCH_WORKFLOW_WRITE)
            ):
            tool, handler = build_professional_claim_recovery_tool(
                professional_claim_recovery_context
            )
            tool_definitions[tool.name] = _ToolDefinition(tool, require_bound(handler))
        self._tool_definitions: dict[str, _ToolDefinition] = tool_definitions
        self._dispatch_lock = threading.Lock()

        self._mcp_server: Server = Server(name=f"rtb-mcp-{cfg.id}")
        self._register_handlers()

    @property
    def tool_names(self) -> frozenset[str]:
        """The exact set of tool names registered for this terminal —
        derived only from its granted `Capability` set."""
        return frozenset(self._tool_definitions)

    @property
    def mcp_server(self) -> Server:
        """The underlying low-level `mcp` SDK server instance, wired via
        `list_tools()`/`call_tool()` to this server's closed dispatch
        table."""
        return self._mcp_server

    def dispatch(
        self, name: str, arguments: Mapping[str, object] | None = None
    ) -> list[types.TextContent]:
        """Explicit, closed dispatch: look up `name` in the tool
        definitions built from THIS server's own toolset and call its
        hand-written handler.

        Raises `ToolNotFoundError` for any name not present in
        `self._tool_definitions` — including every trade-like name
        (`place_order`, `order_send`, `buy`, `sell`, ...), because no
        trade `Capability`/handler exists anywhere to have been
        registered. This method NEVER forwards `name` through a generic
        attribute-lookup builtin to `self._connection`'s API object or
        any other object; every reachable branch is a named function
        chosen from a fixed dict.
        """
        definition = self._tool_definitions.get(name)
        if definition is None:
            raise ToolNotFoundError(f"tool not found: {name!r}")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            # `__name__`, not a duplicated literal: see InvalidArgumentsError's
            # docstring. The wire format is unchanged; the coupling is what is new.
            return _text_result({
                "status": "error", "error": InvalidArgumentsError.__name__,
                "message": "arguments must be a mapping",
            })
        with self._dispatch_lock:
            return definition.handler(self._connection, dict(arguments))

    def _register_handlers(self) -> None:
        tool_definitions = self._tool_definitions

        @self._mcp_server.list_tools()
        async def _list_tools() -> list[types.Tool]:
            return [definition.tool for definition in tool_definitions.values()]

        @self._mcp_server.call_tool()
        async def _call_tool(name: str, arguments: dict[str, object]) -> list[types.TextContent]:
            return await asyncio.to_thread(self.dispatch, name, arguments)
