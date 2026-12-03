"""MCP adapter for the `AUTHOR_STRATEGY` capability (change
`rtb-flow-generation-front`, Slice 4b-i-b, design-slice4b-i.md § "The
four authoring tools").

`AuthoringContext` is the ONLY place in this slice a wall clock is
introduced -- `now_fn` fills `created_at_utc` before delegating to the
pure `rtb.flow.authoring` functions, which stay clock-free (design-
slice4b-i.md § "The context-injection seam"). `build_authoring_tool_
definitions(ctx)` returns the five `register_strategy_design`/
`list_project_files`/`read_project_file`/`write_project_file`/
`check_prior_attempts` tool definitions (the fifth added by change
`rtb-flow-generation-front`, Slice 5, design-slice5.md § 6.3 -- still
under this SAME `AUTHOR_STRATEGY` capability, no new `Capability`
member) -- schemas plus handler closures shaped
`(connection, arguments) -> list[TextContent]` that NEVER reference
`connection` (explicit attribute access only: `ctx.workspace.conn`,
`.workspace_root`, `.kernel_root`, `ctx.now_fn()` -- no dynamic-
attribute-lookup builtin, no callable-object attribute-getter from the
standard `operator` module), mirroring `rtb.mcp.server`'s own
declaration-only handlers' discipline of ignoring the MT5 connection
entirely.

Every `FlowError`/`pydantic.ValidationError` the delegated
`rtb.flow.authoring` call raises is caught here and mapped to a
structured `{"status": "error", "error": "<ErrorType>", "message":
"...", "ok": false}` result -- no raw exception ever crosses the MCP
tool boundary, and no partial success is ever returned. (`ok` is the
uniform success discriminator every payload from this module carries;
`_text_result()` stamps it, `rtb.mcp.outcome` defines it. It is what a
consumer should branch on -- `status` alone cannot be, because
`register_strategy_design`'s successful value is the DOMAIN STATE
`"DRAFTED"`, not `"ok"`.) Two further, non-`FlowError`
failure shapes are mapped the same way rather than left to cross the
boundary raw: a missing required `arguments` key (`KeyError`, mapped to
a clear "missing argument" `MissingArgumentError` result) and an
`OSError`/`UnicodeError`/`ValueError` a delegated call can still raise
despite the pure layer's own guards (e.g. a lone-surrogate `content`
string failing UTF-8 encode).

CAMPAIGN BINDING, in two places rather than one (change
`mcp-bind-iteration-tools`). `register_strategy_design` checks the
`campaign_id` ARGUMENT against `ctx.campaign` (change
`mcp-campaign-bound-window`); `list_project_files`/`read_project_file`/
`write_project_file` take no such argument, so they instead resolve the
design's OWN stored campaign server-side and refuse when it is not the
bound one (`rtb.mcp.campaign_binding.require_bound_design()`). Both
refusals run before the delegated call, and both raise the SAME
`CampaignBindingError` into the same explicit `except` clause. No input
contract widened: the design row already carries its campaign.

`write_project_file`'s `content` argument is caller-supplied runtime
data -- entry/exit logic text an authoring session drafts for a
candidate's own `Experts/*.mq5` file. Nothing in this module issues an
MT5 trade-mutation call; the whole-tree structural source scan
(`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
covers this file like every other file under `backend/src/rtb`."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from mcp import types
from pydantic import ValidationError

from rtb.flow.authoring import (
    AuthoringWorkspace,
    check_prior_attempts,
    list_project_files,
    read_project_file,
    read_project_file_snapshot,
    register_strategy_design,
    write_project_file,
)
from rtb.flow.errors import FlowError
from rtb.identifiers import validate_identifier
from rtb.mcp.campaign_binding import BoundCampaign, CampaignBindingError, require_bound_design
from rtb.mcp.outcome import OK_CONTRACT_NOTE, with_ok
from rtb.mcp.sqlite_errors import is_expected_sqlite_error
from rtb.mt5client.connection import MT5Connection
from rtb.storage.authored_revisions import AuthoredRevisionBinding
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.errors import StorageError
from rtb.strategy_library.authored_revisions import AuthoredRevisionDeclaration

__all__ = ["AuthoringContext", "build_authoring_tool_definitions"]

_AuthoringToolHandler = Callable[[MT5Connection, dict[str, object]], list[types.TextContent]]


class _AuthoringToolDefinition(NamedTuple):
    """Structurally identical to `rtb.mcp.server._ToolDefinition`
    (`tool`/`handler` fields) -- duplicated here, not imported, so this
    ADAPTER module never imports `rtb.mcp.server` (which imports THIS
    module) -- avoiding an import cycle. `rtb.mcp.server` consumes these
    by plain attribute access (`.tool`, `.handler`), so the two types
    are interchangeable at the call site regardless of not sharing a
    common base class."""

    tool: types.Tool
    handler: _AuthoringToolHandler


@dataclass(frozen=True, slots=True)
class AuthoringContext:
    """The MCP composition-root context for the authoring capability:
    the pure `AuthoringWorkspace` plus an injected wall-clock callable.
    `now_fn` is the ONLY clock this slice introduces -- a fixed fake in
    tests, `datetime.now(UTC).isoformat()`-shaped in production.

    `campaign` (change `mcp-campaign-bound-window`) is the ONE campaign
    this server may register designs into -- resolved by the launcher
    from its REQUIRED `--campaign-id` flag, which is also what its
    `--from-date`/`--to-date` evidence window was validated against.
    REQUIRED, not defaulted: a `BoundCampaign | None = None` field would
    let a future composition root silently omit the binding and vacate
    the check, which is exactly the "guard that quietly stops guarding"
    shape this repository keeps having to close. Making it required
    forces every construction site to state the campaign explicitly, so
    the compiler (and every test) surfaces an omission immediately."""

    workspace: AuthoringWorkspace
    now_fn: Callable[[], str]
    campaign: BoundCampaign
    # Composition-owned, invoked only after a successful source write. Legacy
    # standalone contexts retain their existing return payload and behavior.
    after_source_write: Callable[[], object] | None = None
    prepare_authored_revision: (
        Callable[[str, int, AuthoredRevisionDeclaration], AuthoredRevisionBinding] | None
    ) = None


def _text_result(payload: object) -> list[types.TextContent]:
    """The ONE place this module builds a `TextContent`, and therefore
    the choke point where the uniform `ok` success discriminator is
    stamped (`rtb.mcp.outcome.with_ok()` -- see that module for what
    `ok` means and why it is derived from `status` rather than written
    by each handler). Every payload below -- the delegated success
    returns AND the three error envelopes -- passes through here, so a
    future tool added to this module cannot forget it."""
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
    handler runs.

    Why this exists at all, since a plain `arguments["x"]` already raises
    the same `KeyError`. It does -- but only when it is REACHED. Python
    evaluates a call's arguments left to right, so as long as every
    required key was read inside the delegated call's own kwargs, the
    first missing one was always the one reported. The campaign-binding
    check (change `mcp-campaign-bound-window`) had to run BEFORE that
    call -- it guards a workspace scaffold and a write-once row -- and
    reading `arguments["campaign_id"]` there quietly moved that ONE key
    to the front of the evaluation order. Consequence: a call that both
    named the wrong campaign AND omitted another required argument got a
    `CampaignBindingError` instead of the missing-argument diagnostic,
    reporting the subtler problem and hiding the more basic one. Both
    answers are honest about a genuinely malformed call, so this was
    never a correctness defect -- it was a diagnostic-quality one, and
    this helper restores the original ordering GUARANTEE rather than
    merely reproducing it by luck of statement order.

    Raises `KeyError`, not a bespoke error type, precisely so the
    handlers' existing `except KeyError -> _missing_argument_result()`
    clause keeps producing the SAME `MissingArgumentError` envelope. A
    second error shape for "you left an argument out" would be a
    regression of its own."""
    for name in names:
        if name not in arguments:
            raise KeyError(name)


