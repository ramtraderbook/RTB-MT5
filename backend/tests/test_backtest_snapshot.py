"""Captured and explicitly synthetic evidence for additive backtest snapshots.

No terminal/database is opened by the new behavior. The compatibility probe imports
real serializers but never dispatches producers. Existing shared preservation
fixtures remain active; all verification runs use a coherent owned source tree.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from dataclasses import asdict, fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

import rtb.backtest_snapshot as extension
from rtb.analytics.performance import PerformanceSummary
from rtb.backtest_snapshot import build_snapshot, completed_lifecycles
from rtb.backtest_snapshot_contract import (
    METRIC_DEFINITIONS,
    Availability,
    BacktestSnapshot,
    EvidenceFact,
    LifecycleCounts,
    MetricDomain,
    MetricValue,
    RunContext,
    RunRole,
    SnapshotIdentity,
    metric_value_domain,
)
from rtb.native_report import BacktestMetrics, BacktestReport, parse_report_bytes
from rtb.native_report import TesterDeal as NativeDeal
from rtb.orchestrator.producers import _report_payload
from rtb.report_errors import ReportParseError
from rtb.reporting.models import RunIdentity
from rtb.reporting.trades import pair_report_deals
from rtb.storage.ingest import StrategyBinding, run_hash

FIXTURE = Path(__file__).parent / "fixtures/tester_reports/real_backtest_report.htm"
NOW = datetime(2026, 9, 30, tzinfo=UTC)
START = datetime(2024, 1, 1)
HEADER = ("Time", "Deal", "Symbol", "Type", "Direction", "Volume", "Price", "Order",
          "Commission", "Swap", "Profit", "Balance", "Comment")
REQUIRED = {
    "Total Net Profit:": "0.00", "Gross Profit:": "0.00", "Gross Loss:": "0.00",
    "Profit Factor:": "0.00", "Expected Payoff:": "0.00", "Total Trades:": "0",
    "Balance Drawdown Maximal:": "80.00 (2.00%)",
}
OPTIONAL = {
    "Balance Drawdown Relative:": "4.00% (40.00)",
    "Equity Drawdown Absolute:": "15.00",
    "Equity Drawdown Maximal:": "120.00 (3.00%)",
    "Equity Drawdown Relative:": "8.00% (60.00)",
    "History Quality:": "100%", "Bars:": "100", "Ticks:": "1 234",
    "Initial Deposit:": "10 000.00", "Currency:": "USD",
    "Period:": "H1 (2024.01.01 - 2024.03.01)",
}


def identity(role: RunRole = RunRole.INITIAL_IS, **kw: object) -> SnapshotIdentity:
    return SnapshotIdentity(candidate_id="synthetic-candidate", run_identity="synthetic-run-17",
                            stage="synthetic-stage", role=role, **kw)


def row(values: tuple[object, ...] | list[object]) -> str:
    return "<tr>" + "".join(f"<td>{v}</td>" for v in values) + "</tr>"


def deal(ticket: int, direction: str, volume: float = 1.0, **kw: object) -> NativeDeal:
    base = NativeDeal(
        time=START + timedelta(minutes=ticket), deal=ticket, symbol="SYNTH",
        type="buy" if direction == "in" else "sell", direction=direction,
        volume=volume, price=1.0, order=ticket, commission=-1.0, swap=-0.5,
        profit=0.0 if direction == "in" else 10.0, balance=10000.0, comment="",
    )
    return replace(base, **kw)


def raw_report(deals: tuple[NativeDeal, ...] = (), *, extra: dict[str, str | None] | None = None,
               required: dict[str, str] | None = None, trailing: str = "") -> bytes:
    labels = dict(REQUIRED, **OPTIONAL)
    labels["Total Trades:"] = str(sum(d.direction == "out" for d in deals))
    labels["Total Deals:"] = str(len(deals))
    labels.update(required or {})
    labels.update(extra or {})
    summary = "".join(row((k, v)) for k, v in labels.items() if v is not None)
    opening = row(("2024.01.01 00:00:00", 1, "", "balance", "", "", "", "", 0, 0, 0,
                   "10 000.00", ""))
    records = "".join(row((d.time.strftime("%Y.%m.%d %H:%M:%S"), d.deal, d.symbol, d.type,
                           d.direction, d.volume, d.price, d.order, d.commission, d.swap,
                           d.profit, d.balance, d.comment)) for d in deals)
    text = ("<table>" + summary + "</table><table>" + row(("Deals",)) + row(HEADER)
            + opening + records + trailing + "</table>")
    return text.encode("utf-16")


def snapshot(raw: bytes | None = None, **kw: object) -> BacktestSnapshot:
    return build_snapshot(raw if raw is not None else raw_report(), identity=identity(),
                          created_at=NOW, evidence_locator="synthetic-retained-report", **kw)


# The B2 target lifecycle, shared by the derivation, persistence and API proofs:
# ONE opening, TWO partial exits that fully close it. It is a single completed
# operation AND two classified closing slices at once, which is precisely the
# distinction the paired-slice populations exist to keep visible.
TWO_SLICE_TARGET = (deal(2, "in"), deal(3, "out", 0.4), deal(4, "out", 0.6))


def control_operations(count: int, *, first_ticket: int = 5) -> tuple[NativeDeal, ...]:
    """`count` ordinary one-exit operations, chronologically AFTER the target.

    They exist so a synthetic sample clears the orphan classifier's own UNCHANGED
    minimum (10 paired slices) and the robust fallback really runs. The classifier is
    never reconfigured for a test, and callers stay transparent about how many of
    the reported slices are controls.
    """
    deals: list[NativeDeal] = []
    ticket = first_ticket
    for index in range(count):
        opened = START + timedelta(days=2 + index)
        deals.append(deal(ticket, "in", time=opened))
        ticket += 1
        deals.append(deal(ticket, "out", time=opened + timedelta(hours=1)))
        ticket += 1
    return tuple(deals)


# The B2 POSITIVE counterexample, shared by the derivation, persistence and API
# proofs: ONE target lifecycle whose BOTH closing slices are marked orphans by the
# UNCHANGED classifier, plus ordinary control operations that keep the sample above
# the robust fallback's own minimum.
#
# The two slices are deliberately NESTED in calendar time -- they share one opening
# -- which is what makes the duration figure below the fact worth pinning: the
# reused reading SUMS each marked slice's own hold, so it reports 20 + 40 days where
# the lifecycle's calendar span is 40 days.
ORPHAN_TARGET_OPENING_DAYS = 2
ORPHAN_TARGET_FIRST_EXIT_DAYS = 22
ORPHAN_TARGET_SECOND_EXIT_DAYS = 42
ORPHAN_CONTROL_FIRST_OPENING_DAYS = 44
ORPHAN_CONTROL_COUNT = 9


def two_orphan_target() -> tuple[NativeDeal, ...]:
    """ONE opening, TWO partial exits 20 and 40 days later, plus nine controls.

    The controls are ordinary one-hour operations, so the robust fallback resolves
    a threshold of five times the sample's own median hold (5 h): both target slices
    exceed it and no control does. The pass therefore marks exactly TWO orphans
    while the candidate still counts ONE completed operation for this lifecycle.
    """
    opening = START + timedelta(days=ORPHAN_TARGET_OPENING_DAYS)
    deals = [
        deal(2, "in", time=opening),
        deal(3, "out", 0.4, time=START + timedelta(days=ORPHAN_TARGET_FIRST_EXIT_DAYS)),
        deal(4, "out", 0.6, time=START + timedelta(days=ORPHAN_TARGET_SECOND_EXIT_DAYS)),
    ]
    ticket = 5
    for index in range(ORPHAN_CONTROL_COUNT):
        opened = START + timedelta(days=ORPHAN_CONTROL_FIRST_OPENING_DAYS + index)
        deals.append(deal(ticket, "in", time=opened))
        ticket += 1
        deals.append(deal(ticket, "out", time=opened + timedelta(hours=1)))
        ticket += 1
    return tuple(deals)


def summary_row(raw: bytes, values: tuple[object, ...]) -> bytes:
    """Append one more summary-table row ahead of the Deals table."""
    text = raw.decode("utf-16")
    return text.replace("</table>", row(values) + "</table>", 1).encode("utf-16")


def metric_json(identifier: str, value: object) -> str:
    """A valid AVAILABLE metric's own JSON document with `value` substituted."""
    baseline = 1 if METRIC_DEFINITIONS[identifier].unit == "count" else 1.0
    valid = MetricValue(definition=METRIC_DEFINITIONS[identifier], value=baseline,
                        status=Availability.AVAILABLE, reason="synthetic_probe")
    payload = json.loads(valid.model_dump_json())
    payload["value"] = value
    return json.dumps(payload)


def _render_number(value: float) -> str:
    """The native report's own decimal spelling of one measured number."""
    return repr(value)


def render_native_report(report: BacktestReport) -> bytes:
    """Render ONE typed report back to native report bytes.

    Test-owned, and deliberately faithful rather than convenient: the durable
    extension REFUSES a run whose retained bytes do not parse to the report being
    ingested, so a dependency-injected fake tester must supply bytes that really do
    describe its scripted report. A fake that returned a typed report from a
    non-existent path -- which every orchestrator fake did before this helper
    existed -- could never be honest under that rule, and catching it here is the
    point rather than an inconvenience.

    The optional additions this extension extracts (equity/relative drawdowns,
    history quality, bars, ticks, symbol, expert, period) are NOT on
    `BacktestReport`, so a rendering cannot reproduce them: the parsed report it
    round-trips to has them absent, and the snapshot reports them `unavailable`
    with their reason. That is the honest reading of a fake that never had them.
    """
    metrics = report.metrics
    summary: list[tuple[str, str]] = [
        ("Total Net Profit:", _render_number(metrics.total_net_profit)),
        ("Gross Profit:", _render_number(metrics.gross_profit)),
        ("Gross Loss:", _render_number(metrics.gross_loss)),
        ("Profit Factor:", _render_number(metrics.profit_factor)),
        ("Expected Payoff:", _render_number(metrics.expected_payoff)),
        ("Total Trades:", str(metrics.total_trades)),
        ("Balance Drawdown Maximal:",
         f"{_render_number(metrics.max_drawdown)} "
         f"({_render_number(metrics.max_drawdown_percent)}%)"),
        ("Total Deals:",
         str(metrics.total_deals if metrics.total_deals is not None else len(report.deals))),
    ]
    if report.opening_balance is not None:
        summary.append(("Initial Deposit:", _render_number(report.opening_balance)))
    opening = ""
    if report.opening_balance is not None and report.opening_balance_at is not None:
        opening = row((
            report.opening_balance_at.strftime("%Y.%m.%d %H:%M:%S"), 1, "", "balance", "", "",
            "", "", 0, 0, 0, _render_number(report.opening_balance), "",
        ))
    records = "".join(
        row((
            deal.time.strftime("%Y.%m.%d %H:%M:%S"), deal.deal, deal.symbol, deal.type,
            deal.direction, _render_number(deal.volume), _render_number(deal.price),
            deal.order, _render_number(deal.commission), _render_number(deal.swap),
            _render_number(deal.profit), _render_number(deal.balance), deal.comment,
        ))
        for deal in report.deals
    )
    text = (
        "<table>" + "".join(row(item) for item in summary) + "</table>"
        "<table>" + row(("Deals",)) + row(HEADER) + opening + records + "</table>"
    )
    return text.encode("utf-16")


