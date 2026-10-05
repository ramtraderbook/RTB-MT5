"""Pure versioned snapshot read contract: no tester/reporting/storage imports.

Consumers validate persisted JSON here. Extraction belongs to backtest_snapshot;
this module cannot read, regenerate, authenticate or execute a missing result.

Metric-specific value domains live here too, so construction and JSON read-back
enforce ONE rule: a drawdown magnitude has no sign, history quality is a bounded
percentage, a count is a nonnegative integer, and any other evidenced figure keeps
its own sign. A caller never declares which domain applies to a metric.

The same file owns the RICH metric contract (`RichAnalysis` and the registry below),
which describes values the existing reporting derivations produced from one run.
It is a separate registry from `METRIC_DEFINITIONS` on purpose: those definitions
describe the optional NATIVE additions this extension extracts, while the rich
registry describes reused RTB derivations whose population basis (closing deal,
paired net slice, completed operation) differs per metric. `RichAnalysis` binds
itself to one snapshot's content digest, so a persisted rich payload can never be
read beside a different run's native evidence.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Nonempty = Annotated[str, Field(min_length=1)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
SCHEMA_VERSION = 1
CALCULATION_VERSION = "backtest-snapshot-v1"


class Availability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    INCONCLUSIVE = "inconclusive"
    NOT_APPLICABLE = "not_applicable"


class RunRole(StrEnum):
    INITIAL_IS = "initial_is"
    SELECTED_IS = "selected_is"
    FINAL_OOS = "final_oos"


class MetricDomain(StrEnum):
    """Admissible value domain of one metric, derived from its own definition."""

    COUNT = "count_nonnegative_integer"
    MAGNITUDE = "nonnegative_magnitude"
    PERCENT_0_100 = "bounded_percent_0_100"
    SIGNED = "signed_finite"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class EvidenceFact(_Frozen):
    """A contextual fact with its supporting locator, not a verification verdict.

    Parameters are canonical JSON text, not a mutable implicit current-parameter
    lookup. Window bounds retain their evidenced strings/precision. Missing clock
    evidence must never be converted to UTC. No field is inferred from a role.
    """

    value: Nonempty | int | Finite | bool | None = None
    status: Availability = Availability.UNAVAILABLE
    reason: Nonempty = "context_not_evidenced"
    source_ref: Nonempty | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status is Availability.AVAILABLE:
            if self.value is None or self.source_ref is None:
                raise ValueError("available context requires value and supporting source_ref")
        elif self.value is not None:
            raise ValueError("unavailable context cannot carry a plausible value")
        return self


class RunContext(_Frozen):
    """Explicit execution context supplied by the existing authority-owning caller.

    Report-declared period and observed deal endpoints are stored separately; neither
    fills an absent configured window. References to receipts are not new receipts.
    """

    model: EvidenceFact = EvidenceFact()
    timeframe: EvidenceFact = EvidenceFact()
    configured_start: EvidenceFact = EvidenceFact()
    configured_end: EvidenceFact = EvidenceFact()
    configured_clock: EvidenceFact = EvidenceFact()
    parameters_json: EvidenceFact = EvidenceFact()
    code_identity: EvidenceFact = EvidenceFact()
    profile_identity: EvidenceFact = EvidenceFact()
    dataset_identity: EvidenceFact = EvidenceFact()
    receipt_reference: EvidenceFact = EvidenceFact()
    authentication: EvidenceFact = EvidenceFact()
    risk_sizing: EvidenceFact = EvidenceFact()

    @model_validator(mode="after")
    def typed_context(self) -> Self:
        if self.model.status is Availability.AVAILABLE:
            if type(self.model.value) is not int or self.model.value not in range(5):
                raise ValueError("execution model must be an evidenced MT5 integer 0..4")
        for name in type(self).model_fields:
            fact = getattr(self, name)
            if name != "model" and fact.status is Availability.AVAILABLE:
                if not isinstance(fact.value, str):
                    raise ValueError(f"{name} context requires an evidenced string")
        if self.parameters_json.status is Availability.AVAILABLE:
            text = self.parameters_json.value
            assert isinstance(text, str)
            value = json.loads(text)
            if not isinstance(value, dict):
                raise ValueError("parameters_json must represent an object")
            # Reject NaN/Infinity, including nested input, without rewriting bytes.
            json.dumps(value, allow_nan=False)
        return self


class SnapshotIdentity(_Frozen):
    candidate_id: Nonempty
    run_identity: Nonempty
    stage: Nonempty
    role: RunRole
    attempt_identity: Nonempty | None = None
    schema_version: Literal[1] = SCHEMA_VERSION
    calculation_version: Literal["backtest-snapshot-v1"] = CALCULATION_VERSION

    @property
    def association_key(self) -> tuple[str, str, str, str | None, RunRole, int, str]:
        """Collision scope, not a replacement for a native run identity/hash."""
        return (self.candidate_id, self.run_identity, self.stage, self.attempt_identity,
                self.role, self.schema_version, self.calculation_version)


class NativeTrace(_Frozen):
    row_index: Count
    cell_index: Count
    label: Nonempty
    raw_value: str


class MetricDefinition(_Frozen):
    identifier: Nonempty
    meaning: Nonempty
    source: Literal["native_mt5", "rtb_derived"]
    unit: Literal["account_currency", "percent", "count"]
    basis: Nonempty
    algorithm: Nonempty
    economics_basis: Literal["native_account_convention", "not_applicable"]
    curve_basis: Literal["balance", "equity", "not_applicable"]
    count_basis: Nonempty
    window_basis: Literal["full_report_window"] = "full_report_window"


# Ordered native specs: identifier, exact label, component and semantic basis.
# "relative" has percent FIRST; "maximal" has money FIRST. They are different
# native events, not interchangeable names for one pair.
_NATIVE_SPECS = (
    ("native_total_trades", "Total Trades:", "count", "native_total_trades"),
    ("native_total_deals", "Total Deals:", "count", "native_total_deals"),
    ("balance_drawdown_maximal_amount", "Balance Drawdown Maximal:", "money_amount",
     "balance_maximal_money_event"),
    ("balance_drawdown_maximal_percent", "Balance Drawdown Maximal:", "money_percent",
     "balance_maximal_money_event"),
    ("balance_drawdown_relative_percent", "Balance Drawdown Relative:", "relative_percent",
     "balance_maximal_relative_event"),
    ("balance_drawdown_relative_amount", "Balance Drawdown Relative:", "relative_amount",
     "balance_maximal_relative_event"),
    ("equity_drawdown_absolute_amount", "Equity Drawdown Absolute:", "amount",
     "equity_below_initial_deposit"),
    ("equity_drawdown_maximal_amount", "Equity Drawdown Maximal:", "money_amount",
     "equity_maximal_money_event"),
    ("equity_drawdown_maximal_percent", "Equity Drawdown Maximal:", "money_percent",
     "equity_maximal_money_event"),
    ("equity_drawdown_relative_percent", "Equity Drawdown Relative:", "relative_percent",
     "equity_maximal_relative_event"),
    ("equity_drawdown_relative_amount", "Equity Drawdown Relative:", "relative_amount",
     "equity_maximal_relative_event"),
    ("history_quality_percent", "History Quality:", "percent", "native_history_quality"),
    ("bars", "Bars:", "count", "native_report_bars"),
    ("ticks", "Ticks:", "count", "native_report_ticks"),
    ("initial_deposit", "Initial Deposit:", "amount", "native_initial_account_deposit"),
)


def _definitions() -> dict[str, MetricDefinition]:
    result = {}
    for identifier, label, component, basis in _NATIVE_SPECS:
        unit = ("count" if component == "count" else "percent"
                if component.endswith("percent") else "account_currency")
        result[identifier] = MetricDefinition(
            identifier=identifier, meaning=f"{label.rstrip(':')} ({component})",
            source="native_mt5", unit=unit, basis=basis, algorithm="native-label-v1",
            economics_basis="native_account_convention" if unit == "account_currency"
            or "drawdown" in identifier else "not_applicable",
            curve_basis="balance" if identifier.startswith("balance_drawdown") else "equity"
            if identifier.startswith("equity_drawdown") else "not_applicable",
            count_basis=basis if unit == "count" else "not_applicable",
        )
    for identifier, meaning, basis in (
        ("completed_trade_count", "Provable fully closed opening lifecycles",
         "completed_round_trip"),
        ("incomplete_trade_count", "Provable openings still exposed at observation end",
         "incomplete_opening_lifecycle"),
        ("paired_slice_count", "Attributed closing slices; not completed operations",
         "paired_slice"),
    ):
        result[identifier] = MetricDefinition(
            identifier=identifier, meaning=meaning, source="rtb_derived", unit="count",
            basis=basis, algorithm="pairer-volume-lifecycle-v1",
            economics_basis="not_applicable", curve_basis="not_applicable", count_basis=basis,
        )
    return result


METRIC_DEFINITIONS = MappingProxyType(_definitions())

# Which domain a value belongs to is DERIVED from the definition, never asserted by
# a caller and never guessed from the observed magnitude. Native drawdown
# PERCENTAGES are deliberately not capped at 100 -- an account can lose more than
# its initial deposit, and the extraction side already refuses a negative component
# of the same pair -- while history quality is a bounded percentage because that is
# what the native label means. A negative drawdown magnitude is impossible; every
# other evidenced figure keeps whatever sign its native account convention carries.
_MAGNITUDE_BASES = frozenset({
    "balance_maximal_money_event",
    "balance_maximal_relative_event",
    "equity_below_initial_deposit",
    "equity_maximal_money_event",
    "equity_maximal_relative_event",
})
_BOUNDED_PERCENT_BASES = frozenset({"native_history_quality"})


def metric_value_domain(definition: MetricDefinition) -> MetricDomain:
    """Classify `definition`'s admissible domain from the definition alone."""
    if definition.unit == "count":
        return MetricDomain.COUNT
    if definition.basis in _MAGNITUDE_BASES:
        return MetricDomain.MAGNITUDE
    if definition.basis in _BOUNDED_PERCENT_BASES:
        return MetricDomain.PERCENT_0_100
    return MetricDomain.SIGNED