def _require_bound_design(ctx: AuthoringContext, design_id: object) -> None:
    """Refuse a `design_id` whose own `strategy_designs` row belongs to a
    campaign other than the one this server is bound to (change
    `mcp-bind-iteration-tools`) -- see `rtb.mcp.campaign_binding.
    require_bound_design()` for what it refuses, what it deliberately
    lets fall through, and the out-of-sample residual it closes.

    A two-line local wrapper, not a direct call at each site, only so the
    `ctx.workspace.conn` / `ctx.campaign` pair is spelled out once per
    module -- the same reason `_text_result`/`_error_result` are helpers
    here rather than inline expressions."""
    require_bound_design(ctx.workspace.conn, ctx.campaign, design_id)


def _map_database_error(handler: _AuthoringToolHandler) -> _AuthoringToolHandler:
    def wrapped(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            return handler(connection, arguments)
        except StorageError as exc:
            return _error_result(exc)
        except sqlite3.DatabaseError as exc:
            return _database_error_result(exc)

    return wrapped


def _make_register_handler(
    current_session: Callable[[], AuthoringContext],
) -> _AuthoringToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection  # authoring handlers never touch the MT5 connection
        ctx = current_session()
        try:
            # PRESENCE first, in the same order the delegated call's own
            # kwargs read them -- so a missing argument is always
            # reported as a missing argument, never masked by the
            # binding refusal below (see `_require_arguments`).
            _require_arguments(arguments, ("design", "design_id", "campaign_id"))
            # SHAPE of the id, before the binding check consults the
            # campaign and long before anything is created. Ordered here
            # for the diagnostic rather than for safety: a malformed
            # `design_id` refused by the binding check would be reported
            # as "no such design in this campaign", which is true and
            # useless. This is also the cheapest and most local refusal
            # -- it reads one argument and touches nothing.
            #
            # This value BECOMES A DIRECTORY under
            # `backend/var/generation/`, so the date prefix is what makes
            # that folder listing chronological. It does not replace
            # `_DESIGN_ID_PATTERN`, which is a path-containment check
            # applied downstream and at read time; this is a strict
            # subset of it.
            validate_identifier(arguments["design_id"], kind="design_id")
            # Agreement check SECOND, but still before the delegated call
            # runs -- `register_strategy_design()` scaffolds a workspace
            # on disk and drafts a write-once row, so a mismatch caught
            # after it would already have left both behind. By this point
            # all required keys are PRESENT -- that is all
            # `_require_arguments()` establishes; a present-but-null or
            # wrongly-typed value passes it untouched -- so a binding
            # refusal here can no longer be standing in for an omitted
            # argument.
            ctx.campaign.require_row_id(arguments["campaign_id"])
            revision_args = {}
            if "authored_revision" in arguments:
                declaration = AuthoredRevisionDeclaration.parse(arguments["authored_revision"])
                if ctx.prepare_authored_revision is None:
                    raise ValueError("authored revision resolver is not configured")
                revision_args["authored_revision"] = ctx.prepare_authored_revision(
                    arguments["design_id"], arguments["campaign_id"], declaration
                )
            result = register_strategy_design(
                ctx.workspace,
                design=arguments["design"],
                design_id=arguments["design_id"],
                campaign_id=arguments["campaign_id"],
                created_at_utc=ctx.now_fn(),
                request_id=arguments.get("request_id"),
                **revision_args,
            )
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_list_handler(current_session: Callable[[], AuthoringContext]) -> _AuthoringToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        try:
            # PRESENCE first. With a single required argument this
            # changes no outcome -- the binding check's own
            # `arguments["design_id"]` would raise the same `KeyError` --
            # but it is spelled out anyway so the ordering GUARANTEE is
            # stated rather than left to hold by accident of there being
            # only one key today. The same reasoning `_require_arguments`
            # itself carries.
            _require_arguments(arguments, ("design_id",))
            _require_bound_design(ctx, arguments["design_id"])
            result = list_project_files(ctx.workspace, design_id=arguments["design_id"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except FlowError as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_read_handler(current_session: Callable[[], AuthoringContext]) -> _AuthoringToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        try:
            # PRESENCE first, in the same order the delegated call's own
            # kwargs read them, so a missing argument is never masked by
            # the binding refusal below (see `_require_arguments`).
            _require_arguments(arguments, ("design_id", "relpath"))
            _require_bound_design(ctx, arguments["design_id"])
            include_sha256 = arguments.get("include_sha256", False)
            if type(include_sha256) is not bool:
                raise ValueError("include_sha256 must be a boolean")
            reader = read_project_file_snapshot if include_sha256 else read_project_file
            result = reader(
                ctx.workspace,
                design_id=arguments["design_id"],
                relpath=arguments["relpath"],
            )
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except FlowError as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _make_write_handler(current_session: Callable[[], AuthoringContext]) -> _AuthoringToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        try:
            # PRESENCE first, in the same order the delegated call's own
            # kwargs read them, so a missing argument is never masked by
            # the binding refusal below (see `_require_arguments`).
            _require_arguments(arguments, ("design_id", "relpath", "content"))
            # Binding SECOND, but still before `write_project_file()`
            # mutates anything -- this is the only WRITE-capable tool in
            # the iteration loop, so a refusal caught afterwards would
            # already have authored source into another campaign's
            # design workspace.
            _require_bound_design(ctx, arguments["design_id"])
            result = write_project_file(
                ctx.workspace,
                design_id=arguments["design_id"],
                relpath=arguments["relpath"],
                content=arguments["content"],
            )
            after_source_write = ctx.after_source_write
            if (after_source_write is not None
                    and type(result.get("bytes_written")) is int and result["bytes_written"] > 0):
                try:
                    after_source_write()
                except Exception:
                    # The write already happened: never imply rollback or leak
                    # an indexing exception's arbitrary paths/credentials.
                    return _text_result({
                        **result, "status": "error", "error": "CatalogueIndexUnavailable",
                        "message": "Source was written, but catalogue indexing failed; "
                                   "inspect the catalogue before retrying.",
                        "source_written": True, "catalogue_visibility": "unavailable",
                    })
        except KeyError as exc:
            return _missing_argument_result(exc)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except FlowError as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


def _bound_campaign_complexity_preview(
    ctx: AuthoringContext,
) -> tuple[object | None, dict[str, object] | None]:
    """Resolve the bound campaign for an advisory pre-mint preview.

    BoundCampaign intentionally carries only immutable identity. Read the
    immutable limits from that identity's row here; a mismatched or missing
    row is unavailable information, never a caller-selectable campaign.
    """
    try:
        campaign = CampaignRepository(ctx.workspace.conn).get(ctx.campaign.public_id)
    except KeyError:
        return None, {
            "status": "unknown",
            "reason": "The MCP-bound campaign is no longer available for complexity preview.",
        }
    if campaign.id != ctx.campaign.row_id:
        return None, {
            "status": "unknown",
            "reason": "The MCP-bound campaign identity is incompatible with its persisted limits.",
        }
    return campaign, None


def _make_check_handler(
    current_session: Callable[[], AuthoringContext], workspace: AuthoringWorkspace,
    sources_path: Path | None, repo_root: Path | None, operational_db_path: Path | None,
) -> _AuthoringToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection  # authoring handlers never touch the MT5 connection
        try:
            ctx = current_session()
            campaign, unavailable_preview = _bound_campaign_complexity_preview(ctx)
            source_options = (
                {"sources_path": sources_path, "repo_root": repo_root,
                 "operational_db_path": operational_db_path}
                if sources_path is not None else {}
            )
            result = check_prior_attempts(
                workspace, design=arguments["design"], campaign=campaign, **source_options
            )
            if unavailable_preview is not None:
                result["pre_mint_structural_complexity"] = unavailable_preview
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)

    return _handler


_REGISTER_TOOL = types.Tool(
    name="register_strategy_design",
    description=(
        "Register a new strategy design's authoring workspace: validates the design's "
        "structured entry/exit intent, scaffolds a per-design MQL5 project workspace with "
        "the audited kernel copied and hash-pinned, and drafts the design's durable "
        "identity row. On success `status` is the DOMAIN STATE \"DRAFTED\" (not the string "
        "\"ok\") -- read `ok`, never `status == 'ok'`, to tell success from failure. "
        "When the design originates from natural-language instructions, author only after "
        "the persisted typed request is READY_FOR_AUTHORING: review its explicit assumptions "
        "and stop on every unresolved ambiguity. Deterministic validation remains authoritative; "
        "provider/model output alone is never readiness evidence. "
        "campaign_id MUST be the campaign this server was launched against "
        "(--campaign-id); any other campaign is refused. NON-TRADE: writes are confined to "
        "a per-design generation workspace, never a terminal/order-mutation surface."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design": {"type": "object", "description": "A StrategyDesign JSON object."},
            "design_id": {"type": "string"},
            "campaign_id": {
                "type": "integer",
                "description": (
                    "The campaign's INTEGER row id. MUST name the campaign this server "
                    "was launched with (--campaign-id) -- the campaign whose out-of-sample "
                    "period the server's evidence window was validated against."
                ),
            },
            "authored_revision": {
                "type": "object", "additionalProperties": False,
                "properties": {"version_id": {"type": "string"},
                               "expected_manifest_sha256": {"type": "string"}},
                "required": ["version_id", "expected_manifest_sha256"],
                "description": "Optional verified parent group for a new authored revision.",
            },
            "request_id": {
                "type": "string",
                "description": (
                    "Optional immutable research-request attribution. Legacy callers may omit it."
                ),
            },
        },
        "required": ["design", "design_id", "campaign_id"],
    },
)

_LIST_TOOL = types.Tool(
    name="list_project_files",
    description=(
        "List every file (relative path) under a registered design's own authoring "
        "workspace -- read-only forensic inspection of the scaffolded kernel copy, "
        "manifests, and any generated entry/exit logic sources. Refused for a design "
        "registered under a campaign other than the one this server was launched "
        "against (--campaign-id)."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {"design_id": {"type": "string"}},
        "required": ["design_id"],
    },
)

_READ_TOOL = types.Tool(
    name="read_project_file",
    description=(
        "Read one file's UTF-8 text from a registered design's own authoring workspace "
        "(read-only), confined to that design's own directory. Refused for a design "
        "registered under a campaign other than the one this server was launched "
        "against (--campaign-id)."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design_id": {"type": "string"},
            "relpath": {"type": "string"},
            "include_sha256": {"type": "boolean", "default": False},
        },
        "required": ["design_id", "relpath"],
    },
)

