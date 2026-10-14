"""Synthetic exact-domain proof, with no provider/tester execution."""
from dataclasses import replace
from fractions import Fraction

import pytest

from rtb.optimization.errors import OptimizationError, OptimizationGridError
from rtb.optimization.profile_config import EligibleParameter, PercentAxis
from rtb.optimization.profile_domains import percent_domain


def domain(anchor, **overrides):
    kind = "int" if type(anchor) is int else "real"
    item = EligibleParameter("p", kind, anchor, -10**20, 10**20, "native-units")
    return percent_domain(anchor, PercentAxis("p", **overrides), item)


@pytest.mark.parametrize("anchor,expected", [
    (10, [8, 9, 10, 11, 12]), (-10, [-12, -11, -10, -9, -8]),
    (10.0, [8.0, 9.0, 10.0, 11.0, 12.0]),
    (-10.0, [-12.0, -11.0, -10.0, -9.0, -8.0]),
])
def test_defaults_sign_native_units_and_fraction_steps(anchor, expected):
    raw = domain(anchor)
    assert raw["values"] == expected
    assert raw["requested_levels"] == raw["effective_levels"] == 5
    assert raw["invalid_count"] == raw["duplicate_count"] == 0
    assert raw["unit"] == "native-units"
    assert raw["nominal_step"] == "1"
    assert raw["actual_steps"] == ["1"] * 4


@pytest.mark.parametrize("anchor", [0, 0.0, -0.0])
def test_zero_without_invented_scale_is_a_declared_singleton(anchor):
    raw = domain(anchor)
    assert raw["values"] == [anchor]
    assert raw["effective_levels"] == 1 and raw["duplicate_count"] == 4
    assert raw["reason"] == "zero_anchor_no_scale"
    assert raw["raw_bounds"] == ["0", "0"]
    assert raw["anchor"] == 0
    assert "-" not in str(raw["values"][0])


def test_explicit_zero_scale_and_odd_level_override():
    assert domain(0, zero_anchor_span=2)["values"] == [-2, -1, 0, 1, 2]
    assert domain(-10, percent=30, requested_levels=7)["values"] == list(range(-13, -6))


def test_ties_to_even_integer_lattice_and_real_conversion_collisions():
    raw = domain(1, percent=100)
    assert raw["values"] == [0, 1, 2] and raw["duplicate_count"] == 2
    assert round(Fraction(1, 2)) == 0 and round(Fraction(3, 2)) == 2
    anchor = float(2**53)
    item = EligibleParameter("p", "real", anchor, anchor - 4, anchor + 4)
    raw = percent_domain(anchor, PercentAxis("p", percent=100 / anchor), item)
    assert raw["effective_levels"] < raw["requested_levels"]
    assert raw["duplicate_count"] > 0
    assert raw["values"].count(anchor) == 1


@pytest.mark.parametrize("anchor", [10, -10])
def test_bounds_discard_without_clamping_or_refill(anchor):
    raw = domain(anchor, min_value=anchor - 1, max_value=anchor + 1)
    assert raw["values"] == [anchor - 1, anchor, anchor + 1]
    assert raw["invalid_count"] == 2
    assert raw["lower_truncated"] and raw["upper_truncated"]
    assert raw["effective_levels"] == 3
    assert raw["effective_bounds"] == [str(anchor - 1), str(anchor + 1)]


def test_legal_intersection_and_post_integer_conversion_validation():
    item = EligibleParameter("p", "int", 3, 0, 10)
    raw = percent_domain(3, PercentAxis("p", percent=30, max_value=3.9), item)
    assert raw["values"] == [2, 3] and 4 not in raw["values"]
    assert raw["invalid_count"] == 1 and raw["duplicate_count"] == 2
    raw = percent_domain(3, PercentAxis("p", percent=100), replace(item, max_value=4))
    assert all(0 <= value <= 4 for value in raw["values"])


@pytest.mark.parametrize("kwargs", [
    {"percent": value} for value in [True, None, 0, -1, float("nan"), float("inf")]
] + [
    {"requested_levels": value} for value in [True, None, 1, 2, 4, 5.0]
] + [
    {"zero_anchor_span": value} for value in [True, 0, -1, float("inf")]
] + [{"mode": "unknown"}, {"min_value": True}, {"max_value": float("nan")}])
def test_bad_closed_controls_refuse(kwargs):
    with pytest.raises(OptimizationError):
        PercentAxis("p", **kwargs)


@pytest.mark.parametrize("anchor", [True, None, "10", 10.0, -1, 101])
def test_anchor_type_and_legal_bounds_refuse(anchor):
    with pytest.raises(OptimizationGridError):
        percent_domain(anchor, PercentAxis("p"), EligibleParameter("p", "int", 10, 0, 100))