_FAKE_REPORT_DIR: Path | None = None


def write_native_report(report: BacktestReport, name: str) -> Path:
    """Write a faithful native rendering and return the path a fake tester returns."""
    global _FAKE_REPORT_DIR
    if _FAKE_REPORT_DIR is None:
        _FAKE_REPORT_DIR = Path(tempfile.mkdtemp(prefix="rtb-fake-reports-"))
    path = _FAKE_REPORT_DIR / name
    path.write_bytes(render_native_report(report))
    return path


def report(deals: tuple[NativeDeal, ...]) -> BacktestReport:
    return parse_report_bytes(raw_report(deals))


def test_rendered_native_report_round_trips_the_shapes_the_fakes_supply() -> None:
    shapes = (
        raw_report(),
        raw_report((deal(2, "in"), deal(3, "out"))),
        raw_report((deal(2, "in"), deal(3, "out", 0.4), deal(4, "out", 0.6))),
        raw_report((deal(2, "in"), deal(3, "out"), deal(4, "in"), deal(5, "out"))),
        raw_report(required={"Total Net Profit:": "-25.0", "Gross Profit:": "0.0",
                              "Gross Loss:": "-25.0", "Profit Factor:": "0.0",
                              "Expected Payoff:": "-25.0"}),
    )
    for raw in shapes:
        parsed = parse_report_bytes(raw)
        assert parse_report_bytes(render_native_report(parsed)) == parsed
    without_deposit = BacktestReport(metrics=BacktestMetrics(
        total_net_profit=0.0, gross_profit=0.0, gross_loss=0.0, profit_factor=0.0,
        expected_payoff=0.0, total_trades=0, max_drawdown=0.0, max_drawdown_percent=0.0,
        total_deals=0,
    ), deals=())
    replayed = parse_report_bytes(render_native_report(without_deposit))
    assert replayed.opening_balance is None and replayed.opening_balance_at is None
    assert replayed.orders == () and replayed.orders_evidence_complete is False
    assert replayed.metrics.total_deals == 0
    with_deposit = replace(without_deposit, opening_balance=10_000.0,
                           opening_balance_at=START)
    restored = parse_report_bytes(render_native_report(with_deposit))
    assert restored == with_deposit


def test_real_capture_native_values_trace_and_context() -> None:
    raw = FIXTURE.read_bytes()
    snap = snapshot(raw)
    expected = {
        "native_total_trades": 1, "native_total_deals": 2,
        "balance_drawdown_relative_percent": .05, "balance_drawdown_relative_amount": 5.06,
        "equity_drawdown_absolute_amount": 6.78, "equity_drawdown_maximal_amount": 6.78,
        "equity_drawdown_maximal_percent": .07, "equity_drawdown_relative_percent": .07,
        "equity_drawdown_relative_amount": 6.78, "history_quality_percent": 100,
        "bars": 1028, "ticks": 3107442, "initial_deposit": 10000,
        "completed_trade_count": 1, "incomplete_trade_count": 0, "paired_slice_count": 1,
    }
    for key, value in expected.items():
        metric = snap.metric(key)
        assert metric.status is Availability.AVAILABLE
        assert metric.value == pytest.approx(value)
    trace = snap.metric("equity_drawdown_maximal_amount").native_traces[0]
    assert trace.raw_value == "6.78 (0.07%)"
    assert snap.metric("initial_deposit").currency == "USD"
    assert snap.metric("native_total_deals").currency is None
    assert snap.report_sha256 == hashlib.sha256(raw).hexdigest()
    assert snap.currency.value == "USD"
    assert snap.report_symbol.value == "EURUSD"
    assert snap.report_expert.value == "RtbValidationEA"
    assert snap.report_timeframe.value == "H1"
    assert snap.report_window_start.value == "2024-01-01"
    assert snap.report_window_end.value == "2024-03-01"
    assert snap.observed_start.value == "2024-01-02T00:04:00"
    assert snap.observed_end.value == "2024-01-02T00:42:59"
    assert snap.observed_clock.value == "broker_server_naive_unknown_offset"
    assert snap.context.configured_start.value is None
    assert snap.context.model.value is None
    assert snap.context.authentication.value is None


def test_maximum_money_and_maximum_relative_events_are_not_swapped() -> None:
    snap = snapshot()
    expected = {"balance_drawdown_maximal_amount": 80, "balance_drawdown_maximal_percent": 2,
                "balance_drawdown_relative_amount": 40, "balance_drawdown_relative_percent": 4,
                "equity_drawdown_maximal_amount": 120, "equity_drawdown_maximal_percent": 3,
                "equity_drawdown_relative_amount": 60, "equity_drawdown_relative_percent": 8}
    assert {key: snap.metric(key).value for key in expected} == expected
    assert snap.metric("equity_drawdown_relative_percent").definition.basis != (
        snap.metric("equity_drawdown_maximal_percent").definition.basis)


@pytest.mark.parametrize("separator", [" ", "\u00a0", "\u202f", "\u2009"])
def test_native_extension_reuses_confirmed_locale_grouping(separator: str) -> None:
    snap = snapshot(raw_report(extra={"Equity Drawdown Relative:": f"8% (1{separator}234.50)"}))
    assert snap.metric("equity_drawdown_relative_amount").value == 1234.5


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "1e999", "-1.0", "1,234.56",
                                   "1234,56", "1 23.0", "1.2 3", "1_000", ""])
def test_invalid_added_scalar_is_inconclusive_without_legacy_refusal(value: str) -> None:
    raw = raw_report(extra={"Equity Drawdown Absolute:": value})
    legacy = parse_report_bytes(raw)
    snap = snapshot(raw)
    metric = snap.metric("equity_drawdown_absolute_amount")
    assert metric.status is Availability.INCONCLUSIVE and metric.value is None
    assert metric.native_traces[0].raw_value == value
    assert legacy.metrics == parse_report_bytes(raw_report()).metrics
    assert "NaN" not in snap.to_json() and "Infinity" not in snap.to_json()


@pytest.mark.parametrize("value", ["8% (nan)", "NaN% (40)", "-1% (40)", "inf% (40)",
                                   "4 (40)", "4% (-40)", "4% (1,234)", "4% (1 23)"])
def test_invalid_relative_pair_invalidates_both_components(value: str) -> None:
    snap = snapshot(raw_report(extra={"Equity Drawdown Relative:": value}))
    for key in ("equity_drawdown_relative_amount", "equity_drawdown_relative_percent"):
        assert snap.metric(key).status is Availability.INCONCLUSIVE
        assert snap.metric(key).value is None


@pytest.mark.parametrize("key,label", [(identifier, label)
                                      for identifier, label, _, _ in extension._NATIVE_SPECS
                                      if label not in REQUIRED])
def test_missing_optional_native_fields_are_never_reconstructed(key: str, label: str) -> None:
    snap = snapshot(raw_report(extra={label: None}))
    assert snap.metric(key).status is Availability.UNAVAILABLE
    assert snap.metric(key).value is None
    assert snap.metric(key).reason == "native_label_missing"


def test_native_zero_is_measured_not_missing_or_undefined() -> None:
    snap = snapshot(raw_report(extra={"Equity Drawdown Absolute:": "0",
                                     "Equity Drawdown Relative:": "0% (0)"}))
    for key in ("equity_drawdown_absolute_amount", "equity_drawdown_relative_percent",
                "equity_drawdown_relative_amount", "completed_trade_count"):
        assert snap.metric(key).value == 0
        assert snap.metric(key).status is Availability.AVAILABLE
    assert snap.observed_start.status is Availability.NOT_APPLICABLE
    assert snap.metric("initial_deposit").value == 10000


@pytest.mark.parametrize("label,value,key", [
    ("Ticks:", "1.5", "ticks"), ("Bars:", "-1", "bars"),
    ("History Quality:", "101%", "history_quality_percent"),
    ("History Quality:", "100", "history_quality_percent"),
])
def test_invalid_counts_and_history_units(label: str, value: str, key: str) -> None:
    metric = snapshot(raw_report(extra={label: value})).metric(key)
    assert metric.status is Availability.INCONCLUSIVE


@pytest.mark.parametrize("label,value,key", (
    ("Equity Drawdown Absolute:", "-5.00", "equity_drawdown_absolute_amount"),
    ("Equity Drawdown Maximal:", "-120.00 (-3.00%)", "equity_drawdown_maximal_amount"),
    ("Balance Drawdown Relative:", "-40.00% (40.00)", "balance_drawdown_relative_amount"),
    ("History Quality:", "101%", "history_quality_percent"),
    ("History Quality:", "-1%", "history_quality_percent"),
))
def test_builder_refuses_domain_invalid_native_evidence_keeps_raw_trace(
        label: str, value: str, key: str) -> None:
    raw = raw_report(extra={label: value})
    assert parse_report_bytes(raw).metrics == parse_report_bytes(raw_report()).metrics
    metric = snapshot(raw).metric(key)
    assert metric.status is Availability.INCONCLUSIVE and metric.value is None
    assert metric.native_traces[0].raw_value == value


def test_every_available_builder_metric_satisfies_the_pure_contract_domain() -> None:
    snap = snapshot(raw_report((deal(2, "in"), deal(3, "out", .4), deal(4, "out", .6))))
    available = [m for m in snap.metrics if m.status is Availability.AVAILABLE]
    assert len(available) == len(snap.metrics)
    for metric in available:
        assert MetricValue.model_validate(metric.model_dump()) == metric


def test_duplicate_added_label_is_ambiguous_but_does_not_change_legacy_parser() -> None:
    # Repeat tolerance is scoped to `Total Deals:` alone; every other label keeps the
    # strict single-occurrence rule.
    snap = snapshot(summary_row(raw_report(), ("Ticks:", "17")))
    assert snap.metric("ticks").status is Availability.INCONCLUSIVE
    assert len(snap.metric("ticks").native_traces) == 2


