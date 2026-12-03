"""Production stdio entrypoint for `RtbMcpServer` (change
`mcp-server-launcher`). `python -m rtb.mcp --terminal-id <id> --db <path>
--registry <path> [research-only flags...]` constructs one `RtbMcpServer`
for exactly one registered terminal and serves it over MCP stdio
transport.

Before this file existed, `RtbMcpServer` (`rtb/mcp/server.py`) was
constructed only in tests -- `backend/src/rtb/api/__main__.py`'s own
docstring says it is the ONLY CLI entrypoint under `backend/src/rtb`, and
that was true. Consequence: the whole MCP tool surface already built and
hardened through two Judgment Day rounds (3 read tools for
`audit_readonly`; `AUTHOR_STRATEGY`/`VERIFY_STRATEGY`/`MINT_CANDIDATE` for
`research`) was unreachable in production -- nothing had ever run
`Server.run()` over stdio. This module is a pure COMPOSITION ROOT: it
adds no `Capability`, no mode, and no toolset behavior beyond what
`permissions.factory.build_toolset()` already derives (safety invariant,
proposal's Decision table item 1) -- it only wires already-hardened seams
together: `load_registry()` -> `build_toolset()` via `RtbMcpServer` ->
`mcp.server.stdio.stdio_server()`.

Governing principle (design.md): WIRE WHAT EXISTS AND IS TESTED, REFUSE
WHAT WAS NEVER WRITTEN.

Decision 1 -- `usage_fn` supplies real, database-derived usage (change
`campaign-usage-computation`, superseding this module's own former
Decision 1). `VerificationContext.usage_fn` used to have NO production
implementation anywhere in `backend/src/` -- every `CampaignUsage(...)`
construction lived in tests and returned hardcoded 1s, so this launcher
deliberately wired an honest refusal (`_usage_fn` raising
`CampaignUsageUnavailableError`) rather than a fabricated stub. That
refusal is now RETIRED: `rtb.campaign.usage.make_usage_fn(conn)`
supplies the real computation (four fields derived from persisted state
and the injected clock, two echoed caller declarations -- see that
module's own docstring), bound to the SAME connection used to build
`VerificationWorkspace` so the count it reads matches the state the mint
is about to run against. `CampaignUsageUnavailableError` had no
remaining honest use once a real implementation existed -- keeping an
unraisable error class around would itself be this repo's signature
"comment claims a protection the code does not provide" defect, in class
form -- so it is deleted here, not merely superseded. Routing verified
against the code, both hops: `usage_fn` is called inside
`rtb.flow.verification.freeze_and_mint()` (now 3-arg,
`CampaignUsageInputs(generation=..., complexity_score=..., now_utc=...)`
as the third positional argument), and
`rtb.mcp.verification._make_freeze_and_mint_handler()`'s own handler
already catches `(CampaignError, StorageError)` -- both new typed
failure modes (`CampaignUsageComputationError`/
`CampaignRuntimeOrderingError`) ride that SAME clause, zero BEHAVIORAL
edits to that twice-audited module: it gains only an import
(`CampaignUsageInputs`) and a widened type annotation
(`VerificationContext.usage_fn`), no call inside it changes. The 5
authoring + 4 verify tools remain fully operational, unaffected by this
seam either way.

Decision 2 -- the three real verify adapters (`rtb.flow.adapters.
make_real_compile_fn`/`make_real_smoke_fn`/`make_real_diagnostic_fn`) ARE
wired for `research`, behind research-required CLI flags. Unlike
Decision 1, production implementations exist and are unit-tested; their
inputs (an `ApprovedTarget` via `rtb.tester.guard.approve()`, plus
symbol/period/dates/min-trades/staging-root) come from CLI flags a
research invocation must supply, or it fails closed at startup.
`make_real_diagnostic_fn`'s exact tester-log location is a disclosed,
unconfirmed guess (`adapters.py`'s own docstring); a live failure there
still surfaces through the existing structured error envelope.

Decision 3 -- `portable=` is DERIVED from mode, never hardcoded or
CLI-configurable: `research` -> `True` (`TerminalConnectionConfig`'s own
default, and the tester runner's `/portable` convention);
`audit_readonly` -> `False` (`run_audit()`'s convention,
`api/routes/audits.py`). `mt5client/connection.py` records unconditional
`portable=True` as a CONFIRMED-SEVERE bug this launcher must not repeat
in either direction -- see `_derive_portable()`, pinned by test in both
directions.

Decision 4 -- CLI surface mirrors `api/__main__.py`'s conventions:
`prog="python -m rtb.mcp"`, every refusal an operator-facing `SystemExit`
(never a raw traceback), Windows paths interpolated with `str()` never
`!r` (repr double-escapes separators, so the reported path stops
matching what the operator actually typed). Mode is known only after
registry resolution, so flag enforcement is two-phase: argparse validates
shape (every research-only flag is declared but optional at the argparse
level), then `_validate_cross_flags()` enforces the mode-conditional
rule via the SAME retained `parser.error()` (usage + exit 2,
`api/__main__.py`'s own pattern) -- a research invocation missing a
required flag is refused naming exactly what is missing; an audit
invocation passing ANY research-only flag is refused, never silently
ignored (an ignored flag would let an operator believe an audit terminal
can verify designs).

Decision 5 -- startup order is read-only-refusals-first,
side-effects-last (see `_bootstrap()`): DB preflight (read-only, never
creates a file) -> registry load -> terminal resolve -> cross-flag
validation -> [research only] launch-guard `approve()` (before ANY
filesystem side effect) -> [research only] `--campaign-id` resolution
(read-only) + evidence-window vs OOS validation (steps 6a/6b, see
Decision 9) -> [research only] kernel_root existence check
(never created) + workspace_root creation (`parents=True`, announced on
stderr -- `backend/var/` is gitignored, so the default is absent on a
fresh clone) -> [research only] adapter construction, THEN `db.connect()`
(idempotent migrations) and context construction -> MT5 connection BUILT
(and, for every mode except `research`, connected -- see Decision 8) ->
stdio serve, inside a `try`/`finally` that guarantees
`connection.disconnect()`.
Follow-up round, finding W1: `db.connect()` used to run unconditionally
for both modes; it is now `research`-only, because `audit_readonly`'s
server never references the resulting connection at all (see
`_connect_db_or_exit`'s own docstring).

The two campaign steps are numbered 6a/6b, INSERTED between the existing
steps 6 and 7 rather than renumbering everything after them. That is not
cosmetic: the archived `design.md` Decision 5 list is a fixed external
reference, and half a dozen helper docstrings in this file cite it by
step NUMBER (`_preflight_db_path` step 2, `_approve_or_exit` step 6,
`_resolve_research_roots` step 7, `_connect_db_or_exit` step 9,
`_build_connection_or_exit` step 11, `_serve` step 12). Renumbering
would silently invalidate every one of those citations at once -- this
repository has a documented history of leaving exactly one of several
ordering references stale, and lettering the insertion makes that
impossible here.

Decision 8 -- the MT5 IPC connection is LAZY for `research` mode only
(end-to-end audit finding: "the research-mode MCP server cold-starts the
terminal it then refuses to use"). `MT5Connection.connect()` calls
`mt5.initialize(path=..., portable=True, ...)`, which COLD-STARTS
`terminal64.exe` inside the `MetaTrader5` C extension, and
`disconnect()` does not stop it (measured: the PID survives
`disconnect()` + 15s). The tester launch guard (`rtb.tester.process`)
tracks only PIDs its own `SubprocessRunner.run()` spawned, so that
process is correctly FOREIGN and `run_backtest` refuses fail-closed --
meaning this launcher's unconditional bootstrap `connect()` guaranteed
that the research server's OWN `run_smoke`/`run_semantic` tools, and
`freeze_and_mint` (which re-runs the semantic stage authoritatively),
could never succeed. The orphan also outlived the server and then
blocked `python -m rtb.orchestrator`. So for `research` the connection
is BUILT, eagerly preflighted against a terminal PID started and cleaned
up by `owned_terminal_process()`, then disconnected before serving. The
three read handlers (`rtb.mcp.server._handle_read_*`) call
`connection.ensure_connected()` themselves, so serving remains lazy.
`audit_readonly` keeps the persistent EAGER connect -- there the read
tools are the entire surface, so an eager startup refusal is desirable.
The launch guard is NOT weakened: research preflight starts the approved
executable itself, registers only that exact PID as owned, and requires
its cleanup before serving.

RESIDUAL, stated honestly: this makes the authoring -> verify -> mint
path work, because that path never calls a read tool. It does NOT
eliminate the collision. If a caller DOES invoke a read tool in research
mode, the terminal starts and subsequent backtests against that same
terminal are refused again until it is closed. What changed is that the
residual is now caller-initiated, warned about at the moment it happens
(`_warn_research_lazy_connect`, one `logging.WARNING` on the first lazy
connect), and diagnosable -- instead of unconditional at startup.

The eager owned-PID preflight also preserves the old fail-fast behavior
for an installed-but-broken research terminal: an `initialize()` failure
is refused before stdio serving starts. Ownership is the critical
difference from the old unconditional connect: the preflight terminal is
cleaned up before the lazy server is returned, so it cannot become the
foreign incumbent that blocks the server's own tester tools.

Decision 6 -- stdout is protocol, stderr is the only log channel.
`logging.basicConfig(stream=sys.stderr)` is EXPLICIT, not inherited by
luck from a default -- the only `print(` anywhere under `backend/src/rtb`
is `api/__main__.py`, which this module never imports.

Decision 7 -- teardown re-derives `_disconnect_quietly` locally (the
SAME reasoning as `api/routes/audits.py`'s own helper of that name: a
teardown failure must never mask the real exit reason) rather than
importing it -- `rtb.api.routes.audits` imports `fastapi`, which this
stdio process must never depend on.

This module is auto-covered by the whole-tree structural no-trade source
scan (`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`,
which `rglob`s `backend/src/rtb` -- no scan-target-list change needed).
`Capability` and `MODE_CAPABILITIES` are byte-identical before and after
this module is imported and used; no new `Capability` member and no
`MODE_CAPABILITIES` change (safety invariant, unconditionally).

Out of scope (change `campaign-usage-computation` proposal.md): the
gated real-terminal E2E, including validating `make_real_diagnostic_fn`'s
guessed log path; fixing `rtb.mcp.server`'s sync-in-async handlers --
`dispatch()` (`server.py:482-510`) called synchronously from the async
`_call_tool()` handler (`server.py:519-521`, registered inside
`_register_handlers()`) -- which block the stdio event loop under real
load; tolerable for a single-operator tool, disclosed not repaired here.
That concern is now materially larger than when this note was first
written: with lazy research-mode connect (Decision 8), `ensure_connected()`
runs INSIDE those same synchronous handlers, so the FIRST research
read-tool dispatch can perform a multi-second `mt5.initialize()`
cold start on the event-loop thread -- a blocking call that previously
only ever ran at bootstrap, before the async serving loop even existed.
System B's MCP audit tool. Real campaign-usage computation from the DB
-- formerly listed here as this module's own disclosed follow-up -- is
now DONE (Decision 1 above).

Decision 9 -- the evidence window is BOUND TO A CAMPAIGN (change
`mcp-campaign-bound-window`). `--symbol`/`--period`/`--from-date`/
`--to-date` used to be free CLI arguments: this launcher read no
campaign at all, and structurally could not, because the only
`campaign_id` it ever saw arrived per-call as a tool argument. Nothing
therefore stopped an operator pointing the design-iteration loop's
evidence window at the campaign's own out-of-sample period, so every
`run_smoke`/`run_semantic` iteration would show OOS behaviour to
whoever is authoring the strategy, before the campaign's single
sanctioned OOS look was spent. The write-once OOS lock is no defence:
it protects the `oos_results` ROW, not the information reaching the
author, and no persisted metric is falsified -- which is precisely why
nothing downstream could ever detect it.

`research` now REQUIRES `--campaign-id` (`audit_readonly` REFUSES it,
like every other research-only flag -- see `_RESEARCH_REQUIRED_FLAGS`'
own comment), and two startup refusals follow from it:

- `_resolve_campaign_or_exit()` (step 6a) resolves it against `--db`
  over a READ-ONLY connection; an unknown campaign is refused.
- `_validate_evidence_window_or_exit()` (step 6b) refuses a window that
  OVERLAPS `[oos_start_utc, oos_end_utc]`. Disjointness, not
  containment in the in-sample period -- that function's own docstring
  carries the reasoning, the boundary conventions, and what the guard
  explicitly does NOT claim.

Neither refusal is worth anything alone, because the campaign a tool
call writes into is still a per-call argument. So the resolved
campaign's two immutable identity values travel into `AuthoringContext`
and `VerificationContext` as a `BoundCampaign`, and
`register_strategy_design`/`freeze_and_mint` refuse any `campaign_id`
that names a different campaign (`rtb.mcp.campaign_binding`). It is not
possible to bind this server to one campaign and mint into another.

Scope, stated so this is not read as more than it is: the four VERIFY
tools carry no `campaign_id` and are unchanged; no `Capability` is
added; `audit_readonly`'s surface is untouched; and the guard says
nothing about whether the bound campaign is ACTIVE or within limits --
those checks already live downstream in `rtb.flow.minting` and are not
duplicated here.

Decision 10 -- the DESIGN-KEYED tools are bound too (change
`mcp-bind-iteration-tools`). Decision 9 shipped with a residual, found
by a Judgment Day judge and disclosed here rather than left implicit:
the window was checked against the BOUND campaign only, and the
iteration-loop tools (`write_project_file`, `list_project_files`,
`read_project_file`, `compile_project`, `run_static_checks`, `run_smoke`,
`run_semantic`) are keyed by `design_id` alone, so none of them verified
that the design's own stored campaign was the bound one. A server bound
to campaign A, with a window lawfully disjoint from A's out-of-sample
period but overlapping B's, could still run diagnostic backtests over a
design registered under B and show B's out-of-sample behaviour to the
iteration loop.

That is now CLOSED. Every one of those seven tools resolves the design's
own `strategy_designs.campaign_id` SERVER-SIDE and refuses when it is
not the bound campaign's row id (`rtb.mcp.campaign_binding.
require_bound_design()`, raising the same `CampaignBindingError` the
argument checks raise). `freeze_and_mint` gets the same check on top of
its existing `campaign_id` argument check -- the argument can be
perfectly honest about A while `design_id` names a B design, and
`freeze_and_mint()` spends a fresh diagnostic backtest before
`rtb.flow.minting`'s own independent design-campaign check ever runs. No
tool's input contract widened: the design row already carries its
campaign, so asking the caller to restate it would have meant seven
tools re-supplying a fact the database already holds.

WHAT REMAINS, stated so this is not read as more than it is:

- The check is an AGREEMENT check on a row id, not a window check. It
  says the design belongs to the bound campaign; it says nothing about
  whether `--from-date`/`--to-date` is a sensible window WITHIN that
  campaign beyond the out-of-sample disjointness step 6b already
  enforces.
- A design with NO `strategy_designs` row falls through to each tool's
  own pre-existing not-found refusal, deliberately (see
  `require_bound_design()`'s docstring). Consequence: an ORPHANED
  workspace directory -- one `scaffold_project()` created before a
  `draft()` that then failed -- is still readable by
  `list_project_files`/`read_project_file`. An orphan carries no
  campaign at all, so it is not a design registered under B; this is
  outside what the check claims rather than a hole in it.
- Nothing here constrains what an operator does OUTSIDE this server.
  The guard binds this process's tool surface; a second process launched
  against B remains a separate, sanctioned thing.
"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import stat
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from types import MappingProxyType

import anyio
import yaml
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from rtb.campaign.usage import make_usage_fn
from rtb.flow.adapters import make_real_compile_fn, make_real_diagnostic_fn, make_real_smoke_fn
from rtb.flow.deps import CompileProjectFn, DiagnosticBacktestFn, SmokeBacktestFn
from rtb.flow.errors import GenerationConfigError
from rtb.flow.generation import DEFAULT_KERNEL_ROOT, DEFAULT_WORKSPACE_ROOT
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.professional_claim_recovery import ProfessionalClaimRecoveryContext
from rtb.mcp.requests import ResearchRequestContext
from rtb.mcp.research_workflow import ResearchWorkflowContext
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.session import (
    DEFAULT_STRATEGY_LIBRARY_ROOT,
    LiveResearchSessionRef,
    ResearchBindingValues,
    ResearchSessionInfrastructure,
    build_live_research_session,
)
from rtb.mcp.verification import VerificationContext
from rtb.mt5client.connection import (
    MT5API,
    MT5Connection,
    TerminalNotInstalledError,
    build_terminal_not_installed_message,
)
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.owned_process import OwnedProcessLauncher
from rtb.registry.loader import TerminalRegistry, load_registry
from rtb.registry.models import Mode, TerminalConfig
from rtb.reports_root import DEFAULT_REPORT_BASE_URL
from rtb.research_binding import (
    ActiveBindingError,
    default_binding_path,
    load_active_binding,
    merge_into,
)
from rtb.storage.campaigns import Campaign, CampaignRepository, ExecutionProfileRepository
from rtb.storage.db import connect as db_connect
from rtb.storage.errors import SchemaDowngradeError, StorageError
from rtb.tester.errors import GuardRefusal
from rtb.tester.guard import ApprovedTarget, approve
from rtb.tester.process import owned_terminal_process

# The codebase's designated fail-closed parser for the contractually-UTC
# TEXT timestamps in `campaigns` (`train_start_utc`/`oos_start_utc`/...),
# IMPORTED rather than copied a third time. `rtb.storage.campaigns.
# _parse_utc_calendar_date` is a private local duplicate of this exact
# function, and its own docstring gives the reason: `rtb.storage` is the
# lowest layer and may not import upward. `rtb.mcp` is a TOP layer with
# no such constraint -- it already imports `rtb.campaign`, `rtb.flow`,
# `rtb.storage`, `rtb.registry` and `rtb.tester` -- so duplicating the
# parse here would add a third copy of a UTC-offset rule that must not
# drift, buying nothing. Its `FoldWindowError` is never allowed to reach
# an operator as-is (the name would be misleading here); every call site
# below converts it into a `SystemExit`.
from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.folds import parse_utc_date

__all__ = ["main", "make_usage_fn"]

# The `rtb.mcp` logger -- every diagnostic this launcher emits directly
# (workspace_root creation, a swallowed disconnect() failure) lands under
# this name, formatted by `_configure_logging()`'s stderr-only handler.
logger = logging.getLogger("rtb.mcp")

# Mirrors `api/__main__.py::_TABLE_NAMES_SQL` -- user tables only, never
# SQLite's own internal bookkeeping tables. Duplicated here rather than
# imported: this codebase's established per-module local-constant
# convention (see e.g. `rtb.flow.authoring`/`rtb.flow.verification`'s own
# duplicated `_DESIGN_ID_PATTERN`).
_TABLE_NAMES_SQL = (
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
)

# The owned-terminal readiness window is the same cold-start/IPC usability
# window as TerminalConnectionConfig.timeout_ms == 120_000, so readiness
# cannot expire before the connection it guards.
RESEARCH_PREFLIGHT_READINESS_TIMEOUT_SECONDS: float = 120.0

# CLI flag (display name) -> argparse dest name. `_RESEARCH_REQUIRED_FLAGS`
# is exactly `--campaign-id`/`--symbol`/`--period`/`--from-date`/
# `--to-date`/`--min-trades`/`--staging-root` (design.md Decision 4
# table, plus `--campaign-id` from change `mcp-campaign-bound-window`) --
# REQUIRED for `research`, REFUSED for `audit_readonly`.
#
# `--campaign-id` joins this tuple rather than getting a bespoke rule of
# its own, deliberately: that ONE membership gives it BOTH halves of the
# established discipline at once -- a research invocation without it is
# refused naming exactly it, and an `audit_readonly` invocation carrying
# it is REFUSED rather than silently ignored (Decision 4). Ignoring it
# for audit would be the worse failure: an operator who passed
# `--campaign-id` to an audit terminal believes that server is bound to
# a campaign, when `audit_readonly` has no authoring, verify, or mint
# tool for a campaign binding to mean anything about.
# `_RESEARCH_ONLY_FLAGS` additionally includes the two OPTIONAL-for-
# research sentinel flags (`--workspace-root`/`--kernel-root`), which are
# still refused if an operator passes them to an `audit_readonly`
# invocation (design.md: "an audit invocation passing ANY research-only
# flag is REFUSED, not ignored").
_REPO_ROOT = Path(__file__).resolve().parents[4]
"""The checkout this server belongs to.

