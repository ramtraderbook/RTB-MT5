"""Pure D4 statistics over explicit upstream-admitted inputs; not an authority verifier.

The caller must bind native identity/attempt/outcome evidence BEFORE calling this module.
Structural membership and exact population-key checks do not authenticate receipts, even
when every label/count is present. No authenticated boolean, digest-derived permission,
producer, metric extraction, dispatch, gate, or report emission exists here (T4 pending).
Reporting's package facade remains tester-side; this module itself uses only stdlib.
"""
from __future__ import annotations

import bisect
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

METHOD = "empirical-type7-population-v1"
METRICS = (
    "net_profit", "max_drawdown", "trade_count", "score", "return_to_max_drawdown",
    "profit_factor", "expected_payoff", "gross_profit", "gross_loss", "win_rate_percent",
    "max_drawdown_percent", "max_stagnation_days",
)
MISSING = {"not_attempted", "incomplete_or_failed", "not_retained", "not_applicable", "unknown"}
STATISTICS = ("minimum", "maximum", "median", "mean", "q1", "q3", "range", "iqr",
              "mad", "population_variance", "population_sd")


def _text(value: object) -> None:
    if value is not None and (type(value) is not str or not value.strip()):
        raise ValueError("labels must be nonempty strings or unavailable")


def _count(value: object) -> None:
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError("counts must be nonnegative integers or unavailable")


def _ids(values: tuple[str, ...] | None) -> set[str] | None:
    if values is None:
        return None
    if type(values) is not tuple or any(type(p) is not str or not p for p in values):
        raise ValueError("point IDs must be an explicit immutable tuple")
    if len(set(values)) != len(values):
        raise ValueError("duplicate point IDs; retries must be collated upstream")
    return set(values)


def _finite(value: int | float) -> bool:
    return type(value) is int or math.isfinite(value)


def _json_number(value: int | float) -> int | float | str:
    return str(value) if type(value) is int and abs(value) > 2**53 - 1 else value


@dataclass(frozen=True, slots=True)
class PopulationKey:
    stage: str | None = None
    model: str | None = None
    window: tuple[str, str] | None = None

    def __post_init__(self) -> None:
        _text(self.stage)
        _text(self.model)
        if self.window is not None:
            if type(self.window) is not tuple or len(self.window) != 2:
                raise ValueError("window must be an explicit immutable endpoint pair")
            for endpoint in self.window:
                _text(endpoint)
                if endpoint is None:
                    raise ValueError("partial windows cannot bind observations")


@dataclass(frozen=True, slots=True)
class AxisLevels:
    name: str
    values: tuple[int | float, ...]

    def __post_init__(self) -> None:
        _text(self.name)
        if self.name is None or type(self.values) is not tuple or not self.values:
            raise ValueError("axis requires immutable effective levels")
        if any(type(v) not in (int, float) or not _finite(v) for v in self.values):
            raise ValueError("axis levels must be finite native numbers")
        if tuple(sorted(set(self.values))) != self.values:
            raise ValueError("effective levels must be sorted and distinct")


@dataclass(frozen=True, slots=True)
class PopulationInput:
    key: PopulationKey
    planned_ids: tuple[str, ...] | None = None
    attempted_ids: tuple[str, ...] | None = None
    completed_ids: tuple[str, ...] | None = None
    population_size: int | None = None
    axes: tuple[AxisLevels, ...] | None = None
    coordinates: tuple[tuple[str, tuple[int, ...]], ...] | None = None
    raw_launches: int | None = None
    retries: int | None = None
    reuse: int | None = None
    failures: int | None = None
    currency: str | None = None
    drawdown_basis: str | None = None

    def __post_init__(self) -> None:
        if type(self.key) is not PopulationKey:
            raise ValueError("explicit population key required")
        planned, attempted, completed = map(_ids, (
            self.planned_ids, self.attempted_ids, self.completed_ids,
        ))
        for value in (self.population_size, self.raw_launches, self.retries,
                      self.reuse, self.failures):
            _count(value)
        for label in (self.currency, self.drawdown_basis):
            _text(label)
        if (attempted is not None or completed is not None) and (
                self.key.stage is None or self.key.model is None or self.key.window is None):
            raise ValueError("attempt/completion counts require explicit population binding")
        known = [value for value in (len(completed) if completed is not None else None,
                 len(attempted) if attempted is not None else None,
                 len(planned) if planned is not None else None, self.population_size)
                 if value is not None]
        if known != sorted(known):
            raise ValueError("count order must satisfy C <= A <= P <= N when available")
        for subset, superset in ((attempted, planned), (completed, planned),
                                 (completed, attempted)):
            if subset is not None and superset is not None and not subset <= superset:
                raise ValueError("foreign attempt/completion identity")
        if self.axes is not None:
            if type(self.axes) is not tuple or any(type(a) is not AxisLevels for a in self.axes):
                raise ValueError("immutable explicit axis metadata required")
            if len({a.name for a in self.axes}) != len(self.axes):
                raise ValueError("duplicate axis names")
            if self.population_size is not None and self.population_size != math.prod(
                    len(a.values) for a in self.axes):
                raise ValueError("population size disagrees with explicit effective lattice")
        if self.coordinates is not None:
            if type(self.coordinates) is not tuple or planned is None or self.axes is None:
                raise ValueError("coordinates require explicit planned identities and axes")
            entries = {}
            for item in self.coordinates:
                if type(item) is not tuple or len(item) != 2:
                    raise ValueError("malformed coordinate entry")
                point_id, coordinate = item
                if point_id in entries or point_id not in planned:
                    raise ValueError("duplicate or foreign coordinate identity")
                if type(coordinate) is not tuple or len(coordinate) != len(self.axes):
                    raise ValueError("coordinate must retain every declared axis")
                if any(type(i) is not int or not 0 <= i < len(a.values)
                       for i, a in zip(coordinate, self.axes, strict=True)):
                    raise ValueError("coordinate outside effective lattice")
                entries[point_id] = coordinate
            if set(entries) != planned:
                raise ValueError("incomplete planned coordinates")
            if len(set(entries.values())) != len(entries):
                raise ValueError("duplicate lattice point; baseline cannot be weighted twice")