@pytest.mark.parametrize("required", [{"Total Trades:": "bad"}, {"Total Deals:": "bad"},
                                     {"Balance Drawdown Maximal:": "bad"}])
def test_legacy_refusals_remain_refusals(required: dict[str, str]) -> None:
    raw = raw_report(required=required)
    with pytest.raises(ReportParseError):
        parse_report_bytes(raw)
    with pytest.raises(ReportParseError):
        snapshot(raw)


def test_one_entry_full_exit_is_one_operation_not_two_deals() -> None:
    snap = snapshot(raw_report((deal(2, "in"), deal(3, "out"))))
    assert snap.metric("completed_trade_count").value == 1
    assert snap.metric("native_total_deals").value == 2
    assert snap.metric("paired_slice_count").value == 1
    assert snap.metric("completed_trade_count").definition.basis == "completed_round_trip"
    assert snap.metric("native_total_deals").definition.basis == "native_total_deals"


def test_two_partial_exits_full_close_once_without_rebasing_legacy_statistics() -> None:
    raw = raw_report((deal(2, "in"), deal(3, "out", .4), deal(4, "out", .6)))
    old = parse_report_bytes(raw)
    old_bytes = json.dumps(_report_payload(old), sort_keys=True)
    snap = snapshot(raw)
    assert snap.metric("completed_trade_count").value == 1
    assert snap.metric("native_total_trades").value == 2
    assert snap.metric("native_total_deals").value == 3
    assert snap.metric("paired_slice_count").value == 2
    pairing = pair_report_deals(old)
    assert sum(t.profit for t in pairing.trades) == 20
    assert sum(t.commission for t in pairing.trades) == -3
    assert sum(t.swap for t in pairing.trades) == -1.5
    assert sum(t.profit + t.commission + t.swap for t in pairing.trades) == 15.5
    assert json.dumps(_report_payload(old), sort_keys=True) == old_bytes


@pytest.mark.parametrize("deals", [(deal(2, "in"),), (deal(2, "in"), deal(3, "out", .4))])
def test_still_open_is_zero_completed_and_one_incomplete(deals: tuple[NativeDeal, ...]) -> None:
    snap = snapshot(raw_report(deals))
    assert snap.metric("completed_trade_count").value == 0
    assert snap.metric("incomplete_trade_count").value == 1
    assert "open_at_observation_end" in snap.metric("completed_trade_count").quality_flags


def test_true_zero_lifecycle_counts_stay_available_and_survive_json() -> None:
    snap = snapshot(raw_report())
    for key in ("completed_trade_count", "incomplete_trade_count", "paired_slice_count"):
        assert snap.metric(key).status is Availability.AVAILABLE
        assert snap.metric(key).value == 0
    restored = BacktestSnapshot.model_validate_json(snap.to_json())
    assert restored == snap and restored.metric("incomplete_trade_count").value == 0


def test_sequential_operations_reopen_as_separate_lifecycles() -> None:
    snap = snapshot(raw_report((deal(2, "in"), deal(3, "out"), deal(4, "in"), deal(5, "out"))))
    assert snap.metric("completed_trade_count").value == 2


@pytest.mark.parametrize("deals,reason", [
    ((deal(2, "out"),), "ambiguous_pairing"),
    ((deal(2, "in"), deal(3, "out", 2.0)), "ambiguous_pairing"),
    ((deal(2, "in"), deal(3, "in"), deal(4, "out")), "ambiguous_pairing"),
    ((deal(2, "in"), deal(3, "in", type="sell"), deal(4, "out")),
     "concurrent_or_scaled_openings_unsupported"),
    ((deal(2, "in/out"),), "unsupported_reversal_or_close_by"),
    ((deal(2, "in"), deal(3, "out by")), "unsupported_reversal_or_close_by"),
    ((deal(2, "in", -1),), "invalid_deal_numeric_input"),
    ((deal(2, "in", 0),), "invalid_deal_numeric_input"),
    ((deal(2, "in", float("nan")),), "invalid_deal_numeric_input"),
    ((deal(2, "in", commission=float("inf")),), "invalid_deal_numeric_input"),
    ((deal(2, "in"), deal(2, "out")), "invalid_or_duplicate_deal_ticket"),
    ((deal(2, "in"), deal(3, "out", time=START)), "out_of_order_timestamps"),
    ((deal(2, "in", type="credit"),), "unsupported_deal_type"),
    ((deal(2, "in", time=START.replace(tzinfo=UTC)),), "invalid_pairing_input"),
])
def test_uncertain_lifecycles_never_claim_zero(deals: tuple[NativeDeal, ...], reason: str) -> None:
    # Constructed typed reports test validation before the strict native parser;
    # nonfinite bytes themselves retain the legacy parser's refusal.
    parsed = replace(report(()), deals=deals)
    result = completed_lifecycles(parsed, coverage_complete=True)
    assert result.status is Availability.INCONCLUSIVE
    assert result.reason == reason
    assert result.completed is None and result.incomplete is None and result.paired_slices is None


def test_incomplete_coverage_and_missing_opening_are_unavailable_not_zero() -> None:
    parsed = report((deal(2, "in"), deal(3, "out")))
    assert completed_lifecycles(parsed, coverage_complete=False).status is Availability.UNAVAILABLE
    result = completed_lifecycles(replace(parsed, opening_balance=None), coverage_complete=True)
    assert result.status is Availability.UNAVAILABLE and result.completed is None
    snap = snapshot(raw_report(extra={"Total Deals:": None}))
    assert snap.metric("completed_trade_count").status is Availability.UNAVAILABLE


def test_native_count_mismatch_and_trailing_hidden_deals_refuse_coverage() -> None:
    snap = snapshot(raw_report((deal(2, "in"),), extra={"Total Deals:": "3"}))
    assert snap.metric("completed_trade_count").value is None
    assert snap.metric("completed_trade_count").reason == "native_total_deals_mismatch"
    raw = raw_report(trailing=row(("",)) + row(("2024.01.01 00:10:00", 2, "SYNTH", "buy", "in",
                                               1, 1, 2, 0, 0, 0, 10000, "")))
    assert parse_report_bytes(raw).deals == ()
    metric = snapshot(raw).metric("completed_trade_count")
    assert metric.status is Availability.UNAVAILABLE and metric.value is None
    assert metric.reason == "trailing_deal_rows_after_terminator"


def test_single_valid_native_total_deals_still_establishes_coverage() -> None:
    snap = snapshot(raw_report((deal(2, "in"), deal(3, "out"))))
    assert snap.metric("native_total_deals").value == 2
    assert snap.metric("completed_trade_count").status is Availability.AVAILABLE
    assert snap.metric("completed_trade_count").value == 1


@pytest.mark.parametrize("first,last", (("999", "2"), ("2", "999")))
def test_conflicting_deal_counts_never_establish_coverage(first: str, last: str) -> None:
    deals = (deal(2, "in"), deal(3, "out"))
    raw = summary_row(raw_report(deals, extra={"Total Deals:": first}), ("Total Deals:", last))
    # The legacy reader keeps the LAST label; in the first order that value equals
    # the two parsed rows, which is exactly the coverage V02 reported as unearned.
    legacy = parse_report_bytes(raw)
    assert legacy.metrics.total_deals == int(last) and len(legacy.deals) == 2
    snap = snapshot(raw)
    native = snap.metric("native_total_deals")
    assert native.status is Availability.INCONCLUSIVE and native.value is None
    assert len(native.native_traces) == 2
    for key in ("completed_trade_count", "incomplete_trade_count", "paired_slice_count"):
        metric = snap.metric(key)
        assert metric.status is Availability.UNAVAILABLE and metric.value is None
        assert metric.reason == "native_total_deals_ambiguous"


@pytest.mark.parametrize("first,second", (("2", "2"), ("02", "02"), ("02", "2"),
                                          ("2", "02")))
def test_agreeing_duplicate_deal_counts_are_available_with_every_raw_trace(
        first: str, second: str) -> None:
    # Repeated Total Deals labels are unambiguous when EVERY occurrence parses and
    # agrees numerically -- including a numerically identical but textually
    # different restatement (`2` then `02`), in either order.
    deals = (deal(2, "in"), deal(3, "out"))
    raw = summary_row(raw_report(deals, extra={"Total Deals:": first}),
                      ("Total Deals:", second))
    legacy = parse_report_bytes(raw)
    assert legacy.metrics.total_deals == len(legacy.deals) == 2
    snap = snapshot(raw)
    native = snap.metric("native_total_deals")
    assert native.status is Availability.AVAILABLE and native.value == 2
    assert native.reason == "native_label_extracted"
    assert tuple(t.raw_value for t in native.native_traces) == (first, second)
    completed = snap.metric("completed_trade_count")
    assert completed.status is Availability.AVAILABLE and completed.value == 1
    assert snap.metric("incomplete_trade_count").value == 0
    assert snap.metric("paired_slice_count").value == 1


def test_malformed_deal_counts_never_establish_coverage_in_either_order() -> None:
    deals = (deal(2, "in"), deal(3, "out"))
    # Malformed first, valid last: the legacy reader's last-label value matches the
    # two parsed rows, and a successful parse must still not yield coverage.
    ambiguous = summary_row(raw_report(deals, extra={"Total Deals:": "1.5"}),
                            ("Total Deals:", "2"))
    assert parse_report_bytes(ambiguous).metrics.total_deals == 2
    snap = snapshot(ambiguous)
    metric = snap.metric("completed_trade_count")
    assert metric.status is Availability.UNAVAILABLE and metric.value is None
    assert metric.reason == "native_total_deals_ambiguous"
    native = snap.metric("native_total_deals")
    assert native.status is Availability.INCONCLUSIVE and native.value is None
    assert tuple(t.raw_value for t in native.native_traces) == ("1.5", "2")
    # Valid first, malformed last: the legacy parser's own last-label refusal is
    # preserved, so the whole build still fails closed instead of publishing a count.
    refused = summary_row(raw_report(deals), ("Total Deals:", "1.5"))
    with pytest.raises(ReportParseError):
        parse_report_bytes(refused)
    with pytest.raises(ReportParseError):
        snapshot(refused)


