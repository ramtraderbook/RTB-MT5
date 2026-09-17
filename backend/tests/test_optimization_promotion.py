from __future__ import annotations

import json

import pytest

from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.models import ScreeningPointV1
from rtb.optimization.promotion import PromotionError, promote_stable_diverse


def _policy(**overrides: object) -> PromotionPolicyV1:
    values: dict[str, object] = {
        "quantum": "0.001",
        "normalization_bounds": {"a": ("0", "10"), "b": ("0", "10")},
        "plateau_radius": "0.15",
        "plateau_epsilon": "1",
        "minimum_neighbours": 1,
        "shortlist_k": 2,
        "minimum_k": 2,
        "objective_name": "mar-v1",
    }
    values.update(overrides)
    return PromotionPolicyV1(**values)


def _point(ordinal: int, a: object, b: object, score: object) -> ScreeningPointV1:
    return ScreeningPointV1(
        ordinal=ordinal,
        parameters_json=json.dumps({"a": a, "b": b}, sort_keys=True, separators=(",", ":")),
        objective=str(score),
        selectable=True,
    )


def test_fixed_plan_promotion_freezes_the_single_selectable_member() -> None:
    policy = _policy(
        normalization_bounds={}, minimum_neighbours=0, shortlist_k=2, minimum_k=1
    )
    point = ScreeningPointV1(0, '{"fixed_stop":6,"target_r":3}', "10", True)

    result = promote_stable_diverse((point,), policy)

    assert [member.ordinal for member in result.shortlist] == [0]
    assert result.shortlist[0].parameters_json == point.parameters_json


def test_promotion_selects_stable_then_diverse_points_and_replays_bytes() -> None:
    points = (
        _point(0, 0, 0, "10"),
        _point(1, 0, 1, "9.5"),
        _point(2, 10, 10, "9.4"),
        _point(3, 10, 9, "9.3"),
    )
    first = promote_stable_diverse(points, _policy())
    second = promote_stable_diverse(points, _policy())
    assert [point.ordinal for point in first.shortlist] == [0, 2]
    assert first.canonical_json() == second.canonical_json()
    assert first.canonical_sha256() == second.canonical_sha256()
    assert first.policy_sha256 == _policy().canonical_sha256()


def test_promotion_quantizes_scores_and_breaks_ties_by_parameter_bytes() -> None:
    policy = _policy(
        plateau_radius="1", plateau_epsilon="0", shortlist_k=1, minimum_k=1
    )
    points = (
        _point(0, 5, 5, "9.5004"),
        _point(1, 5, 5.1, "9.50049"),
    )
    result = promote_stable_diverse(points, policy)
    assert result.shortlist[0].parameters_json == '{"a":5,"b":5.1}'
    assert result.shortlist[0].quantized_objective == "9.500"


@pytest.mark.parametrize(
    ("policy", "points", "message"),
    [
        (_policy(minimum_neighbours=2), (_point(0, 0, 0, 1), _point(1, 0, 1, 1)), "minimum_k"),
        (_policy(), (_point(0, 0, 0, "NaN"),), "finite"),
        (_policy(), (_point(1, 0, 0, 1), _point(0, 0, 1, 1)), "ordinal"),
        (_policy(), (_point(0, 11, 0, 1), _point(1, 10, 0, 1)), "bounds"),
    ],
)
def test_promotion_refuses_insufficient_nonfinite_reordered_or_out_of_bounds(
    policy: PromotionPolicyV1,
    points: tuple[ScreeningPointV1, ...],
    message: str,
) -> None:
    with pytest.raises((PromotionError, ValueError), match=message):
        promote_stable_diverse(points, policy)


def test_promotion_policy_refuses_nonfinite_arithmetic() -> None:
    with pytest.raises(ValueError, match="finite"):
        _policy(quantum="NaN")
