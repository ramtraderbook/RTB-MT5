"""Source-structure and numeric-mirror tests for the portable H1 BB-ATR revision.

Nothing here compiles or executes MQL5. Assertions are structural over the exact
source bytes, plus Python mirrors of expressions EXTRACTED from that source.
They cover the byte-preserving transformation against the pinned original and
the declared distance-unit arithmetic. They are NOT compilation, native runtime,
broker compatibility or qualification evidence.
"""
# ruff: noqa: E501
# The EDIT_PAIRS anchors stay verbatim MQL5 source lines, so they run long.

from __future__ import annotations

import difflib
import hashlib
import math
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ORIGINAL = REPO / "config/research-20261018-xauusd-h1-bb-atr-own-close-observe/strategy.mq5"
PORTABLE = REPO / "config/research-h1-bb-atr-portable-r1/strategy.mq5"
ORIGINAL_SHA256 = "b4cc81fe8ca832daf50b01222caa00addcd7573607a8f5b52d8540b604f5dae7"

# Mirrors of the MQL5 numeric scaffolding the declared unit is validated against.
MIN_NORMAL = 2.2250738585072014e-308
MAX_EXACT_INT = 9007199254740992.0
GRID_TOLERANCE_FACTOR = 1e-8

# Gold-equivalent declared default and the EURUSD invocation value. The source
# holds only the first: the second is operator-supplied per instrument.
GOLD_UNIT = 10.0
EURUSD_UNIT = 10000.0

