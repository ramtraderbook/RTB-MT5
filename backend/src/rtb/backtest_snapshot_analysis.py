"""Reused rich derivations for one retained backtest run.

This module COMPOSES existing RTB calculations; it owns no economics of its own.
`rtb.reporting.sink.analyze_backtest_report()` already produces the 19-field
`PerformanceSummary`, the paired net trades, the realized balance curve, the
year/weekday/duration/side/monthly groupings, the net histogram, the tail and
streak statistics, and the integrity reading; `rtb.reporting.significance` already
owns the sampling-error assessment; `rtb.reporting.costs` already owns the paired
commission/swap reading and the declared-cost scenario. All of them are reused
here verbatim, and a metric whose population basis differs keeps a different
identifier, so the closing-deal (gross) population, the paired net slice
population and the completed-operation population can never be read as one
another or silently rebased onto the completed-operation headline. The orphan
findings and the exposure pair are measured over the PAIRED SLICES the classifier
reasons about -- one row per closing slice, so the two partial closes of a single
operation are two rows -- while the completed-operation headline stays the separate
`completed_trade_count` this module only REPORTS and never re-derives.

Three rules this module refuses to break:

* A cost scenario is DECLARED, never assumed. With no declared `CostModel` the
  scenario panel is `not_applicable` with its reason, while the costs the tester
  actually recorded stay reported as measured evidence.
* The measured window is the one the caller supplied for this dispatch and stays
  separate from the report's own declared period; observed deal endpoints fill
  neither, and no clock is converted to UTC.
* A metric with no measurable value is `unavailable` with a machine-readable
  reason. Zero is a measurement and stays available.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from rtb.backtest_snapshot_contract import (
    BROKER_SERVER_NAIVE_CLOCK,
    RICH_METRIC_DEFINITIONS,
    SAMPLE_POPULATIONS,
    SUMMARY_FIELD_SPECS,
    SUMMARY_NUMERIC_FIELDS,
    SUMMARY_TIMESTAMP_FIELDS,
    Availability,
    BacktestSnapshot,
    RichAnalysis,
    RichFlag,
    RichMeasure,
    RichMetric,
    RichPanel,
    RichPanelRow,
    RichUnit,
    SummaryTimeContext,
    SummaryTimestamp,
    SummaryValue,
    depends_on_orphan_classification,
    depends_on_paired_attribution,
    orphan_unavailable_reason,
    snapshot_content_sha256,
)
from rtb.reporting.costs import CostAdjustment, CostModel, adjust_for_costs
from rtb.reporting.integrity import OrphanPolicy
from rtb.reporting.models import AnalysisBucket, BacktestAnalysis
from rtb.reporting.significance import SignificanceReport, significance_of
from rtb.reporting.sink import analyze_backtest_report

# THE SUMMARY'S OWN CLOSING RULE, imported rather than re-implemented: this is the
# exact predicate that produced `PerformanceSummary.trade_count`,
# `win_rate_percent`, `average_win` and `average_loss`, so the population sizes this
# module reports for those metrics are counts of the SAME series the averages were
# measured over. A local copy of the rule would be a second formula that could
# drift from the one the values came from.
from rtb.tester.performance import _is_closing
from rtb.tester.report import BacktestReport

__all__ = [
    "build_rich_analysis",
    "depends_on_orphan_classification",
    "depends_on_paired_attribution",
]

# Machine-readable reasons. Each names WHICH evidence was missing, so a reader
# never has to guess between "not measured", "not measurable" and "not applicable".
_UNDEFINED = "undefined_for_this_sample"
_EMPTY_SAMPLE = "no_paired_slices_attributed"
_INVALID = "derived_value_outside_its_domain"
_NONFINITE = "derived_value_is_not_finite"
_AMBIGUOUS = "ambiguous_pairing_attribution"
_UNCLASSIFIED = "unclassified_sample_population"
_POPULATION_UNAVAILABLE = "sample_population_unavailable"
_NAIVE_BROKER_CLOCK = "performance_summary_naive_broker_time"
_NO_TRADE_TIMESTAMPS = "no_trade_row_in_the_retained_sample"
_NO_BALANCE_SERIES = "no_balance_sample_in_the_retained_report"
_MEASURED_WINDOW = "dispatch_supplied_measured_window"


def _finite(value: object) -> float | int | None:
    """A JSON-safe finite number, or `None` when the value is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


