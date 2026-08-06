"""The LOOSE path: reports for work that did not go through a driver.

## Why a fourth composition root exists

This is the FOURTH `__main__.py` root on the backend; `CLAUDE.md`'s
"How to run the program" section lists all four. It was added rather
than folded into an existing one because neither candidate can host it:

- `rtb.api` MAY NOT IMPORT `rtb.reporting`. That is a standing
  architectural rule -- the API is forbidden from loading `rtb.tester`,
  and this package reaches it -- and `rtb.reports_root` exists as a
  shared leaf precisely so the two never have to.
- `rtb.orchestrator` spends the campaign's single write-once
  out-of-sample look on its third step. Attaching a read-only reporting
  subcommand to the one entry point an operator must think twice before
  invoking would be a trap, not a convenience.

## What it closes

The orchestrator already emits an aggregate page for every grid it runs.
An optimization run OUTSIDE it leaves twenty-five measured points and no
report at all -- which is exactly what happened to the reference grid on
this machine, and is why the operator could see a backtest and never an
optimization. Three subcommands close that:

    python -m rtb.reporting compare --base A.htm --optimized B.htm
    python -m rtb.reporting grid --result optimization.json
    python -m rtb.reporting robustness --db research.db --candidate-id C

All three write into the SAME tree, through the SAME `ReportWriter`, and
land in the SAME index as everything the orchestrator produces. Nothing here
is a parallel pipeline: this module parses arguments and calls the
library, and every rendering decision belongs to the modules that already
own it.

`compare` writes THREE pages -- each side's own full backtest report and
then the comparison, cross-linked to both. That is deliberate: a
comparison whose rows an operator cannot drill into is a summary, and the
question a delta raises is almost always "show me the trades".

## Read-only, and for the database that is ENFORCED rather than intended

Nothing here connects to MT5 or launches a terminal. The safety invariant
is untouched and is not even in reach.

THIS DOES OPEN A DATABASE NOW. These three lines said it never did, and
went on saying it after `robustness` landed -- the correction was written
into `CLAUDE.md` and not into the file `CLAUDE.md` was quoting, which is
this repository's signature defect appearing in the paragraph about it.

`robustness` opens `--db` through `_read_only_connection()`:
`file:...?mode=ro`, never `rtb.storage.db.connect()`. That distinction is
the whole safety of the subcommand, because `db.connect()` MIGRATES and
would create a phantom empty database behind a typo'd path. Read
`_read_only_connection`'s own docstring before changing any of it.

ONE MEASURED CAVEAT, so the word "read-only" is not read wider than it
holds: on a database that was CLOSED CLEANLY, the read creates a 0-byte
`-wal` and a scratch `-shm` beside it, and they outlive the connection.
No row is written and neither file carries data, but the directory is not
perfectly untouched.

It is not avoidable, and that was measured rather than assumed. The only
switch that suppresses them is `immutable=1`, which tells SQLite the file
cannot change and disables locking and change detection -- against a live
writer it returned STALE ROWS in a direct test, silently missing a
committed transaction. For this command that means rendering a page from
rows that omit the most recent verdict a gate recorded, which is far
worse than a scratch file. And when a campaign IS running the sidecars
already exist, so the read creates nothing at all.
"""

from __future__ import annotations

import argparse
import math
import sqlite3
import sys
from pathlib import Path

from rtb.reporting.builders import grid_from_optimization
from rtb.reporting.comparison import build_comparison
from rtb.reporting.costs import CostModel
from rtb.reporting.integrity import OrphanPolicy
from rtb.reporting.loaders import OptimizationPayloadError, load_optimization_result
from rtb.reporting.models import RunIdentity
from rtb.reporting.recall import (
    STAGES,
    CandidateNotFound,
    RecallError,
    StageNotRecorded,
    recall_view,
)
from rtb.reporting.sink import ReportWriter, analyze_backtest_report
from rtb.tester.errors import ReportParseError
from rtb.tester.report import parse_report

__all__ = ["main"]