def test_missing_native_total_deals_label_never_establishes_coverage() -> None:
    deals = (deal(2, "in"), deal(3, "out"))
    snap = snapshot(raw_report(deals, extra={"Total Deals:": None}))
    assert snap.metric("native_total_deals").status is Availability.UNAVAILABLE
    assert snap.metric("native_total_deals").reason == "native_label_missing"
    for key in ("completed_trade_count", "incomplete_trade_count", "paired_slice_count"):
        metric = snap.metric(key)
        assert metric.status is Availability.UNAVAILABLE and metric.value is None
        assert metric.reason == "native_total_deals_missing"


def test_missing_currency_keeps_amount_but_discloses_unit_context() -> None:
    snap = snapshot(raw_report(extra={"Currency:": None}))
    metric = snap.metric("equity_drawdown_absolute_amount")
    assert metric.value == 15 and metric.currency is None
    assert metric.quality_flags == ("currency_unavailable",)


@pytest.mark.parametrize("period", ["unknown", "H1 (bad - bad)",
                                    "ZZ3 (2024.01.01 - 2024.03.01)",
                                    "H1 (2024.03.01 - 2024.01.01)"])
def test_unsupported_period_never_uses_traded_dates_as_window(period: str) -> None:
    snap = snapshot(raw_report((deal(2, "in"),), extra={"Period:": period}))
    assert snap.report_window_start.value is None
    assert snap.context.configured_start.value is None
    assert snap.observed_start.value is not None


def test_role_model_authentication_and_exact_attempt_are_independent() -> None:
    raw = raw_report()
    keys = set()
    for role in RunRole:
        snap = build_snapshot(raw, identity=identity(role), created_at=NOW,
                              evidence_locator="synthetic-retained-report")
        assert snap.context.model.status is Availability.UNAVAILABLE
        assert snap.context.authentication.status is Availability.UNAVAILABLE
        keys.add(snap.identity.association_key)
    assert len(keys) == len(RunRole)
    assert identity(attempt_identity="synthetic-attempt-2").association_key not in keys
    context = RunContext(model=EvidenceFact(value=1, status=Availability.AVAILABLE,
                                           reason="synthetic_only", source_ref="synthetic-receipt"))
    selected = build_snapshot(raw, identity=identity(RunRole.SELECTED_IS), created_at=NOW,
                              evidence_locator="synthetic-report", context=context)
    assert selected.context.model.value == 1  # never hardcoded Model4
    assert selected.context.authentication.value is None


def test_full_json_roundtrip_registry_freezing_and_status_coherence() -> None:
    snap = snapshot()
    assert BacktestSnapshot.model_validate_json(snap.to_json()) == snap
    assert set(m.definition.identifier for m in snap.metrics) == set(METRIC_DEFINITIONS)
    with pytest.raises(TypeError):
        METRIC_DEFINITIONS["invented"] = METRIC_DEFINITIONS["ticks"]
    with pytest.raises(ValidationError):
        snap.identity.role = RunRole.FINAL_OOS
    reachable = {
        Availability.AVAILABLE: snap.metric("ticks"),
        Availability.UNAVAILABLE: snapshot(raw_report(extra={"Ticks:": None})).metric("ticks"),
        Availability.INCONCLUSIVE: snapshot(raw_report(extra={"Ticks:": "nan"})).metric("ticks"),
        Availability.NOT_APPLICABLE: MetricValue(definition=METRIC_DEFINITIONS["ticks"],
                                               status=Availability.NOT_APPLICABLE,
                                               reason="synthetic_not_applicable"),
    }
    assert set(reachable) == set(Availability)
    for state, value in reachable.items():
        assert value.status is state
        assert json.loads(value.model_dump_json())["status"] == state


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, 1.5, -1])
def test_count_boundary_refuses_invalid_values(value: object) -> None:
    with pytest.raises(ValidationError):
        MetricValue(definition=METRIC_DEFINITIONS["completed_trade_count"], value=value,
                    status=Availability.AVAILABLE, reason="synthetic_invalid")


DOMAIN_INVALID_VALUES = (
    ("equity_drawdown_absolute_amount", -15.0),
    ("balance_drawdown_maximal_amount", -80.0),
    ("balance_drawdown_maximal_percent", -2.0),
    ("balance_drawdown_relative_amount", -40.0),
    ("balance_drawdown_relative_percent", -4.0),
    ("equity_drawdown_maximal_amount", -120.0),
    ("equity_drawdown_maximal_percent", -3.0),
    ("equity_drawdown_relative_amount", -60.0),
    ("equity_drawdown_relative_percent", -8.0),
    ("history_quality_percent", 101.0),
    ("history_quality_percent", -0.1),
    ("native_total_trades", -1),
    ("native_total_trades", 1.5),
    ("native_total_trades", True),
    ("native_total_deals", -1),
    ("bars", 2.5),
    ("ticks", True),
    ("completed_trade_count", -1),
    ("completed_trade_count", 2.5),
    ("initial_deposit", float("nan")),
    ("initial_deposit", float("inf")),
    ("initial_deposit", float("-inf")),
    ("equity_drawdown_absolute_amount", float("nan")),
    ("history_quality_percent", float("inf")),
)


@pytest.mark.parametrize("identifier,value", DOMAIN_INVALID_VALUES)
def test_metric_domain_refuses_invalid_values_at_construction(
        identifier: str, value: object) -> None:
    with pytest.raises(ValidationError):
        MetricValue(definition=METRIC_DEFINITIONS[identifier], value=value,
                    status=Availability.AVAILABLE, reason="synthetic_invalid")


@pytest.mark.parametrize("identifier,value", DOMAIN_INVALID_VALUES)
def test_metric_domain_refuses_invalid_values_at_json_boundary(
        identifier: str, value: object) -> None:
    with pytest.raises(ValidationError):
        MetricValue.model_validate_json(metric_json(identifier, value))


@pytest.mark.parametrize("identifier,value", (
    ("equity_drawdown_absolute_amount", 0.0),
    ("balance_drawdown_maximal_percent", 0.0),
    ("equity_drawdown_relative_percent", 125.0),
    ("equity_drawdown_maximal_percent", 125.0),
    ("history_quality_percent", 0.0),
    ("history_quality_percent", 100.0),
    ("completed_trade_count", 0),
    ("initial_deposit", -500.0),
))
def test_metric_domain_allows_zero_uncapped_drawdown_and_signed_economics(
        identifier: str, value: object) -> None:
    # Scoped to the metric's own domain: a negative drawdown MAGNITUDE is impossible
    # by definition, while a drawdown percentage above 100 and a signed
    # account-level figure are not what this rule refuses.
    direct = MetricValue(definition=METRIC_DEFINITIONS[identifier], value=value,
                         status=Availability.AVAILABLE, reason="synthetic_valid")
    assert MetricValue.model_validate_json(direct.model_dump_json()) == direct


def test_metric_domain_preserves_null_and_reason_on_json_read_back() -> None:
    metric = MetricValue(definition=METRIC_DEFINITIONS["equity_drawdown_absolute_amount"],
                         status=Availability.INCONCLUSIVE, reason="native_label_invalid")
    restored = MetricValue.model_validate_json(metric.model_dump_json())
    assert restored == metric and restored.value is None
    assert restored.reason == "native_label_invalid"


def test_snapshot_json_boundary_refuses_a_tampered_available_value() -> None:
    original = snapshot()
    document = json.loads(original.to_json())
    assert BacktestSnapshot.model_validate_json(json.dumps(document)) == original
    tampered = json.loads(json.dumps(document))
    for metric in tampered["metrics"]:
        if metric["definition"]["identifier"] == "equity_drawdown_absolute_amount":
            metric["value"] = -15.0
    with pytest.raises(ValidationError):
        BacktestSnapshot.model_validate_json(json.dumps(tampered))


def test_contract_rejects_unavailable_values_missing_sources_and_unversioned_shapes() -> None:
    with pytest.raises(ValidationError):
        EvidenceFact(value=4)
    with pytest.raises(ValidationError):
        EvidenceFact(value=4, status=Availability.AVAILABLE)
    with pytest.raises(ValidationError):
        identity(schema_version=2)
    with pytest.raises(ValidationError):
        build_snapshot(raw_report(), identity=identity(), created_at=START,
                       evidence_locator="synthetic-report")
    with pytest.raises(ValidationError):
        LifecycleCounts(status=Availability.INCONCLUSIVE, reason="unknown", completed=0)
    for text in ('{"a":NaN}', '{"a":[Infinity]}', '[]'):
        with pytest.raises(ValidationError):
            RunContext(parameters_json=EvidenceFact(
                value=text, status=Availability.AVAILABLE,
                reason="synthetic_invalid", source_ref="fixture"))


def test_gain_loss_zero_optional_fields_do_not_recalculate_legacy_economics() -> None:
    for net, gross, loss in (("12", "12", "0"), ("-12", "0", "-12"), ("0", "0", "0")):
        raw = raw_report(required={"Total Net Profit:": net, "Gross Profit:": gross,
                                   "Gross Loss:": loss})
        parsed = parse_report_bytes(raw)
        before = asdict(parsed)
        snapshot(raw)
        assert asdict(parsed) == before
        assert parsed.metrics.total_net_profit == float(net)
        assert parsed.metrics.profit_factor == 0  # untouched native convention, not recomputed


