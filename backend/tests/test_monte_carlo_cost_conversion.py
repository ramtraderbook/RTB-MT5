"""Historical FX conversion of the declared Monte Carlo cost stress (T2 / FX1).

The extra spread cost is owed in the instrument's profit currency P and paid in
the account currency A. It is converted with the historical quote in effect at
each trade close: the latest quote at or before the exit, at most 60 seconds
old, ask for a P/A leg and 1/bid for an A/P leg, legs multiplied for a cross.

Every quote and instrument fact below is SYNTHETIC test evidence. None of it is
an operational rate or broker fact.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
from datetime import UTC, datetime, timedelta

import pytest

from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.conversion import (
    MAX_QUOTE_AGE_SECONDS,
    ConversionEvidence,
    ConversionEvidenceError,
    FxQuote,
    conversion_evidence_sha256,
    parse_conversion_evidence,
    resolve_conversion_route,
)
from rtb.robustness.costs import CostCoverageError, bind_cost_exposure, cost_facts_from_profile
from rtb.robustness.engine import pnl_series_sha256, run_monte_carlo
from rtb.robustness.input import extract_pnl_series
from rtb.robustness.models import MonteCarloResult
from tests.test_monte_carlo_costs import _STRESS, _profile, _trade_deals

_EXIT = "2020-03-02T11:00:00"  # broker-server time; the base profile's clock is UTC
_EXIT_UTC = "2020-03-02T11:00:00Z"


def _instrument(symbol: str, base: str, profit: str, mode: int = 0) -> dict[str, object]:
    return {"symbol": symbol, "currency_base": base, "currency_profit": profit,
            "trade_calc_mode": mode}


def _quote(time_utc: str, bid: float, ask: float) -> dict[str, object]:
    return {"time_utc": time_utc, "bid": bid, "ask": ask}


def _profile_for(symbol: str, profit: str, *, suffix: str = "", point: float = 0.00001,
                 account: str = "USD", **changes: object):
    # A captured profile's symbol already carries its broker suffix.
    return _profile(symbol=symbol + suffix, symbol_suffix=suffix, currency_profit=profit,
                    point=point, currency=account, **changes)


def _facts(profile):
    return cost_facts_from_profile(
        profile, profile_sha256=profile.canonical_sha256(), allow_currency_conversion=True
    )


def _evidence(profile, instruments, quotes, *, window_from="2020-03-01T00:00:00Z",
              window_to="2020-03-31T00:00:00Z", **changes: object) -> dict[str, object]:
    document: dict[str, object] = {
        "version": 1,
        "profile_sha256": profile.canonical_sha256(),
        "account_currency": profile.currency,
        "profit_currency": profile.currency_profit,
        "profile_symbol": profile.symbol,
        "window_from_utc": window_from,
        "window_to_utc": window_to,
        "instruments": instruments,
        "quotes": quotes,
    }
    document.update(changes)
    return document


def _parsed(document: dict[str, object]) -> ConversionEvidence:
    return parse_conversion_evidence(document, expected_sha256=conversion_evidence_sha256(document))


def _one_trade(profile, evidence, *, exit_=_EXIT, volume=1.0):
    from rtb.analytics.pairing import pair_deals

    trades = pair_deals(_trade_deals([("2020-03-02T10:00:00", exit_, volume, 5.0, 0.0)],
                                     deposit=None)).trades
    trades = tuple(dataclasses.replace(trade, symbol=profile.symbol) for trade in trades)
    stress = MonteCarloConfig(
        min_trades=1, cost_stress={**_STRESS, "account_currency": profile.currency}
    ).cost_stress
    return bind_cost_exposure(trades, stress, _facts(profile), conversion=evidence)


# --------------------------------------------------------------------------
# the four requested instruments on a USD account (exact synthetic values)
# --------------------------------------------------------------------------


class TestRequestedInstruments:
    def test_audcad_converts_cad_through_usdcad_at_one_over_bid(self) -> None:
        profile = _profile_for("AUDCAD", "CAD")
        evidence = _parsed(_evidence(
            profile,
            [_instrument("AUDCAD", "AUD", "CAD"), _instrument("USDCAD", "USD", "CAD")],
            {"USDCAD": [_quote("2020-03-02T10:59:30Z", 1.25, 1.26)]},
        ))
        exposure = _one_trade(profile, evidence)
        # 1 point x 100 000 x 1 lot = 1.0 CAD per point; 1 / 1.25 USD per CAD.
        assert exposure.spread_cash_per_point == pytest.approx((0.8,))

    def test_gbpjpy_converts_jpy_through_usdjpy(self) -> None:
        profile = _profile_for("GBPJPY", "JPY", point=0.001)
        evidence = _parsed(_evidence(
            profile,
            [_instrument("GBPJPY", "GBP", "JPY"), _instrument("USDJPY", "USD", "JPY")],
            {"USDJPY": [_quote("2020-03-02T11:00:00Z", 125.0, 125.02)]},
        ))
        # 0.001 x 100 000 = 100 JPY per point; 1 / 125 USD per JPY.
        assert _one_trade(profile, evidence).spread_cash_per_point == pytest.approx((0.8,))

    def test_usdchf_uses_its_own_instrument_as_the_inverse_leg(self) -> None:
        profile = _profile_for("USDCHF", "CHF")
        evidence = _parsed(_evidence(
            profile, [_instrument("USDCHF", "USD", "CHF")],
            {"USDCHF": [_quote("2020-03-02T10:59:00Z", 0.8, 0.8002)]},
        ))
        assert _one_trade(profile, evidence).spread_cash_per_point == pytest.approx((1.25,))

    def test_usdjpy_uses_its_own_instrument_as_the_inverse_leg(self) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        evidence = _parsed(_evidence(
            profile, [_instrument("USDJPY", "USD", "JPY")],
            {"USDJPY": [_quote("2020-03-02T10:59:59Z", 125.0, 125.03)]},
        ))
        assert _one_trade(profile, evidence).spread_cash_per_point == pytest.approx((0.8,))


# --------------------------------------------------------------------------
# route selection from observed metadata
# --------------------------------------------------------------------------


class TestRoutes:
    def test_a_direct_leg_pays_the_ask(self) -> None:
        # A USD-profit instrument on a JPY account: USD/JPY is P/A, so ask.
        profile = _profile_for("EURUSD", "USD", account="JPY")
        evidence = _parsed(_evidence(
            profile, [_instrument("USDJPY", "USD", "JPY")],
            {"USDJPY": [_quote("2020-03-02T10:59:00Z", 125.0, 125.5)]},
        ))
        assert _one_trade(profile, evidence).spread_cash_per_point == pytest.approx((125.5,))

    def test_a_cross_multiplies_both_legs_at_the_same_close(self) -> None:
        profile = _profile_for("USDSEK", "SEK")
        evidence = _parsed(_evidence(
            profile,
            [_instrument("EURSEK", "EUR", "SEK"), _instrument("EURUSD", "EUR", "USD")],
            {"EURSEK": [_quote("2020-03-02T10:59:10Z", 10.0, 10.01)],
             "EURUSD": [_quote("2020-03-02T10:59:20Z", 1.2, 1.25)]},
        ))
        exposure = _one_trade(profile, evidence)
        # SEK -> EUR: 1 / bid(EURSEK); EUR -> USD: ask(EURUSD).
        assert exposure.spread_cash_per_point == pytest.approx((0.1 * 1.25,))
        legs = exposure.conversion.document()["trades"][0]["legs"]
        assert [(leg["symbol"], leg["side"]) for leg in legs] == [
            ("EURSEK", "bid_inverse"), ("EURUSD", "ask")]

    def test_one_leg_is_preferred_over_a_cross(self) -> None:
        profile = _profile_for("NOKSEK", "SEK")
        route = resolve_conversion_route(_parsed(_evidence(
            profile,
            [_instrument("EURSEK", "EUR", "SEK"), _instrument("EURUSD", "EUR", "USD"),
             _instrument("USDSEK", "USD", "SEK")],
            {},
        )), preferred_suffix="")
        assert [leg.symbol for leg in route.legs] == ["USDSEK"]

    def test_competing_pivots_resolve_to_a_stable_documented_choice(self) -> None:
        profile = _profile_for("USDSEK", "SEK")
        instruments = [_instrument("GBPSEK", "GBP", "SEK"), _instrument("GBPUSD", "GBP", "USD"),
                       _instrument("EURSEK", "EUR", "SEK"), _instrument("EURUSD", "EUR", "USD")]
        routes = {
            tuple(leg.symbol for leg in resolve_conversion_route(
                _parsed(_evidence(profile, ordering, {})), preferred_suffix="").legs)
            for ordering in (instruments, list(reversed(instruments)))
        }
        assert routes == {("EURSEK", "EURUSD")}  # alphabetical pivot, independent of input order

    def test_the_profile_suffix_is_preferred(self) -> None:
        profile = _profile_for("AUDCAD", "CAD", suffix=".m")
        evidence = _parsed(_evidence(
            profile,
            [_instrument("USDCAD", "USD", "CAD"), _instrument("USDCAD.m", "USD", "CAD")],
            {"USDCAD": [_quote("2020-03-02T10:59:30Z", 2.0, 2.01)],
             "USDCAD.m": [_quote("2020-03-02T10:59:30Z", 1.25, 1.26)]},
        ))
        assert _one_trade(profile, evidence).spread_cash_per_point == pytest.approx((0.8,))

    def test_symbol_spelling_is_never_used_to_guess_a_currency(self) -> None:
        # Spelled like USD/CAD, but observed metadata says it is something else.
        profile = _profile_for("AUDCAD", "CAD")
        with pytest.raises(ConversionEvidenceError, match="route"):
            resolve_conversion_route(_parsed(_evidence(
                profile, [_instrument("USDCAD", "EUR", "CHF")], {})), preferred_suffix="")

    def test_a_non_forex_calculation_mode_is_not_a_route_leg(self) -> None:
        profile = _profile_for("AUDCAD", "CAD")
        with pytest.raises(ConversionEvidenceError, match="route"):
            resolve_conversion_route(_parsed(_evidence(
                profile, [_instrument("USDCAD", "USD", "CAD", mode=2)], {})), preferred_suffix="")

    @pytest.mark.parametrize("instruments", [
        [_instrument("USDCAD", "USD", "CAD"), _instrument("USDCAD", "USD", "CAD")],
        [_instrument("USDCAD", "USD", "USD")],
        [_instrument("AUDCAD", "AUD", "JPY")],  # the profile symbol contradicts its profit currency
    ])
    def test_contradictory_metadata_is_refused(self, instruments) -> None:
        profile = _profile_for("AUDCAD", "CAD")
        with pytest.raises(ConversionEvidenceError):
            _parsed(_evidence(profile, instruments, {}))


# --------------------------------------------------------------------------
# the quote in effect at the close
# --------------------------------------------------------------------------


def _usdjpy(quotes):
    profile = _profile_for("USDJPY", "JPY", point=0.001)
    return profile, _parsed(_evidence(profile, [_instrument("USDJPY", "USD", "JPY")],
                                      {"USDJPY": quotes}))


class TestSessionGapEvidence:
    def test_listed_prior_quote_is_used_and_retained(self) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        document = _evidence(
            profile, [_instrument("USDJPY", "USD", "JPY")],
            {"USDJPY": [_quote("2020-03-01T00:00:00Z", 125.0, 125.1)]},
            version=2, session_gap_closes={"USDJPY": [_EXIT_UTC]})
        exposure = _one_trade(profile, _parsed(document))
        assert exposure.spread_cash_per_point == pytest.approx((0.8,))
        conversion = exposure.conversion.document()
        assert conversion["trades"][0]["legs"][0]["quote_time_utc"] == "2020-03-01T00:00:00Z"
        assert conversion["policy"]["quote"] == "latest_at_or_before_close_or_session_gap"
        assert conversion["policy"]["max_session_gap_quote_age_seconds"] == 96 * 3600


class TestQuoteAtClose:
    def test_repeated_lookups_read_only_logarithmically_many_quote_times(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Count timestamp reads rather than elapsed time: wall-clock limits are flaky.
        times = [datetime(2020, 3, 2, 10, tzinfo=UTC) + timedelta(seconds=i)
                 for i in range(4096)]
        _, evidence = _usdjpy([
            _quote(instant.isoformat().replace("+00:00", "Z"), 125.0, 125.1)
            for instant in times
        ])
        reads = 0
        original_getattribute = FxQuote.__getattribute__

        def count_timestamp_reads(quote: FxQuote, name: str):
            nonlocal reads
            if name == "time":
                reads += 1
            return original_getattribute(quote, name)

        monkeypatch.setattr(FxQuote, "__getattribute__", count_timestamp_reads)
        for index in (0, len(times) // 2, len(times) - 1):
            reads = 0
            selected = evidence.quote_at_or_before("USDJPY", times[index])
            assert selected is evidence.quotes["USDJPY"][index]
            assert reads <= len(times).bit_length() + 2

    def test_the_latest_quote_at_or_before_the_close_is_used_never_a_later_one(self) -> None:
        profile, evidence = _usdjpy([_quote("2020-03-02T10:59:40Z", 125.0, 125.1),
                                     _quote("2020-03-02T11:00:01Z", 100.0, 100.1)])
        assert _one_trade(profile, evidence).spread_cash_per_point == pytest.approx((0.8,))

    def test_a_quote_exactly_at_the_close_is_used(self) -> None:
        profile, evidence = _usdjpy([_quote("2020-03-02T10:59:00Z", 100.0, 100.1),
                                     _quote(_EXIT_UTC, 125.0, 125.1)])
        assert _one_trade(profile, evidence).spread_cash_per_point == pytest.approx((0.8,))

    def test_only_a_later_quote_is_refused(self) -> None:
        profile, evidence = _usdjpy([_quote("2020-03-02T11:00:01Z", 125.0, 125.1)])
        with pytest.raises(CostCoverageError, match="quote"):
            _one_trade(profile, evidence)

    def test_sixty_seconds_is_accepted_and_sixty_one_is_refused(self) -> None:
        assert MAX_QUOTE_AGE_SECONDS == 60
        profile, fresh = _usdjpy([_quote("2020-03-02T10:59:00Z", 125.0, 125.1)])
        assert _one_trade(profile, fresh).spread_cash_per_point == pytest.approx((0.8,))
        profile, stale = _usdjpy([_quote("2020-03-02T10:58:59Z", 125.0, 125.1)])
        with pytest.raises(CostCoverageError, match="60"):
            _one_trade(profile, stale)

    def test_every_cross_leg_must_be_fresh(self) -> None:
        profile = _profile_for("USDSEK", "SEK")
        evidence = _parsed(_evidence(
            profile,
            [_instrument("EURSEK", "EUR", "SEK"), _instrument("EURUSD", "EUR", "USD")],
            {"EURSEK": [_quote("2020-03-02T10:59:10Z", 10.0, 10.01)],
             "EURUSD": [_quote("2020-03-02T10:58:00Z", 1.2, 1.25)]},
        ))
        with pytest.raises(CostCoverageError, match="EURUSD"):
            _one_trade(profile, evidence)

    def test_a_close_outside_the_evidence_window_is_refused(self) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        evidence = _parsed(_evidence(
            profile, [_instrument("USDJPY", "USD", "JPY")],
            {"USDJPY": [_quote("2020-03-02T10:59:30Z", 125.0, 125.1)]},
            window_from="2020-03-02T00:00:00Z", window_to="2020-03-02T10:59:59Z",
        ))
        with pytest.raises(CostCoverageError, match="window"):
            _one_trade(profile, evidence)

    def test_the_broker_clock_maps_the_close_to_utc(self) -> None:
        # Europe/Athens is UTC+2 in March 2020: a 12:00 server close is 10:00Z.
        profile = _profile_for("USDJPY", "JPY", point=0.001, timezone="Europe/Athens")
        evidence = _parsed(_evidence(
            profile, [_instrument("USDJPY", "USD", "JPY")],
            {"USDJPY": [_quote("2020-03-02T09:59:30Z", 125.0, 125.1),
                        _quote("2020-03-02T11:59:30Z", 100.0, 100.1)]},
        ))
        exposure = _one_trade(profile, evidence, exit_="2020-03-02T12:00:00")
        assert exposure.spread_cash_per_point == pytest.approx((0.8,))
        assert exposure.conversion.document()["trades"][0]["close_utc"] == "2020-03-02T10:00:00Z"


# --------------------------------------------------------------------------
# evidence integrity and binding
# --------------------------------------------------------------------------


class TestEvidence:
    _GOOD = [_quote("2020-03-02T10:59:30Z", 125.0, 125.1)]

    @pytest.mark.parametrize("quotes", [
        [_quote("2020-03-02T10:59:30Z", 125.2, 125.1)],  # ask < bid
        [_quote("2020-03-02T10:59:30Z", 0.0, 125.1)],
        [_quote("2020-03-02T10:59:30Z", -1.0, 125.1)],
        [_quote("2020-03-02T10:59:30Z", math.inf, math.inf)],
        [_quote("2020-03-02T10:59:30Z", 125.0, 125.1),  # a conflicting duplicate time
         _quote("2020-03-02T10:59:30Z", 126.0, 126.1)],
        [_quote("2020-03-02T10:59:40Z", 125.0, 125.1),  # out of chronological order
         _quote("2020-03-02T10:59:30Z", 126.0, 126.1)],
        [_quote("2020-03-02 10:59:30", 125.0, 125.1)],  # not a canonical UTC instant
        [_quote("2020-04-02T10:59:30Z", 125.0, 125.1)],  # outside the evidence window
    ])
    def test_malformed_quotes_are_refused(self, quotes) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        with pytest.raises(ConversionEvidenceError):
            _parsed(_evidence(profile, [_instrument("USDJPY", "USD", "JPY")], {"USDJPY": quotes}))

    def test_quotes_for_an_undeclared_instrument_are_refused(self) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        with pytest.raises(ConversionEvidenceError, match="EURJPY"):
            _parsed(_evidence(profile, [_instrument("USDJPY", "USD", "JPY")],
                              {"USDJPY": self._GOOD, "EURJPY": self._GOOD}))

    def test_tampered_evidence_is_refused(self) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        document = _evidence(profile, [_instrument("USDJPY", "USD", "JPY")], {"USDJPY": self._GOOD})
        digest = conversion_evidence_sha256(document)
        document["quotes"] = {"USDJPY": [_quote("2020-03-02T10:59:30Z", 100.0, 100.1)]}
        with pytest.raises(ConversionEvidenceError, match="sha256"):
            parse_conversion_evidence(document, expected_sha256=digest)

    @pytest.mark.parametrize("changes", [
        {"profile_sha256": "0" * 64},
        {"account_currency": "EUR"},
        {"profit_currency": "CHF"},
        {"profile_symbol": "AUDCAD.x"},
    ])
    def test_evidence_bound_to_another_profile_or_currency_is_refused(self, changes) -> None:
        profile = _profile_for("AUDCAD", "CAD")
        evidence = _parsed(_evidence(
            profile, [_instrument("USDCAD", "USD", "CAD")],
            {"USDCAD": [_quote("2020-03-02T10:59:30Z", 1.25, 1.26)]}, **changes))
        with pytest.raises(CostCoverageError, match="evidence"):
            _one_trade(profile, evidence)

    def test_unequal_currencies_without_evidence_are_refused(self) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        with pytest.raises(CostCoverageError, match="conversion evidence"):
            _one_trade(profile, None)

    def test_the_profile_fact_refusal_is_the_default(self) -> None:
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        with pytest.raises(CostCoverageError, match="currency"):
            cost_facts_from_profile(profile, profile_sha256=profile.canonical_sha256())

    def test_same_currency_takes_no_conversion_evidence(self) -> None:
        profile = _profile_for("EURUSD", "USD")
        evidence = _parsed(_evidence(profile, [_instrument("EURUSD", "EUR", "USD")],
                                     {"EURUSD": [_quote("2020-03-02T10:59:30Z", 1.1, 1.2)]}))
        with pytest.raises(CostCoverageError, match="same"):
            _one_trade(profile, evidence)


# --------------------------------------------------------------------------
# public Monte Carlo input and engine
# --------------------------------------------------------------------------


class TestPublicSeriesAndEngine:
    _ROWS = [
        ("2020-03-02T10:00:00", "2020-03-02T11:00:00", 1.0, 50.0, 4.0),
        ("2020-03-03T10:00:00", "2020-03-04T10:00:00", 1.0, -20.0, -4.0),
        ("2020-03-04T10:00:00", "2020-03-05T10:00:00", 2.0, 30.0, 0.0),
    ]

    def _inputs(self):
        profile = _profile_for("USDJPY", "JPY", point=0.001)
        deals = [dataclasses.replace(deal, symbol="USDJPY") if deal.symbol else deal
                 for deal in _trade_deals(self._ROWS)]
        evidence = _parsed(_evidence(profile, [_instrument("USDJPY", "USD", "JPY")], {"USDJPY": [
            _quote("2020-03-02T10:59:30Z", 125.0, 125.1),
            _quote("2020-03-04T09:59:30Z", 100.0, 100.1),
            _quote("2020-03-05T09:59:30Z", 200.0, 200.1),
        ]}))
        config = MonteCarloConfig(n_simulations=25, seed=20261028, min_trades=3,
                                  cost_stress=_STRESS)
        return profile, deals, evidence, config

    def test_only_the_extra_spread_is_converted_never_pnl_or_swap(self) -> None:
        profile, deals, evidence, config = self._inputs()
        series = extract_pnl_series(deals, config, cost_facts=_facts(profile),
                                    cost_conversion=evidence)
        legacy = extract_pnl_series(deals, MonteCarloConfig(min_trades=3))
        assert series.net_pnl == legacy.net_pnl == (54.0, -24.0, 30.0)
        exposure = series.cost_exposure
        assert exposure.spread_cash_per_point == pytest.approx((100 / 125, 100 / 100, 200 / 200))
        assert exposure.swap_lot_charge_nights == (0.0, 1.0, 6.0)

    def test_the_conversion_enters_the_input_identity_and_is_reproducible(self) -> None:
        profile, deals, evidence, config = self._inputs()
        first = extract_pnl_series(deals, config, cost_facts=_facts(profile),
                                   cost_conversion=evidence)
        again = extract_pnl_series(deals, config, cost_facts=_facts(profile),
                                   cost_conversion=evidence)
        assert pnl_series_sha256(first) == pnl_series_sha256(again)
        document = first.cost_exposure.document()["conversion"]
        assert document["evidence_sha256"] == evidence.sha256
        assert document["policy"]["max_quote_age_seconds"] == 60
        assert document["trades"][1] == {
            "close_utc": "2020-03-04T10:00:00Z",
            "rate": 0.01,
            "legs": [{"symbol": "USDJPY", "side": "bid_inverse",
                      "quote_time_utc": "2020-03-04T09:59:30Z", "price": 100.0}],
        }

    def test_the_retained_record_is_v2_only_when_converted(self) -> None:
        profile, deals, evidence, config = self._inputs()
        series = extract_pnl_series(deals, config, cost_facts=_facts(profile),
                                    cost_conversion=evidence)
        result = run_monte_carlo(series, config)
        summary = result.cost_stress
        assert summary["model"] == "additional_adverse_cost_v2"
        assert summary["declaration"] == _STRESS  # the operator declaration stays v1
        assert summary["conversion"]["evidence_sha256"] == evidence.sha256
        assert summary["conversion"]["route"] == [
            {"symbol": "USDJPY", "currency_base": "USD", "currency_profit": "JPY",
             "side": "bid_inverse"}]
        assert summary["conversion"]["converted_trades"] == 3
        reloaded = MonteCarloResult(**{**json.loads(result.to_json()),
                                       "methods": tuple(config.methods)})
        assert reloaded == result

    def test_a_same_currency_record_has_no_conversion_fields(self) -> None:
        profile = _profile_for("EURUSD", "USD")
        config = MonteCarloConfig(n_simulations=25, seed=20261028, min_trades=3,
                                  cost_stress=_STRESS)
        facts = cost_facts_from_profile(profile, profile_sha256=profile.canonical_sha256())
        series = extract_pnl_series(_trade_deals(self._ROWS), config, cost_facts=facts)
        assert "conversion" not in series.cost_exposure.document()
        summary = run_monte_carlo(series, config).cost_stress
        assert summary["model"] == "additional_adverse_cost_v1"
        assert "conversion" not in summary


# --------------------------------------------------------------------------
# independent-verification regressions (FX1 correction batch)
# --------------------------------------------------------------------------


def test_a_cross_prefers_a_route_through_the_profile_instrument() -> None:
    profile = _profile_for("GBPCAD", "CAD")
    instruments = [_instrument("GBPCAD", "GBP", "CAD"), _instrument("GBPUSD", "GBP", "USD"),
                   _instrument("EURCAD", "EUR", "CAD"), _instrument("EURUSD", "EUR", "USD")]
    quotes = {item["symbol"]: [_quote(_EXIT_UTC, 1.6, 1.7)] for item in instruments}
    exposure = _one_trade(profile, _parsed(_evidence(profile, instruments, quotes)))
    assert [leg["symbol"] for leg in exposure.conversion.route] == ["GBPCAD", "GBPUSD"]


def test_the_result_retains_every_selected_conversion_quote() -> None:
    profile, deals, evidence, config = TestPublicSeriesAndEngine()._inputs()
    series = extract_pnl_series(deals, config, cost_facts=_facts(profile),
                                cost_conversion=evidence)
    retained = json.loads(run_monte_carlo(series, config).to_json())
    assert retained["cost_stress"]["conversion"]["trades"] == (
        series.cost_exposure.conversion.document()["trades"])


def test_conversion_evidence_without_a_declared_stress_is_refused() -> None:
    _, deals, evidence, config = TestPublicSeriesAndEngine()._inputs()
    with pytest.raises(CostCoverageError, match="conversion"):
        extract_pnl_series(deals, dataclasses.replace(config, cost_stress=None),
                           cost_conversion=evidence)


# --------------------------------------------------------------------------
# FX5: the retained conversion summarized on the Monte Carlo page
# --------------------------------------------------------------------------


def _converted_result():
    profile, deals, evidence, config = TestPublicSeriesAndEngine()._inputs()
    series = extract_pnl_series(deals, config, cost_facts=_facts(profile),
                                cost_conversion=evidence)
    return run_monte_carlo(series, config), config


def _with_route(result, *, profit: str, route: list[dict[str, object]], **conversion):
    """The real retained v2 record with another (synthetic) route and profit currency."""
    record = json.loads(json.dumps(result.cost_stress))
    record["instrument"]["currency_profit"] = profit
    record["conversion"]["route"] = route
    record["conversion"].update(conversion)
    return dataclasses.replace(result, cost_stress=record)


def _page(result, config):
    from datetime import datetime

    from rtb.reporting import RunIdentity
    from rtb.reporting.html_robustness import build_monte_carlo_payload, render_monte_carlo_page
    from rtb.reporting.robustness import monte_carlo_view

    view = monte_carlo_view(result, config, RunIdentity(symbol="X", candidate_id="cand"))
    page = render_monte_carlo_page(view, generated_at=datetime(2020, 1, 1))
    visible = re.sub(r'<script id="report-data"[^>]*>.*?</script>', "", page, flags=re.S)
    return page, visible, build_monte_carlo_payload(view, datetime(2020, 1, 1))


def _leg(symbol, base, profit, side):
    return {"symbol": symbol, "currency_base": base, "currency_profit": profit, "side": side}


class TestConversionReport:
    def test_session_gap_policy_is_labelled(self) -> None:
        result, config = _converted_result()
        record = json.loads(json.dumps(result.cost_stress))
        record["conversion"]["policy"].update(
            quote="latest_at_or_before_close_or_session_gap",
            max_session_gap_quote_age_seconds=96 * 3600)
        _, visible, _ = _page(dataclasses.replace(result, cost_stress=record), config)
        assert "como máximo 60 s antes" in visible
        assert "hasta 96 h antes" in visible
        assert "345600" in visible

    def test_an_inverse_conversion_is_summarized_without_its_quotes(self) -> None:
        result, config = _converted_result()
        page, visible, payload = _page(result, config)
        conversion = result.cost_stress["conversion"]
        assert "Conversión del costo (beneficio → cuenta)</dt><dd>JPY → USD" in visible
        assert "<dd>USDJPY (USD/JPY, 1/bid)</dd>" in visible
        assert ("<dd>última registrada al cierre o antes, como máximo 60 s antes; "
                "sin relleno fuera de la ventana de evidencia</dd>") in visible
        assert f"<dd>{conversion['evidence_sha256']}</dd>" in visible
        assert "Operaciones convertidas</dt><dd>3</dd>" in visible
        for text in ("Solo se convierte el spread adicional",
                     "no prueba que se hayan observado todos los ticks",
                     "El resultado neto y el swap en moneda de la cuenta no se convierten"):
            assert text in visible
        assert "2020-03-04T09:59:30Z" not in visible  # no per-trade quote list
        assert payload["cost_stress"] == result.cost_stress  # the payload stays complete
        assert "2020-03-04T09:59:30Z" in page

    def test_direct_and_suffixed_cross_routes_are_read_from_metadata(self) -> None:
        result, config = _converted_result()
        direct = _with_route(result, profit="EUR", route=[_leg("EURUSD.m", "EUR", "USD", "ask")])
        assert "<dd>EUR → USD</dd>" in _page(direct, config)[1]
        assert "<dd>EURUSD.m (EUR/USD, ask)</dd>" in _page(direct, config)[1]
        cross = _with_route(result, profit="CAD", route=[
            _leg("USDCAD.x", "USD", "CAD", "bid_inverse"), _leg("GBPUSD.x", "GBP", "USD", "ask")])
        assert ("<dd>USDCAD.x (USD/CAD, 1/bid) × GBPUSD.x (GBP/USD, ask)</dd>"
                in _page(cross, config)[1])

    def test_untrusted_metadata_is_escaped_and_unknown_fields_stay_visible(self) -> None:
        result, config = _converted_result()
        hostile = _with_route(result, profit="JPY", route=[
            _leg("<b>X</b>", "USD", "JPY", "sideways")], future_key="kept")
        visible = _page(hostile, config)[1]
        assert "<b>X</b>" not in visible
        assert "&lt;b&gt;X&lt;/b&gt; (USD/JPY, sideways)" in visible
        assert "Dato registrado sin etiqueta · conversion.future_key</dt><dd>kept</dd>" in visible

    @pytest.mark.parametrize("change", [
        lambda c: c["route"][0].update(broker_note="FX5-KEEP-ME"),
        lambda c: c.update(route=[["FX5-KEEP-ME"]]),
        lambda c: c["policy"].update(quote={"custom": "FX5-KEEP-ME"}),
        lambda c: c["route"][0].update(side={"custom": "FX5-KEEP-ME"}),
        lambda c: c.update(evidence_sha256={"custom": "FX5-KEEP-ME"}),
        lambda c: c.update(converted_trades={"custom": "FX5-KEEP-ME"}),
    ], ids=["leg-key", "array-leg", "quote", "side", "evidence", "count"])
    def test_an_unexpected_conversion_shape_stays_visible(self, change) -> None:
        """Independent-verification regression (FX5): no stored value is lost."""
        result, config = _converted_result()
        record = json.loads(json.dumps(result.cost_stress))
        change(record["conversion"])
        visible = _page(dataclasses.replace(result, cost_stress=record), config)[1]
        assert "FX5-KEEP-ME" in visible

    def test_a_non_object_conversion_stays_visible(self) -> None:
        result, config = _converted_result()
        record = {**json.loads(json.dumps(result.cost_stress)), "conversion": ["FX5-KEEP-ME"]}
        visible = _page(dataclasses.replace(result, cost_stress=record), config)[1]
        assert "FX5-KEEP-ME" in visible

    def test_a_same_currency_page_has_no_conversion_rows(self) -> None:
        from tests.test_monte_carlo_costs import TestBackendReport

        view = TestBackendReport()._view(declared=True)
        from datetime import datetime

        from rtb.reporting.html_robustness import render_monte_carlo_page

        page = render_monte_carlo_page(view, generated_at=datetime(2020, 1, 1))
        assert "Estrés de costos declarado" in page
        assert "Ruta de conversión" not in page and "Operaciones convertidas" not in page
