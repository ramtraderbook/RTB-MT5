"""The whole flow of an approved candidate, assembled from what it left.

`APPROVED_FOR_DEMO` is the only state a human acts on, and until now the
evidence behind it was spread across seven separate pages plus four
database tables. An operator deciding whether to put an EA on demo had to
open each in turn and hold the comparison in their head.

This assembles it once, at the moment of approval: the equity curve
spanning IN-SAMPLE AND OUT-OF-SAMPLE with the boundary marked, the two
measurement tables side by side, what the optimization searched and what
it chose, and each robustness gate's criteria with the margin it cleared
by.

## It reads rows, it does not re-measure

Every number here was already computed and persisted by the stage that
owns it. Nothing is recomputed -- `CLAUDE.md` is explicit that
hand-deriving a metric bypasses the extraction rules
`rtb.tester.performance` owns and drifts between runs -- and nothing is
re-judged: the three robustness views come from `rtb.reporting.recall`,
which already refuses to render a row that disagrees with the verdict the
gate recorded.

## What it degrades on rather than refusing

A page emitted at approval must not fail the approval. Every section is
independently optional and says so when absent:

- the IN-SAMPLE half of the curve needs
  `candidate_backtests(candidate, 'in-sample')`, which migration 025
  added. A candidate approved BEFORE that migration has no such row and
  never will, so its curve is out-of-sample only and the page states
  that rather than drawing half a curve unlabelled;
- the optimization section needs an `optimization_results` row;
- each robustness section needs its own row and its campaign's pinned
  thresholds.

An absent section is DECLARED, never omitted silently. A summary that
quietly drops the sensitivity panel reads as a strategy with nothing to
say about sensitivity.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from rtb.analytics.errors import AnalyticsError
from rtb.analytics.performance import PerformanceSummary, summarize_performance
from rtb.reporting.criteria import Criterion
from rtb.reporting.models import RunIdentity
from rtb.reporting.recall import (
    RecallError,
    recall_monte_carlo,
    recall_sensitivity,
    recall_walk_forward,
)

__all__ = [
    "ApprovalView",
    "StageWindow",
    "approval_view",
]


@dataclass(frozen=True, slots=True)
class StageWindow:
    """One measured half of the approved candidate's history.

    `points` is `(iso timestamp, balance)` in time order -- the running
    BALANCE level, which is the only running level a persisted deal
    series carries. `CLAUDE.md` is explicit that this is not the equity
    curve: a strategy holding a losing open position through a flat
    stretch shows LESS drawdown here than its true equity would justify.
    The page says so rather than letting the word "equity" imply
    otherwise.
    """

    label: str
    backtest_id: int
    points: tuple[tuple[str, float], ...]
    summary: PerformanceSummary | None


@dataclass(frozen=True, slots=True)
class GateSection:
    """One robustness gate's reading, or the reason there is none."""

    key: str
    available: bool
    passed: bool | None = None
    criteria: tuple[Criterion, ...] = ()
    unavailable_reason: str | None = None


@dataclass(frozen=True, slots=True)
class OptimizationSection:
    available: bool
    point_count: int = 0
    profitable_count: int = 0
    best_score: float | None = None
    median_score: float | None = None
    selected_label: str | None = None
    selected_params: dict[str, Any] = field(default_factory=dict)
    unavailable_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ApprovalView:
    """Everything the approved-for-demo page draws."""

    identity: RunIdentity
    approved_at: str | None
    code_sha256: str | None
    windows: tuple[StageWindow, ...]
    optimization: OptimizationSection
    gates: tuple[GateSection, ...]

    out_of_sample_measured: bool = True
    """Whether the out-of-sample window produced a SUMMARY.

    Its curve can be drawable while its metric table is not:
    `summarize_performance` refuses a degenerate series, and
    `rtb.tester.performance` records that `len(closing_profits) ==
    trade_count` is an ASSUMPTION a reversal-heavy report can break.

    Separate from the window being absent entirely, and stated because
    the page must not look complete without it. The in-sample half has
    named its absence since the first version; this half is the one the
    whole approval turns on and had neither a reason nor a notice --
    four dashed KPIs and a green verdict panel above them.
    """

    in_sample_absent_reason: str | None = None
    """Why the in-sample half of the curve is missing, when it is.

    THREE DISTINGUISHABLE REASONS, and collapsing them would be the
    "I could not look" / "there is nothing there" substitution this
    codebase refuses everywhere else:

    - `schema_predates_025` -- the database has no `candidate_backtests`
      table at all, so nothing was ever recordable;
    - `not_recorded` -- the table exists and this candidate has no row,
      which is every candidate approved before the migration landed;
    - `no_deals` -- the row points at a backtest whose deals are gone.

    `None` when the half IS present.
    """

    @property
    def in_sample(self) -> StageWindow | None:
        return next((w for w in self.windows if w.label == "in-sample"), None)

    @property
    def out_of_sample(self) -> StageWindow | None:
        return next((w for w in self.windows if w.label == "out-of-sample"), None)

    @property
    def gates_passed(self) -> int:
        return sum(1 for gate in self.gates if gate.passed)

    @property
    def gates_available(self) -> int:
        return sum(1 for gate in self.gates if gate.available)