def require_metric_value(definition: MetricDefinition, value: int | float) -> None:
    """Fail closed on a measured value outside `definition`'s own domain.

    Extraction calls this before a parsed value becomes AVAILABLE, and
    `MetricValue` itself calls it, so a written value and a re-read persisted value
    are judged by one rule. A missing value stays null with its reason; a true
    measured zero is a value and therefore stays AVAILABLE.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{definition.identifier} requires an evidenced number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{definition.identifier} requires a finite number")
    domain = metric_value_domain(definition)
    if domain is MetricDomain.COUNT:
        if type(value) is not int or value < 0:
            raise ValueError("count metric requires a nonnegative integer")
    elif domain is MetricDomain.MAGNITUDE:
        if value < 0:
            raise ValueError("drawdown magnitude cannot be negative")
    elif domain is MetricDomain.PERCENT_0_100 and not 0 <= value <= 100:
        raise ValueError("bounded percentage must lie within 0..100 inclusive")


class RichUnit(StrEnum):
    """Display unit of one reused derivation, spelled out per metric."""

    ACCOUNT_CURRENCY = "account_currency"
    PERCENT = "percent"
    COUNT = "count"
    RATIO = "ratio"
    DAYS = "days"


class RichMetricDefinition(_Frozen):
    """One reused derivation, with the basis a reader needs to compare it.

    `basis` is the POPULATION/ECONOMICS reading, not decoration: a win rate over
    closing deals (gross profit column) and a win rate over paired net slices are
    different numbers from the same run, so a payload that carried only a value and
    a unit would invite the exact comparison this field exists to prevent. `source`
    says whether the value is a native MT5 number or an RTB derivation, and never
    the reverse of what the evidence supports.
    """

    identifier: Nonempty
    meaning: Nonempty
    source: Literal["native_mt5", "rtb_derived"]
    unit: RichUnit
    basis: Nonempty
    formula_version: Nonempty
    curve_basis: Literal["balance", "equity", "not_applicable"]
    count_basis: Nonempty
    window_basis: Literal["full_report_window"] = "full_report_window"


# Which domain a rich value belongs to is derived from its own definition, exactly as
# the native registry does above: `basis` says what the number IS, and the domain
# follows from that. Counts stay nonnegative integers, a duration/day count and a
# magnitude cannot be negative, a bounded percentage stays inside 0..100, and
# everything else keeps whatever sign its own economics carry -- a breakeven hit
# rate above 100% (payoff ratio below zero) and a Wald interval bound outside 0..100
# are both real measurements, not invalid ones.
_RICH_MAGNITUDE_BASES = frozenset({
    "nonnegative_amount", "nonnegative_ratio", "nonnegative_days", "nonnegative_percent",
})
_RICH_BOUNDED_PERCENT_BASES = frozenset({"bounded_percentage"})


def rich_metric_domain(definition: RichMetricDefinition) -> MetricDomain:
    """Classify `definition`'s admissible domain from the definition alone."""
    if definition.unit is RichUnit.COUNT:
        return MetricDomain.COUNT
    if definition.basis in _RICH_MAGNITUDE_BASES:
        return MetricDomain.MAGNITUDE
    if definition.basis in _RICH_BOUNDED_PERCENT_BASES:
        return MetricDomain.PERCENT_0_100
    return MetricDomain.SIGNED