class _Derivations:
    """One run's reused readings, addressed by their registry identifiers."""

    def __init__(
        self,
        *,
        report: BacktestReport,
        snapshot: BacktestSnapshot,
        analysis: BacktestAnalysis,
        significance: SignificanceReport,
    ) -> None:
        self._significance = significance
        summary = analysis.summary
        trades = analysis.trades
        extremes = analysis.extremes
        integrity = analysis.integrity
        # The closing series is the SUMMARY's own series: the same closing-deal rows
        # under the same rule, and `summarize_performance()` already refused any
        # length that disagrees with `trade_count`. It is checked here too, so a
        # future divergence degrades these two subset populations with a reason
        # instead of reporting a size taken from a different series.
        closing_profits = [item.profit for item in report.deals if _is_closing(item)]
        closing_complete = len(closing_profits) == summary.trade_count
        # The paired series, read once and reused by both the counts and the
        # averages so the two can never describe different slices.
        paired_nets = [trade.net for trade in trades]
        completed = snapshot.metric("completed_trade_count")
        self._sizes: dict[str, int | None] = {
            "closing_deal_rows": len(closing_profits) if closing_complete else None,
            "winning_closing_deal_rows": (
                sum(1 for profit in closing_profits if profit > 0.0) if closing_complete
                else None
            ),
            "losing_closing_deal_rows": (
                sum(1 for profit in closing_profits if profit < 0.0) if closing_complete
                else None
            ),
            "reported_deal_rows": report.metrics.total_deals,
            "paired_net_slices": len(paired_nets),
            "winning_paired_net_slices": sum(1 for net in paired_nets if net > 0.0),
            "losing_paired_net_slices": sum(1 for net in paired_nets if net < 0.0),
            # The completed-operation population stays CLASSIFIED and its size stays
            # derivable from the same snapshot the headline comes from, even though
            # no reused derivation is measured over it: a completion count is not a
            # series to average, and the orphan findings -- which once declared it --
            # are now measured over the paired slices above.
            "completed_operation": completed.value,
        }
        self._values: dict[str, tuple[object, str]] = {
            "net_profit": (summary.net_profit, _UNDEFINED),
            "gross_profit": (summary.gross_profit, _UNDEFINED),
            "gross_loss": (summary.gross_loss, _UNDEFINED),
            "profit_factor": (summary.profit_factor, _UNDEFINED),
            "expected_payoff": (summary.expected_payoff, _UNDEFINED),
            "return_to_max_drawdown": (summary.return_to_max_drawdown, _UNDEFINED),
            "final_balance": (summary.final_balance, _UNDEFINED),
            "max_stagnation_days": (summary.max_stagnation_days, _UNDEFINED),
            "trade_count": (summary.trade_count, _UNDEFINED),
            "deal_count": (summary.deal_count, _UNDEFINED),
            "paired_sample_count": (len(trades) if trades else None, _EMPTY_SAMPLE),
            "paired_win_count": (
                sum(1 for trade in trades if trade.net > 0.0) if trades else None,
                _EMPTY_SAMPLE,
            ),
            "cost_bearing_slice_count": (
                sum(1 for trade in trades if trade.commission or trade.swap) if trades else None,
                _EMPTY_SAMPLE,
            ),
            "win_rate_percent": (summary.win_rate_percent, _UNDEFINED),
            "average_win": (summary.average_win, _UNDEFINED),
            "average_loss": (summary.average_loss, _UNDEFINED),
            "net_win_rate_percent": (extremes.net_win_rate_percent, _EMPTY_SAMPLE),
            "average_net_win": (extremes.average_net_win, _EMPTY_SAMPLE),
            "average_net_loss": (extremes.average_net_loss, _EMPTY_SAMPLE),
            "largest_win": (extremes.largest_win, _EMPTY_SAMPLE),
            "largest_loss": (extremes.largest_loss, _EMPTY_SAMPLE),
            "average_hold_days": (extremes.average_hold_days, _EMPTY_SAMPLE),
            "median_hold_days": (extremes.median_hold_days, _EMPTY_SAMPLE),
            "max_win_streak": (extremes.max_win_streak if trades else None, _EMPTY_SAMPLE),
            "max_loss_streak": (extremes.max_loss_streak if trades else None, _EMPTY_SAMPLE),
            "payoff_ratio": (extremes.payoff_ratio, _EMPTY_SAMPLE),
            "breakeven_win_rate_percent": (extremes.breakeven_win_rate_percent, _EMPTY_SAMPLE),
            "recorded_commission_total": (
                sum(trade.commission for trade in trades) if trades else None, _EMPTY_SAMPLE,
            ),
            "recorded_swap_total": (
                sum(trade.swap for trade in trades) if trades else None, _EMPTY_SAMPLE,
            ),
            "recorded_cost_total": (
                sum(trade.commission + trade.swap for trade in trades) if trades else None,
                _EMPTY_SAMPLE,
            ),
            "significance_margin_percentage_points": (
                significance.margin_percentage_points, _EMPTY_SAMPLE,
            ),
            "significance_standard_error_percentage_points": (
                significance.standard_error_percentage_points, _EMPTY_SAMPLE,
            ),
            "significance_margin_in_standard_errors": (
                significance.margin_in_standard_errors, _EMPTY_SAMPLE,
            ),
            "significance_confidence_low_percent": (
                significance.confidence_low_percent, _EMPTY_SAMPLE,
            ),
            "significance_confidence_high_percent": (
                significance.confidence_high_percent, _EMPTY_SAMPLE,
            ),
            "ambiguous_deal_count": (integrity.ambiguous_deal_count, _UNDEFINED),
            "concurrent_same_side_closes": (integrity.concurrent_same_side_closes, _UNDEFINED),
            "orphan_count": (len(integrity.orphans), _UNDEFINED),
            "orphan_days": (integrity.orphan_days, _UNDEFINED),
            "orphan_threshold_days": (integrity.orphan_threshold_days, _UNDEFINED),
            "orphan_threshold_median_days": (
                integrity.orphan_threshold_median_days, _UNDEFINED,
            ),
            "net_attributed_to_orphans": (integrity.net_attributed_to_orphans, _UNDEFINED),
            "net_excluding_orphans": (integrity.net_excluding_orphans, _UNDEFINED),
            "real_exposure_percent": (integrity.real_exposure_percent, _UNDEFINED),
            "nominal_exposure_percent": (integrity.nominal_exposure_percent, _UNDEFINED),
            "measured_window_days": (integrity.window_days, _UNDEFINED),
        }
        self._currency = (
            snapshot.currency.value if snapshot.currency.status is Availability.AVAILABLE else None
        )
        self._cost_present = (
            any(trade.commission or trade.swap for trade in trades) if trades else None
        )
        self._pairing_ok = integrity.pairing_ok
        # THE CLASSIFIER'S OWN REFUSAL, when it has one. `None` means the orphan
        # pass really ran (a declared bound, or a robust threshold over a sample
        # the fallback accepts), and every zero it produced is a measurement.
        self._orphan_unavailable_kind = integrity.orphan_unavailable_kind

    @property
    def pairing_ok(self) -> bool:
        return self._pairing_ok

    @property
    def currency(self) -> str | None:
        """The report's currency, or `None` when the report did not evidence one."""
        return self._currency

    @property
    def cost_present(self) -> bool | None:
        return self._cost_present

    def metric(self, identifier: str) -> RichMetric:
        definition = RICH_METRIC_DEFINITIONS[identifier]
        if not self._pairing_ok and depends_on_paired_attribution(identifier):
            return RichMetric(
                definition=definition, status=Availability.INCONCLUSIVE, reason=_AMBIGUOUS,
                quality_flags=(_AMBIGUOUS,),
            )
        raw, missing_reason = self._values[identifier]
        size, basis, problem = self._sample(definition.count_basis)
        currency = self._currency if definition.unit is RichUnit.ACCOUNT_CURRENCY else None
        if problem == _UNCLASSIFIED:
            # A registry entry whose population nothing classifies is a defect, not
            # an absence: it fails closed with its reason instead of publishing a
            # value whose denominator is unknown.
            return RichMetric(
                definition=definition, status=Availability.INCONCLUSIVE,
                reason=_UNCLASSIFIED,
                quality_flags=(f"{_UNCLASSIFIED}:{definition.count_basis}",),
            )
        if self._orphan_unavailable_kind is not None and depends_on_orphan_classification(
            identifier
        ):
            # THE ORPHAN PASS NEVER CLASSIFIED. The reused `IntegrityReport` can
            # only express that as EMPTY -- no threshold, no orphan, so
            # `orphan_days` is 0.0, `net_attributed_to_orphans` is 0.0,
            # `net_excluding_orphans` is the total net and `real_exposure_percent`
            # collapses onto the nominal fraction -- and copying those numbers
            # would publish a clean-looking measurement for an analysis that was
            # skipped. The refusal travels with the classifier's OWN key, and the
            # population stays reported so the reader can still see what the metric
            # would have been measured over.
            reason = orphan_unavailable_reason(self._orphan_unavailable_kind)
            return RichMetric(
                definition=definition, status=Availability.UNAVAILABLE, reason=reason,
                currency=currency, sample_size=size, sample_basis=basis,
                quality_flags=(reason,),
            )
        population_flags: tuple[str, ...] = (
            () if problem is None else (f"{problem}:{definition.count_basis}",)
        )
        value = _finite(raw)
        if raw is not None and value is None:
            return RichMetric(
                definition=definition, status=Availability.INCONCLUSIVE,
                reason=_NONFINITE,
                quality_flags=("nonfinite_derived_value", *population_flags),
            )
        if value is None:
            return RichMetric(
                definition=definition, status=Availability.UNAVAILABLE,
                reason=self._missing_reason(identifier, missing_reason),
                currency=currency, sample_size=size, sample_basis=basis,
                quality_flags=population_flags,
            )
        try:
            return RichMetric(
                definition=definition, value=value, status=Availability.AVAILABLE,
                reason="reused_rtb_derivation", currency=currency,
                sample_size=size, sample_basis=basis, quality_flags=population_flags,
            )
        except ValueError:
            # The registry owns each metric's admissible domain, so a derived
            # value outside it is reported as an invalid derivation with its
            # reason rather than coerced into a plausible-looking number.
            return RichMetric(
                definition=definition, status=Availability.INCONCLUSIVE, reason=_INVALID,
                quality_flags=("outside_declared_domain", *population_flags),
                sample_size=size, sample_basis=basis,
            )

    def _missing_reason(self, identifier: str, default: str) -> str:
        """Why an absent value is absent, preferring the classifier's own key.

        A family member whose value the CLASSIFICATION never produced (the
        threshold a refused fallback could not resolve) is absent for that reason
        and says so, instead of the generic "undefined for this sample" that would
        leave the reader guessing between an undefined quotient and a skipped pass.
        """
        if self._orphan_unavailable_kind is not None and depends_on_orphan_classification(
            identifier
        ):
            return orphan_unavailable_reason(self._orphan_unavailable_kind)
        return default

    def _sample(self, count_basis: str) -> tuple[int | None, str, str | None]:
        """The reported sample size, its population label, and any refusal reason.

        The population set is the CONTRACT's, not a copy: a basis it does not
        classify is reported with an explicit reason rather than defaulting to
        `not_applicable` (which the sample rule reserves for "no sample applies")
        or silently bypassing quality. A classification gap is therefore visible on
        the metric itself, and `validate_rich_populations()` keeps it unreachable.
        """
        if count_basis == "not_applicable":
            return None, "not_applicable", None
        if count_basis not in SAMPLE_POPULATIONS:
            return None, "not_applicable", _UNCLASSIFIED
        size = self._sizes.get(count_basis)
        if size is None:
            # Classified population whose count this run cannot prove: the metric's
            # own value and reason stand, and the gap is named in its flags.
            return None, "not_applicable", _POPULATION_UNAVAILABLE
        return size, count_basis, None

    def nullable_flag(self, identifier: str, meaning: str, value: bool | None,
                      reason: str) -> RichFlag:
        if value is None:
            return RichFlag(identifier=identifier, meaning=meaning, value=None,
                            status=Availability.UNAVAILABLE, reason=reason)
        return RichFlag(identifier=identifier, meaning=meaning, value=value,
                        status=Availability.AVAILABLE, reason="evidenced_boolean")