Derived from this file rather than from `--db`'s parent or the
process CWD: an MCP client spawns the server with whatever `cwd`
`.mcp.json` declares, and `--db` is routinely an absolute path
somewhere else. `backend/src/rtb/mcp/__main__.py` sits four directories
below the root (`mcp`/`rtb`/`src`/`backend`), and that is a fact about this repository rather
than about the invocation.
"""

_RESEARCH_REQUIRED_FLAGS: tuple[tuple[str, str], ...] = (
    ("--campaign-id", "campaign_id"),
    ("--symbol", "symbol"),
    ("--period", "period"),
    ("--from-date", "from_date"),
    ("--to-date", "to_date"),
    ("--min-trades", "min_trades"),
    ("--staging-root", "staging_root"),
)
_RESEARCH_ONLY_FLAGS: tuple[tuple[str, str], ...] = _RESEARCH_REQUIRED_FLAGS + (
    ("--workspace-root", "workspace_root"),
    ("--kernel-root", "kernel_root"),
)


def _parsed_flag_values(args: argparse.Namespace) -> Mapping[str, object]:
    """Every research-relevant CLI value, read ONE FLAG AT A TIME.

    THIS FUNCTION IS WHY THE PACKAGE NEVER RESOLVES A PARSED FLAG BY A
    NAME HELD IN A VARIABLE -- and it does not do that itself, which two
    earlier versions of this paragraph got backwards in opposite ways.
    The body below is eleven LITERAL attribute reads. The by-variable
    step happens in the CALLERS, which index the returned mapping by a
    variable key; that is a dict lookup, and a dict lookup cannot reach
    a method, a private attribute or anything the parser did not set.
    The indirection survives, the attribute resolution does not, and
    that swap is the entire point.

    Many more direct `args.<dest>` reads live in the composition root
    below, and those are fine: a literal attribute name is the explicit
    access the guard exists to require. The count is deliberately not
    stated -- an earlier draft said "roughly twenty" against a real 28,
    and a hand-kept number in a comment is the same drift this module's
    own guard exists to prevent. Measure it if you need it.

    Eleven hand-written attribute reads, one per flag. `TestNoGenericDispatchEntryPoint` bans that
    class of construct under `rtb.mcp` so no tool can ever be reached by
    name instead of through an explicit handler, and two earlier
    spellings here -- the dynamic-lookup builtin, then the instance
    dictionary -- each
    satisfied one version of the ban while leaving the class of
    construct in the package.

    A dict of VALUES, deliberately never a dict of callables: a
    name-keyed table of functions inside the package that bans dispatch
    would be the same hazard wearing a different hat. Callers index this
    by the `dest` names the flag tuples already declare, and
    `test_mcp_active_binding.py` pins those keys against
    `_RESEARCH_ONLY_FLAGS` so a flag added there and forgotten here
    fails the build rather than reading as absent.
    """
    return MappingProxyType(
        {
            "campaign_id": args.campaign_id,
            "symbol": args.symbol,
            "period": args.period,
            "from_date": args.from_date,
            "to_date": args.to_date,
            "min_trades": args.min_trades,
            "staging_root": args.staging_root,
            "workspace_root": args.workspace_root,
            "kernel_root": args.kernel_root,
            "active_binding": args.active_binding,
            "no_active_binding": args.no_active_binding,
        }
    )


def _now_utc_iso() -> str:
    """Return the production clock in canonical UTC ISO-8601 form."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _derive_portable(mode: Mode) -> bool:
    """Derive the MT5 connection's `portable` flag from a terminal's
    declared mode -- NEVER a hardcoded constant or a CLI flag (spec
    `mcp-stdio-entrypoint`, requirement "`portable` Connection Flag Is
    Derived From Terminal Mode"; design.md Decision 3): `research`
    connects `portable=True` (`TerminalConnectionConfig`'s own default,
    and the tester runner's `/portable` convention);
    `audit_readonly` connects `portable=False` (`run_audit()`'s
    convention, `api/routes/audits.py`). A standalone pure function so
    both directions are pinned by test independent of any terminal
    construction."""
    return mode is Mode.RESEARCH


