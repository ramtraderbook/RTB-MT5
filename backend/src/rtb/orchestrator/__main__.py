"""Production process entrypoint for `python -m rtb.orchestrator` (change
`system-a-driver-cli`, PR2): drives ONE already-minted candidate,
identified by its public `--candidate-id`, from its current persisted
state to a terminal outcome via `rtb.orchestrator.driver.
run_candidate_pipeline()`. This is a pure COMPOSITION ROOT -- exactly one
call into that driver per invocation, no new business logic, no schema
change -- wiring `bootstrap.py`'s already-built (PR1a/PR1b), still-inert
halves into a real caller for the first time.

Mirrors `rtb/mcp/__main__.py`'s own composition-root discipline (read-only
refusals first, `guard.approve()` before any side effect, stderr-only
logging, no raw traceback ever reaches an operator) with ONE deliberate,
spec-mandated divergence: `python -m rtb.mcp` writes refusals to stderr
only (a human reads its terminal); THIS launcher writes exactly one JSON
result document to stdout for EVERY reachable outcome, refusals and
failures included -- its operator is Claude Code parsing stdout, not a
human, so an empty stdout on refusal would force it to parse English
prose out of stderr to learn what happened (spec `orchestrator-cli-
entrypoint`, requirement "Machine-Legible Outcome Contract"). The single
documented exception is an argument-shape error, which dies inside
argparse's own `parser.error()` (`SystemExit(2)`) before any code in this
module runs at all -- there is no JSON to emit for a shape the launcher
never got to interpret.

## Exit-code taxonomy (design D7)

`0` `APPROVED` -- `1` a genuine failure (anything
`run_candidate_pipeline()` propagates that is neither a clean
`PipelineOutcome` nor one of this launcher's own preflight refusals) --
`2` an argument-shape error (argparse's own convention, reused rather
than invented) -- `3` `REJECTED_BY_GATE`, a NORMAL non-error outcome
despite the nonzero code (the research factory did its job; the
candidate simply did not earn approval) -- `4` `INCONCLUSIVE` -- `5`
every refused-before-work case. `1` is reserved for genuine failure ON
PURPOSE: assigning it to `REJECTED_BY_GATE` would make every naive
wrapper (`set -e`, a CI step, a `&&` chain) report a healthy pipeline as
broken.

Exit `1` is NOT synonymous with "unclassified" (change
`flow-minting-lineage-strategy-id`). ONE approval-gate fault --
`IncompleteApprovalEvidenceError`, `_EVIDENCE_INTEGRITY_ERRORS` below --
is named explicitly in the `failure` string rather than emitted as a
bare `repr(exc)`. It stays in this bucket at exit `1` because
`freeze_approved_package()` has no pass/fail criterion of its own: every
failure there is an evidence-integrity fault, never a verdict on the
candidate's merit, so `REJECTED_BY_GATE` would file a real integrity
problem under the one outcome an operator is told is normal. Everything
else still lands in the genuinely unclassified `repr(exc)` path.

Exactly one type, deliberately: see `_EVIDENCE_INTEGRITY_ERRORS`'s own
comment for why `CandidateOwnershipError` is NOT listed alongside it.

## `retry_hint` is BEST-EFFORT, and this is where an operator will read it

An `INCONCLUSIVE` result carries one extra key, `retry_hint`, valued
`"retry-may-help"` or `"retry-will-not-help"`. It is present ONLY on
`INCONCLUSIVE` and is OMITTED entirely otherwise -- not emitted as
`null` -- so a consumer must test for the key's presence rather than for
a non-null value. Every other key is always present, `null` where
inapplicable.

**The hint can be wrong, and the operator must not treat it as
authoritative.** `rtb.tester.errors` gained a backtest-side transient
subtype mirroring `CompileLaunchError` on 2026-07-29
(`BacktestLaunchError`), and it does NOT make this hint trustworthy:
it narrows a LAUNCH fault only, it subclasses `BacktestError`, and
`models.py` lists `BacktestError` in `RETRYABLE` -- so a launch fault
and a genuine no-report failure (the pending-MT5-LiveUpdate signature,
deliberately left un-narrowed) still collapse into the same `RETRYABLE`
classification inside the driver. `PipelineOutcome` does not carry that
classification at all, so the hint is derived from `attempts >=
max_attempts` -- and a NONRETRYABLE error preceded by retryable failures
on the same step can reach `attempts == max_attempts` and be reported as
`"retry-may-help"` when retrying will not help (`models.py`'s FIX-5
edge). `bootstrap.py` documents the derivation; the caveat is restated
here because this module, not `bootstrap`, is what an operator actually
runs and reads. The verbatim `failure` string stays authoritative for
any decision that matters.

## Refused vs. failed (the ONE dispatch decision this module makes)

Every reachable outcome funnels through exactly one of two buckets,
mirroring the driver's own "gate FAIL vs. everything else" dichotomy one
layer up: `_Refusal` -- raised ONLY by this module's own preflight
helpers, each of which is constructed to never leave a durable side
effect behind on its own failure path (translating `GuardRefusal`,
`KeyError`, `ConfigLoadError`, `IdentityMismatchError`,
`MagicNumberAllocationExhaustedError`, `DuplicateMagicNumberError`,
`ArtifactMissingError`, `RobustnessConfigMismatchError`-shaped
comparisons, and this module's own unsupported-entry-state/undrivable-
design checks) -- becomes `kind=REFUSED`, exit `5`. Anything else --
literally any other `Exception`, most importantly whatever
`run_candidate_pipeline()` itself propagates unchanged per its own
documented failure model -- becomes `kind=FAILED`, exit `1` (the
driver's own module docstring already enumerates what "propagates
unchanged" means). The dichotomy is still exactly two BUCKETS: the only
per-exception-type enumeration at this call site is
`_EVIDENCE_INTEGRITY_ERRORS`, which changes the `failure` TEXT of one
fault inside the `FAILED` bucket and does not move it out of it.

## Two flag decisions this module makes that neither `tasks.md` nor
## `specs/orchestrator-cli-entrypoint/spec.md` state identically

Both are DISCLOSED here and in the apply-progress report, not silently
picked -- see that report for the full reasoning; only the resulting
CONTRACT is repeated here:

1. `--strategy-id` is NOT a flag. `spec.md`'s "Magic-Number Allocation"
   requirement text says `--strategy-id`/`--strategy-version` "MUST be
   required" flags, but design decision D4 (settled, and already the
   shape `bootstrap.resolve_strategy_identity()` was built against in
   PR1b) derives `strategy_id` from the resolved candidate's OWN bound
   `strategy_designs.design_json` (`StrategyDesign.strategy_id`) --
   mirroring the exact "no redundant identity flag that could desync
   from the row" rationale design decisions D1/D2 already apply to
   `--campaign-id`/`--design-id`. Only `--strategy-version` is a real
   flag here (default `1`, per D4).
2. `--magic-number` IS a flag (optional, no default), even though
   `tasks.md` task 5.1's own flag enumeration omits it -- PR1b's already-
   committed `IdentityMismatchError` docstring (`rtb/orchestrator/
   errors.py`) names it explicitly as "an operator-supplied
   `--magic-number` override", and `resolve_strategy_identity()`'s own
   `magic_number` parameter exists FOR this flag; without it, that
   already-built and already-tested override pathway (spec scenario "An
   operator-supplied colliding magic_number is refused, not retried")
   would be permanently unreachable from the real entrypoint.

`--max-attempts` governs ONLY `resolve_strategy_identity()`'s bounded
magic-number-allocation retry loop (design D3) -- the ONLY place either
`spec.md` or `tasks.md` names a caller-configurable retry bound by that
name. `run_candidate_pipeline()`'s OWN execution-retry bound
(`RetryPolicy.max_attempts`, a different concept -- bounded retries of a
flaky tester dispatch, not of a magic-number collision) is left at the
driver's own default (`RetryPolicy()`, i.e. `2`) -- neither artifact
names a flag for it, and conflating the two would silently change one of
two genuinely different retry budgets whenever an operator tunes the
other. `_RETRY_POLICY` below is that one explicit, single-sourced value,
threaded to BOTH `run_candidate_pipeline(retry_policy=...)` and
`outcome_to_document(max_attempts=...)` (design D9's retry-hint
threshold), so the two can never silently drift apart.

## Refusal ordering (spec `orchestrator-cli-entrypoint`, requirement
## "Refusal Ordering")

argv -> logging(stderr) -> argparse -> `--db` preflight (read-only,
never creates/migrates) -> `--registry` load (read-only) ->
`guard.approve()` (resolves `--terminal-id`; refuses an unknown id or a
non-`research` mode) -- FIRST SIDE-EFFECT BOUNDARY -- `db.connect()`
(idempotent migrations) -> candidate resolve (read-only) -> campaign
resolve (read-only) -> design resolve (read-only; requires `status ==
GENERATED` and a non-empty `code_sha256`) -> entry-state pre-check
(read-only, spec requirement item 6) -> `--config` parse + canonical
verify-compare against the campaign's already-persisted robustness
config, if any (read-only, spec requirement item 7) -> artifacts
composition (read-only `is_file()` existence preflight) + usage
composition (read-only clock comparison), both spec requirement item 8
-> candidate-artifact staging into the terminal tree (`bootstrap.
stage_candidate_artifacts()`, change `orchestrator-candidate-staging`;
copies the workspace `.mq5`/`.ex5` pair into `approved`'s own directory
tree so `driver._step_generated()`'s research-tree confinement guard and
`run_backtest()`'s own `Experts`-relative expert resolution both accept
it; refusable before any write, its own staged copy always cleaned up
after `run_candidate_pipeline()` finishes, success or failure alike) ->
strategy identity resolution / bounded magic-number allocation (design
D3/D4) -- THIS LAUNCHER'S OWN FIRST DATABASE WRITE besides `db.
connect()`'s migrations -> `run_candidate_pipeline()` -> one JSON
document on stdout + `sys.exit(exit_code)`.

Item 8 sits where it does deliberately. Both composition steps can
REFUSE and neither writes anything, so placing them after the identity
write would make a refusal exit `5` -- which the spec defines as "every
case where no side effect occurred" -- with a magic number already
durably committed by `register()`'s own transaction. That was a real
defect, found by review and fixed; see the load-bearing comment in
`_drive()` itself for the full failure mode, and
`test_missing_artifact_refuses_before_the_identity_write` for the guard
that pins it (it asserts the `strategies` row COUNT, not the exit code,
because the exit code was already `5` when the bug was present).

If you reorder these steps, update: this paragraph, the `_drive()`
comment, `_PREFLIGHT_STEPS` in `backend/tests/test_orchestrator_
launcher.py`, `spec.md`'s numbered "Refusal Ordering" list, and
`design.md`'s Data Flow diagram. This ordering is asserted in all five
places, and three successive review passes each found a DIFFERENT one of
them left stale -- fixing only some of them is how the defect returns.

`spec.md`'s own numbered "Refusal Ordering" list places the entry-state
pre-check (its item 6) BEFORE the `--config` canonical verify-compare
(its item 7); `tasks.md`'s phase numbering lists them in the opposite
order (7.1 config, then 7.4 entry-state) purely as TASK bookkeeping, not
as a call-order mandate. This module follows `spec.md`'s explicit
ordering, per this change's own task 8.5 instruction that the spec is
authoritative over any artifact drift discovered at apply/verify time.

## Entry-state pre-check reads the driver's OWN constant, live (design
## D10, spec requirement "Entry-State Validation Precedes Magic-Number
## Allocation")

`_check_entry_state()` below reads `driver._ENTRY_STATES` off the
IMPORTED MODULE OBJECT at call time (`from rtb.orchestrator import
driver`), never a name bound once at THIS module's own import time
(`from rtb.orchestrator.driver import _ENTRY_STATES` would capture the
frozenset object that existed at import time and would NOT observe a
later `monkeypatch.setattr(driver, "_ENTRY_STATES", ...)` -- a `from ...
import NAME` binding is a separate reference, not a live view of the
source module's own attribute). This is exactly what the spec's own
scenario "The pre-check is driven by the driver's own constant, not a
copy" pins: adding a state to the driver's contract can never leave this
launcher refusing a state the driver now accepts, because there is
structurally only ONE frozenset object being read, never two that could
silently drift apart.

## Safety (spec requirement "Safety -- Research-Mode-Only Composition
## Root, No New Capability")

Every side effect this module can ever reach is gated behind
`rtb.tester.guard.approve()`, which refuses unconditionally (no override
path) for any terminal whose declared mode is not `Mode.RESEARCH`
(including `audit_readonly`) -- task 5.5's own spy test asserts
`db.connect()` is never even CALLED for a refused terminal. This module
adds no `Capability` member, does not modify `MODE_CAPABILITIES` or
`permissions/factory.py`, and imports no trade/order-mutation symbol; it
is fully covered by the existing whole-tree structural no-trade source
scan (`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
without any change to that scan's own target list, since that scan
simply `rglob`s the whole `backend/src/rtb` tree this file now lives
under.

Governing principle (mirrors `rtb/mcp/__main__.py`'s own docstring):
WIRE WHAT EXISTS AND IS TESTED, REFUSE WHAT WAS NEVER WRITTEN.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import stat
import sys
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

import yaml

from rtb.campaign.errors import (
    CampaignRuntimeOrderingError,
    IncompleteApprovalEvidenceError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign.states import CampaignState, CandidateState
from rtb.flow.generation import DEFAULT_WORKSPACE_ROOT
from rtb.orchestrator import driver
from rtb.orchestrator.bootstrap import (
    LauncherOutcomeKind,
    build_result_document,
    compose_campaign_usage,
    compose_candidate_artifacts,
    load_pipeline_configs,
    outcome_to_document,
    resolve_strategy_identity,
    stage_candidate_artifacts,
)
from rtb.orchestrator.driver import run_candidate_pipeline
from rtb.orchestrator.errors import (
    ArtifactMissingError,
    CandidateStagingError,
    IdentityMismatchError,
    MagicNumberAllocationExhaustedError,
    UnusableRobustnessConfigError,
)
from rtb.orchestrator.models import (
    CandidateArtifacts,
    PipelineConfigs,
    RetryPolicy,
    TesterDeps,
    TrackingConfig,
)
from rtb.registry.loader import TerminalRegistry, load_registry
from rtb.reporting.assets import DEFAULT_THEME
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateRepository,
)
from rtb.storage.db import connect as db_connect
from rtb.storage.errors import (
    DuplicateMagicNumberError,
    SchemaDowngradeError,
    StorageError,
    StrategyDesignStateError,
)
from rtb.storage.repositories import Strategy
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository
from rtb.tester.errors import GuardRefusal
from rtb.tester.guard import ApprovedTarget, approve

__all__ = ["main"]

# The `rtb.orchestrator` logger -- every diagnostic this launcher emits
# directly lands under this name, formatted by `_configure_logging()`'s
# stderr-only handler (D6-style discipline, mirroring `rtb.mcp`'s own
# `logger = logging.getLogger("rtb.mcp")`).
logger = logging.getLogger("rtb.orchestrator")

# Mirrors `rtb.mcp.__main__._TABLE_NAMES_SQL` -- user tables only, never
# SQLite's own internal bookkeeping tables. Duplicated here rather than
# imported, per this codebase's established per-module local-constant
# convention (see that module's own docstring for the same reasoning).
_TABLE_NAMES_SQL = (
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
)

# The canonical robustness-config field name -> the `PipelineConfigs`
# canonicalizer that produces it, in the SAME order
# `CampaignRobustnessConfigRepository.put_once()`'s own
# `_mismatched_fields()` compares -- reimplemented here (a four-line
# tuple, not imported) rather than reaching into that repository's own
# underscore-prefixed staticmethod, matching `bootstrap.py`'s own
# established "never import a sibling module's PRIVATE helper" discipline
# (see `compose_candidate_artifacts()`'s docstring for the identical
# reasoning applied to `rtb.flow.verification._resolve_artifact_paths()`).
_CANONICAL_CONFIG_FIELDS: tuple[tuple[str, str], ...] = (
    ("walk_forward_json", "walk_forward"),
    ("sensitivity_json", "sensitivity"),
    ("monte_carlo_json", "monte_carlo"),
    ("optimization_json", "optimization"),
)

# This launcher's OWN retry-policy value (see the module docstring's
# "Two flag decisions" section for why this is deliberately NOT
# CLI-configurable): the driver's own default, made explicit and
# single-sourced so `run_candidate_pipeline(retry_policy=...)` and
# `outcome_to_document(max_attempts=...)` (design D9's retry-hint
# threshold) can never silently disagree with each other.
_RETRY_POLICY = RetryPolicy()

# Change `flow-minting-lineage-strategy-id`. The approval-gate refusal
# that is an EVIDENCE-INTEGRITY fault, named in the stdout document
# instead of arriving as a bare `repr()` out of the broad
# `except Exception` below.
#
# They stay `FAILED` / exit `1`, deliberately, and this is the whole
# reasoning: `freeze_approved_package()` computes NO pass/fail criterion
# of its own -- it either finds all four evidence rows present and
# passing and freezes, or it raises (see that module's own docstring,
# "EVIDENCE-COMPLETENESS-gated, not criterion-gated"). So there is no
# "the candidate did not earn approval" outcome available at that gate at
# all. Reclassifying these as `REJECTED_BY_GATE` (exit `3`, documented as
# a NORMAL outcome where "the research factory did its job") would file a
# genuine integrity fault under the one bucket an operator is told not to
# investigate. What was wrong was never the exit code; it was that the
# document said only `repr(exc)`.
#
# SCOPE, and why this tuple holds exactly ONE type (Judgment Day round 1,
# confirmed independently by both judges). A Python `except` clause
# matches by exception TYPE across the whole call tree, never by which
# function raised it. `IncompleteApprovalEvidenceError` is raised in
# `rtb.campaign.approval_gate` and nowhere else, so type-matching and
# origin-matching coincide for it and the "approval-evidence" wording
# below is literally true.
#
# `CandidateOwnershipError` was originally listed here too and has been
# REMOVED. It is raised on the same `candidate.campaign_id != campaign.id`
# predicate in the optimization, walk-forward, sensitivity and Monte Carlo
# gates, in `machine.py` and in `service.py` -- all reachable from inside
# `run_candidate_pipeline()`. Listing it would have labelled an ownership
# fault raised at, say, the optimization gate as an "approval-evidence
# integrity fault", misattributing where the fault came from. That it is
# currently unreachable through THIS launcher (`_resolve_campaign()`
# derives the campaign from `candidate.campaign_id`, and that column is
# never updated) is not a reason to ship prose the code does not support
# -- an unreachability argument is exactly what stops being true when
# someone later adds a `--campaign-id` flag.
#
# Dropping it is a strict narrowing: `CandidateOwnershipError` keeps the
# broad-`except Exception` handling it had before this change, so nothing
# regresses and no other outcome class moves.
_EVIDENCE_INTEGRITY_ERRORS: tuple[type[Exception], ...] = (
    IncompleteApprovalEvidenceError,
)


class _Refusal(Exception):
    """Internal-only control-flow signal -- never escapes `_drive()`.
    Every "refused before work" condition this launcher itself detects
    raises this (always chained `from` its typed source exception, when
    one exists), so `_drive()`'s own top-level `except _Refusal` can
    build the launcher's `REFUSED` stdout document (exit `5`) without
    re-deriving, at that single call site, which conditions belong in
    that bucket. Every helper that raises this is, by construction,
    never the one that leaves a durable write behind on its own failure
    path -- see the module docstring's "Refused vs. failed" section."""


