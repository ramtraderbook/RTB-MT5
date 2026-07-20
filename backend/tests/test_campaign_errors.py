"""Direct unit tests for `rtb.campaign.errors._aggregate_equal()` and
`rtb.campaign.errors._raise_if_aggregate_mismatch()` (change
`gate-aggregate-trust-hardening`, resilience hardening round).

Until now the NaN-aware equality rule was exercised only transitively,
through the walk-forward/sensitivity/Monte-Carlo gates' own
`_validate_*_aggregates()` guards. This module pins the rule
INDEPENDENTLY of any gate, against small synthetic dataclasses local to
this file, so the helper's own contract can never silently drift
without a gate happening to notice.

Every `NaN` used below is constructed via `float("nan")` at the point
of use rather than reused from a shared constant, so a passing test
here cannot be hiding behind CPython's per-object identity shortcut
(the same shortcut the module docstring for `_aggregate_equal()`'s
Mapping branch calls out as the reason plain `==` happens to work
TODAY for by-reference dict fields) — these tests must observe the
helper's actual recursive, value-based NaN handling.
"""

from __future__ import annotations

import dataclasses

import pytest

from rtb.campaign.errors import (
    AggregateMismatchError,
    _aggregate_equal,
    _raise_if_aggregate_mismatch,
)


def _nan() -> float:
    """A freshly constructed NaN float object (never the same object
    twice), so tests exercise value-based recursion rather than an
    identity shortcut."""
    return float("nan")


@dataclasses.dataclass(frozen=True)
class _Inner:
    value: float


@dataclasses.dataclass(frozen=True)
class _Outer:
    label: str
    stat: float
    windows: tuple[_Inner, ...]
    params: dict[str, float]


@dataclasses.dataclass(frozen=True)
class _OtherOuter:
    """Structurally identical to `_Outer` (same field names/types) but
    a DIFFERENT dataclass type -- used to pin Fix 2's top-level type
    check."""

    label: str
    stat: float
    windows: tuple[_Inner, ...]
    params: dict[str, float]


# ---------------------------------------------------------------------
# _aggregate_equal() -- plain float fields
# ---------------------------------------------------------------------


def test_both_nan_same_field_is_equal() -> None:
    assert _aggregate_equal(_nan(), _nan()) is True


@pytest.mark.parametrize("a, b", [(_nan(), 1.0), (1.0, _nan())])
def test_nan_vs_finite_is_unequal_either_direction(a: float, b: float) -> None:
    assert _aggregate_equal(a, b) is False


def test_finite_vs_different_finite_is_unequal() -> None:
    assert _aggregate_equal(1.0, 2.0) is False


def test_finite_vs_same_finite_is_equal() -> None:
    assert _aggregate_equal(1.0, 1.0) is True


# ---------------------------------------------------------------------
# _aggregate_equal() -- nested tuple elements
# ---------------------------------------------------------------------


def test_nested_tuple_with_nan_element_equal_to_itself() -> None:
    a = (_Inner(_nan()), _Inner(2.0))
    b = (_Inner(_nan()), _Inner(2.0))
    assert _aggregate_equal(a, b) is True


def test_nested_tuple_with_nan_element_unequal_on_tampered_element() -> None:
    a = (_Inner(_nan()), _Inner(2.0))
    tampered = (_Inner(_nan()), _Inner(3.0))
    assert _aggregate_equal(a, tampered) is False


def test_tuple_length_mismatch_is_unequal_and_does_not_raise() -> None:
    short = (_Inner(1.0),)
    long_ = (_Inner(1.0), _Inner(2.0))
    # zip(..., strict=True) would raise ValueError on mismatched
    # lengths if the length guard were ever removed; assert this stays
    # a plain False, never an exception.
    assert _aggregate_equal(short, long_) is False


# ---------------------------------------------------------------------
# _aggregate_equal() -- Mapping/dict fields (Fix 1)
# ---------------------------------------------------------------------


def test_nan_inside_dict_field_equal_to_itself() -> None:
    a = {"x": _nan(), "y": 2.0}
    b = {"x": _nan(), "y": 2.0}
    assert _aggregate_equal(a, b) is True


def test_dict_field_with_different_keys_is_unequal() -> None:
    a = {"x": 1.0}
    b = {"y": 1.0}
    assert _aggregate_equal(a, b) is False


def test_dict_field_with_tampered_value_is_unequal() -> None:
    a = {"x": _nan(), "y": 2.0}
    b = {"x": _nan(), "y": 3.0}
    assert _aggregate_equal(a, b) is False


# ---------------------------------------------------------------------
# _raise_if_aggregate_mismatch()
# ---------------------------------------------------------------------


def test_raise_if_aggregate_mismatch_identical_incl_nan_does_not_raise() -> None:
    fresh = _Outer(
        label="same",
        stat=_nan(),
        windows=(_Inner(_nan()), _Inner(1.0)),
        params={"a": _nan(), "b": 2.0},
    )
    supplied = _Outer(
        label="same",
        stat=_nan(),
        windows=(_Inner(_nan()), _Inner(1.0)),
        params={"a": _nan(), "b": 2.0},
    )
    _raise_if_aggregate_mismatch("test-gate", "candidate-1", fresh, supplied)


def test_raise_if_aggregate_mismatch_raises_on_genuine_tamper_naming_field() -> None:
    fresh = _Outer(label="ok", stat=1.0, windows=(), params={})
    supplied = _Outer(label="ok", stat=2.0, windows=(), params={})

    with pytest.raises(AggregateMismatchError) as excinfo:
        _raise_if_aggregate_mismatch("test-gate", "candidate-1", fresh, supplied)

    message = str(excinfo.value)
    assert "test-gate" in message
    assert "candidate-1" in message
    assert "stat" in message


def test_raise_if_aggregate_mismatch_different_dataclass_types_is_mismatch() -> None:
    fresh = _Outer(label="ok", stat=1.0, windows=(), params={})
    supplied = _OtherOuter(label="ok", stat=1.0, windows=(), params={})

    with pytest.raises(AggregateMismatchError):
        _raise_if_aggregate_mismatch("test-gate", "candidate-1", fresh, supplied)