def _bucket_rows(buckets: Sequence[AnalysisBucket]) -> tuple[RichPanelRow, ...]:
    return tuple(
        RichPanelRow(
            key=bucket.key, label=bucket.label, is_empty=bucket.is_empty,
            measures=(
                RichMeasure(name="net", unit=RichUnit.ACCOUNT_CURRENCY, value=bucket.net,
                            status=Availability.AVAILABLE, reason="attributed_paired_net_sum"),
                RichMeasure(name="trade_count", unit=RichUnit.COUNT, value=bucket.trade_count,
                            status=Availability.AVAILABLE, reason="paired_slices_in_bucket"),
                RichMeasure(name="win_count", unit=RichUnit.COUNT, value=bucket.win_count,
                            status=Availability.AVAILABLE,
                            reason="winning_paired_slices_in_bucket"),
            ),
        )
        for bucket in buckets
    )


def _bucket_panel(key: str, label: str, buckets: Sequence[AnalysisBucket],
                  *, pairing_ok: bool = True) -> RichPanel:
    if not pairing_ok:
        return RichPanel(key=key, label=label, kind="buckets",
                         status=Availability.INCONCLUSIVE, reason=_AMBIGUOUS)
    if not buckets:
        return RichPanel(key=key, label=label, kind="buckets",
                         status=Availability.UNAVAILABLE,
                         reason="no_bucket_domain_for_this_run")
    return RichPanel(key=key, label=label, kind="buckets", status=Availability.AVAILABLE,
                     reason="domain_buckets_including_empty_ones", rows=_bucket_rows(buckets))