def test_legacy_dataclass_shape_payload_and_hash_pins_survive_extension() -> None:
    raw = FIXTURE.read_bytes()
    parsed = parse_report_bytes(raw)
    binding = StrategyBinding("synthetic-compat", 1, 123, "EURUSD", "H1")
    payload = json.dumps(_report_payload(parsed), sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(payload.encode()).hexdigest() == (
        "51307ee09eaebb1a83601d092adf2d324c1dd12d5147e15420eb378d2409e550")
    assert run_hash(parsed, binding) == (
        "7e80fce6f823e3cb9b16e4283a7d8ffbebadf8154d83dcb2b5ef73749837270a")
    assert {f.name for f in fields(BacktestMetrics)} == set(REQUIRED_NAME_MAPPING)
    assert len(fields(NativeDeal)) == 13
    assert len(fields(PerformanceSummary)) == 19
    before = asdict(parsed)
    snapshot(raw)
    assert asdict(parsed) == before
    assert json.dumps(_report_payload(parsed), sort_keys=True, separators=(",", ":")) == payload
    # Raw optional additions distinguish the extension, never legacy identity.
    other = raw.decode("utf-16").replace("6.78 (0.07%)", "123.00 (1.23%)").encode("utf-16")
    assert run_hash(parse_report_bytes(other), binding) == run_hash(parsed, binding)
    assert _report_payload(parse_report_bytes(other)) == _report_payload(parsed)
    assert snapshot(other).report_sha256 != snapshot(raw).report_sha256


REQUIRED_NAME_MAPPING = {
    "total_net_profit", "gross_profit", "gross_loss", "profit_factor", "expected_payoff",
    "total_trades", "max_drawdown", "max_drawdown_percent", "total_deals",
}


def test_native_drawdown_above_deposit_preserves_percent_above_100() -> None:
    snap = snapshot(raw_report(extra={"Equity Drawdown Relative:": "125% (12 500.00)"}))
    assert snap.metric("equity_drawdown_relative_percent").value == 125
    assert snap.metric("equity_drawdown_relative_amount").value == 12500


def test_registry_explicit_curve_economics_population_and_unknown_units() -> None:
    snap = snapshot()
    count = snap.metric("completed_trade_count")
    assert count.definition.economics_basis == "not_applicable"
    assert count.definition.count_basis == "completed_round_trip"
    assert count.sample_basis == "source_deal_rows" and count.sample_size == 0
    assert snap.metric("equity_drawdown_relative_percent").definition.curve_basis == "equity"
    assert snap.metric("balance_drawdown_relative_percent").definition.curve_basis == "balance"
    assert snap.metric("initial_deposit").definition.economics_basis == "native_account_convention"
    with pytest.raises(ValidationError):
        MetricValue(definition=METRIC_DEFINITIONS["ticks"].model_copy(update={"unit": "ratio"}),
                    status=Availability.UNAVAILABLE, reason="unknown_definition")
    with pytest.raises(ValidationError):
        MetricValue(definition=METRIC_DEFINITIONS["ticks"], sample_size=3,
                    status=Availability.UNAVAILABLE, reason="unknown_population")


def test_domain_classification_is_derived_from_each_definition() -> None:
    for identifier, definition in METRIC_DEFINITIONS.items():
        domain = metric_value_domain(definition)
        if definition.unit == "count":
            assert domain is MetricDomain.COUNT, identifier
        elif "drawdown" in identifier:
            assert domain is MetricDomain.MAGNITUDE, identifier
    bounded = {identifier for identifier, definition in METRIC_DEFINITIONS.items()
               if metric_value_domain(definition) is MetricDomain.PERCENT_0_100}
    assert bounded == {"history_quality_percent"}
    magnitudes = {identifier for identifier, definition in METRIC_DEFINITIONS.items()
                  if metric_value_domain(definition) is MetricDomain.MAGNITUDE}
    assert magnitudes and all("drawdown" in identifier for identifier in magnitudes)
    assert metric_value_domain(METRIC_DEFINITIONS["initial_deposit"]) is MetricDomain.SIGNED


def test_pure_read_contract_does_not_load_parser_reporting_or_tester() -> None:
    root = Path(__file__).resolve().parents[2]
    code = (
        "import json,sys; from pathlib import Path; "
        "import rtb.backtest_snapshot_contract as c; "
        "assert not any(n.startswith(('rtb.tester','rtb.reporting','rtb.storage')) "
        "for n in sys.modules); assert 'rtb.native_report' not in sys.modules; "
        "print(json.dumps({'path':str(Path(c.__file__).resolve())}))"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=root,
                            text=True, capture_output=True, check=True)
    assert Path(json.loads(result.stdout)["path"]) == (
        root / "backend/src/rtb/backtest_snapshot_contract.py")


def test_coherent_source_fixture_and_test_roots() -> None:
    root = Path(__file__).resolve().parents[2]
    assert Path(extension.__file__).resolve() == root / "backend/src/rtb/backtest_snapshot.py"
    assert FIXTURE.resolve().is_relative_to(root / "backend/tests")
    for name, module in list(sys.modules.items()):
        if name == "rtb" or name.startswith("rtb."):
            assert Path(module.__file__).resolve().is_relative_to(root / "backend/src/rtb")


# --------------------------------------------------------------------------- #
# Rich, reused derivations (unit U2)
# --------------------------------------------------------------------------- #


def rich(raw: bytes | None = None, *, cost_model: object | None = None) -> object:
    from rtb.backtest_snapshot_analysis import build_rich_analysis

    retained = raw if raw is not None else raw_report((deal(2, "in"), deal(3, "out")))
    built = snapshot(retained)
    return build_rich_analysis(
        parse_report_bytes(retained), snapshot=built,
        identity=RunIdentity(symbol="EURUSD", period="H1", window_from="2024-01-01",
                             window_to="2024-03-01"),
        declared_cost_model=cost_model,
    )


def test_rich_metric_domains_are_derived_from_each_definition() -> None:
    from rtb.backtest_snapshot_contract import RICH_METRIC_DEFINITIONS, RichUnit, rich_metric_domain

    assert RICH_METRIC_DEFINITIONS
    for identifier, definition in RICH_METRIC_DEFINITIONS.items():
        domain = rich_metric_domain(definition)
        if definition.unit is RichUnit.COUNT:
            assert domain is MetricDomain.COUNT, identifier
        elif definition.unit is RichUnit.DAYS:
            assert domain is MetricDomain.MAGNITUDE, identifier
        elif definition.basis == "bounded_percentage":
            assert domain is MetricDomain.PERCENT_0_100, identifier
    # A payoff below zero demands a breakeven hit rate ABOVE 100%, and a Wald bound
    # can fall outside 0..100; neither is a bounded percentage by definition.
    unbounded = (
        "breakeven_win_rate_percent", "significance_confidence_low_percent",
        "significance_confidence_high_percent", "significance_margin_percentage_points",
    )
    for identifier in unbounded:
        assert rich_metric_domain(RICH_METRIC_DEFINITIONS[identifier]) in {
            MetricDomain.MAGNITUDE, MetricDomain.SIGNED,
        }, identifier
    assert rich_metric_domain(RICH_METRIC_DEFINITIONS["win_rate_percent"]) is (
        MetricDomain.PERCENT_0_100
    )
    assert rich_metric_domain(RICH_METRIC_DEFINITIONS["profit_factor"]) is MetricDomain.MAGNITUDE


def test_rich_metric_domains_refuse_invalid_values_at_both_boundaries() -> None:
    from rtb.backtest_snapshot_contract import RICH_METRIC_DEFINITIONS, RichMetric

    cases = (
        ("paired_sample_count", -1), ("paired_sample_count", 1.5), ("paired_sample_count", True),
        ("max_stagnation_days", -1.0), ("win_rate_percent", 101.0), ("win_rate_percent", -0.1),
        ("profit_factor", -0.5), ("net_profit", float("nan")), ("average_hold_days", float("inf")),
    )
    for identifier, value in cases:
        with pytest.raises(ValidationError):
            RichMetric(definition=RICH_METRIC_DEFINITIONS[identifier], value=value,
                       status=Availability.AVAILABLE, reason="synthetic_invalid")
    for identifier, value in (("win_rate_percent", 0.0), ("net_profit", -25.0),
                              ("breakeven_win_rate_percent", 200.0), ("paired_sample_count", 0)):
        valid = RichMetric(definition=RICH_METRIC_DEFINITIONS[identifier], value=value,
                           status=Availability.AVAILABLE, reason="synthetic_valid")
        assert RichMetric.model_validate_json(valid.model_dump_json()) == valid


def test_rich_analysis_requires_every_metric_once_and_a_bound_snapshot() -> None:
    from rtb.backtest_snapshot_contract import (
        RICH_METRIC_DEFINITIONS,
        RichAnalysis,
        snapshot_content_sha256,
    )

    analysis = rich()
    assert {metric.definition.identifier for metric in analysis.metrics} == set(
        RICH_METRIC_DEFINITIONS
    )
    assert len(analysis.metrics) == len(RICH_METRIC_DEFINITIONS)
    assert analysis.snapshot_content_sha256 == snapshot_content_sha256(
        snapshot(raw_report((deal(2, "in"), deal(3, "out"))))
    )
    document = json.loads(analysis.to_json())
    document["metrics"] = document["metrics"][:-1]
    with pytest.raises(ValidationError):
        RichAnalysis.model_validate_json(json.dumps(document))
    duplicate = json.loads(analysis.to_json())
    duplicate["metrics"].append(duplicate["metrics"][0])
    with pytest.raises(ValidationError):
        RichAnalysis.model_validate_json(json.dumps(duplicate))


def test_rich_analysis_is_finite_and_json_stable() -> None:
    from rtb.backtest_snapshot_contract import RichAnalysis, rich_content_sha256

    analysis = rich()
    text = analysis.to_json()
    assert "NaN" not in text and "Infinity" not in text
    assert RichAnalysis.model_validate_json(text) == analysis
    assert rich_content_sha256(analysis) == rich_content_sha256(
        RichAnalysis.model_validate_json(text)
    )


def test_reused_values_agree_with_the_existing_summary_and_keep_their_denominators() -> None:
    from rtb.tester.performance import summarize_backtest_report

    raw = raw_report((deal(2, "in"), deal(3, "out", 0.4), deal(4, "out", 0.6)))
    summary = summarize_backtest_report(parse_report_bytes(raw))
    analysis = rich(raw)
    for identifier, expected in (
        ("net_profit", summary.net_profit),
        ("gross_profit", summary.gross_profit),
        ("gross_loss", summary.gross_loss),
        ("profit_factor", summary.profit_factor),
        ("expected_payoff", summary.expected_payoff),
        ("return_to_max_drawdown", summary.return_to_max_drawdown),
        ("final_balance", summary.final_balance),
        ("max_stagnation_days", summary.max_stagnation_days),
        ("trade_count", summary.trade_count),
        ("win_rate_percent", summary.win_rate_percent),
        ("average_win", summary.average_win),
        ("average_loss", summary.average_loss),
    ):
        metric = analysis.metric(identifier)
        if expected is None:
            assert metric.status is not Availability.AVAILABLE, identifier
        else:
            assert metric.value == pytest.approx(expected), identifier
    # Two closing deals and two paired slices, on DIFFERENT bases and never rebased.
    assert analysis.metric("trade_count").value == 2
    assert analysis.metric("trade_count").sample_basis == "closing_deal_rows"
    assert analysis.metric("paired_sample_count").value == 2
    assert analysis.metric("paired_sample_count").sample_basis == "paired_net_slices"
    assert analysis.metric("win_rate_percent").definition.basis == "bounded_percentage"
    assert analysis.metric("net_win_rate_percent").definition.basis == "bounded_percentage"
    closing = analysis.metric("win_rate_percent").definition
    paired = analysis.metric("net_win_rate_percent").definition
    assert closing.formula_version == "performance-summary-v1"
    assert paired.formula_version == "reporting-analysis-v1"


def test_recorded_costs_are_measured_while_a_scenario_is_only_ever_declared() -> None:
    from rtb.reporting.costs import CostModel

    raw = raw_report((deal(2, "in"), deal(3, "out")))
    default = rich(raw)
    assert default.metric("recorded_cost_total").value == pytest.approx(-3.0)
    assert default.metric("recorded_commission_total").value == pytest.approx(-2.0)
    assert default.metric("recorded_swap_total").value == pytest.approx(-1.0)
    scenario = next(panel for panel in default.panels if panel.key == "declared_cost_scenario")
    assert scenario.status is Availability.NOT_APPLICABLE
    assert scenario.reason == "no_cost_model_was_declared_for_this_run"

    declared = rich(raw, cost_model=CostModel(slippage_pips_per_side=0.5, pip_value_per_lot=10.0))
    panel = next(item for item in declared.panels if item.key == "declared_cost_scenario")
    assert panel.status is Availability.AVAILABLE
    reported = next(row for row in panel.rows if row.key == "reported")
    adjusted = next(row for row in panel.rows if row.key == "declared")
    # The paired net is 10.0 profit minus BOTH legs' commission (-2.0) and swap
    # (-1.0); the declared scenario then charges 2 sides x 0.5 pips x 10 x 1.0 lot.
    assert reported.measures[0].value == pytest.approx(7.0)
    assert adjusted.measures[0].value == pytest.approx(-3.0)
    assert adjusted.measures[1].value == pytest.approx(10.0)
    assert adjusted.measures[-1].value == pytest.approx(10.0)
    flags = {flag.identifier: flag for flag in panel.flags}
    assert flags["declared_cost_model"].value is True
    assert flags["charges_survive_costs"].value is False
    assert flags["unchargeable_volume_present"].value is False


def test_panels_carry_empty_buckets_and_unavailable_states_without_fabrication() -> None:
    analysis = rich(raw_report())
    panels = {panel.key: panel for panel in analysis.panels}
    assert panels["net_result_distribution"].status is Availability.UNAVAILABLE
    assert panels["paired_net_significance"].status is Availability.UNAVAILABLE
    assert panels["sample_quality"].status is Availability.UNAVAILABLE
    assert panels["by_weekday"].status is Availability.AVAILABLE
    assert len(panels["by_weekday"].rows) == 7  # every weekday is in the domain
    assert panels["by_weekday"].reason == "domain_buckets_including_empty_ones"
    notes = analysis.notes
    assert any("gross profit column" in note for note in notes)
    assert any("floating equity" in note for note in notes)
    assert any("never inferred" in note for note in notes)


def test_snapshot_content_digest_ignores_only_the_creation_timestamp() -> None:
    from rtb.backtest_snapshot_contract import snapshot_content_sha256

    deals = (deal(2, "in"), deal(3, "out"))
    base = snapshot(raw_report(deals))
    later = build_snapshot(raw_report(deals), identity=identity(),
                           created_at=NOW + timedelta(hours=1),
                           evidence_locator="synthetic-retained-report")
    assert snapshot_content_sha256(base) == snapshot_content_sha256(later)
    other = build_snapshot(raw_report(deals), identity=identity(attempt_identity="attempt-2"),
                           created_at=NOW, evidence_locator="synthetic-retained-report")
    assert snapshot_content_sha256(other) != snapshot_content_sha256(base)


def test_analysis_fails_closed_when_the_bytes_and_the_report_disagree() -> None:
    from rtb.backtest_snapshot_contract import RunRole, SnapshotIdentity
    from rtb.storage.backtest_snapshot_service import build_snapshot_write
    from rtb.storage.backtest_snapshots import SnapshotEvidenceError

    raw = raw_report((deal(2, "in"), deal(3, "out")))
    report = parse_report_bytes(raw)
    other = parse_report_bytes(raw_report(
        (deal(2, "in"), deal(3, "out")),
        extra={"Balance Drawdown Maximal:": "10.00 (1.00%)"},
    ))
    identity_of_run = SnapshotIdentity(candidate_id="candidate-x", run_identity="run-x",
                                      stage="in-sample", role=RunRole.INITIAL_IS)
    with pytest.raises(SnapshotEvidenceError):
        build_snapshot_write(
            raw, other, identity=identity_of_run,
            run_identity=RunIdentity(symbol="EURUSD", period="H1"),
            created_at=NOW, evidence_locator="synthetic-retained-report",
        )
    assert build_snapshot_write(
        raw, report, identity=identity_of_run,
        run_identity=RunIdentity(symbol="EURUSD", period="H1"),
        created_at=NOW, evidence_locator="synthetic-retained-report",
    ).raw_report == raw


def test_rich_metric_sample_populations_have_complete_registry_coverage() -> None:
    """Every DECLARED population is classified, reported, and actually reachable.

    Three claims, all derived from the versioned registry instead of a hand-kept
    list, because the defect this pins was a hand-kept list: the classifier looked
    for the whole-sample paired basis only, so `average_net_win`/
    `average_net_loss` (populations `winning_paired_net_slices` /
    `losing_paired_net_slices`) and the two closing-deal subsets were reported as
    `not_applicable` even when their counts were perfectly derivable.

    1. The registry must be able to CLASSIFY each population it declares; a basis
       nothing classifies is the silent-fallthrough shape, so the guard is required
       to exist and to refuse an invented basis.
    2. Every non-`not_applicable` population must actually be REPORTED as some
       metric's `sample_basis` -- a declared population that never appears is a
       population nothing computes.
    3. Each reported size must equal the size of the SAME series the averages were
       measured over: closing-deal gross profits for the closing populations and
       paired net slices for the paired ones, with a zero result EXCLUDED from the
       win/loss subsets and KEPT in the all-sample denominator.
    """
    import rtb.backtest_snapshot_contract as contract
    from rtb.reporting.sink import analyze_backtest_report
    from rtb.tester.performance import _is_closing, summarize_backtest_report

    # (1) The registry-level guard, required to exist before it is exercised.
    population_guard = getattr(contract, "rich_metric_population", None)
    assert population_guard is not None, (
        "the versioned registry must classify every declared sample population"
    )
    contract.validate_rich_populations()
    declared = {
        definition.count_basis for definition in contract.RICH_METRIC_DEFINITIONS.values()
    }
    assert declared <= contract.SAMPLE_POPULATIONS
    assert contract.PAIRED_ATTRIBUTION_POPULATIONS <= contract.SAMPLE_POPULATIONS
    with pytest.raises(ValueError):
        population_guard(contract.RICH_METRIC_DEFINITIONS["net_profit"].model_copy(
            update={"count_basis": "invented_population"}))

    cases = {
        "gain_only": (deal(2, "in"), deal(3, "out")),
        "loss_only": (deal(2, "in"), deal(3, "out", profit=-5.0)),
        "net_scratch": (deal(2, "in"), deal(3, "out", profit=3.0)),
        "closing_scratch": (deal(2, "in"), deal(3, "out", profit=0.0)),
        "mixed": (
            deal(2, "in"), deal(3, "out"),
            deal(4, "in"), deal(5, "out", profit=-5.0),
            deal(6, "in"), deal(7, "out", profit=3.0),
        ),
        "no_trades": (),
    }
    identity = RunIdentity(window_from="2024-01-01", window_to="2024-03-01")
    for name, deals in cases.items():
        raw = raw_report(deals)
        report = parse_report_bytes(raw)
        analysis = analyze_backtest_report(report, identity)
        summary = summarize_backtest_report(report)
        # The closing series is the SUMMARY's own series, checked by its own
        # `trade_count` contract rather than re-derived here.
        closing_profits = [item.profit for item in report.deals if _is_closing(item)]
        assert len(closing_profits) == summary.trade_count
        paired_nets = [trade.net for trade in analysis.trades]
        sizes = {
            "closing_deal_rows": len(closing_profits),
            "winning_closing_deal_rows": sum(1 for p in closing_profits if p > 0.0),
            "losing_closing_deal_rows": sum(1 for p in closing_profits if p < 0.0),
            "reported_deal_rows": report.metrics.total_deals,
            "paired_net_slices": len(paired_nets),
            "winning_paired_net_slices": sum(1 for n in paired_nets if n > 0.0),
            "losing_paired_net_slices": sum(1 for n in paired_nets if n < 0.0),
            "completed_operation": snapshot(raw).metric("completed_trade_count").value,
        }
        built = rich(raw)
        # (2) Every declared real population is reported by some metric.
        real_populations = {basis for basis in declared if basis != "not_applicable"}
        reported = {metric.sample_basis for metric in built.metrics}
        assert real_populations <= reported, (name, sorted(real_populations - reported))
        for definition in contract.RICH_METRIC_DEFINITIONS.values():
            metric = built.metric(definition.identifier)
            basis = population_guard(definition)
            expected = sizes.get(basis)
            if basis == "not_applicable":
                assert metric.sample_size is None, (name, definition.identifier)
                assert metric.sample_basis == "not_applicable", (name, definition.identifier)
                continue
            assert metric.sample_basis == basis, (name, definition.identifier)
            if expected is None:
                assert metric.sample_size is None, (name, definition.identifier)
                continue
            # (3) The reported size IS the size of the series the value came from.
            assert metric.sample_size == expected, (name, definition.identifier, basis)
        # Zeros split the two bases in opposite directions, measured not assumed.
        if name == "net_scratch":
            assert paired_nets == [0.0]
            assert sizes["paired_net_slices"] == 1
            assert sizes["winning_paired_net_slices"] == 0
            assert sizes["losing_paired_net_slices"] == 0
            assert built.metric("average_net_win").sample_size == 0
            assert built.metric("average_net_win").status is not Availability.AVAILABLE
        if name == "closing_scratch":
            assert closing_profits == [0.0]
            assert sizes["closing_deal_rows"] == 1
            assert sizes["winning_closing_deal_rows"] == 0
            assert sizes["losing_closing_deal_rows"] == 0
            assert built.metric("average_win").sample_size == 0
            # The two bases are genuinely different: a zero GROSS closing deal is
            # still a LOSING net slice once both legs' costs are charged.
            assert sizes["losing_paired_net_slices"] == 1
        if name == "gain_only":
            assert sizes["losing_closing_deal_rows"] == 0
            assert sizes["losing_paired_net_slices"] == 0
            assert built.metric("average_loss").sample_size == 0
        if name == "loss_only":
            assert sizes["winning_closing_deal_rows"] == 0
            assert sizes["winning_paired_net_slices"] == 0
            assert built.metric("average_win").sample_size == 0


# --------------------------------------------------------------------------- #
# The orphan pass's classification dependency (unit U2 correction)
# --------------------------------------------------------------------------- #


def test_orphan_classification_dependency_is_declared_from_the_registry() -> None:
    """The dependent set is DERIVED, and the declaration covers the family.

    `rtb.reporting.integrity` can carry back exactly two things about an orphan
    pass that could not classify: `orphan_unavailable_kind` (the precise cause) and
    numbers that only mean "nothing was marked". The set of metrics whose MEANING
    depends on that classification therefore has to be declared where the
    definitions live rather than hand-listed at the copy site -- which is how the
    paired-attribution defect this same registry already fixed came back once.

    The four independently readable entries are named and justified in the
    contract; everything else in the integrity family is dependent, so a newly
    registered integrity derivation fails CLOSED instead of publishing a number
    nothing classified.
    """
    import rtb.backtest_snapshot_contract as contract
    from rtb.backtest_snapshot_analysis import depends_on_orphan_classification

    contract.validate_orphan_classification()
    family = contract.orphan_classification_family()
    independent = contract.ORPHAN_CLASSIFICATION_INDEPENDENT_IDENTIFIERS
    dependent = family - independent

    assert independent == {
        "ambiguous_deal_count", "concurrent_same_side_closes",
        "nominal_exposure_percent", "measured_window_days",
    }
    assert dependent == {
        "orphan_count", "orphan_days", "orphan_threshold_days",
        "orphan_threshold_median_days", "net_attributed_to_orphans",
        "net_excluding_orphans", "real_exposure_percent",
    }
    for identifier in sorted(dependent):
        assert depends_on_orphan_classification(identifier) is True, identifier
    for identifier in sorted(independent):
        assert depends_on_orphan_classification(identifier) is False, identifier
    # Metrics outside the integrity family are never drawn into it, whatever their
    # population basis happens to be.
    for identifier in ("net_profit", "paired_sample_count", "average_hold_days",
                       "largest_win", "win_rate_percent"):
        assert depends_on_orphan_classification(identifier) is False, identifier
    # The findings are measured over the population the classifier reasons about
    # -- one row per closing slice -- and the declaration is checked against the
    # registry rather than restated here.
    assert contract.ORPHAN_CLASSIFICATION_FINDINGS <= dependent
    assert contract.ORPHAN_CLASSIFICATION_POPULATION == "paired_net_slices"
    assert contract.ORPHAN_CLASSIFICATION_POPULATION in contract.PAIRED_ATTRIBUTION_POPULATIONS
    for identifier in sorted(contract.ORPHAN_CLASSIFICATION_FINDINGS):
        definition = contract.RICH_METRIC_DEFINITIONS[identifier]
        assert contract.rich_metric_population(definition) == "paired_net_slices", identifier
        assert "slice" in definition.meaning.casefold(), identifier


def test_the_orphan_findings_population_declaration_refuses_a_relabeled_metric(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The population claim is ENFORCED, so the label cannot drift back to prose.

    `orphan_count`/`orphan_days`/`net_attributed_to_orphans` were once declared over
    `completed_operation`, a population that counts provable full lifecycles once --
    so one entry with two partial exits read as one slice's worth of denominator
    while the classifier had measured two. The declaration is now derived from the
    registry and checked, and this test proves the check is LIVE by re-labeling a
    finding and requiring the refusal.
    """
    from types import MappingProxyType

    import rtb.backtest_snapshot_contract as contract

    contract.validate_orphan_classification()
    relabeled = dict(contract.RICH_METRIC_DEFINITIONS)
    relabeled["orphan_count"] = relabeled["orphan_count"].model_copy(
        update={"count_basis": "completed_operation"}
    )
    monkeypatch.setattr(contract, "RICH_METRIC_DEFINITIONS", MappingProxyType(relabeled))
    with pytest.raises(ValueError, match="orphan findings are not declared over the population"):
        contract.validate_orphan_classification()


def test_the_declared_reason_carries_the_classifiers_own_key() -> None:
    from rtb.backtest_snapshot_contract import orphan_unavailable_reason

    assert orphan_unavailable_reason("too_few_trades").endswith("too_few_trades")
    assert orphan_unavailable_reason("too_few_trades") != (
        orphan_unavailable_reason("degenerate_median")
    )


def test_a_refused_orphan_pass_is_unavailable_while_a_declared_bound_measures() -> None:
    """The same run, with and without the caller's own declared maximum hold."""
    from rtb.backtest_snapshot_analysis import build_rich_analysis
    from rtb.reporting.integrity import OrphanPolicy

    raw = raw_report((deal(2, "in"), deal(3, "out")))
    refused = rich(raw)
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans",
                       "net_excluding_orphans", "real_exposure_percent"):
        metric = refused.metric(identifier)
        assert metric.status is Availability.UNAVAILABLE, identifier
        assert metric.value is None, identifier
        assert metric.reason == "orphan_classification_unavailable:too_few_trades", identifier
    # The independent pair keeps its measurement either way, which is what makes
    # the degradation specific rather than a blanket suppression.
    assert refused.metric("nominal_exposure_percent").status is Availability.AVAILABLE
    assert refused.metric("measured_window_days").status is Availability.AVAILABLE

    declared = build_rich_analysis(
        parse_report_bytes(raw), snapshot=snapshot(raw),
        identity=RunIdentity(symbol="EURUSD", period="H1", window_from="2024-01-01",
                             window_to="2024-03-01"),
        orphan_policy=OrphanPolicy.declared(10.0),
    )
    # A declared bound classifies the sample, so this zero IS a measurement -- the
    # claim the refusal above must never be allowed to overwrite.
    assert declared.metric("orphan_count").status is Availability.AVAILABLE
    assert declared.metric("orphan_count").value == 0
    assert declared.metric("orphan_days").value == 0.0


def test_one_two_slice_lifecycle_keeps_every_population_and_its_costs_apart() -> None:
    """ONE operation, TWO closing slices, THREE deal rows -- three populations.

    The B2 correction, at the derivation level: the orphan findings are measured
    over the PAIRED rows the classifier actually reasons about, one per closing
    slice, never over the completed-operation headline. Duration and net stay
    attributed to the SLICE, both legs' costs are charged once across the pair, and
    the same entry with one full exit still counts as exactly one operation.
    """
    from rtb.reporting.sink import analyze_backtest_report

    raw = raw_report((deal(2, "in"), deal(3, "out", .4), deal(4, "out", .6)))
    report = parse_report_bytes(raw)
    analysis = analyze_backtest_report(
        report,
        RunIdentity(symbol="EURUSD", period="H1", window_from="2024-01-01",
                    window_to="2024-03-01"),
    )
    slices = analysis.trades
    pairing = pair_report_deals(report)
    built = rich(raw)
    snap = snapshot(raw)

    # One lifecycle, two slices, three deal rows.
    assert snap.metric("completed_trade_count").value == 1
    assert snap.metric("paired_slice_count").value == 2
    assert snap.metric("native_total_deals").value == 3
    assert len(slices) == len(pairing.trades) == 2
    # The TARGET is exactly this lifecycle: one opening volume, closed by both
    # slices together, and never counted twice.
    assert {t.entry_deal_ticket for t in pairing.trades} == {2}
    assert sum(t.volume for t in pairing.trades) == pytest.approx(1.0)
    assert {t.exit_deal_ticket for t in pairing.trades} == {3, 4}

    # The orphan findings and the paired statistics share ONE declared population,
    # and its size is the number of slices rather than the number of operations.
    for identifier in ("paired_sample_count", "paired_win_count", "average_hold_days",
                       "net_attributed_to_orphans", "net_excluding_orphans",
                       "real_exposure_percent"):
        metric = built.metric(identifier)
        assert metric.definition.count_basis == "paired_net_slices", identifier
        assert metric.sample_basis == "paired_net_slices", identifier
        assert metric.sample_size == 2, identifier
    assert built.metric("paired_sample_count").value == 2
    assert snap.metric("completed_trade_count").definition.basis == "completed_round_trip"
    # The closing-deal population is rebased onto neither of the other two.
    assert built.metric("trade_count").sample_basis == "closing_deal_rows"
    assert built.metric("win_rate_percent").sample_size == 2

    # Costs land ONCE per leg: the entry's own commission is prorated across the
    # two slices, so the pair totals the THREE legs' recorded costs, not four.
    legs = [item for item in report.deals if item.type.strip().casefold() != "balance"]
    assert len(legs) == 3
    assert built.metric("recorded_commission_total").value == pytest.approx(
        sum(item.commission for item in legs)
    )
    assert built.metric("recorded_swap_total").value == pytest.approx(
        sum(item.swap for item in legs)
    )
    assert built.metric("recorded_cost_total").value == pytest.approx(
        sum(item.commission + item.swap for item in legs)
    )
    assert built.metric("recorded_commission_total").value == pytest.approx(
        sum(trade.commission for trade in slices)
    )

    # Duration is the SLICE's, and its denominator is stated rather than assumed.
    holds = [trade.hold_days for trade in slices]
    assert built.metric("average_hold_days").value == pytest.approx(
        sum(holds) / len(holds)
    )
    assert built.metric("average_hold_days").sample_size == 2
    assert built.metric("average_hold_days").definition.basis == "nonnegative_days"
    # Currency travels with an amount and only with an amount.
    assert built.metric("net_attributed_to_orphans").currency == snap.currency.value
    assert built.metric("average_hold_days").currency is None


def test_one_lifecycle_can_contribute_two_marked_orphans_on_the_classification_sample() -> None:
    """The POSITIVE case: TWO marked orphans from ONE completed operation.

    The zero-orphan fixture above proves an available zero; this one proves the
    opposite direction with the classifier UNCHANGED. One opening is partially closed
    twice, 20 and 40 days later, while nine ordinary one-hour controls keep the sample
    above the robust fallback's own minimum. The fallback therefore resolves its
    threshold from the sample's own median hold -- five hours -- and both target
    slices exceed it while no control does.

    Three quantities a reader has to be able to tell apart:

    * the CLASSIFICATION SAMPLE is every paired slice (11), which is the population
      the findings report;
    * the CLASSIFIED SUBSET is the marked findings (2), which is what `orphan_count`
      counts -- a slice can be eligible for classification without being marked;
    * `orphan_days` SUMS each marked slice's own hold (20 + 40 = 60 days) because the
      two slices are NESTED in calendar time; the lifecycle's calendar span is 40
      days, and the registered meaning says "per slice, not a calendar union" so the
      number can never be read as that spans.
    """
    from rtb.backtest_snapshot_contract import RichUnit
    from rtb.reporting.sink import analyze_backtest_report

    raw = raw_report(two_orphan_target())
    report = parse_report_bytes(raw)
    analysis = analyze_backtest_report(
        report,
        RunIdentity(symbol="EURUSD", period="H1", window_from="2024-01-01",
                    window_to="2024-03-01"),
    )
    pairing = pair_report_deals(report)
    built = rich(raw)
    snap = snapshot(raw)

    # The premise, asserted rather than assumed: ONE target opening, closed by TWO
    # slices, and the pairing attributed every deal.
    target = [trade for trade in pairing.trades if trade.entry_deal_ticket == 2]
    assert pairing.pairing_ok is True
    assert len(target) == len(pairing.trades) - ORPHAN_CONTROL_COUNT == 2
    assert sum(trade.volume for trade in target) == pytest.approx(1.0)
    assert {trade.exit_deal_ticket for trade in target} == {3, 4}

    # The classifier's own decision: exactly the two TARGET slices are marked, and it
    # marked them against a threshold it derived from the sample itself.
    threshold = analysis.integrity.orphan_threshold_days
    assert analysis.integrity.orphan_unavailable_kind is None
    assert threshold == pytest.approx(5.0 * 1.0 / 24.0)
    marked = [trade for trade in analysis.trades if trade.is_orphan]
    assert sorted(round(trade.hold_days, 6) for trade in marked) == [20.0, 40.0]
    assert len(marked) == len(target) == 2
    assert sum(1 for trade in analysis.trades if not trade.is_orphan) == ORPHAN_CONTROL_COUNT
    assert all(trade.hold_days > threshold for trade in marked)

    # ONE lifecycle for the target, TWO slices -- and the counts stay distinct.
    assert snap.metric("completed_trade_count").value == 10
    assert snap.metric("paired_slice_count").value == 11
    assert snap.metric("native_total_deals").value == 21

    # The CLASSIFICATION SAMPLE is the population; the findings are a subset of it.
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans"):
        metric = built.metric(identifier)
        assert metric.sample_basis == "paired_net_slices", identifier
        assert metric.sample_size == 11, identifier
    assert built.metric("paired_sample_count").value == 11
    assert built.metric("orphan_count").value == 2
    assert built.metric("orphan_count").value < built.metric("paired_sample_count").value

    # Duration: the SUM of the marked slices' own holds, NOT their calendar union.
    calendar_span = (
        max(trade.exit_time for trade in marked) - min(trade.entry_time for trade in marked)
    ).total_seconds() / 86400.0
    assert calendar_span == pytest.approx(40.0)
    assert built.metric("orphan_days").value == pytest.approx(60.0)
    assert abs(built.metric("orphan_days").value - calendar_span) > 1.0
    meaning = built.metric("orphan_days").definition.meaning
    assert "per slice" in meaning and "calendar union" in meaning

    # Net and costs land ONCE per leg, the entry's own costs prorated across the pair.
    legs = [item for item in report.deals if item.type.strip().casefold() != "balance"]
    assert len(legs) == 21
    target_legs = [item for item in legs if item.deal in (2, 3, 4)]
    target_net = sum(
        item.profit + item.commission + item.swap for item in target_legs
    )
    assert built.metric("net_attributed_to_orphans").value == pytest.approx(
        sum(trade.net for trade in marked)
    )
    assert built.metric("net_attributed_to_orphans").value == pytest.approx(target_net)
    assert built.metric("net_excluding_orphans").value == pytest.approx(
        sum(trade.net for trade in analysis.trades if not trade.is_orphan)
    )
    assert built.metric("net_excluding_orphans").value == pytest.approx(63.0)
    assert built.metric("recorded_cost_total").value == pytest.approx(
        sum(item.commission + item.swap for item in legs)
    )

    # A marked slice leaves real exposure below nominal -- the pair the family exists
    # to keep visible -- and the units/currency/reasons stay their own.
    assert built.metric("real_exposure_percent").value < (
        built.metric("nominal_exposure_percent").value
    )
    assert built.metric("net_attributed_to_orphans").currency == "USD"
    assert built.metric("orphan_days").currency is None
    assert built.metric("orphan_count").currency is None
    assert built.metric("orphan_days").definition.unit is RichUnit.DAYS
    assert built.metric("orphan_count").definition.unit is RichUnit.COUNT
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans",
                       "net_excluding_orphans", "real_exposure_percent"):
        assert built.metric(identifier).reason == "reused_rtb_derivation", identifier