_WRITE_TOOL = types.Tool(
    name="write_project_file",
    description=(
        "Write entry/exit logic text to a file under a registered design's own "
        "Experts/ subtree. relpath MUST be a bare filename (e.g. '<strategy_id>.mq5') -- "
        "it is resolved relative to Experts/, which is already the write base, so do NOT "
        "prefix it with 'Experts/' even though list_project_files and read_project_file "
        "both use that prefix (those two speak paths relative to the design root, this "
        "one does not). Confined to the design's own write base by a realpath-"
        "containment sandbox -- can never escape into a sibling design's workspace or "
        "tamper the audited kernel copy under Include/. Only allowed while the design's "
        "own record is still DRAFTED (not yet finalized), and only for a design "
        "registered under the campaign this server was launched against "
        "(--campaign-id). Native session source writes also index their configured "
        "catalogue workspace. A later indexing fault returns source_written=true and "
        "catalogue_visibility=unavailable: the source was not rolled back. Inspect the "
        "catalogue before retrying; do not repeat native evaluation to repair metadata."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design_id": {"type": "string"},
            "relpath": {
                "type": "string",
                "description": (
                    "Bare filename, resolved under the design's Experts/ directory. No "
                    "directory component is accepted; an 'Experts/' prefix is refused."
                ),
            },
            "content": {"type": "string"},
        },
        "required": ["design_id", "relpath", "content"],
    },
)