def require_rich_metric_value(definition: RichMetricDefinition, value: int | float) -> None:
    """Fail closed on a derived value outside `definition`'s own domain.

    Construction and JSON read-back both call this, so a written value and a
    re-read persisted value are judged by one rule.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{definition.identifier} requires an evidenced number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{definition.identifier} requires a finite number")
    domain = rich_metric_domain(definition)
    if domain is MetricDomain.COUNT:
        if type(value) is not int or value < 0:
            raise ValueError("count metric requires a nonnegative integer")
    elif domain is MetricDomain.MAGNITUDE and value < 0:
        raise ValueError("magnitude metric cannot be negative")
    elif domain is MetricDomain.PERCENT_0_100 and not 0 <= value <= 100:
        raise ValueError("bounded percentage must lie within 0..100 inclusive")


# Owned, versioned registry of the reused derivations. `count_basis` is the
# population each metric is measured over and is deliberately distinct per metric:
# the closing-deal column MT5 publishes, the paired net slice this codebase
# attributes, and a completed operation are three different denominators, and the
# plan forbids silently rebasing one onto another.
_RICH_SPECS = (
    ("net_profit", "Net profit over the full report window", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "performance-summary-v1",
     "balance", "closing_deal_rows"),
    ("gross_profit", "Gross profit of closing deals", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "performance-summary-v1",
     "balance", "closing_deal_rows"),
    ("gross_loss", "Gross loss of closing deals (native sign preserved)", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "performance-summary-v1",
     "balance", "closing_deal_rows"),
    ("profit_factor", "Gross profit over gross loss magnitude", "rtb_derived",
     RichUnit.RATIO, "nonnegative_ratio", "performance-summary-v1",
     "balance", "closing_deal_rows"),
    ("expected_payoff", "Average result per closing deal", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "performance-summary-v1",
     "balance", "closing_deal_rows"),
    ("return_to_max_drawdown", "Net profit over the balance drawdown magnitude",
     "rtb_derived", RichUnit.RATIO, "signed_ratio", "performance-summary-v1",
     "balance", "not_applicable"),
    ("final_balance", "Last realized balance level of the report", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "performance-summary-v1",
     "balance", "not_applicable"),
    ("max_stagnation_days", "Longest span without a new realized balance high",
     "rtb_derived", RichUnit.DAYS, "nonnegative_days", "performance-summary-v1",
     "balance", "not_applicable"),
    ("trade_count", "Closing deals the summary counts as trades", "rtb_derived",
     RichUnit.COUNT, "nonnegative_count", "performance-summary-v1",
     "balance", "closing_deal_rows"),
    ("deal_count", "Deal rows reported for the run", "rtb_derived",
     RichUnit.COUNT, "nonnegative_count", "performance-summary-v1",
     "balance", "reported_deal_rows"),
    ("paired_sample_count", "Paired net slices the pairing attributed", "rtb_derived",
     RichUnit.COUNT, "nonnegative_count", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("paired_win_count", "Paired net slices that finished strictly positive",
     "rtb_derived", RichUnit.COUNT, "nonnegative_count", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("cost_bearing_slice_count", "Paired slices whose legs recorded a commission or swap",
     "rtb_derived", RichUnit.COUNT, "nonnegative_count", "reporting-paired-costs-v1",
     "balance", "paired_net_slices"),
    ("win_rate_percent", "Share of closing deals with a positive gross profit",
     "rtb_derived", RichUnit.PERCENT, "bounded_percentage", "performance-summary-v1",
     "balance", "closing_deal_rows"),
    ("average_win", "Mean gross profit of winning closing deals", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "performance-summary-v1",
     "balance", "winning_closing_deal_rows"),
    ("average_loss", "Mean gross loss of losing closing deals", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "performance-summary-v1",
     "balance", "losing_closing_deal_rows"),
    ("net_win_rate_percent", "Share of paired net slices that finished positive",
     "rtb_derived", RichUnit.PERCENT, "bounded_percentage", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("average_net_win", "Mean net result of winning paired slices", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "reporting-analysis-v1",
     "balance", "winning_paired_net_slices"),
    ("average_net_loss", "Mean net result of losing paired slices", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "reporting-analysis-v1",
     "balance", "losing_paired_net_slices"),
    ("largest_win", "Best single paired net slice", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("largest_loss", "Worst single paired net slice", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("average_hold_days", "Mean paired slice duration in days", "rtb_derived",
     RichUnit.DAYS, "nonnegative_days", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("median_hold_days", "Median paired slice duration in days", "rtb_derived",
     RichUnit.DAYS, "nonnegative_days", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("max_win_streak", "Longest run of consecutive winning paired slices", "rtb_derived",
     RichUnit.COUNT, "nonnegative_count", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("max_loss_streak", "Longest run of consecutive losing paired slices", "rtb_derived",
     RichUnit.COUNT, "nonnegative_count", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("payoff_ratio", "Mean winning net slice over the losing magnitude", "rtb_derived",
     RichUnit.RATIO, "nonnegative_ratio", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("breakeven_win_rate_percent", "Hit rate the measured payoff ratio requires",
     "rtb_derived", RichUnit.PERCENT, "nonnegative_percent", "reporting-analysis-v1",
     "balance", "paired_net_slices"),
    ("recorded_commission_total", "Commission recorded on both legs of every slice",
     "rtb_derived", RichUnit.ACCOUNT_CURRENCY, "signed_economics",
     "reporting-paired-costs-v1", "balance", "paired_net_slices"),
    ("recorded_swap_total", "Swap recorded on both legs of every slice", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "reporting-paired-costs-v1",
     "balance", "paired_net_slices"),
    ("recorded_cost_total", "Commission plus swap recorded exactly once per slice",
     "rtb_derived", RichUnit.ACCOUNT_CURRENCY, "signed_economics",
     "reporting-paired-costs-v1", "balance", "paired_net_slices"),
    ("significance_margin_percentage_points",
     "Observed net hit rate minus the breakeven rate", "rtb_derived", RichUnit.PERCENT,
     "signed_percentage_points", "reporting-significance-v1", "balance",
     "paired_net_slices"),
    ("significance_standard_error_percentage_points",
     "Standard error of the paired net hit rate", "rtb_derived", RichUnit.PERCENT,
     "nonnegative_percent", "reporting-significance-v1", "balance",
     "paired_net_slices"),
    ("significance_margin_in_standard_errors",
     "Margin expressed in standard errors of the hit rate", "rtb_derived",
     RichUnit.RATIO, "signed_ratio", "reporting-significance-v1", "balance",
     "paired_net_slices"),
    ("significance_confidence_low_percent", "Lower 95% Wald interval bound of the hit rate",
     "rtb_derived", RichUnit.PERCENT, "nonnegative_percent", "reporting-significance-v1",
     "balance", "paired_net_slices"),
    ("significance_confidence_high_percent", "Upper 95% Wald interval bound of the hit rate",
     "rtb_derived", RichUnit.PERCENT, "nonnegative_percent", "reporting-significance-v1",
     "balance", "paired_net_slices"),
    ("ambiguous_deal_count", "Deals the pairing refused to attribute", "rtb_derived",
     RichUnit.COUNT, "nonnegative_count", "reporting-integrity-v1", "balance",
     "reported_deal_rows"),
    ("concurrent_same_side_closes",
     "Closes that happened with more than one leg open on their own side",
     "rtb_derived", RichUnit.COUNT, "nonnegative_count", "reporting-integrity-v1",
     "balance", "paired_net_slices"),
    ("orphan_count", "Paired closing slices the orphan pass marked in the run",
     "rtb_derived", RichUnit.COUNT, "nonnegative_count", "reporting-integrity-v1",
     "balance", "paired_net_slices"),
    ("orphan_days", "Marked paired slices' hold times, summed per slice (not a "
     "calendar union)", "rtb_derived", RichUnit.DAYS, "nonnegative_days",
     "reporting-integrity-v1", "balance", "paired_net_slices"),
    ("orphan_threshold_days", "Orphan threshold the run was judged against",
     "rtb_derived", RichUnit.DAYS, "nonnegative_days", "reporting-integrity-v1",
     "balance", "not_applicable"),
    ("orphan_threshold_median_days", "Median hold the orphan threshold was derived from",
     "rtb_derived", RichUnit.DAYS, "nonnegative_days", "reporting-integrity-v1",
     "balance", "not_applicable"),
    ("net_attributed_to_orphans",
     "Net result the marked paired closing slices explain", "rtb_derived",
     RichUnit.ACCOUNT_CURRENCY, "signed_economics", "reporting-integrity-v1",
     "balance", "paired_net_slices"),
    ("net_excluding_orphans", "Net result of the slices outside the orphan spans",
     "rtb_derived", RichUnit.ACCOUNT_CURRENCY, "signed_economics",
     "reporting-integrity-v1", "balance", "paired_net_slices"),
    ("real_exposure_percent",
     "Trader time in market over the measured window, excluding the marked slices",
     "rtb_derived", RichUnit.PERCENT, "nonnegative_percent", "reporting-integrity-v1",
     "balance", "paired_net_slices"),
    ("nominal_exposure_percent",
     "Position-time in market over the measured window, over 100% when positions overlap",
     "rtb_derived", RichUnit.PERCENT, "nonnegative_percent", "reporting-integrity-v1",
     "balance", "paired_net_slices"),
    ("measured_window_days", "Length of the window the exposure fractions divide by",
     "rtb_derived", RichUnit.DAYS, "nonnegative_days", "reporting-integrity-v1",
     "balance", "not_applicable"),
)


def _rich_definitions() -> dict[str, RichMetricDefinition]:
    return {
        identifier: RichMetricDefinition(
            identifier=identifier, meaning=meaning, source=source, unit=unit, basis=basis,
            formula_version=formula_version, curve_basis=curve_basis, count_basis=count_basis,
        )
        for identifier, meaning, source, unit, basis, formula_version, curve_basis, count_basis
        in _RICH_SPECS
    }


RICH_METRIC_DEFINITIONS = MappingProxyType(_rich_definitions())

# The populations a rich metric's sample may be drawn from. Declared ONCE and
# checked against the registry by `validate_rich_populations()`, so a definition
# cannot declare a population nothing computes and quietly report it as
# `not_applicable`. `not_applicable` is itself a member because the sample rule is
# `sample_size is None <=> sample_basis == "not_applicable"`.
SAMPLE_POPULATIONS: frozenset[str] = frozenset({
    "not_applicable",
    "closing_deal_rows",
    "winning_closing_deal_rows",
    "losing_closing_deal_rows",
    "reported_deal_rows",
    "paired_net_slices",
    "winning_paired_net_slices",
    "losing_paired_net_slices",
    "completed_operation",
})

# The populations produced by the PAIRER's attribution. A metric measured over any
# of them is only as trustworthy as that attribution, so ONE refused deal degrades
# every one of them together -- including the winning and losing subsets, whose own
# populations are separate members precisely so a classifier can see them. The
# closing-deal and reported-row populations are deliberately ABSENT: they are read
# from the report's own deal rows, so pairing uncertainty does not touch them.
PAIRED_ATTRIBUTION_POPULATIONS: frozenset[str] = frozenset({
    "paired_net_slices",
    "winning_paired_net_slices",
    "losing_paired_net_slices",
    "completed_operation",
})

# The one pair derived from the paired sample whose OWN declared population is
# legitimately `not_applicable`: the orphan threshold is a policy figure read off
# that sample. Named here once, rather than per metric, so the classification below
# stays derived from the registry instead of hand-listed.
PAIRED_ATTRIBUTION_UNPOPULATED_IDENTIFIERS: frozenset[str] = frozenset({
    "orphan_threshold_days", "orphan_threshold_median_days",
})


def rich_metric_population(definition: RichMetricDefinition) -> str:
    """`definition`'s declared sample population, or an explicit refusal.

    Raises for a basis `SAMPLE_POPULATIONS` does not classify. A new registry entry
    whose population nothing computes must fail loudly here rather than report
    `not_applicable`, which claims the question does not apply to it.
    """
    if definition.count_basis not in SAMPLE_POPULATIONS:
        raise ValueError(
            f"{definition.identifier} declares an unclassified sample population: "
            f"{definition.count_basis!r}"
        )
    return definition.count_basis


def depends_on_paired_attribution(identifier: str) -> bool:
    """Whether `identifier`'s value is a function of the pairer's attribution.

    Derived from the registry -- the metric's own declared population -- plus the
    one documented exception above, never from a hand-kept metric list. A list is
    exactly how the winning/losing paired subsets escaped this classification while
    their averages stayed AVAILABLE over an attribution the pairer had refused.
    """
    definition = RICH_METRIC_DEFINITIONS[identifier]
    return (rich_metric_population(definition) in PAIRED_ATTRIBUTION_POPULATIONS
            or identifier in PAIRED_ATTRIBUTION_UNPOPULATED_IDENTIFIERS)


def validate_rich_populations() -> None:
    """Fail unless every registered metric declares a classified population."""
    for definition in RICH_METRIC_DEFINITIONS.values():
        try:
            rich_metric_population(definition)
        except ValueError as error:
            raise ValueError(f"incomplete rich population registry: {error}") from error


# --------------------------------------------------------------------------- #
# The orphan pass's refusal is a SECOND, independent degradation
# --------------------------------------------------------------------------- #
#
# `rtb.reporting.integrity` resolves its orphan hold threshold in exactly two ways
# -- a caller-DECLARED bound, or a robust multiple of the sample's own median hold
# -- and it REFUSES to classify a sample the robust fallback cannot support (fewer
# trades than its minimum, or a degenerate zero median). The refusal is carried by
# `IntegrityReport.orphan_unavailable_kind`, and the dataclass's numbers can only
# reflect it as EMPTY: no threshold resolved means no orphan marked, which means
# `orphan_days == 0.0`, `net_attributed_to_orphans == 0.0`, `net_excluding_orphans
# == total net` and the exposure pair collapses onto the nominal fraction. Copied
# into a report, those read exactly like a clean run that WAS classified — the
# same failure shape `orphan_unavailable_kind` exists to prevent, one layer up.
#
# The classification dependency is therefore DECLARED per metric and the
# dependent set is DERIVED from the registry, never hand-listed: every derivation
# belonging to the integrity family is treated as dependent unless it is named
# below as one whose VALUE is readable without the classification. A newly
# registered integrity derivation therefore fails CLOSED (it is reported
# unavailable while the pass is unclassified) instead of publishing a number
# nothing classified.
_INTEGRITY_FORMULA_VERSION = "reporting-integrity-v1"
ORPHAN_CLASSIFICATION_UNAVAILABLE_REASON = "orphan_classification_unavailable"

ORPHAN_CLASSIFICATION_INDEPENDENT_IDENTIFIERS: frozenset[str] = frozenset({
    # Read from the report's own deal rows, so the orphan pass never touches it.
    "ambiguous_deal_count",
    # Counted from the paired rows by `rtb.reporting.trades`, independently of any
    # orphan classification.
    "concurrent_same_side_closes",
    # Position-time in market over the measured window: the SUM OF EVERY slice's
    # hold, orphans included, so it is the same measurement whether or not a
    # threshold was resolved. It is the pair `real_exposure_percent` is contrasted
    # with, and that one is dependent because it is defined by EXCLUDING the orphan
    # spans.
    "nominal_exposure_percent",
    # The exposure denominator itself.
    "measured_window_days",
})

# The population the orphan FINDINGS are actually measured over: the CLASSIFICATION
# SAMPLE, i.e. every paired row the pass reasoned about -- one per closing slice, so
# one entry with two partial exits is TWO rows there while `completed_trade_count`
# counts ONE operation. A finding count (`orphan_count`) is therefore a classified
# SUBSET of this population, never a restatement of it, and a slice may be eligible
# without being marked. Declaring a finding over `completed_operation` would attach
# a denominator that is not the series it was computed from -- and, whenever the
# lifecycle count itself is unavailable, none at all.
# `orphan_threshold_days`/`orphan_threshold_median_days` stay `not_applicable`
# because a resolved POLICY figure is not a sample.
ORPHAN_CLASSIFICATION_POPULATION = "paired_net_slices"

# The integrity-family findings that policy figure exists to serve. Which members
# are findings rather than thresholds is a semantic fact the registry does not
# type, so the three are named here and CHECKED by `validate_orphan_classification()`
# rather than left to prose: a rename or a re-populated entry fails closed.
ORPHAN_CLASSIFICATION_FINDINGS: frozenset[str] = frozenset({
    "orphan_count", "orphan_days", "net_attributed_to_orphans",
})


def orphan_unavailable_reason(kind: str) -> str:
    """The reason string for a metric the unclassified orphan pass cannot measure.

    `kind` is the classifier's OWN key (`too_few_trades`, `degenerate_median`), so
    the precise cause travels with every dependent metric instead of being
    flattened into one sentinel.
    """
    return f"{ORPHAN_CLASSIFICATION_UNAVAILABLE_REASON}:{kind}"


def orphan_classification_family() -> frozenset[str]:
    """Every registry entry produced by the orphan-bearing integrity module."""
    return frozenset(
        identifier for identifier, definition in RICH_METRIC_DEFINITIONS.items()
        if definition.formula_version == _INTEGRITY_FORMULA_VERSION
    )


def depends_on_orphan_classification(identifier: str) -> bool:
    """Whether `identifier`'s value requires the orphan pass to have classified.

    Derived from the registry exactly as `depends_on_paired_attribution` is: the
    metric's own `formula_version` places it in the integrity family, and the
    declared independent set above removes the entries whose value stands on its
    own. The default for an unclassified family member is DEPENDENT, so the
    failure direction is a visible unavailability rather than a plausible zero.
    """
    definition = RICH_METRIC_DEFINITIONS[identifier]
    if definition.formula_version != _INTEGRITY_FORMULA_VERSION:
        return False
    return identifier not in ORPHAN_CLASSIFICATION_INDEPENDENT_IDENTIFIERS


def validate_orphan_classification() -> None:
    """Fail unless the orphan-classification declaration is coherent.

    Four claims, all checked against the frozen registry rather than against a
    second hand-kept list: every DECLARED independent identifier is really an
    integrity derivation (a typo would otherwise silently make nothing
    independent while looking like a classification); every DECLARED finding is
    one too; the findings are declared over the population the classifier
    actually measures, which is an attribution-dependent one (so a refused
    pairing still degrades them); and at least one dependent metric remains (a
    declaration that emptied the family would disable the propagation while still
    passing review).
    """
    family = orphan_classification_family()
    if not family:
        raise ValueError("no integrity-family derivation is registered")
    stray = ORPHAN_CLASSIFICATION_INDEPENDENT_IDENTIFIERS - family
    if stray:
        raise ValueError(
            "declared orphan-independent identifiers are not integrity "
            f"derivations: {sorted(stray)}"
        )
    missing = ORPHAN_CLASSIFICATION_FINDINGS - family
    if missing:
        raise ValueError(
            "declared orphan findings are not integrity derivations: "
            f"{sorted(missing)}"
        )
    mispopulated = sorted(
        identifier for identifier in ORPHAN_CLASSIFICATION_FINDINGS
        if RICH_METRIC_DEFINITIONS[identifier].count_basis
        != ORPHAN_CLASSIFICATION_POPULATION
    )
    if mispopulated:
        raise ValueError(
            "orphan findings are not declared over the population the classifier "
            f"measures ({ORPHAN_CLASSIFICATION_POPULATION}): {mispopulated}"
        )
    if ORPHAN_CLASSIFICATION_POPULATION not in PAIRED_ATTRIBUTION_POPULATIONS:
        raise ValueError(
            "the orphan findings' population is not an attribution-dependent "
            "population, so a refused pairing would leave them looking measured"
        )
    if not family - ORPHAN_CLASSIFICATION_INDEPENDENT_IDENTIFIERS:
        raise ValueError("every integrity derivation is declared orphan-independent")


RICH_CALCULATION_VERSION = "backtest-rich-v1"


class RichFlag(_Frozen):
    """An evidenced boolean about one run, never a substitute for a number."""

    identifier: Nonempty
    meaning: Nonempty
    value: bool | None = None
    status: Availability
    reason: Nonempty

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status is Availability.AVAILABLE:
            if self.value is None:
                raise ValueError("available flag requires an evidenced value")
        elif self.value is not None:
            raise ValueError("unavailable flag cannot carry a plausible value")
        return self


class RichMeasure(_Frozen):
    """One named number inside a structured panel row."""

    name: Nonempty
    unit: RichUnit
    value: int | Finite | None = None
    status: Availability
    reason: Nonempty

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status is Availability.AVAILABLE:
            if self.value is None:
                raise ValueError("available measure requires a measured value, including zero")
        elif self.value is not None:
            raise ValueError("unavailable measure value must be null")
        return self


class RichPanelRow(_Frozen):
    key: Nonempty
    label: Nonempty
    is_empty: bool = False
    measures: tuple[RichMeasure, ...] = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        names = [measure.name for measure in self.measures]
        if len(names) != len(set(names)):
            raise ValueError("panel row measures must be unique")
        return self


class RichPanel(_Frozen):
    """A structured block (breakdown, distribution, interval, quality) of one run."""

    key: Nonempty
    label: Nonempty
    kind: Literal["buckets", "distribution", "significance", "costs", "quality"]
    status: Availability
    reason: Nonempty
    rows: tuple[RichPanelRow, ...] = ()
    flags: tuple[RichFlag, ...] = ()
    references: tuple[Nonempty, ...] = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        keys = [row.key for row in self.rows]
        if len(keys) != len(set(keys)):
            raise ValueError("panel row keys must be unique")
        flag_ids = [flag.identifier for flag in self.flags]
        if len(flag_ids) != len(set(flag_ids)):
            raise ValueError("panel flag identifiers must be unique")
        if self.status is Availability.AVAILABLE and not (self.rows or self.flags):
            raise ValueError("an available panel must carry a row or a flag")
        unknown = [name for name in self.references if name not in RICH_METRIC_DEFINITIONS]
        if unknown:
            raise ValueError(f"panel references unknown metrics: {sorted(unknown)}")
        return self


class RichMetric(_Frozen):
    """One registry metric's measured value, availability and denominators."""

    definition: RichMetricDefinition
    value: int | Finite | None = None
    status: Availability
    reason: Nonempty
    currency: Nonempty | None = None
    sample_size: Count | None = None
    sample_basis: Nonempty = "not_applicable"
    quality_flags: tuple[Nonempty, ...] = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.definition != RICH_METRIC_DEFINITIONS.get(self.definition.identifier):
            raise ValueError("unknown or changed rich metric definition")
        if self.status is Availability.AVAILABLE:
            if self.value is None:
                raise ValueError("available rich metric requires a measured value, including zero")
            require_rich_metric_value(self.definition, self.value)
        elif self.value is not None:
            raise ValueError("unavailable rich metric value must be null")
        if self.currency is not None and self.definition.unit is not RichUnit.ACCOUNT_CURRENCY:
            raise ValueError("currency only applies to monetary metrics")
        if (self.sample_size is None) != (self.sample_basis == "not_applicable"):
            raise ValueError("sample_size needs its own explicit population basis")
        return self


