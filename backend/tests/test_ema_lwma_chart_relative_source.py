"""EMA5 LWMA75/85 MACD Cross revision 2: technical source contract only.

Revision 2 only replaces revision 1's literal H1 verification declarations and the
local `tf` alias with the chart-relative contract. These checks compare it with the
exported, published revision 1 bytes; they are not native compilation, broker
execution or trading-performance proof.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.tester.attestation import (
    instrument_mql_lifecycle,
    mql_tick_attestation_source,
    parse_mql_dependency_plan,
)

_REPO = Path(__file__).resolve().parents[2]
_SOURCE = _REPO / "backend" / "mql5" / "strategies" / "Ema5Lwma7585MacdCross.mq5"
_REVISION_1 = (_REPO / "strategies" / "strategy-20261027-eurusd-h1-ema-lwma-macd-001"
               / "v-7823fde84f5dfd9524672ba8fcc9f510" / "MQL5" / "Experts"
               / "EMA5-LWMA75-85-MACD-Cross.mq5")
_EXPECTED = (
    ("macd_main", "g_macd_handle", 0, 1, 64),
    ("macd_main_prev", "g_macd_handle", 0, 2, 64),
    ("ema_close", "g_ema_handle", 0, 1, 64),
    ("ema_close_prev", "g_ema_handle", 0, 2, 64),
    ("lwma_fast_low", "g_lwma_fast_handle", 0, 1, 128),
    ("lwma_fast_low_prev", "g_lwma_fast_handle", 0, 2, 128),
    ("lwma_slow_low", "g_lwma_slow_handle", 0, 1, 128),
    ("lwma_slow_low_prev", "g_lwma_slow_handle", 0, 2, 128),
    ("atr", "g_atr_handle", 0, 1, 64),
)


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _body(source: str) -> str:
    """Everything after the header comments: the trading program itself."""
    return source[source.index("#include"):]


def test_revision_2_changes_no_trading_rule_input_or_handler():
    revision_1, revision_2 = _text(_REVISION_1), _text(_SOURCE)
    expected = _body(revision_1).replace(
        "   const ENUM_TIMEFRAMES tf = (ENUM_TIMEFRAMES)_Period;\n", ""
    ).replace("_Symbol, tf,", "_Symbol, _Period,").replace("_Symbol, tf)", "_Symbol, _Period)")
    assert _body(revision_2) == expected
    assert re.search(r"\btf\b", _body(revision_2).replace("g_ctx.tf", "")) is None


def test_revision_2_declares_every_revision_1_observation_chart_relative():
    def declarations(path: Path) -> list[str]:
        return [line for line in _text(path).splitlines() if line.startswith("// RTB_DEPENDENCY")]

    declared, original = declarations(_SOURCE), declarations(_REVISION_1)
    assert declared == [line.replace("PERIOD_H1", "PERIOD_CURRENT") for line in original]


@pytest.mark.parametrize("period", ["H1", "H4", "M30"])
def test_one_revision_resolves_all_observations_for_the_requested_chart(period):
    source = _text(_SOURCE)
    before = _SOURCE.read_bytes()
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert tuple((p.indicator, p.timeframe, p.handle, p.buffer, p.shift) for p in probes) == tuple(
        sorted((name, "PERIOD_" + period, handle, buffer, shift)
               for name, handle, buffer, shift, _warmup in _EXPECTED)
    )
    assert sorted(manifest) == sorted((name, period, warmup)
                                      for name, *_rest, warmup in _EXPECTED)
    observer = mql_tick_attestation_source(dependencies=probes)
    assert "PERIOD_CURRENT" not in observer
    instrumented = instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64, dependencies=probes, run_timeframe=period,
    )
    assert parse_mql_dependency_plan(instrumented, run_timeframe=period) == (probes, manifest)
    assert _SOURCE.read_bytes() == before


def test_revision_1_was_not_portable():
    assert not timeframe_portable(_text(_REVISION_1))