@dataclass(frozen=True, slots=True)
class MetricObservation:
    point_id: str
    metric: str
    key: PopulationKey
    value: int | float | None = None
    exclusion_reason: str | None = None
    missing_reason: str | None = None

    def __post_init__(self) -> None:
        if type(self.point_id) is not str or not self.point_id or self.metric not in METRICS:
            raise ValueError("native metric and explicit point ID required")
        if type(self.key) is not PopulationKey or (
                self.value is not None and type(self.value) not in (int, float)):
            raise ValueError("malformed observation")
        _text(self.exclusion_reason)
        if self.missing_reason is not None and self.missing_reason not in MISSING:
            raise ValueError("unsupported missing reason")


@dataclass(frozen=True, slots=True)
class ProfileStatistics:
    json_document: str

    def document(self) -> dict:
        """Return a detached finite-JSON projection, not an authentication receipt."""
        return json.loads(self.json_document)


def _quantile(values: list[Fraction], p: Fraction) -> Fraction:
    h = (len(values) - 1) * p
    j = h.numerator // h.denominator
    return values[j] + (h - j) * (values[min(j + 1, len(values) - 1)] - values[j])


def _summary(pairs: list[tuple[int | float, str]]) -> dict:
    pairs.sort(key=lambda pair: (pair[0], pair[1]))
    values = [Fraction(value) for value, _ in pairs]
    n = len(values)
    result = {name: None for name in STATISTICS}
    reasons = {name: "no_observations" if not n else "singleton" for name in STATISTICS}
    if n:
        median = _quantile(values, Fraction(1, 2))
        mean = sum(values, Fraction()) / n
        exact = {"minimum": values[0], "maximum": values[-1], "median": median, "mean": mean}
        if n > 1:
            q1, q3 = (_quantile(values, p) for p in (Fraction(1, 4), Fraction(3, 4)))
            variance = sum(((x - mean)**2 for x in values), Fraction()) / n
            with localcontext() as context:
                context.prec = 50
                sd = (Decimal(variance.numerator) / Decimal(variance.denominator)).sqrt()
            exact.update(q1=q1, q3=q3, range=values[-1] - values[0], iqr=q3 - q1,
                         mad=_quantile(sorted(abs(x - median) for x in values), Fraction(1, 2)),
                         population_variance=variance, population_sd=sd)
        for name, value in exact.items():
            try:
                converted = float(value)
            except OverflowError:
                converted = math.inf
            reason = "numerical_overflow" if not math.isfinite(converted) else (
                "numerical_underflow" if converted == 0 and value != 0 else None)
            result[name] = converted if reason is None else None
            reasons[name] = reason
    native_values = [value for value, _ in pairs]
    return {"n": str(n), "state": "unavailable" if not n else "singleton" if n == 1 else "observed",
            "statistics": result, "unavailable_reasons": reasons,
            "observations": [{"point_id": pid, "value": _json_number(value)}
                             for value, pid in pairs],
            "cdf": [{"value": _json_number(value),
                     "numerator": str(bisect.bisect_right(native_values, value)),
                     "denominator": str(n)}
                    for value, _ in pairs]}


def _disposition(obs: MetricObservation | None, pid: str, population: PopulationInput) -> str:
    if obs is not None and obs.exclusion_reason is not None:
        return "excluded:" + obs.exclusion_reason
    if obs is not None and obs.missing_reason is not None:
        return "missing:" + obs.missing_reason
    if population.completed_ids is not None and pid not in population.completed_ids:
        return "missing:not_attempted" if (population.attempted_ids is not None
                and pid not in population.attempted_ids) else "missing:incomplete_or_failed"
    if obs is None:
        return "missing:not_retained" if population.completed_ids is not None else "missing:unknown"
    if obs.value is None:
        return "missing:unknown"
    if not _finite(obs.value):
        return "nonfinite:" + ("nan" if math.isnan(obs.value) else
                               "positive_infinity" if obs.value > 0 else "negative_infinity")
    return "valid"