# The persisted 19-field `PerformanceSummary` the whole program already computes
# (`rtb.analytics.performance.PerformanceSummary`), split by what each field IS:
# a number with a unit, or a timestamp with a clock. The two tuples below are the
# CONTRACT's declaration of that fieldset; the build-side test compares them
# against `dataclasses.fields(PerformanceSummary)` so a field added upstream
# cannot vanish from the payload, while this module stays a pure leaf and never
# imports the analytics/tester/reporting graph to find out.
#
# The four time fields are kept apart on purpose: `balance_series_starts_at` is
# the OPENING DEPOSIT's stamp -- the running-peak seed of the realization -- while
# `first_trade_at` is the first real TRADE row. They differ by however long the
# strategy waited to enter, and reporting one as the other is the defect the
# summary's own docstring records.
SUMMARY_NUMERIC_FIELDS: tuple[str, ...] = (
    "net_profit", "gross_profit", "gross_loss", "profit_factor",
    "return_to_max_drawdown", "trade_count", "deal_count", "max_drawdown",
    "max_drawdown_percent", "max_stagnation_days", "expected_payoff",
    "win_rate_percent", "average_win", "average_loss", "final_balance",
)
SUMMARY_TIMESTAMP_FIELDS: tuple[str, ...] = (
    "first_trade_at", "last_trade_at", "balance_series_starts_at",
    "balance_series_ends_at",
)
# The one clock every summary value in this extension was measured on: the tester
# report's own naive broker-server timestamps, whose UTC offset is UNKNOWN. Naming
# it here rather than defaulting to UTC is what keeps a naive value from being
# silently re-labelled as an instant.
BROKER_SERVER_NAIVE_CLOCK = "broker_server_naive_unknown_offset"