# --------------------------------------------------------------------------


def _balance_points(
    conn: sqlite3.Connection, backtest_id: int
) -> tuple[list[tuple[datetime, float]], list[float], list[datetime]]:
    """The persisted deal series, split the way `summarize_performance`
    wants it.

    THE OPENING DEPOSIT SEEDS THE BALANCE AND IS NOT A TRADE. An MT5 deal
    series opens with a `type='balance'` row at the test start; counting
    it would report the deposit date as the first trade, which is the
    exact error `CLAUDE.md` records for the traded-range field.
    """
    from rtb.storage.repositories import DealRepository

    balance: list[tuple[datetime, float]] = []
    closing: list[float] = []
    trades: list[datetime] = []
    rows = list(DealRepository(conn).list_for_backtest(backtest_id))

    # THE ACCOUNT'S OPENING BALANCE. `parse_report()` puts the leading
    # `type='balance'` row into `opening_balance`/`opening_balance_at`
    # rather than into `deals`, so a series read back from `deals` alone
    # starts one deal late.
    #
    # TWO SOURCES, IN THIS ORDER, and the order is the whole point.
    # Migration 026 persists the pair the parser read, so for anything
    # ingested since, BOTH halves are recorded and the seed carries the
    # deposit's OWN timestamp -- the same instant `rtb.tester.performance`
    # seeds at, so this page and that backtest's own report now measure
    # the opening stretch from the same place.
    #
    # For a backtest ingested BEFORE 026 there is no such row and never
    # will be, so the level is derived arithmetically and stamped at the
    # first deal's time. That is the residual this codebase carried
    # everywhere until 026 and it is now confined to old rows: the LEVEL
    # is exact either way, the TIME is not, and a run whose deposit
    # predates its first trade will report a shorter opening stretch here
    # than on its own backtest page. Kept rather than dropped, because
    # dropping it would take the seed away from every candidate approved
    # before this migration -- an outage in exchange for a caveat.
    #
    # `max_stagnation_days` takes its `peak_value is None` arm at the
    # first point it is given, so without the seed the first peak is the
    # balance AFTER the first deal instead of the level the account
    # opened at.
    #
    # THE SHAPE WHERE THAT CHANGES THE NUMBER is narrow and worth naming
    # exactly, because an earlier version of this comment named a
    # different one that does not: the first deal must LOSE, and the
    # account must later rise above the post-first-deal level WITHOUT
    # regaining the opening level. The unseeded series reads that as a
    # new balance high and resets the stagnation clock; the seeded one
    # knows the account is still under water. Measured on
    # `[10000 @ d0, 9800 @ d1, 9950 @ d60, 9900 @ d214]`: seeded 214.0,
    # unseeded 154.0.
    #
    # It is NOT a general correction factor. On all five backtests in the
    # operator's own database the two agree to the digit, because in each
    # the opening level is the running maximum anyway. The seed is here
    # so the series STARTS where the account started -- which is what
    # `rtb.tester.performance` does from `opening_balance` -- not because
    # the numbers routinely move.
    #
    # `balance` is a RUNNING level, so the opening is exact arithmetic
    # backwards from the first row: it is that row's balance minus what
    # that row itself moved. On the operator's own out-of-sample run this
    # recovers 10000.00 to the cent from 9999.64 and a -0.36 commission.
    #
    # ON THE FALLBACK PATH ONLY, the level is derivable and the TIME is
    # not, so that seed carries the FIRST DEAL's time. Against a report
    # whose deposit predates its first trade, such a row therefore
    # measures the opening stretch from the first trade while the
    # backtest page measures it from the deposit. Measured on this
    # repository's captured report -- deposit 2024-01-01 00:00, first
    # deal 2024-01-02 00:04 -- that is 0.027 days against 1.030, a factor
    # of 38. `rtb.tester.report` records the same limit, and migration
    # 026 is what stops it applying to anything ingested since.
    #
    # AND THE RECORDED SEED IS CHECKED AGAINST THE SERIES IT SEEDS. A
    # recorded time LATER than the first deal would make the points
    # decrease, which `summarize_performance` refuses outright -- so a
    # page that worked before would lose its metric table. The
    # derivation could never do that (it stamps AT the first deal, so at
    # worst it ties, which the ordering check tolerates); the recorded
    # pair can, because `parse_report` takes the leading row
    # POSITIONALLY and nothing cross-checks its time. Out-of-order falls
    # back rather than being trusted.
    #
    # Absent when the first row carries no balance -- derived from
    # nothing is worse than a series that starts late and says so through
    # the metric it feeds.
    recorded = _recorded_opening(conn, backtest_id)
    first_deal_at = _parse(rows[0].time_value) if rows else None
    if recorded is not None and not (
        first_deal_at is not None and recorded[0] > first_deal_at
    ):
        balance.append(recorded)
    elif rows:
        first = rows[0]
        if first.balance is not None:
            opening = (
                float(first.balance)
                - float(first.profit)
                - float(first.commission)
                - float(first.swap)
            )
            when = _parse(first.time_value)
            if when is not None:
                balance.append((when, opening))

    for deal in rows:
        when = _parse(deal.time_value)
        if when is not None and deal.balance is not None:
            balance.append((when, float(deal.balance)))
        if not _is_trade(deal):
            continue
        if when is not None:
            trades.append(when)
        if _is_closing(deal):
            closing.append(float(deal.profit))
    return balance, closing, trades


