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
    assert r["trade_count"]["value"] == 1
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
    assert [row["net_change"] for row in result["monthly_returns"]["value"]] == [-1, 5, 0]


def test_broker_month_outside_utc_month_and_date_end():
    ds = [deal(1, "2024-01-31T20:30:00", "in"),
          deal(2, "2024-02-01T02:30:00", "out", 5)]
    result = compute_trade_metrics(
        deals=ds, window_start="2024-02-01T00:00:00Z", window_end="2024-02-29",
        initial_capital=1000, chart_period="H1",
        broker_clock={"kind": "iana", "timezone": "America/New_York"},
    )
    assert result["monthly_returns"]["status"] == "available"
    assert sum(x["net_change"] for x in result["monthly_returns"]["value"]) == 5
    assert result["monthly_returns"]["value"][0]["month"] == 1


def test_partial_position_net_r():
    ds = [deal(1, "2024-01-02T00:00:00", "in", volume=2),
          deal(2, "2024-01-02T01:00:00", "out", profit=5),
          deal(3, "2024-01-02T02:00:00", "out", profit=-2)]
    result = calculate(ds, planned_risk=10)
    assert result["trade_count"]["value"] == 1
    assert result["expectancy_r"]["value"] == pytest.approx(.3)
    assert result["sqn"]["status"] == "unavailable"
    assert result["runs_z"]["status"] == "unavailable"


@pytest.mark.parametrize("sessions", [[None], [123], [*CAPTURED, None]])
def test_malformed_session_items(sessions):
    ds = [deal(1, "2024-01-02T00:00:00", "in"),
          deal(2, "2024-01-02T01:00:00", "out", 5)]
    metric = calculate(ds, sessions=sessions, broker_clock=CLOCK)["mean_bars_per_trade"]
    assert metric["status"] == "unavailable"
    assert metric["reason"]


def test_captured_same_day_session_closed_after_hours():
    sessions = ["sunday_open:09:00:00 Europe/Athens",
                "weekdays:09:00:00-17:00:00 Europe/Athens",
                "friday_close:17:00:00 Europe/Athens"]
    ds = [deal(1, "2024-01-02T18:00:00", "in"),
          deal(2, "2024-01-02T21:00:00", "out", 5)]
    metric = calculate(ds, sessions=sessions, broker_clock=CLOCK)["mean_bars_per_trade"]
    assert metric["value"]["mean"] == 0


@pytest.mark.parametrize(("start", "end", "expected"), [
    ("2024-03-31T00:00:00", "2024-03-31T06:00:00", 5),
    ("2024-10-27T00:00:00", "2024-10-27T06:00:00", 7),
])
def test_dst_actual_bars(start, end, expected):
    ds = [deal(1, start, "in"), deal(2, end, "out", 5)]
    clock = {"kind": "iana", "timezone": "Europe/Athens"}
    result = calculate(ds, sessions=["sun:00:00-06:00"], timezone="Europe/Athens",
                       broker_clock=clock)["mean_bars_per_trade"]
    assert result["value"]["mean"] == expected


@pytest.mark.parametrize(("period", "expected"), [("D1", 5), ("W1", 1), ("MN1", 1)])
def test_calendar_chart_periods(period, expected):
    ds = [deal(1, "2024-01-01T00:00:00", "in"),
          deal(2, "2024-01-06T00:00:00", "out", 5)]
    result = compute_trade_metrics(deals=ds, window_start="2024-01-01T00:00:00",
        window_end="2024-04-01T00:00:00", initial_capital=1000, chart_period=period,
        sessions=["mon-fri:00:00-24:00"], timezone="broker")
    assert result["mean_bars_per_trade"]["value"]["mean"] == expected


