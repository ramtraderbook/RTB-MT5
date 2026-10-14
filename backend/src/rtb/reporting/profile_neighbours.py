"""Pure D5 topology/descriptions, never promotion or native receipt authentication.

Inputs must already be admitted upstream. Explicit C membership is necessary, not an
independent proof of authority. T4 runtime binding/emission remains outside this module.
OAT/declared-lattice descriptions never establish joint interactions or live robustness.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from fractions import Fraction

from .profile_evidence import (
    AxisLevels,
    MetricObservation,
    PopulationInput,
    PopulationKey,
    ProfileStatistics,
    build_profile_statistics,
)

METHOD = "immediate-lattice-neighbours-v1"
PEAK_METRICS = ("net_profit", "score")


@dataclass(frozen=True, slots=True)
class NeighbourIdentity:
    """Already-admitted identity for a coordinate, not a caller authority grant."""
    key: PopulationKey
    coordinate: tuple[int, ...]
    point_id: str

    def __post_init__(self) -> None:
        if type(self.key) is not PopulationKey or type(self.coordinate) is not tuple or (
                any(type(i) is not int or i < 0 for i in self.coordinate)):
            raise ValueError("immutable population/coordinate required")
        if type(self.point_id) is not str or not self.point_id:
            raise ValueError("explicit native point ID required")


def _native(value: int | float | None) -> int | float | str | None:
    if value is None or (type(value) is float and not math.isfinite(value)):
        return None
    return str(value) if type(value) is int and abs(value) > 2**53 - 1 else value


def _number(value: Fraction) -> dict:
    try:
        converted = float(value)
    except OverflowError:
        converted = math.inf
    reason = "numerical_overflow" if not math.isfinite(converted) else (
        "numerical_underflow" if converted == 0 and value != 0 else None)
    return {"value": converted if reason is None else None, "unavailable_reason": reason}


def _adjacent(coordinate: tuple[int, ...], axes: tuple[AxisLevels, ...]):
    """Generate at most two in-domain immediate coordinates per varying axis."""
    for index, axis in enumerate(axes):
        for step in (-1, 1):
            level = coordinate[index] + step
            if 0 <= level < len(axis.values):
                yield coordinate[:index] + (level,) + coordinate[index + 1:]


def _identities(population: PopulationInput, supplied: tuple[NeighbourIdentity, ...]) -> dict:
    if type(supplied) is not tuple:
        raise ValueError("immutable supplied identity lookup required")
    coordinates = dict(population.coordinates) if population.coordinates is not None else {}
    lookup = {coordinate: pid for pid, coordinate in coordinates.items()}
    seen_coordinates, seen_ids = set(), set()
    for item in supplied:
        if type(item) is not NeighbourIdentity or item.key != population.key:
            raise ValueError("foreign neighbour identity population")
        if population.axes is None or population.coordinates is None or (
                len(item.coordinate) != len(population.axes)) or any(
                    i >= len(a.values)
                    for i, a in zip(item.coordinate, population.axes, strict=True)):
            raise ValueError("identity outside explicit lattice")
        if item.coordinate in seen_coordinates or item.point_id in seen_ids:
            raise ValueError("duplicate neighbour identity")
        if (item.coordinate in lookup and lookup[item.coordinate] != item.point_id) or (
                item.point_id in coordinates and coordinates[item.point_id] != item.coordinate):
            raise ValueError("substituted planned identity")
        seen_coordinates.add(item.coordinate)
        seen_ids.add(item.point_id)
        lookup[item.coordinate] = item.point_id
    return lookup


def _axes(population: PopulationInput) -> list[dict] | None:
    if population.axes is None:
        return None
    return [{"name": axis.name, "values": [_native(v) for v in axis.values], "unit": None,
             "native_spacing": [_number(Fraction(b) - Fraction(a))
                                for a, b in zip(axis.values, axis.values[1:], strict=False)]}
            for axis in population.axes]


def _usable(pid: str, disposition: dict, completed: set[str] | None) -> bool | None:
    if completed is None:
        return None
    return pid in completed and disposition["state"] == "valid"


def _describe(population, metric, center_id, coordinates, lookup, dispositions, records,
              completed, planned_by_coordinate):
    coordinate = coordinates.get(center_id)
    topology = population.axes is not None and population.coordinates is not None
    center_disposition = dispositions[center_id]
    center_obs = records.get((center_id, metric))
    center_valid = _usable(center_id, center_disposition, completed)
    neighbors, valid_rows = [], []
    expected = tuple(_adjacent(coordinate, population.axes)) if topology else ()
    for adjacent in expected:
        pid = planned_by_coordinate.get(adjacent)
        disposition = dispositions[pid] if pid is not None else {
            "state": "missing", "reason": "not_planned"}
        obs = records.get((pid, metric))
        usable = _usable(pid, disposition, completed) if pid is not None else False
        if usable:
            valid_rows.append(obs)
        neighbors.append({"coordinate": list(map(str, adjacent)),
                          "point_id": lookup.get(adjacent), "planned": pid is not None,
                          "state": disposition["state"], "reason": disposition["reason"],
                          "completion": "unavailable" if completed is None else
                              "completed" if pid in completed else "not_completed",
                          "valid_completed": usable,
                          "identity_status": "unavailable" if lookup.get(adjacent) is None
                              else "supplied_upstream_not_verified_here",
                          "support_reason": None if usable is True else
                              "completion_unavailable" if usable is None else
                              disposition["state"] + ":" + (disposition["reason"] or "unknown"),
                          "retained_value": None if obs is None else _native(obs.value)})
    summary = None
    if topology and completed is not None:
        # Derived observations only: never manufacture subset N/P/A/C or attempt authority.
        summary = build_profile_statistics(PopulationInput(population.key), tuple(valid_rows),
            metrics=(metric,)).document()["metrics"][metric]["summary"]
    reasons = []
    if not topology:
        reasons.append("topology_unavailable")
    if completed is None:
        reasons.append("completion_unavailable")
    if center_valid is not True:
        reasons.append("center_unavailable")
    if topology and len(expected) < 2:
        reasons.append("fewer_than_two_expected_neighbours")
    if topology and completed is not None and len(valid_rows) != len(expected):
        reasons.append("incomplete_neighbour_support")
    status = "insufficient_neighbour_evidence"
    gaps = {name: {"value": None, "unavailable_reason": "center_or_neighbours_unavailable"}
            for name in ("center_minus_neighbour_max", "center_minus_neighbour_median")}
    if center_valid is True and valid_rows:
        values = sorted(obs.value for obs in valid_rows)
        center = Fraction(center_obs.value)
        # Exact type7 p=.5 midpoint before conversion; do not subtract a rounded display median.
        middle = (Fraction(values[(len(values) - 1) // 2]) + Fraction(values[len(values) // 2])) / 2
        gaps["center_minus_neighbour_max"] = _number(center - Fraction(values[-1]))
        gaps["center_minus_neighbour_median"] = _number(center - middle)
        if not reasons:
            status = "not_local_peak" if values[-1] > center_obs.value else (
                "tied_top" if values[-1] == center_obs.value else "isolated_local_peak")
    return {"status": status, "insufficient_reasons": reasons,
            "center": {"point_id": center_id,
                       "coordinate": None if coordinate is None else list(map(str, coordinate)),
                       "state": center_disposition["state"], "reason": center_disposition["reason"],
                       "valid_completed": center_valid,
                       "retained_value": None if center_obs is None else _native(center_obs.value)},
            "support": {"expected": str(len(expected)) if topology else None,
                        "planned": str(sum(n["planned"] for n in neighbors)) if topology else None,
                        "valid_completed": str(len(valid_rows))
                            if topology and completed is not None else None},
            "neighbours": neighbors,
            "missing_neighbours": [n for n in neighbors if n["valid_completed"] is not True],
            "summary_basis": "valid_completed_neighbours_only", "summary": summary, "gaps": gaps}


def build_profile_neighbours(
    population: PopulationInput, observations: tuple[MetricObservation, ...], *,
    metrics: tuple[str, ...] = PEAK_METRICS,
    identities: tuple[NeighbourIdentity, ...] = (), units: tuple[tuple[str, str], ...] = (),
) -> ProfileStatistics:
    """Return immutable D5 descriptions; native admission remains an upstream precondition.

    Only supplied IDs can identify unplanned coordinates. No digest/receipt is constructed.
    Unknown completion is never inferred from finite rows. Full sampled execution can remain
    sparse; statuses do not decide optimization/promotion, approval or joint OAT robustness.
    """
    if type(metrics) is not tuple or len(set(metrics)) != len(metrics) or any(
            m not in PEAK_METRICS for m in metrics):
        raise ValueError("distinct net_profit/score metrics required")
    # Validate every supplied native scalar, including sibling fields not described by D5.
    accounting = build_profile_statistics(population, observations, units=units).document()
    lookup = _identities(population, identities)
    coordinates = dict(population.coordinates) if population.coordinates is not None else {}
    ids = population.planned_ids
    if ids is None:
        ids = tuple(sorted({obs.point_id for obs in observations}))
    ids = sorted(ids, key=lambda pid: (coordinates.get(pid, ()), pid))
    records = {(obs.point_id, obs.metric): obs for obs in observations}
    completed = set(population.completed_ids) if population.completed_ids is not None else None
    planned_by_coordinate = {coordinate: pid for pid, coordinate in coordinates.items()}
    output = {name: accounting[name] for name in (
        "population", "currency", "drawdown_basis", "N", "P", "A", "C", "selection", "execution")}
    output.update(method=METHOD, summary_method=accounting["method"],
                  binding="upstream_required_not_verified_here",
                  interpretation="declared_lattice_only_not_joint_interaction_proof",
                  axes=_axes(population), metrics={})
    for metric in metrics:
        dispositions = {row["point_id"]: row
                        for row in accounting["metrics"][metric]["dispositions"]}
        output["metrics"][metric] = {"unit": accounting["metrics"][metric]["unit"],
            "centers": [_describe(population, metric, pid, coordinates, lookup, dispositions,
                                  records, completed, planned_by_coordinate) for pid in ids]}
    return ProfileStatistics(json.dumps(output, sort_keys=True, separators=(",", ":"),
                                        allow_nan=False))