# Each numeric field's display unit and the population it was measured over,
# declared ONCE beside the fieldset. The populations reuse the registry's own
# vocabulary (`SAMPLE_POPULATIONS`) instead of inventing a second one, so the
# closing-deal columns, their win/loss subsets and the report's deal rows keep the
# same names they have in the rich registry -- `average_win` is measured over
# `winning_closing_deal_rows` in both, and nothing here can silently rebase a
# percentage onto a different denominator.
SUMMARY_FIELD_SPECS = MappingProxyType({
    "net_profit": (RichUnit.ACCOUNT_CURRENCY, "closing_deal_rows"),
    "gross_profit": (RichUnit.ACCOUNT_CURRENCY, "closing_deal_rows"),
    "gross_loss": (RichUnit.ACCOUNT_CURRENCY, "closing_deal_rows"),
    "profit_factor": (RichUnit.RATIO, "closing_deal_rows"),
    "return_to_max_drawdown": (RichUnit.RATIO, "not_applicable"),
    "trade_count": (RichUnit.COUNT, "closing_deal_rows"),
    "deal_count": (RichUnit.COUNT, "reported_deal_rows"),
    "max_drawdown": (RichUnit.ACCOUNT_CURRENCY, "not_applicable"),
    "max_drawdown_percent": (RichUnit.PERCENT, "not_applicable"),
    "max_stagnation_days": (RichUnit.DAYS, "not_applicable"),
    "expected_payoff": (RichUnit.ACCOUNT_CURRENCY, "closing_deal_rows"),
    "win_rate_percent": (RichUnit.PERCENT, "closing_deal_rows"),
    "average_win": (RichUnit.ACCOUNT_CURRENCY, "winning_closing_deal_rows"),
    "average_loss": (RichUnit.ACCOUNT_CURRENCY, "losing_closing_deal_rows"),
    "final_balance": (RichUnit.ACCOUNT_CURRENCY, "not_applicable"),
})