_EXIT_USAGE = 2
_EXIT_INPUT = 3
_EXIT_REFUSED = 4
"""A stage was REFUSED, not merely absent.

A candidate with no sensitivity row never reached that stage, which is
ordinary. A row whose rebuilt aggregate contradicts the one stored beside
it, or whose panel contradicts the `passed` the gate recorded, is the
failure this whole subcommand exists to surface -- and it exited 0
whenever any other stage happened to render, so a script could not tell
the two apart.
"""


class _DatabaseRefusal(RuntimeError):
    """`--db` is not something this command will read, and why."""


def _identity_arguments(parser: argparse.ArgumentParser) -> None:
    """The `RunIdentity` fields a loose invocation can supply.

    EVERY ONE IS OPTIONAL, matching `RunIdentity`'s own contract: an
    unknown field renders as an explicit dash, and an invented identity
    on a report an operator uses to judge a strategy is worse than a
    visibly missing one.
    """
    parser.add_argument("--symbol")
    parser.add_argument("--period")
    parser.add_argument("--campaign-id")
    parser.add_argument("--candidate-id")
    parser.add_argument("--design-id")
    parser.add_argument("--stage")
    parser.add_argument("--window-from")
    parser.add_argument("--window-to")
    parser.add_argument("--currency")
    parser.add_argument(
        "--deposit",
        type=float,
        help=(
            "the account level currency deltas are sized against. Only a "
            "FALLBACK: the comparison prefers the level it can derive from the "
            "run itself, which is a measurement rather than a claim."
        ),
    )


def _cost_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--slippage-pips",
        type=float,
        help=(
            "declared slippage per SIDE, in pips. Charged on both fills of a "
            "round trip and scaled by that trade's own volume. Omitted, no cost "
            "panel is drawn -- an absent assumption is not a zero one."
        ),
    )
    parser.add_argument(
        "--pip-value-per-lot",
        type=float,
        default=10.0,
        help=(
            "account-currency value of one pip on one standard lot (default 10, "
            "the USD-quoted FX pair on a USD account)"
        ),
    )
    parser.add_argument(
        "--commission-per-lot",
        type=float,
        help=(
            "DISCLOSURE ONLY. The tester already charged this; it is shown so "
            "the reader can see what the report believes is already inside the "
            "numbers, and it is never charged again here."
        ),
    )
    parser.add_argument(
        "--spread-pips",
        type=float,
        help="DISCLOSURE ONLY, like --commission-per-lot. The tester applied it.",
    )