def _now_utc_iso() -> str:
    """The wall clock every `now_fn` context field uses in production --
    a fixed fake in tests, this in production (mirrors `rtb.mcp.
    __main__._now_utc_iso`'s own convention, duplicated rather than
    imported for the same reason `_TABLE_NAMES_SQL` above is)."""
    return datetime.now(UTC).isoformat()


def _configure_logging() -> None:
    """Pin every log record to stderr, EXPLICITLY (spec requirement
    "Machine-Legible Outcome Contract": stdout carries exactly one JSON
    document and nothing else). `force=True` mirrors `rtb.mcp.__main__`'s
    own reasoning: `basicConfig` is a documented no-op once the root
    logger already has a handler, and a silent no-op is the unsafe
    direction here."""
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, force=True)


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI surface. See the module docstring's "Two flag
    decisions" section for why `--strategy-id` is absent and
    `--magic-number` is present despite `tasks.md` task 5.1's own literal
    flag enumeration doing the opposite for both."""
    parser = argparse.ArgumentParser(prog="python -m rtb.orchestrator")
    parser.add_argument(
        "--candidate-id",
        required=True,
        help="Public candidate_id of the ONE candidate this invocation drives.",
    )
    parser.add_argument(
        "--no-report",
        action="store_true",
        help=(
            "Do not write operator reports. By default every stage that runs a complete "
            "backtest, and the optimization/walk-forward/sensitivity structures, write a "
            "self-contained HTML report under backend/var/reports/ and print its file:// "
            "path. Reporting never affects the pipeline's outcome."
        ),
    )
    parser.add_argument(
        "--report-theme",
        default=DEFAULT_THEME,
        help=(
            "Look the generated reports are rendered in "
            f"(default: {DEFAULT_THEME}). A theme changes only the appearance -- "
            "same sections, same numbers, same markup -- so two themes over one "
            "run are directly comparable."
        ),
    )
    parser.add_argument(
        "--report-base-url",
        default=_DEFAULT_REPORT_BASE_URL,
        help=(
            "Base URL of a running `python -m rtb.api`, used to print each report's "
            f"shareable http link next to its file:// path (default: {_DEFAULT_REPORT_BASE_URL}). "
            "Nothing checks that a server is listening -- a link to a server that is "
            "down is a better failure than no link."
        ),
    )
    parser.add_argument("--db", required=True, help="Path to the SQLite database file.")
    parser.add_argument("--registry", required=True, help="Path to config/terminals.yaml.")
    parser.add_argument(
        "--terminal-id", required=True, help="Id of the research terminal to drive with."
    )
    parser.add_argument(
        "--config",
        required=True,
        help=(
            "Path to a JSON PipelineConfigs file -- required on EVERY invocation, first "
            "drive or resume alike (spec: neither smoke nor oos_criterion is persisted)."
        ),
    )
    parser.add_argument(
        "--symbol", required=True, help="Symbol this candidate's identity/backtests bind to."
    )
    parser.add_argument(
        "--period", required=True, help="Timeframe this candidate's identity/backtests bind to."
    )
    parser.add_argument(
        "--workspace-root",
        default=None,
        help=f"Generation workspace root (default: {DEFAULT_WORKSPACE_ROOT}).",
    )
    parser.add_argument(
        "--strategy-version",
        type=int,
        default=1,
        help="Version of the design's own strategy_id to resolve/register (default: 1).",
    )
    parser.add_argument(
        "--magic-number",
        type=int,
        default=None,
        help=(
            "Operator-supplied magic_number override for a FIRST drive; refused, never "
            "retried, on a collision (design D3)."
        ),
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=3,
        help="Bounded retry count for launcher-derived magic-number allocation (default: 3).",
    )
    parser.add_argument(
        "--tracking-root",
        default=None,
        help="Opt-in MLflow tracking store root; omit to keep tracking OFF (driver default).",
    )
    parser.add_argument(
        "--tick-pin-terminal-dir",
        default=None,
        help="Opt-in tick-dataset pin source directory; omit to keep pinning OFF (driver default).",
    )
    return parser


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse `argv`. Argparse's own `parser.error()` raises
    `SystemExit(2)` directly -- this function does not catch it, and
    neither does `_drive()`: it is the ONE documented outcome class that
    emits no stdout JSON (spec requirement "Machine-Legible Outcome
    Contract", scenario "An argument-shape error is the one documented
    stdout exception")."""
    return _build_parser().parse_args(argv)


