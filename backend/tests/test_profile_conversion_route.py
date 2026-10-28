"""Observed currency-conversion route capability on captured profiles (T2 / FX4a).

An unequal profit/account currency profile may carry ONE optional observed fact,
`currency_conversion_route`: the FX1 route (at most two instruments) resolved
from the broker's own symbol catalog metadata inside the owned profile child.
It is route metadata only -- not proof of historical ticks or close-time
coverage -- and admission stays closed. Absent, the profile keeps its exact
legacy canonical JSON and hash.

Every symbol, currency and catalog below is SYNTHETIC test data; nothing here is
an asset table the program uses.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
from types import SimpleNamespace

import pytest

from rtb.robustness.conversion import (
    ConversionEvidenceError,
    RouteInstrument,
    observed_route_capability,
    resolve_route_from_instruments,
)
from rtb.robustness.costs import CostCoverageError, cost_facts_from_profile
from rtb.storage.profile_authority import validate_v2_profile_identity
from rtb.tester import profile_probe
from rtb.tester.profile import TesterExecutionProfile as ExecutionProfile
from rtb.tester.profile_probe import CaptureBlocked
from tests.test_profile_capture import _payload, _terminal
from tests.test_tester_profile import _profile, _v2_payload


def _instrument(name, base, profit, mode=0):
    return {"symbol": name, "currency_base": base, "currency_profit": profit,
            "trade_calc_mode": mode}


# A synthetic broker catalog: majors, crosses, broker-suffixed duplicates and a CFD.
_CATALOG = [
    ("EURUSD", "EUR", "USD", 0), ("GBPUSD", "GBP", "USD", 0), ("USDJPY", "USD", "JPY", 0),
    ("USDCAD", "USD", "CAD", 0), ("USDCHF", "USD", "CHF", 0), ("AUDCAD", "AUD", "CAD", 0),
    ("GBPJPY", "GBP", "JPY", 0), ("EURSEK", "EUR", "SEK", 0), ("GBPSEK", "GBP", "SEK", 0),
    ("USDJPY.m", "USD", "JPY", 0), ("USDCAD.m", "USD", "CAD", 0), ("AUDCAD.m", "AUD", "CAD", 0),
    ("XAUUSD", "XAU", "USD", 2),
]
_INSTRUMENTS = tuple(RouteInstrument(*row) for row in _CATALOG)


def _resolve(profit, account="USD", symbol="EURUSD", suffix=""):
    route = resolve_route_from_instruments(
        _INSTRUMENTS, profit_currency=profit, account_currency=account,
        profile_symbol=symbol, preferred_suffix=suffix)
    return [(leg.symbol, leg.side) for leg in route.legs]


# --------------------------------------------------------------------------
# the shared metadata-only resolver
# --------------------------------------------------------------------------


class TestMetadataResolver:
    @pytest.mark.parametrize(("symbol", "profit", "suffix", "expected"), [
        ("AUDCAD", "CAD", "", [("USDCAD", "bid_inverse")]),
        ("AUDCAD.m", "CAD", ".m", [("USDCAD.m", "bid_inverse")]),
        ("GBPJPY", "JPY", "", [("USDJPY", "bid_inverse")]),
        ("USDCHF", "CHF", "", [("USDCHF", "bid_inverse")]),
        ("USDJPY", "JPY", "", [("USDJPY", "bid_inverse")]),
        ("USDJPY.m", "JPY", ".m", [("USDJPY.m", "bid_inverse")]),
    ])
    def test_the_requested_instruments_resolve_from_metadata(self, symbol, profit, suffix,
                                                             expected) -> None:
        assert _resolve(profit, symbol=symbol, suffix=suffix) == expected

    def test_a_direct_leg_is_chosen_for_a_usd_profit_on_a_jpy_account(self) -> None:
        assert _resolve("USD", account="JPY") == [("USDJPY", "ask")]

    def test_a_cross_takes_the_alphabetical_pivot_among_competing_ones(self) -> None:
        assert _resolve("SEK") == [("EURSEK", "bid_inverse"), ("EURUSD", "ask")]

    def test_no_connecting_metadata_is_a_refusal(self) -> None:
        with pytest.raises(ConversionEvidenceError, match="route"):
            _resolve("NOK")

    def test_the_capability_is_none_without_a_route_and_compact_with_one(self) -> None:
        assert observed_route_capability(
            _INSTRUMENTS, profit_currency="NOK", account_currency="USD",
            profile_symbol="EURNOK", preferred_suffix="") is None
        assert observed_route_capability(
            _INSTRUMENTS, profit_currency="SEK", account_currency="USD",
            profile_symbol="USDSEK", preferred_suffix="") == [
            _instrument("EURSEK", "EUR", "SEK"), _instrument("EURUSD", "EUR", "USD")]


# --------------------------------------------------------------------------
# the optional profile fact
# --------------------------------------------------------------------------

_ROUTE = [_instrument("USDCAD", "USD", "CAD")]


def _cad_profile(**changes):
    return dataclasses.replace(_profile(), symbol="AUDCAD", trade_calc_mode=0,
                               currency_profit="CAD", **changes)


class TestProfileFact:
    def test_an_absent_route_keeps_the_legacy_canonical_identity(self) -> None:
        legacy = _profile()
        assert "currency_conversion_route" not in json.loads(legacy.canonical_json())
        assert ExecutionProfile.from_json(legacy.canonical_json()) == legacy

    def test_a_route_is_part_of_the_identity_and_round_trips(self) -> None:
        profile = _cad_profile(currency_conversion_route=_ROUTE)
        payload = json.loads(profile.canonical_json())
        assert payload["currency_conversion_route"] == _ROUTE
        assert profile.canonical_sha256() != _cad_profile().canonical_sha256()
        assert ExecutionProfile.from_json(profile.canonical_json()) == profile

    @pytest.mark.parametrize("route", [
        [],
        [_instrument("USDCAD", "USD", "CAD")] * 2,
        [_instrument("USDCAD", "USD", "CAD"), _instrument("EURUSD", "EUR", "USD"),
         _instrument("GBPUSD", "GBP", "USD")],
        [_instrument("USDCAD", "USD", "USD")],
        [_instrument("EURSEK", "EUR", "SEK")],  # disconnected from CAD -> USD
        [_instrument("USDCAD", "USD", "CAD", mode=2)],  # not a forex leg
        [{"symbol": "USDCAD", "currency_base": "USD", "currency_profit": "CAD"}],
        [{**_instrument("USDCAD", "USD", "CAD"), "extra": 1}],
        [_instrument("USDCAD", "usd", "CAD")],
        [_instrument("AUDCAD", "AUD", "JPY")],  # contradicts the profile's own profit currency
        "USDCAD",
    ], ids=repr)
    def test_malformed_or_disconnected_routes_are_refused(self, route) -> None:
        with pytest.raises(ValueError):
            _cad_profile(currency_conversion_route=route)

    def test_a_same_currency_profile_cannot_carry_a_route(self) -> None:
        with pytest.raises(ValueError):
            dataclasses.replace(_profile(), trade_calc_mode=0, currency_profit="USD",
                                currency_conversion_route=_ROUTE)

    def test_the_route_must_be_the_resolver_choice_for_its_own_legs(self) -> None:
        # Two legs where one already connects CAD to USD is not a resolved route.
        with pytest.raises(ValueError):
            _cad_profile(currency_conversion_route=[
                _instrument("USDCAD", "USD", "CAD"), _instrument("EURUSD", "EUR", "USD")])

    def test_v2_provenance_accepts_only_an_observed_terminal_route(self) -> None:
        payload = _v2_payload(_cad_profile(currency_conversion_route=_ROUTE))
        assert validate_v2_profile_identity(4, payload)["currency_conversion_route"] == _ROUTE
        for forged in ({"source_kind": "declared", "source_identity": "operator"},
                       {"source_kind": "declared", "verification": "operator-corrected"},
                       {"source_identity": "another_terminal"}):
            tampered = json.loads(json.dumps(payload))
            tampered["currency_conversion_route"].update(forged)
            with pytest.raises(ValueError, match="provenance"):
                validate_v2_profile_identity(4, tampered)

    def test_admission_facts_still_refuse_the_unequal_currency(self) -> None:
        profile = _cad_profile(currency_conversion_route=_ROUTE)
        with pytest.raises(CostCoverageError, match="currency"):
            cost_facts_from_profile(profile, profile_sha256=profile.canonical_sha256())


def test_an_execution_receipt_round_trips_a_profile_with_a_route() -> None:
    from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
    from tests.test_professional_evidence import _profile as _receipt_profile
    from tests.test_professional_receipts import _receipt_with_profile_json

    # The receipt fixture's own profile (and dataset); only the currency facts change.
    profile = dataclasses.replace(_receipt_profile(), trade_calc_mode=0, currency_profit="CAD",
                                  currency_conversion_route=_ROUTE)
    receipt = _receipt_with_profile_json(profile, profile.canonical_json())
    snapshot = ExecutionReceiptSnapshot.from_json(receipt.canonical_json())
    assert snapshot.canonical_sha256 == receipt.canonical_sha256()
    tampered = json.dumps(
        {**json.loads(profile.canonical_json()),
         "currency_conversion_route": [_instrument("EURSEK", "EUR", "SEK")]},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    with pytest.raises(ValueError, match="currency_conversion_route"):
        ExecutionReceiptSnapshot.from_json(
            _receipt_with_profile_json(profile, tampered).canonical_json())


# --------------------------------------------------------------------------
# observation inside the existing owned profile child
# --------------------------------------------------------------------------


def _session(monkeypatch, *, symbol, profit, catalog=_CATALOG, base_symbol=None):
    observed = _payload()[0]
    account = SimpleNamespace(currency=observed["currency"], leverage=observed["leverage"],
                              company=observed["broker"], server=observed["data_server"],
                              margin_mode=2)
    contract = SimpleNamespace(
        name=symbol, digits=5, point=0.00001, trade_contract_size=100000.0,
        volume_min=0.01, volume_max=100.0, volume_step=0.01, trade_stops_level=0,
        trade_freeze_level=0, spread=12, swap_long=-1.0, swap_short=0.5,
        trade_calc_mode=0, currency_profit=profit,
    )
    calls = []

    def symbols_get(*args, **kwargs):
        calls.append((args, kwargs))
        if callable(catalog):
            return catalog()
        return None if catalog is None else tuple(
            SimpleNamespace(name=n, currency_base=b, currency_profit=p, trade_calc_mode=m)
            for n, b, p, m in catalog)

    mt5 = SimpleNamespace(
        initialize=lambda **_kwargs: True, shutdown=lambda: None,
        account_info=lambda: account, terminal_info=lambda: SimpleNamespace(build=5370),
        symbol_info=lambda _symbol: contract, symbols_get=symbols_get,
    )
    real_import = importlib.import_module
    monkeypatch.setattr(importlib, "import_module",
                        lambda name: mt5 if name == "MetaTrader5" else real_import(name))
    result = profile_probe._observe_terminal(_terminal().path, symbol, base_symbol or symbol)
    return result, calls


class TestObservedCapability:
    @pytest.mark.parametrize(("symbol", "base", "profit", "route"), [
        ("AUDCAD", "AUDCAD", "CAD", [_instrument("USDCAD", "USD", "CAD")]),
        ("AUDCAD.m", "AUDCAD", "CAD", [_instrument("USDCAD.m", "USD", "CAD")]),
        ("GBPJPY", "GBPJPY", "JPY", [_instrument("USDJPY", "USD", "JPY")]),
        ("USDCHF", "USDCHF", "CHF", [_instrument("USDCHF", "USD", "CHF")]),
        ("USDJPY", "USDJPY", "JPY", [_instrument("USDJPY", "USD", "JPY")]),
        ("USDSEK", "USDSEK", "SEK", [_instrument("EURSEK", "EUR", "SEK"),
                                     _instrument("EURUSD", "EUR", "USD")]),
    ])
    def test_the_route_is_observed_from_the_broker_catalog(self, monkeypatch, symbol, base,
                                                           profit, route) -> None:
        assert _payload()[0]["currency"] == "USD"
        observed, calls = _session(monkeypatch, symbol=symbol, profit=profit, base_symbol=base)
        assert observed["currency_conversion_route"] == route
        assert len(calls) == 1

    def test_a_same_currency_profile_reads_no_catalog(self, monkeypatch) -> None:
        observed, calls = _session(monkeypatch, symbol="EURUSD", profit="USD",
                                   catalog=lambda: pytest.fail("catalog read"))
        assert "currency_conversion_route" not in observed and calls == []

    def test_a_missing_route_is_omitted_not_invented(self, monkeypatch) -> None:
        observed, _ = _session(monkeypatch, symbol="EURNOK", profit="NOK")
        assert "currency_conversion_route" not in observed

    def test_an_unavailable_catalog_blocks_the_capture(self, monkeypatch) -> None:
        with pytest.raises(CaptureBlocked, match="symbol catalog"):
            _session(monkeypatch, symbol="AUDCAD", profit="CAD", catalog=None)

    @pytest.mark.parametrize("entry", [
        ("USDCAD", "USD", 124, 0), ("USDCAD", "USD", "CAD", True), ("USDCAD", "USD", "CAD", "0"),
    ], ids=repr)
    def test_a_malformed_catalog_entry_blocks_the_capture(self, monkeypatch, entry) -> None:
        with pytest.raises(CaptureBlocked, match="symbol catalog"):
            _session(monkeypatch, symbol="AUDCAD", profit="CAD", catalog=[entry])

    def test_unsupported_catalog_values_are_ignored_not_guessed(self, monkeypatch) -> None:
        observed, _ = _session(monkeypatch, symbol="AUDCAD", profit="CAD", catalog=[
            ("USDCAD", "", "CAD", 0), ("USDCAD.x", "usd", "CAD", 0)])
        assert "currency_conversion_route" not in observed

    def test_a_declared_route_is_refused(self) -> None:
        from rtb.storage import db
        from rtb.tester.profile_probe import capture_profile
        from tests.test_profile_capture import Launcher

        _, declarations = _payload()
        with pytest.raises(CaptureBlocked, match="currency_conversion_route must be observed"):
            capture_profile(db.connect(":memory:"), _terminal(),
                            {**declarations, "currency_conversion_route": _ROUTE},
                            launcher=Launcher(), inventory=lambda: ())


# --------------------------------------------------------------------------
# independent-verification regressions (FX4a correction batch)
# --------------------------------------------------------------------------


def test_a_profile_with_a_route_stays_hashable() -> None:
    assert isinstance(hash(_cad_profile(currency_conversion_route=_ROUTE)), int)


def test_a_validated_route_cannot_be_mutated_in_place() -> None:
    profile = _cad_profile(currency_conversion_route=_ROUTE)
    before = profile.canonical_sha256()
    with pytest.raises((TypeError, AttributeError)):
        profile.currency_conversion_route[0]["currency_profit"] = "JPY"
    assert profile.canonical_sha256() == before
    assert json.loads(profile.canonical_json())["currency_conversion_route"] == _ROUTE
