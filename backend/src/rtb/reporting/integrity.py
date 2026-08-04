"""Measurement-integrity analysis: the part of the report that says how
far the numbers can be trusted.

Every check here exists because it caught a real defect, not because it
seemed prudent. The commission that produced this package states the
provenance for each one; the short version:

- ORPHAN POSITIONS. A generated Expert discarded the return value of its
  close call and cleared its own direction flag unconditionally, so a
  failed close disarmed the exit rule permanently and the position
  survived until the stop loss reached it. On the EURUSD D1 run that
  produced holds of 767 and 409 days under a rule that exits on the next
  close above the prior high -- and while they were open, a
  `max_positions = 1` design could take no other entry at all, which is
  why one whole year of that window contains no trades.
- DECISION RECONCILIATION. Entry decisions in the diagnostic log against
  trades in the report. This is the detector that found the defect: both
  halves look healthy alone, and only the difference exposes orders that
  were decided and never executed.
- REJECTED ORDERS. The broker refused 24 orders with `[Market closed]`
  because the Expert decides on the first tick of a new bar, which in D1
  is midnight server time, when the EURUSD session is still shut.

## The orphan threshold is DECLARED, never magic

An orphan is a position held disproportionately long RELATIVE TO WHAT
ITS OWN EXIT RULE PERMITS, and nothing in a tester report states that
rule. So the threshold is resolved in one of exactly two ways, and which
one was used is always reported alongside the finding:

1. DECLARED. The caller supplies `declared_max_hold_days` from the
   design's own exit rule. Anything held longer is an orphan, full stop
   -- this is a definition, not an inference, and it is the preferred
   path.
2. ROBUST FALLBACK. No declared bound, so the threshold is
   `_ROBUST_HOLD_MULTIPLE` times the MEDIAN hold of the run's own
   trades. The multiple has a statable meaning rather than being tuned:
   the median estimates how long a typical instance of this rule takes
   to reach its exit condition, so a position held five times that long
   sat through roughly five typical exit opportunities without taking
   one. That is a different process, not a slow instance of the same
   one. The median, not the mean, precisely because the orphans
   themselves would drag a mean upward and hide behind it.

The fallback REFUSES to classify below `_MINIMUM_TRADES_FOR_ROBUST_
THRESHOLD` trades, and the refusal direction matters: it reports the
analysis as UNAVAILABLE with its reason, never as "no orphans found". A
median over four trades is noise, and a noisy threshold that happens to
find nothing would read as a clean bill of health.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from rtb.flow.diagnostics import SignalDecision, SignalEvalRecord
from rtb.reporting.models import (
    DecisionReconciliation,
    IntegrityReport,
    OrphanSpan,
    PairedTrade,
    RejectedOrder,
)

__all__ = [
    "THRESHOLD_DECLARED",
    "THRESHOLD_ROBUST_MEDIAN",
    "UNAVAILABLE_DEGENERATE_MEDIAN",
    "UNAVAILABLE_TOO_FEW_TRADES",
    "OrphanPolicy",
    "build_integrity_report",
    "harvest_rejected_orders",
    "reconcile_decisions",
]

THRESHOLD_DECLARED = "declared"
THRESHOLD_ROBUST_MEDIAN = "robust_median"
UNAVAILABLE_TOO_FEW_TRADES = "too_few_trades"
UNAVAILABLE_DEGENERATE_MEDIAN = "degenerate_median"

_ROBUST_HOLD_MULTIPLE = 5.0
"""Multiples of the median hold above which a position is an orphan.

See this module's docstring for the justification. Reversal condition,
stated so a future reader can tell whether this still holds: it assumes
the exit condition is checked at least once per typical hold, i.e. that
the median hold measures time-to-exit-condition. A strategy whose exits
are deliberately scheduled far apart (a monthly rebalance, a
hold-to-expiry rule) breaks that assumption, and such a design must pass
`declared_max_hold_days` instead of relying on this fallback.
"""

_MINIMUM_TRADES_FOR_ROBUST_THRESHOLD = 10
"""Below this many trades the robust fallback refuses to classify.

Ten is the smallest count at which a median is not dominated by one
observation. The claim is exactly that and no more -- it is not a claim
of statistical power, and it does not make the threshold above it
reliable, only non-degenerate.
"""

_JOURNAL_REJECTION_PATTERN = re.compile(
    r"(?P<date>\d{4}\.\d{2}\.\d{2})\s+(?P<time>\d{2}:\d{2}:\d{2})"
    r"[^\n]*?failed\s+(?:\w+\s+)*?(?P<operation>buy|sell)\s+"
    r"(?P<volume>\d+(?:\.\d+)?)\s+(?P<symbol>[^\s,]+)"
    r"(?P<close>,\s*close\s+#\d+)?"
    r"[^\[\]\n]*\[(?P<reason>[^\]\n]*)\]",
    re.IGNORECASE,
)
"""The tester journal's own rejected-order line.