_CHECK_TOOL = types.Tool(
    name="check_prior_attempts",
    description=(
        "CALL THIS BEFORE AUTHORING ANYTHING. Advisory anti-repetition: given a "
        "StrategyDesign, compute its structural fingerprint and return every PRIOR "
        "design sharing that structural identity, across ALL campaigns. Returns "
        "`fingerprint`, `prior_attempts` (how each ended -- drafted / generated / "
        "generation-failed, plus the minted candidate's current research state) and "
        "`family_memory`. When configured, `cross_source` reports checked sources, "
        "matching measured counts and unverified sources. In unattended missions, "
        "`prior_family_policy` controls measured matches and the independent "
        "`prior_family_unverified_policy` controls unverified sources; both default to stop. "
        "Allowing one does not allow the other. `family_memory` carries "
        "`prior_trial_count`, "
        "`trial_count_for_deflation`, `approved_count`, `rejected_count`, "
        "`generation_failed_count`, `unfinished_count`, `measured_count`, "
        "`is_saturated`, "
        "`declared_axis_names`, `swept_axis_names`, and one entry per attempt with "
        "its campaign, declared in-sample window, `rejected_from_state`, "
        "`rejected_at_stage`, `reached_optimization`, `optimization_passes`, "
        "`declared_grid_points` and `declared_axes`. "
        "STOP AND ASK THE OPERATOR when `measured_count` is non-zero: that counts prior "
        "attempts which reached BACKTESTED or beyond. That is a FLOOR, not a synonym "
        "for 'ran a backtest' -- an attempt rejected at smoke did run one and is "
        "deliberately not counted, because a smoke run is a liveness check over a "
        "handful of bars rather than a measurement of the strategy. "
        "Not `prior_trial_count` (counts designs that never compiled too) and "
        "not `rejected_count`/`approved_count` (terminal states only, so they miss an "
        "attempt parked past the out-of-sample look). "
        "`declared_grid_points` is one ATTEMPT's declared configuration count -- "
        "per-pass size times passes, floored at ONE pass because the "
        "all-points-unprofitable rejection measures a full grid and increments no "
        "pass counter. A known one-point fixed plan has no declared axes but "
        "reached optimization, so it reports one point per pass. It is `null` when "
        "optimization is unknown or unreached, which is not the same as knowing "
        "none did; "
        "`prior_trial_count` is a FAMILY-wide count of DESIGNS. The deflated Sharpe uses "
        "neither directly: `trial_count_for_deflation` sums each attempt's "
        "configuration count (its grid size, or 1 when it swept nothing) plus the run "
        "being assessed. The three measure different things -- none bounds another. "
        "USE `generation_failed_count` FREELY -- a prior attempt that failed to "
        "compile carries no market information at all. "
        "Axes are RELATIVE: name, step size and step count only -- no declared bound and "
        "no absolute coordinate appears in the payload. Caveat worth stating: for a "
        "prior attempt in the SAME campaign you already know that campaign's declared "
        "axis bounds, and knowing a grid RAN proves its base sat inside them; the "
        "payload does not supply those bounds, but it cannot un-know them. "
        "The fingerprint ignores parameter VALUES, so a match means this FAMILY was "
        "tried, not this exact configuration -- re-tuning the same structure collides "
        "with its own earlier attempts on purpose. "
        "COVERAGE ONLY: it reports where the search has already been and NEVER what "
        "was measured there; no profit, drawdown, or out-of-sample figure can reach "
        "this payload. It additionally reports `pre_mint_structural_complexity`, an "
        "observational comparison of this unregistered design against the MCP-bound "
        "campaign's immutable complexity ceiling. The caller supplies neither campaign "
        "nor score. `unknown` means the bound identity cannot be reconciled to limits. "
        "Read-only; NEVER blocks or rejects -- a match is information, not a veto. "
        "NON-TRADE."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design": {"type": "object", "description": "A StrategyDesign JSON object."}
        },
        "required": ["design"],
    },
)


