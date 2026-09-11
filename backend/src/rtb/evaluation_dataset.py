"""Storage-safe evaluation dataset manifest authority."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime


class EvaluationDatasetError(ValueError):
    pass


@dataclass(frozen=True, slots=True, order=True)
class DatasetWindow:
    start_utc: str
    end_utc: str
    count: int
    tick_sha256: str


@dataclass(frozen=True, slots=True)
class EvaluationDatasetManifest:
    manifest_version: int
    terminal_id: str
    terminal_build: int
    model: int
    symbol: str
    symbol_contract_sha256: str
    period: str
    windows: tuple[DatasetWindow, ...]
    real_tick_coverage: object | None = None


_HEX = frozenset("0123456789abcdef")
_REQUIRED = frozenset(
    {
        "manifest_version",
        "terminal_id",
        "terminal_build",
        "model",
        "symbol",
        "symbol_contract_sha256",
        "period",
        "windows",
    }
)


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _utc(value: object) -> tuple[str, datetime]:
    if not isinstance(value, str):
        raise EvaluationDatasetError("evaluation window bounds must be canonical UTC")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvaluationDatasetError("evaluation window bounds must be canonical UTC") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        raise EvaluationDatasetError("evaluation window bounds must be canonical UTC")
    canonical = parsed.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    if canonical != value:
        raise EvaluationDatasetError("evaluation window bounds must be canonical UTC")
    return value, parsed


def _digest(name: str, value: object) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(char not in _HEX for char in value):
        raise EvaluationDatasetError(f"{name} must be a lowercase SHA-256 digest")
    return value


def _validate_coverage(value: object, windows: tuple[DatasetWindow, ...]) -> object:
    if not isinstance(value, dict) or set(value) != {"coverage_version", "windows"}:
        raise EvaluationDatasetError("real-tick coverage is malformed")
    if value["coverage_version"] != 1 or not isinstance(value["windows"], list):
        raise EvaluationDatasetError("real-tick coverage is malformed")
    if len(value["windows"]) != len(windows):
        raise EvaluationDatasetError("real-tick coverage windows do not match dataset windows")
    for raw, dataset in zip(value["windows"], windows, strict=True):
        _validate_coverage_window(raw, dataset)
    return value


def _validate_coverage_window(raw: object, dataset: DatasetWindow) -> None:
    keys = {
        "start_utc", "end_utc", "tradable_minutes", "covered_minutes", "missing_ranges", "chunks"
    }
    if not isinstance(raw, dict) or set(raw) != keys:
        raise EvaluationDatasetError("real-tick coverage window is malformed")
    start, start_dt = _utc(raw["start_utc"])
    end, end_dt = _utc(raw["end_utc"])
    counts_valid = all(
        type(raw[key]) is int and raw[key] >= 0
        for key in ("tradable_minutes", "covered_minutes")
    )
    if (
        (start, end) != (dataset.start_utc, dataset.end_utc)
        or not counts_valid
        or raw["covered_minutes"] > raw["tradable_minutes"]
    ):
        raise EvaluationDatasetError("real-tick coverage binding is incomplete")
    if not isinstance(raw["missing_ranges"], list) or not isinstance(raw["chunks"], list):
        raise EvaluationDatasetError("real-tick coverage is malformed")
    if not raw["chunks"]:
        raise EvaluationDatasetError("real-tick coverage is malformed")
    cursor = start_dt
    covered = tradable = 0
    for chunk in raw["chunks"]:
        chunk_end, count, covered_count, tradable_count = _validate_chunk(chunk, cursor)
        cursor = chunk_end
        covered += covered_count
        tradable += tradable_count
    if cursor != end_dt or (covered, tradable) != (
        raw["covered_minutes"],
        raw["tradable_minutes"],
    ):
        raise EvaluationDatasetError("real-tick coverage counts are inconsistent")
    missing_minutes = _validate_missing_ranges(raw["missing_ranges"], start_dt, end_dt)
    if missing_minutes != raw["tradable_minutes"] - raw["covered_minutes"]:
        raise EvaluationDatasetError("real-tick coverage counts are inconsistent")


def _validate_chunk(chunk: object, cursor: datetime) -> tuple[datetime, int, int, int]:
    keys = {
        "start_utc", "end_utc", "tradable_minutes", "covered_minutes", "tick_count", "tick_sha256"
    }
    if not isinstance(chunk, dict) or set(chunk) != keys:
        raise EvaluationDatasetError("real-tick coverage chunks are malformed")
    _, start = _utc(chunk["start_utc"])
    _, end = _utc(chunk["end_utc"])
    counts_valid = all(
        type(chunk[key]) is int and chunk[key] >= 0
        for key in ("tradable_minutes", "covered_minutes", "tick_count")
    )
    if start != cursor or end <= start or not counts_valid:
        raise EvaluationDatasetError("real-tick coverage chunks are malformed")
    if chunk["covered_minutes"] > chunk["tradable_minutes"]:
        raise EvaluationDatasetError("real-tick coverage chunks are malformed")
    _digest("tick_sha256", chunk["tick_sha256"])
    return end, chunk["tick_count"], chunk["covered_minutes"], chunk["tradable_minutes"]


def _validate_missing_ranges(value: object, start: datetime, end: datetime) -> int:
    if not isinstance(value, list):
        raise EvaluationDatasetError("real-tick coverage missing ranges are malformed")
    prior: datetime | None = None
    total = 0
    for missing in value:
        if not isinstance(missing, dict) or set(missing) != {"start_utc", "end_utc"}:
            raise EvaluationDatasetError("real-tick coverage missing ranges are malformed")
        _, missing_start = _utc(missing["start_utc"])
        _, missing_end = _utc(missing["end_utc"])
        if (
            missing_start < start
            or missing_end > end
            or missing_end <= missing_start
            or (prior is not None and missing_start <= prior)
            or missing_start.second
            or missing_end.second
        ):
            raise EvaluationDatasetError("real-tick coverage missing ranges are malformed")
        total += int((missing_end - missing_start).total_seconds() // 60)
        prior = missing_end
    return total


def parse_evaluation_dataset_manifest(
    value: object, *, decisive: bool = False
) -> EvaluationDatasetManifest:
    try:
        payload = json.loads(value, object_pairs_hook=_object, parse_constant=lambda _value: None)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise EvaluationDatasetError("evaluation dataset manifest is malformed") from exc
    if not isinstance(payload, dict) or payload.get("manifest_version") not in {2, 3}:
        message = "decisive evaluation requires evaluation dataset manifest v2 or v3"
        raise EvaluationDatasetError(
            message if decisive else "evaluation dataset manifest is malformed"
        )
    required = _REQUIRED | ({"real_tick_coverage"} if payload["manifest_version"] == 3 else set())
    if set(payload) != required:
        raise EvaluationDatasetError("evaluation dataset manifest has incomplete bindings")
    valid = (
        isinstance(payload["terminal_id"], str)
        and bool(payload["terminal_id"])
        and type(payload["terminal_build"]) is int
        and payload["terminal_build"] > 0
        and payload["model"] == 4
        and isinstance(payload["symbol"], str)
        and bool(payload["symbol"])
        and payload["symbol"] == payload["symbol"].casefold()
        and isinstance(payload["period"], str)
        and bool(payload["period"])
        and isinstance(payload["windows"], list)
        and bool(payload["windows"])
    )
    if not valid:
        raise EvaluationDatasetError("evaluation dataset manifest has incomplete bindings")
    windows: list[DatasetWindow] = []
    for item in payload["windows"]:
        if not isinstance(item, dict) or set(item) != {
            "start_utc", "end_utc", "count", "tick_sha256"
        }:
            raise EvaluationDatasetError("evaluation dataset manifest window is malformed")
        start, start_dt = _utc(item["start_utc"])
        end, end_dt = _utc(item["end_utc"])
        if start_dt >= end_dt or type(item["count"]) is not int or item["count"] <= 0:
            raise EvaluationDatasetError("evaluation dataset manifest window is incomplete")
        windows.append(
            DatasetWindow(
                start, end, item["count"], _digest("tick_sha256", item["tick_sha256"])
            )
        )
    ordered = tuple(sorted(windows))
    if len({(item.start_utc, item.end_utc) for item in ordered}) != len(ordered):
        raise EvaluationDatasetError("evaluation dataset manifest contains duplicate windows")
    coverage = None
    if payload["manifest_version"] == 3:
        coverage = _validate_coverage(payload["real_tick_coverage"], ordered)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if canonical != value:
        raise EvaluationDatasetError("evaluation dataset manifest is not canonical")
    return EvaluationDatasetManifest(
        2 if coverage is None else 3,
        payload["terminal_id"],
        payload["terminal_build"],
        4,
        payload["symbol"],
        _digest("symbol_contract_sha256", payload["symbol_contract_sha256"]),
        payload["period"],
        ordered,
        coverage,
    )