EDIT_PAIRS = [
    (
        '// XAUUSD-H1-BBATR r2: approved operator input, NOT a compiled/registered EA.\n',
        '// H1-BBATR portable r1: instrument-portable revision of the approved XAUUSD r2\n'
        '// operator input, NOT a compiled/registered EA. Derived from\n'
        '// config/research-20261018-xauusd-h1-bb-atr-own-close-observe/strategy.mq5\n'
        '// (sha256 b4cc81fe8ca832daf50b01222caa00addcd7573607a8f5b52d8540b604f5dae7).\n',
    ),
    (
        'input int profit_target_pips = 100;\n\nconst double GoldPip = 0.10;\n',
        'input int profit_target_pips = 100;\n'
        '// Instrument distance unit, DECLARED and never inferred from the symbol name,\n'
        '// digits, price magnitude or tick size. Pip count in ONE price unit: the\n'
        '// gold-equivalent explicit default is 10 and a EURUSD invocation supplies\n'
        '// 10000. Resolved once at initialization; an incompatible unit refuses.\n'
        'input double InpPipsPerPriceUnit = 10.0;\n'
        '\n'
        '// Declared unit, resolved once at initialization; zero until validated.\n'
        'double g_pip_price = 0.0;\n'
        'double g_min_stop = 0.0;\n'
        'double g_max_stop = 0.0;\n'
        '\n',
    ),
    (
        '   result = candidate;\n   return true;\n  }\n\n'
        'string Intent(const datetime bar, const int direction)\n',
        '   result = candidate;\n   return true;\n  }\n\n'
        '// Resolves the DECLARED distance unit and requires it to be GRID-COMPATIBLE:\n'
        '// the pip spans at least one real tick and every derived bound lands on the\n'
        '// observed grid. That is representability, NOT instrument identity: a wrong\n'
        '// but grid-aligned operator config still passes and stays an explicit\n'
        '// limitation. Multiplication stays where the original pip arithmetic already\n'
        '// had it; both stop boundaries are DIVIDED from the declared input so\n'
        '// 30/10 and 200/10 stay exactly 3.0 and 20.0.\n'
        'bool Unit_Init(const double tick_size)\n'
        '  {\n'
        '   g_pip_price = 0.0;\n'
        '   g_min_stop = 0.0;\n'
        '   g_max_stop = 0.0;\n'
        '   if(!Positive(InpPipsPerPriceUnit) || !Positive(tick_size))\n'
        '      return false;\n'
        '   const double pip = 1.0 / InpPipsPerPriceUnit;\n'
        '   const double min_stop = 30.0 / InpPipsPerPriceUnit;\n'
        '   const double max_stop = 200.0 / InpPipsPerPriceUnit;\n'
        '   // Overflow to non-finite, underflow to subnormal/zero and a collapsed\n'
        '   // band are refusals, never a silently wrong price scale.\n'
        '   if(!Positive(pip) || !Positive(min_stop) || !Positive(max_stop)\n'
        '      || !(min_stop < max_stop) || pip < 2.2250738585072014e-308\n'
        '      || min_stop < 2.2250738585072014e-308)\n'
        '      return false;\n'
        '   // Tick size only VALIDATES the declaration; it never infers a unit, and a\n'
        '   // pip below one real tick rounds to the ZERO grid point: refuse it first.\n'
        '   if(pip < tick_size)\n'
        '      return false;\n'
        '   if(!OnGrid(pip, tick_size) || !OnGrid(min_stop, tick_size)\n'
        '      || !OnGrid(max_stop, tick_size))\n'
        '      return false;\n'
        '   g_pip_price = pip;\n'
        '   g_min_stop = min_stop;\n'
        '   g_max_stop = max_stop;\n'
        '   return true;\n'
        '  }\n'
        '\n'
        'string Intent(const datetime bar, const int direction)\n',
    ),
    (
        '   const double tp_pips = direction * (request_tp - request_entry) / GoldPip;\n',
        '   const double tp_pips = direction * (request_tp - request_entry) / g_pip_price;\n',
    ),
    (
        '                       sl_distance_price >= 3.0 && sl_distance_price <= 20.0 ? 1 : 0);\n',
        '                       sl_distance_price >= g_min_stop && sl_distance_price <= g_max_stop ? 1 : 0);\n',
    ),
    (
        '   if(_Symbol != "XAUUSD" || _Period != PERIOD_H1 || InpMaxPositions != 2\n',
        '   if(_Period != PERIOD_H1 || InpMaxPositions != 2\n',
    ),
    (
        '      || (profit_target_pips - 30) % 10 != 0)\n      return INIT_FAILED;\n',
        '      || (profit_target_pips - 30) % 10 != 0)\n      return INIT_FAILED;\n'
        '   // Fail closed BEFORE the declared unit reaches any stop, target or log.\n'
        '   double tick_size = 0.0;\n'
        '   if(!SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)\n'
        '      || !Unit_Init(tick_size))\n'
        '      return INIT_FAILED;\n',
    ),
    (
        '      if(profit >= breakeven_pips * GoldPip)\n'
        '         target = buy ? MathMax(target, position.opened) : MathMin(target, position.opened);\n'
        '      if(profit >= trailing_pips * GoldPip)\n'
        '        {\n'
        '         const double trail = buy ? price - trailing_pips * GoldPip : price + trailing_pips * GoldPip;\n',
        '      if(profit >= breakeven_pips * g_pip_price)\n'
        '         target = buy ? MathMax(target, position.opened) : MathMin(target, position.opened);\n'
        '      if(profit >= trailing_pips * g_pip_price)\n'
        '        {\n'
        '         const double trail = buy ? price - trailing_pips * g_pip_price : price + trailing_pips * g_pip_price;\n',
    ),
    (
        '   if(geometry_ok && !(distance >= 3.0 && distance <= 20.0))\n     {\n'
        '      // Preserve the unchanged no-entry guard; expose its checked proposed\n'
        '      // geometry so ATR=8 -> 24.8 is independently testable, never clamped.\n',
        '   if(geometry_ok && !(distance >= g_min_stop && distance <= g_max_stop))\n     {\n'
        '      // Preserve the unchanged no-entry guard; expose its checked proposed\n'
        '      // geometry so an out-of-band ATR distance is testable, never clamped.\n',
    ),
    (
        '         const double proposed_tp = proposed_entry + direction * profit_target_pips * GoldPip;\n',
        '         const double proposed_tp = proposed_entry + direction * profit_target_pips * g_pip_price;\n',
    ),
    (
        '      tp[side] = entry[side] + direction * profit_target_pips * GoldPip;\n'
        '      const double final_distance = direction * (entry[side] - sl[side]);\n'
        '      if(!OnGrid(entry[side], tick_size) || !OnGrid(sl[side], tick_size)\n'
        '         || !OnGrid(tp[side], tick_size) || !Positive(final_distance)\n'
        '         || !(final_distance >= 3.0 && final_distance <= 20.0))\n',
        '      tp[side] = entry[side] + direction * profit_target_pips * g_pip_price;\n'
        '      const double final_distance = direction * (entry[side] - sl[side]);\n'
        '      if(!OnGrid(entry[side], tick_size) || !OnGrid(sl[side], tick_size)\n'
        '         || !OnGrid(tp[side], tick_size) || !Positive(final_distance)\n'
        '         || !(final_distance >= g_min_stop && final_distance <= g_max_stop))\n',
    ),
]


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def portable_source() -> str:
    """Portable text, falling back to the pinned original while it does not exist."""
    return _read(PORTABLE if PORTABLE.exists() else ORIGINAL)


