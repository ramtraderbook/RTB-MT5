"""Public pairing evidence for position identity and explicit FIFO provenance."""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.analytics.pairing import pair_deals
from rtb.native_report_trades import build_paired_trades, pair_report_deals
from rtb.storage.repositories import Deal
from rtb.tester.report import parse_report
from rtb.trade_ledger import trade_ledger


def _deal(seq: int, symbol: str, direction: str, position_id: int | None) -> Deal:
    return Deal(
        id=seq, backtest_id=1, seq=seq,
        time_value=f"2024-01-01T0{seq}:00:00", deal_ticket=100 + seq,
        symbol=symbol, type="buy" if direction == "in" else "sell",
        direction=direction, volume=1.0, price=1.0 + seq,
        order_ticket=200 + seq, commission=0.0, swap=0.0, profit=0.0,
        balance=None, comment=None, position_id=position_id,
    )


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD"])
def test_hedged_closes_need_position_identity(symbol: str) -> None:
    rows = [_deal(0, symbol, "in", None), _deal(1, symbol, "in", None),
            _deal(2, symbol, "out", None), _deal(3, symbol, "out", None)]
    unavailable = pair_deals(rows)
    assert not unavailable.pairing_ok
    assert unavailable.trades == ()
    assert unavailable.attribution_basis == "unavailable"

    rows = [_deal(0, symbol, "in", 101), _deal(1, symbol, "in", 102),
            _deal(2, symbol, "out", 102), _deal(3, symbol, "out", 101)]
    identified = pair_deals(rows)
    assert identified.pairing_ok
    assert [(t.entry_deal_ticket, t.exit_deal_ticket) for t in identified.trades] == [
        (101, 102), (100, 103),
    ]
    assert identified.attribution_basis == "position-identified"
    assert all(t.attribution_basis == "position-identified" for t in identified.trades)


def test_every_unidentified_match_exposes_fifo_basis() -> None:
    rows = [_deal(0, "EURUSD", "in", None), _deal(1, "EURUSD", "out", None)]
    result = pair_deals(rows)
    assert result.pairing_ok
    assert result.attribution_basis == "fifo-assumed"
    assert result.trades[0].attribution_basis == "fifo-assumed"
    assert result.to_dict()["attribution_basis"] == "fifo-assumed"


def test_explicit_fifo_overlap_marks_each_trade() -> None:
    rows = [_deal(0, "EURUSD", "in", None), _deal(1, "EURUSD", "in", None),
            _deal(2, "EURUSD", "out", None), _deal(3, "EURUSD", "out", None)]
    result = pair_deals(rows, fifo_assumed_tickets=set())
    assert result.pairing_ok
    assert result.attribution_basis == "fifo-assumed"
    assert all(t.attribution_basis == "fifo-assumed" for t in result.trades)


def test_mixed_position_and_fifo_basis() -> None:
    rows = [_deal(0, "EURUSD", "in", 101), _deal(1, "EURUSD", "out", 101),
            _deal(2, "GBPUSD", "in", None), _deal(3, "GBPUSD", "out", None)]
    result = pair_deals(rows)
    assert result.pairing_ok
    assert result.attribution_basis == "mixed"
    assert [t.attribution_basis for t in result.trades] == [
        "position-identified", "fifo-assumed",
    ]


def test_native_report_trade_exposes_unidentified_basis() -> None:
    report = parse_report(Path("backend/tests/fixtures/tester_reports/real_backtest_report.htm"))
    result = pair_report_deals(report)
    assert result.attribution_basis == "fifo-assumed"
    assert build_paired_trades(report, result)[0].attribution_basis == "fifo-assumed"


def test_ledger_flags_unidentified_nonoverlapping_trade(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_deal(0, "EURUSD", "in", None), _deal(1, "EURUSD", "out", None)]

    class Repository:
        def __init__(self, conn: object) -> None:
            pass

        def list_for_backtest(self, backtest_id: int) -> list[Deal]:
            return rows

    class Connection:
        def execute(self, query: str, args: tuple[int]) -> Connection:
            return self

        def fetchone(self) -> None:
            return None

    monkeypatch.setattr("rtb.trade_ledger.DealRepository", Repository)
    ledger = trade_ledger(Connection(), 1)
    assert ledger["pairing"] == "fifo"
    assert ledger["attribution_basis"] == "fifo-assumed"
    assert ledger["trade_attribution_bases"] == ["fifo-assumed"]
    assert ledger["trades"][0]["fifo_assumed"] is False
