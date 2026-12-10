"""Pure reconstruction of frozen staged-selection evidence.

This module deliberately imports neither storage nor campaign so storage projections and
campaign gates share the promotion calculation without creating a tester import path.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from decimal import Decimal, InvalidOperation

from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.models import ScreeningPointV1, StagedOptimizationResult
from rtb.optimization.profile_plan import validate_profile_document
from rtb.optimization.promotion import promote_stable_diverse


def reconstruct_funnel_promotion(
    *, plan_json: str, plan_sha256: str, promotion_row: tuple[str, str, str, str, str],
    resolve: Callable[[str, tuple[int, ...]], dict[int, dict[str, object]]],
) -> tuple[dict[str, object], object]:
    """Recompute the frozen Model1 promotion from its resolved dispatches."""
    document = json.loads(plan_json)
    if plan_sha256 != hashlib.sha256(plan_json.encode()).hexdigest():
        raise ValueError("staged plan digest differs")
    validate_profile_document(document)
    points = tuple(json.loads(raw) for raw in document["points"])
    policy = _policy(document["promotion_policy"])
    screening_rows = resolve("SCREENING_MODEL1_M1_OHLC", tuple(range(len(points))))
    screening = tuple(
        ScreeningPointV1(
            ordinal,
            document["points"][ordinal],
            str(_finite(screening_rows[ordinal].get("objective"))),
            screening_rows[ordinal].get("selectable") is True,
        )
        for ordinal in range(len(points))
    )
    promotion = promote_stable_diverse(screening, policy)
    expected = (
        plan_sha256, promotion.screening_root_sha256, policy.canonical_json(),
        promotion.canonical_json(), promotion.canonical_sha256(),
    )
    if promotion_row != expected:
        raise ValueError("staged promotion differs from recomputed ground truth")
    return document, promotion


def reconstruct_staged_result(
    *, plan_json: str, plan_sha256: str, promotion_row: tuple[str, str, str, str, str],
    supplied: StagedOptimizationResult,
    resolve: Callable[[str, tuple[int, ...]], dict[int, dict[str, object]]],
) -> tuple[dict[str, object], list[dict[str, object]], int]:
    """Recompute plan, promotion and winner from receipt-authenticated outcomes."""
    document, promotion = reconstruct_funnel_promotion(
        plan_json=plan_json,
        plan_sha256=plan_sha256,
        promotion_row=promotion_row,
        resolve=resolve,
    )
    ordinals = tuple(point.ordinal for point in promotion.shortlist)
    decisive_rows = resolve("DECISIVE_MODEL4", ordinals)
    decisive = [
        decisive_ranking_row(decisive_rows[ordinal], ordinal, document["points"][ordinal])
        for ordinal in ordinals
    ]
    selectable = [row for row in decisive if row["objective"] is not None]
    if not selectable:
        raise ValueError("staged result has no selectable point")
    winner = min(selectable, key=lambda row: (-Decimal(str(row["objective"])), row["ordinal"]))
    root = hashlib.sha256(_canonical(decisive).encode()).hexdigest()
    fresh = StagedOptimizationResult(
        plan_sha256, promotion.canonical_sha256(), int(winner["ordinal"]),
        str(winner["parameters_json"]), root,
    )
    if fresh.canonical_json() != supplied.canonical_json():
        raise ValueError("supplied staged result differs from recomputed staged result")
    return document, decisive, ordinals.index(fresh.winner_ordinal)


def decisive_ranking_row(
    outcome: dict[str, object], ordinal: int, parameters_json: str,
) -> dict[str, object]:
    objective = outcome.get("objective")
    if outcome.get("selectable") is False and objective is None:
        score = None
    elif outcome.get("selectable") is True:
        score = str(_finite(objective))
    else:
        raise ValueError("decisive selectability is malformed")
    return {"objective": score, "ordinal": ordinal, "parameters_json": parameters_json}


def _policy(raw: object) -> PromotionPolicyV1:
    if not isinstance(raw, dict):
        raise ValueError("staged promotion policy is malformed")
    return PromotionPolicyV1(
        quantum=raw["quantum"],
        normalization_bounds={
            key: tuple(value) for key, value in raw["normalization_bounds"].items()
        },
        plateau_radius=raw["plateau_radius"],
        plateau_epsilon=raw["plateau_epsilon"],
        minimum_neighbours=raw["minimum_neighbours"],
        shortlist_k=raw["shortlist_k"],
        minimum_k=raw["minimum_k"],
        objective_name=raw["objective_name"],
        plateau_version=raw["plateau_version"],
        diversity_version=raw["diversity_version"],
        tie_order=tuple(raw["tie_order"]),
        second_floor_fraction=raw.get("second_floor_fraction"),
    )


def _finite(raw: object) -> Decimal:
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("staged objective is invalid") from exc
    if not value.is_finite():
        raise ValueError("staged objective is non-finite")
    return value


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