def need(pattern: str, text: str, label: str) -> re.Match[str]:
    match = re.search(pattern, text)
    assert match is not None, f"source is missing {label}"
    return match


def _number(pattern: str, text: str, label: str) -> float:
    return float(need(pattern, text, label).group(1))


def declared_unit(text: str) -> float:
    return _number(r"input double InpPipsPerPriceUnit = ([0-9.]+);", text, "declared InpPipsPerPriceUnit")


def stop_operands(text: str) -> tuple[float, float]:
    low = _number(r"const double min_stop = ([0-9.]+) / InpPipsPerPriceUnit;", text, "declared min stop operand")
    high = _number(r"const double max_stop = ([0-9.]+) / InpPipsPerPriceUnit;", text, "declared max stop operand")
    return low, high


def pip_counts(text: str) -> dict[str, int]:
    return {
        name: int(_number(rf"input int {name} = (\d+);", text, f"declared {name}"))
        for name in ("breakeven_pips", "trailing_pips", "profit_target_pips")
    }


def _mql_round(value: float) -> float:
    return math.floor(value + 0.5) if value >= 0 else math.ceil(value - 0.5)


def mirror_on_grid(price: float, tick: float) -> bool:
    if not (math.isfinite(price) and price > 0 and math.isfinite(tick) and tick > 0):
        return False
    scaled = price / tick
    if not math.isfinite(scaled) or scaled >= MAX_EXACT_INT:
        return False
    return abs(price - _mql_round(scaled) * tick) <= tick * GRID_TOLERANCE_FACTOR


def mirror_unit_init(
    unit: float, tick: float, low_operand: float, high_operand: float, subtick_guard: bool
) -> bool:
    """Mirror of the source Unit_Init guards, using operands extracted from it."""
    if not (math.isfinite(unit) and unit > 0 and math.isfinite(tick) and tick > 0):
        return False
    pip = 1.0 / unit
    low = low_operand / unit
    high = high_operand / unit
    # max_stop sits above min_stop, so the source's derived-subnormal guard on
    # the pair is honoured here by requiring every derived value to be normal.
    for value in (pip, low, high):
        if not (math.isfinite(value) and value >= MIN_NORMAL):
            return False
    if not low < high:
        return False
    # Only enforced when the SOURCE itself checks it before OnGrid, so deleting
    # that guard cannot leave this mirror passing on its own authority.
    if subtick_guard and pip < tick:
        return False
    return mirror_on_grid(pip, tick) and mirror_on_grid(low, tick) and mirror_on_grid(high, tick)


def subtick_guard_precedes_grid(text: str) -> bool:
    """True only when Unit_Init refuses a sub-tick pip BEFORE any OnGrid call."""
    body = need(
        r"(?s)bool Unit_Init\(const double tick_size\)\n  \{.*?\n  \}\n", text, "Unit_Init body"
    ).group(0)
    guard, grid = body.find("if(pip < tick_size)"), body.find("OnGrid(pip, tick_size)")
    return 0 <= guard < grid


def test_original_is_pinned_and_portable_keeps_lf_endings() -> None:
    raw = ORIGINAL.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ORIGINAL_SHA256
    portable = (PORTABLE if PORTABLE.exists() else ORIGINAL).read_bytes()
    assert b"\r" not in portable and portable.endswith(b"\n")


def test_no_runtime_symbol_switch_and_h1_retained() -> None:
    source = portable_source()
    assert '"XAUUSD"' not in source, "portable source still gates on the gold symbol name"
    assert "_Period != PERIOD_H1" in source
    assert "PERIOD_H1" in need(r"g_bands_handle = iBands\(_Symbol, (PERIOD_H1)", source, "H1 bands call").group(1)


