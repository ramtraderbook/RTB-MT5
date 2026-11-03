"""Double inputs are reported in a form that parses back to the exact same double.

odd/tasks/attestation-double-roundtrip.md. The MQL5 strings below were MEASURED on
the research terminal (build 6230, research_01, 2026-11-03) by a probe Expert that
places no orders; they pin what MetaTrader actually prints, not what its
documentation implies.
"""

from __future__ import annotations

import json
import random
import struct

import pytest

from rtb.tester.attestation import _observed_inputs_match, mql_tick_attestation_source

# label: (exact Python value, DoubleToString(v,17), StringFormat("%.17g",v))
_MEASURED = {
    "a": (12.123456789, "12.1234567890000005", "12.123456789"),
    "b": (0.000123456789, "0.0001234567890000", "0.000123456789"),
    "c": (50.0, "50.0000000000000000", "50"),
    "d": (2.2, "2.2000000000000002", "2.2000000000000002"),
    "e": (1e-10, "0.0000000001000000", "1e-10"),
    "f": (123456.789012345, "123456.7890123450051761", "123456.78901234501"),
    "g": (0.1, "0.1000000000000000", "0.10000000000000001"),
    "h": (-3.0000000001, "-3.0000000001000000", "-3.0000000001"),
    "i": (0.0, "0.0000000000000000", "0"),
    "j": (1.0 / 3.0, "0.3333333333333333", "0.33333333333333331"),
}


def test_the_observer_renders_doubles_with_seventeen_significant_digits() -> None:
    source = mql_tick_attestation_source({"InpRatio": "double", "InpRiskPerTrade": "double"})
    assert 'StringFormat("%.17g",InpRatio)' in source
    assert 'StringFormat("%.17g",InpRiskPerTrade)' in source
    assert "DoubleToString(" not in source.split("string RTBInputJson()")[1].split("}")[0]


@pytest.mark.parametrize("label", sorted(_MEASURED))
def test_the_measured_mql5_output_parses_back_to_the_exact_value(label: str) -> None:
    value, _legacy, current = _MEASURED[label]
    assert json.loads(current) == value
    assert _observed_inputs_match({"InpX": json.loads(current)}, {"InpX": value})


@pytest.mark.parametrize("label", sorted(_MEASURED))
def test_the_legacy_rendering_still_matches_for_already_compiled_experts(label: str) -> None:
    value, legacy, _current = _MEASURED[label]
    assert _observed_inputs_match({"InpX": json.loads(legacy)}, {"InpX": value})


def test_seventeen_significant_digits_round_trip_where_sixteen_decimals_cannot() -> None:
    tiny = 0.000123456789012345678
    assert float(f"{tiny:.16f}") != tiny, "the legacy fixed-decimal form truncates this value"
    assert float(f"{tiny:.17g}") == tiny
    rng = random.Random(20261103)
    for _ in range(20000):
        value = struct.unpack("<d", struct.pack("<Q", rng.getrandbits(64)))[0]
        if value != value or value in (float("inf"), float("-inf")):
            continue
        assert float(f"{value:.17g}") == value


def test_the_comparison_stays_exact() -> None:
    assert not _observed_inputs_match({"InpX": 2.2000000000000006}, {"InpX": 2.2})
    assert not _observed_inputs_match({"InpX": 50.000000001}, {"InpX": 50.0})
