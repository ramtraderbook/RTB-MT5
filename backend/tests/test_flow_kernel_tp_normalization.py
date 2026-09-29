"""Narrow, DERIVED-bound acceptance for `Trade_NormalizeLongTpDown`.

Regression guard for the 1.9.0 bound. The refusal these tests pin is the
RETIRED 1.8.0 one (`tp <= raw_tp`). Recorded AUDCAD evidence (one long
post-fill bracket entry, tick 0.00001):

    ask=0.98436999999999997  sl=0.98201000000000005  reward=3
    tick=0.00001000000000000000
    raw_tp=0.99144999999999972  normalized_tp=0.99145000000000005

`raw_tp` is exactly `ask + reward * (ask - sl)` in IEEE double -- the PRE-ORDER
provisional target `Trade_OpenLongPostFillBracket` derives from `quote.ask` and
passes to this function -- and it sits 3.33e-16 BELOW the grid point the
bracket must use, about three ulp of `raw_tp`, not a different price. The
1e-8-tick snap already lifts it onto that grid point; the RETIRED 1.8.0
acceptance `tp <= raw_tp` then compared the snapped value against the raw one
and refused it, and the wrapper's input guard returned
TRADE_BRACKET_REFUSED_INPUT BEFORE any Buy, so the intended entry was never
sent. The same wrapper normalizes the post-fill final TP through this same
function, but a failure there blocks and closes with `reason=final_tp_invalid`,
never REFUSED_INPUT. The intended acceptance keeps the strict comparison and
adds a band DERIVED from the tick -- `tick_size * 1e-8` in price units, exactly
the distance the 1e-8-tick snap can travel -- never a broad or flat tolerance.
The refused/admitted census of the recorded run is deliberately NOT asserted.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRADE_KERNEL = _REPO_ROOT / "backend" / "mql5" / "kernel" / "TradeManagement.mqh"
_TP_PROBE_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "mql5" / "tp_normalization_probe.mq5"
)
# The probe may call the normalizer and nothing else: no order wrapper, no
# position mutation, no `CTrade` instance anywhere in the fixture's OWN
# executable source. This scan reads only the fixture file's text, never the
# kernel headers it includes (they legitimately carry all these symbols).
_FORBIDDEN_TRADE_TOKENS = (
    "Trade_Open",
    "Trade_Close",
    "CTrade",
    "OrderSend",
    "PositionModify",
    "PositionClose",
    "PositionOpen",
    "OrderModify",
    "OrderDelete",
)
_SIGNATURE = (
    "bool Trade_NormalizeLongTpDown(const double raw_tp, const double tick_size, double &tp)"
)
# The snap epsilon is expressed in TICK units by the kernel, i.e. a price band
# of `tick_size * 1e-8`.
_BAND_IN_TICKS = 1e-8
_REWARD = 3.0
_EVIDENCE = {
    "ask": ("0.98436999999999997", ".17g"),
    "sl": ("0.98201000000000005", ".17g"),
    "tick": ("0.00001000000000000000", ".20f"),
    "raw_tp": ("0.99144999999999972", ".17g"),
    "normalized_tp": ("0.99145000000000005", ".17g"),
}
_RAW_TP = float(_EVIDENCE["raw_tp"][0])
_TICK = float(_EVIDENCE["tick"][0])
_NORMALIZED_TP = float(_EVIDENCE["normalized_tp"][0])


def _valid(raw_tp: float, tick_size: float) -> bool:
    return math.isfinite(raw_tp) and math.isfinite(tick_size) and tick_size > 0.0


def _snap_down(raw_tp: float, tick_size: float) -> float:
    """The kernel's own grid snap: down to the tick, with its 1e-8-tick epsilon.

    The quotient is inspected before `math.floor` because the two languages
    differ on exactly one input: a finite `raw_tp`/`tick_size` pair whose
    quotient overflows to +/-infinity (or is NaN) is PROPAGATED by MQL5's
    `MathFloor` and then refused by the kernel's `MathIsValidNumber(tp)`, while
    Python's `math.floor` raises `OverflowError` instead. Multiplying back keeps
    the mirror on the kernel's side of that difference.
    """
    quotient = raw_tp / tick_size + _BAND_IN_TICKS
    if not math.isfinite(quotient):
        return quotient * tick_size
    return math.floor(quotient) * tick_size


def _accepts(raw_tp: float, tick_size: float, tp: float) -> bool:
    """Intended acceptance: strict, plus the band DERIVED from the tick."""
    return _valid(raw_tp, tick_size) and math.isfinite(tp) and 0.0 < tp <= (
        raw_tp + tick_size * _BAND_IN_TICKS
    )


def _model(raw_tp: float, tick_size: float) -> float | None:
    """Independent Python model of the intended kernel function; None == refused."""
    if not _valid(raw_tp, tick_size):
        return None
    tp = _snap_down(raw_tp, tick_size)
    return tp if _accepts(raw_tp, tick_size, tp) else None


def _without_comments(source: str) -> str:
    """MQL5 source with `//` line and `/* */` block comments removed."""
    unblocked = re.sub(r"/\*.*?\*/", " ", source, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", " ", unblocked)


def _function_body(source: str, declaration: str) -> str:
    """The brace-bounded body of one function, comments removed first.

    BOUNDED on purpose: a plain `in source` scan would match the fixture's own
    prose -- `OnTick()` being "deliberately empty" is a comment's claim, not the
    code the terminal runs -- so an assertion about executed actions has to read
    the braces.
    """
    text = _without_comments(source)
    start = text.index(declaration)
    opening = text.index("{", start)
    depth = 0
    for end in range(opening, len(text)):
        if text[end] == "{":
            depth += 1
        elif text[end] == "}":
            depth -= 1
            if depth == 0:
                return text[opening + 1 : end]
    raise AssertionError(f"unterminated body for {declaration!r}")


def _kernel_body() -> str:
    """The literal `Trade_NormalizeLongTpDown` body, bound to the audited source."""
    text = _TRADE_KERNEL.read_text(encoding="utf-8")
    assert _SIGNATURE in text, "audited signature literal is absent from the kernel"
    start = text.index(_SIGNATURE)
    return text[start : text.index("\n  }", start)]


class TestRecordedAudcadEvidence:
    def test_recorded_strings_and_the_exact_float_identity(self) -> None:
        ask = float(_EVIDENCE["ask"][0])
        sl = float(_EVIDENCE["sl"][0])
        for key, (recorded, spec) in _EVIDENCE.items():
            assert format(float(recorded), spec) == recorded, key
        # The raw target really is the pre-order provisional arithmetic
        # (`quote.ask`-derived), bit for bit.
        assert ask + _REWARD * (ask - sl) == _RAW_TP
        assert _snap_down(_RAW_TP, _TICK) == _NORMALIZED_TP

    def test_recorded_case_is_refused_by_the_retired_1_8_0_strict_acceptance(self) -> None:
        snapped = _snap_down(_RAW_TP, _TICK)
        assert snapped == _NORMALIZED_TP and snapped > _RAW_TP
        assert not (0.0 < snapped <= _RAW_TP)  # the RETIRED 1.8.0 `tp <= raw_tp` bound
        assert snapped - _RAW_TP <= _TICK * _BAND_IN_TICKS
        assert _model(_RAW_TP, _TICK) == _NORMALIZED_TP


class TestDerivedBoundAcceptance:
    @pytest.mark.parametrize("tick_size", [1e-5, 1e-4, 0.01, 0.1, 1.0])
    def test_grid_and_down_to_grid_for_each_tick_size(self, tick_size: float) -> None:
        on_boundary = 116.0 * tick_size
        band = tick_size * _BAND_IN_TICKS
        assert _model(on_boundary, tick_size) == on_boundary
        assert _model(on_boundary + 0.25 * tick_size, tick_size) == on_boundary
        assert _model(on_boundary + 0.5 * tick_size, tick_size) == on_boundary
        assert _model(on_boundary + 1.4 * tick_size, tick_size) == 117.0 * tick_size
        # Inside the derived band the snap may cross the raw target; outside it,
        # the value stays on the lower grid point.
        assert _model(on_boundary - 0.5 * band, tick_size) == on_boundary
        assert _model(on_boundary - 1000.0 * band, tick_size) == 115.0 * tick_size

    def test_next_boundary_minus_a_material_amount_stays_on_the_lower_tick(self) -> None:
        next_boundary = 99146.0 * _TICK
        assert _model(next_boundary - 1e-9, _TICK) == 99145.0 * _TICK
        assert _model(next_boundary - 1e-14, _TICK) == next_boundary

    @pytest.mark.parametrize(
        ("raw_tp", "tick_size"),
        [(0.0, 1e-5), (-0.005, 1e-5), (5e-6, 1e-5), (1e-5, 0.0), (1e-5, -1e-5),
         (math.nan, 1e-5), (math.inf, 1e-5), (-math.inf, 1e-5),
         (1e-5, math.nan), (1e-5, math.inf)],  # last two: non-finite tick
    )
    def test_invalid_or_sub_tick_input_refuses(self, raw_tp, tick_size) -> None:
        assert _model(raw_tp, tick_size) is None

    def test_finite_overflow_quotient_refuses_instead_of_raising(self) -> None:
        """Both inputs are finite and positive; only the QUOTIENT overflows.

        `1e308 / 1e-308` is +inf in IEEE double, so the kernel's `MathFloor`
        yields an infinite `tp` that `MathIsValidNumber(tp)` then refuses. The
        mirror must reach the same `None` verdict rather than raising
        `OverflowError` from `math.floor(inf)`.
        """
        assert math.isfinite(1e308) and math.isfinite(1e-308)  # inputs are valid
        assert math.isinf(1e308 / 1e-308)  # only the quotient overflows
        assert _valid(1e308, 1e-308) is True
        assert math.isinf(_snap_down(1e308, 1e-308))
        assert _model(1e308, 1e-308) is None

    def test_acceptance_band_is_derived_from_the_tick_and_never_broader(self) -> None:
        assert _accepts(_RAW_TP, _TICK, _RAW_TP + _TICK * _BAND_IN_TICKS) is True
        for overshoot in (10.0 * _TICK * _BAND_IN_TICKS, _TICK * 1e-7, _TICK):
            assert _accepts(_RAW_TP, _TICK, _RAW_TP + overshoot) is False


class TestKernelSourceContract:
    def test_body_carries_the_signature_and_the_derived_band_acceptance(self) -> None:
        body = _kernel_body()
        assert "MathIsValidNumber(raw_tp)" in body
        assert "MathIsValidNumber(tick_size)" in body
        assert "tick_size <= 0.0" in body
        assert "MathFloor(raw_tp / tick_size + 1e-8) * tick_size" in body
        # The snap itself can overflow to a non-finite `tp`; the kernel refuses
        # it here, and the Python mirror refuses the same case in
        # `test_finite_overflow_quotient_refuses_instead_of_raising`.
        assert "MathIsValidNumber(tp)" in body
        assert "tick_size * 1e-8" in body
        assert "tp <= raw_tp + tick_size * 1e-8" in body
        assert "tp <= raw_tp;" not in body
        assert "1e-7" not in body and "1e-6" not in body


class TestTpNormalizationProbeIsNotAStrategy:
    def test_probe_calls_the_normalizer_once_and_carries_no_trade_action(self) -> None:
        assert _TP_PROBE_FIXTURE.is_file(), f"missing required probe fixture: {_TP_PROBE_FIXTURE}"
        executable = _without_comments(_TP_PROBE_FIXTURE.read_text(encoding="utf-8"))
        assert executable.count("Trade_NormalizeLongTpDown(") == 1
        for token in _FORBIDDEN_TRADE_TOKENS:
            assert token not in executable, f"probe fixture must not reference {token}"

    def test_on_tick_body_performs_no_action(self) -> None:
        assert _TP_PROBE_FIXTURE.is_file(), f"missing required probe fixture: {_TP_PROBE_FIXTURE}"
        source = _TP_PROBE_FIXTURE.read_text(encoding="utf-8")
        assert _function_body(source, "void OnTick()").strip() == ""