def _monthly_panel(analysis: BacktestAnalysis, *, pairing_ok: bool = True) -> RichPanel:
    """Months the sample actually contains. This is the EXISTING `monthly` panel.

    The delivery adds no new monthly series, rates or normalization; this panel
    preserves what `rtb.reporting.analysis` already derives.
    """
    if not pairing_ok:
        return RichPanel(key="monthly", label="Per month present in the sample", kind="buckets",
                         status=Availability.INCONCLUSIVE, reason=_AMBIGUOUS)
    rows = tuple(
        RichPanelRow(
            key=f"{cell.year:04d}-{cell.month:02d}",
            label=f"{cell.year:04d}-{cell.month:02d}",
            measures=(
                RichMeasure(name="net", unit=RichUnit.ACCOUNT_CURRENCY, value=cell.net,
                            status=Availability.AVAILABLE, reason="attributed_paired_net_sum"),
                RichMeasure(name="trade_count", unit=RichUnit.COUNT, value=cell.trade_count,
                            status=Availability.AVAILABLE, reason="paired_slices_in_month"),
                RichMeasure(name="win_count", unit=RichUnit.COUNT, value=cell.win_count,
                            status=Availability.AVAILABLE, reason="winning_paired_slices"),
            ),
        )
        for cell in analysis.monthly
    )
    if not rows:
        return RichPanel(key="monthly", label="Per month present in the sample", kind="buckets",
                         status=Availability.UNAVAILABLE, reason=_EMPTY_SAMPLE)
    return RichPanel(key="monthly", label="Per month present in the sample", kind="buckets",
                     status=Availability.AVAILABLE, reason="months_present_in_the_sample",
                     rows=rows)


