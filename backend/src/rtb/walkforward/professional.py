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

from rtb.storage.db import transaction
from rtb.storage.evidence import (
    ProfessionalAttemptRepository,
    ProfessionalAttemptSnapshotRepository,
)
from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode  # noqa: F401
from rtb.walkforward.errors import FoldExecutionError, FoldWindowError
from rtb.walkforward.folds import parse_utc_date
from rtb.walkforward.windows import ForwardWindow
from rtb.walkforward.windows import build_forward_windows as build_forward_windows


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

    def to_dict(self) -> dict[str, object]:
        return {"net_profit": self.net_profit, "total_trades": self.total_trades}


@dataclass(frozen=True, slots=True)
class TrainingTrialOutcome:
    metrics: ForwardMetrics
    receipt_sha256: str
    attempt_id: str = ""

    def __post_init__(self) -> None:
        _require_sha256(self.receipt_sha256, "training trial receipt")


@dataclass(frozen=True, slots=True)
class TrainingTrialEvidence:
    parameters: Mapping[str, object]
    outcome: TrainingTrialOutcome


@dataclass(frozen=True, slots=True)
class ForwardValidationOutcome:
    metrics: ForwardMetrics
    receipt_sha256: str
    attempt_id: str = ""

    def __post_init__(self) -> None:
        _require_sha256(self.receipt_sha256, "forward validation receipt")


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

    @classmethod
    def from_json(cls, value: str) -> TrueWalkForwardResult:
        payload = json.loads(value)
        folds = tuple(
            ForwardFoldEvidence(
                ForwardWindow(**item["window"]),
                FrozenSelection(**item["selection"]),
                ForwardMetrics(**item["forward_metrics"]),
            )
            for item in payload["folds"]
        )
        result = cls(
            payload["evidence_kind"],
            folds,
            payload["total_forward_net_profit"],
            payload["total_forward_trades"],
        )
        if result.canonical_json() != value:
            raise FoldExecutionError("persisted true walk-forward result is not canonical")
        return result


@dataclass(frozen=True, slots=True)
class TrueWalkForwardMeasurements:
    total_forward_net_profit: float
    profitable_forward_fraction: float
    max_forward_profit_share: float
    minimum_forward_trades: int


def _finite_sum(values: tuple[float, ...]) -> float:
    try:
        total = math.fsum(values)
    except OverflowError as exc:
        raise FoldExecutionError("true walk-forward aggregate is not finite") from exc
    if not math.isfinite(total):
        raise FoldExecutionError("true walk-forward aggregate is not finite")
    # Canonicalise negative zero so a replay cannot differ only in its JSON
    # spelling after an exact cancellation.
    return 0.0 if total == 0.0 else total


def true_walk_forward_measurements(
    result: TrueWalkForwardResult,
) -> TrueWalkForwardMeasurements:
    """Project complete fold evidence without duplicating unstable arithmetic."""
    profits = tuple(float(fold.forward_metrics.net_profit) for fold in result.folds)
    total_profit = _finite_sum(profits)
    profitable = tuple(profit for profit in profits if profit > 0)
    largest_profit = max(profitable) if profitable else 0.0
    return TrueWalkForwardMeasurements(
        total_forward_net_profit=total_profit,
        profitable_forward_fraction=len(profitable) / len(profits) if profits else 0.0,
        max_forward_profit_share=(
            1.0 / math.fsum(profit / largest_profit for profit in profitable)
            if profitable
            else 0.0
        ),
        minimum_forward_trades=min(
            (fold.forward_metrics.total_trades for fold in result.folds), default=0
        ),
    )


def true_walk_forward_criterion(
    result: TrueWalkForwardResult, config: ProfessionalWalkForwardConfig
) -> bool:
    """Return whether complete forward evidence clears the promotion bar."""
    if not result.folds:
        return False
    measured = true_walk_forward_measurements(result)
    return (
        measured.total_forward_net_profit > 0
        and measured.profitable_forward_fraction >= config.min_profitable_fold_fraction
        and measured.max_forward_profit_share <= config.max_fold_profit_share
    )


def true_walk_forward_verdict(
    result: TrueWalkForwardResult, config: ProfessionalWalkForwardConfig
) -> str:
    """Classify insufficient evidence separately from measured failure."""
    if not result.folds or any(
        fold.forward_metrics.total_trades < config.min_trades_per_forward_window
        for fold in result.folds
    ):
        return "INCONCLUSIVE"
    return "PASS" if true_walk_forward_criterion(result, config) else "FAIL"


def _require_sha256(value: str, label: str) -> None:
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise FoldExecutionError(f"{label} must carry a lowercase SHA-256 digest")