def _writer_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--reports-root",
        type=Path,
        help="where to write (default: backend/var/reports, the same tree the driver uses)",
    )
    parser.add_argument(
        "--report-base-url",
        help="base URL of a running rtb.api, so the terminal block prints a shareable link",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m rtb.reporting",
        description=(
            "Operator reports for work that did not go through a driver. "
            "Read-only: parses tester reports that already exist and writes HTML."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    compare = subparsers.add_parser(
        "compare",
        help="two tester reports, side by side, with no winner declared",
    )
    compare.add_argument("--base", type=Path, required=True)
    compare.add_argument("--optimized", type=Path, required=True)
    compare.add_argument("--base-label", default="Base")
    compare.add_argument("--optimized-label", default="Optimizada")
    compare.add_argument(
        "--base-journal",
        type=Path,
        help="tester journal for the base run, enabling its rejected-order appendix",
    )
    compare.add_argument("--optimized-journal", type=Path)
    compare.add_argument(
        "--trial-count",
        type=int,
        help=(
            "how many searches of this strategy FAMILY the run being shown is "
            "one of, counting itself -- so the side pages can charge the "
            "Sharpe for the search instead of reporting the single-look "
            "figure alone. Omitted, each page says the search context is "
            "unknown, which is the honest reading and not a zero."
        ),
    )
    compare.add_argument(
        "--max-hold-days",
        type=float,
        help=(
            "the longest a position is DESIGNED to stay open. Declared, the "
            "integrity section calls a trade an orphan against this bound; "
            "omitted, it falls back to a multiple of the run's own median "
            "hold, and says which of the two it used."
        ),
    )
    _identity_arguments(compare)
    _cost_arguments(compare)
    _writer_arguments(compare)

    grid = subparsers.add_parser(
        "grid",
        help="one aggregate page for an optimization result serialised to JSON",
    )
    grid.add_argument(
        "--result",
        type=Path,
        required=True,
        help="a file holding OptimizationResult.to_json()'s own output",
    )
    _identity_arguments(grid)
    _writer_arguments(grid)

    robustness = subparsers.add_parser(
        "robustness",
        help="the walk-forward / sensitivity / monte-carlo pages, from the database",
    )
    robustness.add_argument(
        "--db",
        type=Path,
        required=True,
        help="the campaign database, opened STRICTLY READ-ONLY (never created)",
    )
    robustness.add_argument(
        "--candidate-id",
        required=True,
        help="the public candidate id whose recorded results to render",
    )
    robustness.add_argument(
        "--stage",
        choices=(*STAGES, "all"),
        default="all",
        help="which stage to render (default: every one that has a recorded result)",
    )
    robustness.add_argument("--symbol")
    robustness.add_argument("--period")
    robustness.add_argument("--design-id")
    _writer_arguments(robustness)

    approval = subparsers.add_parser(
        "approval",
        help="the approved-for-demo expediente, from the database",
    )
    approval.add_argument(
        "--db",
        type=Path,
        required=True,
        help="the campaign database, opened STRICTLY READ-ONLY (never created)",
    )
    approval.add_argument(
        "--candidate-id",
        required=True,
        help="the public candidate id, which must be APPROVED_FOR_DEMO",
    )
    approval.add_argument("--symbol")
    approval.add_argument("--period")
    approval.add_argument("--design-id")
    _writer_arguments(approval)
    return parser


def _identity(args: argparse.Namespace, *, default_stage: str) -> RunIdentity:
    return RunIdentity(
        symbol=args.symbol,
        period=args.period,
        campaign_id=args.campaign_id,
        candidate_id=args.candidate_id,
        design_id=args.design_id,
        stage=args.stage or default_stage,
        window_from=args.window_from,
        window_to=args.window_to,
        deposit=args.deposit,
        currency=args.currency,
    )


def _cost_model(args: argparse.Namespace) -> CostModel | None:
    """The declared cost, or `None`.

    `None` WHEN NOTHING WAS DECLARED, never a zero-slippage model. The
    two render differently and mean different things: an absent panel
    says "nobody stated an assumption", while a panel of unchanged
    numbers says "costs make no difference", which is a claim this
    command has no basis for.
    """
    if args.slippage_pips is None:
        return None
    return CostModel(
        slippage_pips_per_side=args.slippage_pips,
        pip_value_per_lot=args.pip_value_per_lot,
        commission_per_lot_per_order=args.commission_per_lot,
        declared_spread_pips=args.spread_pips,
    )


def _writer(args: argparse.Namespace) -> ReportWriter:
    if args.reports_root is not None:
        return ReportWriter(root=args.reports_root, public_base_url=args.report_base_url)
    return ReportWriter(public_base_url=args.report_base_url)


def _read_journal(path: Path | None, flag: str) -> str | None:
    """The journal's text, or `None` -- and SAYS SO when one was named.

    A journal is an OPTIONAL enrichment, so an unreadable one must not
    fail the run: the report is still worth writing, and the page
    declares the absence by name rather than implying the broker refused
    nothing.

    But an absence the operator ASKED FOR is a different event from one
    they did not, and swallowing the first silently makes a mistyped path
    indistinguishable from omitting the flag -- the operator reads "Sin
    journal del tester" on a page they believed carried one. So the
    degradation is announced on stderr and the exit code stays zero,
    which is the honest split: the run succeeded, one enrichment did not
    arrive.
    """
    if path is None:
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        print(
            f"{flag} {path} could not be read ({error}); the report is written "
            "anyway and will declare the journal as not supplied",
            file=sys.stderr,
        )
        return None


def _run_compare(args: argparse.Namespace) -> int:
    try:
        base_report = parse_report(args.base)
        variant_report = parse_report(args.optimized)
    except (ReportParseError, OSError) as error:
        print(f"could not read a tester report: {error}", file=sys.stderr)
        return _EXIT_INPUT

    identity = _identity(args, default_stage="comparison")
    base_identity = RunIdentity(
        **{**_identity_fields(identity), "stage": f"{args.base_label.lower()}-backtest"}
    )
    variant_identity = RunIdentity(
        **{
            **_identity_fields(identity),
            "stage": f"{args.optimized_label.lower()}-backtest",
        }
    )

    # READ ONCE, USED TWICE. The journal has to reach `emit_backtest` as
    # well as the comparison's own analysis, and an earlier revision
    # passed it only to the latter -- which renders no integrity section
    # at all. The declared journal therefore reached nothing, and both
    # side pages stated "Sin journal del tester" for a file the operator
    # had explicitly named. Reading it into a local first makes the
    # omission visible: there is one value and every consumer takes it.
    base_journal = _read_journal(args.base_journal, "--base-journal")
    variant_journal = _read_journal(args.optimized_journal, "--optimized-journal")

    # DECLARED, NEVER INFERRED, exactly like the cost model beside it.
    # Undeclared is the existing behaviour -- a multiple of the run's own
    # median hold, or, under ten trades, an explicit refusal to classify
    # at all -- and the report names which of the two it used, so an
    # absent flag degrades visibly rather than silently.
    #
    # REFUSED HERE, unlike `--trial-count` below, and the asymmetry is
    # the point. `OrphanPolicy.declared()` RAISES on a non-positive
    # bound, so an uncaught construction turns `--max-hold-days 0` into a
    # traceback and exit 1 -- breaking this module's own contract, where
    # every bad input returns a named code and one stderr line. A
    # non-finite bound is refused for the same reason: `inf > 0.0` is
    # true, so it would be accepted silently and produce a page claiming
    # a DECLARED threshold no trade could ever exceed.
    policy = None
    if args.max_hold_days is not None:
        try:
            if not math.isfinite(args.max_hold_days):
                raise ValueError(
                    f"--max-hold-days must be a finite number, got {args.max_hold_days!r}"
                )
            policy = OrphanPolicy.declared(args.max_hold_days)
        except ValueError as error:
            # NAMES THE FLAG THE OPERATOR TYPED. `OrphanPolicy.declared`
            # raises about `declared_max_hold_days`, its own field, which
            # appears nowhere in the command line -- so the message is
            # prefixed rather than relayed bare, and the reason it gives
            # is kept because it is the useful half.
            print(f"refusing to report: --max-hold-days: {error}", file=sys.stderr)
            return _EXIT_USAGE

    base = analyze_backtest_report(
        base_report, base_identity, journal_text=base_journal, orphan_policy=policy
    )
    variant = analyze_backtest_report(
        variant_report, variant_identity, journal_text=variant_journal, orphan_policy=policy
    )
    model = _cost_model(args)

    writer = _writer(args)
    # BOTH SIDES GET THEIR OWN FULL PAGE FIRST, so the comparison has
    # something to link to. Written before the comparison rather than
    # after, because the comparison needs their paths to build the links.
    # `trial_count` is PASSED THROUGH, never validated here, and that is
    # deliberate. What a trial count means -- and what an impossible one
    # implies -- belongs to `rtb.reporting.search_cost`, which renders a
    # verdict on the page. Refusing a bad value at the argument parser
    # would turn a caller's bug into a usage error and hide it from the
    # only surface an operator reads.
    base_outcome = writer.emit_backtest(
        base_report,
        base_identity,
        journal_text=base_journal,
        cost_model=model,
        orphan_policy=policy,
        trial_count=args.trial_count,
    )
    variant_outcome = writer.emit_backtest(
        variant_report,
        variant_identity,
        journal_text=variant_journal,
        cost_model=model,
        orphan_policy=policy,
        trial_count=args.trial_count,
    )

    report = build_comparison(
        base,
        variant,
        identity=identity,
        base_label=args.base_label,
        variant_label=args.optimized_label,
        cost_model=model,
    )
    outcome = writer.emit_comparison(
        report,
        base_page=base_outcome.page_path,
        variant_page=variant_outcome.page_path,
    )
    print(outcome.cli_text)
    return 0


def _identity_fields(identity: RunIdentity) -> dict[str, object]:
    """`identity`'s fields as a plain dict.

    Spelled out through `__slots__` rather than `dataclasses.asdict`,
    which recurses into nested dataclasses -- harmless for this flat type
    today, and a silent behaviour change the first time a field stops
    being a scalar.
    """
    return {name: getattr(identity, name) for name in RunIdentity.__slots__}


def _run_grid(args: argparse.Namespace) -> int:
    try:
        result = load_optimization_result(args.result)
    except OptimizationPayloadError as error:
        print(f"could not read the optimization result: {error}", file=sys.stderr)
        return _EXIT_INPUT

    identity = _identity(args, default_stage="optimization")
    summary = grid_from_optimization(result, identity)
    outcome = _writer(args).emit_grid(summary)
    print(outcome.cli_text)
    return 0


_BUSY_TIMEOUT_MS = 5000
"""How long to wait for a database another process is writing.

`rtb.storage.db.connect()` sets the same value. Without it, running this
while a campaign drive holds a write lock raises `database is locked`
immediately -- and reading a campaign that is STILL RUNNING is a
first-class use of this subcommand, not an edge case.
"""


def _read_only_connection(path: Path) -> sqlite3.Connection:
    """Open `path` STRICTLY READ-ONLY, and prove it is a database.

    NOT `rtb.storage.db.connect()`, and that is the single most important
    line in the subcommand. That function MIGRATES: handed a path that
    does not exist it creates one, runs every migration, and returns a
    connection to a brand-new empty database -- so a typo'd `--db` would
    leave a phantom database on disk and this command would then report,
    correctly and uselessly, that it holds no such candidate. `CLAUDE.md`
    already records that exact failure for research-mode `rtb.mcp`.

    A STATEMENT IS EXECUTED HERE, because `sqlite3.connect()` does not
    read the file's header -- it opens lazily, so `--db pipeline.json`
    connects happily and then raises `file is not a database` from the
    first SELECT, several frames away, past this function's own error
    handling. `rtb.orchestrator.__main__._preflight_db_path()` runs
    `PRAGMA user_version` inside its try for exactly this reason and this
    mirrors it, including the 0-byte case (SQLite accepts an empty file
    as a valid empty database) and the foreign-schema case (a real
    SQLite file from another project opens fine and has no `candidates`).

    `.as_uri()` rather than string concatenation, matching the three
    other read-only openers in this repository: it percent-encodes, and
    an unescaped `#` in a path is read by SQLite as a fragment separator,
    silently truncating the filename.
    """
    if not path.is_file():
        raise _DatabaseRefusal(
            f"{path} is not a file -- refusing to open a database that does not "
            "already exist, because creating one here would leave a phantom empty "
            "database behind a typo'd --db and this command would then report, "
            "correctly and uselessly, that it holds no such candidate"
        )
    if path.stat().st_size == 0:
        raise _DatabaseRefusal(
            f"{path} is a 0-byte file -- SQLite would accept it as a valid EMPTY "
            "database, so this refuses rather than reporting that a campaign's "
            "results are missing from a file that never held any"
        )
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA user_version").fetchone()
        has_candidates = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'candidates'"
        ).fetchone()
    except sqlite3.DatabaseError as error:
        # CLOSED ON EVERY REFUSAL PATH. The sibling branch below already
        # did; this one did not, which is the asymmetry that makes a leak
        # easy to miss. `_preflight_db_path()`, which this mirrors, uses
        # try/finally for the same reason.
        conn.close()
        raise _DatabaseRefusal(f"{path} could not be read as a SQLite database: {error}") from error
    if has_candidates is None:
        conn.close()
        raise _DatabaseRefusal(
            f"{path} is a SQLite database but holds no 'candidates' table, so it was "
            "not created by this project -- refusing rather than reporting an empty "
            "result for a database that was never a campaign"
        )
    return conn


def _run_robustness(args: argparse.Namespace) -> int:
    stages = STAGES if args.stage == "all" else (args.stage,)
    overrides = RunIdentity(
        symbol=args.symbol, period=args.period, design_id=args.design_id
    )
    try:
        conn = _read_only_connection(args.db)
    except _DatabaseRefusal as error:
        print(f"could not open {args.db} read-only: {error}", file=sys.stderr)
        return _EXIT_INPUT

    writer = _writer(args)
    emit = {
        "walk-forward": writer.emit_walk_forward,
        "sensitivity": writer.emit_sensitivity,
        "monte-carlo": writer.emit_monte_carlo,
    }
    written = 0
    refused = 0
    try:
        for stage in stages:
            try:
                view = recall_view(conn, args.candidate_id, stage, identity=overrides)
            except CandidateNotFound as error:
                # NOT per-stage. The candidate or its campaign config is
                # missing, so every remaining stage would raise the same
                # thing -- reporting it three times and then exiting with
                # the code that means "a row disagrees with itself" is a
                # far more alarming statement than "check the id".
                print(f"{error}", file=sys.stderr)
                return _EXIT_INPUT
            except StageNotRecorded as error:
                # ORDINARY. A candidate rejected at walk-forward has no
                # sensitivity row and never will, so `--stage all` should
                # still write the page it does have and say why the rest
                # are absent.
                print(f"{stage}: {error}", file=sys.stderr)
                continue
            except RecallError as error:
                # NOT ORDINARY. A row exists and contradicts itself, or
                # its campaign pinned no threshold to measure it against.
                # Counted separately because it decides the exit code:
                # this is the failure the whole subcommand exists to
                # surface, and it used to exit 0 whenever some other
                # stage happened to render.
                print(f"{stage}: REFUSED -- {error}", file=sys.stderr)
                refused += 1
                continue
            outcome = emit[stage](view)
            print(outcome.cli_text)
            written += 1
    finally:
        conn.close()

    if refused:
        print(
            f"{refused} stage(s) refused for candidate {args.candidate_id!r} -- "
            "a persisted row disagrees with itself or with the verdict the gate "
            "recorded, and this writes no page for it",
            file=sys.stderr,
        )
        return _EXIT_REFUSED
    if written == 0:
        print(
            f"nothing written for candidate {args.candidate_id!r}: no recorded "
            "results for any requested stage",
            file=sys.stderr,
        )
        return _EXIT_INPUT
    return 0


def _run_approval(args: argparse.Namespace) -> int:
    """The expediente for a candidate that is ALREADY approved.

    The driver writes this automatically at the moment of approval. This
    exists for the candidates approved BEFORE that emitter did -- their
    approval already happened and cannot happen again, so the page has to
    be generated from the rows it left.

    Refuses a candidate that is not `APPROVED_FOR_DEMO`: this page's
    whole claim is that a candidate cleared every gate, and rendering it
    for one that did not would be the most authoritative-looking false
    statement this program could make.
    """
    from rtb.reporting.approval import approval_view

    try:
        conn = _read_only_connection(args.db)
    except _DatabaseRefusal as error:
        print(f"could not open {args.db} read-only: {error}", file=sys.stderr)
        return _EXIT_INPUT

    try:
        state = conn.execute(
            "SELECT state FROM candidates WHERE candidate_id = ?",
            (args.candidate_id,),
        ).fetchone()
        if state is None:
            print(
                f"no candidate {args.candidate_id!r} in {args.db}", file=sys.stderr
            )
            return _EXIT_INPUT
        if state[0] != "APPROVED_FOR_DEMO":
            print(
                f"candidate {args.candidate_id!r} is {state[0]}, not "
                "APPROVED_FOR_DEMO -- refusing to write an approval summary for a "
                "candidate that was never approved",
                file=sys.stderr,
            )
            return _EXIT_REFUSED
        try:
            view = approval_view(
                conn,
                args.candidate_id,
                identity=RunIdentity(
                    symbol=args.symbol, period=args.period, design_id=args.design_id
                ),
            )
        except RecallError as error:
            print(f"could not assemble the summary: {error}", file=sys.stderr)
            return _EXIT_REFUSED
    finally:
        conn.close()

    outcome = _writer(args).emit_approval(view)
    print(outcome.cli_text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "compare":
        return _run_compare(args)
    if args.command == "grid":
        return _run_grid(args)
    if args.command == "robustness":
        return _run_robustness(args)
    if args.command == "approval":
        return _run_approval(args)
    parser.error(f"unknown command {args.command!r}")
    return _EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover - composition root
    raise SystemExit(main())