def _distribution_panel(analysis: BacktestAnalysis, *, pairing_ok: bool = True) -> RichPanel:
    if not pairing_ok:
        return RichPanel(key="net_result_distribution",
                         label="Paired net result distribution", kind="distribution",
                         status=Availability.INCONCLUSIVE, reason=_AMBIGUOUS)
    rows = tuple(
        RichPanelRow(
            key=f"bin-{index}", label=f"{bin.low:g} .. {bin.high:g}", is_empty=bin.count == 0,
            measures=(
                RichMeasure(name="low", unit=RichUnit.ACCOUNT_CURRENCY, value=bin.low,
                            status=Availability.AVAILABLE, reason="equal_width_bin_low"),
                RichMeasure(name="high", unit=RichUnit.ACCOUNT_CURRENCY, value=bin.high,
                            status=Availability.AVAILABLE, reason="equal_width_bin_high"),
                RichMeasure(name="count", unit=RichUnit.COUNT, value=bin.count,
                            status=Availability.AVAILABLE, reason="paired_slices_in_bin"),
            ),
        )
        for index, bin in enumerate(analysis.histogram)
    )
    if not rows:
        return RichPanel(key="net_result_distribution", label="Paired net result distribution",
                         kind="distribution", status=Availability.UNAVAILABLE,
                         reason=_EMPTY_SAMPLE)
    return RichPanel(key="net_result_distribution", label="Paired net result distribution",
                     kind="distribution", status=Availability.AVAILABLE,
                     reason="equal_width_bins_over_paired_net_results", rows=rows)