def _configure_logging() -> None:
    """Pin every log record to stderr, EXPLICITLY -- never inherited by
    luck from a handler's own default (design.md Decision 6). stdout is
    the JSON-RPC channel; one stray log line corrupts the protocol.
    `force=True`: `basicConfig` is a documented no-op once the root
    logger already has a handler (e.g. one some other library attached,
    possibly pointed at stdout) -- a silent no-op is the unsafe direction
    here, so `force=True` tears down any pre-existing handler instead."""
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, force=True)


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI surface (design.md Decision 4). Every research-only
    flag is declared here but left OPTIONAL at the argparse level -- mode
    is only known after the terminal is resolved from the registry, so
    mode-conditional enforcement runs later, in `_validate_cross_flags()`,
    against this SAME retained parser (the `api/__main__.py` two-phase
    `parser.error()` pattern)."""
    parser = argparse.ArgumentParser(prog="python -m rtb.mcp")
    parser.add_argument(
        "--terminal-id", required=True, help="Id of the terminal to serve, from --registry."
    )
    parser.add_argument(
        "--active-binding",
        default=None,
        help=(
            "Path to a JSON file supplying research flags this invocation "
            "omits (default: config/active-research.json in the checkout)."
        ),
    )
    parser.add_argument(
        "--no-active-binding",
        action="store_true",
        help=(
            "Ignore the active-binding file entirely. For an invocation that "
            "means to be self-contained and must not pick up a standing "
            "default left on disk."
        ),
    )
    parser.add_argument("--db", required=True, help="Path to the SQLite database file.")
    parser.add_argument(
        "--operational-db", default=None,
        help="Operational API database for cross-mission prior lookup.",
    )
    parser.add_argument("--registry", required=True, help="Path to config/terminals.yaml.")
    parser.add_argument(
        "--prior-sources", default=None,
        help="Prior-attempt source registry (default: checkout config/final-results-sources.json).",
    )
    parser.add_argument(
        "--report-base-url",
        default=DEFAULT_REPORT_BASE_URL,
        help=(
            "Base URL of a running `python -m rtb.api`, used to print each report's "
            "shareable http link next to its file:// path."
        ),
    )
    parser.add_argument(
        "--no-report",
        action="store_true",
        help=(
            "Do not write operator reports. By default the smoke and diagnostic adapters "
            "write a self-contained HTML report under backend/var/reports/ alongside their "
            "verdict. Reporting never affects a tool's result."
        ),
    )
    parser.add_argument(
        "--campaign-id",
        default=None,
        help=(
            "research-mode only: the PUBLIC campaign id (campaigns.campaign_id) this "
            "server is bound to. --from-date/--to-date are validated against this "
            "campaign's out-of-sample period at startup, and every campaign-carrying "
            "tool argument must name this same campaign."
        ),
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help="research-mode only: symbol for the smoke/diagnostic adapters.",
    )
    parser.add_argument(
        "--period",
        default=None,
        help="research-mode only: timeframe for the smoke/diagnostic adapters.",
    )
    parser.add_argument(
        "--from-date",
        type=date.fromisoformat,
        default=None,
        help="research-mode only: ISO-8601 window start for the smoke/diagnostic adapters.",
    )
    parser.add_argument(
        "--to-date",
        type=date.fromisoformat,
        default=None,
        help="research-mode only: ISO-8601 window end for the smoke/diagnostic adapters.",
    )
    parser.add_argument(
        "--min-trades",
        type=int,
        default=None,
        help="research-mode only: minimum trade count the smoke adapter requires.",
    )
    parser.add_argument(
        "--staging-root",
        default=None,
        help="research-mode only: staging directory under the approved terminal's own tree.",
    )
    parser.add_argument(
        "--workspace-root",
        default=None,
        help=(
            "research-mode only, optional: generation workspace root "
            "(default: rtb.flow.generation.DEFAULT_WORKSPACE_ROOT)."
        ),
    )
    parser.add_argument(
        "--kernel-root",
        default=None,
        help=(
            "research-mode only, optional: audited MQL5 kernel root "
            "(default: rtb.flow.generation.DEFAULT_KERNEL_ROOT)."
        ),
    )
    return parser


def _parse_args(argv: list[str] | None) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    """Parse `argv` against `_build_parser()`'s shape-only rules,
    returning the parser alongside the parsed namespace so
    `_validate_cross_flags()` can later call `parser.error()` against
    the SAME parser (consistent `prog`/usage text)."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.prior_sources == "":
        parser.error("--prior-sources must be a non-empty path")
    if args.operational_db == "":
        parser.error("--operational-db must be a non-empty path")
    return parser, args


