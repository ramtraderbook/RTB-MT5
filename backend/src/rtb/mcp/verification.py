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
"...", "ok": false}` result -- no raw exception ever crosses the MCP
tool boundary, and no partial success is ever returned. (`ok` is the
uniform success discriminator every payload from this module carries;
`_text_result()` stamps it, `rtb.mcp.outcome` defines it. Note what it
means for the two NEGATIVE-but-not-erroneous outcomes here:
`compile_project`'s `"ok_false"` and `freeze_and_mint`'s `"rejected"`
are both `ok: false` -- neither produced an artifact or a candidate --
while a REFUTED `run_semantic` is `ok: true`, because producing a
verdict is what that tool exists to do.) A missing required `arguments`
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

`_make_freeze_and_mint_handler` ALSO enforces the launcher's campaign
binding (change `mcp-campaign-bound-window`): the supplied
`campaign_id` MUST name `ctx.campaign`, the single campaign
`python -m rtb.mcp --campaign-id` resolved at startup and validated the
`--from-date`/`--to-date` evidence window against. The check runs
BEFORE the delegated call, so a mismatch spends no backtest and mints
nothing, and `rtb.mcp.campaign_binding.CampaignBindingError` gets its
OWN `except` clause rather than riding an unrelated one -- see that
module's docstring for why the startup window check is worth nothing
without it.

AND ALL FIVE HANDLERS enforce the other half of that binding (change
`mcp-bind-iteration-tools`): the DESIGN named by `design_id` must itself
be registered under the bound campaign
(`rtb.mcp.campaign_binding.require_bound_design()`, resolved server-side
from the design's own row -- no tool argument was widened). The four
VERIFY tools carry no `campaign_id` at all, so this is the ONLY campaign
check they can have, and without it an A-bound server could run
`run_smoke`/`run_semantic` over a design registered under B and show B's
out-of-sample behaviour to the iteration loop. `freeze_and_mint` gets it
too, on top of its `campaign_id` argument check: that argument can be
perfectly honest (naming A) while `design_id` names a B design, and
`freeze_and_mint()` spends a fresh diagnostic backtest before
`mint_generated_candidate()`'s own independent design-campaign check
ever runs. All five refusals precede every compile, backtest and
workspace read in the delegated path.

Nothing in this module issues an MT5 trade-mutation call; the whole-tree
structural source scan
(`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
covers this file like every other file under `backend/src/rtb`."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import NamedTuple

from mcp import types
from pydantic import ValidationError

