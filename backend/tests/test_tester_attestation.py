from __future__ import annotations

from pathlib import Path

import pytest

from rtb.tester.attestation import IndependentRunObserver, TickAttestationError
from rtb.tester.receipt import EffectiveTesterConfiguration


def _configuration() -> EffectiveTesterConfiguration:
    return EffectiveTesterConfiguration(
        model=4,
        deposit=10_000.0,
        currency="USD",
        leverage=100,
        terminal_id="terminal",
        terminal_build=6140,
        tester_agent="agent",
        broker="broker",
        data_server="server",
        account_mode="netting",
        symbol="EURUSD",
        symbol_suffix="",
        symbol_digits=5,
        point=0.00001,
        contract_size=100_000.0,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        stops_level_points=0,
        freeze_level_points=0,
        spread_points=0.0,
        commission_per_lot=0.0,
        swap_long=0.0,
        swap_short=0.0,
        slippage_points=0.0,
        sessions=("weekday",),
        timezone="UTC",
    )


def _observer() -> IndependentRunObserver:
    return IndependentRunObserver(
        Path("tester.log"),
        None,
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        expected_configuration=_configuration(),
    )


def _actual(**overrides: object) -> dict[str, object]:
    actual: dict[str, object] = {
        "symbol": "EURUSD",
        "terminal_build": 6140,
        "account_margin_mode": 0,
        "sessions": ["weekday"],
    }
    actual.update(overrides)
    return actual


def test_verify_actual_reports_one_terminal_fact_mismatch() -> None:
    with pytest.raises(
        TickAttestationError,
        match=(
            r"observed terminal facts differ from profile authority "
            r"\(mismatches=\[terminal_build\(expected=6140, observed=6180\)\]\)"
        ),
    ):
        _observer()._verify_actual({"actual": _actual(terminal_build=6180)})


def test_verify_actual_reports_terminal_fact_mismatches_in_field_order() -> None:
    with pytest.raises(
        TickAttestationError,
        match=(
            r"mismatches=\[symbol\(expected='EURUSD', observed='GBPUSD'\), "
            r"terminal_build\(expected=6140, observed=6180\), "
            r"account_margin_mode\(expected=0, observed=2\)\]"
        ),
    ):
        _observer()._verify_actual(
            {
                "actual": _actual(
                    symbol="GBPUSD",
                    terminal_build=6180,
                    account_margin_mode=2,
                )
            }
        )


def test_verify_actual_accepts_matching_terminal_facts() -> None:
    _observer()._verify_actual({"actual": _actual()})