def validate_summary_fields() -> None:
    """Fail unless the declared fieldset and its specs describe each other."""
    if set(SUMMARY_FIELD_SPECS) != set(SUMMARY_NUMERIC_FIELDS):
        raise ValueError(
            "the summary fieldset and its unit/population specs disagree: "
            f"{sorted(set(SUMMARY_NUMERIC_FIELDS) ^ set(SUMMARY_FIELD_SPECS))}"
        )
    for field, (unit, population) in SUMMARY_FIELD_SPECS.items():
        if unit not in RichUnit:
            raise ValueError(f"{field} declares an unknown unit: {unit!r}")
        if population not in SAMPLE_POPULATIONS:
            raise ValueError(f"{field} declares an unclassified population: {population!r}")


class SummaryValue(_Frozen):
    """One numeric field of the existing 19-field summary, as computed value."""

    field: Nonempty
    value: int | Finite | None = None
    status: Availability
    reason: Nonempty
    unit: RichUnit
    basis: Nonempty = "performance-summary-v1"
    population: Nonempty = "not_applicable"
    currency: Nonempty | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status is Availability.AVAILABLE:
            if self.value is None:
                raise ValueError(
                    "an available summary field carries a measured value, including zero"
                )
        elif self.value is not None:
            raise ValueError("an unavailable summary field must carry a null value")
        if self.population not in SAMPLE_POPULATIONS:
            raise ValueError(
                f"{self.field} declares an unclassified sample population: {self.population!r}"
            )
        if self.currency is not None and self.unit is not RichUnit.ACCOUNT_CURRENCY:
            raise ValueError("currency only applies to monetary summary fields")
        return self


