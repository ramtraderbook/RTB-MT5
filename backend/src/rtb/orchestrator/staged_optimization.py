"""Crash-safe coordinator for one staged professional optimization pass."""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Callable, Mapping
from decimal import Decimal, InvalidOperation

from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.models import ScreeningPointV1, StagedOptimizationResult
from rtb.optimization.promotion import promote_stable_diverse
from rtb.storage.evidence import StagedDispatchRecord, StagedOptimizationRepository

__all__ = ["StagedOptimizationBlocked", "StagedOptimizationResult", "run_staged_optimization"]


class StagedOptimizationBlocked(RuntimeError):
    """Resume cannot safely infer the fate of an external execution."""


Execution = Callable[
    [str, Mapping[str, object], StagedDispatchRecord],
    tuple[Mapping[str, object], Mapping[str, object]],
]


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _execute_point(
    repository: StagedOptimizationRepository, *, candidate_id: int, plan_sha256: str,
    stage: str, ordinal: int, parameters: Mapping[str, object], execute: Execution,
    now_fn: Callable[[], str], identity_context: Mapping[str, object],
) -> dict[str, object]:
    rows = [row for row in repository.list_dispatches(candidate_id)
            if row.stage == stage and row.point_ordinal == ordinal]
    dispatch = rows[-1] if rows else repository.dispatch(
        candidate_id, plan_sha256, stage, ordinal, 1,
        _json({"attempt_ordinal": 1, "parameters": parameters, "stage": stage,
               **identity_context}), now_fn(),
    )
    saved = repository.outcome(dispatch.dispatch_id)
    if saved is not None:
        if saved[0] != "PASS" or saved[2] is None:
            raise StagedOptimizationBlocked("staged execution did not produce PASS evidence")
        if stage != "SCREENING_MODEL1_M1_OHLC":
            repository.require_authenticated_ranking(
                dispatch,
                objective_name=str(identity_context["objective_name"]),
                minimum_trades=int(identity_context["minimum_trades"]),
            )
        return json.loads(saved[1])
    if repository.claimed_uncommitted(dispatch.dispatch_id):
        sealed = repository.sealed_outcome(dispatch.dispatch_id)
        if sealed is None and stage != "SCREENING_MODEL1_M1_OHLC":
            sealed = repository.recover_committed_ranking(dispatch.dispatch_id, now_fn())
        if sealed is None:
            raise StagedOptimizationBlocked(
                "claimed-uncommitted staged execution requires explicit recovery"
            )
        repository.commit_outcome(
            dispatch.dispatch_id, "PASS", sealed[0], now_fn(), receipt_json=sealed[1],
        )
        return json.loads(sealed[0])
    repository.claim(
        dispatch.dispatch_id, secrets.token_hex(32),
        _json({"candidate_id": candidate_id, "dispatch_id": dispatch.dispatch_id}), now_fn(),
    )
    outcome, receipt = execute(stage, parameters, dispatch)
    bound_outcome = dict(outcome)
    if "dispatch_id" in bound_outcome:
        raise ValueError("staged outcome cannot supply its own dispatch binding")
    bound_outcome["dispatch_id"] = dispatch.dispatch_id
    outcome_json, receipt_json = _json(bound_outcome), _json(receipt)
    repository.append_sealed(dispatch.dispatch_id, outcome_json, receipt_json, now_fn())
    repository.commit_outcome(
        dispatch.dispatch_id, "PASS", outcome_json, now_fn(), receipt_json=receipt_json,
    )
    return json.loads(outcome_json)


def _objective(outcome: Mapping[str, object]) -> str:
    try:
        value = Decimal(str(outcome["objective"]))
    except (KeyError, InvalidOperation, TypeError) as exc:
        raise ValueError("staged objective is missing or invalid") from exc
    if not value.is_finite():
        raise ValueError("staged objective must be finite")
    return str(value)


def run_staged_optimization(
    repository: StagedOptimizationRepository, *, candidate_id: int,
    points: tuple[Mapping[str, object], ...], policy: PromotionPolicyV1,
    execute: Execution, now_fn: Callable[[], str],
    decisive_context: Mapping[str, object] | None = None,
    minimum_trades_per_point: int = 1,
) -> StagedOptimizationResult:
    point_json = tuple(_json(dict(point)) for point in points)
    context = dict(decisive_context or {})
    context.update({"minimum_trades": minimum_trades_per_point,
                    "objective_name": "net_profit_over_max_drawdown",
                    "professional_stage": "optimization"})
    plan_json = _json({"candidate_id": candidate_id, "points": list(point_json),
                       "promotion_policy": json.loads(policy.canonical_json()),
                       "decisive_context": context,
                       "minimum_trades_per_point": minimum_trades_per_point,
                       "schema_version": 2})
    plan = repository.append_plan(candidate_id, plan_json, now_fn())
    screening: list[ScreeningPointV1] = []
    for ordinal, point in enumerate(points):
        outcome = _execute_point(
            repository, candidate_id=candidate_id, plan_sha256=plan.plan_sha256,
            stage="SCREENING_MODEL1_M1_OHLC", ordinal=ordinal, parameters=point,
            execute=execute, now_fn=now_fn, identity_context={},
        )
        screening.append(ScreeningPointV1(
            ordinal, point_json[ordinal], _objective(outcome),
            outcome.get("selectable") is True,
        ))
    promotion = promote_stable_diverse(tuple(screening), policy)
    repository.append_promotion(
        candidate_id, plan.plan_sha256, promotion.screening_root_sha256,
        policy.canonical_json(), promotion.canonical_json(),
        promotion.canonical_sha256(), now_fn(),
    )
    decisive: list[dict[str, object]] = []
    for promoted in promotion.shortlist:
        outcome = _execute_point(
            repository, candidate_id=candidate_id, plan_sha256=plan.plan_sha256,
            stage="DECISIVE_MODEL4", ordinal=promoted.ordinal,
            parameters=points[promoted.ordinal], execute=execute, now_fn=now_fn,
            identity_context=context,
        )
        decisive.append({"objective": _objective(outcome), "ordinal": promoted.ordinal,
                         "parameters_json": point_json[promoted.ordinal]})
    winner = min(decisive, key=lambda row: (-Decimal(row["objective"]), row["ordinal"]))
    decisive_json = _json(decisive)
    return StagedOptimizationResult(
        plan.plan_sha256, promotion.canonical_sha256(), int(winner["ordinal"]),
        str(winner["parameters_json"]), hashlib.sha256(decisive_json.encode()).hexdigest(),
    )
