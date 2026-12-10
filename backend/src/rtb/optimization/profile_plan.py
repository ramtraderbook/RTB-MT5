"""Versioned bounded planning and frozen-plan validation, with no execution dependencies.

The hash stream and complement-rank Floyd selection follow the approved D2 contract.
Memory depends on axis domains and budget, never the Cartesian product. Digests bind
content; the existing staged repository/receipt chain remains authentication authority.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from fractions import Fraction

from rtb.optimization.errors import OptimizationError, OptimizationGridError
from rtb.optimization.models import OptimizationGridPoint
from rtb.optimization.profile_config import (
    AutomaticProfileConfig,
    PercentAxis,
    finite_number,
    parse_optimization_config,
)
from rtb.optimization.profile_domains import percent_domain

METHOD = "baseline-antipode-floyd-sha256-v1"


def canonical(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    )


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def _baseline(raw: Mapping[str, object]) -> dict[str, object]:
    result = dict(raw)
    for name, value in result.items():
        if not isinstance(name, str) or type(value) not in (int, float, bool, str, type(None)):
            raise OptimizationGridError("profile baseline must contain named scalar parameters")
        if type(value) in (int, float) and not finite_number(value):
            raise OptimizationGridError("profile baseline contains a nonfinite number")
        if type(value) is float and value == 0:
            result[name] = 0.0
    return result


def _typed(parameters: Mapping[str, object]) -> dict[str, object]:
    return {name: {"type": type(value).__name__, "value": value}
            for name, value in parameters.items()}


def _domains(base: dict[str, object], config: AutomaticProfileConfig) -> list[dict[str, object]]:
    eligible = {item.name: item for item in config.eligible_parameters}
    for item in eligible.values():
        observed = base.get(item.name)
        if type(observed) is not type(item.baseline) or observed != item.baseline:
            raise OptimizationGridError("eligible baseline differs from candidate parameter/type")
        if item.numeric_type == "real" and type(observed) is not float:
            raise OptimizationGridError("real eligibility requires a real baseline")
    domains = []
    for axis in sorted(config.axes, key=lambda axis: axis.name):
        item = eligible[axis.name]
        anchor = base[axis.name]
        if isinstance(axis, PercentAxis):
            domains.append(percent_domain(anchor, axis, item))
            continue
        if type(anchor) is int and Fraction(str(axis.step)).denominator != 1:
            raise OptimizationGridError("integer absolute axis requires an integer step")
        values = []
        for offset in range(-axis.n_steps, axis.n_steps + 1):
            exact = Fraction(str(anchor)) + offset * Fraction(str(axis.step))
            try:
                value = int(exact) if type(anchor) is int else float(exact)
            except OverflowError as error:
                raise OptimizationGridError("absolute profile domain overflows") from error
            if not finite_number(value):
                raise OptimizationGridError("absolute profile domain is not finite")
            if not item.min_value <= value <= item.max_value or (
                axis.min_value is not None and value < axis.min_value
            ) or (axis.max_value is not None and value > axis.max_value):
                raise OptimizationGridError("absolute profile domain exceeds declared bounds")
            values.append(0.0 if type(value) is float and value == 0 else value)
        unique = sorted(set(values))
        domains.append({"name": axis.name, "type": item.numeric_type, "values": unique,
                        "unit": item.unit, "requested_levels": len(values),
                        "duplicate_count": len(values) - len(unique),
                        "reason": "conversion_collision" if len(unique) < len(values) else None})
    return domains


class _HashStream:
    def __init__(self, seed: bytes):
        self.seed = seed
        self.counter = 0

    def randbelow(self, maximum: int) -> int:
        if maximum == 1:
            return 0
        bits = (maximum - 1).bit_length()
        size = (bits + 7) // 8
        while True:
            blocks = bytearray()
            while len(blocks) < size:
                blocks.extend(hashlib.sha256(
                    self.seed + b":draw:" + str(self.counter).encode("ascii")
                ).digest())
                self.counter += 1
            value = int.from_bytes(blocks[:size], "big") & ((1 << bits) - 1)
            if value < maximum:
                return value


def _full_rank(index: int, reserved: tuple[int, ...]) -> int:
    for rank in reserved:
        if index >= rank:
            index += 1
    return index


def _rank(coordinates: list[int], sizes: list[int]) -> int:
    rank = 0
    for coordinate, size in zip(coordinates, sizes, strict=True):
        rank = rank * size + coordinate
    return rank


def _coordinates(rank: int, sizes: list[int]) -> list[int]:
    result = []
    for size in reversed(sizes):
        rank, remainder = divmod(rank, size)
        result.append(remainder)
    return list(reversed(result))


@dataclass(frozen=True, slots=True)
class ProfilePlan:
    """Immutable canonical envelope; callers receive copies, not mutable authority."""
    envelope_json: str

    def envelope(self) -> dict[str, object]:
        return json.loads(self.envelope_json)

    def grid(self) -> tuple[OptimizationGridPoint, ...]:
        document = self.envelope()
        domains = document["domains"]
        sizes = [len(axis["values"]) for axis in domains]
        base = document["baseline"]
        baseline_indices = [axis["values"].index(base[axis["name"]]) for axis in domains]
        return tuple(OptimizationGridPoint(
            index=index,
            offsets={axis["name"]: coordinate - baseline
                     for axis, coordinate, baseline in zip(
                         domains, _coordinates(int(point["rank"]), sizes), baseline_indices,
                         strict=True,
                     )},
            params=point["parameters"],
        ) for index, point in enumerate(document["points"]))

    def normalization_bounds(self) -> dict[str, tuple[str, str]]:
        return {axis["name"]: (str(axis["values"][0]), str(axis["values"][-1]))
                for axis in self.envelope()["domains"] if len(axis["values"]) > 1}


def build_profile_plan(
    base_params: Mapping[str, object], config: AutomaticProfileConfig,
) -> ProfilePlan:
    base = _baseline(base_params)
    domains = _domains(base, config)
    identity_domains = [{key: axis[key] for key in ("name", "type", "values")} for axis in domains]
    domain_digest = digest(identity_domains)
    seed_material = {"method": METHOD, "baseline": _typed(base), "domains": identity_domains,
                     "budget": config.max_grid_points, "seed_label": config.seed_label}
    seed_hex = digest(seed_material)
    sizes = [len(axis["values"]) for axis in domains]
    total = math.prod(sizes)
    baseline_indices = [axis["values"].index(base[axis["name"]]) for axis in domains]
    baseline_rank = _rank(baseline_indices, sizes)
    reserved = {baseline_rank}
    if config.max_grid_points >= 2 and total > 1:
        antipode = [0 if abs(Fraction(str(base[axis["name"]])) - Fraction(str(axis["values"][0])))
                    >= abs(Fraction(str(axis["values"][-1])) - Fraction(str(base[axis["name"]])))
                    else len(axis["values"]) - 1 for axis in domains]
        reserved.add(_rank(antipode, sizes))
    if total <= config.max_grid_points:
        selected = set(range(total))
    else:
        ordered_reserved = tuple(sorted(reserved))
        remainder = total - len(reserved)
        count = config.max_grid_points - len(reserved)
        stream = _HashStream(bytes.fromhex(seed_hex))
        sampled: set[int] = set()
        for upper in range(remainder - count, remainder):
            draw = stream.randbelow(upper + 1)
            sampled.add(upper if draw in sampled else draw)
        selected = reserved | {_full_rank(index, ordered_reserved) for index in sampled}
    ranks = [baseline_rank, *sorted(selected - {baseline_rank})]
    points = []
    hits = [[0] * size for size in sizes]
    for rank in ranks:
        coordinates = _coordinates(rank, sizes)
        parameters = dict(base)
        for axis, coordinate, axis_hits in zip(domains, coordinates, hits, strict=True):
            parameters[axis["name"]] = axis["values"][coordinate]
            axis_hits[coordinate] += 1
        point_id = digest({"method": METHOD, "domain_digest": domain_digest,
                           "rank_as_decimal_string": str(rank),
                           "typed_parameters": _typed(parameters)})
        points.append({"rank": str(rank), "point_id": point_id, "parameters": parameters})
    document = {"version": 1, "method": METHOD, "config": asdict(config), "baseline": base,
                "domains": domains, "domain_digest": domain_digest, "seed_hex": seed_hex,
                "seed_material_digest": seed_hex, "N": str(total), "P": len(points),
                "budget": config.max_grid_points, "selection": "full" if len(points) == total
                else "sampled", "points": points,
                "planned_hits": {axis["name"]: counts
                                 for axis, counts in zip(domains, hits, strict=True)}}
    document["plan_digest"] = digest(document)
    return ProfilePlan(canonical(document))


def validate_profile_envelope(raw: object) -> ProfilePlan:
    """Reproduce only to VERIFY identity; returned points come from the frozen envelope."""
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
        raise ValueError("unsupported profile_plan version")
    if raw.get("method") != METHOD:
        raise ValueError("unsupported profile_plan method")
    try:
        config = parse_optimization_config(raw["config"])
        if not isinstance(config, AutomaticProfileConfig):
            raise ValueError("profile_plan requires an automatic profile config")
        expected = build_profile_plan(raw["baseline"], config)
        if canonical(raw) != expected.envelope_json:
            raise ValueError("profile_plan differs from frozen deterministic identity")
    except (KeyError, TypeError, OverflowError, OptimizationError) as error:
        raise ValueError("profile_plan is malformed") from error
    return ProfilePlan(canonical(raw))


def validate_profile_document(document: Mapping[str, object]) -> ProfilePlan | None:
    if "profile_plan" not in document:
        return None
    if type(document.get("schema_version")) is not int or document["schema_version"] not in (2, 3):
        raise ValueError("unsupported staged profile schema version")
    plan = validate_profile_envelope(document["profile_plan"])
    points = [canonical(dict(point.params)) for point in plan.grid()]
    if document["points"] != points:
        raise ValueError("staged points differ from profile_plan")
    if document["promotion_policy"]["normalization_bounds"] != {
        name: list(bounds) for name, bounds in plan.normalization_bounds().items()
    }:
        raise ValueError("staged promotion bounds differ from full profile domain")
    config = plan.envelope()["config"]
    policy = document["promotion_policy"]
    v2 = config.get("promotion_rule") == "zone-median-v2"
    expected_versions = (("zone-median-v2", "normalized-farthest-floor-v2") if v2 else
                         ("plateau-v1", "normalized-farthest-v1"))
    if (v2 or "plateau_version" in policy or "diversity_version" in policy) and (
        policy.get("plateau_version"), policy.get("diversity_version")
    ) != expected_versions:
        raise ValueError("staged promotion version differs from profile config")
    for source, target in (
        ("promotion_quantum", "quantum"), ("promotion_plateau_radius", "plateau_radius"),
        ("promotion_plateau_epsilon", "plateau_epsilon"),
        ("promotion_minimum_neighbours", "minimum_neighbours"),
        ("promotion_shortlist_k", "shortlist_k"), ("promotion_minimum_k", "minimum_k"),
    ):
        if target in policy and canonical(policy[target]) != canonical(config[source]):
            raise ValueError("staged promotion control differs from profile config")
    if ("minimum_trades_per_point" in document
            and document["minimum_trades_per_point"] != config["min_trades_per_point"]):
        raise ValueError("staged minimum trades differs from profile config")
    return plan


def frozen_profile_plan(
    repository, candidate_id: int, base, config: AutomaticProfileConfig,
) -> ProfilePlan:
    """Use existing authenticated-plan content; never substitute new points on resume."""
    expected = build_profile_plan(base, config)
    saved = repository.get_plan(candidate_id)
    if saved is None:
        return expected
    if hashlib.sha256(saved.plan_json.encode()).hexdigest() != saved.plan_sha256:
        raise ValueError("staged plan digest differs")
    plan = validate_profile_document(json.loads(saved.plan_json))
    if plan is None or plan.envelope_json != expected.envelope_json:
        raise ValueError("automatic profile resume identity differs")
    return plan
