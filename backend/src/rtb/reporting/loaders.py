"""Reading an engine result back from the JSON it already serialises to.

`rtb.optimization.models.OptimizationResult.to_json()` is a settled,
deterministic contract -- fixed key order, sanitised non-finite floats,
byte-identical across two equal constructions. What has never existed is
the other direction, because nothing in the production path needed it:
the orchestrator holds the live object and hands it straight to
`rtb.reporting.builders.grid_from_optimization()`.

The LOOSE path needs it. An optimization run outside the orchestrator --
which is how the reference grid on this machine was actually produced --
leaves a result and no report, and `python -m rtb.reporting grid` exists
to close that. This module is the reader, and it lives here rather than
in `rtb.optimization` for the same reason the grid ADAPTERS do: this is a
presentation concern, and the engine package's job is measurement.

## Fail closed, and say which key

Every refusal names the offending key and its position. A grid report
whose points silently defaulted to zero would be a page full of
confident, wrong numbers -- strictly worse than no page, because the
operator has no way to tell the two apart by looking.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path

from rtb.optimization.models import (
    OptimizationGridPoint,
    OptimizationPointResult,
    OptimizationResult,
)

__all__ = ["OptimizationPayloadError", "load_optimization_result"]


class OptimizationPayloadError(ValueError):
    """The payload is not a readable `OptimizationResult.to_dict()`."""


def load_optimization_result(payload: object) -> OptimizationResult:
    """Rebuild an `OptimizationResult` from its own `to_dict()` shape.

    Accepts the mapping, a JSON string, or a `Path` to a file holding
    one, because the three are what a caller actually has: a test builds
    the mapping, a CLI is handed a path, and a pasted payload arrives as
    text.

    `best_index` is taken from the payload rather than recomputed. The
    result being read was produced by `build_optimization_result()`,
    which owns the selection rule including its deterministic tie-break;
    re-deriving it here would put a second implementation of that rule in
    a presentation module, and the two would eventually disagree about
    which point a report says was chosen.
    """
    mapping = _as_mapping(payload)

    grid_points = tuple(
        OptimizationGridPoint(
            index=_int(point, "index", f"grid_points[{position}]"),
            offsets=_mapping(point, "offsets", f"grid_points[{position}]"),
            params=_mapping(point, "params", f"grid_points[{position}]"),
        )
        for position, point in enumerate(_sequence(mapping, "grid_points"))
    )
    point_results = tuple(
        OptimizationPointResult(
            index=_int(result, "index", f"point_results[{position}]"),
            offsets=_mapping(result, "offsets", f"point_results[{position}]"),
            net_profit=_float(result, "net_profit", f"point_results[{position}]"),
            max_drawdown=_float(result, "max_drawdown", f"point_results[{position}]"),
            total_trades=_int(result, "total_trades", f"point_results[{position}]"),
        )
        for position, result in enumerate(_sequence(mapping, "point_results"))
    )
    if len(grid_points) != len(point_results):
        raise OptimizationPayloadError(
            f"grid_points has {len(grid_points)} entries and point_results has "
            f"{len(point_results)} -- the two correspond one-to-one, and a "
            "mismatch means the payload was assembled by hand or truncated"
        )

    return OptimizationResult(
        n_points=_int(mapping, "n_points", "payload"),
        base_params=_mapping(mapping, "base_params", "payload"),
        grid_points=grid_points,
        point_results=point_results,
        # A `null` SCORE IS DATA, not a missing field: it is how the
        # objective reports a point it excluded, and the surface renders
        # exactly that as "discarded". Coercing it to a number here would
        # move a point nobody evaluated onto the colour scale.
        scores=tuple(_optional_float(value, f"scores[{index}]")
                     for index, value in enumerate(_sequence(mapping, "scores"))),
        best_index=_int(mapping, "best_index", "payload"),
        best_params=_mapping(mapping, "best_params", "payload"),
        best_score=_float(mapping, "best_score", "payload"),
        objective_name=_text(mapping, "objective_name", "payload"),
    )


def _as_mapping(payload: object) -> Mapping[str, object]:
    if isinstance(payload, Path):
        try:
            payload = payload.read_text(encoding="utf-8")
        except (OSError, ValueError) as error:
            raise OptimizationPayloadError(
                f"could not read the optimization payload at {payload}: {error}"
            ) from error
    if isinstance(payload, str | bytes):
        try:
            payload = json.loads(payload)
        except ValueError as error:
            raise OptimizationPayloadError(
                f"the optimization payload is not valid JSON: {error}"
            ) from error
    if not isinstance(payload, Mapping):
        raise OptimizationPayloadError(
            f"the optimization payload must be a JSON object, got {type(payload).__name__}"
        )
    return payload


def _sequence(mapping: Mapping[str, object], key: str) -> Sequence[object]:
    value = mapping.get(key)
    if not isinstance(value, Sequence) or isinstance(value, str | bytes):
        raise OptimizationPayloadError(
            f"payload[{key!r}] must be a JSON array, got {type(value).__name__}"
        )
    return value


def _mapping(source: object, key: str, where: str) -> dict[str, object]:
    if not isinstance(source, Mapping):
        raise OptimizationPayloadError(f"{where} must be a JSON object")
    value = source.get(key)
    if not isinstance(value, Mapping):
        raise OptimizationPayloadError(
            f"{where}[{key!r}] must be a JSON object, got {type(value).__name__}"
        )
    return dict(value)


def _int(source: object, key: str, where: str) -> int:
    if not isinstance(source, Mapping):
        raise OptimizationPayloadError(f"{where} must be a JSON object")
    value = source.get(key)
    # `bool` is an `int` subclass in Python, and `True` reaching a grid as
    # a trade count of 1 is exactly the quiet wrong number this project
    # treats as worse than a visible failure.
    if isinstance(value, bool) or not isinstance(value, int):
        raise OptimizationPayloadError(
            f"{where}[{key!r}] must be an integer, got {value!r}"
        )
    return value


def _float(source: object, key: str, where: str) -> float:
    if not isinstance(source, Mapping):
        raise OptimizationPayloadError(f"{where} must be a JSON object")
    value = source.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise OptimizationPayloadError(
            f"{where}[{key!r}] must be a number, got {value!r}"
        )
    number = float(value)
    if not math.isfinite(number):
        raise OptimizationPayloadError(
            f"{where}[{key!r}] must be finite, got {value!r} -- `to_json()` sanitises "
            "non-finite floats to null, so this payload was not produced by it"
        )
    return number


def _optional_float(value: object, where: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise OptimizationPayloadError(f"{where} must be a number or null, got {value!r}")
    number = float(value)
    return number if math.isfinite(number) else None


def _text(mapping: Mapping[str, object], key: str, where: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str):
        raise OptimizationPayloadError(
            f"{where}[{key!r}] must be a string, got {type(value).__name__}"
        )
    return value