# --------------------------------------------------------------------------- #
# The existing 19-field summary, exposed without re-deriving anything
# --------------------------------------------------------------------------- #


def test_the_summary_section_carries_exactly_the_nineteen_summary_fields() -> None:
    """The fieldset is checked against the DATACLASS, not against a second list.

    The pure contract cannot import the analytics graph to find out what
    `PerformanceSummary` holds, so it declares the fieldset and this test keeps the
    declaration honest: a field added upstream changes
    `dataclasses.fields(PerformanceSummary)` and fails here instead of silently
    vanishing from the payload. Values are compared against the SAME summary the
    operator table reads, so the section can never become a second calculation.
    """
    from rtb.backtest_snapshot_contract import (
        BROKER_SERVER_NAIVE_CLOCK,
        SUMMARY_FIELD_SPECS,
        SUMMARY_NUMERIC_FIELDS,
        SUMMARY_TIMESTAMP_FIELDS,
        validate_summary_fields,
    )
    from rtb.tester.performance import summarize_backtest_report

    validate_summary_fields()
    summary_fields = {item.name for item in fields(PerformanceSummary)}
    declared = set(SUMMARY_NUMERIC_FIELDS) | set(SUMMARY_TIMESTAMP_FIELDS)
    assert declared == summary_fields, sorted(summary_fields ^ declared)
    assert set(SUMMARY_FIELD_SPECS) == set(SUMMARY_NUMERIC_FIELDS)
    assert not (set(SUMMARY_NUMERIC_FIELDS) & set(SUMMARY_TIMESTAMP_FIELDS))

    # The opening deposit is at 2024.01.01 00:00 and the first TRADE row two minutes
    # later, so the two ranges genuinely differ in this fixture.
    raw = raw_report((deal(2, "in"), deal(3, "out")))
    report = parse_report_bytes(raw)
    expected = summarize_backtest_report(report)
    analysis = rich(raw)

    values = {item.field: item for item in analysis.summary}
    stamps = {item.field: item for item in analysis.timestamps}
    assert set(values) == set(SUMMARY_NUMERIC_FIELDS)
    assert set(stamps) == set(SUMMARY_TIMESTAMP_FIELDS)
    for name in SUMMARY_NUMERIC_FIELDS:
        item = values[name]
        original = getattr(expected, name)
        if original is None:
            assert item.status is not Availability.AVAILABLE, name
            assert item.value is None, name
        else:
            assert item.value == pytest.approx(original), name
            assert item.status is Availability.AVAILABLE, name
        unit, population = SUMMARY_FIELD_SPECS[name]
        assert (item.unit, item.population) == (unit, population), name
        assert item.basis == "performance-summary-v1"
    for name in SUMMARY_TIMESTAMP_FIELDS:
        item = stamps[name]
        original = getattr(expected, name)
        assert item.value == original.isoformat(), name
        assert item.status is Availability.AVAILABLE, name
        assert item.clock == BROKER_SERVER_NAIVE_CLOCK, name
    # A naive broker stamp is never upgraded to UTC, and the DEPOSIT is not the
    # first trade: the two fields name different events and stay different strings.
    assert stamps["first_trade_at"].value == "2024-01-01T00:02:00"
    assert stamps["balance_series_starts_at"].value == "2024-01-01T00:00:00"
    assert "Z" not in stamps["first_trade_at"].value
    context = analysis.time_context
    assert context is not None
    assert context.clock == BROKER_SERVER_NAIVE_CLOCK
    assert (context.window_from, context.window_to) == ("2024-01-01", "2024-03-01")
    assert context.window_status is Availability.AVAILABLE
    assert context.window_reason == "dispatch_supplied_measured_window"