class SummaryTimestamp(_Frozen):
    """One of the summary's four datetime fields, with the clock it was read on.

    `value` is the summary's own text VERBATIM -- never reformatted, never given a
    UTC offset it does not have -- so a naive broker-server stamp round-trips as
    the naive stamp it is.
    """

    field: Nonempty
    value: Nonempty | None = None
    status: Availability
    reason: Nonempty
    clock: Nonempty | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status is Availability.AVAILABLE:
            if self.value is None or self.clock is None:
                raise ValueError("an available summary timestamp requires its value and clock")
        elif self.value is not None:
            raise ValueError("an unavailable summary timestamp must carry a null value")
        return self


class SummaryTimeContext(_Frozen):
    """The explicit clock and window provenance of the summary's time fields.

    The window is the one the CALLER supplied for this dispatch, not the range the
    observed timestamps happen to span: `max_stagnation_days` ends at the last
    observed balance point and the traded range starts at the first fill, so
    inferring a window from either would understate it. When no window was
    supplied the status says so rather than falling back to the observed span.
    """

    clock: Nonempty = BROKER_SERVER_NAIVE_CLOCK
    clock_reason: Nonempty
    window_from: Nonempty | None = None
    window_to: Nonempty | None = None
    window_status: Availability
    window_reason: Nonempty

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.window_status is Availability.AVAILABLE:
            if self.window_from is None or self.window_to is None:
                raise ValueError("an available window requires both of its bounds")
        elif self.window_from is not None or self.window_to is not None:
            raise ValueError("an unavailable window cannot carry bounds")
        return self


