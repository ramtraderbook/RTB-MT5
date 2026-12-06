import ast
import math
from pathlib import Path

import pytest

from rtb.analytics.trade_metrics import compute_trade_metrics


def deal(seq, time, direction, profit=0, commission=0, volume=1, symbol="X"):
    return dict(id=seq, backtest_id=1, seq=seq, time_utc=time, deal_ticket=seq,
                symbol=symbol, type="buy" if direction == "in" else "sell",
                direction=direction, volume=volume, price=1, order_ticket=seq,
                commission=commission, swap=0, profit=profit, balance=None, comment=None)


def calculate(deals, **kw):
    return compute_trade_metrics(deals=deals, window_start="2024-01-01T00:00:00",
        window_end="2024-04-01T00:00:00", initial_capital=1000,
        chart_period="H1", **kw)


def test_hand_computed():
    ds = []
    for i, (month, p) in enumerate([(1, 10), (2, -5), (3, 20)]):
        ds += [deal(2*i+1, f"2024-{month:02}-02T00:00:00", "in"),
               deal(2*i+2, f"2024-{month:02}-02T12:00:00", "out", p)]
    r = calculate(ds, planned_risk=10)
    assert r["trade_count"]["value"] == 3
    assert r["expectancy_r"]["value"] == pytest.approx(25 / 30)
    assert r["sqn"]["value"] == pytest.approx(math.sqrt(3) * (25/3) / math.sqrt(475/3))
    sharpe = math.sqrt(12) * (25 / 3) / math.sqrt(475 / 3)
    assert r["sharpe_monthly_annualized"]["value"] == pytest.approx(sharpe)
    assert r["runs_z"]["value"] == pytest.approx(math.sqrt(2))
    assert r["runs_probability_two_sided"]["value"] == pytest.approx(math.erfc(1))
    assert [x["net_change"] for x in r["monthly_returns"]["value"]][:3] == [10, -5, 20]
    assert r["exposure_pct"]["value"] == pytest.approx(100*36/(91*24))
    assert r["mean_bars_per_trade"]["reason"] == "sesiones no evidenciadas"
    assert calculate(ds, planned_risk=10)["input_fingerprint"] == r["input_fingerprint"]


def test_missing_window_is_unavailable():
    ds = [deal(1, "2024-01-02T00:00:00", "in"),
          deal(2, "2024-01-02T01:00:00", "out", 5)]
    result = compute_trade_metrics(deals=ds, window_start=None, window_end=None,
                                   initial_capital=None, chart_period="H1")
    assert result["monthly_returns"]["status"] == "unavailable"
    assert result["exposure_pct"]["status"] == "unavailable"
    assert result["trade_count"]["value"] == 1


def test_partial_close_and_unavailable():
    ds = [deal(1,"2024-01-02T00:00:00","in",commission=-2,volume=2),
          deal(2,"2024-01-02T01:00:00","out",profit=5),
          deal(3,"2024-01-02T02:00:00","out",profit=-3)]
    r = calculate(ds)
    assert r["trade_count"]["value"] == 2
    assert calculate(ds, planned_risk=1)["expectancy_r"]["value"] == pytest.approx(0)
    assert r["expectancy_r"]["status"] == "unavailable"
    assert r["sharpe_monthly_annualized"]["status"] == "unavailable"
    assert calculate(ds[:-1])["trade_count"]["status"] == "unavailable"


def test_weekend_and_break():
    ds=[deal(1,"2024-03-08T16:00:00","in"),deal(2,"2024-03-11T20:00:00","out",5)]
    r=calculate(ds, sessions=["mon-fri:09:00-17:00"], timezone="broker")
    assert r["mean_bars_per_trade"]["value"]["mean"] == 9
    assert r["mean_bars_per_trade"]["approximate"] is True
    r=calculate(ds,sessions=["weekday"],timezone="broker")
    assert "weekday" in r["mean_bars_per_trade"]["reason"]


CAPTURED = ["sunday_open:18:00:00 America/New_York",
            "weekdays:17:00:00-16:00:00 America/New_York",
            "friday_close:16:00:00 America/New_York"]
CLOCK = {"kind": "dst_schedule", "standard_utc_offset_minutes": 120,
         "daylight_utc_offset_minutes": 180, "daylight_schedule_timezone": "Europe/Athens"}


