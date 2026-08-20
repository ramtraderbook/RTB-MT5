"""Pure deterministic stable/diverse promotion for staged optimization."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.models import PromotedPointV1, PromotionResultV1, ScreeningPointV1

__all__ = ["PromotionError", "promote_stable_diverse"]


class PromotionError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class _Eligible:
    point: ScreeningPointV1
    objective: Decimal
    coordinates: tuple[Decimal, ...]
    worst: Decimal
    median: Decimal


def _finite_decimal(raw: object, label: str) -> Decimal:
    if isinstance(raw, bool):
        raise PromotionError(f"{label} must be a finite decimal")
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, TypeError) as exc:
        raise PromotionError(f"{label} must be a finite decimal") from exc
    if not value.is_finite():
        raise PromotionError(f"{label} must be a finite decimal")
    return value


def _decimal_text(value: Decimal, quantum: Decimal) -> str:
    return format(value.quantize(quantum, rounding=ROUND_HALF_EVEN), "f")


def _distance_squared(left: tuple[Decimal, ...], right: tuple[Decimal, ...]) -> Decimal:
    return sum(((a - b) ** 2 for a, b in zip(left, right, strict=True)), Decimal(0))


def promote_stable_diverse(
    points: tuple[ScreeningPointV1, ...], policy: PromotionPolicyV1
) -> PromotionResultV1:
    if not points:
        raise PromotionError("promotion requires screening points")
    if tuple(point.ordinal for point in points) != tuple(range(len(points))):
        raise PromotionError("screening ordinal order is incomplete or reordered")
    quantum = _finite_decimal(policy.quantum, "quantum")
    radius_squared = _finite_decimal(policy.plateau_radius, "plateau radius") ** 2
    epsilon = _finite_decimal(policy.plateau_epsilon, "plateau epsilon")
    names = tuple(sorted(policy.normalization_bounds))
    decoded: list[tuple[ScreeningPointV1, Decimal, tuple[Decimal, ...]]] = []
    for point in points:
        try:
            parameters = json.loads(point.parameters_json)
            canonical = json.dumps(
                parameters, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise PromotionError("parameters must be finite canonical JSON") from exc
        if not isinstance(parameters, dict) or canonical != point.parameters_json:
            raise PromotionError("parameters must be canonical JSON objects")
        coordinates: list[Decimal] = []
        for name in names:
            low_raw, high_raw = policy.normalization_bounds[name]
            low, high = _finite_decimal(low_raw, "lower bounds"), _finite_decimal(
                high_raw, "upper bounds"
            )
            value = _finite_decimal(parameters.get(name), f"parameter {name}")
            if not low <= value <= high:
                raise PromotionError(f"parameter {name} is outside frozen bounds")
            coordinates.append((value - low) / (high - low))
        objective = _finite_decimal(point.objective, "objective").quantize(
            quantum, rounding=ROUND_HALF_EVEN
        )
        decoded.append((point, objective, tuple(coordinates)))

    eligible: list[_Eligible] = []
    for point, objective, coordinates in decoded:
        if not point.selectable:
            continue
        neighbours = [
            other_objective
            for other, other_objective, other_coordinates in decoded
            if other.selectable
            and other.ordinal != point.ordinal
            and _distance_squared(coordinates, other_coordinates) <= radius_squared
            and abs(objective - other_objective) <= epsilon
        ]
        if len(neighbours) < policy.minimum_neighbours:
            continue
        plateau = sorted((objective, *neighbours))
        middle = len(plateau) // 2
        median = (
            plateau[middle]
            if len(plateau) % 2
            else (plateau[middle - 1] + plateau[middle]) / Decimal(2)
        ).quantize(quantum, rounding=ROUND_HALF_EVEN)
        eligible.append(_Eligible(point, objective, coordinates, min(plateau), median))
    if len(eligible) < policy.minimum_k:
        raise PromotionError(
            f"promotion has {len(eligible)} eligible point(s), below minimum_k={policy.minimum_k}"
        )

    def stability(item: _Eligible) -> tuple[Decimal, Decimal, Decimal, str]:
        return (-item.worst, -item.median, -item.objective, item.point.parameters_json)
    remaining = sorted(eligible, key=stability)
    selected = [remaining.pop(0)]
    while remaining and len(selected) < policy.shortlist_k:
        remaining.sort(
            key=lambda item: (
                -min(_distance_squared(item.coordinates, prior.coordinates) for prior in selected),
                *stability(item),
            )
        )
        selected.append(remaining.pop(0))
    screening_json = json.dumps(
        [{"objective": point.objective, "ordinal": point.ordinal,
          "parameters_json": point.parameters_json, "selectable": point.selectable}
         for point in points],
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    )
    promoted = tuple(
        PromotedPointV1(
            item.point.ordinal, item.point.parameters_json,
            _decimal_text(item.objective, quantum), _decimal_text(item.worst, quantum),
            _decimal_text(item.median, quantum),
        )
        for item in selected
    )
    return PromotionResultV1(
        policy.canonical_sha256(), hashlib.sha256(screening_json.encode()).hexdigest(),
        tuple(item.point.ordinal for item in sorted(eligible, key=lambda item: item.point.ordinal)),
        promoted,
    )