def _declared_cost_panel(adjustment: CostAdjustment | None) -> RichPanel:
    references = ("recorded_commission_total", "recorded_swap_total", "recorded_cost_total")
    if adjustment is None:
        return RichPanel(
            key="declared_cost_scenario", label="Theoretical slippage scenario", kind="costs",
            status=Availability.NOT_APPLICABLE,
            reason="no_cost_model_was_declared_for_this_run", references=references,
            flags=(
                RichFlag(identifier="declared_cost_model", meaning="A cost model was declared",
                         value=False, status=Availability.AVAILABLE,
                         reason="no_cost_model_was_declared_for_this_run"),
            ),
        )

    def measure(name: str, value: float | int | None, reason: str) -> RichMeasure:
        finite = _finite(value)
        if finite is None:
            return RichMeasure(name=name, unit=RichUnit.ACCOUNT_CURRENCY, value=None,
                               status=Availability.UNAVAILABLE, reason=_UNDEFINED)
        return RichMeasure(name=name, unit=RichUnit.ACCOUNT_CURRENCY, value=finite,
                           status=Availability.AVAILABLE, reason=reason)

    return RichPanel(
        key="declared_cost_scenario", label="Theoretical slippage scenario", kind="costs",
        status=Availability.AVAILABLE, reason="declared_slippage_charged_on_both_fills",
        references=references,
        rows=(
            RichPanelRow(key="reported", label="As reported", measures=(
                measure("net_profit", adjustment.reported_net_profit,
                        "paired_net_as_reported"),
            )),
            RichPanelRow(key="declared", label="Net of the declared slippage", measures=(
                measure("net_profit", adjustment.adjusted_net_profit,
                        "paired_net_after_declared_slippage"),
                measure("mean_cost_per_trade", adjustment.mean_cost_per_trade,
                        "declared_charge_per_slice"),
                measure("total_cost", adjustment.total_cost, "declared_charge_total"),
            )),
        ),
        flags=(
            RichFlag(identifier="declared_cost_model", meaning="A cost model was declared",
                     value=True, status=Availability.AVAILABLE, reason="declared_by_the_caller"),
            RichFlag(
                identifier="charges_survive_costs",
                meaning="The declared charge leaves a positive paired net result",
                value=adjustment.survives,
                status=Availability.AVAILABLE if adjustment.survives is not None
                else Availability.UNAVAILABLE,
                reason="paired_net_sign_after_declared_charge",
            ),
            RichFlag(
                identifier="unchargeable_volume_present",
                meaning="A slice volume the declared model could not charge",
                value=adjustment.has_unchargeable_volume, status=Availability.AVAILABLE,
                reason="chargeability_count_over_paired_slices",
            ),
        ),
    )


def _quality_panel(analysis: BacktestAnalysis, derivations: _Derivations) -> RichPanel:
    integrity = analysis.integrity
    flags = (
        RichFlag(identifier="pairing_ok", meaning="Every deal row was attributed",
                 value=integrity.pairing_ok,
                 status=Availability.AVAILABLE, reason="pairing_attribution_result"),
        RichFlag(
            identifier="sample_fully_analysed",
            meaning="Every quality check this reading can perform actually ran",
            value=integrity.fully_analysed if analysis.trades else None,
            status=Availability.AVAILABLE if analysis.trades else Availability.UNAVAILABLE,
            reason="diagnostic_journal_and_orphan_pass_availability",
        ),
        RichFlag(identifier="measured_window_declared",
                 meaning="The measured window came from the dispatch, not from deal endpoints",
                 value=integrity.window_is_declared,
                 status=Availability.AVAILABLE, reason="window_provenance"),
        RichFlag(identifier="sample_has_findings",
                 meaning="The quality pass found at least one reported condition",
                 value=integrity.has_findings, status=Availability.AVAILABLE,
                 reason="quality_findings_summary"),
        derivations.nullable_flag(
            "recorded_costs_present",
            "At least one paired slice recorded a commission or swap",
            derivations.cost_present, _EMPTY_SAMPLE,
        ),
    )
    return RichPanel(
        key="sample_quality", label="Sample quality and attribution", kind="quality",
        status=Availability.AVAILABLE if analysis.trades else Availability.UNAVAILABLE,
        reason="quality_flags_over_the_retained_sample", flags=flags,
        references=("ambiguous_deal_count", "concurrent_same_side_closes", "orphan_count",
                    "real_exposure_percent", "nominal_exposure_percent"),
    )


