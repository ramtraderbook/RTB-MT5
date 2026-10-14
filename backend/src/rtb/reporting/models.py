"""Value types for the backtest reporting surface.

Every type here is a frozen dataclass carrying ALREADY-DERIVED facts. No
type in this module reads a file, consults a clock, or performs I/O --
the whole point of the reporting package is that the page and the CLI
block are pure functions of these values plus an injected clock, so a
golden-file test pins real output rather than a mock of it.

`| None` means NOT MEASURABLE, never zero. That discipline is inherited
deliberately from `rtb.analytics.performance.PerformanceSummary`, whose
docstring states the reason: a substituted `0.0` for an undefined ratio
is indistinguishable from a genuine zero, and the operator reading the
table cannot tell which one they are looking at. The same rule extends
here to whole SECTIONS: an analysis the inputs could not support is
`None` and is rendered as an explicit absence, never as an empty chart.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rtb.analytics.performance import PerformanceSummary
from rtb.reports_root import is_servable_segment

__all__ = [
    "AnalysisBucket",
    "BacktestAnalysis",
    "DecisionReconciliation",
    "GridPoint",
    "GridSummary",
    "HistogramBin",
    "IntegrityReport",
    "MonthCell",
    "OrphanSpan",
    "PairedTrade",
    "RejectedOrder",
    "RunIdentity",
    "TradeExtremes",
]


@dataclass(frozen=True, slots=True)
class RunIdentity:
    """What the operator needs to know a report is about, before reading
    a single number.

    EVERY field is optional, and that is a contract rather than
    convenience. This package is wired into five call sites (see
    `rtb.reporting.sink`) and they know wildly different amounts: the
    orchestrator driver holds the campaign, the candidate and the whole
    window layout, while the MCP smoke adapter holds a design id and a
    symbol and genuinely nothing else. A required field would force the
    poorer call sites to invent a value, and an invented identity on a
    report an operator uses to judge a strategy is worse than a visibly
    missing one -- so an unknown field renders as an explicit dash.

    THE MEASURED WINDOW IS NOT THE CAMPAIGN'S WINDOW, and conflating
    them was a real defect. `window_from`/`window_to` are the dates THIS
    backtest actually ran over; `in_sample_*`/`out_of_sample_*` are the
    campaign's declared layout, shown for context. They coincide only for
    the in-sample stage. A smoke run covers a clamped prefix of the train
    span and an out-of-sample run covers the OOS span -- so measuring
    exposure or drawing the by-year axis against the campaign's train
    window understated a 6-month OOS run's exposure by an order of
    magnitude and rendered seven years of untraded "empty" year buckets
    the run never touched.

    `window_from`/`window_to` therefore drive every derived denominator,
    and `in_sample_*` is consulted only as a fallback for a caller that
    supplied neither.
    """

    symbol: str | None = None
    period: str | None = None
    campaign_id: str | None = None
    candidate_id: str | None = None
    design_id: str | None = None
    code_sha256: str | None = None
    stage: str | None = None

    driven: bool = False
    """Whether the CAMPAIGN STATE MACHINE emitted this, not a human.

    `rtb.orchestrator.driver._report_identity()` is the only place in
    this codebase that sets it, and that is the entire guarantee: a
    report carrying `driven=True` was written by
    `run_candidate_pipeline()` after a gate ran. Every other construction
    site -- the MCP adapters, `python -m rtb.reporting`, `rtb.flow`,
    `rtb.tester.pipeline` -- takes the default.

    It exists because the STAGE NAME cannot answer this. The seven
    reserved names classify every report already on disk correctly, but
    a hand-driven run may borrow one (`--stage in-sample` on a loose
    backtest), and then the name says "pipeline" about a run no gate ever
    saw. The name rule is retroactive and this is authoritative; the
    index prefers this and falls back to the name.
    """

    window_from: str | None = None
    window_to: str | None = None
    in_sample_from: str | None = None
    in_sample_to: str | None = None
    out_of_sample_from: str | None = None
    out_of_sample_to: str | None = None
    tick_model: str | None = None
    history_quality: str | None = None
    deposit: float | None = None
    currency: str | None = None
    leverage: int | None = None

    @property
    def slug(self) -> str:
        """The filesystem-safe identity segment `rtb.reporting.sink`
        keys a report's output directory on.

        Falls back through candidate -> design -> campaign -> symbol
        before giving up, because the five call sites populate different
        subsets and an empty path segment would silently write every
        report from every candidate into one shared directory.

        ASCII, AND THAT IS A NARROWING. This used to sanitise with
        `str.isalnum()`, which is UNICODE-AWARE: it rewrote punctuation to
        `-` and passed every Unicode LETTER through untouched. The route
        that serves these directories gates on an ASCII allow-list, so a
        campaign id carrying an accent produced a directory the index
        listed with a clickable link that then 404'd. Measured:
        `20260804-eurusd-d1-senal-001` (with the tilde) survived this
        function byte-for-byte and failed `is_servable_segment`.

        The two rules are now ONE rule, in `rtb.reports_root` -- the leaf
        `rtb.api` and `rtb.reporting` already share for exactly this
        reason. The writer is what narrowed, because the reader's class
        is a traversal allow-list and widening it to Unicode would trade
        a dead link for a security question.

        Nothing already on disk is renamed: `rtb.identifiers` requires
        ASCII at all three creation surfaces, so no minted identifier is
        affected, and the directories that exist are ASCII too.
        """
        for value in (self.candidate_id, self.design_id, self.campaign_id, self.symbol):
            if value:
                cleaned = "".join(
                    character if is_servable_character(character) else "-"
                    for character in value
                ).strip("-")
                if cleaned and is_servable_segment(cleaned):
                    return cleaned
        return "unidentified"



def is_servable_character(character: str) -> bool:
    """One character of a directory OR filename segment, against the
    shared rule.

    Spelled per-character rather than by testing the whole value, because
    the point is to REWRITE what does not fit rather than reject it -- a
    report that refuses to be written because its id has a dot is an
    outage, not a guard.

    `rtb.reporting.sink` uses it for the filename's stage segment too.
    That segment had its own copy of the OLD Unicode-aware rule, so
    `--stage senal` (with the tilde) minted a file the index listed and
    the route refused -- the directory half of this defect was fixed
    while the filename half survived.
    """
    return is_servable_segment(character) and character != "."

@dataclass(frozen=True, slots=True)
class PairedTrade:
    """One round-trip position, entry matched to exit.

    `net` is the WHOLE cost of the round trip -- the exit's realised
    profit plus BOTH legs' commission and swap. An operator comparing
    this against the tester's own `profit` column will see a different
    number, and the difference is exactly the costs MT5 reports on
    separate rows. Reporting gross where the operator expects net is how
    a strategy that loses money on commission reads as breakeven.

    `hold_days` is ELAPSED calendar time between the two fills, not bar
    count and not session time. That is the only span derivable from a
    tester report's deal rows, and it is the span the orphan rule below
    is defined against.
    """

    number: int
    side: str
    entry_time: datetime
    exit_time: datetime
    hold_days: float
    volume: float
    entry_price: float
    exit_price: float
    gross: float
    commission: float
    swap: float
    net: float
    balance_after: float | None
    is_orphan: bool = False


@dataclass(frozen=True, slots=True)
class OrphanSpan:
    """A stretch of the test window during which one disproportionately
    long position was open.

    Named a SPAN rather than a trade because its whole reason to exist is
    the interval: while it was open a `max_positions = 1` design could
    take no other entry, so the cost of an orphan is not only its own
    negative `net` but every trade the window could not contain.
    """

    trade_number: int
    entry_time: datetime
    exit_time: datetime
    hold_days: float
    net: float


@dataclass(frozen=True, slots=True)
class DecisionReconciliation:
    """Entry decisions the diagnostic log recorded, against trades the
    tester report actually contains.

    This is the detector that found the defect the whole reporting
    package was commissioned around (Engram #3632/#3633): the log said an
    entry was decided, the report had no trade, and the difference was
    orders the broker rejected with `[Market closed]` while the EA
    recorded the decision anyway. A verdict-only pipeline cannot see it,
    because both halves individually look healthy.

    `missing` is deliberately `decisions - trades` and can be NEGATIVE. A
    negative value means more trades than decisions, which is a different
    defect (a position closed by stop loss without a decision, or a
    carried-in log from an earlier run) and clamping it to zero would
    hide it.
    """

    entry_decisions: int
    reported_trades: int

    @property
    def missing(self) -> int:
        return self.entry_decisions - self.reported_trades

    @property
    def reconciled(self) -> bool:
        return self.missing == 0


@dataclass(frozen=True, slots=True)
class RejectedOrder:
    """One order the broker refused, harvested from the tester journal.

    `is_exit` is carried separately because a rejected EXIT is strictly
    worse than a rejected ENTRY: a missed entry is a trade that never
    happened, while a missed exit leaves a position open past the signal
    that was supposed to close it -- so the trade that DOES appear in the
    report is not the one the declared rule describes either.
    """

    when: datetime
    operation: str
    volume: float
    is_exit: bool
    reason: str


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    """Everything that says how far the measurement can be trusted,
    separated from the measurement itself.

    Kept apart from `PerformanceSummary` on purpose, and the separation
    is the operator protocol's own rule (`CLAUDE.md`, "A gate verdict and
    a measurement are separate facts"): a run can produce impeccable
    numbers over a window that a broken exit rule spent half of blocked.
    The numbers are not wrong -- they are just not measuring what the
    strategy declared.

    An EMPTY report (`not has_findings`) is a real, reportable outcome
    and renders as such. It is not the same as an analysis that could not
    run: `orphan_unavailable_kind` names why the orphan pass was skipped,
    so "no orphans found" and "orphans were never looked for" can never
    be confused.

    THE THRESHOLD'S PROVENANCE IS A KIND, NOT A SENTENCE. `orphan_
    threshold_kind` is one of `"declared"` / `"robust_median"`, and
    `orphan_unavailable_kind` one of `"too_few_trades"` /
    `"degenerate_median"`, each accompanied by the numbers that produced
    it. An earlier revision carried an English prose explanation instead,
    which printed English sentences into the middle of a Spanish operator
    report -- and made the wording untranslatable without editing
    analysis code. Emitting a kind plus its numbers keeps every
    user-visible string in `rtb.reporting.copy_es`, where the whole
    package's copy lives.
    """

    orphans: tuple[OrphanSpan, ...]
    orphan_threshold_days: float | None
    orphan_threshold_kind: str
    orphan_threshold_median_days: float | None
    orphan_unavailable_kind: str | None
    orphan_robust_multiple: float
    orphan_minimum_trades: int
    orphan_days: float
    window_days: float | None
    net_attributed_to_orphans: float
    net_excluding_orphans: float
    trades_excluding_orphans: int
    window_is_declared: bool
    """Whether `window_days` came from a DECLARED window or was observed.

    Carried as data because the exposure percentages mean different
    things in the two cases: against a declared window they answer "how
    much of the period given to the strategy was the account committed",
    while against the observed first-entry-to-last-exit span they answer
    a narrower question and read HIGHER, because a strategy that waited
    months before entering has that wait excluded from the denominator.
    Two earlier docstrings claimed the fallback was "reported as such"
    while nothing in the data distinguished them -- this is the field
    that makes the claim true.
    """

    real_exposure_percent: float | None
    nominal_exposure_percent: float | None
    """Time in market as a share of the measured window.

    NOT CLAMPED TO 100%, deliberately. Both sum each trade's hold and
    divide by the window, so a design holding several positions at once
    -- anything not satisfying the `max_positions = 1` assumption
    `OrphanSpan` documents -- legitimately exceeds 100%. Clamping would
    hide exactly that: a report reading "100%" would be
    indistinguishable from a genuinely fully-invested single-position
    run, while "180%" tells the operator positions overlapped. The
    number is a ratio of position-time to wall-clock time, not an
    occupancy percentage, and it is labelled as exposure rather than as
    utilisation for that reason.
    """
    reconciliation: DecisionReconciliation | None
    rejected_orders: tuple[RejectedOrder, ...]
    journal_available: bool
    pairing_ok: bool
    ambiguous_deal_count: int
    concurrent_same_side_closes: int
    """Closes that happened while more than one leg was open on their side.

    A DIFFERENT failure mode from `ambiguous_deal_count`, and the two must
    not be read as one. An ambiguous deal is one pairing REFUSED to match;
    this counts deals pairing matched confidently and might have matched
    to the wrong leg, because a tester report carries no MT5 position id
    and FIFO then picks the oldest candidate rather than the targeted one.

    Zero is a real guarantee rather than an absence of evidence: with at
    most one leg open per side, FIFO and position-targeted attribution
    cannot disagree. Anything above zero means the trade list may be
    right and cannot be shown to be.
    """

    @property
    def has_findings(self) -> bool:
        return bool(
            self.orphans
            or self.rejected_orders
            or not self.pairing_ok
            or self.concurrent_same_side_closes
            or (self.reconciliation is not None and not self.reconciliation.reconciled)
        )

    @property
    def fully_analysed(self) -> bool:
        """Every check this report can make actually RAN.

        Distinct from `has_findings`, and the distinction is the
        package's own contract: an analysis that could not run must never
        read as "nothing found". Without this, a run with no diagnostic
        log and no journal reported "no findings" -- which the reader
        takes as a clean bill of health for checks that were never
        performed. `rejected_orders == ()` alone cannot carry it either,
        because an empty tuple is what a CLEAN journal also produces.
        """
        return (
            self.orphan_unavailable_kind is None
            and self.reconciliation is not None
            and self.journal_available
        )

    @property
    def orphan_share_of_window_percent(self) -> float | None:
        if not self.window_days:
            return None
        return 100.0 * self.orphan_days / self.window_days

    @property
    def orphan_share_of_net_percent(self) -> float | None:
        """The share of the run's net result the orphan positions
        explain.

        `None` when the total net is zero: the share would be a division
        by zero, and substituting `0.0%` would read as "the orphans cost
        nothing" when what actually happened is that the question has no
        answer.
        """
        total = self.net_attributed_to_orphans + self.net_excluding_orphans
        if total == 0.0:
            return None
        return 100.0 * self.net_attributed_to_orphans / total


@dataclass(frozen=True, slots=True)
class AnalysisBucket:
    """One group of trades in a breakdown -- a year, a weekday, a hold
    band, a side.

    `is_empty` marks a bucket that exists in the axis but contains no
    trade. Those are carried through rather than dropped, because the
    encargo's own rule applies to every categorical axis and not only to
    years: omitting a bucket with no trades suggests a continuous series
    that does not exist. A year the strategy sat out entirely is one of
    the most informative cells in the whole report.
    """

    key: str
    label: str
    net: float
    trade_count: int
    win_count: int
    is_empty: bool = False

    @property
    def win_rate_percent(self) -> float | None:
        if not self.trade_count:
            return None
        return 100.0 * self.win_count / self.trade_count


@dataclass(frozen=True, slots=True)
class HistogramBin:
    low: float
    high: float
    count: int


@dataclass(frozen=True, slots=True)
class MonthCell:
    year: int
    month: int
    net: float
    trade_count: int
    win_count: int


@dataclass(frozen=True, slots=True)
class TradeExtremes:
    """Tail and streak statistics -- the facts an average hides.

    `payoff_ratio` is average win over the MAGNITUDE of average loss, and
    `breakeven_win_rate_percent` is the hit rate that ratio needs to
    break even (`1 / (1 + payoff)`). The pair is reported together
    because neither is interpretable alone: a payoff of 0.43 is not
    "bad", it is a requirement to win 70% of the time, and the gap
    between that requirement and the actual hit rate IS the expectancy.

    EVERYTHING IN THIS TYPE IS COMPUTED ON NET, and that is a correction
    rather than a preference. Net means the round trip's true result --
    realised profit plus BOTH legs' commission and swap -- while
    `PerformanceSummary.average_win`/`average_loss`/`win_rate_percent`
    are derived from each closing deal's GROSS profit column, because
    that is what an MT5 summary grid reports.

    The two bases give different answers, and mixing them produces a
    comparison that looks rigorous and is not: on the run this package
    was built against, the net payoff of 0.428 demands a 70.0% hit rate
    while the GROSS hit rate is 61.8% and the NET one is 58.2%. Quoting
    the net requirement against the gross achievement (which the approved
    report this package reproduces did) understates the gap. So
    `net_win_rate_percent` is carried here explicitly: it is the figure
    `breakeven_win_rate_percent` must be compared against, and the
    summary's gross rate stays in the metric table under its own name.
    """

    largest_win: float | None
    largest_loss: float | None
    max_win_streak: int
    max_loss_streak: int
    median_hold_days: float | None
    average_hold_days: float | None
    average_net_win: float | None
    average_net_loss: float | None
    net_win_rate_percent: float | None
    payoff_ratio: float | None
    breakeven_win_rate_percent: float | None


@dataclass(frozen=True, slots=True)
class BacktestAnalysis:
    """The complete derived reading of one backtest.

    Holds the operator metric table (`summary`) UNCHANGED alongside
    everything derived from the deal rows. The summary is never
    recomputed here: it comes from
    `rtb.tester.performance.summarize_backtest_report()`, which owns
    every extraction rule, and re-deriving any of its fields in this
    package is precisely the drift that module exists to prevent.
    """

    identity: RunIdentity
    summary: PerformanceSummary
    trades: tuple[PairedTrade, ...]
    balance_curve: tuple[tuple[datetime, float, float], ...]
    by_year: tuple[AnalysisBucket, ...]
    by_weekday: tuple[AnalysisBucket, ...]
    by_duration: tuple[AnalysisBucket, ...]
    by_side: tuple[AnalysisBucket, ...]
    monthly: tuple[MonthCell, ...]
    years_covered: tuple[int, ...]
    histogram: tuple[HistogramBin, ...]
    extremes: TradeExtremes
    integrity: IntegrityReport


@dataclass(frozen=True, slots=True)
class GridPoint:
    """One measured point of a multi-backtest structure.

    Used for all three shapes the driver runs -- an optimization grid
    point, a walk-forward fold, an OAT sensitivity step -- because the
    reporting question is identical in each: which points were measured,
    what did each one score, and how stable is the answer across them.
    `parameters` is the point's own coordinate (axis -> value) and is
    empty for a fold, whose coordinate is its window rather than a
    parameter.
    """

    label: str
    parameters: tuple[tuple[str, str], ...]
    net_profit: float
    profit_factor: float | None
    trade_count: int
    max_drawdown: float
    return_to_max_drawdown: float | None
    score: float | None
    selected: bool = False
    window_from: str | None = None
    window_to: str | None = None

    expected_payoff: float | None = None
    win_rate_percent: float | None = None
    max_stagnation_days: float | None = None
    max_drawdown_percent: float | None = None
    gross_profit: float | None = None
    gross_loss: float | None = None
    """Per-point detail, when the caller kept it.

    All `| None` because availability depends on the STRUCTURE rather
    than on the run: an optimization can supply them — its runner holds
    each point's parsed report for a moment and now offers it to an
    observer — while a walk-forward fold and a sensitivity step carry
    only what their own result type recorded. `None` renders as an
    explicit dash, never as a zero, so a missing column reads as "not
    kept" rather than as "measured and empty".

    Per-point DEAL detail is still deliberately absent: a trade list, a
    balance curve, an integrity pass. Those grow with the grid; these are
    a fixed handful of scalars, which is what makes them affordable.
    """


@dataclass(frozen=True, slots=True)
class GridSummary:
    """A whole structure of backtests, reduced to ONE report.

    This is the aggregate the encargo requires instead of one page per
    grid point: an optimization runs a backtest per point, and a page per
    point would multiply run time and bury the only question that matters
    -- whether the selected point is a peak the neighbours support or a
    spike surrounded by losses.

    `selected_label` is `None` when nothing was selectable, which is a
    real and reportable outcome (`AllPointsUnprofitableError`), not a
    missing value. It is also what `selected_point` below keys on: a
    structure that chose nothing has no point whose metrics could stand
    for it, and the index shows dashes for exactly that reason rather
    than as a blanket rule about structures. That outcome is reported through
    `rtb.reporting.builders.grid_from_unselectable_points()`, which the
    driver calls on the rejection path -- an earlier revision emitted
    only on the success path, which left this entire branch unreachable
    and produced no page for the one grid an operator most needs to see.

    `unselectable_reason` is a KEY (`"all_points_unprofitable"`), never
    prose, for the same reason `IntegrityReport` emits kinds: every
    user-visible sentence belongs in `rtb.reporting.copy_es`. It carries
    no accompanying number: a first draft added an `unselectable_detail`
    field for one, but no caller populated it and no renderer read it, so
    it was removed rather than left as a field that looks like data.
    """

    identity: RunIdentity
    kind: str
    points: tuple[GridPoint, ...]
    axis_names: tuple[str, ...]
    selected_label: str | None
    unselectable_reason: str | None
    profile_evidence_json: str | None = None

    @property
    def selected_point(self) -> GridPoint | None:
        """The point this structure CHOSE, if it chose one.

        The one thing a grid produces that a single set of numbers can
        honestly stand for. A grid has twenty-five profit factors and no
        profit factor of its own -- but it has exactly one selected
        point, that point is a real measured backtest, and it is the
        thing that advances to every later stage of the pipeline. An
        index row that showed nothing for an optimization was hiding the
        only outcome the operator needed from it.

        `None` when nothing was selected, which is a different statement
        and renders differently: a grid whose every point the objective
        rejected has no result to summarise, and dashes are then the
        honest answer rather than a convention.
        """
        for point in self.points:
            if point.selected:
                return point
        return None

    @property
    def measured_count(self) -> int:
        return len(self.points)

    @property
    def profitable_count(self) -> int:
        return sum(1 for point in self.points if point.net_profit > 0.0)


def profile_evidence_payload(raw: str) -> dict:
    """Read optional report data only; structural shape never grants native authority."""
    import json

    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("profile evidence object required")
        version = value.get("schema_version")
        if type(version) is not int or version != 1:
            return {"state": "unavailable", "reason": "unsupported_profile_evidence_version"}
        if (value.get("kind") not in ("staged_joint_profile", "separate_oat_profile")
                or not isinstance(value.get("statistics"), dict)
                or not isinstance(value.get("neighbours"), dict)
                or not isinstance(value.get("source_plan"), dict)):
            raise ValueError("profile evidence shape differs")
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        return {"state": "unavailable", "reason": "malformed_profile_evidence"}
    return value
