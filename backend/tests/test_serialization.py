"""Tests for `rtb.serialization` -- the shared non-finite JSON sanitizer.

Until this module existed the helper was a private, byte-identical copy in
six modules (`rtb.campaign.optimization_gate`/`sensitivity_gate`/
`walk_forward_gate`, `rtb.optimization.models`, `rtb.sensitivity.models`,
`rtb.robustness.models`), covered only indirectly through each caller's
own `to_json()` tests. Now that it is ONE shared implementation, its
contract is tested here directly: every caller's `allow_nan=False`
tripwire depends on it, so a regression here is a regression everywhere.
"""

from __future__ import annotations

import json
import math

from rtb.serialization import sanitize_non_finite


def test_non_finite_floats_become_none() -> None:
    assert sanitize_non_finite(float("nan")) is None
    assert sanitize_non_finite(float("inf")) is None
    assert sanitize_non_finite(float("-inf")) is None


def test_finite_floats_pass_through_unchanged() -> None:
    for value in (0.0, -0.0, 1.5, -2.5, 1e308):
        result = sanitize_non_finite(value)
        assert result == value
        assert math.copysign(1.0, result) == math.copysign(1.0, value)


def test_non_float_atoms_pass_through_untouched() -> None:
    # A STRING "nan" and a bool are not floats: sanitizing them would be a
    # silent data change, not a hardening.
    for value in (7, -3, True, False, None, "nan", "inf", "", "x", 10**400):
        assert sanitize_non_finite(value) is value


def test_recurses_through_nested_dicts_and_lists() -> None:
    payload = {
        "a": float("nan"),
        "b": [1.0, float("inf"), [{"deep": float("-inf")}]],
        "c": {"d": {"e": float("nan")}},
    }
    assert sanitize_non_finite(payload) == {
        "a": None,
        "b": [1.0, None, [{"deep": None}]],
        "c": {"d": {"e": None}},
    }


def test_dict_keys_are_preserved_verbatim() -> None:
    # `params`/`base_params`/`best_params`/`offsets` carry CALLER-DECLARED
    # axis names as keys; only the VALUES are sanitized.
    assert sanitize_non_finite({"nan": float("nan"), "inf": 1.0}) == {"nan": None, "inf": 1.0}


def test_tuples_are_returned_as_lists() -> None:
    result = sanitize_non_finite((1.0, float("nan")))
    assert result == [1.0, None]
    assert isinstance(result, list)


def test_empty_containers_survive() -> None:
    assert sanitize_non_finite({}) == {}
    assert sanitize_non_finite([]) == []


def test_output_is_always_serializable_with_allow_nan_false() -> None:
    # The whole point: after sanitizing, `allow_nan=False` is a tripwire
    # that can never fire in normal operation.
    payload = {
        "scores": (float("nan"), float("inf"), 1.0),
        "params": {"axis": float("-inf")},
        "folds": [{"metric": float("nan")}],
    }
    dumped = json.dumps(sanitize_non_finite(payload), allow_nan=False, separators=(",", ":"))
    assert dumped == '{"scores":[null,null,1.0],"params":{"axis":null},"folds":[{"metric":null}]}'