@pytest.mark.parametrize(("start", "end", "expected"), [
    ("2024-01-07T08:00:00", "2024-01-07T18:00:00", 6),
    ("2024-01-07T18:00:00", "2024-01-08T09:00:00", 0),
    ("2024-01-08T08:00:00", "2024-01-08T18:00:00", 8),
    ("2024-01-12T08:00:00", "2024-01-12T18:00:00", 8),
])
def test_sunday_open_same_day_sessions(start, end, expected):
    sessions = ["sunday_open:11:00:00 Europe/Athens",
                "weekdays:09:00:00-17:00:00 Europe/Athens",
                "friday_close:17:00:00 Europe/Athens"]
    ds = [deal(1, start, "in"), deal(2, end, "out", 5)]
    metric = calculate(ds, sessions=sessions,
                       broker_clock={"kind": "iana", "timezone": "Europe/Athens"})
    assert metric["mean_bars_per_trade"]["value"]["mean"] == expected


@pytest.mark.parametrize(("period", "start", "end", "expected"), [
    ("W1", "2023-12-31T12:00:00", "2024-01-08T00:00:00", 1),
    ("W1", "2024-01-01T00:00:00", "2024-01-08T00:00:00", 1),
    ("W1", "2024-01-01T00:00:01", "2024-01-08T00:00:01", 1),
    ("MN1", "2023-12-31T12:00:00", "2024-02-01T00:00:00", 1),
    ("MN1", "2024-01-01T00:00:00", "2024-02-01T00:00:01", 2),
])
def test_calendar_period_open_boundaries(period, start, end, expected):
    ds = [deal(1, start, "in"), deal(2, end, "out", 5)]
    result = compute_trade_metrics(
        deals=ds, window_start="2023-12-01T00:00:00", window_end="2024-04-01T00:00:00",
        initial_capital=1000, chart_period=period, sessions=["mon-fri:00:00-24:00"],
        timezone="broker",
    )
    assert result["mean_bars_per_trade"]["value"]["mean"] == expected


@pytest.mark.parametrize("period", ["W1", "MN1"])
@pytest.mark.parametrize(("sessions", "timezone", "clock"), [
    (["mon-fri:09:00-17:00"], "broker", None),
    (["sunday_open:11:00:00 Europe/Athens", "weekdays:09:00:00-17:00:00 Europe/Athens",
      "friday_close:17:00:00 Europe/Athens"], None,
     {"kind": "iana", "timezone": "Europe/Athens"}),
])
def test_calendar_bar_with_no_session_during_trade(period, sessions, timezone, clock):
    ds = [deal(1, "2024-01-01T00:00:00", "in"),
          deal(2, "2024-01-01T01:00:00", "out", 5)]
    result = compute_trade_metrics(
        deals=ds, window_start="2024-01-01T00:00:00", window_end="2024-02-01T00:00:00",
        initial_capital=1000, chart_period=period, sessions=sessions,
        timezone=timezone, broker_clock=clock,
    )
    assert result["mean_bars_per_trade"]["value"]["mean"] == 0


def test_reused_position_identity_is_a_new_trade():
    ds = [deal(1, "2024-01-02T00:00:00", "in", volume=2),
          deal(2, "2024-01-02T01:00:00", "out", profit=5),
          deal(3, "2024-01-02T02:00:00", "out", profit=-2),
          deal(4, "2024-01-02T03:00:00", "in"),
          deal(5, "2024-01-02T04:00:00", "out", profit=-1)]
    for row in ds:
        row["position_id"] = 42
    result = calculate(ds, planned_risk=10)
    assert result["trade_count"]["value"] == 2
    assert result["expectancy_r"]["value"] == pytest.approx(.1)
    assert result["sqn"]["value"] == pytest.approx(.5)
    assert result["sqn"]["n_used"] == 2
    assert result["runs_z"]["status"] == "unavailable"


def test_multiple_entries_same_open_position_stay_one_trade():
    ds = [deal(1, "2024-01-02T00:00:00", "in"),
          deal(2, "2024-01-02T01:00:00", "in"),
          deal(3, "2024-01-02T02:00:00", "out", profit=5),
          deal(4, "2024-01-02T03:00:00", "out", profit=-2)]
    for row in ds:
        row["position_id"] = 42
    result = calculate(ds, planned_risk=10)
    assert result["trade_count"]["value"] == 1
    assert result["expectancy_r"]["value"] == pytest.approx(.3)
    assert result["sqn"]["status"] == "unavailable"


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
    assert result["status"] == "available"
    assert result["value"]["mean"] == 1
    for i in range(19):
        ds += [deal(3 + 2*i, "2024-10-28T10:00:00", "in"),
               deal(4 + 2*i, "2024-10-28T11:00:00", "out", 5)]
    result = calculate(ds, sessions=japan, broker_clock=CLOCK)["mean_bars_per_trade"]
    assert result["status"] == "available"
    assert result["value"]["n_used"] == 20
    assert result["value"]["excluded_trades"] == []