def build_authoring_tool_definitions(
    ctx: AuthoringContext | Callable[[], AuthoringContext],
    *,
    prior_attempts_workspace: AuthoringWorkspace | None = None,
    sources_path: Path | None = None,
    repo_root: Path | None = None,
    operational_db_path: Path | None = None,
) -> tuple[_AuthoringToolDefinition, ...]:
    """Build the five `AUTHOR_STRATEGY` tool definitions -- schema +
    handler closure -- for one MCP server's `authoring_context`. Every
    handler ignores `connection` entirely and reaches state only through
    `ctx.workspace`/`ctx.now_fn()` (design-slice4b-i.md § "The context-
    injection seam"). `check_prior_attempts` (change
    `rtb-flow-generation-front`, Slice 5) is the fifth -- it stays under
    this SAME `AUTHOR_STRATEGY` capability; no new `Capability` member is
    introduced (`rtb.permissions.capabilities`/`rtb.permissions.factory`
    are untouched)."""
    current_session = ctx if callable(ctx) else lambda: ctx
    workspace = prior_attempts_workspace or current_session().workspace
    return (
        _AuthoringToolDefinition(
            tool=_REGISTER_TOOL,
            handler=_map_database_error(_make_register_handler(current_session))
        ),
        _AuthoringToolDefinition(
            tool=_LIST_TOOL, handler=_map_database_error(_make_list_handler(current_session))
        ),
        _AuthoringToolDefinition(
            tool=_READ_TOOL, handler=_map_database_error(_make_read_handler(current_session))
        ),
        _AuthoringToolDefinition(
            tool=_WRITE_TOOL, handler=_map_database_error(_make_write_handler(current_session))
        ),
        _AuthoringToolDefinition(
            tool=_CHECK_TOOL,
            handler=_map_database_error(_make_check_handler(
                current_session, workspace, sources_path, repo_root, operational_db_path
            )),
        ),
    )