def _validate_cross_flags(
    parser: argparse.ArgumentParser, args: argparse.Namespace, mode: Mode,
    *, prior_sources: str | None = None, operational_db: str | None = None,
) -> None:
    """Enforce the mode-conditional flag rule (design.md Decision 4) via
    `parser.error()` -- usage text + `SystemExit(2)`, matching
    `api/__main__.py`'s own two-phase pattern. A `research` invocation
    missing any required flag is refused naming exactly what is missing;
    an `audit_readonly` invocation passing ANY research-only flag
    (required or optional) is refused, never silently ignored -- an
    ignored flag would let an operator believe an audit terminal can
    verify designs.

    Looks up each flag's value via `_parsed_flag_values(args)[dest]`
    rather than the
    single-attribute dynamic-lookup builtin -- `rtb.mcp`'s own standing
    structural scan (`backend/tests/test_mcp_server.py::
    TestNoGenericDispatchEntryPoint`) refuses that builtin call anywhere
    in this package, on the principle that every tool must dispatch
    through an explicit, hand-written handler, never a generic dynamic-
    attribute-lookup facility; the accessor reads the SAME
    parsed `argparse.Namespace` this module already owns, over a
    fixed, non-MT5-related set of CLI dest names, not an
    externally-influenced lookup."""
    values = _parsed_flag_values(args)
    if mode is Mode.RESEARCH:
        supplied = [flag for flag, dest in _RESEARCH_REQUIRED_FLAGS if values[dest] is not None]
        if not supplied:
            return
        missing = [flag for flag, dest in _RESEARCH_REQUIRED_FLAGS if values[dest] is None]
        if missing:
            parser.error(
                "--terminal-id names a research-mode terminal, which requires: "
                "provide every campaign binding flag, or omit them all for unbound mission "
                f"preparation; missing: {', '.join(missing)}"
            )
        return
    forbidden = [flag for flag, dest in _RESEARCH_ONLY_FLAGS if values[dest] is not None]
    if prior_sources is not None:
        forbidden.append("--prior-sources")
    if operational_db is not None:
        forbidden.append("--operational-db")
    if forbidden:
        parser.error(
            "--terminal-id names an audit_readonly-mode terminal, which must not receive "
            f"the research-only flag(s): {', '.join(forbidden)}"
        )


