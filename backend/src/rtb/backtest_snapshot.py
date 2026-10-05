"""Additive full-window backtest evidence, independent of signed legacy DTOs.

Schema/calculation v1 extracts optional native labels from the SAME bytes accepted
by ``native_report.parse_report_bytes``. Missing or invalid additions do not change
that parser's acceptance. An addition becomes AVAILABLE only when it satisfies its
own metric domain, which the pure read contract owns, so no read path can surface a
negative drawdown magnitude or an out-of-range bounded percentage. Native values
are not RTB estimates; an equity drawdown scalar is not an equity curve. Context
supplied by a caller is recorded evidence, not authenticated by this module. No
filesystem, database or execution boundary exists here; the persistence service
must retain and verify the bound raw bytes.

Completed operations are deliberately narrower than native trades or paired slices:
only a single unambiguous opening, followed by full volume closure, counts once.
The existing pairer owns attribution and prorated economics. This extension sums
its attributed volumes, not its profits, and rejects unsupported concurrent,
reversal/close-by and incomplete-coverage cases rather than declaring zero.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import defaultdict
from datetime import date, datetime

from rtb.analytics.pairing import _VOLUME_TOLERANCE
from rtb.backtest_snapshot_contract import (
    _NATIVE_SPECS,
    METRIC_DEFINITIONS,
    Availability,
    BacktestSnapshot,
    EvidenceFact,
    LifecycleCounts,
    MetricValue,
    NativeTrace,
    RunContext,
    SnapshotIdentity,
    require_metric_value,
)
from rtb.native_report import (
    BacktestReport,
    _decode_report_bytes,
    _find_deals_marker,
    _find_orders_marker,
    _parse_float,
    _parse_html_rows,
    _parse_integer_metric,
    parse_report_bytes,
)
from rtb.report_errors import ReportParseError
from rtb.reporting.trades import pair_report_deals


def completed_lifecycles(report: BacktestReport, *, coverage_complete: bool,
                         coverage_reason: str = "incomplete_deal_coverage") -> LifecycleCounts:
    """Reuse pairer attribution, then sum slices against each unique opening volume.

    ``coverage_complete`` must be supported by the caller's retained source; a
    parsed subset alone proves neither zero completions nor open-at-end counts.
    ``coverage_reason`` names WHICH evidence was missing or untrustworthy, so a
    refused count never reports a generic cause the caller already discriminated.
    v1 refuses concurrent openings on the same symbol, even opposite-side hedging,
    and scale-ins. No order ticket is invented as a position identifier.
    """
    def uncertain(reason: str, status: Availability = Availability.INCONCLUSIVE) -> LifecycleCounts:
        return LifecycleCounts(status=status, reason=reason, quality_flags=(reason,))

    if not coverage_complete:
        return uncertain(coverage_reason, Availability.UNAVAILABLE)
    if report.opening_balance is None or report.opening_balance_at is None:
        return uncertain("missing_opening_boundary", Availability.UNAVAILABLE)
    trading = [d for d in report.deals if d.type.strip().casefold() != "balance"]
    tickets: set[int] = set()
    previous = report.opening_balance_at
    try:
        for deal in report.deals:
            if deal.time < previous:
                return uncertain("out_of_order_timestamps")
            previous = deal.time
        for deal in trading:
            if deal.deal <= 0 or deal.deal in tickets:
                return uncertain("invalid_or_duplicate_deal_ticket")
            tickets.add(deal.deal)
            if not deal.symbol or deal.type.strip().casefold() not in {"buy", "sell"}:
                return uncertain("unsupported_deal_type")
            if deal.direction.strip().casefold() not in {"in", "out"}:
                return uncertain("unsupported_reversal_or_close_by")
            if not all(math.isfinite(v) for v in (
                deal.volume, deal.price, deal.commission, deal.swap, deal.profit, deal.balance
            )) or deal.volume <= _VOLUME_TOLERANCE:
                return uncertain("invalid_deal_numeric_input")
        pairing = pair_report_deals(report)
    except (ValueError, TypeError, OverflowError):
        return uncertain("invalid_pairing_input")
    if not pairing.pairing_ok:
        return uncertain("ambiguous_pairing")

    # Retain pairer's identity/ordered-volume attribution; no new economics engine.
    entries = {d.deal: d for d in trading if d.direction.strip().casefold() == "in"}
    closed_volume: dict[int, float] = defaultdict(float)
    exits = defaultdict(list)
    for trade in pairing.trades:
        closed_volume[trade.entry_deal_ticket] += trade.volume
        exits[trade.exit_deal_ticket].append(trade)
    remaining: dict[int, float] = {}
    for deal in trading:
        if deal.deal in entries:
            if any(entries[t].symbol == deal.symbol and v > _VOLUME_TOLERANCE
                   for t, v in remaining.items()):
                return uncertain("concurrent_or_scaled_openings_unsupported")
            remaining[deal.deal] = deal.volume
        else:
            for trade in exits[deal.deal]:
                remaining[trade.entry_deal_ticket] -= trade.volume
    completed = sum(abs(d.volume - closed_volume[t]) <= _VOLUME_TOLERANCE
                    for t, d in entries.items())
    incomplete = len(entries) - completed
    return LifecycleCounts(
        status=Availability.AVAILABLE, reason="unambiguous_ordered_volume_closure",
        completed=completed, incomplete=incomplete, paired_slices=len(pairing.trades),
        quality_flags=("open_at_observation_end",) if incomplete else (),
    )


def _native_traces(raw: bytes) -> tuple[list[list[str]], dict[str, tuple[NativeTrace, ...]]]:
    rows = _parse_html_rows(_decode_report_bytes(raw, path="snapshot bytes"), path="snapshot bytes")
    end = _find_deals_marker(rows, path="snapshot bytes")
    orders = _find_orders_marker(rows[:end])
    end = end if orders is None else orders
    labels = {label for _, label, _, _ in _NATIVE_SPECS} | {
        "Currency:", "Period:", "Symbol:", "Expert:",
    }
    found: dict[str, list[NativeTrace]] = defaultdict(list)
    for row_index, row in enumerate(rows[:end]):
        for cell_index, label in enumerate(row):
            if label in labels:
                found[label].append(NativeTrace(
                    row_index=row_index, cell_index=cell_index, label=label,
                    raw_value=row[cell_index + 1] if cell_index + 1 < len(row) else "",
                ))
    return rows, {label: tuple(traces) for label, traces in found.items()}


def _native_number(value: str, component: str) -> float | int:
    if component == "count":
        return _parse_integer_metric(value, field="snapshot count", path="snapshot bytes")
    if component.startswith(("money_", "relative_")):
        pattern = (r"^\s*(.+?)\s*\(\s*(.+?)%\s*\)\s*$" if component.startswith("money_")
                   else r"^\s*(.+?)%\s*\(\s*(.+?)\s*\)\s*$")
        match = re.fullmatch(pattern, value)
        if match is None:
            raise ValueError("invalid drawdown pair")
        pair = [_parse_float(s.strip(), field="snapshot drawdown", path="snapshot bytes")
                for s in match.groups()]
        if any(v < 0 for v in pair):
            raise ValueError("invalid negative drawdown magnitude/percentage")
        return pair[0 if component in {"money_amount", "relative_percent"} else 1]
    if component == "percent":
        if not value.endswith("%"):
            raise ValueError("missing percent unit")
        value = value[:-1].strip()
    result = _parse_float(value, field="snapshot value", path="snapshot bytes")
    if result < 0 or (component == "percent" and result > 100):
        raise ValueError("invalid nonnegative magnitude/percentage")
    return result


# A repeated native label is normally ambiguous evidence: two `Ticks:` rows cannot
# be reconciled into one measurement. `Total Deals:` is the deliberate exception,
# and ONLY it -- a report may restate the deal count, so repeats are accepted when
# every occurrence parses and they all agree numerically. Agreement is CHECKED, not
# assumed; raw evidence from every occurrence is retained; and an unparseable
# occurrence is never dropped, because it makes the count uncertain even when its
# siblings agree. Widening this to another label is a separate decision.
_REPEATABLE_COUNT_IDENTIFIERS = frozenset({"native_total_deals"})


def _native_occurrence_value(identifier: str, native: tuple[NativeTrace, ...],
                             component: str) -> float | int:
    """Return the one unambiguous value across EVERY occurrence of this label."""
    if len(native) == 1:
        return _native_number(native[0].raw_value, component)
    if identifier not in _REPEATABLE_COUNT_IDENTIFIERS:
        raise ValueError("duplicate label")
    values = [_native_number(trace.raw_value, component) for trace in native]
    if len(set(values)) != 1:
        raise ValueError("conflicting duplicate label")
    return values[0]


def _fact(value: str | int | float, ref: str) -> EvidenceFact:
    return EvidenceFact(value=value, status=Availability.AVAILABLE,
                        reason="source_evidenced", source_ref=ref)


def _text_fact(label: str, traces: dict[str, tuple[NativeTrace, ...]], ref: str) -> EvidenceFact:
    values = traces.get(label, ())
    if not values:
        return EvidenceFact(reason="native_label_missing")
    if len(values) != 1 or not values[0].raw_value:
        return EvidenceFact(status=Availability.INCONCLUSIVE, reason="native_label_invalid")
    return _fact(values[0].raw_value, ref + label)


def build_snapshot(
    raw: bytes, *, identity: SnapshotIdentity, created_at: datetime,
    evidence_locator: str, context: RunContext | None = None,
) -> BacktestSnapshot:
    """Build an extension from retained native bytes; preserve legacy refusals first.

    No actual model, parameters or authentication are inferred from report title or
    role. One unambiguous parseable native Total Deals value -- repeats accepted only
    when every occurrence parses and agrees numerically -- that agrees with both the
    parsed deal rows and the legacy reader, plus an opening boundary, is necessary
    for v1 lifecycle coverage. Malformed optional metrics remain null with their raw
    trace.
    """
    report = parse_report_bytes(raw)
    rows, traces = _native_traces(raw)
    sha = hashlib.sha256(raw).hexdigest()
    ref = f"sha256:{sha}#"
    currency = _text_fact("Currency:", traces, ref)
    currency_value = currency.value if currency.status is Availability.AVAILABLE else None
    period = _text_fact("Period:", traces, ref)
    timeframe = start = end = EvidenceFact(reason="native_period_not_supported")
    if period.status is Availability.AVAILABLE:
        match = re.fullmatch(
            r"(M(?:1|2|3|4|5|6|10|12|15|20|30)|H(?:1|2|3|4|6|8|12)|D1|W1|MN1) "
            r"\((\d{4}\.\d{2}\.\d{2}) - (\d{4}\.\d{2}\.\d{2})\)", str(period.value),
        )
        if match:
            try:
                first, last = (date.fromisoformat(s.replace(".", "-")) for s in match.groups()[1:])
                if last < first:
                    raise ValueError("reversed report period")
                timeframe = _fact(match[1], ref + "Period:")
                start, end = (_fact(str(v), ref + "Period:") for v in (first, last))
            except ValueError:
                start = end = EvidenceFact(status=Availability.INCONCLUSIVE,
                                           reason="native_period_invalid")
    metrics = []
    for identifier, label, component, _ in _NATIVE_SPECS:
        definition = METRIC_DEFINITIONS[identifier]
        native = traces.get(label, ())
        status, reason, value = Availability.UNAVAILABLE, "native_label_missing", None
        if native:
            try:
                value = _native_occurrence_value(identifier, native, component)
                # The admissible domain is owned by the pure read contract, so a
                # parsed value can never become AVAILABLE outside it; a violation
                # degrades to an inconclusive metric with its raw trace rather than
                # failing the whole build later during model construction.
                require_metric_value(definition, value)
                status, reason = Availability.AVAILABLE, "native_label_extracted"
            except (ReportParseError, ValueError, OverflowError):
                value, status, reason = None, Availability.INCONCLUSIVE, "native_label_invalid"
        metrics.append(MetricValue(
            definition=definition, value=value, status=status, reason=reason,
            currency=currency_value if definition.unit == "account_currency" else None,
            quality_flags=("currency_unavailable",) if definition.unit == "account_currency"
            and currency_value is None else (), native_traces=native,
        ))

    # The legacy parser can stop at a spacer: a deal-shaped row after that
    # terminator is evidence the parsed subset is not the whole Deals table.
    marker = _find_deals_marker(rows, path="snapshot bytes")
    table_rows = rows[marker + 2:]
    terminated = False
    trailing_rows = False
    for row in table_rows:
        if len(row) != 13:
            terminated = True
        elif terminated:
            trailing_rows = True
    # Coverage requires THIS extension's own trace-validated count: an AVAILABLE
    # native total that agrees with both the parsed deal rows and the legacy reader.
    # That reader alone keeps the LAST label, so a conflicting duplicate
    # (`Total Deals:` 999 then 2) still compared equal to a two-row table -- an
    # ambiguity this module refuses -- and coverage must never be established by
    # evidence that was set aside.
    native_deals = next(m for m in metrics if m.definition.identifier == "native_total_deals")
    if native_deals.status is Availability.UNAVAILABLE:
        coverage_reason = "native_total_deals_missing"
    elif native_deals.status is not Availability.AVAILABLE:
        coverage_reason = "native_total_deals_ambiguous"
    elif native_deals.value != report.metrics.total_deals:
        coverage_reason = "native_total_deals_disagrees_with_legacy_reader"
    elif native_deals.value != len(report.deals):
        coverage_reason = "native_total_deals_mismatch"
    elif trailing_rows:
        coverage_reason = "trailing_deal_rows_after_terminator"
    else:
        coverage_reason = None
    if coverage_reason is None:
        lifecycle = completed_lifecycles(report, coverage_complete=True)
    else:
        lifecycle = completed_lifecycles(report, coverage_complete=False,
                                         coverage_reason=coverage_reason)
    for identifier, count in (("completed_trade_count", lifecycle.completed),
                              ("incomplete_trade_count", lifecycle.incomplete),
                              ("paired_slice_count", lifecycle.paired_slices)):
        metrics.append(MetricValue(
            definition=METRIC_DEFINITIONS[identifier], value=count, status=lifecycle.status,
            reason=lifecycle.reason, quality_flags=lifecycle.quality_flags,
            sample_size=len(report.deals) if lifecycle.status is Availability.AVAILABLE else None,
            sample_basis="source_deal_rows" if lifecycle.status is Availability.AVAILABLE
            else "not_applicable",
        ))
    trading = [d for d in report.deals if d.type.strip().casefold() != "balance"]
    observed_start = _fact(trading[0].time.isoformat(), ref + "Deals:first") if trading else (
        EvidenceFact(status=Availability.NOT_APPLICABLE, reason="no_trading_deal_rows"))
    observed_end = _fact(trading[-1].time.isoformat(), ref + "Deals:last") if trading else (
        EvidenceFact(status=Availability.NOT_APPLICABLE, reason="no_trading_deal_rows"))
    return BacktestSnapshot(
        identity=identity, created_at=created_at, report_sha256=sha,
        evidence_locator=evidence_locator, context=context or RunContext(), currency=currency,
        report_symbol=_text_fact("Symbol:", traces, ref),
        report_expert=_text_fact("Expert:", traces, ref),
        report_period=period, report_timeframe=timeframe, report_window_start=start,
        report_window_end=end, observed_start=observed_start, observed_end=observed_end,
        observed_clock=_fact("broker_server_naive_unknown_offset", ref + "Deals:time"),
        metrics=tuple(metrics),
    )
