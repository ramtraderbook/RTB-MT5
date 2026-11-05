"""Automatic exact-close FX conversion capture (T2 / FX4b).

An unequal-currency stressed run whose profile carries an observed FX4a route
captures, right before Monte Carlo, the historical quote in effect at every
close of its `sensitivity_stage(0)` baseline: one isolated worker, one owned
terminal session, the inclusive window `[close - 60 s, close]` per leg and
close, only the selected quotes kept. FX2 records one authenticated compact
batch and FX3 evaluates it.

Every terminal, tick, account and profile here is SYNTHETIC. No MetaTrader5
package, terminal or real database is touched: the owned-process launcher is
replaced by an in-process fake that runs the real worker module, whose MT5
session is a fake object.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import inspect
import io
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.analytics.pairing import pair_deals
from rtb.orchestrator.driver import _measure_monte_carlo
from rtb.orchestrator.errors import InputBindingError
from rtb.orchestrator.models import NONRETRYABLE_INCONCLUSIVE
from rtb.orchestrator.producers import (
    ConversionCaptureUnavailableError,
    OwnedMt5ProfessionalBoundary,
    build_cost_conversion_capture_producer,
)
from rtb.robustness.costs import CostCoverageError
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    ExecutionProfileRepository,
    MonteCarloResultRepository,
)
from rtb.storage.cost_conversion import (
    CostConversionEvidenceError,
    conversion_capture_target,
    load_bound_evidence,
    record_evidence,
)
from rtb.storage.evidence import load_professional_evidence_authority
from rtb.storage.repositories import DealRepository
from rtb.tester import conversion_quote_probe as probe
from rtb.tester import process
from rtb.tester.process import ConversionQuoteProbeError
from tests import test_montecarlo_gate as gate_fixtures
from tests.test_monte_carlo_costs import _gate_deals, _profile, _stress

USDJPY = {"symbol": "USDJPY", "currency_base": "USD", "currency_profit": "JPY",
          "trade_calc_mode": 0}
EURUSD = {"symbol": "EURUSD", "currency_base": "EUR", "currency_profit": "USD",
          "trade_calc_mode": 0}
EURJPY = {"symbol": "EURJPY", "currency_base": "EUR", "currency_profit": "JPY",
          "trade_calc_mode": 0}
IDENTITY = {"account_currency": "USD", "broker": "Darwinex", "data_server": "Darwinex-Demo",
            "terminal_build": 5370}


def _ms(text: str) -> int:
    instant = datetime.fromisoformat(text[:-1]).replace(tzinfo=UTC)
    return int(instant.timestamp() * 1000)


def _tick(close: str, *, offset_ms: int, bid: float = 125.0, spread: float = 0.1) -> dict:
    return {"time_msc": _ms(close) + offset_ms, "bid": bid, "ask": bid + spread}


class _Account:
    currency, company, server = "USD", "Darwinex", "Darwinex-Demo"

    @property
    def login(self) -> int:  # the capture must never read the account number
        raise AssertionError("the account login was read")


class FakeMt5:
    """A synthetic MT5 session: identity, native symbol metadata and ticks."""

    def __init__(self, ticks: dict[str, list[dict]] | None = None, *, account=None,
                 build: int = 5370, symbols: dict[str, dict] | None = None,
                 loose: bool = False) -> None:
        self._account = account if account is not None else _Account()
        self._terminal = SimpleNamespace(build=build)
        self._symbols = {"USDJPY": USDJPY, "EURUSD": EURUSD, "EURJPY": EURJPY}
        self._symbols.update(symbols or {})
        self.ticks = ticks or {}
        self.loose = loose
        self.calls: list[tuple[str, datetime, datetime, int]] = []

    def account_info(self):
        return self._account

    def terminal_info(self):
        return self._terminal

    def symbol_info(self, name):
        facts = self._symbols.get(name)
        if facts is None:
            return None
        return SimpleNamespace(name=facts["symbol"], currency_base=facts["currency_base"],
                               currency_profit=facts["currency_profit"],
                               trade_calc_mode=facts["trade_calc_mode"])

    def symbol_select(self, _symbol, _selected):
        return True

    def last_error(self):
        return (1, "Success")

    def copy_ticks_range(self, symbol, start, end, flags):
        self.calls.append((symbol, start, end, flags))
        rows = self.ticks.get(symbol, [])
        if self.loose:
            return list(rows)
        low, high = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
        return [row for row in rows if low <= row["time_msc"] < high]


class FakeOwned:
    """In-process stand-in for an owned Job: runs the real worker module."""

    def __init__(self, argv, run, *, verified=True, hang=False) -> None:
        self.argv, self._run, self.ownership_verified = argv, run, verified
        self._hang = hang
        self.terminated = threading.Event()
        self.closed = False

    def resume(self) -> None:
        pass

    def request_termination(self) -> None:
        self.terminated.set()

    def communicate_tree(self, *, tree_timeout):
        if self._hang:
            self.terminated.wait(5.0)
            return 1, "", ""
        return self._run(self.argv)

    def close(self) -> None:
        self.closed = True


class FakeLauncher:
    """Replaces `OwnedProcessLauncher`; records launches, never spawns a process."""

    def __init__(self, mt5: FakeMt5 | None, *, verified=True, hang=False) -> None:
        self.mt5, self.verified, self.hang = mt5, verified, hang
        self.launched: list[FakeOwned] = []
        self.request_files: list[Path] = []

    def __call__(self):
        return self

    def start(self, owner, argv, *, environment=None):
        assert argv[1:3] == ("-m", "rtb.tester.conversion_quote_probe")
        self.request_files.append(Path(argv[3]))
        owned = FakeOwned(argv, self._run, verified=self.verified, hang=self.hang)
        self.launched.append(owned)
        return owned

    def _run(self, argv):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = probe.main(list(argv[3:]))
        return code, output.getvalue(), ""


def install_fake_launcher(monkeypatch, mt5: FakeMt5 | None = None) -> FakeLauncher:
    """Install a fake launcher whose worker sessions use `launcher.mt5`."""
    fake = FakeLauncher(mt5)
    import rtb.owned_process as owned_process

    monkeypatch.setattr(owned_process, "OwnedProcessLauncher", fake)
    monkeypatch.setattr(
        process, "_read_conversion_quotes_in_process",
        lambda request: probe.read_conversion_quotes(fake.mt5, request),
    )
    return fake


@pytest.fixture
def launcher(monkeypatch):
    return install_fake_launcher(monkeypatch)


class FakeProgress:
    def __init__(self, remaining: float = 30.0) -> None:
        self.remaining = remaining

    def remaining_deadline_seconds(self) -> float:
        return self.remaining


def owned_boundary(tmp_path: Path, remaining: float = 30.0) -> OwnedMt5ProfessionalBoundary:
    return OwnedMt5ProfessionalBoundary(
        terminal_data_dir=tmp_path / "terminal", copy_ticks_range=object(),
        progress=FakeProgress(remaining),
    )


# --------------------------------------------------------------------------
# synthetic campaign fixtures (public storage APIs)
# --------------------------------------------------------------------------


def route_profile(route=(USDJPY,), **changes):
    """A JPY-profit profile on a USD account carrying an observed FX4a route."""
    base = _profile(currency_profit="JPY")
    if route is None:
        return dataclasses.replace(base, **changes)
    return dataclasses.replace(base, currency_conversion_route=list(route), **changes)


def bind_campaign(conn, name, *, profile=None, config=None):
    config = config or gate_fixtures._config(cost_stress=_stress())
    campaign = gate_fixtures._pin_policy_campaign(conn, name, config)
    profile = profile if profile is not None else route_profile()
    ExecutionProfileRepository(conn).bind_once(
        campaign.id,
        profile=CampaignExecutionProfileInput(
            schema_version=profile.schema_version, model=profile.model,
            profile_json=profile.canonical_json(), profile_sha256=profile.canonical_sha256(),
        ),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    return config, campaign


def make_candidate(conn, campaign, name):
    return gate_fixtures._make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id=name, real_max_drawdown=1000.0, deals=_gate_deals())


def baseline_closes(conn, backtest_id) -> list[str]:
    trades = pair_deals(DealRepository(conn).list_for_backtest(backtest_id)).trades
    return sorted({trade.exit_time + "Z" for trade in trades})  # the profile clock is UTC


def ticks_for(closes, *, symbol_offsets=(-5_000,), bid=125.0) -> list[dict]:
    rows: list[dict] = []
    for close in closes:
        rows.extend(_tick(close, offset_ms=offset, bid=bid) for offset in symbol_offsets)
        rows.append(_tick(close, offset_ms=61_000, bid=999.0))  # after the close: never used
    return sorted(rows, key=lambda row: row["time_msc"])


def table_counts(conn) -> tuple[int, ...]:
    return tuple(conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in (
        "cost_conversion_evidence", "cost_conversion_evidence_bindings", "monte_carlo_results",
        "oos_results"))


def measure(conn, campaign, candidate, config, deps):
    return _measure_monte_carlo(
        conn, campaign=campaign, candidate=candidate, artifacts=SimpleNamespace(),
        configs=SimpleNamespace(monte_carlo=config), usage=gate_fixtures._SAFE_USAGE,
        now_fn=lambda: "2020-08-01T00:00:00Z", deps=deps)


@pytest.fixture
def conn():
    return db.connect(":memory:")


# --------------------------------------------------------------------------
# worker: quote selection
# --------------------------------------------------------------------------

_CLOSE = "2020-04-03T09:00:00Z"


def _close() -> datetime:
    return probe.parse_utc(_CLOSE)


class TestQuoteSelection:
    def test_a_quote_exactly_sixty_seconds_old_is_selected(self) -> None:
        selected = probe.select_quotes([_tick(_CLOSE, offset_ms=-60_000)], [_close()])
        assert selected[_close()][0] == (_ms(_CLOSE) - 60_000) * 1000

    def test_a_quote_sixty_one_seconds_old_is_refused(self) -> None:
        with pytest.raises(probe.ProbeRefusal) as caught:
            probe.select_quotes([_tick(_CLOSE, offset_ms=-61_000)], [_close()])
        assert caught.value.reason_code == "quote_missing"

    def test_a_tick_after_the_close_is_never_selected(self) -> None:
        with pytest.raises(probe.ProbeRefusal, match="quote_missing"):
            probe.select_quotes([_tick(_CLOSE, offset_ms=1)], [_close()])
        rows = [_tick(_CLOSE, offset_ms=-10_000, bid=125.0), _tick(_CLOSE, offset_ms=1, bid=130.0)]
        assert probe.select_quotes(rows, [_close()])[_close()][1] == 125.0

    def test_the_latest_valid_tick_at_or_before_the_close_wins(self) -> None:
        rows = [_tick(_CLOSE, offset_ms=-30_000, bid=124.0), _tick(_CLOSE, offset_ms=0, bid=126.0),
                {"time_msc": _ms(_CLOSE), "bid": 0.0, "ask": 1.0},          # no bid
                {"time_msc": _ms(_CLOSE), "bid": 127.0, "ask": 126.0},      # ask below bid
                {"time_msc": _ms(_CLOSE), "bid": float("nan"), "ask": 1.0}]  # not finite
        assert probe.select_quotes(rows, [_close()])[_close()] == (_ms(_CLOSE) * 1000, 126.0, 126.1)

    def test_only_invalid_ticks_leave_the_close_unanswered(self) -> None:
        with pytest.raises(probe.ProbeRefusal, match="quote_missing"):
            probe.select_quotes([{"time_msc": _ms(_CLOSE), "bid": -1.0, "ask": 1.0}], [_close()])


# --------------------------------------------------------------------------
# worker: request contract
# --------------------------------------------------------------------------


def _request(**changes):
    request = {"schema": probe.SCHEMA, "terminal_path": "C:/MT5/Research-01/terminal64.exe",
               "timeout_seconds": 30.0, "expected": dict(IDENTITY), "instruments": [USDJPY],
               "closes_utc": [_CLOSE], "server_clock": "Etc/UTC"}
    request.update(changes)
    return request


class TestRequestContract:
    def test_a_well_formed_request_is_accepted(self) -> None:
        assert probe.validate_request(_request()) == _request()

    @pytest.mark.parametrize("changes", [
        {"schema": "rtb.other/v1"},
        {"extra": 1},
        {"timeout_seconds": True},
        {"timeout_seconds": float("inf")},
        {"instruments": [USDJPY, EURUSD, EURJPY]},
        {"instruments": [USDJPY, USDJPY]},
        {"instruments": [{**USDJPY, "trade_calc_mode": True}]},
        {"expected": {**IDENTITY, "terminal_build": "5370"}},
        {"closes_utc": ["2020-04-03T09:00:01Z", "2020-04-03T09:00:00Z"]},
        {"closes_utc": ["2020-04-03 09:00:00"]},
        {"closes_utc": []},
        {"server_clock": None},
        {"server_clock": "Mars/Olympus"},
        {"server_clock": " Etc/UTC"},
    ], ids=["schema", "extra-key", "bool-timeout", "inf-timeout", "three-legs", "duplicate-leg",
            "bool-mode", "text-build", "unordered-closes", "non-utc-close", "no-close",
            "no-clock", "unknown-clock", "non-canonical-clock"])
    def test_a_malformed_request_is_refused(self, changes) -> None:
        with pytest.raises(ValueError):
            probe.validate_request(_request(**changes))

    def test_a_request_without_a_server_clock_is_refused(self) -> None:
        request = _request()
        del request["server_clock"]
        with pytest.raises(ValueError):
            probe.validate_request(request)

    def test_a_request_file_must_match_its_digest(self, tmp_path: Path) -> None:
        payload = probe.canonical(_request()).encode()
        path = tmp_path / "request.json"
        path.write_bytes(payload)
        assert probe.load_request(str(path), hashlib.sha256(payload).hexdigest()) == _request()
        with pytest.raises(ValueError):
            probe.load_request(str(path), "0" * 64)


# --------------------------------------------------------------------------
# worker: identity, metadata and per-leg reads inside the owned session
# --------------------------------------------------------------------------


class TestSessionGapCapture:
    def test_prior_quote_selected_only_with_resumption_proof(self) -> None:
        prior = _tick(_CLOSE, offset_ms=-47 * 3600 * 1000, bid=125.0)
        later = _tick(_CLOSE, offset_ms=5000, bid=999.0)
        result = probe.read_conversion_quotes(FakeMt5({"USDJPY": [prior, later]}), _request())
        assert result["quotes"]["USDJPY"] == [
            {"time_utc": "2020-04-01T10:00:00Z", "bid": 125.0, "ask": 125.1}]
        assert result["session_gap_closes"] == {"USDJPY": [_CLOSE]}

    @pytest.mark.parametrize("offsets", [(-47 * 3600 * 1000,),
                                           (-97 * 3600 * 1000, 5000)])
    def test_missing_proof_or_expired_prior_refuses(self, offsets) -> None:
        mt5 = FakeMt5({"USDJPY": [_tick(_CLOSE, offset_ms=n) for n in offsets]})
        with pytest.raises(probe.ProbeRefusal):
            probe.read_conversion_quotes(mt5, _request())

    @pytest.mark.parametrize("case,reason", [
        ("invalid", "quote_missing"),
        ("merged", "quote_missing"),
        ("expired", "quote_unavailable"),
    ])
    def test_a_close_that_is_not_a_session_gap_keeps_its_strict_refusal(self, case, reason) -> None:
        request = _request()
        if case == "invalid":
            rows = [_tick(_CLOSE, offset_ms=0, bid=-1)]
        elif case == "merged":
            request["closes_utc"].append("2020-04-03T09:00:30Z")
            rows = [_tick(_CLOSE, offset_ms=-60_000)]
        else:
            rows = [_tick(_CLOSE, offset_ms=-96 * 3600 * 1000 - 1),
                    _tick(_CLOSE, offset_ms=5000)]
        with pytest.raises(probe.ProbeRefusal) as caught:
            probe.read_conversion_quotes(FakeMt5({"USDJPY": rows}), request)
        assert caught.value.reason_code == reason

    def test_a_resumption_one_millisecond_after_the_close_is_proof_not_price(self) -> None:
        rows = [_tick(_CLOSE, offset_ms=-3_600_000, bid=125.0),
                _tick(_CLOSE, offset_ms=1, bid=999.0)]

        def inclusive(_symbol, start, end):
            low, high = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
            return [row for row in rows if low <= row["time_msc"] <= high]

        result = probe.read_conversion_quotes(FakeMt5(), _request(), copy_ticks=inclusive)
        assert result["quotes"]["USDJPY"] == [
            {"time_utc": "2020-04-03T08:00:00Z", "bid": 125.0, "ask": 125.1}]
        assert result["session_gap_closes"] == {"USDJPY": [_CLOSE]}

    def test_a_merged_window_is_normalized_once_for_fresh_closes(self, monkeypatch) -> None:
        closes = ["2020-04-03T09:00:00Z", "2020-04-03T09:00:20Z", "2020-04-03T09:00:40Z",
                  "2020-04-03T09:01:00Z", "2020-04-03T09:01:20Z"]
        calls = []
        original = probe._valid_rows

        def counting(rows):
            calls.append(1)
            return original(rows)

        monkeypatch.setattr(probe, "_valid_rows", counting)
        result = probe.read_conversion_quotes(
            FakeMt5({"USDJPY": ticks_for(closes)}), _request(closes_utc=closes))
        assert "session_gap_closes" not in result
        assert len(probe._windows([probe.parse_utc(c) for c in closes])) == 1
        assert len(calls) == 1

    def test_fresh_quote_does_not_change_worker_shape(self) -> None:
        result = probe.read_conversion_quotes(FakeMt5({"USDJPY": ticks_for([_CLOSE])}), _request())
        assert "session_gap_closes" not in result



class _ServerClockMt5(FakeMt5):
    """A native provider that stores, reads and stamps ticks in broker-server wall time."""

    def __init__(self, real_ticks: dict[str, list[dict]], clock: str) -> None:
        from rtb.broker_clock import BrokerClock

        self.clock = BrokerClock.from_reference(clock)
        stored = {symbol: [self._to_server(row) for row in rows]
                  for symbol, rows in real_ticks.items()}
        super().__init__(stored)

    def _to_server(self, row: dict) -> dict:
        instant = datetime.fromtimestamp(row["time_msc"] / 1000, UTC)
        shift = int(self.clock.utc_offset_at(instant).total_seconds() * 1000)
        return {**row, "time_msc": row["time_msc"] + shift}


_DARWINEX_CLOCK = ('{"daylight_schedule_timezone":"America/New_York",'
                   '"daylight_utc_offset_minutes":180,"kind":"dst_schedule",'
                   '"standard_utc_offset_minutes":120}')


class TestServerClockCapture:
    def test_the_real_tick_at_the_true_close_is_selected_and_stamped_in_utc(self) -> None:
        real = _tick(_CLOSE, offset_ms=-5_000, bid=125.0)
        # Stored raw at server stamp close - 5 s: a read left in true UTC selects it.
        decoy = _tick(_CLOSE, offset_ms=-5_000, bid=999.0)
        mt5 = _ServerClockMt5({"USDJPY": [real]}, "Etc/GMT-2")
        mt5.ticks["USDJPY"].append(decoy)
        mt5.ticks["USDJPY"].sort(key=lambda row: row["time_msc"])
        result = probe.read_conversion_quotes(mt5, _request(server_clock="Etc/GMT-2"))
        assert result["quotes"]["USDJPY"] == [
            {"time_utc": "2020-04-03T08:59:55Z", "bid": 125.0, "ask": 125.1}]
        assert "session_gap_closes" not in result

    def test_a_session_open_close_is_captured_from_the_post_open_tick(self) -> None:
        close = "2022-02-20T22:57:40Z"
        friday = _tick("2022-02-18T21:54:59Z", offset_ms=0, bid=115.0)
        opened = _tick(close, offset_ms=-5_000, bid=115.2)
        mt5 = _ServerClockMt5({"USDJPY": [friday, opened]}, _DARWINEX_CLOCK)
        result = probe.read_conversion_quotes(
            mt5, _request(closes_utc=[close], server_clock=_DARWINEX_CLOCK))
        assert result["quotes"]["USDJPY"] == [
            {"time_utc": "2022-02-20T22:57:35Z", "bid": 115.2, "ask": 115.3}]
        assert "session_gap_closes" not in result

    @pytest.mark.parametrize("close,quote", [
        ("2024-01-10T12:00:00Z", "2024-01-10T11:59:50Z"),
        ("2024-07-10T12:00:00Z", "2024-07-10T11:59:50Z"),
    ], ids=["standard-time", "daylight-time"])
    def test_both_sides_of_a_dst_schedule_convert(self, close, quote) -> None:
        mt5 = _ServerClockMt5({"USDJPY": [_tick(close, offset_ms=-10_000)]}, _DARWINEX_CLOCK)
        result = probe.read_conversion_quotes(
            mt5, _request(closes_utc=[close], server_clock=_DARWINEX_CLOCK))
        assert result["quotes"]["USDJPY"][0]["time_utc"] == quote

    def test_a_window_folded_by_the_dst_change_refuses(self) -> None:
        close = "2024-11-03T06:00:30Z"  # New York leaves daylight time at 06:00Z
        mt5 = _ServerClockMt5({"USDJPY": [_tick(close, offset_ms=-10_000)]}, _DARWINEX_CLOCK)
        with pytest.raises(probe.ProbeRefusal) as caught:
            probe.read_conversion_quotes(
                mt5, _request(closes_utc=[close], server_clock=_DARWINEX_CLOCK))
        assert caught.value.reason_code == "quote_missing"

    @pytest.mark.parametrize("close,real_tick", [
        ("2024-11-03T05:30:00Z", "2024-11-03T06:29:50Z"),  # first pass of the repeated hour
        ("2024-11-03T06:30:00Z", "2024-11-03T05:29:50Z"),  # second pass of the repeated hour
    ], ids=["future-tick", "stale-tick"])
    def test_a_window_inside_the_repeated_hour_refuses(self, close, real_tick) -> None:
        mt5 = _ServerClockMt5({"USDJPY": [_tick(real_tick, offset_ms=0, bid=777.0)]},
                              _DARWINEX_CLOCK)
        with pytest.raises(probe.ProbeRefusal) as caught:
            probe.read_conversion_quotes(
                mt5, _request(closes_utc=[close], server_clock=_DARWINEX_CLOCK))
        assert caught.value.reason_code == "quote_missing"

    def test_a_window_across_the_spring_gap_converts_each_row(self) -> None:
        # New York enters daylight time at 2024-03-10T07:00Z: server wall jumps 09:00 -> 10:00.
        close = "2024-03-10T07:00:20Z"
        before = _tick("2024-03-10T06:59:50Z", offset_ms=0, bid=147.0)
        after = _tick("2024-03-10T07:00:10Z", offset_ms=0, bid=147.1)
        mt5 = _ServerClockMt5({"USDJPY": [before, after]}, _DARWINEX_CLOCK)
        result = probe.read_conversion_quotes(
            mt5, _request(closes_utc=[close], server_clock=_DARWINEX_CLOCK))
        assert result["quotes"]["USDJPY"] == [
            {"time_utc": "2024-03-10T07:00:10Z", "bid": 147.1, "ask": 147.2}]

    def test_a_utc_clock_reads_exactly_the_requested_window(self) -> None:
        mt5 = FakeMt5({"USDJPY": ticks_for([_CLOSE])})
        probe.read_conversion_quotes(mt5, _request())
        assert [(start, end) for _symbol, start, end, _flags in mt5.calls] == [
            (probe.parse_utc("2020-04-03T08:59:00Z"),
             probe.parse_utc(_CLOSE) + timedelta(milliseconds=1))]

class TestWorkerSession:
    def test_identity_is_observed_freshly_and_the_login_is_never_read(self) -> None:
        mt5 = FakeMt5({"USDJPY": ticks_for([_CLOSE])})
        result = probe.read_conversion_quotes(mt5, _request())
        assert result["observed"] == IDENTITY
        assert result["quotes"] == {"USDJPY": [
            {"time_utc": "2020-04-03T08:59:55Z", "bid": 125.0, "ask": 125.1}]}

    @pytest.mark.parametrize("mt5", [
        FakeMt5(account=SimpleNamespace(currency="EUR", company="Darwinex",
                                        server="Darwinex-Demo")),
        FakeMt5(account=SimpleNamespace(currency="USD", company="Other",
                                        server="Darwinex-Demo")),
        FakeMt5(build=5371),
    ], ids=["account-currency", "broker", "terminal-build"])
    def test_a_different_identity_is_refused_before_any_tick_read(self, mt5) -> None:
        with pytest.raises(probe.ProbeRefusal) as caught:
            probe.read_conversion_quotes(mt5, _request())
        assert caught.value.reason_code == "identity_mismatch"
        assert mt5.calls == []

    @pytest.mark.parametrize("symbols", [
        {"USDJPY": {**USDJPY, "currency_profit": "CHF"}},
        {"USDJPY": {**USDJPY, "trade_calc_mode": 2}},
    ], ids=["profit-currency", "calc-mode"])
    def test_changed_route_metadata_is_refused(self, symbols) -> None:
        mt5 = FakeMt5(symbols=symbols)
        with pytest.raises(probe.ProbeRefusal, match="metadata_mismatch"):
            probe.read_conversion_quotes(mt5, _request())
        assert mt5.calls == []

    def test_a_missing_route_symbol_is_refused(self) -> None:
        mt5 = FakeMt5()
        with pytest.raises(probe.ProbeRefusal, match="metadata_mismatch"):
            probe.read_conversion_quotes(mt5, _request(instruments=[
                {**USDJPY, "symbol": "USDJPY.x"}]))

    def test_a_cross_reads_each_leg_at_the_same_close(self) -> None:
        mt5 = FakeMt5({"EURUSD": ticks_for([_CLOSE], bid=1.1),
                       "EURJPY": ticks_for([_CLOSE], bid=140.0)})
        result = probe.read_conversion_quotes(mt5, _request(instruments=[EURJPY, EURUSD]))
        assert sorted(result["quotes"]) == ["EURJPY", "EURUSD"]
        assert {series[0]["time_utc"] for series in result["quotes"].values()} == {
            "2020-04-03T08:59:55Z"}
        assert [call[0] for call in mt5.calls] == ["EURJPY", "EURUSD"]

    def test_overlapping_windows_are_read_once_and_quotes_deduplicated(self) -> None:
        closes = ["2020-04-03T09:00:00Z", "2020-04-03T09:00:10Z"]
        tick = _tick(closes[0], offset_ms=-1_000)  # selected by both closes
        mt5 = FakeMt5({"USDJPY": [tick]})
        result = probe.read_conversion_quotes(mt5, _request(closes_utc=closes))
        assert len(mt5.calls) == 1
        assert mt5.calls[0][1:3] == (probe.parse_utc(closes[0]) - timedelta(seconds=60),
                                    probe.parse_utc(closes[1]) + timedelta(milliseconds=1))
        assert result["quotes"]["USDJPY"] == [
            {"time_utc": "2020-04-03T08:59:59Z", "bid": 125.0, "ask": 125.1}]

    def test_a_provider_returning_later_or_older_ticks_never_supplies_them(self) -> None:
        mt5 = FakeMt5({"USDJPY": [_tick(_CLOSE, offset_ms=-61_000),
                                   _tick(_CLOSE, offset_ms=500)]}, loose=True)
        with pytest.raises(probe.ProbeRefusal, match="quote_missing"):
            probe.read_conversion_quotes(mt5, _request())

    def test_an_empty_provider_window_is_unavailable(self) -> None:
        with pytest.raises(probe.ProbeRefusal, match="quote_unavailable"):
            probe.read_conversion_quotes(FakeMt5(), _request())


# --------------------------------------------------------------------------
# worker process and supervisor: IPC, sanitizing, deadline and cleanup
# --------------------------------------------------------------------------


def _supervise(launcher, mt5, **changes):
    launcher.mt5 = mt5
    request = _request(**changes)
    return process.read_owned_conversion_quotes(
        request["terminal_path"], expected=request["expected"],
        instruments=request["instruments"], closes_utc=request["closes_utc"],
        server_clock=request["server_clock"], timeout=changes.get("timeout_seconds", 5.0))


class TestSupervisor:
    def test_main_module_handles_canonical_probe_refusal(self, monkeypatch, tmp_path, capsys):
        import runpy
        import sys

        payload = probe.canonical(_request()).encode()
        path = tmp_path / "request.json"
        path.write_bytes(payload)
        monkeypatch.setattr(sys, "argv", ["conversion_quote_probe", str(path),
                                        hashlib.sha256(payload).hexdigest()])

        def refuse(_request):
            raise probe.ProbeRefusal("quote_unavailable")

        monkeypatch.setattr(process, "_read_conversion_quotes_in_process", refuse)
        with pytest.raises(SystemExit) as caught:
            runpy.run_module("rtb.tester.conversion_quote_probe", run_name="__main__")
        assert caught.value.code == 2
        assert json.loads(capsys.readouterr().out) == {
            "kind": "error", "phase": "reader", "reason_code": "quote_unavailable"}

    def test_one_worker_returns_the_selected_quotes_and_removes_its_request(
        self, launcher
    ) -> None:
        result = _supervise(launcher, FakeMt5({"USDJPY": ticks_for([_CLOSE])}))
        assert result["quotes"]["USDJPY"][0]["bid"] == 125.0
        assert len(launcher.launched) == 1 and launcher.launched[0].closed
        assert not launcher.request_files[0].exists()
        assert not launcher.request_files[0].parent.exists()

    def test_a_worker_refusal_crosses_as_a_reason_code_only(self, launcher) -> None:
        with pytest.raises(ConversionQuoteProbeError) as caught:
            _supervise(launcher, FakeMt5(build=5371))
        assert (caught.value.phase, caught.value.reason_code) == ("reader", "identity_mismatch")

    def test_provider_text_is_never_relayed(self, launcher, monkeypatch) -> None:
        def explode(_request):
            raise RuntimeError("secret C:/Users/x login=123456 provider detail")

        monkeypatch.setattr(process, "_read_conversion_quotes_in_process", explode)
        with pytest.raises(ConversionQuoteProbeError) as caught:
            _supervise(launcher, FakeMt5())
        assert caught.value.reason_code == "reader_failed"
        assert "secret" not in str(caught.value) and "123456" not in str(caught.value)

    def test_the_deadline_terminates_the_worker(self, launcher) -> None:
        launcher.hang = True
        with pytest.raises(ConversionQuoteProbeError) as caught:
            _supervise(launcher, FakeMt5(), timeout_seconds=0.05)
        assert caught.value.phase == "timeout"
        assert launcher.launched[0].terminated.is_set()
        assert not launcher.request_files[0].exists()

    def test_unverified_ownership_is_refused(self, launcher) -> None:
        launcher.verified = False
        with pytest.raises(ConversionQuoteProbeError) as caught:
            _supervise(launcher, FakeMt5({"USDJPY": ticks_for([_CLOSE])}))
        assert caught.value.phase == "ownership"

    @pytest.mark.parametrize(("mutate", "reason"), [
        (lambda item: item.update(observed={**IDENTITY, "data_server": "Other"}),
         "identity_mismatch"),
        (lambda item: item.update(instruments=[{**USDJPY, "trade_calc_mode": 5}]),
         "metadata_mismatch"),
        (lambda item: item["quotes"]["USDJPY"][0].update(time_utc="2020-04-03T09:00:01Z"),
         "result_invalid"),
        (lambda item: item["quotes"]["USDJPY"][0].update(bid=1), "result_invalid"),
        (lambda item: item.update(request_sha256="0" * 64), "result_invalid"),
    ], ids=["identity", "metadata", "future-quote", "integer-price", "request-identity"])
    def test_a_tampered_worker_result_is_refused(self, launcher, monkeypatch, mutate,
                                                 reason) -> None:
        def main(argv):
            result = probe.read_conversion_quotes(
                launcher.mt5, probe.load_request(argv[0], argv[1]))
            item = {"kind": "result", "request_sha256": argv[1], **result}
            mutate(item)
            print(probe.canonical(item), flush=True)
            return 0

        monkeypatch.setattr(probe, "main", main)
        with pytest.raises(ConversionQuoteProbeError) as caught:
            _supervise(launcher, FakeMt5({"USDJPY": ticks_for([_CLOSE])}))
        assert (caught.value.phase, caught.value.reason_code) == ("output", reason)

    def test_a_foreign_terminal_is_refused_and_left_untouched(self, monkeypatch) -> None:
        terminal = "C:/MT5/Research-01/terminal64.exe"
        foreign = SimpleNamespace(pid=4242, executable_path=terminal)
        monkeypatch.setattr(process, "list_terminal_processes", lambda: (foreign,))
        import rtb.owned_process as owned_process

        def forbidden(*_args, **_kwargs):
            raise AssertionError("an owned terminal was launched beside a foreign one")

        monkeypatch.setattr(owned_process, "OwnedProcessLauncher", forbidden)
        with pytest.raises(probe.ProbeRefusal) as caught:
            process._read_conversion_quotes_in_process(_request(terminal_path=terminal))
        assert caught.value.reason_code == "terminal_unavailable"


# --------------------------------------------------------------------------
# storage: the shared close derivation and route agreement
# --------------------------------------------------------------------------


def _document(conn, campaign, backtest_id, *, instruments=(USDJPY,), quotes=None):
    profile_id = ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id
    projection = ExecutionProfileRepository(conn).runtime_projection(profile_id)
    closes = baseline_closes(conn, backtest_id)
    symbol = instruments[0]["symbol"]
    return {
        "version": 1, "profile_sha256": projection.campaign_profile_sha256,
        "account_currency": "USD", "profit_currency": "JPY",
        "profile_symbol": projection.runtime_profile.symbol,
        "window_from_utc": closes[0], "window_to_utc": closes[-1],
        "instruments": list(instruments),
        "quotes": quotes or {symbol: [{"time_utc": close, "bid": 125.0, "ask": 125.1}
                                      for close in closes]},
    }


def _record(conn, campaign, candidate, backtest_id, document):
    return record_evidence(
        conn, candidate_id=candidate.id, backtest_id=backtest_id, document=document,
        provenance={"capture_kind": "synthetic"},
        authority=load_professional_evidence_authority(required=True),
        recorded_at_utc="2020-07-01T00:00:00Z")


class TestSessionGapStorage:
    def test_capture_record_reload_and_compact_rejection(self, conn, tmp_path, launcher):
        _, campaign = bind_campaign(conn, "camp_gap")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_gap")
        closes = baseline_closes(conn, backtest_id)
        first = closes[0]
        ticks = ticks_for(closes[1:]) + [
            _tick(first, offset_ms=-47 * 3600 * 1000), _tick(first, offset_ms=5000)]
        launcher.mt5 = FakeMt5({"USDJPY": ticks})
        stored = build_cost_conversion_capture_producer(owned_boundary(tmp_path))(
            conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id,
            now_fn=lambda: "2020-08-01T00:00:00Z")
        evidence = load_bound_evidence(conn, candidate_id=candidate.id, backtest_id=backtest_id,
                                       authority=load_professional_evidence_authority())
        assert evidence.sha256 == stored.evidence_sha256
        assert evidence.quote_at_or_before("USDJPY", probe.parse_utc(first)).time == (
            probe.parse_utc(first) - timedelta(hours=47))
        assert evidence.session_gap_closes == {"USDJPY": frozenset({probe.parse_utc(first)})}

    @pytest.mark.parametrize("change", ["unlisted", "fresh", "too_old", "foreign", "unsorted"])
    def test_invalid_v2_refuses_without_writes(self, conn, change):
        _, campaign = bind_campaign(conn, "camp_badgap")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_badgap")
        closes = baseline_closes(conn, backtest_id)
        document = _document(conn, campaign, backtest_id)
        first = probe.parse_utc(closes[0])
        document["window_from_utc"] = probe.utc_text(first - timedelta(hours=97))
        document["version"] = 2
        document["session_gap_closes"] = {"USDJPY": [closes[0]]}
        document["quotes"]["USDJPY"][0]["time_utc"] = probe.utc_text(first - timedelta(hours=47))
        if change == "unlisted":
            document["session_gap_closes"] = {"USDJPY": [closes[-1]]}
        elif change == "fresh":
            document["quotes"]["USDJPY"][0]["time_utc"] = closes[0]
        elif change == "too_old":
            document["quotes"]["USDJPY"][0]["time_utc"] = probe.utc_text(
                first - timedelta(hours=97))
        elif change == "foreign":
            document["session_gap_closes"] = {
                "USDJPY": [probe.utc_text(first - timedelta(seconds=1))]}
        else:
            document["session_gap_closes"] = {"USDJPY": [closes[-1], closes[0]]}
        before = table_counts(conn)
        from rtb.robustness.conversion import ConversionEvidenceError

        with pytest.raises((CostCoverageError, ConversionEvidenceError)):
            _record(conn, campaign, candidate, backtest_id, document)
        assert table_counts(conn) == before


class TestStorageTarget:
    def test_the_capture_target_carries_the_closes_recording_requires(self, conn) -> None:
        _config, campaign = bind_campaign(conn, "camp_target")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_target")
        target = conversion_capture_target(conn, candidate_id=candidate.id,
                                           backtest_id=backtest_id)
        assert list(target.closes) == baseline_closes(conn, backtest_id)
        assert [item.symbol for item in target.route] == ["USDJPY"]
        assert target.expected_identity == IDENTITY
        stored = _record(conn, campaign, candidate, backtest_id,
                         _document(conn, campaign, backtest_id))
        assert stored.closes == target.closes

    def test_evidence_must_follow_the_profiles_observed_route(self, conn) -> None:
        _config, campaign = bind_campaign(conn, "camp_route")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_route")
        other = {**USDJPY, "symbol": "USDJPY.x"}
        before = table_counts(conn)
        with pytest.raises(CostConversionEvidenceError, match="observed conversion route"):
            _record(conn, campaign, candidate, backtest_id,
                    _document(conn, campaign, backtest_id, instruments=(other,)))
        assert table_counts(conn) == before

    def test_a_profile_without_a_route_keeps_the_prior_rule(self, conn) -> None:
        _config, campaign = bind_campaign(conn, "camp_legacy", profile=route_profile(None))
        candidate, backtest_id = make_candidate(conn, campaign, "cand_legacy")
        other = {**USDJPY, "symbol": "USDJPY.x"}
        stored = _record(conn, campaign, candidate, backtest_id,
                         _document(conn, campaign, backtest_id, instruments=(other,)))
        assert stored.binding_id > 0


# --------------------------------------------------------------------------
# producer: one capture, one authenticated batch, nothing partial
# --------------------------------------------------------------------------


class TestCaptureProducer:
    def test_a_capture_records_one_authenticated_compact_batch(self, conn, tmp_path,
                                                               launcher) -> None:
        _config, campaign = bind_campaign(conn, "camp_capture")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_capture")
        closes = baseline_closes(conn, backtest_id)
        launcher.mt5 = FakeMt5({"USDJPY": ticks_for(closes, symbol_offsets=(-20_000, -5_000))})
        capture = build_cost_conversion_capture_producer(owned_boundary(tmp_path))
        stored = capture(conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id,
                         now_fn=lambda: "2020-08-01T00:00:00Z")
        assert len(launcher.launched) == 1
        row = conn.execute("SELECT document_json, provenance_json FROM "
                           "cost_conversion_evidence").fetchone()
        document, provenance = json.loads(row[0]), json.loads(row[1])
        assert document["instruments"] == [USDJPY]
        assert len(document["quotes"]["USDJPY"]) == len(closes)  # only the selected quotes
        assert {quote["bid"] for quote in document["quotes"]["USDJPY"]} == {125.0}
        assert provenance["capture_kind"] == "owned_exact_close_v1"
        assert {key: provenance[key] for key in IDENTITY} == IDENTITY
        assert "login" not in row[1]
        evidence = load_bound_evidence(conn, candidate_id=candidate.id, backtest_id=backtest_id,
                                       authority=load_professional_evidence_authority())
        assert evidence is not None and evidence.sha256 == stored.evidence_sha256

    def test_the_operator_deadline_bounds_the_worker(self, tmp_path, monkeypatch) -> None:
        seen = {}

        def read(path, **kwargs):
            seen.update(kwargs, path=path)
            return {}

        import rtb.tester as tester_facade

        monkeypatch.setattr(tester_facade, "read_owned_conversion_quotes", read)
        owned_boundary(tmp_path, remaining=42.5).read_conversion_quotes(
            expected=IDENTITY, instruments=[USDJPY], closes_utc=[_CLOSE],
            server_clock="Etc/GMT-2")
        assert seen["timeout"] == 42.5
        assert seen["server_clock"] == "Etc/GMT-2"
        assert seen["path"] == tmp_path / "terminal" / "terminal64.exe"
        unbounded = OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path,
                                                 copy_ticks_range=object())
        with pytest.raises(RuntimeError, match="deadline"):
            unbounded.read_conversion_quotes(expected=IDENTITY, instruments=[USDJPY],
                                             closes_utc=[_CLOSE], server_clock="Etc/UTC")

    @pytest.mark.parametrize("mt5", [
        FakeMt5(),                                                   # no ticks at all
        FakeMt5({"USDJPY": [{"time_msc": 0, "bid": 1.0, "ask": 1.1}]}),  # only stale ticks
    ], ids=["provider-empty", "stale"])
    def test_unavailable_quotes_are_a_resumable_refusal_with_nothing_recorded(
        self, conn, tmp_path, launcher, mt5
    ) -> None:
        _config, campaign = bind_campaign(conn, "camp_missing")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_missing")
        launcher.mt5 = mt5
        before = table_counts(conn)
        with pytest.raises(ConversionCaptureUnavailableError) as caught:
            build_cost_conversion_capture_producer(owned_boundary(tmp_path))(
                conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id,
                now_fn=lambda: "2020-08-01T00:00:00Z")
        assert isinstance(caught.value, CostCoverageError)
        assert isinstance(caught.value, NONRETRYABLE_INCONCLUSIVE)
        assert table_counts(conn) == before

    def test_a_different_terminal_identity_is_an_invariant_refusal(self, conn, tmp_path,
                                                                   launcher) -> None:
        _config, campaign = bind_campaign(conn, "camp_identity")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_identity")
        launcher.mt5 = FakeMt5({"USDJPY": ticks_for(baseline_closes(conn, backtest_id))},
                               build=5371)
        before = table_counts(conn)
        with pytest.raises(InputBindingError, match="identity_mismatch"):
            build_cost_conversion_capture_producer(owned_boundary(tmp_path))(
                conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id,
                now_fn=lambda: "2020-08-01T00:00:00Z")
        assert table_counts(conn) == before

    def test_a_backtest_other_than_the_baseline_is_refused_before_any_read(self, conn) -> None:
        _config, campaign = bind_campaign(conn, "camp_wrong")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_wrong")

        class Forbidden:
            def read_conversion_quotes(self, **_kwargs):
                raise AssertionError("a terminal was read for a foreign input")

        capture = build_cost_conversion_capture_producer(Forbidden())
        with pytest.raises(InputBindingError, match="baseline"):
            capture(conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id + 999,
                    now_fn=lambda: "2020-08-01T00:00:00Z")
        _other_config, other = bind_campaign(conn, "camp_other")
        with pytest.raises(InputBindingError, match="does not belong"):
            capture(conn, campaign=other, candidate=candidate, backtest_id=backtest_id,
                    now_fn=lambda: "2020-08-01T00:00:00Z")

    def test_a_profile_without_a_route_is_never_read(self, conn) -> None:
        _config, campaign = bind_campaign(conn, "camp_noroute", profile=route_profile(None))
        candidate, backtest_id = make_candidate(conn, campaign, "cand_noroute")

        class Forbidden:
            def read_conversion_quotes(self, **_kwargs):
                raise AssertionError("a terminal was read without an observed route")

        with pytest.raises(CostCoverageError, match="no observed currency conversion route"):
            build_cost_conversion_capture_producer(Forbidden())(
                conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id,
                now_fn=lambda: "2020-08-01T00:00:00Z")


# --------------------------------------------------------------------------
# driver trigger: before Monte Carlo, only when needed, once
# --------------------------------------------------------------------------


class CountingCapture:
    def __init__(self, inner=None) -> None:
        self.inner, self.calls = inner, 0

    def __call__(self, conn, **kwargs):
        self.calls += 1
        if self.inner is None:
            raise AssertionError("capture was not expected")
        return self.inner(conn, **kwargs)


class TestDriverTrigger:
    def test_a_missing_proof_is_captured_once_before_monte_carlo(self, conn, tmp_path,
                                                                 launcher) -> None:
        config, campaign = bind_campaign(conn, "camp_drive")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_drive")
        launcher.mt5 = FakeMt5({"USDJPY": ticks_for(baseline_closes(conn, backtest_id))})
        capture = CountingCapture(build_cost_conversion_capture_producer(owned_boundary(tmp_path)))
        measure(conn, campaign, candidate, config,
                SimpleNamespace(report_sink=None, cost_conversion_capture_fn=capture))
        assert capture.calls == 1
        row = MonteCarloResultRepository(conn).get(candidate.id)
        assert row is not None and row.backtest_id == backtest_id
        assert json.loads(row.result_json)["cost_stress"]["model"] == "additional_adverse_cost_v2"

    def test_bound_evidence_is_reused_and_never_recaptured(self, conn) -> None:
        config, campaign = bind_campaign(conn, "camp_reuse")
        candidate, backtest_id = make_candidate(conn, campaign, "cand_reuse")
        _record(conn, campaign, candidate, backtest_id, _document(conn, campaign, backtest_id))
        capture = CountingCapture()
        measure(conn, campaign, candidate, config,
                SimpleNamespace(report_sink=None, cost_conversion_capture_fn=capture))
        assert capture.calls == 0
        assert MonteCarloResultRepository(conn).get(candidate.id) is not None

    def test_a_failed_capture_writes_no_result_and_no_partial_proof(self, conn, tmp_path,
                                                                    launcher) -> None:
        config, campaign = bind_campaign(conn, "camp_fail")
        candidate, _backtest_id = make_candidate(conn, campaign, "cand_fail")
        launcher.mt5 = FakeMt5()
        capture = CountingCapture(build_cost_conversion_capture_producer(owned_boundary(tmp_path)))
        before = table_counts(conn)
        with pytest.raises(CostCoverageError) as caught:
            measure(conn, campaign, candidate, config,
                    SimpleNamespace(report_sink=None, cost_conversion_capture_fn=capture))
        assert isinstance(caught.value, NONRETRYABLE_INCONCLUSIVE)
        assert capture.calls == 1
        assert table_counts(conn) == before

    def test_same_currency_and_no_stress_capture_and_read_nothing(self, conn,
                                                                  monkeypatch) -> None:
        import rtb.storage.cost_conversion as storage
        import rtb.storage.evidence as evidence

        def forbidden(*_args, **_kwargs):
            raise AssertionError("conversion evidence or authority was read")

        monkeypatch.setattr(storage, "load_bound_evidence", forbidden)
        monkeypatch.setattr(evidence, "load_professional_evidence_authority", forbidden)
        capture = CountingCapture()
        deps = SimpleNamespace(report_sink=None, cost_conversion_capture_fn=capture)
        config, campaign = bind_campaign(conn, "camp_usd", profile=_profile())
        candidate, _ = make_candidate(conn, campaign, "cand_usd")
        measure(conn, campaign, candidate, config, deps)
        plain = gate_fixtures._config()
        _, unstressed = bind_campaign(conn, "camp_plain", config=plain)
        plain_candidate, _ = make_candidate(conn, unstressed, "cand_plain")
        measure(conn, unstressed, plain_candidate, plain, deps)
        assert capture.calls == 0

    def test_without_a_wired_producer_the_prior_refusal_stands(self, conn) -> None:
        config, campaign = bind_campaign(conn, "camp_unwired")
        candidate, _ = make_candidate(conn, campaign, "cand_unwired")
        with pytest.raises(CostCoverageError, match="capture it for this evaluated input"):
            measure(conn, campaign, candidate, config, SimpleNamespace(report_sink=None))


# --------------------------------------------------------------------------
# composition root
# --------------------------------------------------------------------------


def test_the_orchestrator_root_wires_the_capture_to_its_owned_boundary(tmp_path) -> None:
    from rtb.orchestrator.__main__ import _build_tester_deps

    boundary = owned_boundary(tmp_path)
    args = SimpleNamespace(tick_pin_terminal_dir=str(tmp_path), oos_spend_confirmed=False,
                           no_report=True)
    deps = _build_tester_deps(args, None, professional_boundary=boundary)
    closure = inspect.getclosurevars(deps.cost_conversion_capture_fn).nonlocals
    assert closure["boundary"] is boundary


def test_a_tampered_worker_identity_is_an_invariant_refusal(conn, tmp_path, launcher,
                                                           monkeypatch) -> None:
    """Independent-verification regression (FX4b B2): a worker result whose
    observed identity disagrees with the request is not missing data."""
    _config, campaign = bind_campaign(conn, "camp_tampered")
    candidate, backtest_id = make_candidate(conn, campaign, "cand_tampered")
    launcher.mt5 = FakeMt5({"USDJPY": ticks_for(baseline_closes(conn, backtest_id))})

    def tamper(request):
        result = probe.read_conversion_quotes(launcher.mt5, request)
        result["observed"]["terminal_build"] = 9999
        return result

    monkeypatch.setattr(process, "_read_conversion_quotes_in_process", tamper)
    before = hashlib.sha256(conn.serialize()).digest()
    with pytest.raises(InputBindingError, match="identity_mismatch"):
        build_cost_conversion_capture_producer(owned_boundary(tmp_path))(
            conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id,
            now_fn=lambda: "2026-01-03T00:00:00Z")
    assert hashlib.sha256(conn.serialize()).digest() == before


def _two_capture_inputs(conn, tmp_path, launcher, monkeypatch):
    _, first_campaign = bind_campaign(conn, "camp_first")
    _, second_campaign = bind_campaign(conn, "camp_second")
    first, first_backtest = make_candidate(conn, first_campaign, "cand_first")
    second, second_backtest = make_candidate(conn, second_campaign, "cand_second")
    closes = baseline_closes(conn, first_backtest)
    launcher.mt5 = FakeMt5({"USDJPY": ticks_for(closes)})
    times = iter((datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)))
    monkeypatch.setattr(process, "_read_conversion_quotes_in_process", lambda request:
                        probe.read_conversion_quotes(launcher.mt5, request,
                                                     now=lambda: next(times)))
    capture = build_cost_conversion_capture_producer(owned_boundary(tmp_path))
    capture(conn, campaign=first_campaign, candidate=first, backtest_id=first_backtest,
            now_fn=lambda: "2026-01-03T00:00:00Z")
    return closes, lambda: capture(conn, campaign=second_campaign, candidate=second,
                                   backtest_id=second_backtest,
                                   now_fn=lambda: "2026-01-03T00:00:00Z")


def test_a_different_document_keeps_its_fresh_provenance(conn, tmp_path, launcher,
                                                         monkeypatch) -> None:
    from rtb.storage.cost_conversion import recorded_provenance

    closes, second = _two_capture_inputs(conn, tmp_path, launcher, monkeypatch)
    original = conn.execute(
        "SELECT document_json, provenance_json FROM cost_conversion_evidence").fetchone()
    launcher.mt5.ticks = {"USDJPY": ticks_for(closes, bid=126.0)}
    second()
    rows = conn.execute(
        "SELECT document_json, provenance_json FROM cost_conversion_evidence ORDER BY id"
    ).fetchall()
    assert len(rows) == 2 and rows[0] == original
    documents = [json.loads(row[0]) for row in rows]
    assert documents[0] != documents[1]
    assert [recorded_provenance(conn, document)["observed_at_utc"]
            for document in documents] == ["2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"]
    assert conn.execute(
        "SELECT count(*) FROM cost_conversion_evidence_bindings").fetchone() == (2,)


def test_forged_recorded_evidence_is_never_reused(conn, tmp_path, launcher,
                                                  monkeypatch) -> None:
    _, second = _two_capture_inputs(conn, tmp_path, launcher, monkeypatch)
    for (name,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' "
        "AND tbl_name='cost_conversion_evidence'"
    ).fetchall():
        conn.execute(f'DROP TRIGGER "{name}"')  # test-only tampering of a write-once row
    conn.execute("UPDATE cost_conversion_evidence SET authority_signature = ?", ("0" * 64,))
    before = hashlib.sha256(conn.serialize()).digest()
    counts = table_counts(conn)
    with pytest.raises(CostConversionEvidenceError, match="signature does not verify"):
        second()
    assert hashlib.sha256(conn.serialize()).digest() == before
    assert table_counts(conn) == counts and counts[:2] == (1, 1)
