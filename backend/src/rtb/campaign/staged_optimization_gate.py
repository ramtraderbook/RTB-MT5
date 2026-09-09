"""Authoritative gate for a complete staged professional optimization pass."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from rtb.campaign.errors import CampaignClosedError, IllegalTransitionError
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.models import (
    FunnelSelectionResult,
    OptimizationPointResult,
    ScreeningPointV1,
    StagedOptimizationResult,
    whole_grid_unprofitable,
)
from rtb.optimization.promotion import promote_stable_diverse
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    OptimizationResultRepository,
    TransitionLogRepository,
)
from rtb.storage.db import transaction
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.tester.receipt import TesterExecutionReceipt

__all__ = [
    "decisive_ranking_row",
    "require_staged_unprofitable_grid",
    "evaluate_funnel_selection_gate",
    "evaluate_staged_optimization_gate",
    "reconstruct_funnel_selection",
    "reconstruct_staged_optimization",
    "require_funnel_selection_authority",
    "require_staged_decisive_authority",
]


def reconstruct_funnel_selection(
    conn: sqlite3.Connection,
    candidate_id: int,
    supplied: FunnelSelectionResult,
) -> tuple[dict[str, object], object]:
    """Reauthenticate persisted evidence read-only.

    Safe for pre-gate reporting because no committed gate-result rows are required.
    """
    repository = StagedOptimizationRepository(conn)
    plan = repository.get_plan(candidate_id)
    if plan is None or plan.plan_sha256 != supplied.plan_sha256:
        raise ValueError("funnel selection plan identity is unavailable")
    document = json.loads(plan.plan_json)
    if document.get("selection_only") is not True or document.get("schema_version") != 3:
        raise ValueError("funnel selection plan is not selection-only")
    points = tuple(json.loads(raw) for raw in document["points"])
    policy = _policy(document["promotion_policy"])
    if policy.shortlist_k != 2:
        raise ValueError("funnel selection policy is not shortlist-two")
    screening_rows = _resolved(
        conn,
        repository,
        candidate_id,
        "SCREENING_MODEL1_M1_OHLC",
        tuple(range(len(points))),
    )
    screening = tuple(
        ScreeningPointV1(
            ordinal,
            document["points"][ordinal],
            str(_finite(screening_rows[ordinal][0].get("objective"))),
            screening_rows[ordinal][0].get("selectable") is True,
        )
        for ordinal in range(len(points))
    )
    promotion = promote_stable_diverse(screening, policy)
    stored = conn.execute(
        "SELECT plan_sha256,screening_root_sha256,policy_json,shortlist_json,"
        "promotion_sha256 FROM staged_promotions WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    expected = (
        plan.plan_sha256,
        promotion.screening_root_sha256,
        policy.canonical_json(),
        promotion.canonical_json(),
        promotion.canonical_sha256(),
    )
    if (
        stored is None or tuple(stored) != expected
        or not policy.minimum_k <= len(promotion.shortlist) <= policy.shortlist_k
    ):
        raise ValueError("funnel promotion differs from recomputed Model1 evidence")
    winner = promotion.shortlist[0]
    fresh = FunnelSelectionResult(
        plan.plan_sha256,
        promotion.canonical_sha256(),
        winner.ordinal,
        winner.parameters_json,
        hashlib.sha256(promotion.canonical_json().encode()).hexdigest(),
    )
    if fresh.canonical_json() != supplied.canonical_json():
        raise ValueError("supplied funnel selection differs from recomputed evidence")
    return document, promotion


def require_funnel_selection_authority(
    conn: sqlite3.Connection,
    candidate_id: int,
) -> FunnelSelectionResult:
    row = conn.execute(
        "SELECT result_json,result_sha256 FROM staged_selection_results WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    if row is None or hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
        raise ValueError("authenticated funnel selection is unavailable")
    result = FunnelSelectionResult(**json.loads(row[0]))
    reconstruct_funnel_selection(conn, candidate_id, result)
    return result


def evaluate_funnel_selection_gate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: FunnelSelectionResult,
    usage: CampaignUsage,
    now_utc: str,
) -> Candidate:
    document, promotion = reconstruct_funnel_selection(conn, candidate.id, result)
    new_pass = candidate.optimization_passes + 1
    enforce_campaign_limits(
        conn,
        campaign=campaign,
        usage=dataclasses.replace(usage, optimization_passes=new_pass),
        now_utc=now_utc,
    )
    shortlist = list(promotion.shortlist)
    winner = json.loads(result.winner_parameters_json)
    with transaction(conn):
        states = conn.execute(
            "SELECT c.state,k.state,k.optimization_passes FROM campaigns c JOIN candidates k "
            "ON k.campaign_id=c.id WHERE c.id=? AND k.id=?",
            (campaign.id, candidate.id),
        ).fetchone()
        if states is None or states[0] != "ACTIVE":
            raise CampaignClosedError("funnel selection requires an active campaign")
        if states[1] != "BACKTESTED" or states[2] != candidate.optimization_passes:
            raise IllegalTransitionError("funnel selection candidate snapshot is stale")
        result_json = result.canonical_json()
        conn.execute(
            "INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)",
            (
                candidate.id,
                result.promotion_sha256,
                result.selection_root_sha256,
                result_json,
                hashlib.sha256(result_json.encode()).hexdigest(),
                now_utc,
            ),
        )
        OptimizationResultRepository(conn).insert(
            candidate_id=candidate.id,
            pass_number=new_pass,
            base_params_json=candidate.params_json,
            grid_points_json=_json(
                [
                    {
                        "index": point.ordinal,
                        "offsets": {},
                        "params": json.loads(point.parameters_json),
                    }
                    for point in shortlist
                ]
            ),
            grid_metrics_json=_json(
                [
                    {
                        "objective": float(point.quantized_objective),
                        "ordinal": point.ordinal,
                        "parameters_json": point.parameters_json,
                    }
                    for point in shortlist
                ]
            ),
            scores_json=_json([float(point.quantized_objective) for point in shortlist]),
            objective_name=document["promotion_policy"]["objective_name"],
            best_index=0,
            best_params_json=_json(winner),
            best_score=float(shortlist[0].quantized_objective),
            evaluation_from_utc="staged-model1-plan",
            evaluation_to_utc="staged-model1-plan",
            passed=True,
            recorded_at_utc=now_utc,
        )
        conn.execute(
            "UPDATE candidates SET state='OPTIMIZED',optimization_passes=?,params_json=? "
            "WHERE id=?",
            (new_pass, _json(winner), candidate.id),
        )
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            from_state="BACKTESTED",
            to_state="OPTIMIZED",
            reason=f"funnel-selection:model1:pass={new_pass}",
            occurred_at_utc=now_utc,
        )
    return dataclasses.replace(
        candidate,
        state="OPTIMIZED",
        optimization_passes=new_pass,
        params_json=_json(winner),
    )


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _policy(raw: object) -> PromotionPolicyV1:
    if not isinstance(raw, dict):
        raise ValueError("staged promotion policy is malformed")
    return PromotionPolicyV1(
        quantum=raw["quantum"],
        normalization_bounds={
            key: tuple(value) for key, value in raw["normalization_bounds"].items()
        },
        plateau_radius=raw["plateau_radius"],
        plateau_epsilon=raw["plateau_epsilon"],
        minimum_neighbours=raw["minimum_neighbours"],
        shortlist_k=raw["shortlist_k"],
        minimum_k=raw["minimum_k"],
        objective_name=raw["objective_name"],
        plateau_version=raw["plateau_version"],
        diversity_version=raw["diversity_version"],
        tie_order=tuple(raw["tie_order"]),
    )


def _finite(raw: object) -> Decimal:
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("staged objective is invalid") from exc
    if not value.is_finite():
        raise ValueError("staged objective is non-finite")
    return value


def _resolved(
    conn: sqlite3.Connection,
    repository: StagedOptimizationRepository,
    candidate_id: int,
    stage: str,
    expected: tuple[int, ...],
) -> dict[int, tuple[dict[str, object], str]]:
    rows = [row for row in repository.list_dispatches(candidate_id) if row.stage == stage]
    if {row.point_ordinal for row in rows} != set(expected):
        raise ValueError(f"{stage} does not contain the complete Model4 shortlist/planned set")
    resolved: dict[int, tuple[dict[str, object], str]] = {}
    for ordinal in expected:
        attempts = [row for row in rows if row.point_ordinal == ordinal]
        for index, old in enumerate(attempts[:-1]):
            if repository.outcome(old.dispatch_id) is None and (
                repository.replacement_for(old.dispatch_id) != attempts[index + 1].dispatch_id
            ):
                raise ValueError("staged retry lineage is incomplete")
        outcome = repository.outcome(attempts[-1].dispatch_id)
        if outcome is None or outcome[0] != "PASS" or outcome[2] is None:
            raise ValueError("complete Model4 shortlist evidence is unavailable")
        if stage == "SCREENING_MODEL1_M1_OHLC":
            payload = json.loads(outcome[1])
        else:
            identity = json.loads(attempts[-1].identity_json)
            objective_name = identity.get("objective_name")
            minimum_trades = identity.get("minimum_trades")
            if not isinstance(objective_name, str) or not isinstance(minimum_trades, int):
                raise ValueError("staged ranking policy binding is malformed")
            payload = repository.require_authenticated_ranking(
                attempts[-1],
                objective_name=objective_name,
                minimum_trades=minimum_trades,
            )
        resolved[ordinal] = (payload, outcome[2])
    return resolved


def decisive_ranking_row(
    outcome: Mapping[str, object], ordinal: int, parameters_json: str,
) -> dict[str, object]:
    """Preserve authenticated nonselectability without a numeric sentinel."""
    objective = outcome.get("objective")
    if outcome.get("selectable") is False and objective is None:
        score = None
    elif outcome.get("selectable") is True:
        score = str(_finite(objective))
    else:
        raise ValueError("decisive selectability is malformed")
    return {"objective": score, "ordinal": ordinal, "parameters_json": parameters_json}


def require_staged_screening_loss(
    conn: sqlite3.Connection, candidate_id: int, points: tuple[Mapping[str, object], ...],
    minimum_trades: int, report_root, expected_reservation: Mapping[str, str],
) -> tuple[OptimizationPointResult, ...]:
    """Re-derive a discard-only whole-grid loss from signed exploratory evidence."""
    from pathlib import Path

    from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
    from rtb.tester.report import parse_report

    if set(expected_reservation) != {
        "candidate_id", "generation_attempt_id", "code_sha256", "runtime_profile_sha256",
        "symbol", "period", "window_from_utc", "window_to_utc",
    }:
        raise ValueError("screening loss expected reservation is incomplete")
    repository = StagedOptimizationRepository(conn)
    plan = repository.get_plan(candidate_id)
    if plan is None:
        raise ValueError("screening loss plan is unavailable")
    document = json.loads(plan.plan_json)
    if (document["points"] != [_json(dict(point)) for point in points]
            or document.get("minimum_trades_per_point") != minimum_trades):
        raise ValueError("screening loss grid differs from its plan")
    rows = _resolved(conn, repository, candidate_id, "SCREENING_MODEL1_M1_OHLC",
                     tuple(range(len(points))))
    if report_root is None:
        raise ValueError("screening report root is required")
    root = Path(report_root).resolve()
    measured = []
    for ordinal, point in enumerate(points):
        payload, raw = rows[ordinal]
        receipt_data = json.loads(raw)
        receipt = ExploratoryExecutionReceipt(**{
            **receipt_data, "reservation": ExploratoryReservation(**receipt_data["reservation"]),
        })
        receipt.require_non_decisive()
        reservation = receipt.reservation
        dispatch = repository.get_dispatch(reservation.dispatch_id)
        if (dispatch is None or dispatch.candidate_id != candidate_id
                or dispatch.stage != "SCREENING_MODEL1_M1_OHLC"
                or dispatch.point_ordinal != ordinal or dispatch.plan_sha256 != plan.plan_sha256
                or payload.get("dispatch_id") != dispatch.dispatch_id
                or reservation.plan_sha256 != plan.plan_sha256
                or reservation.parameters_json != _json(dict(point))
                or any(getattr(reservation, key) != value
                       for key, value in expected_reservation.items())):
            raise ValueError("screening loss reservation binding differs")
        if (repository.sealed_outcome(dispatch.dispatch_id)
                != repository.outcome(dispatch.dispatch_id)[1:]):
            raise ValueError("screening loss differs from its authenticated seal")
        report = (root / dispatch.dispatch_id / "report.htm").resolve()
        if (not report.is_relative_to(root)
                or hashlib.sha256(report.read_bytes()).hexdigest() != receipt.report_sha256):
            raise ValueError("screening loss report identity differs")
        metrics = parse_report(report).metrics
        expected = {"net_profit": metrics.total_net_profit, "max_drawdown": metrics.max_drawdown,
                    "total_trades": metrics.total_trades}
        if any(payload.get(key) != value for key, value in expected.items()):
            raise ValueError("screening loss metrics differ from the native report")
        if payload.get("selectable") is not False:
            raise ValueError("screening loss contains a selectable point")
        measured.append(OptimizationPointResult(
            ordinal, {}, metrics.total_net_profit, metrics.max_drawdown, metrics.total_trades,
        ))
    if not whole_grid_unprofitable(tuple(measured), min_trades_per_point=minimum_trades):
        raise ValueError("screening grid is not a sufficiently measured finite loss")
    return tuple(measured)


def require_profile_bound_optimization_loss(
    conn: sqlite3.Connection, candidate: Candidate, config, screening_report_root,
) -> tuple[OptimizationPointResult, ...]:
    """Select the existing evidence fidelity without granting approval authority."""
    from rtb.optimization.grid import generate_optimization_grid
    from rtb.storage.campaigns import CandidateCausalAuthorityRepository, ExecutionProfileRepository
    from rtb.storage.generation_attempts import GenerationAttemptRepository

    points = tuple(dict(point.params) for point in generate_optimization_grid(
        json.loads(candidate.params_json), config,
    ))
    repository = StagedOptimizationRepository(conn)
    if any(row.stage == "DECISIVE_MODEL4" for row in repository.list_dispatches(candidate.id)):
        return require_staged_unprofitable_grid(
            conn, candidate.id, points, config.min_trades_per_point,
        )
    from rtb.storage.campaigns import CampaignRepository
    bound_campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    projection = ExecutionProfileRepository(conn).project_for_campaign(candidate.campaign_id)
    runtime = ExecutionProfileRepository(conn).runtime_projection(projection.profile_id)
    generation = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
    code = GenerationAttemptRepository(conn).code_sha256(generation.attempt_id)
    causal = CandidateCausalAuthorityRepository(conn).get(candidate.id)
    if (causal is None or causal.candidate_key != candidate.candidate_id
            or causal.campaign_id != candidate.campaign_id or code != causal.code_sha256
            or causal.runtime_profile_sha256 != runtime.runtime_profile_sha256
            or causal.campaign_profile_sha256 != runtime.campaign_profile_sha256):
        raise ValueError("screening loss code/profile authority differs")
    expected = {
        "candidate_id": candidate.candidate_id, "generation_attempt_id": generation.attempt_id,
        "code_sha256": code, "runtime_profile_sha256": runtime.runtime_profile_sha256,
        "symbol": runtime.runtime_profile.symbol, "period": "M1",
        "window_from_utc": bound_campaign.train_start_utc,
        "window_to_utc": bound_campaign.oos_start_utc,
    }
    return require_staged_screening_loss(
        conn, candidate.id, points, config.min_trades_per_point, screening_report_root, expected,
    )

def require_staged_unprofitable_grid(
    conn: sqlite3.Connection, candidate_id: int,
    points: tuple[Mapping[str, object], ...], minimum_trades: int,
) -> tuple[OptimizationPointResult, ...]:
    """Authenticate the complete planned Model4 grid before a metric rejection."""
    repository = StagedOptimizationRepository(conn)
    plan = repository.get_plan(candidate_id)
    if plan is None:
        raise ValueError("staged loss plan is unavailable")
    document = json.loads(plan.plan_json)
    if (document.get("schema_version") != 2
            or document.get("minimum_trades_per_point") != minimum_trades
            or document["points"] != [_json(dict(point)) for point in points]):
        raise ValueError("staged loss plan differs from the required grid/policy")
    rows = _resolved(conn, repository, candidate_id, "DECISIVE_MODEL4",
                     tuple(range(len(points))))
    measured = []
    for ordinal, point in enumerate(points):
        payload, raw_receipt = rows[ordinal]
        TesterExecutionReceipt.from_json(raw_receipt).require_decisive()
        dispatches = [row for row in repository.list_dispatches(candidate_id)
                      if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == ordinal]
        dispatch = dispatches[-1]
        identity = json.loads(dispatch.identity_json)
        if (dispatch.plan_sha256 != plan.plan_sha256
                or identity.get("parameters") != point
                or identity.get("minimum_trades") != minimum_trades
                or identity.get("objective_name") != "net_profit_over_max_drawdown"):
            raise ValueError("staged loss dispatch differs from its plan")
        metrics = payload["metrics"]
        measured.append(OptimizationPointResult(
            ordinal, {}, metrics["net_profit"], metrics["max_drawdown"],
            metrics["total_trades"],
        ))
    result = tuple(measured)
    if not whole_grid_unprofitable(result, min_trades_per_point=minimum_trades):
        raise ValueError("authenticated grid does not prove whole-grid unprofitability")
    return result


def reconstruct_staged_optimization(
    conn: sqlite3.Connection,
    candidate_id: int,
    supplied: StagedOptimizationResult,
) -> tuple[dict[str, object], list[dict[str, object]], int]:
    """Reauthenticate persisted evidence read-only.

    Safe for pre-gate reporting because no committed gate-result rows are required.
    """
    repository = StagedOptimizationRepository(conn)
    plan = repository.get_plan(candidate_id)
    if plan is None or plan.plan_sha256 != supplied.plan_sha256:
        raise ValueError("staged plan identity is unavailable")
    document = json.loads(plan.plan_json)
    points = tuple(json.loads(raw) for raw in document["points"])
    policy = _policy(document["promotion_policy"])
    screening_rows = _resolved(
        conn,
        repository,
        candidate_id,
        "SCREENING_MODEL1_M1_OHLC",
        tuple(range(len(points))),
    )
    screening = tuple(
        ScreeningPointV1(
            ordinal,
            document["points"][ordinal],
            str(_finite(screening_rows[ordinal][0].get("objective"))),
            screening_rows[ordinal][0].get("selectable") is True,
        )
        for ordinal in range(len(points))
    )
    promotion = promote_stable_diverse(screening, policy)
    stored = conn.execute(
        "SELECT plan_sha256,screening_root_sha256,policy_json,shortlist_json,"
        "promotion_sha256 FROM staged_promotions WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    expected_promotion = (
        plan.plan_sha256,
        promotion.screening_root_sha256,
        policy.canonical_json(),
        promotion.canonical_json(),
        promotion.canonical_sha256(),
    )
    if stored is None or tuple(stored) != expected_promotion:
        raise ValueError("staged promotion differs from recomputed ground truth")
    ordinals = tuple(point.ordinal for point in promotion.shortlist)
    decisive_rows = _resolved(conn, repository, candidate_id, "DECISIVE_MODEL4", ordinals)
    decisive: list[dict[str, object]] = []
    for ordinal in ordinals:
        try:
            TesterExecutionReceipt.from_json(decisive_rows[ordinal][1]).require_decisive()
        except ValueError as exc:
            raise ValueError("decisive Model4 receipt is inconclusive") from exc
        decisive.append(decisive_ranking_row(
            decisive_rows[ordinal][0], ordinal, document["points"][ordinal],
        ))
    selectable = [row for row in decisive if row["objective"] is not None]
    if not selectable:
        raise ValueError("staged result has no selectable point")
    winner = min(selectable, key=lambda row: (-Decimal(row["objective"]), row["ordinal"]))
    root = hashlib.sha256(_json(decisive).encode()).hexdigest()
    fresh = StagedOptimizationResult(
        plan.plan_sha256,
        promotion.canonical_sha256(),
        int(winner["ordinal"]),
        str(winner["parameters_json"]),
        root,
    )
    if fresh.canonical_json() != supplied.canonical_json():
        raise ValueError("supplied staged result differs from recomputed staged result")
    return document, decisive, ordinals.index(fresh.winner_ordinal)


def require_staged_decisive_authority(
    conn: sqlite3.Connection,
    candidate_id: int,
) -> StagedOptimizationResult:
    """Reauthenticate the committed decisive result before downstream evidence."""
    row = conn.execute(
        "SELECT result_json,result_sha256 FROM staged_decisive_results WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    if row is None or hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
        raise ValueError("authenticated staged decisive result is unavailable")
    try:
        result = StagedOptimizationResult(**json.loads(row[0]))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("staged decisive result is malformed") from exc
    reconstruct_staged_optimization(conn, candidate_id, result)
    return result


def evaluate_staged_optimization_gate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: StagedOptimizationResult,
    usage: CampaignUsage,
    now_utc: str,
) -> Candidate:
    document, decisive, best_index = reconstruct_staged_optimization(conn, candidate.id, result)
    new_pass = candidate.optimization_passes + 1
    enforce_campaign_limits(
        conn,
        campaign=campaign,
        usage=dataclasses.replace(usage, optimization_passes=new_pass),
        now_utc=now_utc,
    )
    with transaction(conn):
        states = conn.execute(
            "SELECT c.state,k.state,k.optimization_passes FROM campaigns c JOIN candidates k "
            "ON k.campaign_id=c.id WHERE c.id=? AND k.id=?",
            (campaign.id, candidate.id),
        ).fetchone()
        if states is None or states[0] != "ACTIVE":
            raise CampaignClosedError("staged optimization requires an active campaign")
        if (
            states[1] not in {"BACKTESTED", "OPTIMIZED"}
            or states[2] != candidate.optimization_passes
        ):
            raise IllegalTransitionError("staged optimization candidate snapshot is stale")
        result_json = result.canonical_json()
        conn.execute(
            "INSERT INTO staged_decisive_results VALUES (?,?,?,?,?,?)",
            (
                candidate.id,
                result.promotion_sha256,
                result.decisive_root_sha256,
                result_json,
                hashlib.sha256(result_json.encode()).hexdigest(),
                now_utc,
            ),
        )
        winner = json.loads(result.winner_parameters_json)
        OptimizationResultRepository(conn).insert(
            candidate_id=candidate.id,
            pass_number=new_pass,
            base_params_json=candidate.params_json,
            grid_points_json=_json(
                [
                    {
                        "index": row["ordinal"],
                        "offsets": {},
                        "params": json.loads(row["parameters_json"]),
                    }
                    for row in decisive
                ]
            ),
            grid_metrics_json=_json(decisive),
            scores_json=_json([None if row["objective"] is None else float(row["objective"])
                               for row in decisive]),
            objective_name=document["promotion_policy"]["objective_name"],
            best_index=best_index,
            best_params_json=_json(winner),
            best_score=float(decisive[best_index]["objective"]),
            evaluation_from_utc="staged-plan",
            evaluation_to_utc="staged-plan",
            passed=True,
            recorded_at_utc=now_utc,
        )
        conn.execute(
            "UPDATE candidates SET state='OPTIMIZED',optimization_passes=?,params_json=? "
            "WHERE id=?",
            (new_pass, _json(winner), candidate.id),
        )
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            from_state=states[1],
            to_state="OPTIMIZED",
            reason=f"staged-optimization:pass={new_pass}",
            occurred_at_utc=now_utc,
        )
    return dataclasses.replace(
        candidate,
        state="OPTIMIZED",
        optimization_passes=new_pass,
        params_json=_json(json.loads(result.winner_parameters_json)),
    )