@pytest.mark.parametrize(("start", "end", "expected"), [
    ("2024-03-11T00:00:00", "2024-03-11T02:00:00", 2),
    ("2024-11-04T00:00:00", "2024-11-04T02:00:00", 1),
    ("2024-03-11T21:00:00", "2024-03-11T23:00:00", 1),
    ("2024-03-08T22:00:00", "2024-03-11T02:00:00", 3),
])
def test_captured_sessions(start, end, expected):
    ds = [deal(1, start, "in"), deal(2, end, "out", 5)]
    r = calculate(ds, sessions=CAPTURED, broker_clock=CLOCK)
    assert r["mean_bars_per_trade"]["value"]["mean"] == expected


def test_captured_sessions_fail_closed():
    ds = [deal(1, "2024-03-11T00:00:00", "in"),
          deal(2, "2024-03-11T02:00:00", "out", 5)]
    assert calculate(ds, sessions=CAPTURED)["mean_bars_per_trade"]["status"] == "unavailable"
    for sessions in (CAPTURED[:-1], [*CAPTURED, "weekday"],
                     [CAPTURED[0], CAPTURED[1], "friday_close:16:00:00 Europe/London"]):
        metric = calculate(ds, sessions=sessions, broker_clock=CLOCK)["mean_bars_per_trade"]
        assert metric["status"] == "unavailable"
        assert metric["reason"]


@pytest.mark.parametrize("sessions,timezone,clock", [
    (None, "broker", None),
    (["weekday"], "broker", None),
    (["mon-fri:25:00-17:00"], "broker", None),
    (["mon-fri:09:00-17:00"], "Invalid/Timezone", CLOCK),
    (CAPTURED, None, None),
    ([CAPTURED[0], CAPTURED[1], "friday_close:99:00:00 America/New_York"], None, CLOCK),
    ([CAPTURED[0], CAPTURED[1], "friday_close:16:00:00 Invalid/Timezone"], None, CLOCK),
])
def test_bars_unavailable_inputs(sessions, timezone, clock):
    ds = [deal(1, "2024-03-11T00:00:00", "in"),
          deal(2, "2024-03-11T02:00:00", "out", 5)]
    result = calculate(ds, sessions=sessions, timezone=timezone, broker_clock=clock)
    assert result["mean_bars_per_trade"]["status"] == "unavailable"
    assert result["mean_bars_per_trade"]["reason"]


def test_bars_unavailable_period_empty_and_dst_gap():
    ds = [deal(1, "2024-03-11T00:00:00", "in"),
          deal(2, "2024-03-11T02:00:00", "out", 5)]
    result = compute_trade_metrics(
        deals=ds, window_start="2024-01-01T00:00:00", window_end="2024-04-01T00:00:00",
        initial_capital=1000, chart_period="bad", sessions=CAPTURED, broker_clock=CLOCK,
    )
    assert result["mean_bars_per_trade"]["status"] == "unavailable"
    empty = calculate([], sessions=CAPTURED, broker_clock=CLOCK)
    assert empty["mean_bars_per_trade"]["status"] == "unavailable"
    ds = [deal(1, "2024-03-31T02:00:00", "in"),
          deal(2, "2024-03-31T05:00:00", "out", 5)]
    result = calculate(ds, sessions=CAPTURED, broker_clock=CLOCK)
    assert result["mean_bars_per_trade"]["status"] == "available"
    assert result["mean_bars_per_trade"]["value"]["mean"] == 0


def test_sqn_cap_and_single_trade():
    ds = []
    for i in range(101):
        ds += [deal(2*i+1, "2024-01-02T00:00:00", "in"),
               deal(2*i+2, "2024-01-02T01:00:00", "out", 1 if i % 2 else -1)]
    r = calculate(ds, planned_risk=10)
    profits = [-1 if i % 2 == 0 else 1 for i in range(101)]
    import statistics
    assert r["sqn"]["n_used"] == 101
    expected = 10 * statistics.mean(profits) / statistics.stdev(profits)
    assert r["sqn"]["value"] == pytest.approx(expected)
    single = calculate(ds[:2])
    assert single["sqn"]["status"] == "unavailable"
    assert single["runs_z"]["status"] == "unavailable"