Matched on SHAPE rather than on a fixed vocabulary of order kinds
(`market`, `instant`, ...) or a fixed symbol: `(?:\\w+\\s+)*?` absorbs
whatever words sit between `failed` and the side, and the symbol is
`\\S+`. A closed vocabulary here would silently harvest zero rejections
against a broker whose journal words the line differently -- and zero
rejections is exactly what a healthy run also looks like, so the failure
would be invisible.

The `close #N` fragment is what separates a rejected EXIT from a
rejected ENTRY. It is optional and its PRESENCE is the whole signal.
"""


@dataclass(frozen=True, slots=True)
class OrphanPolicy:
    """How this run decides a position was held disproportionately long.

    Construct with `declared(...)` when the design's exit rule bounds the
    hold, and use the default otherwise. Both paths report which one ran.
    """

    declared_max_hold_days: float | None = None
    robust_multiple: float = _ROBUST_HOLD_MULTIPLE
    minimum_trades: int = _MINIMUM_TRADES_FOR_ROBUST_THRESHOLD

    @classmethod
    def declared(cls, max_hold_days: float) -> OrphanPolicy:
        if not (max_hold_days > 0.0):
            raise ValueError(
                f"declared_max_hold_days must be positive, got {max_hold_days!r} -- a "
                "non-positive bound would classify every trade as an orphan"
            )
        return cls(declared_max_hold_days=max_hold_days)

    def resolve(
        self, holds: Sequence[float]
    ) -> tuple[float | None, str, float | None, str | None]:
        """`(threshold_days, kind, median_days, unavailable_kind)`.

        Exactly one of `threshold_days` and `unavailable_kind` is
        non-`None`.

        `kind` and `unavailable_kind` are ENUM-LIKE KEYS, never prose.
        The report always states how the threshold was reached -- an
        operator must never have to guess a number's provenance -- but
        the sentence that states it belongs in
        `rtb.reporting.copy_es`, not here. Returning English prose from
        this function printed English into the middle of a Spanish
        report and made the wording unreachable to a translator.
        `median_days` is returned alongside so the copy layer can render
        the arithmetic without recomputing it.
        """
        if self.declared_max_hold_days is not None:
            return (self.declared_max_hold_days, THRESHOLD_DECLARED, None, None)
        if len(holds) < self.minimum_trades:
            return (None, THRESHOLD_ROBUST_MEDIAN, None, UNAVAILABLE_TOO_FEW_TRADES)
        median = statistics.median(holds)
        if median <= 0.0:
            return (None, THRESHOLD_ROBUST_MEDIAN, median, UNAVAILABLE_DEGENERATE_MEDIAN)
        return (self.robust_multiple * median, THRESHOLD_ROBUST_MEDIAN, median, None)


def reconcile_decisions(
    signal_evals: Sequence[SignalEvalRecord], reported_trades: int
) -> DecisionReconciliation:
    """Entry decisions in the diagnostic log against trades in the
    report.

    An entry decision is a `SIGNAL_EVAL` record whose `signal` is not
    `none`. `own_count` is deliberately NOT consulted: a record emitted
    while a position is already open still represents a decision the
    strategy reached, and filtering those out here would mask exactly the
    case where an orphan position blocked entries the log shows were
    wanted.
    """
    entries = sum(1 for record in signal_evals if record.signal is not SignalDecision.NONE)
    return DecisionReconciliation(entry_decisions=entries, reported_trades=reported_trades)


def harvest_rejected_orders(journal_text: str) -> tuple[RejectedOrder, ...]:
    """Every order the broker refused, in journal order.

    Returns an EMPTY tuple for a journal with no rejections, which is
    indistinguishable in the return value from a journal this parser
    could not read. The caller distinguishes them by whether it had a
    journal at all -- `build_integrity_report()` takes `journal_text` as
    `None` when there was none, and the report renders "not available"
    rather than "none found". Collapsing those two is how a silent parse
    failure reads as a clean run.
    """
    harvested: list[RejectedOrder] = []
    for match in _JOURNAL_REJECTION_PATTERN.finditer(journal_text):
        stamp = f"{match['date'].replace('.', '-')} {match['time']}"
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            # A line whose shape matched but whose date is not a real
            # calendar date. Skipped rather than raised: one malformed
            # journal line must not destroy the whole report, and the
            # rejection list is supporting evidence rather than the
            # measurement.
            continue
        harvested.append(
            RejectedOrder(
                when=when,
                operation=match["operation"].lower(),
                volume=float(match["volume"]),
                is_exit=match["close"] is not None,
                reason=match["reason"].strip(),
            )
        )
    return tuple(harvested)


def _window_days(
    trades: Sequence[PairedTrade],
    window_from: datetime | None,
    window_to: datetime | None,
) -> tuple[float | None, bool]:
    """The span the exposure percentages are measured against.

    Prefers the DECLARED test window, because that is the interval the
    strategy was given and therefore the honest denominator for
    "how much of it was the account committed". Falls back to the
    observed first-entry-to-last-exit span, which UNDERSTATES the window
    whenever the strategy waited before entering -- and the fallback is
    reported as such rather than silently substituted, since a strategy
    that entered late is exactly the case where the two differ most.
    """
    if window_from is not None and window_to is not None:
        span = (window_to - window_from).total_seconds() / 86400.0
        if span > 0.0:
            return span, True
    if not trades:
        return None, False
    span = (
        max(trade.exit_time for trade in trades) - min(trade.entry_time for trade in trades)
    ).total_seconds() / 86400.0
    return (span, False) if span > 0.0 else (None, False)


def build_integrity_report(
    trades: Sequence[PairedTrade],
    *,
    pairing_ok: bool,
    ambiguous_deal_count: int,
    concurrent_same_side_closes: int,
    policy: OrphanPolicy | None = None,
    window_from: datetime | None = None,
    window_to: datetime | None = None,
    signal_evals: Sequence[SignalEvalRecord] | None = None,
    journal_text: str | None = None,
    reported_trade_count: int | None = None,
) -> tuple[IntegrityReport, tuple[PairedTrade, ...]]:
    """The integrity findings, plus the trade list with orphans marked.

    Returns BOTH because the two must agree: the trade table highlights
    exactly the rows the orphan spans describe, and re-deriving the flag
    at render time is how a table and its own summary drift apart.

    `signal_evals` and `journal_text` are OPTIONAL INPUTS. Absent, their
    sections are reported as unavailable and named as such -- never
    omitted silently, which would let a run with no diagnostic log look
    like a run whose decisions all reconciled.

    `concurrent_same_side_closes` is REQUIRED and deliberately has no
    default. It briefly defaulted to `0`, which under this field's own
    semantics is not "not measured" but the strong claim that FIFO
    attribution cannot have picked the wrong leg anywhere in this run. A
    caller that simply forgot the argument would have asserted that
    guarantee on its behalf. There is no honest default here, so there
    is none: pass `count_concurrent_same_side(report)`.
    """
    policy = policy or OrphanPolicy()
    holds = [trade.hold_days for trade in trades]
    threshold, kind, median, unavailable = policy.resolve(holds)

    if threshold is None:
        marked = tuple(trades)
        orphans: tuple[OrphanSpan, ...] = ()
    else:
        marked = tuple(
            PairedTrade(
                number=trade.number,
                side=trade.side,
                entry_time=trade.entry_time,
                exit_time=trade.exit_time,
                hold_days=trade.hold_days,
                volume=trade.volume,
                entry_price=trade.entry_price,
                exit_price=trade.exit_price,
                gross=trade.gross,
                commission=trade.commission,
                swap=trade.swap,
                net=trade.net,
                balance_after=trade.balance_after,
                is_orphan=trade.hold_days > threshold,
            )
            for trade in trades
        )
        orphans = tuple(
            OrphanSpan(
                trade_number=trade.number,
                entry_time=trade.entry_time,
                exit_time=trade.exit_time,
                hold_days=trade.hold_days,
                net=trade.net,
            )
            for trade in marked
            if trade.is_orphan
        )

    orphan_days = sum(span.hold_days for span in orphans)
    net_attributed = sum(span.net for span in orphans)
    clean = [trade for trade in marked if not trade.is_orphan]
    net_excluding = sum(trade.net for trade in clean)

    window, window_is_declared = _window_days(marked, window_from, window_to)
    nominal_exposure = None
    real_exposure = None
    if window:
        nominal_exposure = 100.0 * sum(holds) / window
        real_exposure = 100.0 * sum(trade.hold_days for trade in clean) / window

    # THE REPORT'S OWN TRADE COUNT, NOT THE PAIRED ONE.
    #
    # Pairing DROPS a deal it cannot resolve unambiguously, so `marked`
    # is short by however many deals were ambiguous. Reconciling against
    # it made a pairing failure look identical to a broker rejection --
    # two unrelated defects producing the same gap, under a message that
    # asserts the order was sent and never executed. The tester's own
    # `total_trades` is the honest denominator: it is what "trades the
    # report contains" means.
    reconciliation = (
        None
        if signal_evals is None
        else reconcile_decisions(
            signal_evals,
            reported_trades=len(marked) if reported_trade_count is None else reported_trade_count,
        )
    )
    rejected = () if journal_text is None else harvest_rejected_orders(journal_text)

    return (
        IntegrityReport(
            orphans=orphans,
            orphan_threshold_days=threshold,
            orphan_threshold_kind=kind,
            orphan_threshold_median_days=median,
            orphan_unavailable_kind=unavailable,
            orphan_robust_multiple=policy.robust_multiple,
            orphan_minimum_trades=policy.minimum_trades,
            orphan_days=orphan_days,
            window_days=window,
            window_is_declared=window_is_declared,
            net_attributed_to_orphans=net_attributed,
            net_excluding_orphans=net_excluding,
            trades_excluding_orphans=len(clean),
            real_exposure_percent=real_exposure,
            nominal_exposure_percent=nominal_exposure,
            reconciliation=reconciliation,
            rejected_orders=rejected,
            journal_available=journal_text is not None,
            pairing_ok=pairing_ok,
            ambiguous_deal_count=ambiguous_deal_count,
            concurrent_same_side_closes=concurrent_same_side_closes,
        ),
        marked,
    )