from rtb.campaign.errors import CampaignError
from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.campaign.manifest import hash_ea_source
from rtb.flow.errors import FlowError
from rtb.flow.models import StrategyDesign
from rtb.flow.verification import (
    PublicationSink,
    SmokeEvidenceSink,
    VerificationDeps,
    VerificationWorkspace,
    _hash_ex5,
    _read_compile_receipt,
    _resolve_artifact_paths,
    freeze_and_mint,
    verify_compile,
    verify_semantic,
    verify_smoke,
    verify_static,
    with_target_owned_magic,
)
from rtb.identifiers import validate_identifier
from rtb.mcp.campaign_binding import (
    BoundCampaign,
    CampaignBindingError,
    require_bound_design,
)
from rtb.mcp.outcome import OK_CONTRACT_NOTE, with_ok
from rtb.mcp.sqlite_errors import is_expected_sqlite_error
from rtb.mt5client.connection import MT5Connection
from rtb.storage.campaigns import Campaign
from rtb.storage.errors import StorageError
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import (
    StrategyLibraryConflictError,
    StrategyLibraryIntegrityError,
    StrategyLibraryPendingReuseRepository,
)
from rtb.strategy_library.materialization import (
    StrategyMagicBindingRefusedError,
    StrategyMagicBindingUnknownDesignError,
    StrategyReuseMagicAuthority,
)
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
    the ONLY two effects this slice introduces at the adapter boundary.

    `campaign` (change `mcp-campaign-bound-window`) is the ONE campaign
    `freeze_and_mint` may mint into -- resolved by the launcher from its
    REQUIRED `--campaign-id` flag, which is also what the
    `--from-date`/`--to-date` window driving `deps.smoke_fn` /
    `deps.diagnostic_backtest_fn` was validated against. REQUIRED rather
    than defaulted, for the same reason as `AuthoringContext.campaign`:
    an optional binding is a binding a future composition root can
    silently forget, leaving the check present but inert.

    The four VERIFY tools still take no `campaign_id` argument -- but as
    of change `mcp-bind-iteration-tools` this field DOES govern them:
    each resolves its `design_id`'s own stored campaign and refuses when
    it is not this one. (That sentence used to read "nothing in this
    field's presence changes their behaviour", which was true then and
    is not now.)

    `publication_sink` (feature `reusable-strategy-library`, work unit
    T2) is the OPTIONAL post-mint projection `freeze_and_mint()` calls
    once its candidate row has committed. It is injected rather than
    imported because `rtb.flow` must never import
    `rtb.strategy_library` -- the dependency points one way, and the
    `Protocol` in `rtb.flow.verification` is the seam. `None` (the
    default) leaves the mint payload byte-for-byte what it was before
    the hook existed; the research composition root supplies a real one
    through `rtb.mcp.session.build_live_research_session()`. A sink that
    fails does NOT fail the mint: `freeze_and_mint()` returns the
    projection's outcome BESIDE the native result.

    `smoke_evidence_sink` (work unit T3.1) is the OPTIONAL native
    smoke-evidence seam, on the same terms and for the same one-way
    dependency: `verify_smoke()` builds the observation from the
    `SmokeReport` its own injected seam returned plus the digests it took
    on both sides of the run and hands it here. THERE IS NO ARGUMENT ON
    ANY TOOL THAT CAN CARRY ONE -- no verdict, no digest, no path -- so a
    caller-declared smoke PASS has no representation. With `None` the
    `run_smoke` payload is exactly what it was before this seam existed,
    which is what a composition that has no library context gets.
    """

    workspace: VerificationWorkspace
    deps: VerificationDeps
    now_fn: Callable[[], str]
    usage_fn: Callable[[Campaign, StrategyDesign, CampaignUsageInputs], CampaignUsage]
    campaign: BoundCampaign
    publication_sink: PublicationSink | None = None
    smoke_evidence_sink: SmokeEvidenceSink | None = None


def _text_result(payload: object) -> list[types.TextContent]:
    """The ONE place this module builds a `TextContent`, and therefore
    the choke point where the uniform `ok` success discriminator is
    stamped (`rtb.mcp.outcome.with_ok()` -- see that module for what
    `ok` means and why it is derived from `status` rather than written
    by each handler).

    `verify_compile()` already returns its OWN `ok` key; `with_ok()`
    leaves an existing one untouched rather than recomputing over it.
    The derivation agrees with it on both branches (`status: "ok"` ->
    `True`, `status: "ok_false"` -> `False`), which is pinned by a test
    rather than assumed."""
    return [types.TextContent(type="text", text=json.dumps(with_ok(payload), default=str))]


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


def _require_arguments(arguments: dict[str, object], names: tuple[str, ...]) -> None:
    """Raise `KeyError(name)` for the FIRST of `names` absent from
    `arguments`, so presence is established before anything else in a
    handler runs. Structurally identical to
    `rtb.mcp.authoring._require_arguments` -- duplicated per module for
    the same reason `_text_result`/`_error_result`/
    `_missing_argument_result` already are here, and that module's copy
    carries the full reasoning.

    In short: the campaign-binding check must run before the delegated
    call, and reading `arguments["campaign_id"]` there moved that one key
    ahead of every other required argument in evaluation order -- so a
    call that both named the wrong campaign and omitted, say,
    `design_id` reported the binding refusal and hid the missing
    argument. A diagnostic-quality regression, not a correctness one:
    both answers describe a genuinely malformed call. Raising `KeyError`
    keeps the existing `_missing_argument_result()` envelope rather than
    introducing a second shape for the same problem."""
    for name in names:
        if name not in arguments:
            raise KeyError(name)


def _require_bound_design(ctx: VerificationContext, design_id: object) -> None:
    """Refuse a `design_id` whose own `strategy_designs` row belongs to a
    campaign other than the one this server is bound to (change
    `mcp-bind-iteration-tools`) -- see `rtb.mcp.campaign_binding.
    require_bound_design()` for what it refuses, what it deliberately
    lets fall through, and the out-of-sample residual it closes.

    Mirrors `rtb.mcp.authoring._require_bound_design` exactly, duplicated
    per module for the same reason `_text_result`/`_error_result`/
    `_require_arguments` already are."""
    require_bound_design(ctx.workspace.conn, ctx.campaign, design_id)


def _require_no_pending_library_reuse(ctx: VerificationContext, design_id: object) -> None:
    """Refuse every verify/mint tool while a reuse write-ahead marker is pending."""
    if not isinstance(design_id, str):
        raise ValueError("design_id must be a string")
    row = ctx.workspace.conn.execute(
        "SELECT 1 FROM strategy_designs WHERE design_id=?", (design_id,)
    ).fetchone()
    if row is not None:
        try:
            StrategyLibraryPendingReuseRepository(
                ctx.workspace.conn
            ).require_no_unresolved_reuse_marker(design_id)
        except (StrategyLibraryConflictError, StrategyLibraryIntegrityError) as exc:
            raise StrategyMagicBindingRefusedError(str(exc)) from exc


def _reserve_mission_model1_dispatch(
    ctx: VerificationContext,
    arguments: dict[str, object],
    *,
    operation: str,
) -> None:
    """Reserve a mission-bound authoring tester dispatch before its seam.

    The campaign binding is the authority boundary: legacy campaigns have no
    row and remain unbounded, while a bound campaign requires caller-supplied
    mission/idempotency identity.  The intent includes the fresh compile
    receipt's source and binary hashes, so an edited source or replacement
    binary cannot replay a reservation made for earlier authored bytes. A fresh
    reservation proceeds and legacy unbounded missions remain compatible, but an
    exact durable replay is refused before the tester seam so uncertain work
    cannot be dispatched twice against one ledger unit.
    """
    row = ctx.workspace.conn.execute(
        "SELECT mission_id FROM unattended_mission_campaign_bindings WHERE campaign_id=?",
        (ctx.campaign.row_id,),
    ).fetchone()
    if row is None:
        return
    mission_id = arguments.get("mission_id")
    idempotency_key = arguments.get("idempotency_key")
    if not isinstance(mission_id, str) or not mission_id:
        raise ValueError("mission-bound tester dispatch requires mission_id")
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise ValueError("mission-bound tester dispatch requires idempotency_key")
    if mission_id != row[0]:
        raise ValueError("mission_id does not match the campaign mission binding")
    design_id = arguments["design_id"]
    if not isinstance(design_id, str):
        raise ValueError("design_id must be a string")
    record = StrategyDesignRepository(ctx.workspace.conn).get(design_id)
    if record is None:
        raise ValueError("design_id is not registered")
    design = StrategyDesign.model_validate_json(record.design_json)
    mq5_path, ex5_path, design_root = _resolve_artifact_paths(
        ctx.workspace.workspace_root, design_id, design.strategy_id
    )
    receipt = _read_compile_receipt(design_root, design_id, design.strategy_id)
    source_sha256 = hash_ea_source(mq5_path)
    ex5_sha256 = _hash_ex5(ex5_path)
    if receipt["source_sha256"] != source_sha256 or receipt["ex5_sha256"] != ex5_sha256:
        raise ValueError("trusted compile receipt does not match the current source and binary")
    intent = hashlib.sha256(
        json.dumps(
            {
                "campaign_id": ctx.campaign.public_id,
                "design_id": design_id,
                "ex5_sha256": ex5_sha256,
                "operation": operation,
                "source_sha256": source_sha256,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    reservation_id = hashlib.sha256(
        f"mcp-authoring-model1-v1:{mission_id}:{idempotency_key}".encode()
    ).hexdigest()
    from rtb.mission import MissionCoordinator, MissionExecutionBudgetKind

    reservation = MissionCoordinator(ctx.workspace.conn).reserve_execution_budget(
        mission_id,
        reservation_id=reservation_id,
        kind=MissionExecutionBudgetKind.MODEL1,
        logical_subject=(
            f"operation={operation};campaign={ctx.campaign.public_id};design={design_id};"
            f"idempotency_key={idempotency_key}"
        ),
        intent_sha256=intent,
    )
    if reservation.replayed:
        raise ValueError(
            "mission execution budget reservation replayed; refusing duplicate tester dispatch"
        )


def _with_mission_model1_reservation(
    ctx: VerificationContext,
    arguments: dict[str, object],
    *,
    operation: str,
) -> VerificationDeps:
    """Wrap exactly one tester seam so preflight failures spend no capacity."""
    if operation == "run_smoke":
        def smoke(ex5_path, input_map):
            _reserve_mission_model1_dispatch(ctx, arguments, operation=operation)
            return ctx.deps.smoke_fn(ex5_path, input_map)

        return replace(ctx.deps, smoke_fn=smoke)

    def diagnostic(ex5_path, input_map):
        _reserve_mission_model1_dispatch(ctx, arguments, operation=operation)
        return ctx.deps.diagnostic_backtest_fn(ex5_path, input_map)

    return replace(ctx.deps, diagnostic_backtest_fn=diagnostic)


def _publication_sink(ctx: VerificationContext) -> PublicationSink | None:
    """The optional post-mint projection this bundle carries, if any.

    An ordinary attribute read in production -- `VerificationContext` declares
    the field. The `except AttributeError` is narrow and deliberate: this field
    was added to a context that some compositions supply as an
    attribute-compatible STAND-IN rather than as the dataclass itself (a host
    embedding the adapter, or a test double modelling rebind routing). For those,
    "no sink" is the truthful answer, because the projection is optional by
    contract and an absent one is a supported state rather than a fault. Nothing
    else about the context is read this way: every other field is required, and a
    missing one SHOULD raise.
    """
    try:
        return ctx.publication_sink
    except AttributeError:
        return None


def _with_target_owned_magic(
    ctx: VerificationContext, deps: VerificationDeps, design_id: object
) -> VerificationDeps:
    """Bind the TARGET's own strategy magic to every authoring dispatch (T4b/2).

    WHERE THE IDENTITY COMES FROM. A reused library version's target design owns
    a native `strategies` row -- its `(strategy_id, version)` identity and the
    globally unique `magic_number` that row allocates -- provisioned at
    materialization time, BEFORE any of these dispatches. This is the boundary
    that makes that identity the one that actually runs: the map every tester
    seam receives gains `InpMagicNumber`, so a reused candidate never spends an
    authoring evaluation under the retained source's own compiled default.

    RESOLVED BEFORE ANYTHING RUNS, deliberately: the authority is asked here, in
    the handler, rather than from inside a seam. A design this database does not
    treat as a reuse answers `None` and `deps` is returned UNCHANGED, so the
    ordinary authored path is byte-identical to what it was. A provisioned reuse
    whose identity row is missing, whose recorded magic differs, or whose
    symbol/timeframe is not the one its reuse link was recorded against RAISES --
    and because that happens before `verify_smoke`/`verify_semantic`/
    `freeze_and_mint` is even called, no backtest is spent and no evidence claim
    or candidate is written.

    BUILT FROM THE SESSION'S OWN DATABASE -- the store the reuse link rows live
    in -- so no tool argument can name anything about it.
    """
    if not isinstance(design_id, str) or not design_id:
        raise ValueError("design_id must be a string")
    connection = ctx.workspace.conn
    if not isinstance(connection, sqlite3.Connection):
        # A composition that supplies an attribute-compatible STAND-IN context
        # rather than the dataclass itself (a host embedding the adapter, or a
        # test double modelling rebind routing) has no reusable library to
        # consult, and "no binding" is the truthful answer for it -- the same
        # narrow tolerance `_publication_sink()` and `_smoke_evidence_sink()`
        # apply, and for the same reason. A REAL connection is always a
        # `sqlite3.Connection`, so the only thing this can skip is a stand-in.
        return deps
    try:
        magic = StrategyReuseMagicAuthority(connection)(design_id)
    except StrategyMagicBindingUnknownDesignError:
        # A DESIGN THIS DATABASE DOES NOT HOLD HAS NO REUSE TO BIND, and the
        # sharper answer for it belongs to the design-keyed tool that is about
        # to run -- `DesignNotFoundError`, or the bind refusal. Answering here
        # with this library's own vocabulary would replace that diagnostic.
        return deps
    if magic is None:
        return deps

    def smoke(ex5_path, input_map):
        return deps.smoke_fn(ex5_path, with_target_owned_magic(input_map, magic))

    def diagnostic(ex5_path, input_map):
        return deps.diagnostic_backtest_fn(ex5_path, with_target_owned_magic(input_map, magic))

    return replace(deps, smoke_fn=smoke, diagnostic_backtest_fn=diagnostic)


def _smoke_evidence_sink(ctx: VerificationContext) -> SmokeEvidenceSink | None:
    """The optional native smoke-evidence seam this bundle carries, if any.

    An ordinary attribute read in production -- `VerificationContext` declares
    the field. The narrow `except AttributeError` mirrors `_publication_sink()`
    and exists for the identical case: a composition that supplies an
    attribute-compatible STAND-IN context rather than the dataclass itself. For
    those, "no sink" is the truthful answer, because the seam is optional by
    contract -- a server with no library context records no evidence and changes
    nothing about the smoke run it still performs.
    """
    try:
        return ctx.smoke_evidence_sink
    except AttributeError:
        return None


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


def _make_compile_handler(
    current_session: Callable[[], VerificationContext],
) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection  # verify/mint handlers never touch the MT5 connection
        ctx = current_session()
        try:
            # PRESENCE first, then the campaign binding, both BEFORE
            # the delegated call. With a single required argument the
            # presence check changes no outcome -- the binding check's
            # own `arguments["design_id"]` would raise the same
            # `KeyError` -- but it is spelled out so the ordering
            # GUARANTEE is stated rather than left to hold by accident
            # of there being only one key today.
            _require_arguments(arguments, ("design_id",))
            _require_bound_design(ctx, arguments["design_id"])
            _require_no_pending_library_reuse(ctx, arguments["design_id"])
            result = verify_compile(ctx.workspace, ctx.deps, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except StrategyMagicBindingRefusedError as exc:
            return _error_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_static_handler(
    current_session: Callable[[], VerificationContext],
) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        try:
            # PRESENCE first, then the campaign binding, both BEFORE
            # the delegated call. With a single required argument the
            # presence check changes no outcome -- the binding check's
            # own `arguments["design_id"]` would raise the same
            # `KeyError` -- but it is spelled out so the ordering
            # GUARANTEE is stated rather than left to hold by accident
            # of there being only one key today.
            _require_arguments(arguments, ("design_id",))
            _require_bound_design(ctx, arguments["design_id"])
            _require_no_pending_library_reuse(ctx, arguments["design_id"])
            result = verify_static(ctx.workspace, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except StrategyMagicBindingRefusedError as exc:
            return _error_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


_SMOKE_ARGUMENTS: tuple[str, ...] = ("design_id", "mission_id", "idempotency_key")
"""Every key `run_smoke` accepts, and therefore every key a caller may send.