def test_declared_configurable_unit_replaces_the_gold_constant() -> None:
    source = portable_source()
    assert "const double GoldPip" not in source
    assert declared_unit(source) == GOLD_UNIT
    need(r"const double pip = 1\.0 / InpPipsPerPriceUnit;", source, "declared reciprocal")
    assert "0.0001" not in source, "no hardcoded EURUSD pip may replace the declaration"
    # The reciprocal is only ever declared/reset to zero or set from the
    # validated local, never derived from a symbol property or price magnitude.
    assigned = re.findall(r"g_pip_price = ([^;]+);", source)
    assert assigned.count("pip") == 1 and set(assigned) == {"0.0", "pip"}


def test_all_three_stop_band_sites_use_the_declared_bounds() -> None:
    source = portable_source()
    for variable in ("sl_distance_price", "distance", "final_distance"):
        need(rf"{variable} >= g_min_stop && {variable} <= g_max_stop", source, f"declared band for {variable}")
    assert "3.0 && " not in source and "<= 20.0" not in source


def test_portable_source_is_original_plus_exact_allowlisted_edits() -> None:
    original = _read(ORIGINAL)
    portable = portable_source()
    rebuilt = original
    for old, new in EDIT_PAIRS:
        assert rebuilt.count(old) == 1, f"edit anchor is not unique: {old.splitlines()[0]!r}"
        rebuilt = rebuilt.replace(old, new)
    if rebuilt != portable:
        delta = list(
            difflib.unified_diff(rebuilt.splitlines(), portable.splitlines(), "rebuilt", "portable", lineterm="", n=1)
        )[:16]
        pytest.fail("portable source is not the original plus the allowlisted edits:\n" + "\n".join(delta))


def test_logical_delta_versus_original_stays_bounded() -> None:
    original = _read(ORIGINAL).splitlines()
    portable = portable_source().splitlines()
    changed = sum(
        max(i2 - i1, j2 - j1)
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, original, portable).get_opcodes()
        if tag != "equal"
    )
    assert changed <= 100, f"logical delta is {changed} changed lines"


def test_unchanged_inputs_includes_telemetry_and_ownership_blocks() -> None:
    original, portable = _read(ORIGINAL), portable_source()

    def includes(text: str) -> list[str]:
        return [line for line in text.splitlines() if line.startswith("#include")]

    def inputs(text: str) -> set[str]:
        return {line for line in text.splitlines() if line.startswith("input ")}

    def calls(text: str) -> list[str]:
        return sorted(re.findall(r"Trade_[A-Za-z]+\(", text))

    assert includes(portable) == includes(original)
    assert inputs(original) < inputs(portable)
    assert inputs(portable) - inputs(original) == {"input double InpPipsPerPriceUnit = 10.0;"}
    assert calls(portable) == calls(original)
    assert portable.count("SIGNAL_EVAL") == original.count("SIGNAL_EVAL")
    assert (
        "      || profit_target_pips < 30 || profit_target_pips > 200\n"
        "      || (profit_target_pips - 30) % 10 != 0)"
    ) in portable
    assert "Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, final_distance / point" in portable


def test_gold_default_band_is_exact_because_it_is_divided() -> None:
    source = portable_source()
    low_operand, high_operand = stop_operands(source)
    unit = declared_unit(source)
    assert (unit, low_operand, high_operand) == (GOLD_UNIT, 30.0, 200.0)
    assert (low_operand / unit, high_operand / unit) == (3.0, 20.0)
    # Reusing the reciprocal for the bounds is NOT equivalent in general; the
    # declared source must divide, and a drifting unit proves the premise.
    assert 30.0 * (1.0 / 100000.0) != 30.0 / 100000.0
    assert "30.0 * g_pip_price" not in source and "200.0 * g_pip_price" not in source


def test_gold_band_admits_boundaries_and_rejects_nextafter_neighbours() -> None:
    source = portable_source()
    low_operand, high_operand = stop_operands(source)
    unit = declared_unit(source)
    low, high = low_operand / unit, high_operand / unit

    def in_band(distance: float) -> bool:
        return distance >= low and distance <= high

    assert in_band(3.0) and in_band(20.0) and in_band((low + high) / 2.0)
    assert not in_band(math.nextafter(3.0, 0.0))
    assert not in_band(math.nextafter(20.0, math.inf))