def test_short_d1_rejects_malformed_sessions_without_crossing_midnight():
    deals = [
        deal(1, "2024-06-03T10:15:00", "in"),
        deal(2, "2024-06-03T11:15:00", "out", 5),
    ]
    metric = compute_trade_metrics(
        deals=deals, window_start="2024-06-01", window_end="2024-06-30",
        initial_capital=1000, chart_period="D1",
        sessions=["mon:25:00-26:00"], timezone="broker",
    )["mean_bars_per_trade"]
    assert metric["status"] == "unavailable"
    assert metric["reason"]


def test_dst_fold_exit_does_not_choose_a_bar_count_without_evidence():
    deals = [
        deal(1, "2024-11-03T00:00:00", "in"),
        deal(2, "2024-11-03T01:30:00", "out", 5),
    ]
    metric = calculate(
        deals, sessions=["sun:00:00-04:00"], timezone="broker",
        broker_clock={"kind": "iana", "timezone": "America/New_York"},
    )["mean_bars_per_trade"]
    assert metric["status"] == "unavailable"
    assert metric["reason"]


def test_calendar_fold_exit_excludes_only_when_session_counts_disagree():
    ds = [deal(1, "2024-11-03T00:00:00", "in"),
          deal(2, "2024-11-03T01:30:00", "out", 5)]
    metric = compute_trade_metrics(
        deals=ds, window_start="2024-11-01", window_end="2024-11-30",
        initial_capital=1000, chart_period="D1", sessions=["sun:01:45-02:00"],
        timezone="broker", broker_clock={"kind": "iana", "timezone": "America/New_York"},
    )["mean_bars_per_trade"]
    assert metric["status"] == "unavailable"
    assert metric["reason"]


@pytest.mark.parametrize("period", ["D1", "W1", "MN1"])
@pytest.mark.parametrize(("session", "expected"), [("sun:01:45-02:00", "unavailable"),
                                                   ("sun:00:00-01:00", "available")])
def test_calendar_fold_interpretations(period, session, expected):
    start = {"D1": "2024-11-03T00:00:00", "W1": "2024-10-28T00:00:00",
             "MN1": "2024-11-01T00:00:00"}[period]
    ds = [deal(1, start, "in"), deal(2, "2024-11-03T01:30:00", "out", 5)]
    metric = compute_trade_metrics(
        deals=ds, window_start="2024-10-01", window_end="2024-11-30",
        initial_capital=1000, chart_period=period, sessions=[session], timezone="broker",
        broker_clock={"kind": "iana", "timezone": "America/New_York"},
    )["mean_bars_per_trade"]
    assert metric["status"] == expected
    if expected == "available":
        assert metric["value"]["mean"] == 1
    else:
        assert metric["reason"]
        assert len(metric["excluded_trades"]) == 1


@pytest.mark.parametrize("period", ["D1", "W1", "MN1"])
@pytest.mark.parametrize("captured", [False, True])
def test_calendar_gap_exit_interpretations(period, captured):
    start = {"D1": "2024-03-10T00:00:00", "W1": "2024-03-04T00:00:00",
             "MN1": "2024-03-01T00:00:00"}[period]
    ds = [deal(1, start, "in"), deal(2, "2024-03-10T02:30:00", "out", 5)]
    sessions = (["sunday_open:03:00:00 America/New_York",
                 "weekdays:03:00:00-03:15:00 America/New_York",
                 "friday_close:03:15:00 America/New_York"] if captured else
                ["sun:03:00-03:15"])
    metric = compute_trade_metrics(
        deals=ds, window_start="2024-03-01", window_end="2024-03-31",
        initial_capital=1000, chart_period=period, sessions=sessions,
        timezone=None if captured else "broker",
        broker_clock={"kind": "iana", "timezone": "America/New_York"},
    )["mean_bars_per_trade"]
    if period == "MN1" or (captured and period == "W1"):
        # An earlier session already makes the calendar bar count in both interpretations.
        assert metric["status"] == "available"
        assert metric["value"]["mean"] == 1
    else:
        assert metric["status"] == "unavailable"
        assert len(metric["excluded_trades"]) == 1