def _recorded_opening(
    conn: sqlite3.Connection, backtest_id: int
) -> tuple[datetime, float] | None:
    """The opening pair as `ingest_report()` recorded it, or `None`.

    `None` for a backtest ingested before migration 026, and equally for
    a report whose deals table carried no leading balance row -- the two
    are indistinguishable here and want the same treatment, so the caller
    falls back to the derivation either way.

    A DATABASE WITHOUT THE TABLE IS NOT AN ERROR. This page is emitted at
    the moment of approval and must not be able to fail it, and a
    missing `backtest_openings` is exactly the
    schema-predates-the-migration case migration 025 already taught this
    module to catch rather than propagate.

    EVERY OTHER `OperationalError` IS RE-RAISED, and the narrowing is
    load-bearing rather than tidy. A bare catch turns "the database was
    locked past the busy timeout" into "no opening was recorded", and
    that silently produces the seed-at-the-first-deal series whose
    stagnation this migration exists to correct by a factor of 38 -- the
    "I could not look" / "there is nothing there" substitution this
    codebase refuses everywhere else, made invisible because the wrong
    answer looks exactly like the right one.

    An unparseable timestamp is declined rather than guessed: the
    derivation produces a seed with a defensible time, which beats one
    with a wrong one.
    """
    from rtb.storage.repositories import BacktestOpeningRepository

    try:
        opening = BacktestOpeningRepository(conn).get(backtest_id)
    except sqlite3.OperationalError as error:
        # Matched on the MESSAGE because SQLite reports a missing table
        # as plain SQLITE_ERROR, which `sqlite_errorname` cannot tell
        # apart from a syntax error or a missing column.
        if "no such table" not in str(error):
            raise
        return None
    if opening is None:
        return None
    when = _parse(opening.opening_balance_at_utc)
    if when is None:
        return None
    return (when, float(opening.opening_balance))


_BALANCE_DEAL_TYPE = "balance"
_CLOSING_DIRECTION_MARKER = "out"


def _is_trade(deal: object) -> bool:
    """A deal that moved a position, not a balance-type row.

    THE SAME RULE `rtb.tester.performance._is_trade()` APPLIES, spelled
    the same way: casefolded, and a `balance`-vs-anything-else split
    rather than an enumeration of MT5's trade types. This module reads
    the PERSISTED deal rather than the parsed one, so it cannot import
    that predicate, but re-deriving the rule differently is how the two
    would come apart.
    """
    return (deal.type or "").strip().casefold() != _BALANCE_DEAL_TYPE


def _is_closing(deal: object) -> bool:
    """A deal that CLOSED a position, i.e. realised a result.

    SUBSTRING-MATCHED ON `out`, exactly as
    `rtb.tester.performance._is_closing()` does, so every direction MT5
    spells with `out` counts: plain `out`, `in/out` for a reversal, and
    `out by` for a close-by.

    A FIRST VERSION USED `if deal.profit:` AS A PROXY and claimed in a
    comment that this was what `rtb.analytics` did. It was not, and the
    proxy is measurably wrong in two directions: it DROPS a closing deal
    whose realised result is exactly 0.00 -- a scratch trade is a closed
    trade, and losing it understates the trade count the win rate and the
    average win/loss are computed over -- and it would count any
    non-closing row that happened to carry a profit. The persisted row
    has `direction`, so the sanctioned rule was available all along.
    """
    return _CLOSING_DIRECTION_MARKER in (deal.direction or "").strip().casefold()