def test_eurusd_declared_unit_scales_band_targets_and_trailing() -> None:
    source = portable_source()
    low_operand, high_operand = stop_operands(source)
    counts = pip_counts(source)
    assert counts == {"breakeven_pips": 25, "trailing_pips": 35, "profit_target_pips": 100}
    assert (low_operand / EURUSD_UNIT, high_operand / EURUSD_UNIT) == (0.003, 0.02)
    pip = 1.0 / EURUSD_UNIT
    assert counts["breakeven_pips"] * pip == 0.0025
    assert counts["trailing_pips"] * pip == 0.0035
    assert counts["profit_target_pips"] * pip == 0.01
    assert source.count("direction * profit_target_pips * g_pip_price") == 2


def test_stop_distance_actions_and_rejects_without_clamping() -> None:
    source = portable_source()
    low_operand, high_operand = stop_operands(source)
    low, high = low_operand / EURUSD_UNIT, high_operand / EURUSD_UNIT
    actionable, rejected = 43.4 * (1.0 / EURUSD_UNIT), 27.9 * (1.0 / EURUSD_UNIT)
    assert low <= actionable <= high, "43.4 pips must be actionable"
    assert rejected < low, "27.9 pips must stay rejected"
    assert "const double distance = sl_atr_multiplier * atr[0];" in source
    assert "MathMax(distance" not in source and "MathMin(distance" not in source


def test_unit_validation_refuses_invalid_and_incompatible_declarations() -> None:
    source = portable_source()
    low_operand, high_operand = stop_operands(source)
    need(r"if\(!Positive\(InpPipsPerPriceUnit\) \|\| !Positive\(tick_size\)\)", source, "unit positivity guard")
    need(r"if\(!OnGrid\(pip, tick_size\) \|\| !OnGrid\(min_stop, tick_size\)", source, "tick alignment guard")
    assert "pip < 2.2250738585072014e-308" in source
    # Derived from the SOURCE, never assumed: the pip floor is what stops an
    # absolute grid tolerance from accepting a positive sub-tick pip that
    # rounds to the ZERO grid point (the unit=1e13/tick=0.01 counterexample).
    subtick_guard = subtick_guard_precedes_grid(source)
    cases = [
        (GOLD_UNIT, 0.01, True),
        (EURUSD_UNIT, 0.00001, True),
        (EURUSD_UNIT, 0.0001, True),
        (0.0, 0.01, False),
        (-10.0, 0.01, False),
        (math.nan, 0.01, False),
        (math.inf, 0.01, False),
        (1e308, 0.01, False),
        (1e-308, 0.01, False),
        (GOLD_UNIT, 0.003, False),
        (EURUSD_UNIT, 0.0003, False),
        (1e13, 0.01, False),  # pip 1e-13 is 1e-11 ticks: rounds to the ZERO grid point
        (1e6, 0.01, False),  # pip 1e-6 is a sub-tick fraction
        (200.0, 0.01, False),  # pip is exactly half a tick
        (100.0, 0.01, True),  # pip is exactly one tick: the floor admits equality
        (math.nextafter(100.0, 0.0), 0.01, True),  # pip one ulp above one tick
    ]
    for unit, tick, expected in cases:
        assert (
            mirror_unit_init(unit, tick, low_operand, high_operand, subtick_guard) is expected
        ), (unit, tick, expected)
    assert subtick_guard, "Unit_Init must refuse a sub-tick pip before grid validation"


def test_grid_mirror_accepts_aligned_ticks_and_refuses_misaligned_ones() -> None:
    source = portable_source()
    need(r"MathAbs\(price - MathRound\(scaled\) \* tick_size\) <= tick_size \* 1e-8", source, "OnGrid tolerance")
    assert mirror_on_grid(0.1, 0.01) and mirror_on_grid(3.0, 0.01) and mirror_on_grid(20.0, 0.01)
    assert mirror_on_grid(0.0001, 0.00001) and mirror_on_grid(0.003, 0.00001) and mirror_on_grid(0.02, 0.00001)
    assert not mirror_on_grid(0.1, 0.003)
    assert not mirror_on_grid(0.003, 0.0031)