@pytest.mark.parametrize(("period", "expected"), [("D1", 1), ("W1", 1), ("MN1", 0)])
@pytest.mark.parametrize("start", ["2024-11-03T01:30:00", "2024-03-10T02:30:00"])
def test_calendar_uncertain_entry_interpretations_agree(period, expected, start):
    end = "2024-11-04T03:00:00" if start.startswith("2024-11") else "2024-03-11T03:00:00"
    ds = [deal(1, start, "in"), deal(2, end, "out", 5)]
    metric = compute_trade_metrics(
        deals=ds, window_start="2024-03-01", window_end="2024-11-30",
        initial_capital=1000, chart_period=period, sessions=["mon:00:00-24:00"],
        timezone="broker", broker_clock={"kind": "iana", "timezone": "America/New_York"},
    )["mean_bars_per_trade"]
    assert metric["status"] == "available"
    assert metric["value"]["mean"] == expected
    assert metric["value"]["excluded_trades"] == []


def test_calendar_fold_excludes_one_of_twenty_trades():
    ds = [deal(1, "2024-11-03T00:00:00", "in"),
          deal(2, "2024-11-03T01:30:00", "out", 5)]
    for i in range(19):
        ds += [deal(3 + 2*i, "2024-11-10T00:00:00", "in"),
               deal(4 + 2*i, "2024-11-10T03:00:00", "out", 5)]
    metric = compute_trade_metrics(
        deals=ds, window_start="2024-11-01", window_end="2024-11-30",
        initial_capital=1000, chart_period="D1", sessions=["sun:01:45-02:00"],
        timezone="broker", broker_clock={"kind": "iana", "timezone": "America/New_York"},
    )["mean_bars_per_trade"]
    assert metric["status"] == "available"
    assert metric["value"]["n_used"] == 19
    assert metric["value"]["mean"] == 1
    assert len(metric["value"]["excluded_trades"]) == 1


def test_fold_boundary_agrees_when_market_closed():
    ds = [deal(1, "2024-11-03T00:00:00", "in"),
          deal(2, "2024-11-03T01:30:00", "out", 5)]
    metric = calculate(ds, sessions=["sun:03:00-04:00"], timezone="broker",
                       broker_clock={"kind": "iana", "timezone": "America/New_York"})[
                           "mean_bars_per_trade"]
    assert metric["status"] == "available"
    assert metric["value"]["mean"] == 0


def test_fold_entry_excludes_only_disagreeing_trade():
    ds = [deal(1, "2024-11-03T01:30:00", "in"),
          deal(2, "2024-11-03T03:00:00", "out", 5)]
    for i in range(19):
        ds += [deal(3 + 2*i, "2024-11-10T00:00:00", "in"),
               deal(4 + 2*i, "2024-11-10T01:00:00", "out", 5)]
    metric = calculate(ds, sessions=["sun:00:00-04:00"], timezone="broker",
                       broker_clock={"kind": "iana", "timezone": "America/New_York"})[
                           "mean_bars_per_trade"]
    assert metric["status"] == "available"
    assert metric["value"]["n_used"] == 19
    assert len(metric["value"]["excluded_trades"]) == 1


def test_missing_timestamp_and_pairing():
    ds=[deal(1,"","in"),deal(2,"2024-01-02T00:00:00","out")]
    assert calculate(ds)["trade_count"]["status"] == "unavailable"
    result = calculate([deal(1, "2024-01-02T00:00:00", "out")])
    assert result["trade_count"]["status"] == "unavailable"