def _summary_section(
    analysis: BacktestAnalysis, *, currency: str | None
) -> tuple[tuple[SummaryValue, ...], tuple[SummaryTimestamp, ...]]:
    """The existing 19-field summary of this run, carried exactly as computed.

    Nothing is recomputed here: each value is read off the frozen
    `PerformanceSummary` the shared analyzer produced, so this section can never
    disagree with the operator table or the gates that read the same object. A
    field with no measurable value stays null with its reason, and a true zero
    stays a measured zero.
    """
    summary = analysis.summary
    values: list[SummaryValue] = []
    for field in SUMMARY_NUMERIC_FIELDS:
        unit, population = SUMMARY_FIELD_SPECS[field]
        raw = getattr(summary, field)
        value = _finite(raw)
        if raw is not None and value is None:
            values.append(SummaryValue(
                field=field, status=Availability.INCONCLUSIVE, reason=_NONFINITE,
                unit=unit, population=population,
            ))
            continue
        values.append(SummaryValue(
            field=field, value=value,
            status=Availability.AVAILABLE if value is not None else Availability.UNAVAILABLE,
            reason=(_NAIVE_BROKER_CLOCK if value is not None else _UNDEFINED),
            unit=unit, population=population,
            currency=currency if unit is RichUnit.ACCOUNT_CURRENCY else None,
        ))
    stamps: list[SummaryTimestamp] = []
    for field in SUMMARY_TIMESTAMP_FIELDS:
        raw = getattr(summary, field)
        text = raw.isoformat() if raw is not None else None
        reason = (
            _NAIVE_BROKER_CLOCK if text is not None
            else _NO_BALANCE_SERIES if field.startswith("balance_series_")
            else _NO_TRADE_TIMESTAMPS
        )
        stamps.append(SummaryTimestamp(
            field=field, value=text,
            status=Availability.AVAILABLE if text is not None else Availability.UNAVAILABLE,
            reason=reason, clock=BROKER_SERVER_NAIVE_CLOCK if text is not None else None,
        ))
    return tuple(values), tuple(stamps)


def _time_context(identity: object) -> SummaryTimeContext:
    """The clock and the DECLARED window the summary's time fields belong to.

    The window comes from the dispatch identity the caller supplied -- the same
    object the exposure fractions divide by -- and never from the observed
    timestamps: inferring it from the first/last deal would understate a window the
    strategy did not trade through, and the configured campaign span is a different
    thing again for a smoke or out-of-sample dispatch.
    """
    window_from = getattr(identity, "window_from", None)
    window_to = getattr(identity, "window_to", None)
    supplied = bool(window_from) and bool(window_to)
    return SummaryTimeContext(
        clock=BROKER_SERVER_NAIVE_CLOCK,
        clock_reason="summary_times_are_the_report_own_naive_broker_timestamps",
        window_from=str(window_from) if supplied else None,
        window_to=str(window_to) if supplied else None,
        window_status=Availability.AVAILABLE if supplied else Availability.UNAVAILABLE,
        window_reason=(_MEASURED_WINDOW if supplied
                       else "no_measured_window_was_supplied_for_this_dispatch"),
    )


