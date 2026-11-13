"""Checked market-entry API contracts; native behavior is tested separately."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from rtb.flow.models import (
    AcceptanceExample,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.flow.staticcheck import StaticCheckCode, run_static_checks

_KERNEL = Path(__file__).resolve().parents[1] / "mql5" / "kernel"
_WRAPPERS = ("Trade_OpenLongChecked", "Trade_OpenShortChecked")


def _design() -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="checked-market-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Checked entry contract fixture.",
        signals=SignalSpec(
            entry_description="A declared entry.", exit_description="A declared exit."
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        parameters=(), assumptions=(), required_capabilities=(),
        acceptance_examples=(
            AcceptanceExample(example_id="entry", given="a signal", expect="entry"),
        ),
    )


def _codes(source: str) -> set[StaticCheckCode]:
    return {finding.code for finding in run_static_checks(source, _design()).findings}


@pytest.mark.parametrize("wrapper", _WRAPPERS)
def test_checked_entry_cannot_discard_its_outcome(wrapper: str) -> None:
    assert StaticCheckCode.TRADE_RESULT_UNCHECKED in _codes(
        f"void OnTick() {{ {wrapper}(ctx, 0.1, 1.0, 0.0); }}"
    )


@pytest.mark.parametrize("wrapper", _WRAPPERS)
def test_checked_entry_consumed_directly_in_ontick(wrapper: str) -> None:
    assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in _codes(
        f"void OnTick() {{ ENUM_TRADE_MARKET_RESULT result = {wrapper}(ctx, 0.1, 1.0, 0.0); }}"
    )


@pytest.mark.parametrize("wrapper", _WRAPPERS)
def test_checked_entry_alias_is_not_a_result_check(wrapper: str) -> None:
    assert StaticCheckCode.TRADE_RESULT_UNCHECKED in _codes(
        f"#define Enter {wrapper}\nvoid OnTick() {{ Enter(ctx, 0.1, 1.0, 0.0); }}"
    )


def test_checked_market_internals_are_kernel_only() -> None:
    assert StaticCheckCode.TRADE_BYPASS in _codes(
        "void OnTick() { RtbMarket_Enter(ctx, true, 0.1, 1.0, 0.0); }"
    )


def test_checked_api_has_distinct_nonboolean_outcomes() -> None:
    source = (_KERNEL / "TradeManagement.mqh").read_text(encoding="utf-8")
    for name in (
        "TRADE_MARKET_REFUSED_INPUT", "TRADE_MARKET_REFUSED_BLOCKED",
        "TRADE_MARKET_FILLED", "TRADE_MARKET_REJECTED_NO_MONEY", "TRADE_MARKET_UNCERTAIN",
        *_WRAPPERS,
    ):
        assert name in source


def _body(source: str, name: str) -> str:
    match = re.search(r"\b(?:bool|int)\s+" + name + r"\([^)]*\)\s*\{", source)
    assert match is not None
    start = match.end() - 1
    depth = 0
    for end in range(start, len(source)):
        depth += (source[end] == "{") - (source[end] == "}")
        if depth == 0:
            return source[start:end + 1]
    raise AssertionError("unterminated function")


# Existing executable bodies are pinned independently of the added API. These
# values cover the legacy entry, close and tightening contracts, not git history.
_LEGACY_BODIES = {
    "Trade_OpenLong": "e9d0ddd7567f636aed6f59e0d2e56fed707e3adc8f1d3c6bd6c8ff7cf614b0ab",
    "Trade_OpenShort": "f4f786d5625553afc4b692cc1384216f110c3302fc8d5c720c38c9ddc3902b4b",
    "Trade_CloseOwn": "1283cb4aed9b99ac306fdb1d20bc02398257489368a1af17db949e294851d59a",
    "Trade_CloseAllOwn": "a7980359c7f876e8163327abd7e503689985006f4e9b285b2303520dfccb255c",
    "Trade_TightenOwnStop": "8b728cf1a1b252699b6bce60889a16cbc12c81d4aa20d7ca493d9aedfc24bc0e",
    "Trade_TightenOwnStopByTicket": (
        "66d6438cf257588c3c60408bac18a3129f556e1450fb20520f7d8ec3528ddba0"
    ),
}


def test_legacy_entry_close_and_tightening_bodies_are_unchanged() -> None:
    source = (_KERNEL / "TradeManagement.mqh").read_text(encoding="utf-8")
    assert _LEGACY_BODIES
    for name, digest in _LEGACY_BODIES.items():
        assert hashlib.sha256(_body(source, name).encode()).hexdigest() == digest
