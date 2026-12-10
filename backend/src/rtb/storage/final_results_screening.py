"""Read-only projection of candidate-bound staged screening evidence."""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Any

from rtb.storage.evidence import StagedOptimizationRepository
from rtb.storage.funnel import FunnelCalibrationRepository
from rtb.storage.screening_promotion_binding import bind_promotion


def _number(value: object) -> int | float | None:
    if type(value) not in (int, float):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


class ScreeningUnverifiableError(Exception):
    """The local authority required to verify retry evidence is unavailable."""


class _ProjectionRepository(StagedOptimizationRepository):
    """Reuse the repository's validated plan for this read-only projection."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        super().__init__(conn)
        self._plans = {}

    def get_plan(self, candidate_id: int):
        if candidate_id not in self._plans:
            self._plans[candidate_id] = super().get_plan(candidate_id)
        return self._plans[candidate_id]

    def replacement_for(self, dispatch_id: str) -> str | None:
        try:
            return super().replacement_for(dispatch_id)
        except ValueError as exc:
            if (self._authority is None
                    and str(exc) == "staged abandonment recovery is not authentic"):
                raise ScreeningUnverifiableError from exc
            raise


def _profile_envelope(document):
    if "profile_plan" not in document:
        return None
    envelope = document["profile_plan"]
    if not isinstance(envelope, dict):
        raise ValueError("malformed profile plan")
    try:
        n = envelope["N"]
        if not isinstance(n, str) or not n.isdecimal() or int(n) < 1:
            raise ValueError("malformed profile size")
        if any(type(envelope[key]) is not int or envelope[key] < 1 for key in ("P", "budget")):
            raise ValueError("malformed profile counts")
        if envelope["selection"] not in ("full", "sampled"):
            raise ValueError("malformed profile selection")
        if not isinstance(envelope["baseline"], dict) or not isinstance(envelope["domains"], list):
            raise ValueError("malformed profile fields")
        for axis in envelope["domains"]:
            if (not isinstance(axis, dict) or not isinstance(axis.get("name"), str)
                    or not isinstance(axis.get("values"), list) or not axis["values"]):
                raise ValueError("malformed profile axis")
    except (KeyError, TypeError) as exc:
        raise ValueError("malformed profile plan") from exc
    return envelope


def screening_projection(conn: sqlite3.Connection, candidate_id: int) -> dict[str, Any] | None:
    """Project persisted search evidence without running or ranking the search."""
    repo = _ProjectionRepository(conn)
    record = repo.get_plan(candidate_id)
    if record is None:
        return None
    document = json.loads(record.plan_json)
    envelope = _profile_envelope(document)
    dispatches = [row for row in repo.list_dispatches(candidate_id)
                  if row.stage == "SCREENING_MODEL1_M1_OHLC"]
    if not dispatches:
        return None
    points_by_ordinal = {}
    completed_outcomes = {}
    histories = {}
    for row in dispatches:
        histories.setdefault(row.point_ordinal, []).append(row)
    for rows in histories.values():
        for previous, successor in zip(rows, rows[1:], strict=False):
            if (successor.attempt_ordinal != previous.attempt_ordinal + 1
                    or repo.outcome(previous.dispatch_id) is not None
                    or repo.replacement_for(previous.dispatch_id) != successor.dispatch_id):
                raise ValueError("staged retry lineage is incomplete")
        row = rows[-1]
        if repo.replacement_for(row.dispatch_id) is not None:
            raise ValueError("staged retry lineage has a stale latest attempt")
        saved = repo.outcome(row.dispatch_id)
        outcome = json.loads(saved[1]) if saved is not None else {}
        if not isinstance(outcome, dict):
            raise ValueError("staged screening outcome is malformed")
        measured = saved is not None and saved[0] == "PASS"
        if measured:
            completed_outcomes[row.point_ordinal] = outcome
        usable = measured and outcome.get("selectable") is True
        first_class = {"objective", "net_profit", "max_drawdown", "total_trades"}
        metrics = {key: value for key, raw in outcome.items()
                   if measured and key not in first_class
                   and (value := _number(raw)) is not None}
        points_by_ordinal[row.point_ordinal] = {
            "ordinal": row.point_ordinal,
            "parameters": json.loads(row.identity_json)["parameters"],
            "status": saved[0] if saved else None,
            "selectable": (outcome.get("selectable")
                           if type(outcome.get("selectable")) is bool else None),
            "objective": _number(outcome.get("objective")) if usable else None,
            "net_profit": _number(outcome.get("net_profit")) if measured else None,
            "max_drawdown": _number(outcome.get("max_drawdown")) if measured else None,
            "total_trades": _number(outcome.get("total_trades")) if measured else None,
            "metrics": metrics,
        }
    finalists = None
    selection = {"recorded": False}
    promotion = conn.execute(
        "SELECT plan_sha256,screening_root_sha256,policy_json,shortlist_json,"
        "promotion_sha256 FROM staged_promotions "
        "WHERE candidate_id=?", (candidate_id,),
    ).fetchone()
    if promotion is not None:
        persisted_policy = json.loads(promotion[2])
        selection = {"recorded": True, "diversity_version": persisted_policy["diversity_version"],
                     "plateau_version": persisted_policy["plateau_version"]}
        finalists = []
        if (promotion[0] != record.plan_sha256
                or hashlib.sha256(promotion[3].encode()).hexdigest() != promotion[4]):
            raise ValueError("staged promotion digest or plan binding is inconsistent")
        try:
            frozen_selection = conn.execute(
                "SELECT promotion_sha256 FROM staged_selection_results WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
            if frozen_selection is not None and frozen_selection[0] != promotion[4]:
                raise ValueError("selection promotion differs")
            finalists = bind_promotion(document, promotion, points_by_ordinal, completed_outcomes)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            finalists = None
    calibration = FunnelCalibrationRepository(conn)
    revalidation = [] if finalists is not None else None
    for finalist in finalists or []:
        position = finalist["shortlist_position"]
        attempt = calibration.get_attempt(candidate_id, position)
        if attempt is not None:
            try:
                matches = (attempt.model1_ordinal == finalist["ordinal"]
                           and json.loads(attempt.parameters_json) == finalist["parameters"])
            except (ValueError, TypeError):
                matches = False
            if not matches:
                revalidation.append({"shortlist_position": position, "available": False,
                                     "reason": "finalist_identity_conflict"})
                continue
            try:
                promoted = json.loads(promotion[3])["shortlist"][position - 1]
                quantum = Decimal(persisted_policy["quantum"])
                objective = Decimal(str(points_by_ordinal[finalist["ordinal"]]["objective"]))
                quantized = objective.quantize(quantum, rounding=ROUND_HALF_EVEN)
                professional = conn.execute(
                    "SELECT candidate_id,stage,shortlist_position,state,identity_json,"
                    "receipt_json,receipt_sha256 FROM professional_stage_attempts "
                    "WHERE attempt_id=?",
                    (attempt.professional_attempt_id,),
                ).fetchone()
                identity = json.loads(professional[4]) if professional else {}
                receipt_json = professional[5] if professional else None
                valid = (
                    quantized.is_finite() and Decimal(promoted["quantized_objective"]) == quantized
                    and attempt.model1_objective == float(quantized)
                    and professional is not None
                    and professional[0] == candidate_id
                    and professional[1] == "winner-revalidation"
                    and professional[2] == position and professional[3] == "COMMITTED"
                    and identity.get("model") == 4
                    and json.loads(identity["requested_parameters_json"]) == finalist["parameters"]
                    and isinstance(receipt_json, str)
                    and professional[6] == attempt.receipt_sha256
                    and hashlib.sha256(receipt_json.encode()).hexdigest() == attempt.receipt_sha256
                )
            except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, InvalidOperation):
                valid = False
            if not valid:
                revalidation.append({"shortlist_position": position, "available": False,
                                     "reason": "revalidation_evidence_conflict"})
                continue
            revalidation.append({"shortlist_position": position,
                                 "model1_objective": _number(attempt.model1_objective),
                                 "model4_objective": _number(attempt.model4_objective),
                                 "verdict": attempt.verdict})
    policy = document.get("promotion_policy", {})
    points = list(points_by_ordinal.values())
    if envelope:
        axes_source = "profile_plan"
        axes = [{"name": axis["name"], "values": axis["values"]}
                for axis in envelope["domains"] if len(axis["values"]) > 1]
    else:
        bounds = policy.get("normalization_bounds")
        axes_source = "policy_bounds" if bounds else "observed"
        names = list(bounds) if bounds else list(dict.fromkeys(
            name for point in points for name in point["parameters"]
        ))
        axes = []
        for name in names:
            values = []
            for point in points:
                params = point["parameters"]
                if name in params and params[name] not in values:
                    values.append(params[name])
            if bounds or len(values) > 1:
                axes.append({"name": name, "values": values})
    return {
        "plan": {
            "possible_combinations": int(envelope["N"]) if envelope else None,
            "planned_points": envelope["P"] if envelope else None,
            "selection": envelope["selection"] if envelope else None,
            "budget": envelope["budget"] if envelope else None,
            "minimum_trades_per_point": document.get("minimum_trades_per_point"),
            "objective_name": policy.get("objective_name"),
            "axes": axes,
            "axes_source": axes_source,
            "baseline_ordinal": next(
                (point["ordinal"] for point in points
                 if envelope is not None and point["parameters"] == envelope["baseline"]),
                None,
            ),
        },
        "points": points,
        "selection": selection,
        "finalists": finalists,
        "revalidation": revalidation,
    }
