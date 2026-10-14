"""Crash-safe staged optimization and Model1 funnel-selection coordination."""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from rtb.campaign.staged_optimization_gate import (
    decisive_ranking_row,
    require_staged_unprofitable_grid,
)
from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.errors import AllPointsUnprofitableError, NoSelectablePointError
from rtb.optimization.models import (
    FunnelSelectionResult,
    ScreeningPointV1,
    StagedOptimizationResult,
)
from rtb.optimization.promotion import promote_stable_diverse
from rtb.storage.evidence import (
    StagedAttemptAdmissionKind,
    StagedDispatchRecord,
    StagedOptimizationRepository,
)

__all__ = [
    "StagedAttemptSelection", "StagedOptimizationBlocked", "StagedOptimizationResult",
    "execute_existing_staged_dispatch", "resolve_staged_attempt", "run_funnel_selection",
    "run_staged_optimization",
]


class StagedOptimizationBlocked(RuntimeError):
    """Resume cannot safely infer the fate of an external execution."""


Execution = Callable[
    [str, Mapping[str, object], StagedDispatchRecord],
    tuple[Mapping[str, object], Mapping[str, object]],
]


@dataclass(frozen=True, slots=True)
class StagedAttemptSelection:
    """Authenticated latest attempt and the recovery chain that leads to it."""

    dispatch: StagedDispatchRecord | None
    outcome: tuple[str, str, str | None] | None
    recovered_predecessors: tuple[StagedDispatchRecord, ...]
    claimed_uncommitted: bool
    admission: StagedAttemptAdmissionKind