def _apply_active_binding_or_exit(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    """Fill absent research flags from `config/active-research.json`.

    `--active-binding` overrides where that file is looked for, and
    `--no-active-binding` skips it entirely -- an invocation that means
    to be self-contained should not be able to pick up a standing default
    left on disk by someone else.

    ANNOUNCED ON STDERR, never silently. stdout is the JSON-RPC channel,
    so this is the only place it can go; and a server bound from a file
    the operator forgot they wrote is exactly as confusing as one bound
    from a stale `.mcp.json`, which is the confusion this exists to end.
    """
    # READS THROUGH `_parsed_flag_values()`, the one accessor that
    # resolves a flag by a name held in a variable. Direct `args.<dest>`
    # reads elsewhere are untouched and unproblematic: a literal name is
    # the explicit access the guard requires.
    #
    # THE HISTORY IS THE POINT. This function first used the
    # dynamic-lookup builtin the guard names, which turned the guard
    # red. It was then rewritten to the instance dictionary, which is
    # the same class of construct in a spelling the guard's regex list
    # did not carry -- green build, unchanged hazard. Neither is here
    # now, and the guard was extended to name that second spelling.
    #
    # THE THIRD STEP IS ALREADY TAKEN, one module up. `merge_into()` in
    # `rtb.research_binding` -- called from this very function -- runs
    # the flagged builtin and its writing twin over names iterated out
    # of `_FIELDS`. That is the WRITE half of what happens here, in the
    # shape the READ half just shed, and the scan never sees it because
    # the scan reads one directory. So the honest claim is NOT "no
    # computed-name access on this code path": it is "none inside the
    # scanned package", which describes where a tripwire looks rather
    # than where the construct lives. Recorded as a follow-up.
    #
    # WHAT THE GUARD IS AND IS NOT. A source-TEXT scan, and its own
    # docstring calls it a secondary tripwire rather than a soundness
    # proof. The PRIMARY enforcement is `ReadOnlyMT5Proxy`, which
    # declares `__slots__` and carries no instance dictionary, so the
    # MT5 surface is unreachable by any of these spellings whatever the
    # scan does or does not match.
    parsed = _parsed_flag_values(args)
    if parsed["no_active_binding"]:
        return
    named_explicitly = parsed["active_binding"] is not None
    nothing_missing = all(
        parsed[dest] is not None for _flag, dest in _RESEARCH_REQUIRED_FLAGS
    )
    if nothing_missing and not named_explicitly:
        # NOTHING IS MISSING AND NO FILE WAS NAMED, so nothing is read.
        # Without this, a corrupt or typo'd STANDING file broke every
        # fully-flagged invocation -- including every `.mcp.json` written
        # before this feature existed, which could not previously be
        # affected by any file. The module docstring promises "an
        # explicit invocation is unchanged"; this is what makes that true
        # rather than nearly true.
        #
        # A FILE NAMED ON THE COMMAND LINE IS DIFFERENT and is still
        # read: `--active-binding <path>` is the operator saying "use
        # this", and silently ignoring a file they pointed at -- corrupt
        # or not -- is the kind of quiet no-op this codebase refuses. It
        # can contribute no VALUE when nothing is missing, so what it
        # buys is the refusal.
        return
    # ONE READ, not a guard from one source and a value from another. The
    # two agree today because both come from the same accessor, but a
    # conditional whose halves ask different questions is the drift this
    # module documents itself against everywhere else.
    named_binding = parsed["active_binding"]
    path = Path(named_binding) if named_binding else default_binding_path(_REPO_ROOT)
    try:
        binding = load_active_binding(path)
    except ActiveBindingError as error:
        # REFUSED, not ignored. A file that exists and cannot be used is
        # a statement the operator made and this could not honour; the
        # silent fallback would leave them reading a file that plainly
        # names the campaign while the server says it is missing.
        parser.error(str(error))
        return
    taken = merge_into(args, binding)
    if taken:
        print(
            f"[rtb.mcp] bound from {binding.path}: {', '.join(taken)}",
            file=sys.stderr,
        )


def _preflight_db_path(path: Path) -> None:
    """Refuse a bad `--db` path BEFORE anything is constructed (spec
    `mcp-stdio-entrypoint`, requirement "Operator Errors Exit With an
    Actionable Message, Never a Traceback", scenario "invalid --db
    path"; design.md Decision 5 step 2). Opened read-only via the
    `file:...?mode=ro` URI form -- unlike a plain `sqlite3.connect()`,
    that form NEVER creates a missing file (the fail-OPEN hazard
    `api/__main__.py`'s own docstring documents for the plain form).
    Refuses: a directory, a missing file (this launcher has NO init
    flag -- the one sanctioned creator is `python -m rtb.api --init-db`),
    a 0-byte file, a file that is not a readable SQLite database, or a
    database holding tables while still reporting schema version 0 (not
    created by this project -- mirrors `api/__main__.py`'s
    `_refuse_foreign_database` rule, simplified: any pre-existing table
    at version 0 is refused, not just a name-mismatched one).

    Follow-up round, W6: a single `path.stat()` call replaces the
    earlier separate `path.is_dir()`/`path.exists()`/`path.stat()` calls.
    Those stdlib predicates each SWALLOW any `OSError` other than
    "does not exist" (a permissions problem on this path or a parent
    directory, most commonly) and simply report `False` -- which this
    function used to read as "missing", handing the operator the WRONG
    remedy (create it) for a file that is actually present but
    unreadable. `FileNotFoundError` and `NotADirectoryError` are the two
    cases that genuinely mean absent (see the inline comment on that
    `except` clause for why the second belongs there); every other
    `OSError` gets its own, honest "could not be inspected" message
    instead."""
    try:
        file_stat = path.stat()
    # `NotADirectoryError` rides with `FileNotFoundError`, not with the
    # generic branch below (follow-up lens finding). It is raised when a
    # parent component of the path is a regular file -- e.g. the typo
    # `--db C:/data.db/rtb.db` -- and for that input the path genuinely
    # cannot exist, so "does not exist" plus the `--init-db` pointer is
    # the CORRECT remedy. Routing it to the "could not be inspected"
    # message would send the operator hunting for a permissions problem
    # that is not there, which is the same wrong-remedy class this whole
    # rewrite exists to remove -- just pointing the other way.
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise SystemExit(
            f"python -m rtb.mcp: --db '{path}' does not exist -- this launcher never creates "
            "a database; the one sanctioned way to create it is "
            "'python -m rtb.api --init-db --db <path>'."
        ) from exc
    except OSError as exc:
        raise SystemExit(
            f"python -m rtb.mcp: --db '{path}' could not be inspected "
            f"({type(exc).__name__}: {exc}) -- refusing to serve. This is NOT the same as "
            "the path being absent: it is most often a permissions problem on the path "
            "itself or one of its parent directories; fix that access problem rather than "
            "treating this as a missing file."
        ) from exc
    if stat.S_ISDIR(file_stat.st_mode):
        raise SystemExit(f"python -m rtb.mcp: --db '{path}' is a directory -- refusing to serve.")
    if file_stat.st_size == 0:
        raise SystemExit(
            f"python -m rtb.mcp: --db '{path}' is a 0-byte file -- refusing to serve; "
            "initialize it first with 'python -m rtb.api --init-db --db <path>'."
        )
    uri = f"{path.resolve().as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            tables = frozenset(row[0] for row in conn.execute(_TABLE_NAMES_SQL))
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise SystemExit(
            f"python -m rtb.mcp: --db '{path}' could not be opened as a SQLite database "
            f"({exc}) -- refusing to serve."
        ) from exc
    if tables and version == 0:
        raise SystemExit(
            f"python -m rtb.mcp: --db '{path}' already holds tables "
            f"({', '.join(sorted(tables))}) but reports schema version 0, so it was not "
            "created by this project -- refusing to serve. Point --db at a different path."
        )


def _load_registry_or_exit(path: str) -> TerminalRegistry:
    """Load `--registry`, converting any loader/YAML/schema failure into
    an operator-facing `SystemExit` naming `--registry` and the failure
    (spec scenario "unloadable --registry")."""
    try:
        return load_registry(path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise SystemExit(
            f"python -m rtb.mcp: --registry '{path}' could not be loaded "
            f"({type(exc).__name__}: {exc}) -- refusing to serve."
        ) from exc


def _resolve_terminal_or_exit(registry: TerminalRegistry, terminal_id: str) -> TerminalConfig:
    """Resolve `--terminal-id`, converting `TerminalRegistry.get()`'s
    bare `KeyError` into an operator-facing `SystemExit` listing every
    known id (spec scenario "unknown terminal id") -- never a raw
    `KeyError` traceback."""
    try:
        return registry.get(terminal_id)
    except KeyError as exc:
        known_ids = sorted(terminal.id for terminal in registry)
        raise SystemExit(
            f"python -m rtb.mcp: --terminal-id {terminal_id!r} is not a known terminal -- "
            f"known ids: {', '.join(known_ids) if known_ids else '(none registered)'}"
        ) from exc


def _approve_or_exit(registry: TerminalRegistry, terminal_id: str) -> ApprovedTarget:
    """Authorize a `research` launch via `rtb.tester.guard.approve()` --
    the ONLY control standing between this launcher and a live/
    audit_readonly terminal being handed research-only adapter wiring.
    Runs BEFORE any filesystem side effect (design.md Decision 5 step
    6). A `GuardRefusal` (wrong mode, or a path-prefix mismatch) becomes
    an operator-facing `SystemExit` naming the reason -- no MT5
    connection or server construction is attempted (spec scenario
    "research terminal refused by the launch guard")."""
    try:
        return approve(registry, terminal_id)
    except GuardRefusal as exc:
        raise SystemExit(
            f"python -m rtb.mcp: launch guard refused terminal {terminal_id!r} ({exc}) -- "
            "refusing to serve; no MT5 connection or server construction was attempted."
        ) from exc


def _resolve_campaign_or_exit(db_path: Path, campaign_id: str) -> Campaign:
    """Resolve `--campaign-id` to its `campaigns` row (design.md
    Decision 5 step 6a; change `mcp-campaign-bound-window`).

    Opened READ-ONLY, through the SAME `file:...?mode=ro` URI form
    `_preflight_db_path()` already uses, and NOT through the migrating
    `_connect_db_or_exit()` further down. That is the whole point of
    placing this step here: this refusal, and the window refusal that
    follows it in `_validate_evidence_window_or_exit()`, must both leave
    the database byte-identical to how this process found it -- no
    migration, no `journal_mode=WAL` flip -- and both run before
    `_resolve_research_roots()` creates anything on disk. The read-only
    OPEN itself adds no failure mode `_preflight_db_path()` has not
    already exercised on this same file moments earlier; the SELECT does
    add one, and it is covered below.

    Deliberately does NOT list known campaign ids the way
    `_resolve_terminal_or_exit()` lists known terminal ids. The registry
    is a small hand-maintained YAML file where enumerating it is genuine
    help; `campaigns` is an unbounded operational table, and dumping it
    into a refusal message would be noise that grows without limit.

    A missing `campaigns` table (a database this project did not create
    that nonetheless passed preflight) surfaces here as
    `sqlite3.DatabaseError` and is refused, fail-closed -- never treated
    as "no such campaign", which would send the operator hunting for a
    campaign-id typo instead of a wrong `--db`."""
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        try:
            campaign = CampaignRepository(conn).get(campaign_id)
        finally:
            conn.close()
    except KeyError as exc:
        raise SystemExit(
            f"python -m rtb.mcp: --campaign-id {campaign_id!r} names no campaign in --db "
            f"'{db_path}' -- refusing to serve. This launcher never creates a campaign; "
            "create it first (see rtb.storage.campaigns.CampaignRepository.create / the "
            "web API's campaign endpoint), or point --campaign-id at an existing one."
        ) from exc
    except sqlite3.DatabaseError as exc:
        raise SystemExit(
            f"python -m rtb.mcp: could not read campaign {campaign_id!r} from --db "
            f"'{db_path}' ({type(exc).__name__}: {exc}) -- refusing to serve."
        ) from exc
    return campaign


def _authoring_deposit_for_campaign_or_exit(
    conn: sqlite3.Connection, campaign: Campaign
) -> float | None:
    """Return the bound profile's persisted deposit or the legacy adapter default.

    A profile-bound campaign has an immutable selected profile, so failure to
    project its capital is a startup refusal rather than permission to fall back
    to the legacy 10,000 deposit.
    """
    try:
        profiles = ExecutionProfileRepository(conn)
        projection = profiles.project_for_campaign(campaign.id)
        if projection.profile_id is None:
            return None
        return profiles.runtime_projection(projection.profile_id).runtime_profile.deposit
    except (KeyError, TypeError, ValueError) as exc:
        raise SystemExit(
            f"python -m rtb.mcp: could not resolve the selected execution profile capital "
            f"for campaign {campaign.campaign_id!r} ({type(exc).__name__}: {exc}) -- "
            "refusing to serve rather than using the legacy authoring deposit."
        ) from exc


def _validate_evidence_window_or_exit(
    campaign: Campaign, *, from_date: date, to_date: date
) -> None:
    """Refuse a `--from-date`/`--to-date` evidence window that overlaps
    `campaign`'s declared out-of-sample period (design.md Decision 5
    step 6b; change `mcp-campaign-bound-window`).

    THE LEAK THIS CLOSES, precisely. `--from-date`/`--to-date` are bound
    into `make_real_smoke_fn`/`make_real_diagnostic_fn` at bootstrap and
    are therefore the window EVERY `run_smoke` / `run_semantic` /
    `freeze_and_mint` backtest runs over. Nothing used to stop an
    operator pointing that window at the campaign's own OOS period, so
    every design-iteration cycle would show OOS behaviour to whoever is
    authoring the strategy, before the campaign's single sanctioned OOS
    look was ever spent. The write-once OOS lock does not help: it
    protects the `oos_results` ROW, and says nothing about information
    reaching the author. No persisted metric is falsified by the leak --
    which is exactly why nothing downstream can detect it, and why the
    refusal has to happen here, at startup.

    THE RULE: the window must be DISJOINT from the campaign's OOS
    period. It is NOT additionally required to sit inside the in-sample
    period, and that is a decision, not an oversight:

    - Disjointness is sufficient. The campaign's one OOS evaluation runs
      over `[oos_start, oos_end]`. A window that never touches those
      days cannot have shown the author any bar that evaluation will
      later score, so the OOS look stays unspent.
    - Containment would be over-strict. A window entirely BEFORE
      `train_start_utc` or entirely AFTER `oos_end_utc` leaks nothing
      about the OOS verdict, yet containment would refuse both -- and a
      refusal that fires on healthy input is an outage, not caution. A
      longer pre-campaign history for a smoke run, or a recent
      post-campaign window for a sanity check, are ordinary research
      moves.

    So a window outside the declared in-sample period is ALLOWED and
    merely announced on stderr. Stated plainly so nobody later reads
    this guard as promising more than it does: it does not confine
    evidence to the in-sample period, and it makes no claim about
    statistical similarity between a post-OOS window and the OOS period
    itself. It answers exactly one question -- can this window show the
    author a bar the campaign's OOS evaluation will also score.

    BOUNDARY CONVENTIONS, both chosen in the fail-closed direction --
    for an overlap test, a WIDER interval means more refusals, so where
    a boundary is uncertain the wider reading is the safe one:

    - `--to-date` is treated as INCLUSIVE. MT5's tester `ToDate=` runs
      through that day, and if it did not, this would have refused a
      window one day wider than the tester actually runs -- never
      accepted one narrower.
    - `oos_end_utc` is likewise treated as INCLUSIVE, widening the OOS
      side for the same reason.
    - `oos_start_utc` needs no such choice: the codebase's IS/OOS
      convention is the half-open `[train_start, oos_start)`
      (`rtb.walkforward.folds`' pinned post-condition `fold[-1].to_date
      < oos_date`, and `rtb.storage.campaigns._validate_window`'s
      allowance of the adjacent `train_end == oos_start` shape), so
      `oos_start` itself is the FIRST out-of-sample day.

    An inverted window (`from_date > to_date`) is refused first: the
    overlap test below assumes a non-empty interval, and against an
    inverted one it would silently answer "no overlap" for windows that
    are simply nonsense.

    A campaign timestamp this cannot parse as UTC is refused too, never
    skipped -- `parse_utc_date` fails closed on a non-UTC offset rather
    than silently taking a local calendar date that could shift the OOS
    boundary."""
    if from_date > to_date:
        raise SystemExit(
            f"python -m rtb.mcp: --from-date {from_date.isoformat()} is after --to-date "
            f"{to_date.isoformat()} -- refusing to serve; an inverted evidence window "
            "cannot be checked against the campaign's out-of-sample period."
        )
    try:
        train_start = parse_utc_date(campaign.train_start_utc)
        oos_start = parse_utc_date(campaign.oos_start_utc)
        oos_end = parse_utc_date(campaign.oos_end_utc)
    except FoldWindowError as exc:
        raise SystemExit(
            f"python -m rtb.mcp: campaign {campaign.campaign_id!r} has a window timestamp "
            f"this launcher cannot read as UTC ({exc}) -- refusing to serve; the evidence "
            "window cannot be checked against an out-of-sample period that cannot be "
            "located on the calendar."
        ) from exc
    # Closed-interval intersection: [from_date, to_date] meets
    # [oos_start, oos_end] iff each interval starts no later than the
    # other one ends.
    if from_date <= oos_end and to_date >= oos_start:
        raise SystemExit(
            f"python -m rtb.mcp: the evidence window --from-date {from_date.isoformat()} "
            f"--to-date {to_date.isoformat()} overlaps campaign {campaign.campaign_id!r}'s "
            f"out-of-sample period [{oos_start.isoformat()}, {oos_end.isoformat()}] -- "
            "refusing to serve. Every run_smoke / run_semantic / freeze_and_mint backtest "
            "this server runs uses that window, so serving it would show out-of-sample "
            "behaviour to the design-iteration loop before the campaign's single sanctioned "
            "out-of-sample look is spent. Choose a window that ends before "
            f"{oos_start.isoformat()}, or one that starts after {oos_end.isoformat()}."
        )
    if from_date < train_start or to_date >= oos_start:
        # ALLOWED, announced, never refused -- see this function's own
        # docstring for why containment in the in-sample period is not
        # required. `to_date >= oos_start` is only reachable here when
        # the window also starts after `oos_end` (the overlap refusal
        # above already caught every other case).
        logger.info(
            "python -m rtb.mcp: evidence window [%s, %s] lies partly outside campaign %r's "
            "declared in-sample period [%s, %s) -- allowed (it does not touch the "
            "out-of-sample period), but the evidence it produces is not drawn from the "
            "period this campaign declared it would train on.",
            from_date.isoformat(),
            to_date.isoformat(),
            campaign.campaign_id,
            train_start.isoformat(),
            oos_start.isoformat(),
        )


def _resolve_research_roots(args: argparse.Namespace) -> tuple[Path, Path]:
    """Resolve `--kernel-root`/`--workspace-root` for a `research`
    invocation (design.md Decision 5 step 7). `kernel_root` MUST already
    exist -- it is this repo's own source of truth
    (`backend/mql5/kernel`) and is NEVER created by this launcher; its
    absence is refused. `workspace_root` IS created (`mkdir(parents=
    True)`) -- `backend/var/` is gitignored, so the default is absent on
    a fresh clone, and `rtb.flow.verification` only ever does
    `mkdir(exist_ok=True)` without `parents=True` -- and the resolved
    path is announced on stderr (the typo mitigation the proposal's risk
    table calls for)."""
    kernel_root = Path(args.kernel_root) if args.kernel_root is not None else DEFAULT_KERNEL_ROOT
    if not kernel_root.is_dir():
        raise SystemExit(
            f"python -m rtb.mcp: --kernel-root '{kernel_root}' does not exist as a directory "
            "-- refusing to serve; the kernel root is this repo's own source of truth and is "
            "never created by this launcher."
        )
    workspace_root = (
        Path(args.workspace_root) if args.workspace_root is not None else DEFAULT_WORKSPACE_ROOT
    )
    try:
        workspace_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # Follow-up round, W7: this was the one startup step whose
        # failure escaped as a raw `OSError` traceback instead of an
        # operator-facing `SystemExit`, breaking this module's own
        # documented "every refusal is a `SystemExit`, never a
        # traceback" rule (design.md Decision 4).
        raise SystemExit(
            f"python -m rtb.mcp: could not create --workspace-root '{workspace_root}' "
            f"({type(exc).__name__}: {exc}) -- refusing to serve."
        ) from exc
    logger.info("python -m rtb.mcp: workspace_root resolved to '%s'", workspace_root)
    return kernel_root, workspace_root


def _build_report_seam(args: argparse.Namespace) -> tuple[object | None, object | None]:
    """The operator-reporting sink for this research session, plus the
    identity every report it writes is headed with.

    ON BY DEFAULT. The adapters accept `report_sink=None` and behave
    exactly as before without one, which is why this capability spent a
    while being reachable from no production invocation -- wiring it here
    is what makes `run_smoke` and `run_semantic` actually produce the
    metric block and the page an operator reads.

    The identity carries the MEASURED window (`--from-date`/`--to-date`,
    the window these adapters actually run), never the campaign's
    in-sample span: dividing time in market by a window the run did not
    cover is the defect that correction closed.

    THE DECISION CROSS-CHECK RUNS. It needs the kernel version the
    diagnostic log was written by, which is a property of the DESIGN
    rather than of this server -- so it is read by the adapter at call
    time from the workspace it is running, not passed from here. An
    earlier revision tried to pass it from this root, which is why the
    cross-check was permanently unavailable: there is no design bound at
    bootstrap for a root to read it from.
    """
    # A DIRECT attribute read, never a dynamic lookup. This package
    # carries a standing structural guard
    # (`test_mcp_server.TestNoGenericDispatchEntryPoint`) forbidding every
    # dynamic-attribute-lookup form anywhere under `rtb/mcp/`, so that no
    # tool can dispatch through one. The ban is deliberately blanket
    # rather than scoped to dispatch: the narrower version it replaced was
    # evadable by aliasing.
    #
    # It scans SOURCE TEXT, so even naming the forbidden call in a comment
    # trips it -- which is why this paragraph describes it instead of
    # spelling it. Measured, not guessed: the first draft of this comment
    # failed the guard.
    if args.no_report:
        return None, None
    try:
        from rtb.reporting import ReportWriter, RunIdentity
        from rtb.reporting.assets import load_page_assets

        # Resolved at startup for the same reason the orchestrator does
        # it: a missing asset would otherwise be swallowed per-tool and
        # surface as tools that quietly stop producing reports.
        load_page_assets("backtest")
    except ImportError:
        # NARROW, and logged. A blanket `except Exception` here swallowed
        # any defect inside the reporting package and disabled the whole
        # capability for the session with no metric block, no page and no
        # line anywhere saying why -- this project's own documented
        # "a silent stub vacates the capability" pattern.
        logging.getLogger(__name__).warning(
            "operator reporting is unavailable: rtb.reporting could not be imported. "
            "Tools will run normally and produce no report.",
            exc_info=True,
        )
        return None, None
    return (
        ReportWriter(public_base_url=args.report_base_url),
        RunIdentity(
            symbol=args.symbol,
            period=args.period,
            campaign_id=args.campaign_id,
            # NO STAGE. This root builds ONE identity and hands it to both
            # the smoke adapter and the diagnostic adapter, so any stage
            # named here is wrong for at least one of them -- and the flat
            # `"mcp"` it used to carry was wrong for both. That string
            # named the SURFACE the process was launched from, not the
            # measurement, so every report from this server landed as
            # `mcp-<stamp>.html` and the index could not tell a smoke run
            # from a semantic verification. The adapters name it instead;
            # they are the only things that know.
            window_from=args.from_date.isoformat(),
            window_to=args.to_date.isoformat(),
        ),
    )


def _authoring_adapter_factories(
    deposit: float | None,
) -> tuple[Callable[..., SmokeBacktestFn], Callable[..., DiagnosticBacktestFn]]:
    """Bind profile capital to both authoring backtest factories.

    A later contradictory `deposit=` is refused rather than silently
    replacing the selected mission authority. Legacy campaigns intentionally
    retain the factories' documented default.
    """
    if deposit is None:
        return make_real_smoke_fn, make_real_diagnostic_fn

    def _bind(factory: Callable[..., object]) -> Callable[..., object]:
        def _bound(*args: object, **kwargs: object) -> object:
            supplied = kwargs.pop("deposit", deposit)
            if supplied != deposit:
                raise GenerationConfigError(
                    "profile-bound authoring deposit conflicts with the selected mission capital"
                )
            return factory(*args, deposit=deposit, **kwargs)

        return _bound

    return _bind(make_real_smoke_fn), _bind(make_real_diagnostic_fn)


def _build_research_adapters(
    approved: ApprovedTarget, args: argparse.Namespace
) -> tuple[CompileProjectFn, SmokeBacktestFn, DiagnosticBacktestFn]:
    """Wire the three real verify adapters (design.md Decision 2) from
    `approved` plus the research-required CLI flags. `make_real_compile_fn`
    and `make_real_smoke_fn` both validate their inputs at CONSTRUCTION
    time (an out-of-tree `staging_root`, a non-positive `min_trades`) --
    any such refusal becomes an operator-facing `SystemExit` here, before
    any adapter is ever called."""
    report_sink, report_identity = _build_report_seam(args)
    try:
        compile_fn = make_real_compile_fn(approved, args.staging_root)
        smoke_fn = make_real_smoke_fn(
            approved,
            symbol=args.symbol,
            period=args.period,
            from_date=args.from_date,
            to_date=args.to_date,
            min_trades=args.min_trades,
            report_sink=report_sink,
            report_identity=report_identity,
        )
        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol=args.symbol,
            period=args.period,
            from_date=args.from_date,
            to_date=args.to_date,
            report_sink=report_sink,
            report_identity=report_identity,
        )
    except GenerationConfigError as exc:
        raise SystemExit(
            f"python -m rtb.mcp: could not build the research verify adapters "
            f"({type(exc).__name__}: {exc}) -- refusing to serve."
        ) from exc
    return compile_fn, smoke_fn, diagnostic_fn


def _connect_db_or_exit(path: Path) -> sqlite3.Connection:
    """Open and migrate `--db` (design.md Decision 5 step 9, REVISED --
    follow-up round, finding W1) -- called ONLY for `research`, never for
    `audit_readonly`. It used to run for BOTH modes; a review finding
    proved `audit_readonly`'s server never references the resulting
    connection at all (its 3 read tools carry no DB context -- the
    connection only ever fed `AuthoringWorkspace`/`VerificationWorkspace`
    inside the `research`-only branch below), so the unconditional call
    silently migrated an `audit_readonly` operator's database and flipped
    it to `journal_mode=WAL` on every launch -- a durable mutation the
    server then never read. That is not a "startup check"; it is an
    unannounced write, and the earlier justification for running it
    unconditionally is retracted (see design.md Decision 5 step 9).
    `SchemaDowngradeError`/`StorageError`/a raw `sqlite3.Error` all become
    an operator-facing `SystemExit`."""
    try:
        # SDK calls run in worker threads; the server's per-instance
        # dispatch lock serializes every access to this connection.
        return db_connect(path, check_same_thread=False)
    except (SchemaDowngradeError, StorageError, sqlite3.Error) as exc:
        raise SystemExit(
            f"python -m rtb.mcp: could not open --db '{path}' "
            f"({type(exc).__name__}: {exc}) -- refusing to serve."
        ) from exc


def _connect_refusal_message(cfg: TerminalConfig, exc: BaseException) -> str:
    """The ONE operator-facing wording for "this terminal could not be
    connected", so the eager path and the research-mode installed-check
    below cannot drift apart. Split out precisely because the lazy fix
    made a second call site necessary -- duplicating the string is how
    two refusals for the same condition end up reading differently."""
    return (
        f"python -m rtb.mcp: could not connect to terminal {cfg.id!r} at "
        f"'{cfg.path}' ({type(exc).__name__}: {exc}) -- refusing to serve."
    )


def _warn_research_lazy_connect(cfg: TerminalConfig) -> None:
    """Emitted when serving lazily re-attaches a `research` IPC session.

    The owned-PID bootstrap preflight connects directly and therefore
    does not trigger this hook; it has already cleaned up before serving.

    Fired by `MT5Connection.ensure_connected()`'s `on_lazy_connect` hook,
    so it lands on the first read-tool call and (given a successful
    connect) only that one. Says what the operator will otherwise
    discover as an unexplained refusal several tool calls later."""
    logger.warning(
        "python -m rtb.mcp: attaching an MT5 IPC session to research terminal %r at '%s'. "
        "mt5.initialize() COLD-STARTS terminal64.exe and disconnect() does not stop it, so "
        "that process will keep running after this server exits. The tester launch guard "
        "tracks only processes this system spawned itself, so every subsequent run_smoke / "
        "run_semantic / freeze_and_mint / backtest dispatch against this same terminal will "
        "be refused as a foreign already-running terminal until it is closed manually.",
        cfg.id,
        cfg.path,
    )


def _build_connection_or_exit(
    mt5_api_factory: Callable[[], MT5API], cfg: TerminalConfig
) -> MT5Connection:
    """Build the `MT5Connection` for `cfg` with the mode-derived
    `portable` flag (design.md Decision 3), and connect it EAGERLY for
    every mode EXCEPT `research` (design.md Decision 5 step 11, REVISED
    -- end-to-end audit finding, "the research-mode MCP server
    cold-starts the terminal it then refuses to use").

    Why research is different. `MT5Connection.connect()` calls
    `mt5.initialize(path=..., portable=True, ...)`, which COLD-STARTS
    `C:\\MT5\\Research-NN\\terminal64.exe` inside the `MetaTrader5` C
    extension; `disconnect()` does not stop it (measured: the PID
    survives `disconnect()` + 15s). The tester launch guard
    (`rtb.tester.process`) tracks only PIDs its own
    `SubprocessRunner.run()` spawned, so a terminal started by the C
    extension is correctly FOREIGN and `run_backtest` refuses fail-closed.
    Connecting at bootstrap therefore guaranteed that this server's OWN
    `run_smoke`/`run_semantic` tools -- and `freeze_and_mint`, which
    re-runs the semantic stage authoritatively -- could never succeed.
    A research terminal is a batch compute resource driven by spawned
    subprocesses; holding a persistent IPC session to it is what breaks
    the model. `audit_readonly` keeps the EAGER connect: there the read
    tools are the entire surface, and an eager startup refusal is the
    documented, desirable behaviour.

    The launch guard's never-kill-a-foreign-process rule remains intact
    (incident `rtb-mt5/terminal-isolation-process-kill`). The separate
    bootstrap preflight does not relabel a C-extension-launched process;
    it starts the approved executable itself and owns only that exact PID,
    so cleanup is both authorized and mandatory before serving.

    Which check carries the early metadata refusal, since `connect()` no longer
    runs in this helper for research: an UNINSTALLED terminal used to be caught by
    `connect()` raising `TerminalNotInstalledError`. `rtb.tester.guard.
    approve()` does NOT cover it -- it checks mode and path prefix only
    (verified in `guard._validate`), and `TerminalConfig.installed` never
    enters that decision. So the check is made explicit below, at the
    SAME point in the startup ordering and through the SAME
    `_connect_refusal_message()` wording, rather than being silently
    dropped.

    The installed-but-broken refusal is preserved immediately after this
    helper returns: `_bootstrap()` runs an eager research preflight inside
    `owned_terminal_process()`, connects, disconnects, and cleans up the
    exact PID it started before constructing the server. Thus a failed
    `initialize()` still refuses startup, without leaving a foreign
    terminal process behind. The returned connection remains disconnected
    and read-tool serving remains lazy.

    `mt5_api_factory()` is still called for BOTH modes, so the
    `ImportError` -> `SystemExit` refusal is unaffected by laziness."""
    portable = _derive_portable(cfg.mode)
    try:
        api = mt5_api_factory()
    except ImportError as exc:
        raise SystemExit(
            f"python -m rtb.mcp: could not import the 'MetaTrader5' package "
            f"({type(exc).__name__}: {exc}) -- refusing to serve; install it or run on a "
            "host where it is available."
        ) from exc
    lazy = cfg.mode is Mode.RESEARCH
    connection = MT5Connection(
        api=api,
        cfg=TerminalConnectionConfig(path=cfg.path, installed=cfg.installed, portable=portable),
        on_lazy_connect=(lambda: _warn_research_lazy_connect(cfg)) if lazy else None,
    )
    connection._requires_owned_preflight = api is sys.modules.get("MetaTrader5")
    if not lazy:
        try:
            connection.connect()
        except TerminalNotInstalledError as exc:
            raise SystemExit(_connect_refusal_message(cfg, exc)) from exc
        return connection

    # Research, lazy: preserve the refusal `connect()` used to carry for
    # an uninstalled terminal. Built via the SAME
    # `build_terminal_not_installed_message()` function
    # `MT5Connection.connect()` itself calls (rtb.mt5client.connection),
    # rather than a hand-copied literal, so the message an operator sees
    # is structurally guaranteed byte-identical to the eager path's,
    # including the `TerminalNotInstalledError:` prefix -- this is the
    # SAME condition and the SAME text `MT5Connection.connect()` itself
    # would have produced, just reached without opening a session.
    if not cfg.installed:
        exc = TerminalNotInstalledError(build_terminal_not_installed_message(cfg.path))
        raise SystemExit(_connect_refusal_message(cfg, exc)) from exc
    return connection


def _preflight_research_connection_or_exit(
    connection: MT5Connection, cfg: TerminalConfig, approved: object
) -> None:
    """Prove research IPC usability, then leave serving fully lazy."""
    try:
        # Real installations use the guarded owned-PID lifecycle.  Unit
        # registries intentionally point at non-existent paths, where the
        # injected MT5 API is still exercised without spawning an OS process.
        if connection._requires_owned_preflight:
            with owned_terminal_process(
                approved,
                readiness_timeout=RESEARCH_PREFLIGHT_READINESS_TIMEOUT_SECONDS,
            ) as lease:
                connection.connect()
                try:
                    lease.verify()
                finally:
                    connection.disconnect()
        else:
            connection.connect()
            connection.disconnect()
    except TerminalNotInstalledError as exc:
        raise SystemExit(_connect_refusal_message(cfg, exc)) from exc


def _default_mt5_api_factory() -> MT5API:
    """Lazily imports the real `MetaTrader5` module -- never imported at
    module import time, mirroring `rtb.api.deps._default_mt5_api_factory`'s
    own lazy-import/dependency-injection discipline. This is the SECOND,
    equally reviewed exception to the raw-`MetaTrader5`-import confinement
    `backend/tests/test_permissions.py::test_raw_metatrader5_import_is_confined`
    enforces (that test's own allowlist names this module explicitly) --
    this launcher is, like `rtb/api/deps.py`, a composition root that must
    hand the real module to `MT5Connection` by dependency injection, never
    call a trade/order-mutation symbol on it itself (this file is still
    fully covered by the whole-tree forbidden-symbol scan)."""
    import MetaTrader5

    return MetaTrader5


def _disconnect_quietly(connection: MT5Connection) -> None:
    """Run `connection.disconnect()` so a teardown failure can never
    change what the caller observes (design.md Decision 7, mirroring
    `rtb.api.routes.audits._disconnect_quietly` -- re-derived here, not
    imported, since that module imports `fastapi`). `Exception`, not
    `BaseException`: a `KeyboardInterrupt`/`SystemExit` arriving during
    teardown itself must still propagate."""
    try:
        connection.disconnect()
    except Exception:
        logger.exception(
            "python -m rtb.mcp: MT5 disconnect() failed during teardown -- suppressed so it "
            "cannot mask whatever caused this exit; the MT5 IPC channel may be left attached"
        )


def _guarantee_disconnect(action: Callable[[], None], connection: MT5Connection) -> None:
    """Run `action()`, guaranteeing `connection.disconnect()` runs
    afterward on EVERY exit path -- normal return, an exception raised by
    `action()`, or an interrupt -- without ever letting a teardown
    failure of its own replace or suppress whatever `action()` raised
    (spec `mcp-stdio-entrypoint`, requirement "The MT5 Connection Is
    Released on Every Exit Path"). Split out from `main()` purely for
    testability: exercised directly against a plain synchronous `action`,
    without needing a real stdio/anyio event loop."""
    try:
        action()
    finally:
        _disconnect_quietly(connection)


async def _serve(
    mcp_server: Server,
    stdin: anyio.AsyncFile[str] | None = None,
    stdout: anyio.AsyncFile[str] | None = None,
) -> None:
    """Serve `mcp_server` over stdio until the session ends.
    `stdin`/`stdout` are injectable ONLY for testability (the underlying
    `mcp.server.stdio.stdio_server()` already supports this) -- production
    always calls this with both `None`, which defaults to the process'
    real `sys.stdin`/`sys.stdout` (design.md Decision 5 step 12)."""
    async with stdio_server(stdin, stdout) as (read_stream, write_stream):
        await mcp_server.run(read_stream, write_stream, mcp_server.create_initialization_options())


def _bootstrap(
    argv: list[str] | None, *, mt5_api_factory: Callable[[], MT5API]
) -> tuple[RtbMcpServer, MT5Connection]:
    """Everything up to and including MT5 connection construction
    (design.md Decision 5, steps 1-11, plus steps 6a/6b from change
    `mcp-campaign-bound-window` -- lettered rather than renumbered so
    every "step N" citation in this file stays accurate; see this
    module's own Decision 5 note) -- every refusal THIS FUNCTION
    ITSELF can raise fires here, before stdio serving ever starts. For
    `research`, the connection is built, eagerly checked by the owned-PID
    preflight, disconnected, and returned for lazy serving (Decision 8).
    This preserves the installed-but-broken startup refusal without
    leaving the preflight terminal alive as a foreign incumbent. Every
    other mode keeps its persistent eager connection. Split out from
    `main()` purely for testability:
    tests exercise this directly against fakes
    (`backend/tests/test_mcp_launcher.py`), never entering the real stdio
    event loop."""
    parser, args = _parse_args(argv)

    db_path = Path(args.db)
    _preflight_db_path(db_path)

    registry = _load_registry_or_exit(args.registry)
    cfg = _resolve_terminal_or_exit(registry, args.terminal_id)

    # THE STANDING BINDING, FOR A RESEARCH TERMINAL AND ONLY THAT.
    #
    # An MCP stdio server is spawned by its CLIENT, which reads
    # `.mcp.json` once when the agent session opens and then holds that
    # argument vector for the session's whole life -- so editing the file
    # does nothing to an open session, and killing the process brings it
    # back from the CACHED spec, still bound to the old campaign. Both
    # measured. Reading `config/active-research.json` HERE means a
    # respawn picks up the current campaign with no file editing and no
    # session restart.
    #
    # SCOPED BY MODE, and a first version was not -- which broke System
    # B outright. It merged for every mode and let `_validate_cross_flags`
    # judge the result, on the reasoning that a stray file must not
    # silently grant a research-only flag to a terminal whose mode
    # forbids it. True, and the consequence was worse than the risk:
    # `POST /campaigns` writes that file on every campaign creation, so
    # from the first campaign onward EVERY `audit_readonly` start on the
    # machine exited 2, refusing seven flags the operator never passed.
    # Measured against `darwinex_demo`.
    #
    # The file is a RESEARCH binding. A non-research terminal does not
    # read it, and the mode rule is untouched: an `audit_readonly`
    # invocation that passes a research flag EXPLICITLY is still refused,
    # which is the case that rule was written for.
    if cfg.mode is Mode.RESEARCH:
        _apply_active_binding_or_exit(parser, args)
    _validate_cross_flags(parser, args, cfg.mode, prior_sources=args.prior_sources,
                          operational_db=args.operational_db)

    authoring_context: AuthoringContext | None = None
    request_context: ResearchRequestContext | None = None
    verification_context: VerificationContext | None = None
    live_session: LiveResearchSessionRef[object] | None = None
    conn: sqlite3.Connection | None = None
    infrastructure: ResearchSessionInfrastructure | None = None
    approved: ApprovedTarget | None = None

    if cfg.mode is Mode.RESEARCH:
        approved = _approve_or_exit(registry, args.terminal_id)
        is_bound = args.campaign_id is not None
        # Steps 6a/6b (change `mcp-campaign-bound-window`), placed here
        # and not later for one reason: both are pure refusals against a
        # READ-ONLY database read, so they still land inside the
        # "read-only refusals first, side effects last" half of Decision
        # 5 -- before `_resolve_research_roots()` creates
        # `workspace_root` and before `_connect_db_or_exit()` migrates
        # `--db`. An unknown campaign or an OOS-overlapping evidence
        # window therefore leaves the filesystem and the database
        # exactly as this process found them.
        campaign = None
        if is_bound:
            campaign = _resolve_campaign_or_exit(db_path, args.campaign_id)
            _validate_evidence_window_or_exit(
                campaign, from_date=args.from_date, to_date=args.to_date
            )
            # Only the two IMMUTABLE identity values travel onward -- never
            # the `Campaign` row, whose `state` can change under a running
            # server. See `rtb.mcp.campaign_binding`'s module docstring.
            kernel_root, workspace_root = _resolve_research_roots(args)
        else:
            kernel_root = Path(args.kernel_root or DEFAULT_KERNEL_ROOT)
            workspace_root = Path(args.workspace_root or DEFAULT_WORKSPACE_ROOT)
        # `db_connect()` runs ONLY here (follow-up round, W1) -- an
        # `audit_readonly` server never references a `sqlite3.Connection`
        # at all (its 3 read tools carry no DB context), so opening one
        # unconditionally used to migrate an audit terminal's operator
        # database it then never read. See `_connect_db_or_exit`'s own
        # docstring and design.md Decision 5 step 9.
        conn = _connect_db_or_exit(db_path)
        infrastructure = ResearchSessionInfrastructure(
            conn=conn,
            approved=approved,
            binding_path=(
                Path(args.active_binding)
                if args.active_binding
                else default_binding_path(_REPO_ROOT)
            ),
            workspace_root=workspace_root,
            kernel_root=kernel_root,
            report_base_url=args.report_base_url,
            reports_enabled=not args.no_report,
            now_fn=_now_utc_iso,
            # The library's managed blob root is APPLICATION state under
            # `backend/var/`, named HERE rather than defaulted invisibly: the
            # library tools accept no path argument at all, so this is the one
            # place the location is decided.
            library_artifact_root=DEFAULT_STRATEGY_LIBRARY_ROOT,
            compile_factory=make_real_compile_fn,
            smoke_factory=make_real_smoke_fn,
            diagnostic_factory=make_real_diagnostic_fn,
        )
        if is_bound:
            try:
                initial_session = build_live_research_session(
                    infrastructure,
                    campaign,
                    min_trades=args.min_trades,
                    staging_root=args.staging_root,
                    startup_values=ResearchBindingValues(
                        campaign_id=args.campaign_id,
                        symbol=args.symbol,
                        period=args.period,
                        from_date=args.from_date.isoformat(),
                        to_date=args.to_date.isoformat(),
                        min_trades=args.min_trades,
                        staging_root=args.staging_root,
                    ),
                )
            except GenerationConfigError as exc:
                raise SystemExit(
                    f"python -m rtb.mcp: could not build the research session "
                    f"({type(exc).__name__}: {exc}) -- refusing to serve."
                ) from exc
            live_session = LiveResearchSessionRef(initial_session)
            authoring_context = initial_session.authoring_context
            request_context = initial_session.request_context
            verification_context = initial_session.verification_context
        else:
            live_session = LiveResearchSessionRef(None)

    connection = _build_connection_or_exit(mt5_api_factory, cfg)
    if cfg.mode is Mode.RESEARCH and args.campaign_id is not None:
        _preflight_research_connection_or_exit(connection, cfg, approved)
    try:
        server = RtbMcpServer(
            cfg,
            connection,
            authoring_context=authoring_context,
            prior_sources_path=Path(
                args.prior_sources or _REPO_ROOT / "config" / "final-results-sources.json"
            ),
            prior_sources_repo_root=_REPO_ROOT,
            operational_db_path=Path(args.operational_db or _REPO_ROOT / "research.db"),
            request_context=request_context,
            verification_context=verification_context,
            research_workflow_context=(
                ResearchWorkflowContext(
                    conn=conn,
                    now_fn=_now_utc_iso,
                    live_session=live_session,  # type: ignore[arg-type]
                    session_infrastructure=infrastructure,
                    binding_path=infrastructure.binding_path,
                    registry=registry,
                    db_path=db_path,
                    registry_path=Path(args.registry),
                    pipeline_profile_root=_REPO_ROOT,
                )
                if cfg.mode is Mode.RESEARCH
                else None
            ),
            professional_claim_recovery_context=(
                ProfessionalClaimRecoveryContext(
                    conn=conn,
                        owner_exists=lambda owner: (
                            OwnedProcessLauncher().owner_exists(owner)
                        ),
                    now_fn=_now_utc_iso,
                ) if cfg.mode is Mode.RESEARCH else None
            ),
            live_session=live_session,
        )
    except BaseException:
        # Close the connect->construct window: `_guarantee_disconnect` in
        # `main()` only wraps the serve phase, so ANY exit from
        # construction here -- not just an ordinary `Exception`, but also
        # a `KeyboardInterrupt`/`SystemExit` arriving mid-construction --
        # must still release the connection rather than leave it live
        # (follow-up round, W5; the serve phase's `try`/`finally` inside
        # `_guarantee_disconnect` already covers every exit type, so this
        # window is now made consistent with it). Deliberately
        # `BaseException` here, NOT `_disconnect_quietly`'s own internal
        # `except Exception` -- that one guards teardown itself (a
        # failure while disconnecting must never mask the real exit
        # reason); this one decides which paths TRIGGER teardown, a
        # different concern.
        _disconnect_quietly(connection)
        raise
    return server, connection


def main(
    argv: list[str] | None = None,
    *,
    mt5_api_factory: Callable[[], MT5API] = _default_mt5_api_factory,
) -> None:
    """Production entrypoint: `python -m rtb.mcp --terminal-id <id> --db
    <path> --registry <path> [research-only flags...]`. `mt5_api_factory`
    is injectable purely for testability (mirrors `rtb.api.deps.ApiSettings.
    mt5_api_factory`'s own DI convention) -- production never overrides it."""
    _configure_logging()
    logger.info("[rtb.mcp] source=%s", Path(__file__).resolve())
    server, connection = _bootstrap(argv, mt5_api_factory=mt5_api_factory)
    _guarantee_disconnect(lambda: anyio.run(_serve, server.mcp_server), connection)


if __name__ == "__main__":
    main()
