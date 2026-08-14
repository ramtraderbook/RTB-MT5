"""True train-select-freeze-forward walk-forward optimization."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from rtb.storage.db import transaction
from rtb.walkforward.errors import FoldExecutionError, FoldWindowError
from rtb.walkforward.folds import parse_utc_date


class WalkForwardMode(StrEnum):
    ROLLING = "ROLLING"
    ANCHORED = "ANCHORED"


@dataclass(frozen=True, slots=True)
class ProfessionalWalkForwardConfig:
    mode: WalkForwardMode
    n_windows: int
    train_days: int
    validation_days: int
    step_days: int

    def __post_init__(self) -> None:
        if not isinstance(self.mode, WalkForwardMode):
            raise FoldWindowError("mode must be a WalkForwardMode")
        for name in ("n_windows", "train_days", "validation_days", "step_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise FoldWindowError(f"{name} must be a positive integer")

    def canonical_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class ForwardWindow:
    index: int
    train_from: str
    train_to: str
    validation_from: str
    validation_to: str


@dataclass(frozen=True, slots=True)
class TrainingWindow:
    """Selection receives no validation boundary or forward metrics."""

    index: int
    train_from: str
    train_to: str


@dataclass(frozen=True, slots=True)
class FrozenSelection:
    parameters: Mapping[str, object]
    evidence_from_utc: str
    evidence_to_utc: str
    evidence_sha256: str


@dataclass(frozen=True, slots=True)
class ForwardMetrics:
    net_profit: float
    total_trades: int

    def __post_init__(self) -> None:
        if (
            isinstance(self.net_profit, bool)
            or not isinstance(self.net_profit, (int, float))
            or not math.isfinite(self.net_profit)
            or isinstance(self.total_trades, bool)
            or not isinstance(self.total_trades, int)
            or self.total_trades < 0
        ):
            raise FoldExecutionError("forward metrics must be finite with non-negative trades")


@dataclass(frozen=True, slots=True)
class ForwardFoldEvidence:
    window: ForwardWindow
    selection: FrozenSelection
    forward_metrics: ForwardMetrics


@dataclass(frozen=True, slots=True)
class TrueWalkForwardResult:
    evidence_kind: str
    folds: tuple[ForwardFoldEvidence, ...]
    total_forward_net_profit: float
    total_forward_trades: int

    def canonical_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))


def build_forward_windows(
    train_start_utc: str, oos_start_utc: str, config: ProfessionalWalkForwardConfig
) -> tuple[ForwardWindow, ...]:
    start = parse_utc_date(train_start_utc)
    oos_start = parse_utc_date(oos_start_utc)
    windows: list[ForwardWindow] = []
    for index in range(config.n_windows):
        train_from = start if config.mode is WalkForwardMode.ANCHORED else start + timedelta(
            days=index * config.step_days
        )
        train_to = start + timedelta(
            days=config.train_days - 1 + index * config.step_days
        )
        validation_from = train_to + timedelta(days=1)
        validation_to = validation_from + timedelta(days=config.validation_days - 1)
        if validation_to >= oos_start:
            raise FoldWindowError(
                f"forward window {index} reaches locked OOS boundary {oos_start.isoformat()}"
            )
        windows.append(
            ForwardWindow(
                index, train_from.isoformat(), train_to.isoformat(),
                validation_from.isoformat(), validation_to.isoformat(),
            )
        )
    return tuple(windows)


SelectFn = Callable[[TrainingWindow], FrozenSelection]
EvaluateFn = Callable[[ForwardWindow, Mapping[str, object]], ForwardMetrics]


def _validate_forward_plan(windows: tuple[ForwardWindow, ...]) -> None:
    if not windows:
        raise FoldWindowError("true walk-forward requires at least one window")
    previous_validation_to: date | None = None
    for expected_index, window in enumerate(windows):
        try:
            train_from = date.fromisoformat(window.train_from)
            train_to = date.fromisoformat(window.train_to)
            validation_from = date.fromisoformat(window.validation_from)
            validation_to = date.fromisoformat(window.validation_to)
        except ValueError as exc:
            raise FoldWindowError(f"forward window {expected_index} has an invalid date") from exc
        if (
            window.index != expected_index
            or train_from > train_to
            or validation_from != train_to + timedelta(days=1)
            or validation_from > validation_to
            or (
                previous_validation_to is not None
                and validation_from <= previous_validation_to
            )
        ):
            raise FoldWindowError(
                f"future-informed or discontinuous forward plan at window {expected_index}"
            )
        previous_validation_to = validation_to


def run_true_walk_forward(
    windows: tuple[ForwardWindow, ...], *, select_fn: SelectFn, evaluate_fn: EvaluateFn
) -> TrueWalkForwardResult:
    _validate_forward_plan(windows)
    folds: list[ForwardFoldEvidence] = []
    for window in windows:
        selection = select_fn(TrainingWindow(window.index, window.train_from, window.train_to))
        evidence_from = parse_utc_date(selection.evidence_from_utc)
        evidence_to = parse_utc_date(selection.evidence_to_utc)
        train_from = parse_utc_date(window.train_from)
        train_to = parse_utc_date(window.train_to)
        if (
            evidence_from < train_from
            or evidence_to > train_to
            or evidence_from > evidence_to
        ):
            raise FoldWindowError(
                f"future-informed selection for window {window.index}: selection evidence "
                "must be confined to its training window"
            )
        if len(selection.evidence_sha256) != 64 or any(
            char not in "0123456789abcdef" for char in selection.evidence_sha256
        ):
            raise FoldWindowError("selection evidence must carry a SHA-256 digest")
        try:
            canonical_parameters = json.dumps(
                dict(selection.parameters), sort_keys=True, separators=(",", ":"), allow_nan=False
            )
        except (TypeError, ValueError) as exc:
            raise FoldWindowError("selected parameters must be finite canonical JSON") from exc
        try:
            metrics = evaluate_fn(window, json.loads(canonical_parameters))
        except FoldExecutionError:
            raise
        except Exception as exc:
            raise FoldExecutionError(f"forward window {window.index} failed: {exc}") from exc
        folds.append(ForwardFoldEvidence(window, selection, metrics))
    return TrueWalkForwardResult(
        "true_walk_forward",
        tuple(folds),
        sum(fold.forward_metrics.net_profit for fold in folds),
        sum(fold.forward_metrics.total_trades for fold in folds),
    )


@dataclass(frozen=True, slots=True)
class TrueWalkForwardEvidenceRecord:
    id: int
    campaign_id: int
    candidate_id: int
    mode: str
    config_json: str
    result_json: str
    result_sha256: str
    verdict: str
    recorded_at_utc: str


class TrueWalkForwardEvidenceRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self, *, campaign_id: int, candidate_id: int,
        config: ProfessionalWalkForwardConfig, result: TrueWalkForwardResult,
        verdict: str, recorded_at_utc: str,
    ) -> TrueWalkForwardEvidenceRecord:
        if verdict not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError("unsupported true walk-forward verdict")
        config_json = config.canonical_json()
        result_json = result.canonical_json()
        digest = hashlib.sha256(result_json.encode("utf-8")).hexdigest()
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO true_walk_forward_results "
                "(campaign_id,candidate_id,mode,config_json,result_json,result_sha256,"
                "verdict,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?)",
                (campaign_id, candidate_id, config.mode.value, config_json, result_json,
                 digest, verdict, recorded_at_utc),
            )
        row = self._conn.execute(
            "SELECT id,campaign_id,candidate_id,mode,config_json,result_json,result_sha256,"
            "verdict,recorded_at_utc FROM true_walk_forward_results WHERE id=?",
            (cursor.lastrowid,),
        ).fetchone()
        if row is None:
            raise KeyError(cursor.lastrowid)
        return TrueWalkForwardEvidenceRecord(*row)

    def get(self, candidate_id: int) -> TrueWalkForwardEvidenceRecord | None:
        row = self._conn.execute(
            "SELECT id,campaign_id,candidate_id,mode,config_json,result_json,result_sha256,"
            "verdict,recorded_at_utc FROM true_walk_forward_results WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        return TrueWalkForwardEvidenceRecord(*row) if row is not None else None