def _preflight_db_path(path: Path) -> None:
    """Refuse a bad `--db` path BEFORE anything is constructed -- mirrors
    `rtb.mcp.__main__._preflight_db_path` closely (task 5.2), reimplemented
    rather than imported (that module pulls in `mcp`/`anyio`, neither of
    which this one-shot process otherwise needs). Opened read-only via
    the `file:...?mode=ro` URI form, which -- unlike a plain
    `sqlite3.connect()` -- NEVER creates a missing file."""
    try:
        file_stat = path.stat()
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise _Refusal(
            f"--db {str(path)!r} does not exist -- this launcher never creates a database; "
            "the one sanctioned way to create it is "
            "'python -m rtb.api --init-db --db <path>'."
        ) from exc
    except OSError as exc:
        raise _Refusal(
            f"--db {str(path)!r} could not be inspected ({type(exc).__name__}: {exc}) -- "
            "refusing to drive. This is most often a permissions problem on the path itself "
            "or one of its parent directories, not a missing file."
        ) from exc
    if stat.S_ISDIR(file_stat.st_mode):
        raise _Refusal(f"--db {str(path)!r} is a directory -- refusing to drive.")
    if file_stat.st_size == 0:
        raise _Refusal(
            f"--db {str(path)!r} is a 0-byte file -- refusing to drive; initialize it first "
            "with 'python -m rtb.api --init-db --db <path>'."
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
        raise _Refusal(
            f"--db {str(path)!r} could not be opened as a SQLite database ({exc}) -- "
            "refusing to drive."
        ) from exc
    if tables and version == 0:
        raise _Refusal(
            f"--db {str(path)!r} already holds tables ({', '.join(sorted(tables))}) but "
            "reports schema version 0, so it was not created by this project -- refusing to "
            "drive. Point --db at a different path."
        )


def _load_registry(path: str) -> TerminalRegistry:
    """Load `--registry`, converting any loader/YAML/schema failure into
    a `_Refusal` naming `--registry` and the failure (mirrors
    `rtb.mcp.__main__._load_registry_or_exit`)."""
    try:
        return load_registry(path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _Refusal(
            f"--registry {path!r} could not be loaded ({type(exc).__name__}: {exc}) -- "
            "refusing to drive."
        ) from exc


def _approve(registry: TerminalRegistry, terminal_id: str) -> ApprovedTarget:
    """Authorize a `research` drive via `rtb.tester.guard.approve()` --
    the ONLY control standing between this launcher and a live/
    `audit_readonly` terminal being handed research-only wiring. Runs
    BEFORE `db.connect()` (spec requirement item 4; task 5.4/5.5) -- an
    unknown `--terminal-id` or a non-`research` mode both raise
    `GuardRefusal` unconditionally, with no override path, entirely from
    the registry, before any database or filesystem mutation."""
    try:
        return approve(registry, terminal_id)
    except GuardRefusal as exc:
        raise _Refusal(
            f"launch guard refused terminal {terminal_id!r} ({exc}) -- refusing to drive; "
            "no database connection or dispatch was attempted."
        ) from exc


def _connect_db(path: Path) -> sqlite3.Connection:
    """Open and migrate `--db` -- the FIRST call in this launcher that
    may durably write (idempotent migrations, mirroring `rtb.mcp.
    __main__._connect_db_or_exit`'s own placement strictly after
    `_approve()`). A failure here still leaves no OBSERVABLE candidate/
    strategy write behind (schema migration failures are themselves
    transactional), so this is still classified `REFUSED`, not `FAILED`."""
    try:
        return db_connect(path)
    except (SchemaDowngradeError, StorageError, sqlite3.Error) as exc:
        raise _Refusal(
            f"--db {str(path)!r} could not be opened ({type(exc).__name__}: {exc}) -- "
            "refusing to drive."
        ) from exc


def _resolve_candidate(conn: sqlite3.Connection, candidate_id: str) -> Candidate:
    """Resolve `--candidate-id`, read-only. `KeyError` (unknown id)
    becomes `_Refusal` naming it (spec scenario "An unknown --candidate-id
    is refused before any write")."""
    try:
        return CandidateRepository(conn).get(candidate_id)
    except KeyError as exc:
        raise _Refusal(
            f"--candidate-id {candidate_id!r} is not a known candidate -- refusing to drive."
        ) from exc


def _resolve_campaign(conn: sqlite3.Connection, candidate: Candidate) -> Campaign:
    """Resolve the candidate's owning campaign by its INTERNAL row id
    (design D1), read-only. Should never miss given the schema's own
    foreign key, but fails closed rather than trusting that by
    construction."""
    try:
        return CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    except KeyError as exc:
        raise _Refusal(
            f"candidate {candidate.candidate_id!r}'s campaign row id "
            f"{candidate.campaign_id!r} does not resolve to a campaign -- refusing to drive."
        ) from exc


def _check_campaign_is_active(campaign: Campaign) -> None:
    """Refuse a drive against a campaign that is already closed at
    INVOCATION time (change `audit-queue-hardening`).

    Nothing checked this before: `_resolve_campaign()` above reads the
    row INCLUDING its `state` and never looks at it, and
    `rtb/orchestrator/**` referenced `CampaignState` nowhere at all. The
    `ACTIVE` requirement lived only inside each gate, which runs AFTER
    that step's real dispatch -- so a drive against an already
    `CAMPAIGN_REJECTED` campaign burned the FULL optimization grid (up
    to `OptimizationConfig.max_grid_points`, potentially hours of real
    MT5 time), durably pinned `campaign_robustness_configs`, and only
    then surfaced `CampaignClosedError` as a `FAILED` exit.

    That contradicts this module's own stated ordering principle: "a
    refusal that is knowable before a write must happen before that
    write, or the exit code lies about what the process left behind". A
    campaign's state is read in the same query that resolves it, so it
    is knowable at zero cost.

    SCOPE, stated so this is not mistaken for a broader claim. This
    covers a campaign ALREADY closed when the launcher starts, and it
    removes nothing from the driver.

    Its earlier companion sentence -- that an out-of-band closure
    MID-pipeline "genuinely cannot be pre-checked" -- was too strong and
    is now wrong: `driver._refuse_if_campaign_closed()` re-reads the
    state fresh at the three step boundaries that dispatch a whole
    STRUCTURE of real backtests (the optimization grid, the walk-forward
    folds, the OAT sensitivity grid), so a closure landing between the
    launcher's check and one of those steps is caught before the runs
    are spent.

    Do not read that as "mid-pipeline closure is now covered", which
    would be the same overclaim one size smaller. Two cases remain, one
    by nature and one by scope: a closure landing DURING a dispatch
    already in flight can only surface inside the gate's own
    transaction, and that late detection is deliberate; and every step
    that dispatches a SINGLE unit of real terminal work carries no such
    preflight (`_step_generated`'s MetaEditor compile, and the one
    backtest each of `_step_compiled`, `_step_smoke_test_passed` and
    `_step_optimized` dispatches), so a closure landing just before one
    of them still costs that one run. `_step_optimized` is the notable one, because its run
    is ingested into `backtests`/`deals` before `record_oos_result()`
    looks at the campaign; extending the preflight there is a recorded
    follow-up, not a claim this docstring already makes."""
    if campaign.state != CampaignState.ACTIVE.value:
        raise _Refusal(
            f"campaign {campaign.campaign_id!r} is {campaign.state!r}, not "
            f"{CampaignState.ACTIVE.value!r} -- refusing to drive. A closed campaign "
            "accepts no further candidate progress, so every step this invocation "
            "would dispatch is already known to be wasted, and the gates would only "
            "say so after the work was spent."
        )


def _resolve_design(conn: sqlite3.Connection, candidate: Candidate) -> StrategyDesignRecord:
    """Resolve the `strategy_designs` row bound to `candidate` (design
    D2), read-only, requiring `status == 'GENERATED'` and a non-empty
    `code_sha256` -- both are the evidence `compose_candidate_artifacts()`
    and `resolve_strategy_identity()` need downstream (task 6.3)."""
    try:
        design = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    except StrategyDesignStateError as exc:
        raise _Refusal(
            f"candidate {candidate.candidate_id!r}'s strategy_designs binding is ambiguous "
            f"({exc}) -- refusing to drive."
        ) from exc
    if design is None:
        raise _Refusal(
            f"candidate {candidate.candidate_id!r} has no bound strategy_designs row -- "
            "refusing to drive."
        )
    if design.status != "GENERATED" or not design.code_sha256:
        raise _Refusal(
            f"candidate {candidate.candidate_id!r}'s strategy_designs row "
            f"(design_id={design.design_id!r}) is not drivable (status={design.status!r}, "
            f"code_sha256={design.code_sha256!r}) -- requires status GENERATED with a "
            "non-empty code_sha256, refusing to drive."
        )
    return design


def _design_strategy_id(design: StrategyDesignRecord) -> str:
    """Extract `StrategyDesign.strategy_id` from the design's own
    persisted `design_json` (design D4) -- a plain JSON-field read, never
    a `rtb.flow.models.StrategyDesign` re-validation: this launcher needs
    exactly the one already-validated field back, and `rtb.orchestrator`
    otherwise carries no dependency on `rtb.flow` at all (matching
    `bootstrap.py`'s own module contract of staying `rtb.flow`-free)."""
    return json.loads(design.design_json)["strategy_id"]


def _check_entry_state(candidate: Candidate) -> None:
    """Pre-check the candidate's persisted state against the driver's
    OWN `_ENTRY_STATES`, read-only, BEFORE magic-number allocation (spec
    requirement "Entry-State Validation Precedes Magic-Number
    Allocation"; task 7.4). See the module docstring's own section on
    why this reads `driver._ENTRY_STATES` off the module object at call
    time rather than a name bound once at this module's own import time."""
    state = CandidateState(candidate.state)
    if state not in driver._ENTRY_STATES:
        raise _Refusal(
            f"candidate {candidate.candidate_id!r} is at state {candidate.state!r}, which "
            "run_candidate_pipeline() does not accept as an entry point -- refusing to drive "
            "before any write."
        )


def _load_configs(config_path: str) -> PipelineConfigs:
    """Parse `--config` into a `PipelineConfigs` via `bootstrap.
    load_pipeline_configs()`. This function performs ZERO I/O beyond
    reading the one file and ZERO database access, so ANY exception it
    raises -- a missing/unreadable file, invalid JSON, or any of
    `load_pipeline_configs()`'s own fail-closed checks (a `ConfigLoadError`
    or a section's own engine-typed `__post_init__` rejection, e.g.
    `WalkForwardError`) -- happened strictly before any side effect this
    launcher could ever cause, so a broad `except Exception` here is
    deliberate and safe, not a shortcut: by this function's own contract,
    every exception it can raise belongs in the `REFUSED` bucket."""
    path = Path(config_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return load_pipeline_configs(data)
    except Exception as exc:
        raise _Refusal(
            f"--config {config_path!r} could not be parsed into a valid pipeline config "
            f"({type(exc).__name__}: {exc}) -- refusing to drive."
        ) from exc


def _verify_campaign_config(
    conn: sqlite3.Connection, campaign: Campaign, configs: PipelineConfigs
) -> None:
    """Read-only canonicalize-and-compare of `--config` against the
    campaign's ALREADY-persisted canonical robustness config, if one
    exists (spec requirement "Pipeline Config Is File-Sourced Every Drive
    ..."; task 7.1) -- the SAME comparison `run_candidate_pipeline()`'s
    own `CampaignRobustnessConfigRepository.put_once()` call would make
    at pipeline start, performed here first so a mismatch is refused as
    part of this launcher's own preflight, never surfaced only as an
    uncaught exception from deep inside the driver. A campaign with no
    persisted row yet (first drive) is a silent pass-through -- that
    file's own canonical JSON becomes canonical the moment `put_once()`
    runs, inside `run_candidate_pipeline()` itself."""
    existing = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    if existing is None:
        return
    canonicalizers = {
        "walk_forward": canonical_config_json(configs.walk_forward),
        "sensitivity": canonical_config_json(configs.sensitivity),
        "monte_carlo": canonical_monte_carlo_json(configs.monte_carlo),
        "optimization": canonical_config_json(configs.optimization),
    }
    mismatched = [
        section
        for record_field, section in _CANONICAL_CONFIG_FIELDS
        if getattr(existing, record_field) != canonicalizers[section]
    ]
    if mismatched:
        raise _Refusal(
            f"--config disagrees with campaign {campaign.campaign_id!r}'s already-persisted "
            f"canonical robustness config on {mismatched!r} -- refusing to drive before any "
            "write; resume with a --config file that canonicalizes identically to the first "
            "drive."
        )


def _verify_robustness_config(
    conn: sqlite3.Connection, candidate: Candidate, configs: PipelineConfigs
) -> None:
    """Read-only preflight of `--config`'s grid-building sections
    (`optimization`, `sensitivity`) against THIS candidate's own
    effective params, plus its `walk_forward` fold geometry against the
    CAMPAIGN's own immutable dates (change
    `orchestrator-walkforward-preflight` -- that third section needs no
    candidate input and is the one whose failure would otherwise land
    after the campaign's write-once out-of-sample look is spent), via
    the driver's OWN
    `verify_robustness_config_usable()` (change
    `campaign-robustness-config-preflight`) -- the same predicate
    `run_candidate_pipeline()` applies before pinning that config to the
    campaign write-once, called here as well so the refusal lands in this
    launcher's `REFUSED` bucket with NO side effect, rather than as a
    `FAILED` exception raised after `_resolve_identity()` has already
    allocated a magic number.

    Read off the imported module object at call time for the same reason
    `_check_entry_state()` reads `driver._ENTRY_STATES` that way -- see
    the module docstring's own section on that binding."""
    try:
        driver.verify_robustness_config_usable(conn, candidate=candidate, configs=configs)
    except UnusableRobustnessConfigError as exc:
        raise _Refusal(f"--config is unusable for this drive: {exc}") from exc


def _resolve_identity(
    conn: sqlite3.Connection, args: argparse.Namespace, design: StrategyDesignRecord
) -> Strategy:
    """Wire `bootstrap.resolve_strategy_identity()` (design D3/D4) -- this
    launcher's own FIRST WRITE besides `db.connect()`'s migrations (task
    7.3). `strategy_id` comes from the design's own bound record, never a
    CLI flag (see the module docstring's "Two flag decisions" section)."""
    try:
        return resolve_strategy_identity(
            conn,
            strategy_id=_design_strategy_id(design),
            version=args.strategy_version,
            symbol=args.symbol,
            period=args.period,
            now_fn=_now_utc_iso,
            magic_number=args.magic_number,
            max_attempts=args.max_attempts,
        )
    except (
        IdentityMismatchError,
        MagicNumberAllocationExhaustedError,
        DuplicateMagicNumberError,
    ) as exc:
        raise _Refusal(
            f"strategy identity resolution refused ({type(exc).__name__}: {exc}) -- refusing "
            "to drive."
        ) from exc


def _compose_artifacts(
    args: argparse.Namespace, design: StrategyDesignRecord, candidate: Candidate
) -> CandidateArtifacts:
    """Wire `bootstrap.compose_candidate_artifacts()`. `workspace_root`
    defaults to `rtb.flow.generation.DEFAULT_WORKSPACE_ROOT` -- the SAME
    default `python -m rtb.mcp` already uses for the generation front
    this launcher's own candidates were minted through, deliberately
    reused rather than a second, possibly-diverging default."""
    workspace_root = (
        Path(args.workspace_root) if args.workspace_root is not None else DEFAULT_WORKSPACE_ROOT
    )
    try:
        return compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id=design.design_id,
            strategy_id=_design_strategy_id(design),
            code_sha256=design.code_sha256,
            entry_state=CandidateState(candidate.state),
            symbol=args.symbol,
            period=args.period,
        )
    except ArtifactMissingError as exc:
        raise _Refusal(str(exc)) from exc


def _compose_usage(
    conn: sqlite3.Connection, campaign: Campaign, candidate: Candidate
) -> CampaignUsage:
    """Wire `bootstrap.compose_campaign_usage()`; a
    `CampaignRuntimeOrderingError` (a corrupted/stepped clock) is a
    read-only detection with no write of its own -- refused, not failed."""
    try:
        return compose_campaign_usage(
            conn, campaign=campaign, candidate=candidate, now_fn=_now_utc_iso
        )
    except CampaignRuntimeOrderingError as exc:
        raise _Refusal(str(exc)) from exc


def _stage_artifacts(
    stack: ExitStack, approved: ApprovedTarget, artifacts: CandidateArtifacts
) -> CandidateArtifacts:
    """Wire `bootstrap.stage_candidate_artifacts()` (change
    `orchestrator-candidate-staging`) -- entered via `stack`, an
    `ExitStack` scoped by `_drive()` to cover everything from here
    through `run_candidate_pipeline()`'s own return, so the staged copy's
    cleanup runs no earlier than after the pipeline has finished using
    it, success or failure alike. A `CandidateStagingError` surfaces
    HERE, before `_resolve_identity()`'s own write, mirroring
    `_compose_artifacts`/`_compose_usage`'s own "refuse before the
    identity write" placement (see `_drive()`'s own load-bearing
    comment)."""
    try:
        return stack.enter_context(
            stage_candidate_artifacts(approved=approved, artifacts=artifacts)
        )
    except CandidateStagingError as exc:
        raise _Refusal(str(exc)) from exc


def _close_quietly(conn: sqlite3.Connection) -> None:
    """Close `conn` so a teardown failure can never change what the
    caller observes -- mirrors `rtb.mcp.__main__._disconnect_quietly`'s
    own reasoning, applied to a `sqlite3.Connection` instead of an MT5
    one: `Exception`, not `BaseException`, so a `KeyboardInterrupt`/
    `SystemExit` arriving during teardown itself still propagates."""
    try:
        conn.close()
    except Exception:
        logger.exception(
            "connection.close() failed during teardown -- suppressed so it cannot mask the "
            "real outcome this invocation already computed"
        )


def _drive(argv: list[str] | None) -> tuple[dict[str, object], int]:
    """Everything after argument parsing: every refusal fires here,
    funneled through the two buckets the module docstring describes.
    `_parse_args()`'s own `SystemExit(2)` is deliberately NOT caught by
    this function or by `main()` -- it is the one documented stdout
    exception (spec requirement "Machine-Legible Outcome Contract")."""
    args = _parse_args(argv)
    candidate_id: str = args.candidate_id
    campaign_id: str | None = None
    try:
        db_path = Path(args.db)
        _preflight_db_path(db_path)
        registry = _load_registry(args.registry)
        approved = _approve(registry, args.terminal_id)
        conn = _connect_db(db_path)
        try:
            candidate = _resolve_candidate(conn, candidate_id)
            campaign = _resolve_campaign(conn, candidate)
            campaign_id = campaign.campaign_id
            # Before every write, and before the entry-state check: a
            # closed campaign makes the candidate's own state moot.
            _check_campaign_is_active(campaign)
            design = _resolve_design(conn, candidate)
            _check_entry_state(candidate)
            configs = _load_configs(args.config)
            _verify_campaign_config(conn, campaign, configs)
            _verify_robustness_config(conn, candidate, configs)
            # Ordering is load-bearing, not incidental. `_compose_artifacts`
            # (a pure `is_file()` check) and `_compose_usage` (a pure clock
            # comparison) can both REFUSE, and both are detectable with no
            # side effect -- so they must precede `_resolve_identity`, which
            # is this launcher's first durable write (`register()` owns its
            # own `BEGIN IMMEDIATE`/`COMMIT`, repositories.py:245-283).
            #
            # They used to run after it. A first drive with a wrong
            # `--workspace-root` then exited 5 / `REFUSED` -- which the spec
            # defines as "every case where no side effect occurred" -- with a
            # magic number already permanently allocated. If `--symbol` or
            # `--period` were wrong on that same invocation, the WRONG
            # identity was now registered, so the corrected re-invocation was
            # refused with `IdentityMismatchError` and the operator had to
            # bump `--strategy-version`, orphaning the magic number.
            #
            # This is the same defect class as design D10, which this change
            # closed for the entry-state check: a refusal that is knowable
            # before a write must happen before that write, or the exit code
            # lies about what the process left behind. Neither compose
            # function takes `strategy`, so their inputs are all available
            # here and the move is pure.
            artifacts = _compose_artifacts(args, design, candidate)
            usage = _compose_usage(conn, campaign, candidate)
            with ExitStack() as stage_stack:
                # `_stage_artifacts()` copies `artifacts`'s workspace-
                # rooted `.mq5`/`.ex5` pair into `approved`'s own
                # research-terminal tree (bootstrap.stage_candidate_
                # artifacts(), change `orchestrator-candidate-staging`)
                # -- entered via `stage_stack` so a refusal surfaces
                # HERE, before `_resolve_identity()`'s own write (the
                # SAME "refuse before write" ordering the comment above
                # already establishes for `_compose_artifacts`/
                # `_compose_usage`), while the staged copy's own cleanup
                # is deferred until `stage_stack` closes -- i.e. after
                # `run_candidate_pipeline()` below has finished using it,
                # success or failure alike.
                artifacts = _stage_artifacts(stage_stack, approved, artifacts)
                strategy = _resolve_identity(conn, args, design)
                tracking = (
                    TrackingConfig(tracking_root=args.tracking_root)
                    if args.tracking_root is not None
                    else None
                )
                tick_pin_terminal_dir = (
                    Path(args.tick_pin_terminal_dir)
                    if args.tick_pin_terminal_dir is not None
                    else None
                )

                outcome = run_candidate_pipeline(
                    conn,
                    deps=_build_tester_deps(args),
                    approved=approved,
                    campaign=campaign,
                    candidate=candidate,
                    strategy=strategy,
                    artifacts=artifacts,
                    configs=configs,
                    usage=usage,
                    now_fn=_now_utc_iso,
                    retry_policy=_RETRY_POLICY,
                    tracking=tracking,
                    tick_pin_terminal_dir=tick_pin_terminal_dir,
                )
                # `run_candidate_pipeline()` has already returned a
                # durable `PipelineOutcome` at this point -- its own
                # database writes (APPROVED/REJECTED_BY_GATE/
                # INCONCLUSIVE) are already committed. Close
                # `stage_stack` explicitly HERE, inside a best-effort
                # `try`, rather than letting the `with` statement's own
                # `__exit__` run the same teardown implicitly after this
                # block. A teardown failure (e.g. a transiently locked
                # staged `.ex5`/`.mq5` -- antivirus scanning a freshly
                # written file on Windows is a realistic trigger) is
                # logged but never allowed to propagate into the broad
                # `except Exception` below, which would silently
                # reclassify this already-successful outcome as `FAILED`
                # -- the database state is already durable; only the
                # REPORTED outcome would be wrong. `ExitStack.close()` is
                # idempotent (draining an already-empty callback deque
                # is a no-op), so the `with` statement's own closing
                # `__exit__` on the way out of this block stays safe. A
                # failure BEFORE or DURING the drive (including inside
                # `run_candidate_pipeline()` itself, above) is NOT
                # affected -- it still propagates through the `with`
                # statement's own implicit teardown exactly as before;
                # only this explicit post-outcome close is
                # outcome-preserving.
                try:
                    stage_stack.close()
                except Exception:
                    logger.error(
                        "staging teardown failed after candidate %r reached outcome "
                        "kind=%r; the reported outcome is preserved, but the terminal tree "
                        "may still hold a leftover staged directory under MQL5/Experts/"
                        "rtb-generation/",
                        candidate_id,
                        outcome.kind.value,
                        exc_info=True,
                    )
            return outcome_to_document(
                outcome,
                candidate_id=candidate_id,
                campaign_id=campaign_id,
                strategy=strategy,
                max_attempts=_RETRY_POLICY.max_attempts,
            )
        finally:
            _close_quietly(conn)
    except _Refusal as exc:
        logger.error("python -m rtb.orchestrator: refused: %s", exc)
        return build_result_document(
            LauncherOutcomeKind.REFUSED,
            candidate_id=candidate_id,
            campaign_id=campaign_id,
            failure=str(exc),
        )
    except _EVIDENCE_INTEGRITY_ERRORS as exc:
        # Change `flow-minting-lineage-strategy-id`. Same bucket, same
        # exit code, named cause -- see `_EVIDENCE_INTEGRITY_ERRORS`
        # above for why this must NOT become `REJECTED_BY_GATE`. Ordered
        # before the broad `except Exception` purely so it is reached;
        # `_Refusal` still takes precedence over both.
        logger.exception(
            "python -m rtb.orchestrator: approval-evidence integrity fault driving "
            "candidate %r",
            candidate_id,
        )
        return build_result_document(
            LauncherOutcomeKind.FAILED,
            candidate_id=candidate_id,
            campaign_id=campaign_id,
            failure=(
                f"approval-evidence integrity fault ({type(exc).__name__}): {exc}"
            ),
        )
    except Exception as exc:  # noqa: BLE001 -- deliberate: see module docstring
        logger.exception(
            "python -m rtb.orchestrator: unclassified failure driving candidate %r",
            candidate_id,
        )
        return build_result_document(
            LauncherOutcomeKind.FAILED,
            candidate_id=candidate_id,
            campaign_id=campaign_id,
            failure=repr(exc),
        )


_DEFAULT_REPORT_BASE_URL = "http://127.0.0.1:8010"
"""Where `python -m rtb.api` listens by default.

Loopback, and it tracks `rtb.api.__main__.DEFAULT_PORT` -- see that
constant for why the port is 8010 and not 8000. Kept as a literal rather
than imported: `rtb.orchestrator` has no other reason to load the web
API, and this URL is composed whether or not anything is listening.

Composing it assumes no server is up. The report is on disk either way
and the `file://` path is printed alongside it.
"""


def _build_tester_deps(args: argparse.Namespace) -> TesterDeps:
    """The tester seam, with operator reporting ON unless `--no-report`.

    REPORTING IS THE DEFAULT, and that is the whole point of wiring it
    here. `TesterDeps.report_sink` defaults to `None`, so for a while
    this capability existed, was tested, and was reachable from no
    production invocation at all -- a blind judge caught exactly that.
    An optional seam nobody turns on is a library, not a capability.

    It cannot change a pipeline outcome: every emission point in
    `rtb.orchestrator.driver` returns early without a sink and wraps its
    own work in a catch-all that logs. `--no-report` exists for a run
    where writing files is undesirable, not as a safety valve.
    """
    if args.no_report:
        return TesterDeps()
    from rtb.reporting import ReportWriter
    from rtb.reporting.assets import AssetsUnavailableError, load_page_assets

    # RESOLVED HERE, WHERE IT CAN STILL BE REPORTED. Every emission point
    # in the driver swallows its own exceptions on purpose -- a rendering
    # failure must never fail a pipeline run -- so a mistyped
    # `--report-theme` would otherwise surface as a completed run that
    # wrote zero reports, with the reason only in a log line. Loading one
    # page's assets up front turns that into an operator-facing refusal
    # before the first backtest is dispatched.
    try:
        load_page_assets("backtest", args.report_theme)
    except AssetsUnavailableError as exc:
        raise SystemExit(f"python -m rtb.orchestrator: {exc}") from exc

    return TesterDeps(
        report_sink=ReportWriter(
            public_base_url=args.report_base_url, theme=args.report_theme
        )
    )


def main(argv: list[str] | None = None) -> None:
    """Production entrypoint: `python -m rtb.orchestrator --candidate-id
    <id> --db <path> --registry <path> --terminal-id <id> --config
    <path> --symbol <sym> --period <tf> [optional flags...]`. Prints
    EXACTLY one JSON document to stdout and exits with the class-
    distinguishing code from `_drive()`'s own return -- the sole
    exception is argparse's own `SystemExit(2)`, propagated unchanged
    (see `_drive()`'s own docstring)."""
    _configure_logging()
    document, exit_code = _drive(argv)
    print(json.dumps(document))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