def _axis_hits(population: PopulationInput) -> list[dict] | None:
    if population.axes is None:
        return None
    coordinates = dict(population.coordinates) if population.coordinates is not None else None
    result = []
    for index, axis in enumerate(population.axes):
        planned = completed = None
        if coordinates is not None:
            planned = [sum(c[index] == level for c in coordinates.values())
                       for level in range(len(axis.values))]
            if population.completed_ids is not None:
                completed = [sum(coordinates[pid][index] == level
                                 for pid in population.completed_ids)
                             for level in range(len(axis.values))]
        result.append({"name": axis.name, "values": [_json_number(v) for v in axis.values],
                       "planned_hits": None if planned is None else list(map(str, planned)),
                       "completed_hits": None if completed is None else list(map(str, completed)),
                       "unvisited_levels": None if completed is None else
                           [str(i) for i, hits in enumerate(completed) if not hits],
                       "hit_min": None if completed is None else str(min(completed)),
                       "hit_max": None if completed is None else str(max(completed))})
    return result


def build_profile_statistics(
    population: PopulationInput, observations: tuple[MetricObservation, ...], *,
    metrics: tuple[str, ...] = METRICS, units: tuple[tuple[str, str], ...] = (),
) -> ProfileStatistics:
    """Describe one explicitly bound population; upstream admission remains mandatory.

    No signature/receipt validation is implemented. Unknown counts/labels stay unavailable;
    records never imply A/C/P, nor a guessed model/window/currency/drawdown basis.
    """
    if type(population) is not PopulationInput or type(observations) is not tuple:
        raise ValueError("immutable explicit population/observations required")
    if type(metrics) is not tuple or len(set(metrics)) != len(metrics) or (
            any(m not in METRICS for m in metrics)):
        raise ValueError("distinct native metric names required")
    if type(units) is not tuple or any(type(u) is not tuple or len(u) != 2 for u in units):
        raise ValueError("immutable metric units required")
    unit_map = dict(units)
    if len(unit_map) != len(units) or any(m not in metrics for m in unit_map):
        raise ValueError("duplicate or foreign metric unit")
    for value in unit_map.values():
        _text(value)
    records = {}
    for obs in observations:
        if (type(obs) is not MetricObservation or obs.key != population.key
                or obs.metric not in metrics):
            raise ValueError("foreign population or metric")
        key = (obs.point_id, obs.metric)
        if key in records:
            raise ValueError("duplicate observation; retries cannot weight statistics")
        if population.planned_ids is not None and obs.point_id not in population.planned_ids:
            raise ValueError("foreign planned identity")
        records[key] = obs
    ids = population.planned_ids
    if ids is None:
        ids = tuple(sorted({obs.point_id for obs in observations}))
    n, p, a, c = (population.population_size,
                  len(population.planned_ids) if population.planned_ids is not None else None,
                  len(population.attempted_ids) if population.attempted_ids is not None else None,
                  len(population.completed_ids) if population.completed_ids is not None else None)
    output = {"method": METHOD, "binding": "upstream_required_not_verified_here",
              "population": asdict(population.key), "currency": population.currency,
              "drawdown_basis": population.drawdown_basis,
              "N": None if n is None else str(n), "P": None if p is None else str(p),
              "A": None if a is None else str(a), "C": None if c is None else str(c),
              "selection": "unknown" if n is None or p is None else "full" if n == p else "sampled",
              "execution": "unknown" if p is None or c is None else
                  "not_started" if not c else "complete" if c == p else "partial",
              "coverage": {"planned": None if p is None or not n else
                           {"numerator": str(p), "denominator": str(n)},
                           "completed": None if c is None or not p else
                           {"numerator": str(c), "denominator": str(p)}},
              "raw_counts": {name: None if (value := getattr(population, name)) is None
                             else str(value)
                             for name in ("raw_launches", "retries", "reuse", "failures")},
              "axis_hits": _axis_hits(population), "metrics": {}}
    for metric in metrics:
        reasons = Counter()
        pairs = []
        dispositions = []
        for pid in ids:
            obs = records.get((pid, metric))
            reason = _disposition(obs, pid, population)
            reasons[reason] += 1
            state, _, detail = reason.partition(":")
            dispositions.append({"point_id": pid, "state": state, "reason": detail or None})
            if reason == "valid":
                pairs.append((obs.value, pid))
        counts = {state: sum(count for reason, count in reasons.items()
                            if reason.split(":", 1)[0] == state)
                  for state in ("valid", "missing", "nonfinite", "excluded")}
        output["metrics"][metric] = {"unit": unit_map.get(metric),
            "denominator_basis": "planned" if p is not None else "measured_rows_only",
            "denominator": str(len(ids)), "counts": {k: str(v) for k, v in counts.items()},
            "reasons": {k: str(v) for k, v in sorted(reasons.items())},
            "dispositions": dispositions, "summary": _summary(pairs)}
    return ProfileStatistics(json.dumps(output, sort_keys=True, separators=(",", ":"),
                                        allow_nan=False))