def _parse(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _window(
    conn: sqlite3.Connection, label: str, backtest_id: int
) -> StageWindow | None:
    """One half of the history, from the persisted deals AND the stored
    metrics.

    THE SCALARS COME FROM THE `backtests` ROW, never from re-adding the
    deals. Those numbers were extracted by `rtb.tester.performance` from
    the tester's own report, applying every rule about which rows are
    trades and which are closings; recomputing them here would be the
    second implementation `CLAUDE.md` says drifts between runs. The deals
    supply only what no scalar can: the SHAPE of the curve.
    """
    from rtb.storage.repositories import BacktestRepository

    balance, closing, trades = _balance_points(conn, backtest_id)
    if not balance:
        return None
    try:
        row = BacktestRepository(conn).get(backtest_id)
    except KeyError:
        return None
    deal_count = conn.execute(
        "SELECT count(*) FROM deals WHERE backtest_id = ?", (backtest_id,)
    ).fetchone()[0]
    try:
        summary = summarize_performance(
            net_profit=row.total_net_profit,
            gross_profit=row.gross_profit,
            gross_loss=row.gross_loss,
            profit_factor=row.profit_factor,
            expected_payoff=row.expected_payoff or 0.0,
            trade_count=row.total_trades,
            deal_count=deal_count,
            max_drawdown=row.max_drawdown or 0.0,
            max_drawdown_percent=row.max_drawdown_percent,
            closing_profits=closing,
            balance_points=balance,
            trade_times=trades,
        )
    except AnalyticsError:
        # `summarize_performance` refuses a degenerate series rather than
        # inventing one -- an out-of-order series, a non-finite level, a
        # closing-profit count disagreeing with the trades -- and it
        # raises `AnalyticsError`, which is NOT a `ValueError`.
        #
        # A first version caught `(ValueError, ZeroDivisionError)` and
        # therefore caught NOTHING this function can raise. Combined with
        # the closing-deal proxy that shipped beside it, one trade closed
        # at exactly 0.00 anywhere in the run made this propagate all the
        # way to the driver's log-and-continue handler: a correctly
        # approved candidate silently got no expediente at all.
        #
        # The CURVE is still drawable and still true, so the window keeps
        # its points and reports no summary rather than losing both.
        summary = None
    return StageWindow(
        label=label,
        backtest_id=backtest_id,
        points=tuple((when.isoformat(), level) for when, level in balance),
        summary=summary,
    )


def _optimization(conn: sqlite3.Connection, candidate_row_id: int) -> OptimizationSection:
    from rtb.storage.campaigns import OptimizationResultRepository

    # `latest_passed`, not "the last row": a candidate may hold several
    # optimization passes and only a passed one advanced it. Reading the
    # newest regardless would let a rejected pass describe an approved
    # candidate's search.
    record = OptimizationResultRepository(conn).latest_passed(candidate_row_id)
    if record is None:
        return OptimizationSection(
            available=False, unavailable_reason="no_optimization_row"
        )
    try:
        metrics = json.loads(record.grid_metrics_json)
        scores = json.loads(record.scores_json)
        selected = json.loads(record.best_params_json)
    except (TypeError, ValueError):
        return OptimizationSection(available=False, unavailable_reason="unreadable")
    if not isinstance(metrics, list) or not isinstance(scores, list):
        return OptimizationSection(available=False, unavailable_reason="unreadable")

    # THE MEDIAN AND THE SEARCH COUNT, beside the maximum. A best point is
    # a maximum over N draws and rises with N alone; the optimization
    # surface page already reports this pair, and a summary that showed
    # only the winner would be the one place in this program that does not.
    usable = sorted(
        value for value in scores if isinstance(value, int | float) and value == value
    )
    median = None
    if usable:
        middle = len(usable) // 2
        median = (
            usable[middle]
            if len(usable) % 2
            else (usable[middle - 1] + usable[middle]) / 2.0
        )
    profitable = sum(
        1
        for point in metrics
        if isinstance(point, dict) and (point.get("net_profit") or 0) > 0
    )
    return OptimizationSection(
        available=True,
        point_count=len(metrics),
        profitable_count=profitable,
        best_score=record.best_score,
        median_score=median,
        selected_label=json.dumps(selected, sort_keys=True) if selected else None,
        selected_params=selected if isinstance(selected, dict) else {},
    )


_GATES = (
    ("walk-forward", recall_walk_forward),
    ("sensitivity", recall_sensitivity),
    ("monte-carlo", recall_monte_carlo),
)


def _gates(conn: sqlite3.Connection, candidate_id: str) -> tuple[GateSection, ...]:
    """Each robustness gate, through `rtb.reporting.recall`.

    REUSED RATHER THAN RE-READ, and that is the point: `recall` already
    rebuilds each result through the ENGINE's own aggregator, checks the
    rebuilt statistics against the ones stored beside them, and refuses
    when the panel's verdict disagrees with the `passed` the gate
    recorded. A second reader here would be a second set of those rules,
    and the two would drift.

    A `RecallError` becomes an UNAVAILABLE section rather than an
    exception: this page is emitted at the moment of approval and must
    not be able to fail it.
    """
    sections: list[GateSection] = []
    for key, recall in _GATES:
        try:
            view = recall(conn, candidate_id)
        except RecallError as error:
            sections.append(
                GateSection(key=key, available=False, unavailable_reason=str(error))
            )
            continue
        judged = [item for item in view.criteria if item.passed is not None]
        sections.append(
            GateSection(
                key=key,
                available=True,
                passed=bool(judged) and all(item.passed for item in judged),
                criteria=tuple(view.criteria),
            )
        )
    return tuple(sections)


def approval_view(
    conn: sqlite3.Connection,
    candidate_id: str,
    *,
    identity: RunIdentity | None = None,
) -> ApprovalView:
    """Assemble the approved-for-demo summary for `candidate_id`.

    Takes a connection rather than opening one, so the driver can pass
    the transaction it is already inside and `python -m rtb.reporting`
    can pass a read-only one.
    """
    from rtb.storage.campaigns import (
        ApprovedPackageRepository,
        CampaignRepository,
        CandidateBacktestRepository,
        CandidateRepository,
        OOSResultRepository,
    )

    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as error:
        raise RecallError(f"no candidate {candidate_id!r} in this database") from error
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)

    windows: list[StageWindow] = []
    absent: str | None = None
    try:
        in_sample_id = CandidateBacktestRepository(conn).get(candidate.id, "in-sample")
    except sqlite3.OperationalError:
        # NO SUCH TABLE. A database at a schema version below 025 -- this
        # is not a failure and must not read as one: nothing was ever
        # recordable there. Caught HERE rather than inside the repository
        # so the reason stays distinguishable; a repository that
        # swallowed it would turn "I could not look" into "there is
        # nothing there", which is the substitution this codebase refuses
        # everywhere else.
        in_sample_id = None
        absent = "schema_predates_025"
    if in_sample_id is None:
        absent = absent or "not_recorded"
    else:
        window = _window(conn, "in-sample", in_sample_id)
        if window is None:
            absent = "no_deals"
        else:
            windows.append(window)
    oos = OOSResultRepository(conn).get(campaign.id)
    if oos is not None and oos.backtest_id is not None:
        window = _window(conn, "out-of-sample", oos.backtest_id)
        if window is not None:
            windows.append(window)

    package = ApprovedPackageRepository(conn).get(candidate.id)
    supplied = identity or RunIdentity()
    return ApprovalView(
        identity=RunIdentity(
            symbol=supplied.symbol,
            period=supplied.period,
            campaign_id=campaign.campaign_id,
            candidate_id=candidate.candidate_id,
            design_id=supplied.design_id,
            # THE STAGE THE OPERATOR ASKED FOR BY NAME. It is a real
            # pipeline stage -- the terminal one -- so it belongs in the
            # reserved set and the index lists it in the gated block.
            stage="approved-for-demo",
            in_sample_from=campaign.train_start_utc,
            in_sample_to=campaign.train_end_utc,
            out_of_sample_from=campaign.oos_start_utc,
            out_of_sample_to=campaign.oos_end_utc,
            # THE FROZEN SOURCE CHECKSUM, from the approved package
            # rather than from the caller: this page IS the record of
            # that freeze, so it must name the code the freeze pinned and
            # not whatever the caller happened to hold.
            code_sha256=package.code_sha256 if package else supplied.code_sha256,
            driven=True,
        ),
        approved_at=package.recorded_at_utc if package else None,
        code_sha256=package.code_sha256 if package else None,
        windows=tuple(windows),
        optimization=_optimization(conn, candidate.id),
        gates=_gates(conn, candidate.candidate_id),
        in_sample_absent_reason=absent,
        out_of_sample_measured=next(
            (w.summary is not None for w in windows if w.label == "out-of-sample"),
            False,
        ),
    )