def _canonical_mapping(value: Mapping[str, object], label: str) -> dict[str, object]:
    try:
        return json.loads(
            json.dumps(dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
        )
    except (TypeError, ValueError) as exc:
        raise FoldWindowError(f"{label} must be finite canonical JSON") from exc


def _staged_plan_binding(value: Mapping[str, object] | None) -> dict[str, object] | None:
    if value is None:
        return None
    binding = _canonical_mapping(value, "staged shortlist binding")
    if set(binding) != {"promotion_sha256", "shortlist", "staged_plan_sha256"}:
        raise FoldWindowError("staged shortlist binding fields are incomplete")
    for name in ("promotion_sha256", "staged_plan_sha256"):
        digest = binding[name]
        if not isinstance(digest, str):
            raise FoldWindowError(f"{name} must carry a SHA-256 digest")
        _require_sha256(digest, name)
    raw_shortlist = binding["shortlist"]
    if not isinstance(raw_shortlist, list) or not raw_shortlist:
        raise FoldWindowError("frozen staged shortlist must be non-empty")
    shortlist = [
        _canonical_mapping(point, "frozen staged shortlist point")
        for point in raw_shortlist
        if isinstance(point, Mapping)
    ]
    canonical = [json.dumps(point, sort_keys=True, separators=(",", ":")) for point in shortlist]
    if len(shortlist) != len(raw_shortlist) or len(set(canonical)) != len(shortlist):
        raise FoldWindowError("frozen staged shortlist is malformed or duplicated")
    return {
        "promotion_sha256": binding["promotion_sha256"],
        "shortlist": shortlist,
        "staged_plan_sha256": binding["staged_plan_sha256"],
    }


@dataclass(frozen=True, slots=True)
class TrueWalkForwardCheckpoint:
    id: int
    candidate_id: int
    kind: str
    fold_index: int
    ordinal: int
    payload_json: str
    payload_sha256: str
    recorded_at_utc: str

    @property
    def payload(self) -> dict[str, object]:
        value = json.loads(self.payload_json)
        if not isinstance(value, dict):
            raise FoldExecutionError("walk-forward checkpoint payload is not an object")
        return value


class TrueWalkForwardCheckpointRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self,
        *,
        candidate_id: int,
        kind: str,
        fold_index: int,
        ordinal: int,
        payload: Mapping[str, object],
        recorded_at_utc: str,
    ) -> TrueWalkForwardCheckpoint:
        payload_json = json.dumps(
            dict(payload), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        digest_basis = json.dumps(
            {
                "candidate_id": candidate_id,
                "fold_index": fold_index,
                "kind": kind,
                "ordinal": ordinal,
                "payload": json.loads(payload_json),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(digest_basis.encode()).hexdigest()
        existing = self.get(candidate_id, kind, fold_index, ordinal)
        if existing is not None:
            if existing.payload_json != payload_json or existing.payload_sha256 != digest:
                raise FoldWindowError(f"true walk-forward {kind.lower()} checkpoint is write-once")
            return existing
        try:
            with transaction(self._conn):
                cursor = self._conn.execute(
                    "INSERT INTO true_walk_forward_checkpoints "
                    "(candidate_id,kind,fold_index,ordinal,payload_json,payload_sha256,"
                    "recorded_at_utc) VALUES (?,?,?,?,?,?,?)",
                    (
                        candidate_id,
                        kind,
                        fold_index,
                        ordinal,
                        payload_json,
                        digest,
                        recorded_at_utc,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise FoldWindowError("true walk-forward checkpoint is write-once") from exc
        return self._get_id(cursor.lastrowid)

    def get(
        self,
        candidate_id: int,
        kind: str,
        fold_index: int,
        ordinal: int,
    ) -> TrueWalkForwardCheckpoint | None:
        row = self._conn.execute(
            "SELECT id,candidate_id,kind,fold_index,ordinal,payload_json,payload_sha256,"
            "recorded_at_utc FROM true_walk_forward_checkpoints "
            "WHERE candidate_id=? AND kind=? AND fold_index=? AND ordinal=?",
            (candidate_id, kind, fold_index, ordinal),
        ).fetchone()
        return TrueWalkForwardCheckpoint(*row) if row is not None else None

    def list_for_candidate(self, candidate_id: int) -> tuple[TrueWalkForwardCheckpoint, ...]:
        rows = self._conn.execute(
            "SELECT id,candidate_id,kind,fold_index,ordinal,payload_json,payload_sha256,"
            "recorded_at_utc FROM true_walk_forward_checkpoints WHERE candidate_id=? "
            "ORDER BY id",
            (candidate_id,),
        ).fetchall()
        return tuple(TrueWalkForwardCheckpoint(*row) for row in rows)

    def _get_id(self, row_id: int) -> TrueWalkForwardCheckpoint:
        row = self._conn.execute(
            "SELECT id,candidate_id,kind,fold_index,ordinal,payload_json,payload_sha256,"
            "recorded_at_utc FROM true_walk_forward_checkpoints WHERE id=?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return TrueWalkForwardCheckpoint(*row)


TrialPlanFn = Callable[[TrainingWindow], tuple[Mapping[str, object], ...]]
TrainTrialFn = Callable[[TrainingWindow, Mapping[str, object]], TrainingTrialOutcome]
FrozenSelectFn = Callable[[TrainingWindow, tuple[TrainingTrialEvidence, ...]], FrozenSelection]
ForwardEvaluateFn = Callable[[ForwardWindow, Mapping[str, object]], ForwardValidationOutcome]


def run_resumable_true_walk_forward(
    conn: sqlite3.Connection,
    *,
    campaign_id: int,
    candidate_id: int,
    config: ProfessionalWalkForwardConfig,
    windows: tuple[ForwardWindow, ...],
    trial_plan_fn: TrialPlanFn,
    train_trial_fn: TrainTrialFn,
    select_fn: FrozenSelectFn,
    evaluate_fn: ForwardEvaluateFn,
    now_fn: Callable[[], str],
    recovery_fn: Callable[[str], str] | None = None,
    attempt_repository: ProfessionalAttemptRepository | None = None,
    plan_binding: Mapping[str, object] | None = None,
    before_claim_fn: Callable[[str, ForwardWindow, int, Mapping[str, object]], None] | None = None,
) -> TrueWalkForwardResult:
    """Persist train/select/freeze/next-window work and resume without redispatch."""
    _validate_forward_plan(windows)
    staged_binding = _staged_plan_binding(plan_binding)
    checkpoint_repo = TrueWalkForwardCheckpointRepository(conn)
    result_repo = TrueWalkForwardEvidenceRepository(conn)
    persisted_plan = checkpoint_repo.get(candidate_id, "PLAN", -1, 0)
    saved = result_repo.get(candidate_id)
    if saved is not None:
        if saved.campaign_id != campaign_id or not config.matches_persisted_json(saved.config_json):
            raise FoldWindowError("completed true walk-forward identity is write-once")
        if persisted_plan is None or (
            persisted_plan.payload.get("staged_shortlist_binding") != staged_binding
        ):
            raise FoldWindowError("completed staged shortlist binding differs")
        return _rehash_completed_result(
            checkpoint_repo,
            campaign_id=campaign_id,
            candidate_id=candidate_id,
            config=config,
            saved_json=saved.result_json,
            saved_sha256=saved.result_sha256,
            attempt_repository=attempt_repository,
        )
    if persisted_plan is None:
        trial_plans: list[tuple[dict[str, object], ...]] = []
        for window in windows:
            planned = tuple(
                _canonical_mapping(value, "training trial parameters")
                for value in trial_plan_fn(
                    TrainingWindow(window.index, window.train_from, window.train_to)
                )
            )
            if not planned:
                raise FoldExecutionError(f"walk-forward fold {window.index} has no trials")
            if staged_binding is not None and planned != tuple(staged_binding["shortlist"]):
                raise FoldWindowError(
                    "walk-forward trials must equal the frozen staged shortlist"
                )
            trial_plans.append(planned)
        plan_payload = {
            "campaign_id": campaign_id,
            "config": json.loads(config.canonical_json()),
            "folds": [
                {"window": dataclasses.asdict(window), "trials": list(trial_plans[window.index])}
                for window in windows
            ],
        }
        if staged_binding is not None:
            plan_payload["staged_shortlist_binding"] = staged_binding
        persisted_plan = checkpoint_repo.append(
            candidate_id=candidate_id,
            kind="PLAN",
            fold_index=-1,
            ordinal=0,
            payload=plan_payload,
            recorded_at_utc=now_fn(),
        )
    plan_payload = persisted_plan.payload
    expected_windows = [dataclasses.asdict(window) for window in windows]
    if (
        plan_payload.get("campaign_id") != campaign_id
        or not config.matches_persisted_json(plan_payload.get("config", {}))
        or not isinstance(plan_payload.get("folds"), list)
        or [item.get("window") for item in plan_payload["folds"]] != expected_windows
        or plan_payload.get("staged_shortlist_binding") != staged_binding
    ):
        raise FoldWindowError("persisted true walk-forward plan identity differs")
    trial_plans = [
        tuple(_canonical_mapping(value, "training trial parameters") for value in item["trials"])
        for item in plan_payload["folds"]
    ]
    if staged_binding is not None and any(
        planned != tuple(staged_binding["shortlist"]) for planned in trial_plans
    ):
        raise FoldWindowError("persisted folds differ from the frozen staged shortlist")
    for window, planned in zip(windows, trial_plans, strict=True):
        training_window = TrainingWindow(window.index, window.train_from, window.train_to)
        trials: list[TrainingTrialEvidence] = []
        for ordinal, parameters in enumerate(planned, start=1):
            row = checkpoint_repo.get(candidate_id, "TRIAL", window.index, ordinal)
            if row is None:
                claim = _existing_external_claim(
                    checkpoint_repo, candidate_id=candidate_id, stage="TRIAL",
                    fold_index=window.index, work_ordinal=ordinal,
                )
                if claim is None:
                    if before_claim_fn is not None:
                        before_claim_fn("TRIAL", window, ordinal, parameters)
                    claim = _claim_external_dispatch(
                        checkpoint_repo,
                        candidate_id=candidate_id,
                        stage="TRIAL",
                        fold_index=window.index,
                        work_ordinal=ordinal,
                        now_fn=now_fn,
                        recovery_fn=recovery_fn,
                    )
                outcome = train_trial_fn(training_window, parameters)
                authenticated = _require_authenticated_outcome(
                    attempt_repository,
                    outcome.attempt_id,
                    outcome.receipt_sha256,
                    candidate_id=candidate_id,
                    stage=f"wfo-train-{window.index}",
                )
                if authenticated is not None and authenticated != outcome.metrics:
                    raise FoldExecutionError(
                        "walk-forward trial metrics differ from authenticated outcome"
                    )
                row = checkpoint_repo.append(
                    candidate_id=candidate_id,
                    kind="TRIAL",
                    fold_index=window.index,
                    ordinal=ordinal,
                    payload={
                        "metrics": outcome.metrics.to_dict(),
                        "parameters": parameters,
                        "receipt_sha256": outcome.receipt_sha256,
                        "attempt_id": outcome.attempt_id,
                        "search_cost_charged": True,
                        "claim_sha256": claim.payload_sha256,
                    },
                    recorded_at_utc=now_fn(),
                )
            payload = row.payload
            if (
                payload.get("parameters") != parameters
                or payload.get("search_cost_charged") is not True
            ):
                raise FoldExecutionError("persisted walk-forward trial is incomplete")
            receipt = payload.get("receipt_sha256")
            attempt_id = payload.get("attempt_id")
            if not isinstance(receipt, str) or not isinstance(attempt_id, str):
                raise FoldExecutionError("persisted walk-forward trial authentication is absent")
            _require_sha256(receipt, "training trial receipt")
            authenticated = _require_authenticated_outcome(
                attempt_repository,
                attempt_id,
                receipt,
                candidate_id=candidate_id,
                stage=f"wfo-train-{window.index}",
            )
            try:
                persisted_metrics = ForwardMetrics(**payload["metrics"])
            except (KeyError, TypeError) as exc:
                raise FoldExecutionError("persisted walk-forward metrics are malformed") from exc
            if authenticated is not None and authenticated != persisted_metrics:
                raise FoldExecutionError(
                    "persisted walk-forward metrics differ from authenticated outcome"
                )
            trials.append(
                TrainingTrialEvidence(
                    parameters,
                    TrainingTrialOutcome(
                        persisted_metrics,
                        receipt,
                        attempt_id,
                    ),
                )
            )

        frozen = checkpoint_repo.get(candidate_id, "SELECTION", window.index, 0)
        if frozen is None:
            selection = select_fn(training_window, tuple(trials))
            _validate_selection(window, selection)
            selected = _canonical_mapping(selection.parameters, "selected parameters")
            if selected not in planned:
                raise FoldWindowError("selection must reference one complete training trial")
            selected_trial = next(
                row
                for row in (
                    checkpoint_repo.get(candidate_id, "TRIAL", window.index, ordinal)
                    for ordinal in range(1, len(planned) + 1)
                )
                if row is not None and row.payload.get("parameters") == selected
            )
            frozen = checkpoint_repo.append(
                candidate_id=candidate_id,
                kind="SELECTION",
                fold_index=window.index,
                ordinal=0,
                payload={
                    "evidence_from_utc": selection.evidence_from_utc,
                    "evidence_sha256": selection.evidence_sha256,
                    "evidence_to_utc": selection.evidence_to_utc,
                    "parameters": selected,
                    "selected_trial_sha256": selected_trial.payload_sha256,
                },
                recorded_at_utc=now_fn(),
            )
        selection_payload = frozen.payload
        selection = FrozenSelection(
            **{
                key: selection_payload[key]
                for key in ("parameters", "evidence_from_utc", "evidence_to_utc", "evidence_sha256")
            }
        )  # type: ignore[arg-type]
        _validate_selection(window, selection)

        validation = checkpoint_repo.get(candidate_id, "VALIDATION", window.index, 0)
        if validation is None:
            existing_claim = _existing_external_claim(
                checkpoint_repo, candidate_id=candidate_id, stage="VALIDATION",
                fold_index=window.index, work_ordinal=0,
            )
            if before_claim_fn is not None and existing_claim is None:
                before_claim_fn("VALIDATION", window, 1, selection.parameters)
            claim = _claim_external_dispatch(
                checkpoint_repo,
                candidate_id=candidate_id,
                stage="VALIDATION",
                fold_index=window.index,
                work_ordinal=0,
                now_fn=now_fn,
                recovery_fn=recovery_fn,
            )
            outcome = evaluate_fn(window, selection.parameters)
            authenticated = _require_authenticated_outcome(
                attempt_repository,
                outcome.attempt_id,
                outcome.receipt_sha256,
                candidate_id=candidate_id,
                stage=f"wfo-validate-{window.index}",
            )
            if authenticated is not None and authenticated != outcome.metrics:
                raise FoldExecutionError(
                    "forward validation metrics differ from authenticated outcome"
                )
            validation = checkpoint_repo.append(
                candidate_id=candidate_id,
                kind="VALIDATION",
                fold_index=window.index,
                ordinal=0,
                payload={
                    "metrics": outcome.metrics.to_dict(),
                    "receipt_sha256": outcome.receipt_sha256,
                    "attempt_id": outcome.attempt_id,
                    "claim_sha256": claim.payload_sha256,
                    "selection_sha256": frozen.payload_sha256,
                },
                recorded_at_utc=now_fn(),
            )
        validation_payload = validation.payload
        receipt = validation_payload.get("receipt_sha256")
        attempt_id = validation_payload.get("attempt_id")
        if not isinstance(receipt, str) or not isinstance(attempt_id, str):
            raise FoldExecutionError("forward validation authentication is absent")
        _require_sha256(receipt, "forward validation receipt")
        authenticated = _require_authenticated_outcome(
            attempt_repository,
            attempt_id,
            receipt,
            candidate_id=candidate_id,
            stage=f"wfo-validate-{window.index}",
        )
        try:
            validation_metrics = ForwardMetrics(**validation_payload["metrics"])
        except (KeyError, TypeError) as exc:
            raise FoldExecutionError("forward validation metrics are malformed") from exc
        if authenticated is not None and authenticated != validation_metrics:
            raise FoldExecutionError(
                "forward validation metrics differ from authenticated outcome"
            )
    result = _build_authenticated_checkpoint_result(
        checkpoint_repo,
        campaign_id=campaign_id,
        candidate_id=candidate_id,
        config=config,
        attempt_repository=attempt_repository,
    )
    result_repo.append(
        campaign_id=campaign_id,
        candidate_id=candidate_id,
        config=config,
        result=result,
        verdict=true_walk_forward_verdict(result, config),
        recorded_at_utc=now_fn(),
    )
    return result


def _require_authenticated_outcome(
    repository: ProfessionalAttemptRepository | ProfessionalAttemptSnapshotRepository | None,
    attempt_id: str,
    receipt_sha256: str,
    *,
    candidate_id: int,
    stage: str,
) -> ForwardMetrics | None:
    if repository is None:
        return None
    if not attempt_id:
        raise FoldExecutionError("walk-forward outcome lacks authenticated attempt identity")
    try:
        if isinstance(repository, ProfessionalAttemptSnapshotRepository):
            attempt = repository.require_passing_attempt_snapshot(
                attempt_id=attempt_id,
                candidate_id=candidate_id,
                stage=stage,
            )
        else:
            attempt = repository.require_passing_attempt(
                attempt_id=attempt_id,
                candidate_id=candidate_id,
                stage=stage,
            )
    except ValueError as exc:
        raise FoldExecutionError("walk-forward outcome is not an authenticated PASS") from exc
    if attempt.receipt_sha256 != receipt_sha256:
        raise FoldExecutionError("walk-forward receipt identity was substituted")
    try:
        outcome = json.loads(attempt.outcome_json or "")
        return ForwardMetrics(
            net_profit=float(outcome["net_profit"]),
            total_trades=int(outcome["total_trades"]),
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise FoldExecutionError("walk-forward authenticated metrics are malformed") from exc


def _claim_external_dispatch(
    repo: TrueWalkForwardCheckpointRepository,
    *,
    candidate_id: int,
    stage: str,
    fold_index: int,
    work_ordinal: int,
    now_fn: Callable[[], str],
    recovery_fn: Callable[[str], str] | None,
) -> TrueWalkForwardCheckpoint:
    rows = repo.list_for_candidate(candidate_id)
    claims = [
        row
        for row in rows
        if row.kind == "CLAIM"
        and row.payload.get("stage") == stage
        and row.fold_index == fold_index
        and row.payload.get("work_ordinal") == work_ordinal
    ]
    commits = [
        row
        for row in rows
        if row.kind == stage and row.fold_index == fold_index and row.ordinal == work_ordinal
    ]
    if commits:
        raise FoldExecutionError("external dispatch is already committed")
    if claims:
        last = claims[-1]
        recoveries = [
            row
            for row in rows
            if row.kind == "RECOVERY" and row.payload.get("claim_sha256") == last.payload_sha256
        ]
        if not recoveries:
            if recovery_fn is None:
                raise FoldExecutionError(
                    f"claimed-uncommitted {stage.lower()} requires explicit recovery"
                )
            authorization = recovery_fn(last.payload_sha256)
            _require_sha256(authorization, "recovery authorization")
            repo.append(
                candidate_id=candidate_id,
                kind="RECOVERY",
                fold_index=fold_index,
                ordinal=len([row for row in rows if row.kind == "RECOVERY"]) + 1,
                payload={
                    "authorization_sha256": authorization,
                    "claim_sha256": last.payload_sha256,
                },
                recorded_at_utc=now_fn(),
            )
        else:
            raise FoldExecutionError(
                f"claimed-uncommitted {stage.lower()} recovery was already consumed"
            )
    return repo.append(
        candidate_id=candidate_id,
        kind="CLAIM",
        fold_index=fold_index,
        ordinal=len([row for row in rows if row.kind == "CLAIM"]) + 1,
        payload={"stage": stage, "work_ordinal": work_ordinal},
        recorded_at_utc=now_fn(),
    )


def _existing_external_claim(
    repo: TrueWalkForwardCheckpointRepository, *, candidate_id: int, stage: str,
    fold_index: int, work_ordinal: int,
) -> TrueWalkForwardCheckpoint | None:
    rows = repo.list_for_candidate(candidate_id)
    commits = [
        row for row in rows
        if row.kind == stage and row.fold_index == fold_index and row.ordinal == work_ordinal
    ]
    if commits:
        return None
    claims = [
        row for row in rows
        if row.kind == "CLAIM" and row.payload.get("stage") == stage
        and row.fold_index == fold_index
        and row.payload.get("work_ordinal") == work_ordinal
    ]
    recoveries = [
        row for row in rows if row.kind == "RECOVERY"
        and claims and row.payload.get("claim_sha256") == claims[-1].payload_sha256
    ]
    return claims[-1] if claims and not recoveries else None


def _rehash_completed_result(
    repo: TrueWalkForwardCheckpointRepository,
    *,
    campaign_id: int,
    candidate_id: int,
    config: ProfessionalWalkForwardConfig,
    saved_json: str,
    saved_sha256: str,
    attempt_repository: (
        ProfessionalAttemptRepository | ProfessionalAttemptSnapshotRepository | None
    ) = None,
) -> TrueWalkForwardResult:
    if hashlib.sha256(saved_json.encode()).hexdigest() != saved_sha256:
        raise FoldExecutionError("completed true walk-forward summary digest mismatch")
    expected = _build_authenticated_checkpoint_result(
        repo,
        campaign_id=campaign_id,
        candidate_id=candidate_id,
        config=config,
        attempt_repository=attempt_repository,
    )
    if expected.canonical_json() != saved_json:
        raise FoldExecutionError("completed true walk-forward checkpoint-derived summary differs")
    return expected


def _require_funnel_plan_authority(conn, *, campaign_id, candidate_id, config, result) -> None:
    from rtb.walkforward.windows import build_forward_windows

    campaign = conn.execute(
        "SELECT train_start_utc,oos_start_utc FROM campaigns WHERE id=?", (campaign_id,)
    ).fetchone()
    plan = TrueWalkForwardCheckpointRepository(conn).get(candidate_id, "PLAN", -1, 0)
    promotion = conn.execute(
        "SELECT plan_sha256,shortlist_json,promotion_sha256 FROM staged_promotions "
        "WHERE candidate_id=?", (candidate_id,),
    ).fetchone()
    try:
        if campaign is None or plan is None or promotion is None:
            raise ValueError("funnel true walk-forward plan authority is absent")
        shortlist = [json.loads(point["parameters_json"])
                     for point in json.loads(promotion[1])["shortlist"]]
        binding = {"promotion_sha256": promotion[2], "shortlist": shortlist,
                   "staged_plan_sha256": promotion[0]}
        if (plan.payload.get("staged_shortlist_binding") != binding
                or any(fold.get("trials") != shortlist for fold in plan.payload["folds"])
                or tuple(fold.window for fold in result.folds) != build_forward_windows(
                    campaign[0][:10], campaign[1][:10], config)):
            raise ValueError("funnel true walk-forward geometry or shortlist differs")
        selected = conn.execute(
            "SELECT d.professional_attempt_id FROM funnel_calibration_results f "
            "JOIN decisive_revalidation_attempts d ON d.candidate_id=f.candidate_id "
            "AND d.shortlist_position=f.selected_shortlist_position "
            "WHERE f.candidate_id=? AND f.campaign_id=? AND d.verdict='PASS'",
            (candidate_id, campaign_id),
        ).fetchone()
        if selected is None:
            raise ValueError("funnel selected attempt is absent")
        snapshots = ProfessionalAttemptSnapshotRepository(conn)
        winner = snapshots.require_passing_attempt_snapshot(
            attempt_id=selected[0], candidate_id=candidate_id, stage="winner-revalidation",
        )
        expected = json.loads(winner.identity_json)
        identity_fields = (
            "candidate_id", "campaign_id", "code_sha256", "design_sha256",
            "campaign_profile_sha256", "requested_profile_sha256", "causal_authority_sha256",
            "terminal_id", "terminal_build", "dataset_sha256", "model", "requested_period",
            "generation_attempt_id", "generation_seed_sha256", "attestation_plan_sha256",
        )
        checkpoints = TrueWalkForwardCheckpointRepository(conn).list_for_candidate(candidate_id)
        for kind, prefix in (("TRIAL", "wfo-train-%"), ("VALIDATION", "wfo-validate-%")):
            checkpoint_ids = [checkpoint.payload["attempt_id"] for checkpoint in checkpoints
                              if checkpoint.kind == kind]
            executions = conn.execute(
                "SELECT attempt_id FROM professional_stage_attempts "
                "WHERE candidate_id=? AND stage LIKE ?", (candidate_id, prefix),
            ).fetchall()
            if (len(executions) != len(checkpoint_ids)
                    or {row[0] for row in executions} != set(checkpoint_ids)):
                raise ValueError("funnel true walk-forward executions differ")
        for checkpoint in checkpoints:
            if checkpoint.kind not in {"TRIAL", "VALIDATION"}:
                continue
            fold = result.folds[checkpoint.fold_index]
            training = checkpoint.kind == "TRIAL"
            stage = f"wfo-{'train' if training else 'validate'}-{checkpoint.fold_index}"
            attempt = snapshots.require_passing_attempt_snapshot(
                attempt_id=checkpoint.payload["attempt_id"], candidate_id=candidate_id, stage=stage,
            )
            identity = json.loads(attempt.identity_json)
            parameters = checkpoint.payload["parameters"] if training else fold.selection.parameters
            start = fold.window.train_from if training else fold.window.validation_from
            end = fold.window.train_to if training else fold.window.validation_to
            if (any(identity.get(name) != expected.get(name) for name in identity_fields)
                    or identity.get("model") != 4
                    or identity.get("requested_parameters_json") != json.dumps(
                        dict(parameters), sort_keys=True, separators=(",", ":"), allow_nan=False)
                    or identity.get("requested_window_from_utc") != f"{start}T00:00:00Z"
                    or identity.get("requested_window_to_utc") != f"{end}T00:00:00Z"):
                raise ValueError("funnel true walk-forward attempt binding differs")
    except (IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise FoldExecutionError("funnel true walk-forward authority is incomplete") from exc


def require_authenticated_true_walk_forward_result(
    conn: sqlite3.Connection,
    *,
    campaign_id: int,
    candidate_id: int,
    attempt_repository: ProfessionalAttemptRepository | ProfessionalAttemptSnapshotRepository,
) -> TrueWalkForwardResult:
    """Rebuild and authenticate the persisted PASS before approval or freeze."""
    saved = TrueWalkForwardEvidenceRepository(conn).get(candidate_id)
    if saved is None or saved.campaign_id != campaign_id or saved.verdict != "PASS":
        raise FoldExecutionError("completed true walk-forward PASS is absent")
    try:
        config = ProfessionalWalkForwardConfig.from_persisted_json(saved.config_json)
    except (TypeError, ValueError, FoldWindowError) as exc:
        raise FoldExecutionError("completed true walk-forward config is invalid") from exc
    if not config.matches_persisted_json(saved.config_json):
        raise FoldExecutionError("completed true walk-forward config is not canonical")
    result = _rehash_completed_result(
        TrueWalkForwardCheckpointRepository(conn),
        campaign_id=campaign_id,
        candidate_id=candidate_id,
        config=config,
        saved_json=saved.result_json,
        saved_sha256=saved.result_sha256,
        attempt_repository=attempt_repository,
    )
    if true_walk_forward_verdict(result, config) != "PASS":
        raise FoldExecutionError("completed true walk-forward PASS disagrees with its evidence")
    if config.funnel_stage:
        _require_funnel_plan_authority(
            conn, campaign_id=campaign_id, candidate_id=candidate_id, config=config, result=result,
        )
    return result


def require_authenticated_true_walk_forward_failure(
    conn: sqlite3.Connection,
    *,
    campaign_id: int,
    candidate_id: int,
    config: ProfessionalWalkForwardConfig,
    attempt_repository: (
        ProfessionalAttemptRepository | ProfessionalAttemptSnapshotRepository | None
    ) = None,
) -> TrueWalkForwardResult:
    """Rebuild an authenticated checkpoint chain before accepting a persisted FAIL."""
    saved = TrueWalkForwardEvidenceRepository(conn).get(candidate_id)
    if (
        saved is None
        or saved.campaign_id != campaign_id
        or not config.matches_persisted_json(saved.config_json)
        or saved.verdict != "FAIL"
    ):
        raise FoldExecutionError("completed true walk-forward FAIL evidence is absent")
    result = _rehash_completed_result(
        TrueWalkForwardCheckpointRepository(conn),
        campaign_id=campaign_id,
        candidate_id=candidate_id,
        config=config,
        saved_json=saved.result_json,
        saved_sha256=saved.result_sha256,
        attempt_repository=(
            attempt_repository
            if attempt_repository is not None
            else ProfessionalAttemptRepository(conn)
        ),
    )
    if true_walk_forward_verdict(result, config) != "FAIL":
        raise FoldExecutionError("completed true walk-forward FAIL disagrees with its evidence")
    if config.funnel_stage:
        _require_funnel_plan_authority(
            conn, campaign_id=campaign_id, candidate_id=candidate_id, config=config, result=result,
        )
    return result


def _build_authenticated_checkpoint_result(
    repo: TrueWalkForwardCheckpointRepository,
    *,
    campaign_id: int,
    candidate_id: int,
    config: ProfessionalWalkForwardConfig,
    attempt_repository: (
        ProfessionalAttemptRepository | ProfessionalAttemptSnapshotRepository | None
    ),
) -> TrueWalkForwardResult:
    rows = repo.list_for_candidate(candidate_id)
    for row in rows:
        basis = json.dumps(
            {
                "candidate_id": row.candidate_id,
                "fold_index": row.fold_index,
                "kind": row.kind,
                "ordinal": row.ordinal,
                "payload": row.payload,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        if hashlib.sha256(basis.encode()).hexdigest() != row.payload_sha256:
            raise FoldExecutionError("true walk-forward checkpoint digest mismatch")
    plans = [row for row in rows if row.kind == "PLAN"]
    if (
        len(plans) != 1
        or plans[0].payload.get("campaign_id") != campaign_id
        or not config.matches_persisted_json(plans[0].payload.get("config", {}))
    ):
        raise FoldExecutionError("completed true walk-forward plan is absent or substituted")
    plan_folds = plans[0].payload.get("folds")
    if not isinstance(plan_folds, list) or not plan_folds:
        raise FoldExecutionError("completed true walk-forward plan is incomplete")
    result_folds: list[ForwardFoldEvidence] = []
    for fold in plan_folds:
        window = fold.get("window")
        trials = fold.get("trials")
        if not isinstance(window, dict) or not isinstance(trials, list) or not trials:
            raise FoldExecutionError("completed true walk-forward plan is incomplete")
        try:
            forward_window = ForwardWindow(**window)
        except (TypeError, ValueError) as exc:
            raise FoldExecutionError("completed true walk-forward plan is incomplete") from exc
        index = forward_window.index
        committed = [row for row in rows if row.kind == "TRIAL" and row.fold_index == index]
        selections = [row for row in rows if row.kind == "SELECTION" and row.fold_index == index]
        validations = [row for row in rows if row.kind == "VALIDATION" and row.fold_index == index]
        if len(committed) != len(trials) or len(selections) != 1 or len(validations) != 1:
            raise FoldExecutionError("completed true walk-forward checkpoint chain is incomplete")
        for ordinal, (planned, trial) in enumerate(zip(trials, committed, strict=True), 1):
            if (
                trial.ordinal != ordinal
                or trial.payload.get("parameters") != planned
                or (trial.payload.get("search_cost_charged") is not True)
            ):
                raise FoldExecutionError("completed true walk-forward search ledger is invalid")
            if attempt_repository is not None:
                attempt_id, receipt_sha256 = (
                    trial.payload.get("attempt_id"),
                    trial.payload.get("receipt_sha256"),
                )
                if not isinstance(attempt_id, str) or not isinstance(receipt_sha256, str):
                    raise FoldExecutionError("completed trial authentication is absent")
                authenticated = _require_authenticated_outcome(
                    attempt_repository,
                    attempt_id,
                    receipt_sha256,
                    candidate_id=candidate_id,
                    stage=f"wfo-train-{index}",
                )
                try:
                    metrics = ForwardMetrics(**trial.payload["metrics"])
                except (KeyError, TypeError) as exc:
                    raise FoldExecutionError("completed trial metrics are malformed") from exc
                if authenticated != metrics:
                    raise FoldExecutionError(
                        "completed trial metrics differ from authenticated outcome"
                    )
        selected_parameters = selections[0].payload.get("parameters")
        selected_trials = [
            row for row in committed if row.payload.get("parameters") == selected_parameters
        ]
        if (
            len(selected_trials) != 1
            or selections[0].payload.get("selected_trial_sha256")
            != selected_trials[0].payload_sha256
        ):
            raise FoldExecutionError("completed true walk-forward selection is substituted")
        selection_payload = selections[0].payload
        try:
            selection = FrozenSelection(
                parameters=selection_payload["parameters"],
                evidence_from_utc=selection_payload["evidence_from_utc"],
                evidence_to_utc=selection_payload["evidence_to_utc"],
                evidence_sha256=selection_payload["evidence_sha256"],
            )
        except (KeyError, TypeError) as exc:
            raise FoldExecutionError("completed true walk-forward selection is incomplete") from exc
        _validate_selection(forward_window, selection)
        if (
            not isinstance(validations[0].payload.get("claim_sha256"), str)
            or validations[0].payload.get("selection_sha256") != selections[0].payload_sha256
        ):
            raise FoldExecutionError("completed true walk-forward validation receipt is absent")
        if attempt_repository is not None:
            validation = validations[0].payload
            attempt_id, receipt_sha256 = (
                validation.get("attempt_id"),
                validation.get("receipt_sha256"),
            )
            if not isinstance(attempt_id, str) or not isinstance(receipt_sha256, str):
                raise FoldExecutionError("completed validation authentication is absent")
            authenticated = _require_authenticated_outcome(
                attempt_repository,
                attempt_id,
                receipt_sha256,
                candidate_id=candidate_id,
                stage=f"wfo-validate-{index}",
            )
        try:
            metrics = ForwardMetrics(**validations[0].payload["metrics"])
        except (KeyError, TypeError) as exc:
            raise FoldExecutionError(
                "completed true walk-forward validation is incomplete"
            ) from exc
        if attempt_repository is not None and authenticated != metrics:
            raise FoldExecutionError(
                "completed validation metrics differ from authenticated outcome"
            )
        result_folds.append(ForwardFoldEvidence(forward_window, selection, metrics))
    _validate_forward_plan(tuple(fold.window for fold in result_folds))
    return TrueWalkForwardResult(
        "true_walk_forward",
        tuple(result_folds),
        _finite_sum(tuple(fold.forward_metrics.net_profit for fold in result_folds)),
        sum(fold.forward_metrics.total_trades for fold in result_folds),
    )


def _validate_selection(window: ForwardWindow, selection: FrozenSelection) -> None:
    evidence_from = parse_utc_date(selection.evidence_from_utc)
    evidence_to = parse_utc_date(selection.evidence_to_utc)
    if (
        evidence_from < parse_utc_date(window.train_from)
        or evidence_to > parse_utc_date(window.train_to)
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
    _canonical_mapping(selection.parameters, "selected parameters")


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
                and validation_from != previous_validation_to + timedelta(days=1)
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
        if evidence_from < train_from or evidence_to > train_to or evidence_from > evidence_to:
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
        _finite_sum(tuple(fold.forward_metrics.net_profit for fold in folds)),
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
        self,
        *,
        campaign_id: int,
        candidate_id: int,
        config: ProfessionalWalkForwardConfig,
        result: TrueWalkForwardResult,
        verdict: str,
        recorded_at_utc: str,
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
                (
                    campaign_id,
                    candidate_id,
                    config.mode.value,
                    config_json,
                    result_json,
                    digest,
                    verdict,
                    recorded_at_utc,
                ),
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