def test_the_summary_section_round_trips_and_is_written_as_a_whole() -> None:
    """Both sections and their clock/window context are persisted together.

    An extension written before this section existed reads back with all three
    empty and the projection reports it ABSENT -- nothing is recomputed on read. A
    payload carrying HALF the section, or timestamps without the context that says
    which clock they are on, is refused rather than completed by guesswork.
    """
    from rtb.backtest_snapshot_contract import (
        RichAnalysis,
        RichUnit,
        SummaryTimeContext,
        SummaryValue,
        validate_summary_fields,
    )

    validate_summary_fields()
    analysis = rich(raw_report((deal(2, "in"), deal(3, "out"))))
    document = json.loads(analysis.to_json())
    assert RichAnalysis.model_validate_json(analysis.to_json()) == analysis
    assert len(document["summary"]) == 15 and len(document["timestamps"]) == 4
    assert document["time_context"]["clock"] == "broker_server_naive_unknown_offset"

    # A pre-section payload (all three empty) is still legitimate evidence.
    legacy = json.loads(analysis.to_json())
    legacy.update(summary=[], timestamps=[], time_context=None)
    assert RichAnalysis.model_validate_json(json.dumps(legacy)).summary == ()

    shortened = json.loads(analysis.to_json())
    shortened["summary"] = shortened["summary"][:-1]
    with pytest.raises(ValidationError):
        RichAnalysis.model_validate_json(json.dumps(shortened))

    stamp_only = json.loads(analysis.to_json())
    stamp_only["time_context"] = None
    with pytest.raises(ValidationError):
        RichAnalysis.model_validate_json(json.dumps(stamp_only))

    numbered_only = json.loads(analysis.to_json())
    numbered_only["timestamps"] = []
    with pytest.raises(ValidationError):
        RichAnalysis.model_validate_json(json.dumps(numbered_only))

    with pytest.raises(ValidationError):
        SummaryValue(
            field="net_profit", value=1.0, status=Availability.AVAILABLE, reason="synthetic",
            unit=RichUnit.RATIO, population="closing_deal_rows", currency="USD",
        )
    with pytest.raises(ValidationError):
        SummaryValue(
            field="net_profit", value=1.0, status=Availability.AVAILABLE, reason="synthetic",
            unit=RichUnit.ACCOUNT_CURRENCY, population="invented_population",
        )
    with pytest.raises(ValidationError):
        SummaryTimeContext(
            clock_reason="synthetic", window_from="2024-01-01", window_to=None,
            window_status=Availability.AVAILABLE, window_reason="synthetic_window",
        )