def resolve_staged_attempt(
    repository: StagedOptimizationRepository, *, candidate_id: int,
    stage: str, ordinal: int,
) -> StagedAttemptSelection:
    """Validate one stage/point lineage and select its latest eligible attempt."""
    rows = tuple(
        row for row in repository.list_dispatches(candidate_id)
        if row.stage == stage and row.point_ordinal == ordinal
    )
    if not rows:
        return StagedAttemptSelection(
            None, None, (), False, StagedAttemptAdmissionKind.CURRENT_LIVE,
        )
    recovered: list[StagedDispatchRecord] = []
    for current, successor in zip(rows, rows[1:], strict=False):
        if (
            successor.attempt_ordinal != current.attempt_ordinal + 1
            or repository.outcome(current.dispatch_id) is not None
            or repository.replacement_for(current.dispatch_id) != successor.dispatch_id
        ):
            raise StagedOptimizationBlocked("staged retry lineage is incomplete")
        recovered.append(current)
    latest = rows[-1]
    if repository.replacement_for(latest.dispatch_id) is not None:
        raise StagedOptimizationBlocked("staged retry lineage has a stale latest attempt")
    outcome = repository.outcome(latest.dispatch_id)
    if outcome is not None and (outcome[0] != "PASS" or outcome[2] is None):
        raise StagedOptimizationBlocked("staged execution did not produce PASS evidence")
    return StagedAttemptSelection(
        latest, outcome, tuple(recovered),
        repository.claimed_uncommitted(latest.dispatch_id),
        repository.classify_attempt_admission(latest.dispatch_id).kind,
    )


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _execute_point(
    repository: StagedOptimizationRepository, *, candidate_id: int, plan_sha256: str,
    stage: str, ordinal: int, parameters: Mapping[str, object], execute: Execution,
    now_fn: Callable[[], str], identity_context: Mapping[str, object],
) -> dict[str, object]:
    selection = resolve_staged_attempt(
        repository, candidate_id=candidate_id, stage=stage, ordinal=ordinal,
    )
    dispatch = selection.dispatch
    if dispatch is None:
        dispatch = repository.dispatch(
            candidate_id, plan_sha256, stage, ordinal, 1,
            _json({"attempt_ordinal": 1, "parameters": parameters, "stage": stage,
                   **identity_context}), now_fn(),
        )
    saved = selection.outcome
    if saved is not None:
        if stage != "SCREENING_MODEL1_M1_OHLC":
            repository.require_authenticated_ranking(
                dispatch,
                objective_name=str(identity_context["objective_name"]),
                minimum_trades=int(identity_context["minimum_trades"]),
            )
        return json.loads(saved[1])
    if selection.claimed_uncommitted:
        sealed = repository.sealed_outcome(dispatch.dispatch_id)
        if (
            sealed is None
            and selection.admission == StagedAttemptAdmissionKind.COMMITTED_PASS
        ):
            sealed = repository.recover_committed_ranking(dispatch.dispatch_id, now_fn())
        if sealed is not None:
            repository.commit_outcome(
                dispatch.dispatch_id, "PASS", sealed[0], now_fn(), receipt_json=sealed[1],
            )
            return json.loads(sealed[0])
        if selection.admission == StagedAttemptAdmissionKind.INCOMPLETE_CLAIMED:
            raise StagedOptimizationBlocked(
                "incomplete claimed attempt requires audited recovery"
            )
        if selection.admission == StagedAttemptAdmissionKind.FOREIGN_IDENTITY:
            raise ValueError("staged professional attempt has foreign identity")
        if selection.admission != StagedAttemptAdmissionKind.CURRENT_LIVE:
            raise StagedOptimizationBlocked(
                "staged professional attempt is absent or ambiguous"
            )
    elif selection.admission != StagedAttemptAdmissionKind.CURRENT_LIVE:
        raise StagedOptimizationBlocked("staged execution is not admissible")
    else:
        repository.claim(
            dispatch.dispatch_id, secrets.token_hex(32),
            _json({"candidate_id": candidate_id, "dispatch_id": dispatch.dispatch_id}),
            now_fn(),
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


def execute_existing_staged_dispatch(
    repository: StagedOptimizationRepository, *, candidate_id: int,
    dispatch_id: str, execute: Execution, now_fn: Callable[[], str],
) -> dict[str, object]:
    """Execute exactly one already-allocated latest staged dispatch."""
    dispatch = repository.get_dispatch(dispatch_id)
    if dispatch is None or dispatch.candidate_id != candidate_id:
        raise StagedOptimizationBlocked("dispatch does not match the candidate")
    selection = resolve_staged_attempt(
        repository, candidate_id=candidate_id, stage=dispatch.stage,
        ordinal=dispatch.point_ordinal,
    )
    if selection.dispatch != dispatch:
        raise StagedOptimizationBlocked("dispatch is not the latest eligible attempt")
    if selection.outcome is not None or selection.claimed_uncommitted:
        raise StagedOptimizationBlocked("dispatch is not unclaimed and outcomeless")
    try:
        identity = json.loads(dispatch.identity_json)
        parameters = identity["parameters"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise StagedOptimizationBlocked("dispatch identity is malformed") from exc
    if dispatch.stage != "DECISIVE_MODEL4" or not isinstance(parameters, dict):
        raise StagedOptimizationBlocked("dispatch is not a decisive optimization point")
    try:
        context = {
            key: identity[key] for key in (
                "minimum_trades", "objective_name", "professional_stage",
                "profile_sha256", "window_from_utc", "window_to_utc",
            )
        }
    except KeyError as exc:
        raise StagedOptimizationBlocked("dispatch identity is malformed") from exc
    return _execute_point(
        repository, candidate_id=candidate_id, plan_sha256=dispatch.plan_sha256,
        stage=dispatch.stage, ordinal=dispatch.point_ordinal, parameters=parameters,
        execute=execute, now_fn=now_fn, identity_context=context,
    )


def _objective(outcome: Mapping[str, object]) -> str:
    try:
        value = Decimal(str(outcome["objective"]))
    except (KeyError, InvalidOperation, TypeError) as exc:
        raise ValueError("staged objective is missing or invalid") from exc
    if not value.is_finite():
        raise ValueError("staged objective must be finite")
    return str(value)


def _freeze_profile_document(repository, candidate_id, document, profile_plan):
    """Freeze opt-in points before dispatch; legacy serialization stays byte-identical."""
    from rtb.optimization.profile_plan import validate_profile_document

    if profile_plan is None:
        return document, None
    document["profile_plan"] = profile_plan
    validated = validate_profile_document(document)
    saved = repository.get_plan(candidate_id)
    if saved is not None:
        if hashlib.sha256(saved.plan_json.encode()).hexdigest() != saved.plan_sha256:
            raise ValueError("staged plan digest differs")
        stored = json.loads(saved.plan_json)
        validate_profile_document(stored)
        if _json(stored) != _json(document):
            raise ValueError("staged resume plan identity differs")
        document = stored
    if validated is not None:
        # Read parameters from the frozen document, never a replacement sampled tuple.
        return document, tuple(json.loads(point) for point in document["points"])
    return document, None


def run_staged_optimization(
    repository: StagedOptimizationRepository, *, candidate_id: int,
    points: tuple[Mapping[str, object], ...], policy: PromotionPolicyV1,
    execute: Execution, now_fn: Callable[[], str],
    decisive_context: Mapping[str, object] | None = None,
    minimum_trades_per_point: int = 1,
    screening_loss_validator: Callable[[], tuple] | None = None,
    profile_plan: Mapping[str, object] | None = None,
) -> StagedOptimizationResult:
    point_json = tuple(_json(dict(point)) for point in points)
    context = dict(decisive_context or {})
    context.update({"minimum_trades": minimum_trades_per_point,
                    "objective_name": "net_profit_over_max_drawdown",
                    "professional_stage": "optimization"})
    document = {"candidate_id": candidate_id, "points": list(point_json),
                       "promotion_policy": json.loads(policy.canonical_json()),
                       "decisive_context": context,
                       "minimum_trades_per_point": minimum_trades_per_point,
                       "schema_version": 2}
    document, frozen = _freeze_profile_document(repository, candidate_id, document, profile_plan)
    if frozen is not None:
        points = frozen
    plan = repository.append_plan(candidate_id, _json(document), now_fn())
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
    if screening_loss_validator is not None and not any(point.selectable for point in screening):
        measured = screening_loss_validator()
        raise AllPointsUnprofitableError(
            "authenticated complete Model1 grid is unprofitable (discard only)",
            point_results=measured, min_trades_per_point=minimum_trades_per_point,
        )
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
        decisive.append(decisive_ranking_row(
            outcome, promoted.ordinal, point_json[promoted.ordinal],
        ))
    selectable = [row for row in decisive if row["objective"] is not None]
    if not selectable:
        # A shortlist alone is never a whole-grid metric verdict.
        if {row["ordinal"] for row in decisive} == set(range(len(points))):
            try:
                measured = require_staged_unprofitable_grid(
                    repository._conn, candidate_id, points, minimum_trades_per_point,
                )
            except ValueError as exc:
                raise NoSelectablePointError("staged grid is inconclusive") from exc
            raise AllPointsUnprofitableError(
                "authenticated complete staged grid is unprofitable",
                point_results=measured, min_trades_per_point=minimum_trades_per_point,
            )
        raise NoSelectablePointError("staged shortlist has no selectable point")
    winner = min(selectable, key=lambda row: (-Decimal(row["objective"]), row["ordinal"]))
    decisive_json = _json(decisive)
    return StagedOptimizationResult(
        plan.plan_sha256, promotion.canonical_sha256(), int(winner["ordinal"]),
        str(winner["parameters_json"]), hashlib.sha256(decisive_json.encode()).hexdigest(),
    )


def run_funnel_selection(
    repository: StagedOptimizationRepository, *, candidate_id: int,
    points: tuple[Mapping[str, object], ...], policy: PromotionPolicyV1,
    execute: Execution, now_fn: Callable[[], str],
    minimum_trades_per_point: int = 1,
    screening_loss_validator: Callable[[], tuple] | None = None,
    profile_plan: Mapping[str, object] | None = None,
) -> FunnelSelectionResult:
    """Freeze an ordered selection shortlist whose length is between
    ``minimum_k`` and the frozen ``shortlist_size``.
    """
    if policy.shortlist_k != 2:
        raise ValueError("funnel selection requires a frozen shortlist of two")
    point_json = tuple(_json(dict(point)) for point in points)
    document = {
        "candidate_id": candidate_id, "points": list(point_json),
        "promotion_policy": json.loads(policy.canonical_json()),
        "decisive_context": {},
        "minimum_trades_per_point": minimum_trades_per_point,
        "schema_version": 3, "selection_only": True,
    }
    document, frozen = _freeze_profile_document(repository, candidate_id, document, profile_plan)
    if frozen is not None:
        points = frozen
    plan = repository.append_plan(candidate_id, _json(document), now_fn())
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
    if screening_loss_validator is not None and not any(point.selectable for point in screening):
        measured = screening_loss_validator()
        raise AllPointsUnprofitableError(
            "authenticated complete Model1 grid is unprofitable (discard only)",
            point_results=measured, min_trades_per_point=minimum_trades_per_point,
        )
    promotion = promote_stable_diverse(tuple(screening), policy)
    if not policy.minimum_k <= len(promotion.shortlist) <= policy.shortlist_k:
        raise ValueError("funnel selection shortlist is outside frozen promotion bounds")
    repository.append_promotion(
        candidate_id, plan.plan_sha256, promotion.screening_root_sha256,
        policy.canonical_json(), promotion.canonical_json(),
        promotion.canonical_sha256(), now_fn(),
    )
    winner = promotion.shortlist[0]
    return FunnelSelectionResult(
        plan.plan_sha256, promotion.canonical_sha256(), winner.ordinal,
        winner.parameters_json,
        hashlib.sha256(promotion.canonical_json().encode()).hexdigest(),
    )