def test_exposure_union():
    ds = [deal(1, "2024-01-02T00:00:00", "in", symbol="X"),
          deal(2, "2024-01-02T06:00:00", "in", symbol="Y"),
          deal(3, "2024-01-02T12:00:00", "out", 2, symbol="X"),
          deal(4, "2024-01-02T18:00:00", "out", -1, symbol="Y")]
    r = calculate(ds)
    assert r["exposure_pct"]["value"] == pytest.approx(100 * 18 / (91 * 24))


def test_sharpe_zero_stdev_and_broker_months():
    ds = []
    for i, month in enumerate((1, 2, 3)):
        ds += [deal(i*2+1, f"2024-{month:02}-01T00:00:00", "in"),
               deal(i*2+2, f"2024-{month:02}-01T01:00:00", "out", 5)]
    r = calculate(ds)
    assert r["sharpe_monthly_annualized"]["status"] == "unavailable"
    two_months = compute_trade_metrics(
        deals=ds[:4], window_start="2024-01-01T00:00:00", window_end="2024-03-01T00:00:00",
        initial_capital=1000, chart_period="H1",
    )
    assert two_months["sharpe_monthly_annualized"]["months_count"] == 2
    assert two_months["sharpe_monthly_annualized"]["status"] == "unavailable"
    assert [x["net_change"] for x in r["monthly_returns"]["value"]] == [5, 5, 5]
    assert calculate(ds[:-1])["input_fingerprint"] != r["input_fingerprint"]


def test_utc_window_with_broker_clock_deals():
    ds = [deal(1, "20220228T23:00:00", "in", commission=-1),
          deal(2, "20220301T01:00:00", "out", 5)]
    result = compute_trade_metrics(
        deals=ds, window_start="2022-02-01T00:00:00Z", window_end="2022-04-01T00:00:00Z",
        initial_capital=1000, chart_period="H1", broker_clock=CLOCK,
    )
    assert result["exposure_pct"]["value"] == pytest.approx(100 * 2 / (59 * 24))
    assert [row["net_change"] for row in result["monthly_returns"]["value"]] == [-1, 5]


def test_trade_metrics_forbidden_import_boundary():
    import rtb.analytics.trade_metrics as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    forbidden = ("rtb.tester", "rtb.mcp", "rtb.permissions", "rtb.reporting")
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module)
    assert not [name for name in imports if name.startswith(forbidden)]


def test_ambiguous_bars_agree_or_exclude():
    start, end = "2024-10-27T03:00:00", "2024-10-27T04:00:00"
    ds = [deal(1, start, "in"), deal(2, end, "out", 5)]
    result = calculate(ds, sessions=CAPTURED, broker_clock=CLOCK)["mean_bars_per_trade"]
    assert result["value"]["mean"] == 0
    assert result["value"]["n_used"] == 1
    assert result["value"]["excluded_trades"] == []
    japan = ["sunday_open:10:30:00 Asia/Tokyo",
             "weekdays:00:00:00-23:00:00 Asia/Tokyo",
             "friday_close:23:00:00 Asia/Tokyo"]
    result = calculate(ds, sessions=japan, broker_clock=CLOCK)["mean_bars_per_trade"]
    assert result["status"] == "unavailable"
    assert len(result["excluded_trades"]) == 1
    for i in range(19):
        ds += [deal(3 + 2*i, "2024-10-28T10:00:00", "in"),
               deal(4 + 2*i, "2024-10-28T11:00:00", "out", 5)]
    result = calculate(ds, sessions=japan, broker_clock=CLOCK)["mean_bars_per_trade"]
    assert result["status"] == "available"
    assert result["value"]["n_used"] == 19
    assert len(result["value"]["excluded_trades"]) == 1
    assert "disagree" in result["value"]["excluded_trades"][0]["reason"]


def test_missing_timestamp_and_pairing():
    ds=[deal(1,"","in"),deal(2,"2024-01-02T00:00:00","out")]
    assert calculate(ds)["trade_count"]["status"] == "unavailable"
    result = calculate([deal(1, "2024-01-02T00:00:00", "out")])
    assert result["trade_count"]["status"] == "unavailable"