CLOSED ON PURPOSE. The tool observes a smoke run and persists what it observed;
its result is not an input. A caller that sends `passed`, `trades`,
`smoke_receipt_id`, `subject_ex5_sha256`, `source_sha256`, `evidence` or a path
is refused by NAME rather than silently ignored -- an ignored key would let a
caller believe its declared verdict had been recorded, which is exactly the
fabricated-qualification shape this feature exists to make unrepresentable.
"""


def _unexpected_smoke_argument_result(name: str) -> list[types.TextContent]:
    return _text_result(
        {
            "status": "error",
            "error": "UnexpectedArgumentError",
            "message": (
                f"unexpected argument {name!r}: run_smoke accepts "
                + ", ".join(_SMOKE_ARGUMENTS)
                + " -- never a declared verdict, a source or binary digest, or a path; the "
                "observed result is produced by the run itself"
            ),
        }
    )


def _make_smoke_handler(
    current_session: Callable[[], VerificationContext],
) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        try:
            # PRESENCE first, then the campaign binding, both BEFORE
            # the delegated call. With a single required argument the
            # presence check changes no outcome -- the binding check's
            # own `arguments["design_id"]` would raise the same
            # `KeyError` -- but it is spelled out so the ordering
            # GUARANTEE is stated rather than left to hold by accident
            # of there being only one key today.
            _require_arguments(arguments, ("design_id",))
            _require_bound_design(ctx, arguments["design_id"])
            _require_no_pending_library_reuse(ctx, arguments["design_id"])
            for name in arguments:
                if name not in _SMOKE_ARGUMENTS:
                    return _unexpected_smoke_argument_result(name)
            deps = _with_target_owned_magic(
                ctx,
                _with_mission_model1_reservation(ctx, arguments, operation="run_smoke"),
                arguments["design_id"],
            )
            result = verify_smoke(
                ctx.workspace,
                deps,
                design_id=arguments["design_id"],
                evidence_sink=_smoke_evidence_sink(ctx),
            )
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except StrategyMagicBindingRefusedError as exc:
            return _error_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_semantic_handler(
    current_session: Callable[[], VerificationContext],
) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        try:
            # PRESENCE first, then the campaign binding, both BEFORE
            # the delegated call. With a single required argument the
            # presence check changes no outcome -- the binding check's
            # own `arguments["design_id"]` would raise the same
            # `KeyError` -- but it is spelled out so the ordering
            # GUARANTEE is stated rather than left to hold by accident
            # of there being only one key today.
            _require_arguments(arguments, ("design_id",))
            _require_bound_design(ctx, arguments["design_id"])
            _require_no_pending_library_reuse(ctx, arguments["design_id"])
            deps = _with_target_owned_magic(
                ctx,
                _with_mission_model1_reservation(ctx, arguments, operation="run_semantic"),
                arguments["design_id"],
            )
            result = verify_semantic(ctx.workspace, deps, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except StrategyMagicBindingRefusedError as exc:
            return _error_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_freeze_and_mint_handler(
    current_session: Callable[[], VerificationContext],
) -> _VerificationToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        try:
            # PRESENCE first, in the same order the delegated call's own
            # kwargs read them -- so a missing argument is always
            # reported as a missing argument, never masked by the
            # binding refusal below (see `_require_arguments`).
            _require_arguments(
                arguments,
                (
                    "design_id",
                    "campaign_id",
                    "candidate_id",
                ),
            )
            # SHAPE of the id being MINTED, before anything runs. Only
            # `candidate_id` is checked here: `design_id` is not being
            # created by this call, it names a row that already exists
            # and was gated at `register_strategy_design`, so validating
            # it again would refuse every design registered before that
            # gate landed -- a read refusing data that is legitimately on
            # disk, which is the outage shape rather than the guard.
            #
            # Placed above the binding checks because it is the cheapest
            # refusal and the clearest diagnostic: a malformed
            # `candidate_id` has nothing to do with which campaign the
            # design belongs to, and reporting it as a binding failure
            # sends the reader to the wrong place.
            validate_identifier(arguments["candidate_id"], kind="candidate_id")
            # Agreement check SECOND, but still before `freeze_and_mint()`
            # runs a single thing -- that call re-compiles nothing but
            # DOES run a fresh diagnostic backtest and, on success,
            # writes a `candidates` row through the sole sanctioned
            # writer. A mismatch caught afterwards would already have
            # spent the backtest and possibly minted into the wrong
            # campaign. By this point all required keys are PRESENT --
            # that is all `_require_arguments()` establishes; a
            # present-but-null or wrongly-typed value passes it
            # untouched -- so a binding refusal here can no longer be
            # standing in for an omitted argument.
            ctx.campaign.require_public_id(arguments["campaign_id"])
            # And the DESIGN's own stored campaign, THIRD (change
            # `mcp-bind-iteration-tools`). Not redundant with the
            # argument check above, and not redundant with
            # `mint_generated_candidate()`'s own independent
            # design-campaign check either. `freeze_and_mint()` runs a
            # FRESH diagnostic backtest -- over this server's evidence
            # window -- and only then reaches the writer that refuses a
            # cross-campaign design. So a design registered under B,
            # named on an A-bound server (whose `campaign_id` argument
            # correctly says A), still got B's design run against a
            # window validated only against A's out-of-sample period,
            # with the evidence returned in the rejection payload. The
            # argument check cannot see that: the argument is honest.
            # The refusal has to key on the design.
            _require_bound_design(ctx, arguments["design_id"])
            _require_no_pending_library_reuse(ctx, arguments["design_id"])
            deps = _with_target_owned_magic(
                ctx,
                _with_mission_model1_reservation(
                    ctx, arguments, operation="freeze_and_mint"
                ),
                arguments["design_id"],
            )
            result = freeze_and_mint(
                ctx.workspace,
                deps,
                design_id=arguments["design_id"],
                campaign_id=arguments["campaign_id"],
                candidate_id=arguments["candidate_id"],
                now_utc=ctx.now_fn(),
                usage_fn=ctx.usage_fn,
                # Accepted as compatibility extras but never declared in the
                # tool schema and ignored by the production usage function.
                generation=arguments.get("generation"),
                complexity_score=arguments.get("complexity_score"),
                publication_sink=_publication_sink(ctx),
            )
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except StrategyMagicBindingRefusedError as exc:
            return _error_result(exc)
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
        ".ex5 artifact (research compile computation). A compiler-rejected source returns "
        "status \"ok_false\" with ok:false and no artifact -- that is a diagnosis, not a "
        "tool fault. NON-TRADE: reads/compiles a "
        "per-design workspace file, never a terminal/order-mutation surface. Refused for a "
        "design registered under a campaign other than the one this server was launched "
        "against (--campaign-id)."
        + OK_CONTRACT_NOTE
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
        "failing source: a failing source is ok:true with passed:false, because reporting the "
        "verdict IS this tool's job. Refused for a design registered under a campaign "
        "other than the one this server was launched against (--campaign-id)."
        + OK_CONTRACT_NOTE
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
        "Advisory triage, not a minting gate: a failing smoke run is ok:true with "
        "passed:false, because reporting the verdict IS this tool's job. The observed "
        "result is recorded by the run itself, bound to the source, the compiled binary "
        "and the fresh compile receipt it actually executed against -- no argument of "
        "this tool can declare a verdict, a digest or a path, and an unexpected argument "
        "is refused by name rather than ignored. Refused for a "
        "design registered under a campaign other than the one this server was launched "
        "against (--campaign-id) -- this run uses that campaign's evidence window."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design_id": {"type": "string"},
            "mission_id": {"type": "string"},
            "idempotency_key": {"type": "string"},
        },
        "required": ["design_id"],
    },
)

_SEMANTIC_TOOL = types.Tool(
    name="run_semantic",
    description=(
        "Run one diagnostic-mode backtest (research backtest computation) over a registered "
        "design's compiled artifact and evaluate the observed entry/exit evidence against its "
        "declared acceptance examples -- requires compile_project to have run first. A "
        "REFUTED/inconclusive outcome is ok:true -- the run happened and produced a verdict; "
        "read `outcome`, not `ok`, for the verdict itself. Refused for a design registered "
        "under a campaign other than the one this server was launched against "
        "(--campaign-id) -- this run uses that campaign's evidence window."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design_id": {"type": "string"},
            "mission_id": {"type": "string"},
            "idempotency_key": {"type": "string"},
        },
        "required": ["design_id"],
    },
)

_FREEZE_AND_MINT_TOOL = types.Tool(
    name="freeze_and_mint",
    description=(
        "Authoritatively re-validate a DRAFTED design's currently-authored entry/exit logic "
        "(a fresh static check plus a fresh diagnostic-mode research backtest -- never trusts "
        "a prior run_static_checks/run_semantic call), then mint a GENERATED candidate via the "
        "sole sanctioned candidate writer. campaign_id MUST be the campaign this server was "
        "launched against (--campaign-id); any other campaign is refused, and so is a design_id "
        "whose own registered campaign is a different one. Any rejection mints "
        "nothing and leaves the design DRAFTED (status \"rejected\", ok:false -- a refusal "
        "is not an error, but nothing was minted, so a caller must not proceed as if a "
        "candidate now exists). NON-TRADE: writes a candidates row via the "
        "golden-hardened state machine, never a terminal/order-mutation surface."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design_id": {"type": "string"},
            "campaign_id": {
                "type": "string",
                "description": (
                    "The campaign's PUBLIC text id. MUST name the campaign this server was "
                    "launched with (--campaign-id) -- the campaign whose out-of-sample "
                    "period the server's evidence window was validated against."
                ),
            },
            "candidate_id": {"type": "string"},
            "mission_id": {"type": "string"},
            "idempotency_key": {"type": "string"},
        },
        "required": ["design_id", "campaign_id", "candidate_id"],
    },
)


def build_verify_tool_definitions(
    ctx: VerificationContext | Callable[[], VerificationContext],
) -> tuple[_VerificationToolDefinition, ...]:
    """Build the four `VERIFY_STRATEGY` tool definitions -- schema +
    handler closure -- for one MCP server's `verification_context`."""
    current_session = ctx if callable(ctx) else lambda: ctx
    return (
        _VerificationToolDefinition(
            tool=_COMPILE_TOOL, handler=_map_database_error(_make_compile_handler(current_session))
        ),
        _VerificationToolDefinition(
            tool=_STATIC_TOOL, handler=_map_database_error(_make_static_handler(current_session))
        ),
        _VerificationToolDefinition(
            tool=_SMOKE_TOOL, handler=_map_database_error(_make_smoke_handler(current_session))
        ),
        _VerificationToolDefinition(
            tool=_SEMANTIC_TOOL,
            handler=_map_database_error(_make_semantic_handler(current_session))
        ),
    )


def build_mint_tool_definitions(
    ctx: VerificationContext | Callable[[], VerificationContext],
) -> tuple[_VerificationToolDefinition, ...]:
    """Build the single `MINT_CANDIDATE` tool definition -- schema +
    handler closure -- for one MCP server's `verification_context`."""
    current_session = ctx if callable(ctx) else lambda: ctx
    return (
        _VerificationToolDefinition(
            tool=_FREEZE_AND_MINT_TOOL,
            handler=_map_database_error(_make_freeze_and_mint_handler(current_session)),
        ),
    )
