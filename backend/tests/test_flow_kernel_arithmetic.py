"""Tests for the ARITHMETIC MODEL of `backend/mql5/kernel/RiskSizing.mqh`'s
`Risk_LotForCashRisk()` step-normalization + effective_min/effective_max
clamp-down (Judgment-Day round 2 audit finding F11).

IMPORTANT -- what this file actually proves: `RiskSizing.mqh` is MQL5 and
is never compiled or executed anywhere in this repository (there is no
MetaEditor/MT5 terminal in this CI environment), so this suite cannot
call the real kernel function. `_mirror_clamp_volume()` below is a
hand-transcribed pure-Python mirror of ONLY the post-cash-risk-divide
arithmetic in `Risk_LotForCashRisk()` -- the step normalization and the
effective_min/effective_max clamp-down, i.e. `RiskSizing.mqh` lines
~94-166 at the time this file was written. It is a model of that
arithmetic, not a test of the compiled kernel. If a future change edits
`RiskSizing.mqh`'s clamp arithmetic (the floor/epsilon expressions, the
bound tolerance, or the refusal ordering) without updating this mirror
to match, this suite silently stops proving anything real about the
kernel -- `TestMirrorMatchesAuditedSource` below exists to catch that
drift as cheaply as possible by pinning the exact source substrings the
mirror models; keep both in sync.

Covers audit finding F10 (blind judge A, round 1 fix regression): the
downward clamp's `MathFloor(... + 1e-8)` re-normalization, checked with a
strict `> effective_max`/`< effective_min` recheck, spuriously refused a
PERFECTLY step-aligned `effective_max` (e.g. 0.7 on a 0.1 step) because
IEEE-754 double reconstruction of `n * volume_step` can land a few ULPs
past the bound. The fix tolerates representation-distance drift via
`bound_epsilon` while still refusing genuine out-of-range cases.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RISK_SIZING_MQH = _REPO_ROOT / "backend" / "mql5" / "kernel" / "RiskSizing.mqh"


def _mirror_clamp_volume(
    raw_volume: float,
    *,
    volume_step: float,
    volume_min: float,
    volume_max: float,
    design_min_lot: float = 0.0,
    design_max_lot: float = 0.0,
) -> float:
    """Pure-Python mirror of `Risk_LotForCashRisk()`'s step-normalization
    and effective_min/effective_max clamp-down -- see this module's
    docstring for what this is and is not a test of. `raw_volume` stands
    in for the already-computed `cash_risk / value_per_lot` the real
    kernel derives further up the function; everything from that point
    onward is modeled here."""
    volume = raw_volume
    if not math.isfinite(volume):
        return 0.0

    if not (
        math.isfinite(volume_step)
        and math.isfinite(volume_min)
        and math.isfinite(volume_max)
    ):
        return 0.0
    if volume_step <= 0.0 or volume_min <= 0.0 or volume_max <= 0.0:
        return 0.0

    # Mirrors RiskSizing.mqh: "Normalize to the broker's own step ..."
    volume = math.floor(volume / volume_step + 1e-8) * volume_step
    if not math.isfinite(volume) or volume <= 0.0:
        return 0.0

    effective_min = volume_min
    effective_max = volume_max
    if design_min_lot > 0.0:
        effective_min = max(effective_min, design_min_lot)
    if design_max_lot > 0.0:
        effective_max = min(effective_max, design_max_lot)
    if effective_min > effective_max:
        return 0.0  # degenerate design/broker bound combination -- refuse

    # Below-budget fail-closed.
    if volume < effective_min:
        return 0.0

    if volume > effective_max:
        volume = effective_max
        # Mirrors RiskSizing.mqh: "Re-normalize the downward-clamped
        # result via FLOOR-to-step, not CEIL ..."
        volume = math.floor((volume / volume_step) + 1e-8) * volume_step
        if not math.isfinite(volume):
            return 0.0
        # Audit finding F10: tolerate IEEE-754 representation drift of
        # the reconstructed volume around whichever bound it is resting
        # against, but only within representation distance -- never a
        # real gap.
        bound_epsilon = volume_step * 1e-8
        if volume > effective_max and volume - effective_max <= bound_epsilon:
            volume = effective_max
        elif volume < effective_min and effective_min - volume <= bound_epsilon:
            volume = effective_min
        if volume < effective_min or volume > effective_max:
            return 0.0

    if not math.isfinite(volume) or volume <= 0.0:
        return 0.0

    return volume


# A `raw_volume` comfortably larger than every `effective_max` in the
# table below, so every row (other than the below-budget case) exercises
# the downward clamp-to-effective_max branch, exactly like the audit's
# reproduction.
_LARGE_RAW_VOLUME = 1_000.0


class TestClampAgainstAlignedAndUnalignedBounds:
    """The full case table from audit finding F10 (blind judge A, and
    independently reproduced numerically): a prior fix's `MathFloor`
    re-normalization refused perfectly step-aligned `effective_max`
    bounds because reconstruction landed one ULP past them."""

    @pytest.mark.parametrize(
        ("effective_max", "volume_step", "effective_min", "expected"),
        [
            # Unaligned effective_max -- the round-1 fix already handled
            # this case correctly; kept here as a control.
            pytest.param(0.055, 0.01, 0.01, 0.05, id="unaligned-0.055-step-0.01"),
            # ALIGNED effective_max -- F10's regression: round-1's floor
            # reconstruction (7 * 0.1 == 0.7000000000000001) landed one
            # ULP past 0.7 and the strict recheck refused it.
            pytest.param(0.7, 0.1, 0.01, 0.7, id="aligned-0.7-step-0.1-F10"),
            pytest.param(0.3, 0.1, 0.01, 0.3, id="aligned-0.3-step-0.1-F10"),
            # Aligned bounds that happened to reconstruct without ULP
            # drift -- must keep working exactly as before.
            pytest.param(1.1, 0.1, 0.01, 1.1, id="aligned-1.1-step-0.1"),
            pytest.param(0.05, 0.01, 0.01, 0.05, id="aligned-0.05-step-0.01"),
            # Genuine refusal: no step-aligned volume exists inside
            # [effective_min, effective_max] at all -- must STILL refuse
            # after the F10 tolerance fix, not be swallowed by it.
            pytest.param(0.055, 0.01, 0.052, 0.0, id="no-valid-lot-in-range-refuses"),
        ],
    )
    def test_case_table(
        self, effective_max: float, volume_step: float, effective_min: float, expected: float
    ) -> None:
        got = _mirror_clamp_volume(
            _LARGE_RAW_VOLUME,
            volume_step=volume_step,
            volume_min=effective_min,
            volume_max=effective_max,
        )
        assert got == pytest.approx(expected, abs=1e-9)

    def test_aligned_bound_never_returns_above_effective_max(self) -> None:
        # Explicit regression guard for F10's own "never above
        # effective_max by anything a broker would reject" requirement.
        got = _mirror_clamp_volume(
            _LARGE_RAW_VOLUME, volume_step=0.1, volume_min=0.01, volume_max=0.7
        )
        assert got <= 0.7


class TestSurvivingRequirementsUnaffectedByTheF10Fix:
    """The F10 fix must not touch any of these pre-existing refusals."""

    def test_below_budget_refuses(self) -> None:
        # raw_volume undershoots effective_min entirely -- never enters
        # the clamp-to-max branch at all.
        got = _mirror_clamp_volume(
            0.001, volume_step=0.01, volume_min=0.05, volume_max=1.0
        )
        assert got == 0.0

    def test_degenerate_bounds_refuse(self) -> None:
        # design_min_lot > design_max_lot -- effective_min > effective_max.
        got = _mirror_clamp_volume(
            _LARGE_RAW_VOLUME,
            volume_step=0.1,
            volume_min=0.01,
            volume_max=1.0,
            design_min_lot=0.5,
            design_max_lot=0.2,
        )
        assert got == 0.0

    def test_final_non_positive_volume_refuses(self) -> None:
        got = _mirror_clamp_volume(
            0.0, volume_step=0.1, volume_min=0.01, volume_max=1.0
        )
        assert got == 0.0

    @pytest.mark.parametrize("raw", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_raw_volume_refuses(self, raw: float) -> None:
        got = _mirror_clamp_volume(
            raw, volume_step=0.1, volume_min=0.01, volume_max=1.0
        )
        assert got == 0.0

    def test_unaligned_with_valid_lot_still_returns_the_floored_lot(self) -> None:
        # Audit finding G5.1's own original case: an unaligned
        # effective_max with a genuinely reachable smaller step-aligned
        # lot inside range must still succeed.
        got = _mirror_clamp_volume(
            _LARGE_RAW_VOLUME, volume_step=0.01, volume_min=0.01, volume_max=0.055
        )
        assert got == pytest.approx(0.05, abs=1e-9)


class TestMirrorMatchesAuditedSource:
    """Cheap structural drift guard: pins the specific `RiskSizing.mqh`
    source lines this mirror models. If these substrings disappear
    (i.e. the arithmetic changed shape), this fails loudly instead of
    the mirror silently going stale relative to the real kernel."""

    def test_mqh_file_exists(self) -> None:
        assert _RISK_SIZING_MQH.is_file()

    def test_pinned_arithmetic_lines_present(self) -> None:
        text = _RISK_SIZING_MQH.read_text(encoding="utf-8")
        expected_substrings = (
            # Initial step normalization (mirrored above).
            "volume = MathFloor(volume / volume_step + 1e-8) * volume_step;",
            # effective_min/effective_max derivation.
            "effective_min = MathMax(effective_min, design_min_lot);",
            "effective_max = MathMin(effective_max, design_max_lot);",
            # Downward clamp-to-effective_max + re-floor (mirrored above).
            "volume = effective_max;",
            "volume = MathFloor((volume / volume_step) + 1e-8) * volume_step;",
            # F10's representation-distance tolerance (mirrored above).
            "const double bound_epsilon = volume_step * 1e-8;",
            "volume > effective_max && volume - effective_max <= bound_epsilon",
            "volume < effective_min && effective_min - volume <= bound_epsilon",
        )
        missing = [s for s in expected_substrings if s not in text]
        assert not missing, (
            "RiskSizing.mqh's clamp arithmetic no longer matches what "
            "test_flow_kernel_arithmetic.py's _mirror_clamp_volume() models "
            f"-- missing substring(s): {missing!r}. Update the mirror to "
            "match the new arithmetic, then update this pinned list."
        )
