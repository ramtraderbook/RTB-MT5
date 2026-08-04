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
optimization. Two subcommands close that:

    python -m rtb.reporting compare --base A.htm --optimized B.htm
    python -m rtb.reporting grid --result optimization.json

Both write into the SAME tree, through the SAME `ReportWriter`, and land
in the SAME index as everything the orchestrator produces. Nothing here
is a parallel pipeline: this module parses arguments and calls the
library, and every rendering decision belongs to the modules that already
own it.

`compare` writes THREE pages -- each side's own full backtest report and
then the comparison, cross-linked to both. That is deliberate: a
comparison whose rows an operator cannot drill into is a summary, and the
question a delta raises is almost always "show me the trades".

## Read-only, structurally

Nothing here opens a database, connects to MT5, or launches a terminal.
It parses tester reports that already exist on disk and writes HTML. The
safety invariant is untouched and is not even in reach.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rtb.reporting.builders import grid_from_optimization
from rtb.reporting.comparison import build_comparison
from rtb.reporting.costs import CostModel
from rtb.reporting.loaders import OptimizationPayloadError, load_optimization_result
from rtb.reporting.models import RunIdentity
from rtb.reporting.sink import ReportWriter, analyze_backtest_report
from rtb.tester.errors import ReportParseError
from rtb.tester.report import parse_report

__all__ = ["main"]

_EXIT_USAGE = 2
_EXIT_INPUT = 3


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

    base = analyze_backtest_report(
        base_report, base_identity, journal_text=base_journal
    )
    variant = analyze_backtest_report(
        variant_report, variant_identity, journal_text=variant_journal
    )
    model = _cost_model(args)

    writer = _writer(args)
    # BOTH SIDES GET THEIR OWN FULL PAGE FIRST, so the comparison has
    # something to link to. Written before the comparison rather than
    # after, because the comparison needs their paths to build the links.
    base_outcome = writer.emit_backtest(
        base_report, base_identity, journal_text=base_journal, cost_model=model
    )
    variant_outcome = writer.emit_backtest(
        variant_report,
        variant_identity,
        journal_text=variant_journal,
        cost_model=model,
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


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "compare":
        return _run_compare(args)
    if args.command == "grid":
        return _run_grid(args)
    parser.error(f"unknown command {args.command!r}")
    return _EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover - composition root
    raise SystemExit(main())