def build_rich_analysis(
    report: BacktestReport,
    *,
    snapshot: BacktestSnapshot,
    identity: object,
    declared_cost_model: CostModel | None = None,
    orphan_policy: OrphanPolicy | None = None,
) -> RichAnalysis:
    """The complete reused reading of one retained run, bound to its snapshot.

    `identity` is a `rtb.reporting.models.RunIdentity` supplied by the caller
    (duck-typed so this module never re-derives one). It carries the measured
    window, which is what the exposure fractions divide by; supplying the
    campaign's declared in-sample span for a smoke or out-of-sample run would
    divide by a window that run never covered.

    `orphan_policy` is forwarded to the shared analyzer UNCHANGED, so a caller that
    holds a design's own declared maximum hold passes the classifier's existing
    declared-bound path instead of this module inventing a threshold. Absent, the
    analyzer's own default policy applies and a sample its fallback refuses is
    reported unavailable -- never as zero orphans.
    """
    analysis = analyze_backtest_report(
        report, identity, orphan_policy=orphan_policy  # type: ignore[arg-type]
    )
    significance = significance_of(analysis)
    # The DECLARED scenario is the caller's, never inferred from the recorded costs.
    adjustment = (
        adjust_for_costs(analysis.trades, declared_cost_model)
        if declared_cost_model is not None else None
    )
    derivations = _Derivations(
        report=report, snapshot=snapshot, analysis=analysis, significance=significance,
    )
    summary, timestamps = _summary_section(
        analysis, currency=derivations.currency,
    )
    metrics = tuple(derivations.metric(identifier) for identifier in RICH_METRIC_DEFINITIONS)
    panels = (
        _bucket_panel("by_year", "Per calendar year", analysis.by_year,
                      pairing_ok=derivations.pairing_ok),
        _bucket_panel("by_weekday", "Per weekday", analysis.by_weekday,
                      pairing_ok=derivations.pairing_ok),
        _bucket_panel("by_duration", "Per holding band", analysis.by_duration,
                      pairing_ok=derivations.pairing_ok),
        _bucket_panel("by_side", "Per direction", analysis.by_side,
                      pairing_ok=derivations.pairing_ok),
        _monthly_panel(analysis, pairing_ok=derivations.pairing_ok),
        _distribution_panel(analysis, pairing_ok=derivations.pairing_ok),
        RichPanel(
            key="paired_net_significance", label="Sampling error of the paired net edge",
            kind="significance",
            status=(Availability.INCONCLUSIVE if not derivations.pairing_ok
                    else Availability.AVAILABLE if significance.measurable
                    else Availability.UNAVAILABLE),
            reason=(_AMBIGUOUS if not derivations.pairing_ok
                    else "wald_interval_on_paired_net_hit_rate" if significance.measurable
                    else _EMPTY_SAMPLE),
            references=(
                "net_win_rate_percent", "payoff_ratio", "breakeven_win_rate_percent",
                "significance_margin_percentage_points",
                "significance_standard_error_percentage_points",
                "significance_margin_in_standard_errors",
                "significance_confidence_low_percent",
                "significance_confidence_high_percent",
            ),
            flags=(
                derivations.nullable_flag(
                    "normal_approximation_adequate",
                    "The normal approximation is adequate at this sample size",
                    significance.normal_approximation_adequate, _EMPTY_SAMPLE,
                ),
                derivations.nullable_flag(
                    "interval_contains_breakeven",
                    "The interval contains the breakeven hit rate",
                    significance.crosses_breakeven, _EMPTY_SAMPLE,
                ),
            ),
        ),
        _declared_cost_panel(adjustment),
        _quality_panel(analysis, derivations),
    )
    notes = (
        "Summary win rate and average win/loss use each closing deal's gross profit column; "
        "every paired net value adds both legs' commission and swap exactly once.",
        "Spread and commission are already inside the tester's own numbers and are never "
        "charged a second time; only a declared slippage scenario is charged by this module.",
        "Balance samples are realized balance, not floating equity; an equity drawdown scalar "
        "is not an equity curve.",
        "The measured window is the one the caller supplied for this dispatch and is kept "
        "separate from the report's own declared period; observed deal endpoints fill neither.",
        "Execution model, authentication and clock are evidenced facts and are never inferred "
        "from the run role.",
    )
    return RichAnalysis(
        snapshot_content_sha256=snapshot_content_sha256(snapshot),
        metrics=metrics, panels=panels, notes=notes,
        summary=summary, timestamps=timestamps, time_context=_time_context(identity),
    )