class RichAnalysis(_Frozen):
    """The reused derivations of exactly ONE snapshot, bound by content digest."""

    snapshot_content_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    calculation_version: Literal["backtest-rich-v1"] = RICH_CALCULATION_VERSION
    metrics: tuple[RichMetric, ...]
    panels: tuple[RichPanel, ...]
    notes: tuple[Nonempty, ...] = ()
    # The existing 19-field summary, carried AS COMPUTED. Both sections are
    # written together or not at all: an extension written before this section
    # existed reads back with all three empty and is reported as absent context by
    # the projection rather than being re-derived on read.
    summary: tuple[SummaryValue, ...] = ()
    timestamps: tuple[SummaryTimestamp, ...] = ()
    time_context: SummaryTimeContext | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        identifiers = [metric.definition.identifier for metric in self.metrics]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("rich analysis requires each versioned metric at most once")
        if set(identifiers) != set(RICH_METRIC_DEFINITIONS):
            raise ValueError("rich analysis must carry every registry metric exactly once")
        keys = [panel.key for panel in self.panels]
        if len(keys) != len(set(keys)):
            raise ValueError("rich analysis panel keys must be unique")
        fields_seen = [item.field for item in self.summary]
        if fields_seen and (
            len(fields_seen) != len(set(fields_seen))
            or set(fields_seen) != set(SUMMARY_NUMERIC_FIELDS)
        ):
            raise ValueError(
                "the summary section must carry every numeric summary field exactly once"
            )
        stamps = [item.field for item in self.timestamps]
        if len(stamps) != len(set(stamps)) or (
            stamps and set(stamps) != set(SUMMARY_TIMESTAMP_FIELDS)
        ):
            raise ValueError(
                "the summary time section must carry every timestamp field exactly once"
            )
        if bool(stamps) != bool(fields_seen):
            raise ValueError(
                "the summary's numeric and time sections are persisted together or not at all"
            )
        if (self.time_context is not None) != bool(stamps):
            raise ValueError(
                "the summary's time fields require their explicit clock and window context"
            )
        return self

    def metric(self, identifier: str) -> RichMetric:
        return next(m for m in self.metrics if m.definition.identifier == identifier)

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), allow_nan=False,
                          sort_keys=True, separators=(",", ":"))


def snapshot_content_sha256(snapshot: BacktestSnapshot) -> str:
    """Content digest of a snapshot EXCLUDING its creation timestamp.

    The timestamp is excluded so an identical replay whose fresh `created_at`
    differs is still recognized as the same evidence rather than refused as a
    conflict. A changed identity, metric value or raw digest changes this digest.
    """
    document = snapshot.model_dump(mode="json")
    document.pop("created_at", None)
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def rich_content_sha256(rich: RichAnalysis) -> str:
    """Content digest of one rich payload; it carries no timestamp of its own."""
    return hashlib.sha256(rich.to_json().encode("utf-8")).hexdigest()


class MetricValue(_Frozen):
    definition: MetricDefinition
    value: int | Finite | None = None
    status: Availability
    reason: Nonempty
    currency: Nonempty | None = None
    sample_size: Count | None = None
    sample_basis: Literal["source_deal_rows", "not_applicable"] = "not_applicable"
    quality_flags: tuple[Nonempty, ...] = ()
    native_traces: tuple[NativeTrace, ...] = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.definition != METRIC_DEFINITIONS.get(self.definition.identifier):
            raise ValueError("unknown or changed metric definition")
        if self.status is Availability.AVAILABLE:
            if self.value is None:
                raise ValueError("available metric requires a measured value, including zero")
            require_metric_value(self.definition, self.value)
        elif self.value is not None:
            raise ValueError("unavailable metric value must be null")
        if self.currency is not None and self.definition.unit != "account_currency":
            raise ValueError("currency only applies to monetary metrics")
        if (self.sample_size is None) != (self.sample_basis == "not_applicable"):
            raise ValueError("sample_size needs its own explicit population basis")
        return self


class LifecycleCounts(_Frozen):
    status: Availability
    reason: Nonempty
    completed: Count | None = None
    incomplete: Count | None = None
    paired_slices: Count | None = None
    quality_flags: tuple[Nonempty, ...] = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        values = (self.completed, self.incomplete, self.paired_slices)
        if self.status is Availability.AVAILABLE and any(v is None for v in values):
            raise ValueError("proven lifecycle evidence requires all counts")
        if self.status is not Availability.AVAILABLE and any(v is not None for v in values):
            raise ValueError("uncertain lifecycle evidence cannot report zero or partial counts")
        return self


class BacktestSnapshot(_Frozen):
    identity: SnapshotIdentity
    created_at: datetime
    report_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    evidence_locator: Nonempty
    context: RunContext
    currency: EvidenceFact
    report_symbol: EvidenceFact
    report_expert: EvidenceFact
    report_period: EvidenceFact
    report_timeframe: EvidenceFact
    report_window_start: EvidenceFact
    report_window_end: EvidenceFact
    observed_start: EvidenceFact
    observed_end: EvidenceFact
    observed_clock: EvidenceFact
    metrics: tuple[MetricValue, ...]

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("snapshot creation timestamp must be aware; report times are separate")
        ids = [m.definition.identifier for m in self.metrics]
        if len(ids) != len(set(ids)) or set(ids) != set(METRIC_DEFINITIONS):
            raise ValueError("snapshot requires each versioned metric exactly once")
        return self

    def metric(self, identifier: str) -> MetricValue:
        return next(m for m in self.metrics if m.definition.identifier == identifier)

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), allow_nan=False,
                          sort_keys=True, separators=(",", ":"))

