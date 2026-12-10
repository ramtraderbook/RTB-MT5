"""Read-only evidence projection for the standalone final-results report.

This module reads only candidate-bound rows and never treats
``candidates.params_json`` as selected-run provenance.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import sqlite3
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path
from typing import Any

from rtb.analytics import AnalyticsError, return_to_max_drawdown
from rtb.backtest_snapshot_contract import RunRole
from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
from rtb.final_results_sources import FinalResultsSource
from rtb.reports_root import validate_monte_carlo_distribution
from rtb.storage.backtest_snapshots import (
    SnapshotAssociation,
    absent_summary_payload,
    snapshot_projection,
)
from rtb.storage.evaluation_read_model import (
    FinalEvaluation,
    get_final_evaluation,
    list_final_evaluations,
)
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.storage.final_results_artifacts import (
    archived_run_detail,
    archived_selected_report,
    historical_report,
    opened_operation_count,
    run_scalar_detail,
)
from rtb.storage.final_results_evidence import (
    authenticate_final_oos_binding,
    authenticate_receipt_row,
    canonical_raw_metrics,
    exact_sha256_matches,
    final_balance,
    provenance,
    receipt_authentication,
)
from rtb.storage.final_results_screening import ScreeningUnverifiableError, screening_projection
from rtb.storage.schema import latest_version
from rtb.storage.trade_metrics import read_trade_metrics
from rtb.trade_ledger import trade_ledger


def _json(value: object) -> Any:
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, (dict, list)) else None


def _json_field(value: object, *, label: str) -> dict[str, Any]:
    parsed = _json(value)
    if parsed is None:
        return {
            "available": False,
            "value": None,
            "unavailable_reason": f"persisted {label} JSON is malformed or unavailable",
        }
    return {"available": True, "value": parsed, "unavailable_reason": None}


def _metric(value: object) -> float | int | None:
    """Keep invalid persisted numerical values unavailable rather than plausible."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return value if float("-inf") < float(value) < float("inf") else None


def _series(conn: sqlite3.Connection, backtest_id: int) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT time_utc,balance FROM deals WHERE backtest_id=? AND balance IS NOT NULL "
        "ORDER BY seq",
        (backtest_id,),
    ).fetchall()
    opening = conn.execute(
        "SELECT opening_balance,opening_balance_at_utc FROM backtest_openings WHERE backtest_id=?",
        (backtest_id,),
    ).fetchone()
    return _balance_series(rows, opening)


def _balance_series(rows: Any, opening: Any) -> dict[str, Any]:
    """Shared realized-balance projection for database and verified native artifacts."""
    samples: list[dict[str, Any]] = []
    peak: float | None = None
    if opening is not None:
        opening_balance = float(opening[0])
        samples.append(
            {"time_utc": str(opening[1]), "balance": opening_balance, "drawdown": 0.0}
        )
        peak = opening_balance
    for time_utc, balance in rows:
        value = float(balance)
        peak = value if peak is None else max(peak, value)
        samples.append({"time_utc": str(time_utc), "balance": value, "drawdown": value - peak})
    return {
        "kind": "realized_balance",
        "clock": "broker_server_naive_unknown_offset",
        "samples": samples,
        "available": bool(samples),
        "unavailable_reason": None if samples else "persisted balance samples are unavailable",
    }


def _unavailable_run(label: str, attempt: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "label": label,
        "available": False,
        "unavailable_reason": "bound backtest is unavailable",
        "balance": {
            "kind": "realized_balance",
            "samples": [],
            "available": False,
            "unavailable_reason": "persisted balance samples are unavailable",
        },
        "attempt": attempt,
    }


def _run(
    conn: sqlite3.Connection,
    backtest_id: int | None,
    *,
    label: str,
    attempt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if backtest_id is None:
        return _unavailable_run(label, attempt)
    row = conn.execute(
        "SELECT id,symbol,timeframe,ingested_at_utc,total_net_profit,gross_profit,gross_loss,"
        "profit_factor,max_drawdown,max_drawdown_percent,total_trades,expected_payoff "
        "FROM backtests WHERE id=?",
        (backtest_id,),
    ).fetchone()
    if row is None:
        return _unavailable_run(label, attempt)
    series = _series(conn, int(row[0]))
    net_profit, max_drawdown = _metric(row[4]), _metric(row[8])
    try:
        return_to_drawdown = (
            return_to_max_drawdown(net_profit=net_profit, max_drawdown=max_drawdown)
            if net_profit is not None and max_drawdown is not None
            else None
        )
    except (AnalyticsError, ValueError):
        return_to_drawdown = None
    balance = final_balance({"balance": series})
    return {
        "label": label,
        "available": True,
        "backtest_id": int(row[0]),
        "symbol": row[1],
        "timeframe": row[2],
        "recorded_at_utc": row[3],
        "metrics": {
            "total_net_profit": net_profit,
            "gross_profit": _metric(row[5]),
            "gross_loss": _metric(row[6]),
            "profit_factor": _metric(row[7]),
            "return_to_max_drawdown": return_to_drawdown,
            "max_drawdown": max_drawdown,
            "max_drawdown_percent": _metric(row[9]),
            "total_trades": _metric(row[10]),
            "expected_payoff": _metric(row[11]),
            "final_balance": balance["value"],
        },
        "balance": series,
        "capital": _capital(conn, int(row[0])),
        "final_balance": balance,
        "attempt": attempt,
        "parameters": _attempt_parameters(attempt),
        "profile": _attempt_profile(attempt),
    }


def _capital(conn: sqlite3.Connection, backtest_id: int) -> dict[str, Any]:
    opening = conn.execute(
        "SELECT opening_balance,opening_balance_at_utc FROM backtest_openings WHERE backtest_id=?",
        (backtest_id,),
    ).fetchone()
    if opening is not None:
        return {"available": True, "initial": opening[0], "at_utc": opening[1],
                "clock": "broker_server_naive_unknown_offset"}
    first = conn.execute(
        "SELECT balance,time_utc FROM deals WHERE backtest_id=? AND balance IS NOT NULL "
        "ORDER BY seq LIMIT 1",
        (backtest_id,),
    ).fetchone()
    return (
        {"available": True, "initial": first[0], "at_utc": first[1], "derived": True,
         "clock": "broker_server_naive_unknown_offset"}
        if first is not None
        else {"available": False, "unavailable_reason": "persisted opening balance is unavailable"}
    )


def _attempt_parameters(attempt: dict[str, Any] | None) -> dict[str, Any]:
    identity = (attempt or {}).get("identity")
    requested = identity.get("requested_parameters_json") if isinstance(identity, dict) else None
    values = _json(requested)
    if not isinstance(values, dict):
        return {"available": False, "unavailable_reason": "selected-run parameters are unavailable"}
    return {
        "available": True,
        "values": values,
        "source": "canonical_requested_parameters",
    }


def _receipt_context(
    receipt_json: object,
    *,
    candidate_id: str,
    campaign_id: str,
    attempt_identity: dict[str, Any] | None,
    receipt_sha256: str | None = None,
    selected_parameters_json: str | None = None,
) -> dict[str, Any]:
    if not isinstance(receipt_json, str):
        return {"available": False, "reason": "authenticated execution receipt is unavailable"}
    try:
        snapshot = ExecutionReceiptSnapshot.from_json(receipt_json)
        receipt = _json(receipt_json)
        reservation = _json(snapshot.reservation_identity_json or "")
        observed = receipt["post_run_evidence"]
        authentication = receipt_authentication(reservation)
        row_authentication = authenticate_receipt_row(
            snapshot, receipt_sha256, attempt_identity
        )
        if (
            not isinstance(receipt, dict)
            or not isinstance(reservation, dict)
            or not authentication["available"]
            or not row_authentication["available"]
        ):
            raise ValueError("receipt identity is unavailable")
        if (
            reservation["candidate_id"] != candidate_id
            or reservation.get("campaign_id") != campaign_id
        ):
            raise ValueError("receipt candidate/campaign binding differs")
        if reservation["model"] != 4 or observed["model"] != 4:
            raise ValueError("receipt is not observed Model4 evidence")
        identity = attempt_identity or {}
        expected = {
            "candidate_id": reservation["candidate_id"],
            "campaign_id": reservation["campaign_id"],
            "requested_parameters_json": reservation["requested_parameters_json"],
            "requested_window_from_utc": reservation["requested_window_from_utc"],
            "requested_window_to_utc": reservation["requested_window_to_utc"],
            "requested_profile_sha256": reservation["requested_profile_sha256"],
            "requested_period": reservation["requested_period"],
        }
        if "code_sha256" in reservation:
            expected["code_sha256"] = reservation["code_sha256"]
        if not isinstance(identity, dict) or set(expected) - set(identity):
            raise ValueError("attempt identity is incomplete")
        for key, value in expected.items():
            if identity[key] != value:
                raise ValueError("attempt identity differs from receipt")
        if identity.get("model") != 4:
            raise ValueError("attempt identity is not Model4")
        if (
            selected_parameters_json is not None
            and reservation["requested_parameters_json"] != selected_parameters_json
        ):
            raise ValueError("receipt parameters differ from selected calibration")
        return {
            "available": True,
            "model": "M4",
            "authentication": row_authentication,
            "requested_parameters": _json(reservation["requested_parameters_json"]),
            "requested_parameters_json": reservation["requested_parameters_json"],
            "effective_parameters": _json(observed["effective_parameters_json"]),
            "report_sha256": receipt.get("report_sha256"),
            "requested_window": {
                "from_utc": reservation["requested_window_from_utc"],
                "to_utc": reservation["requested_window_to_utc"],
            },
            "effective_window": {
                "from_utc": observed["actual_window_from_utc"],
                "to_utc": observed["actual_window_to_utc"],
            },
            "capital": receipt["effective"]["deposit"],
            "profile_sha256": reservation["requested_profile_sha256"],
            "code_sha256": reservation.get("code_sha256"),
        }
    except (KeyError, TypeError, ValueError):
        return {
            "available": False,
            "reason": "authenticated Model4 receipt binding is unavailable",
            "authentication": provenance(
                "unavailable", "authenticated Model4 receipt binding is unavailable"
            ),
        }


def _attempt_profile(attempt: dict[str, Any] | None) -> dict[str, Any]:
    identity = (attempt or {}).get("identity")
    if not isinstance(identity, dict):
        return {"available": False, "unavailable_reason": "tester profile evidence is unavailable"}
    profile = identity.get("profile") or identity.get("execution_profile")
    return (
        {"available": True, "evidence": profile}
        if isinstance(profile, dict)
        else {"available": False, "unavailable_reason": "tester profile evidence is unavailable"}
    )


_DESIGN_BEHAVIOR_FIELDS = (
    "entry_description", "exit_description", "risk", "execution",
    "required_capabilities", "parameters", "assumptions", "acceptance_examples",
)


def _design_field(design: dict[str, Any], field: str) -> dict[str, Any]:
    behavior = design.get("behavior")
    signals = design.get("signals")
    containers = tuple(
        container for container in (behavior, signals, design)
        if isinstance(container, dict)
    )
    for container in containers:
        if field in container:
            return {"available": True, "value": container[field], "unavailable_reason": None}
    return {
        "available": False,
        "value": None,
        "unavailable_reason": f"persisted design has no {field}",
    }


def _design(conn: sqlite3.Connection, candidate_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT design_id,design_json,status,code_sha256,created_at_utc,finalized_at_utc "
        "FROM strategy_designs WHERE candidate_id=("
        "SELECT id FROM candidates WHERE candidate_id=?)",
        (candidate_id,),
    ).fetchone()
    if row is None:
        return {
            "available": False,
            "unavailable_reason": "candidate-bound strategy design is unavailable",
        }
    design = _json(row[1])
    design_object = design if isinstance(design, dict) else {}
    return {
        "available": True,
        "design_id": row[0],
        "status": row[2],
        "code_sha256": row[3],
        "created_at_utc": row[4],
        "finalized_at_utc": row[5],
        "design": design,
        "raw_design": _json_field(row[1], label="strategy design"),
        "behavior": {
            field: _design_field(design_object, field) for field in _DESIGN_BEHAVIOR_FIELDS
        },
        "source_provenance": "persisted_strategy_design",
    }


def _selected_revalidation(conn: sqlite3.Connection, candidate_db_id: int, artifact_root: Path | None = None) -> dict[str, Any]:
    """Project selected context only; its stage curve has no attempt FK."""
    candidate_row = conn.execute(
        "SELECT c.candidate_id,c.campaign_id,ca.campaign_id FROM candidates c JOIN campaigns ca "
        "ON ca.id=c.campaign_id WHERE c.id=?", (candidate_db_id,),
    ).fetchone()
    stage = conn.execute(
        "SELECT backtest_id,inputs_json FROM candidate_backtests WHERE candidate_id=? AND stage='winner-revalidation'",
        (candidate_db_id,),
    ).fetchone()
    calibration = conn.execute(
        "SELECT campaign_id,outcome,selected_shortlist_position,selected_parameters_json "
        "FROM funnel_calibration_results WHERE candidate_id=?", (candidate_db_id,),
    ).fetchone()
    run = _run(conn, int(stage[0]) if stage else None, label="IS revalidado")
    # Stage provenance survives a missing extension, but needs its persisted binding.
    run["stage"] = "winner-revalidation" if stage is not None else None
    run["curve_attempt_binding_available"] = False
    run["curve_attempt_binding_limitation"] = (
        "the schema does not bind winner-revalidation candidate_backtests evidence to a professional attempt"
    )
    unavailable = "selected Model4 revalidation authentication is unavailable"
    if (
        candidate_row is None
        or calibration is None
        or calibration[0] != candidate_row[1]
        or calibration[1] not in {"FIRST_PASS", "SECOND_PASS"}
    ):
        run["receipt_context"] = {"available": False, "reason": unavailable}
        run["authentication"] = provenance("recorded_only", unavailable)
        return run
    position, parameters = calibration[2], calibration[3]
    if not isinstance(position, int) or not isinstance(parameters, str) or not isinstance(_json(parameters), dict):
        run["receipt_context"] = {"available": False, "reason": unavailable}
        run["authentication"] = provenance("recorded_only", unavailable)
        return run
    rows = conn.execute(
        "SELECT attempt_id,ordinal,verdict,state,dispatched_at_utc,committed_at_utc,identity_json,receipt_json,receipt_sha256,outcome_json "
        "FROM professional_stage_attempts WHERE candidate_id=? AND stage='winner-revalidation' "
        "AND shortlist_position=? AND retry_ordinal>0 AND retry_ordinal=(SELECT MAX(retry_ordinal) "
        "FROM professional_stage_attempts WHERE candidate_id=? AND stage='winner-revalidation' "
        "AND shortlist_position=? AND retry_ordinal>0)",
        (candidate_db_id, position, candidate_db_id, position),
    ).fetchall()
    if len(rows) != 1:
        run["receipt_context"] = {"available": False, "reason": unavailable}
        run["authentication"] = provenance("recorded_only", unavailable)
        return run
    row = rows[0]
    attempt = {"attempt_id": row[0], "ordinal": row[1], "verdict": row[2], "state": row[3],
               "dispatched_at_utc": row[4], "committed_at_utc": row[5],
               "identity": _json(row[6]), "receipt": _json(row[7]), "receipt_sha256": row[8], "outcome": _json(row[9])}
    run["attempt"] = attempt
    context = _receipt_context(row[7], candidate_id=str(candidate_row[0]),
        campaign_id=str(candidate_row[2]), attempt_identity=attempt["identity"],
        receipt_sha256=attempt["receipt_sha256"], selected_parameters_json=parameters)
    if row[2] != "PASS" or row[3] != "COMMITTED":
        context = {"available": False, "reason": unavailable}
    run["receipt_context"] = context
    run["authentication"] = context.get("authentication", provenance("recorded_only", unavailable))
    if context.get("available"):
        design = conn.execute("SELECT code_sha256,design_json FROM strategy_designs WHERE candidate_id=?", (candidate_db_id,)).fetchone()
        if design is None or design[0] != context.get("code_sha256"):
            return run
        expected_inputs = {
            "attempt_id": attempt["attempt_id"], "parameters_json": context["requested_parameters_json"],
            "receipt_sha256": attempt["receipt_sha256"], "report_sha256": context["report_sha256"],
            "requested_window_from_utc": context["requested_window"]["from_utc"],
            "requested_window_to_utc": context["requested_window"]["to_utc"],
            "observed_window_from_utc": context["effective_window"]["from_utc"],
            "observed_window_to_utc": context["effective_window"]["to_utc"],
        }
        inputs = _json(stage[1]) if stage else None
        bound = isinstance(inputs, dict) and all(inputs.get(key) == value for key, value in expected_inputs.items())
        outcome = attempt.get("outcome") or {}
        if bound:
            bound = (run["metrics"]["total_net_profit"] == outcome.get("net_profit") and run["metrics"]["total_trades"] == outcome.get("total_trades"))
        if not run["available"]:
            market = (_json(design[1]) or {}).get("market", {})
            report = archived_selected_report(artifact_root, attempt, context, outcome, symbol=market.get("symbol", ""))
            if report is not None:
                opening = (report.opening_balance, report.opening_balance_at.isoformat()) if report.opening_balance is not None and report.opening_balance_at else None
                series = _balance_series([(deal.time.isoformat(), deal.balance) for deal in report.deals], opening)
                metrics = asdict(report.metrics)
                try:
                    metrics["return_to_max_drawdown"] = return_to_max_drawdown(
                        net_profit=metrics["total_net_profit"],
                        max_drawdown=metrics["max_drawdown"],
                    )
                except (AnalyticsError, ValueError):
                    metrics["return_to_max_drawdown"] = None
                metrics["final_balance"] = final_balance({"balance": series})["value"]
                run.update(available=True, backtest_id=None, balance=series, metrics=metrics, capital={"available": opening is not None, "initial": report.opening_balance, "at_utc": opening[1] if opening else None, "clock": "broker_server_naive_unknown_offset"}, artifact_provenance={"kind": "receipt_hash_bound_native_archive", "sha256": context["report_sha256"]})
                run["archive_detail"] = {
                    **archived_run_detail(report, metrics), "source": "receipt_hash_bound_native_archive",
                    "role": RunRole.SELECTED_IS.value, "attempt_id": attempt["attempt_id"],
                    "report_sha256": context["report_sha256"],
                }
                run.pop("unavailable_reason", None)
                bound = True
        if bound:
            run["curve_attempt_binding_available"] = True
            run["curve_attempt_binding_limitation"] = None
            run["curve_authentication"] = provenance("authenticated", "selected curve matches explicit attempt, receipt and report evidence")
            run["model"] = "M4"
            run["parameters"] = {"available": True, "values": context["effective_parameters"], "source": "authenticated_effective_parameters"}

    return run


def _stage_run(
    conn: sqlite3.Connection, candidate_id: int, stage: str, label: str, model: str
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT backtest_id,recorded_at_utc FROM candidate_backtests "
        "WHERE candidate_id=? AND stage=?",
        (candidate_id, stage),
    ).fetchone()
    run = _run(conn, int(row[0]) if row else None, label=label)
    run["stage"] = stage
    run["model"] = model
    run["stage_recorded_at_utc"] = row[1] if row else None
    return run


def _monte_carlo_distribution(result_json: object) -> dict[str, Any]:
    """The stored T4.2 distribution, read as stored and never recomputed.

    `not_recorded` for a result written before the distribution existed;
    `malformed` when a declared one fails its contract, so a corrupted value
    is named rather than partly displayed.
    """
    try:
        payload = json.loads(str(result_json))
    except (TypeError, ValueError):
        return {"status": "malformed", "value": None}
    if not isinstance(payload, dict) or "distribution" not in payload:
        return {"status": "not_recorded", "value": None}
    try:
        return {"status": "recorded",
                "value": validate_monte_carlo_distribution(payload["distribution"])}
    except ValueError:
        return {"status": "malformed", "value": None}


def _pinned_risk_policy(conn: sqlite3.Connection, candidate_id: int) -> dict[str, Any]:
    """The campaign's frozen Monte Carlo risk policy, as pinned (never defaulted)."""
    row = conn.execute(
        "SELECT p.monte_carlo_json FROM candidates AS c "
        "JOIN campaign_robustness_configs AS p ON p.campaign_id = c.campaign_id "
        "WHERE c.id = ?",
        (candidate_id,),
    ).fetchone()
    if row is None:
        return {"status": "not_recorded", "value": None}
    try:
        pinned = json.loads(row[0])
    except (TypeError, ValueError):
        return {"status": "malformed", "value": None}
    if not isinstance(pinned, dict):
        return {"status": "malformed", "value": None}
    if "risk_policy" not in pinned:
        return {"status": "not_declared", "value": None}
    policy = pinned["risk_policy"]
    if not isinstance(policy, dict):
        return {"status": "malformed", "value": None}
    return {"status": "declared", "value": policy}


def _journey(
    conn: sqlite3.Connection,
    candidate_id: int,
    *,
    selected: dict[str, Any] | None = None,
    final: dict[str, Any] | None = None,
    include_screening: bool = True,
) -> list[dict[str, Any]]:
    optimization = conn.execute(
        "SELECT pass_number,base_params_json,grid_points_json,grid_metrics_json,scores_json,"
        "objective_name,best_index,best_params_json,best_score,evaluation_from_utc,evaluation_to_utc,"
        "passed,recorded_at_utc FROM optimization_results WHERE candidate_id=? "
        "ORDER BY pass_number",
        (candidate_id,),
    ).fetchall()
    sensitivity = conn.execute(
        "SELECT base_params_json,grid_points_json,grid_metrics_json,robust_point_fraction,"
        "baseline_net_profit,evaluation_from_utc,evaluation_to_utc,passed,recorded_at_utc "
        "FROM sensitivity_results WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    walk = conn.execute(
        "SELECT fold_windows_json,fold_metrics_json,profitable_fold_fraction,max_fold_profit_share,"
        "passed,recorded_at_utc,provenance_json,provenance_sha256 "
        "FROM walk_forward_results WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    monte = conn.execute(
        "SELECT backtest_id,result_json,real_max_drawdown,passed,recorded_at_utc "
        "FROM monte_carlo_results WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    attempts = conn.execute(
        "SELECT attempt_id,stage,ordinal,verdict,state,dispatched_at_utc,committed_at_utc,"
        "identity_json,receipt_json,receipt_sha256,shortlist_position,retry_ordinal "
        "FROM professional_stage_attempts WHERE candidate_id=? ORDER BY stage,ordinal",
        (candidate_id,),
    ).fetchall()
    passes = [
        {
            "pass_number": r[0],
            "base_params_json": _json_field(r[1], label="optimization base parameters"),
            "grid_points_json": _json_field(r[2], label="optimization grid points"),
            "grid_metrics_json": _json_field(r[3], label="optimization grid metrics"),
            "scores_json": _json_field(r[4], label="optimization scores"),
            "objective_name": r[5], "best_index": r[6],
            "best_params_json": _json_field(r[7], label="optimization best parameters"),
            "best_score": _metric(r[8]),
            "evaluation_window": {"from_utc": r[9], "to_utc": r[10]},
            "passed": bool(r[11]), "recorded_at_utc": r[12],
        }
        for r in optimization
    ]
    attempt_rows = []
    for r in attempts:
        authentication = provenance("unavailable", "execution receipt is unavailable")
        if isinstance(r[7], str) and isinstance(r[8], str):
            try:
                authentication = authenticate_receipt_row(
                    ExecutionReceiptSnapshot.from_json(r[8]), r[9], _json(r[7])
                )
            except (TypeError, ValueError, json.JSONDecodeError):
                authentication = provenance("unavailable", "execution receipt is malformed")
        attempt_rows.append({
            "attempt_id": r[0], "stage": r[1], "ordinal": r[2], "verdict": r[3],
            "state": r[4], "dispatched_at_utc": r[5], "committed_at_utc": r[6],
            "shortlist_position": r[10], "retry_ordinal": r[11],
            "receipt_authentication": authentication,
        })
    true_row = conn.execute("SELECT mode,result_json,verdict,recorded_at_utc FROM true_walk_forward_results WHERE candidate_id=?", (candidate_id,)).fetchone()
    true_wfo = true_row is not None
    try:
        screening = screening_projection(conn, candidate_id) if include_screening else None
    except ScreeningUnverifiableError:
        screening = {"available": False, "unavailable_reason": "staged screening evidence is unverifiable"}
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError, AttributeError):
        screening = {"available": False, "unavailable_reason": "staged screening evidence is corrupt"}
    try:
        search_cost = StagedOptimizationRepository(conn).funnel_search_cost(candidate_id)
        if search_cost.get("trial_count") is None:
            search_cost = None
    except sqlite3.OperationalError as exc:
        if "no such table:" not in str(exc):
            raise
        search_cost = None
    return [
        {"key": "exploratory_is_m1", "label": "IS exploratorio M1", "kind": "run",
         "evidence": _stage_run(conn, candidate_id, "in-sample", "IS exploratorio M1", "M1")},
        {"key": "optimization", "label": "Optimización", "kind": "optimization",
         "available": bool(optimization) or (screening is not None and screening.get("available", True)), "passes": passes,
         "funnel_search_cost": search_cost,
         **({"screening": screening} if screening is not None else {})},
        {"key": "sensitivity", "label": "Sensibilidad", "kind": "robustness",
         "available": sensitivity is not None,
         "base_params_json": _json_field(sensitivity[0], label="sensitivity base parameters") if sensitivity else _json_field(None, label="sensitivity base parameters"),
         "grid_points_json": _json_field(sensitivity[1], label="sensitivity grid points") if sensitivity else _json_field(None, label="sensitivity grid points"),
         "grid_metrics_json": _json_field(sensitivity[2], label="sensitivity grid metrics") if sensitivity else _json_field(None, label="sensitivity grid metrics"),
         "robust_point_fraction": _metric(sensitivity[3]) if sensitivity else None,
         "baseline_net_profit": _metric(sensitivity[4]) if sensitivity else None,
         "evaluation_window": {"from_utc": sensitivity[5], "to_utc": sensitivity[6]} if sensitivity else None,
         "passed": bool(sensitivity[7]) if sensitivity else None,
         "recorded_at_utc": sensitivity[8] if sensitivity else None,
         "unavailable_reason": None if sensitivity else "sensitivity evidence is unavailable"},
        {"key": "classic_walk_forward", "label": "Walk-forward clásico", "kind": "robustness",
         "available": walk is not None,
         "fold_windows_json": _json_field(walk[0], label="walk-forward fold windows") if walk else _json_field(None, label="walk-forward fold windows"),
         "fold_metrics_json": _json_field(walk[1], label="walk-forward fold metrics") if walk else _json_field(None, label="walk-forward fold metrics"),
         "profitable_fold_fraction": _metric(walk[2]) if walk else None,
         "max_fold_profit_share": _metric(walk[3]) if walk else None,
         "passed": bool(walk[4]) if walk else None, "recorded_at_utc": walk[5] if walk else None,
         "provenance_json": _json_field(walk[6], label="walk-forward provenance") if walk else _json_field(None, label="walk-forward provenance"),
         "provenance_sha256": walk[7] if walk else None,
         "provenance_authentication": provenance("recorded_only", "provenance digest is recorded metadata and is not authenticated here"),
         "unavailable_reason": None if walk else "classic walk-forward evidence is unavailable"},
        {"key": "monte_carlo", "label": "Monte Carlo", "kind": "robustness",
         "available": monte is not None, "backtest_id": monte[0] if monte else None,
         "result_json": _json_field(monte[1], label="Monte Carlo result") if monte else _json_field(None, label="Monte Carlo result"),
         "real_max_drawdown": _metric(monte[2]) if monte else None,
         "passed": bool(monte[3]) if monte else None,
         "recorded_at_utc": monte[4] if monte else None,
         "distribution": _monte_carlo_distribution(monte[1]) if monte else None,
         "risk_policy": _pinned_risk_policy(conn, candidate_id) if monte else None,
         "unavailable_reason": None if monte else "Monte Carlo evidence is unavailable"},
        {"key": "true_walk_forward", "label": "Walk-forward verdadero", "kind": "attempts",
         "available": true_wfo,
         "mode": true_row[0] if true_row else None,
         "result_json": _json_field(true_row[1], label="true walk-forward") if true_row else None,
         "passed": true_row[2] == "PASS" if true_row else None,
         "recorded_at_utc": true_row[3] if true_row else None,
         "unavailable_reason": None if true_wfo else "true walk-forward was not persisted"},
        {"key": "selected_model4_is", "label": "IS revalidado", "kind": "run",
         "evidence": selected if selected is not None else _selected_revalidation(conn, candidate_id)},
        {"key": "final_oos_m4", "label": "OOS final", "kind": "run", "selected": True,
         "evidence": final},
        {"key": "professional_attempts", "label": "Intentos profesionales registrados", "kind": "attempts",
         "attempts": attempt_rows},
    ]


def _recorded_summary(item: FinalEvaluation) -> dict[str, Any]:
    """Expose final-evaluation facts without representing them as run evidence."""
    return {
        "verdict": item.verdict,
        "completion": item.completion,
        "evidence_integrity": item.evidence_integrity,
        "recorded_at_utc": item.final_oos_recorded_at_utc,
        "metrics": {
            "total_net_profit": item.total_net_profit,
            "return_to_max_drawdown": item.return_to_max_drawdown,
            "max_drawdown": item.max_drawdown,
            "max_drawdown_percent": item.max_drawdown_percent,
            "profit_factor": item.profit_factor,
            "total_trades": item.total_trades,
        },
    }


def _initial_is_snapshot_detail(
    conn: sqlite3.Connection, run: dict[str, Any], *, candidate_db_id: int
) -> dict[str, Any]:
    """The retained extension of the INITIAL in-sample run, or an explicit absence.

    SELECT-only and additive: a run persisted before the extension existed (or
    whose candidate stage binding is absent) reports the absence instead of a
    synthesized or backfilled payload. Nothing here migrates, ingests, rebuilds or
    launches anything, so the API read path stays pure.

    The scope is DECLARED from this reader's own authoritative facts, never from the
    retained payload: the candidate comes from the NUMERIC candidate row reference,
    the run identity from that run's immutable persisted `run_hash`, and the role,
    stage and no-attempt sentinel from the stage binding this reader resolved. One
    canonical run may also carry a selected-IS or final-OOS extension, and -- because
    the run identity covers only binding, metrics and deals -- two candidates may
    legitimately be bound to the SAME run, so a foreign row (or another candidate's
    row) must never stand in for this candidate's extension.
    """
    backtest_id = run.get("backtest_id")
    if not isinstance(backtest_id, int):
        return {
            "available": False,
            "unavailable_reason": "no_run_is_bound_to_the_initial_in_sample_stage",
            "unavailable_detail": "candidate_stage_binding_is_absent",
            "identity": None,
            "evidence": None,
            "context": None,
            "groups": [],
            "panels": [],
            "summary": absent_summary_payload(),
            "notes": [],
        }
    candidate = conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_db_id,)
    ).fetchone()
    if candidate is None:
        return {
            "available": False,
            "unavailable_reason": "no_candidate_row_for_this_read",
            "unavailable_detail": "candidate_row_is_absent",
            "identity": None,
            "evidence": None,
            "context": None,
            "groups": [],
            "panels": [],
            "summary": absent_summary_payload(),
            "notes": [],
        }
    expected_run = conn.execute(
        "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
    ).fetchone()
    stage = run.get("stage")
    return snapshot_projection(
        conn,
        backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS,
            stage=stage if isinstance(stage, str) and stage else None,
            candidate_id=str(candidate[0]),
            run_identity=str(expected_run[0]) if expected_run is not None else None,
        ),
    )


def _professional_role_snapshot_detail(
    conn: sqlite3.Connection,
    run: dict[str, Any],
    *,
    candidate_db_id: int,
    role: RunRole,
    stage: str,
    attempt_id: str | None,
) -> dict[str, Any]:
    """The retained extension of ONE authenticated professional run, or absence.

    SELECT-only and additive, exactly like the initial-IS reader above: nothing here
    migrates, ingests, rebuilds or re-derives a value, so a GET stays pure whether
    the extension exists, is absent, is malformed or was written by an unsupported
    version.

    EVERY scoping fact is DECLARED by this reader's own authorities -- the numeric
    candidate row, that run's immutable persisted `run_hash`, the stage the candidate
    binding records, and the attempt identity the authenticated receipt chain
    already resolved. The role is the CALLER's, never inferred from the payload: one
    candidate can hold an initial-IS, a selected-IS and a final-OOS extension at
    once, and one canonical run can be shared by two candidates, so a row that
    merely sorts first is never an answer.

    `attempt_id` is the authenticated attempt or `None`, and `None` here is a
    REFUSAL to answer rather than a wildcard -- an unauthenticated, legacy or
    fallback result must not be upgraded into retained professional evidence, and a
    no-attempt association belongs to the initial role alone.
    """
    backtest_id = run.get("backtest_id")
    if not isinstance(backtest_id, int) or not isinstance(attempt_id, str) or not attempt_id:
        return {
            "available": False,
            "unavailable_reason": "no_authenticated_attempt_binding_for_this_role",
            "unavailable_detail": "authenticated_professional_source_is_unresolved",
            "identity": None,
            "evidence": None,
            "context": None,
            "groups": [],
            "panels": [],
            "summary": absent_summary_payload(),
            "notes": [],
        }
    candidate = conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_db_id,)
    ).fetchone()
    expected_run = conn.execute(
        "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
    ).fetchone()
    if candidate is None or expected_run is None:
        return {
            "available": False,
            "unavailable_reason": "no_run_or_candidate_row_for_this_read",
            "unavailable_detail": "this_source_cannot_resolve_the_declared_association",
            "identity": None,
            "evidence": None,
            "context": None,
            "groups": [],
            "panels": [],
            "summary": absent_summary_payload(),
            "notes": [],
        }
    return snapshot_projection(
        conn,
        backtest_id,
        association=SnapshotAssociation(
            role=role,
            stage=stage,
            attempt_identity=attempt_id,
            candidate_id=str(candidate[0]),
            run_identity=str(expected_run[0]),
        ),
    )


def _attach_role_snapshots(
    conn: sqlite3.Connection,
    *,
    candidate_db_id: int,
    exploratory_is: dict[str, Any],
    selected: dict[str, Any],
    final: dict[str, Any],
) -> None:
    """Attach the three retained extensions to the narrative's OWN three runs.

    DECLARED ONCE, on purpose. The single-candidate narrative and the role-keyed
    read model (:func:`role_snapshots`) must answer from the SAME authenticated
    resolution, whether or not a recorded final evaluation exists, so the three
    attachments live here rather than being restated at each call site. A second
    copy is how the API, the dossier and the standalone page start disagreeing
    about which run a role's extension belongs to.

    Each role is bound by the CALLER's own authorities: the numeric candidate row,
    the run this reader already authenticated, the stage the candidate binding
    records, and the attempt identity the authenticated receipt chain resolved. The
    selected/revalidated Model4 role is attached only when its explicit attempt
    binding verified, and the final OOS role only when the authenticated final
    binding chain verified -- an unauthenticated or legacy fallback result keeps
    reporting the absence and is never upgraded into a retained extension.
    """
    # The additive retained extension of the INITIAL full-window run. It is
    # attached to the exploratory entry only: the selected-IS and final-OOS
    # producers are separate and are never substituted here.
    exploratory_is["snapshot"] = _initial_is_snapshot_detail(
        conn, exploratory_is, candidate_db_id=candidate_db_id
    )
    selected_attempt = (
        selected.get("attempt") if selected.get("curve_attempt_binding_available") else None
    )
    selected["snapshot"] = _professional_role_snapshot_detail(
        conn,
        selected,
        candidate_db_id=candidate_db_id,
        role=RunRole.SELECTED_IS,
        stage="winner-revalidation",
        attempt_id=(selected_attempt or {}).get("attempt_id"),
    )
    final_attempt = (
        final.get("attempt") if final.get("receipt_context", {}).get("available") else None
    )
    final["snapshot"] = _professional_role_snapshot_detail(
        conn,
        final,
        candidate_db_id=candidate_db_id,
        role=RunRole.FINAL_OOS,
        stage="out-of-sample",
        attempt_id=(final_attempt or {}).get("attempt_id"),
    )
    # Reuse the SAME role-resolved objects, never a second latest/first query. These
    # scalars retain the original run's provenance; they do not authenticate it or
    # create a retained extension. The renderer prefers an accepted retained summary.
    for role, run in ((RunRole.INITIAL_IS, exploratory_is),
                      (RunRole.SELECTED_IS, selected), (RunRole.FINAL_OOS, final)):
        backtest_id = run.get("backtest_id")
        if run.get("available") and type(backtest_id) is int and backtest_id > 0:
            run["recorded_detail"] = {
                **run_scalar_detail(run.get("metrics", {})),
                "source": "persisted_backtest_scalars", "role": role.value,
                "backtest_id": backtest_id,
            }


def _final_oos_authentication(
    conn: sqlite3.Connection,
    *,
    candidate_db_id: int,
    candidate_public_id: str,
    campaign_id: str,
    selected_context: dict[str, Any],
    label: str = "OOS final",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The recorded final-OOS run of ONE candidate, with its binding chain verified.

    DECLARED ONCE, like :func:`_attach_role_snapshots` and for the same reason: the
    single-candidate narrative and the role-keyed read model
    (:func:`role_snapshots`) must resolve the SAME run, the SAME authenticated
    attempt and the SAME receipt context. A candidate that has COMMITTED its
    final-OOS evidence but whose completed evaluation is not projected yet
    (``get_final_evaluation`` returns ``None``) is therefore still answered from its
    own persisted evidence instead of from a fabricated absence.

    The recorded run comes first and authentication only adds a label: the exact
    ``oos_results.backtest_id`` the candidate's own campaign bound. The binding is
    then verified through :func:`authenticate_final_oos_binding`, which loads the
    local authority with ``required=False`` and never creates authority state. A
    missing binding, attempt or authority leaves ``context`` unavailable -- the
    caller reports ``recorded_only`` -- and an unknown authentication is never
    upgraded into authenticated evidence. Every association is exact (candidate,
    campaign, attempt, stage, run hash, OOS row and metrics digest); a first, latest
    or PASS-marked row is never selected as a substitute.
    """
    # Always expose the exact recorded OOS backtest first. Authentication only
    # adds a label; it never chooses a substitute run.
    oos = conn.execute(
        "SELECT id,campaign_id,candidate_id,backtest_id,metrics_json FROM oos_results "
        "WHERE candidate_id=? AND campaign_id=(SELECT campaign_id FROM candidates WHERE id=?)",
        (candidate_db_id, candidate_db_id),
    ).fetchone()
    final = _run(conn, int(oos[3]) if oos and oos[3] is not None else None, label=label)
    # The role's own PERSISTED stage is decided ONLY by the candidate's own
    # out-of-sample association, and only when it names THIS exact recorded OOS run.
    # The attempt's own native stage is `final-oos` and is never used as this label:
    # no association, or one bound to a different backtest, is UNKNOWN -- an explicit
    # `None` -- rather than a defaulted value. Resolving it HERE is what keeps the
    # before-approval and after-approval reads of this role from disagreeing.
    association = conn.execute(
        "SELECT backtest_id FROM candidate_backtests "
        "WHERE candidate_id=? AND stage='out-of-sample'",
        (candidate_db_id,),
    ).fetchone()
    final["stage"] = (
        "out-of-sample"
        if association is not None and oos is not None and association[0] == oos[3]
        else None
    )
    unavailable = "final OOS authenticated Model4 binding is unavailable"
    context: dict[str, Any] = {"available": False, "reason": unavailable}
    binding = conn.execute(
        "SELECT campaign_id,candidate_id,attempt_id,receipt_sha256,report_sha256,outcome_sha256,"
        "backtest_id,run_hash,oos_result_id,metrics_sha256,authority_sha256 FROM final_oos_bindings "
        "WHERE campaign_id=(SELECT campaign_id FROM candidates WHERE id=?) AND candidate_id=?",
        (candidate_db_id, candidate_db_id),
    ).fetchone()
    if oos is not None and binding is not None:
        binding_authentication = authenticate_final_oos_binding({
            "campaign_id": binding[0], "candidate_id": binding[1], "attempt_id": binding[2],
            "receipt_sha256": binding[3], "report_sha256": binding[4],
            "outcome_sha256": binding[5], "backtest_id": binding[6], "run_hash": binding[7],
            "oos_result_id": binding[8], "metrics_sha256": binding[9],
            "authority_sha256": binding[10],
        })
        final["binding_authority"] = {"sha256": binding[10], **binding_authentication}
        attempt_row = conn.execute(
            "SELECT attempt_id,ordinal,verdict,state,dispatched_at_utc,committed_at_utc,identity_json,"
            "outcome_json,receipt_json,receipt_sha256 FROM professional_stage_attempts "
            "WHERE attempt_id=? AND candidate_id=? AND stage='final-oos'",
            (binding[2], candidate_db_id),
        ).fetchone()
        backtest = conn.execute("SELECT run_hash FROM backtests WHERE id=?", (oos[3],)).fetchone()
        if attempt_row is not None:
            attempt = {"attempt_id": attempt_row[0], "ordinal": attempt_row[1], "verdict": attempt_row[2],
                       "state": attempt_row[3], "dispatched_at_utc": attempt_row[4], "committed_at_utc": attempt_row[5],
                       "identity": _json(attempt_row[6]), "receipt": _json(attempt_row[8]), "receipt_sha256": attempt_row[9]}
            final["attempt"] = attempt
            receipt_context = _receipt_context(attempt_row[8], candidate_id=candidate_public_id,
                campaign_id=campaign_id, attempt_identity=attempt["identity"], receipt_sha256=attempt["receipt_sha256"])
            raw_metrics = canonical_raw_metrics(oos[4])
            binding_ok = (
                binding[0] == oos[1] and binding[1] == oos[2] and binding[2] == attempt_row[0]
                and attempt_row[2] == "PASS" and attempt_row[3] == "COMMITTED"
                and binding[3] == attempt_row[9] and exact_sha256_matches(attempt_row[8], binding[3])
                and receipt_context.get("available") and binding[4] == receipt_context.get("report_sha256")
                and exact_sha256_matches(attempt_row[7], binding[5])
                and binding[6] == oos[3] and association is not None and association[0] == oos[3]
                and binding[8] == oos[0] and exact_sha256_matches(oos[4], binding[9])
                and raw_metrics is not None and backtest is not None and binding[7] == backtest[0]
                and binding_authentication["available"]
            )
            if binding_ok:
                # Final receipt must continue the authenticated selected execution.
                reservation = _json(ExecutionReceiptSnapshot.from_json(attempt_row[8]).reservation_identity_json or "")
                if (
                    isinstance(reservation, dict)
                    and selected_context.get("available")
                    and all(
                        isinstance(reservation.get(key), str)
                        and isinstance(selected_context.get(context_key), str)
                        and reservation[key] == selected_context[context_key]
                        for key, context_key in (
                            ("requested_parameters_json", "requested_parameters_json"),
                            ("requested_profile_sha256", "profile_sha256"),
                            ("code_sha256", "code_sha256"),
                        )
                    )
                ):
                    context = receipt_context
    final["model"] = "M4" if context.get("available") else None
    final["receipt_context"] = context
    final["authentication"] = context.get("authentication", provenance("recorded_only", unavailable))
    final["model_unavailable_reason"] = context.get("reason", unavailable)
    return final, context


_include_screening = ContextVar("final_results_include_screening", default=True)


def _detail(conn: sqlite3.Connection, item: FinalEvaluation, artifact_root: Path | None = None) -> dict[str, Any]:
    candidate = conn.execute(
        "SELECT id FROM candidates WHERE candidate_id=?", (item.candidate_id,)
    ).fetchone()
    assert candidate is not None
    candidate_db_id = int(candidate[0])
    selected = _selected_revalidation(conn, candidate_db_id, artifact_root)
    final, _ = _final_oos_authentication(
        conn,
        candidate_db_id=candidate_db_id,
        candidate_public_id=item.candidate_id,
        campaign_id=item.campaign_id,
        selected_context=selected.get("receipt_context", {}),
    )
    selected["authentication"] = selected.get(
        "receipt_context", {}
    ).get("authentication", provenance("recorded_only", "selected receipt is unavailable"))
    selected.setdefault("curve_authentication", provenance(
        "candidate_stage_only",
        "no explicit attempt binding was verified for this selected curve",
    ))
    journey = _journey(conn, candidate_db_id, selected=selected, final=final, include_screening=_include_screening.get())
    stopped = conn.execute(
        "SELECT reason,occurred_at_utc FROM transition_log WHERE candidate_id=? "
        "AND campaign_id=(SELECT campaign_id FROM candidates WHERE id=?) "
        "AND from_state='OPTIMIZED' AND to_state='CANDIDATE_REJECTED' AND reason='oos:failed' "
        "ORDER BY id DESC LIMIT 1", (candidate_db_id, candidate_db_id),
    ).fetchone()
    if stopped:
        for stage in journey:
            if stage["key"] in {"sensitivity", "classic_walk_forward", "monte_carlo"} and not stage.get("available"):
                stage["absence_context"] = "stopped_after_oos_rejection"
                stage["stop_evidence"] = {"reason": stopped[0], "occurred_at_utc": stopped[1]}

    exploratory_is = next(
        item["evidence"] for item in journey if item["key"] == "exploratory_is_m1"
    )
    _attach_role_snapshots(
        conn,
        candidate_db_id=candidate_db_id,
        exploratory_is=exploratory_is,
        selected=selected,
        final=final,
    )
    for run, role in ((exploratory_is, RunRole.INITIAL_IS),
                      (selected, RunRole.SELECTED_IS), (final, RunRole.FINAL_OOS)):
        run["opened_operations"] = opened_operation_count(
            run.get("snapshot"), candidate_id=item.candidate_id, role=role.value,
        )
    campaign = conn.execute(
        "SELECT train_start_utc,train_end_utc,oos_start_utc,oos_end_utc,spec_json "
        "FROM campaigns WHERE campaign_id=?",
        (item.campaign_id,),
    ).fetchone()
    window = None
    if campaign:
        window = {
            "train_start_utc": campaign[0],
            "train_end_utc": campaign[1],
            "oos_start_utc": campaign[2],
            "oos_end_utc": campaign[3],
        }
    design = _design(conn, item.candidate_id)
    def report_window(value: object) -> str | None:
        return str(value)[:10] if isinstance(value, str) and value else None

    historical_identity = {
        "candidate_id": item.candidate_id, "campaign_id": item.campaign_id,
        "design_id": design.get("design_id"), "code_sha256": design.get("code_sha256"),
        "symbol": item.symbol, "period": item.timeframe,
    }
    historical = historical_report(artifact_root, {
        **historical_identity, "stage": "in-sample",
        "window_from": report_window(campaign[0]) if campaign else None,
        "window_to": report_window(campaign[1]) if campaign else None,
    }) if not selected["available"] else {"available": False}
    historical_oos = historical_report(artifact_root, {
        **historical_identity, "stage": "out-of-sample",
        "window_from": report_window(campaign[2]) if campaign else None,
        "window_to": report_window(campaign[3]) if campaign else None,
    })
    selected_display = selected if selected["available"] else historical if historical.get("available") else selected
    for run in (selected, selected_display, final):
        backtest_id = run.get("backtest_id")
        if backtest_id is None:
            run["trade_metrics"] = {"status": "unavailable", "reason": "bound backtest is unavailable"}
        else:
            try:
                run["trade_metrics"] = read_trade_metrics(conn, backtest_id)
            except KeyError:
                run["trade_metrics"] = {"status": "unavailable", "reason": "bound backtest is unavailable"}
    entry = design.get("behavior", {}).get("entry_description", {})
    summary = entry.get("value") if entry.get("available") else None
    return {
        "candidate_id": item.candidate_id,
        "campaign_id": item.campaign_id,
        "verdict": item.verdict,
        "oos_outcome": item.oos_outcome,
        "oos_sample_advisory": item.oos_sample_advisory,
        "completion": item.completion,
        "evidence_integrity": item.evidence_integrity,
        "recorded_summary": _recorded_summary(item),
        "identity": {
            "strategy_id": item.strategy_id,
            "display_name": item.strategy_id,
            "strategy_summary": summary,
            "design_id": design.get("design_id"),
            "strategy_version": item.strategy_version,
            "symbol": item.symbol,
            "timeframe": item.timeframe,
        },
        "final_oos": final,
        "selected_model4_is": selected,
        "selected_is": selected_display,
        "historical_reported_is": historical,
        "historical_reported_oos": historical_oos,
        "exploratory_is": exploratory_is,
        "journey": journey,
        "documents": {
            "available": False,
            "unavailable_reason": "report files are not database-bound evidence in this projection",
        },
        "combined": {
            "available": final["available"] and selected_display["available"],
            "kind": "independent_runs",
            "global_metrics_available": False,
            "reason": "independent executions retain separate capital and drawdown",
        },
        "campaign_window": window,
        "campaign_spec": _json(campaign[4]) if campaign else None,
        "design": design,
        "limitations": [
            "Balance samples are realized balance, not floating equity.",
            "Missing evidence is unavailable and is not replaced with zero.",
        ],
    }


def _catalogue_currency(detail: dict[str, Any]) -> dict[str, Any] | None:
    final = detail["final_oos"]
    historical = detail.get("historical_reported_oos") or {}
    run = final if final.get("available") else historical if historical.get("available") else final
    for fact in (run.get("currency"), ((run.get("snapshot") or {}).get("context") or {}).get("currency"),
                 (run.get("receipt_context") or {}).get("currency")):
        if isinstance(fact, dict) and fact.get("status") == "available":
            value = fact.get("value")
            if isinstance(value, str) and value.strip():
                return fact
    return None


def _catalogue_detail(conn: sqlite3.Connection, item: FinalEvaluation, artifact_root: Path | None = None) -> dict[str, Any]:
    token = _include_screening.set(False)
    try:
        return _detail(conn, item, artifact_root)
    finally:
        _include_screening.reset(token)


def list_report_catalogue(conn: sqlite3.Connection, **filters: Any) -> dict[str, Any]:
    items, total, counters, groups = list_final_evaluations(conn, **filters)
    cards = []
    for item in items:
        detail = _catalogue_detail(conn, item)
        final = detail["final_oos"]
        cards.append(
            {
                "candidate_id": item.candidate_id,
                "campaign_id": item.campaign_id,
                "verdict": item.verdict,
                "oos_outcome": item.oos_outcome,
                "oos_sample_advisory": item.oos_sample_advisory,
                "symbol": item.symbol,
                "timeframe": item.timeframe,
                "strategy_id": item.strategy_id,
                "completed_at_utc": item.final_oos_recorded_at_utc,
                "metrics": _recorded_summary(item)["metrics"],
                "currency": _catalogue_currency(detail),
                "mini_series": final.get("balance"),
                "opened_operations": final["opened_operations"],
                "detail_url": f"/final-results-report/{item.candidate_id}",
            }
        )
    return {
        "items": cards,
        "total": total,
        "counters": counters,
        "groups": [
            {"symbol": group.symbol, "timeframe": group.timeframe, "count": group.count}
            for group in groups
        ],
        "limit": filters["limit"],
        "offset": filters["offset"],
    }


def _attach_trade_ledgers(conn: sqlite3.Connection, detail: dict[str, Any]) -> None:
    selected, final = detail["selected_model4_is"], detail["final_oos"]
    if selected.get("curve_attempt_binding_available"):
        selected["trade_ledger"] = trade_ledger(conn, selected.get("backtest_id"))
    else:
        selected["trade_ledger"] = {
            "status": "unavailable", "reason": "selected IS attempt binding is not verified",
            "pairing": "fifo", "initial_balance": None, "trades": [],
        }
    final["trade_ledger"] = trade_ledger(conn, final.get("backtest_id"))


def get_report_detail(conn: sqlite3.Connection, candidate_id: str) -> dict[str, Any] | None:
    item = get_final_evaluation(conn, candidate_id)
    if item is None:
        return None
    detail = _detail(conn, item)
    _attach_trade_ledgers(conn, detail)
    return detail


ROLE_SNAPSHOT_ROLE_ORDER: tuple[RunRole, ...] = (
    RunRole.INITIAL_IS,
    RunRole.SELECTED_IS,
    RunRole.FINAL_OOS,
)
"""The three persisted run roles, in the order every surface presents them.

Declared once and iterated, rather than repeated at each call site: a fourth role
would otherwise be added to the read model and silently omitted from the API, the
dossier and the standalone page, which is the class of omission this tuple makes
impossible.
"""

ROLE_SNAPSHOT_LABELS: dict[RunRole, str] = {
    RunRole.INITIAL_IS: "IS inicial M1",
    RunRole.SELECTED_IS: "IS revalidado",
    RunRole.FINAL_OOS: "OOS final",
}

ROLE_SNAPSHOT_BLOCK_LABEL = "Contexto y extensión retenida por rol"
ROLE_SNAPSHOT_BLOCK_NOTE = (
    "Cada rol responde con la extensión que su propia ejecución retuvo. Los valores, unidades, "
    "bases, versiones y disponibilidad se copian del contrato persistido; un rol sin extensión "
    "informa su ausencia y nunca se sustituye con otro rol ni con un valor inventado."
)
ROLE_SNAPSHOT_COLUMNS: dict[str, str] = {
    "role": "Rol",
    "metric": "Métrica",
    "value": "Valor",
    "unit": "Unidad",
    "source": "Fuente",
    "basis": "Base",
    "status": "Estado",
    "reason": "Motivo",
}
ROLE_SNAPSHOT_IDENTITY_LABELS: dict[str, str] = {
    "role": "Rol",
    "stage": "Etapa",
    "candidate_id": "Candidato",
    "run_identity": "Identidad de la corrida",
    "attempt_identity": "Intento",
    "schema_version": "Versión de esquema",
    "calculation_version": "Versión de cálculo",
    "rich_calculation_version": "Versión de análisis enriquecido",
}
ROLE_SNAPSHOT_CONTEXT_LABELS: dict[str, str] = {
    "model": "Modelo de ejecución",
    "timeframe": "Timeframe del EA",
    "configured_start": "Ventana configurada · desde",
    "configured_end": "Ventana configurada · hasta",
    "configured_clock": "Reloj configurado",
    "observed_start": "Ventana observada · desde",
    "observed_end": "Ventana observada · hasta",
    "observed_clock": "Reloj observado",
    "parameters_json": "Parámetros efectivos",
    "code_identity": "Identidad de código",
    "profile_identity": "Perfil de ejecución",
    "dataset_identity": "Dataset",
    "receipt_reference": "Referencia del recibo",
    "authentication": "Autenticación",
    "risk_sizing": "Riesgo y tamaño",
    "currency": "Moneda de la cuenta",
    "report_symbol": "Símbolo del reporte",
    "report_expert": "Expert del reporte",
    "report_period": "Período del reporte",
    "report_timeframe": "Timeframe del reporte",
    "report_window_start": "Ventana del reporte · desde",
    "report_window_end": "Ventana del reporte · hasta",
}
"""Presentation labels for the persisted contract, kept beside the reader.

They live here rather than in the page's own Spanish dictionary because the SAME
block is rendered by the React dossier and by the standalone report: one definition
is what makes the two surfaces agree about the label as well as about the number.
The persisted metric `meaning`, `basis`, `count_basis` and `status` strings are NOT
duplicated here -- they travel inside each metric, exactly as written.

Every fact :func:`_context_payload` can emit has a label, and a renderer still
falls back to the raw key for a fact this map does not name: an unlabeled fact is
shown with its persisted key rather than hidden, so adding a fact upstream can
never make metadata disappear from the page.
"""

_UNAVAILABLE_AUTHENTICATION: dict[str, object] = {
    "available": False,
    "status": "unavailable",
    "limitation": "no authenticated attempt evidence is available for this role",
}
_NO_ATTEMPT_AUTHENTICATION: dict[str, object] = {
    "available": False,
    "status": "not_applicable",
    "limitation": "this role carries no authenticated attempt",
}


def _absent_role_snapshot(reason: str) -> dict[str, Any]:
    """The read model of an extension this reader cannot be given, with its reason."""
    return {
        "available": False,
        "unavailable_reason": reason,
        "identity": None,
        "evidence": None,
        "context": None,
        "groups": [],
        "panels": [],
        "summary": absent_summary_payload(),
        "notes": [],
    }


def _role_authentication(run: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    """The role's authentication, COPIED from persisted evidence and never guessed.

    Preference order is the narrative's own: the provenance this reader already
    resolved for the run, then the persisted context fact, then an explicit refusal.
    A missing status is never upgraded to `authenticated`, and a role that DOES carry
    an attempt but no resolvable provenance reports `unavailable` rather than
    `not_applicable` -- the two are different statements and the second would hide a
    failed authentication.
    """
    value = run.get("authentication")
    if isinstance(value, dict) and isinstance(value.get("status"), str):
        return {
            "available": value.get("status") == "authenticated",
            "status": value["status"],
            "limitation": value.get("limitation"),
        }
    context = snapshot.get("context")
    fact = context.get("authentication") if isinstance(context, dict) else None
    if isinstance(fact, dict) and isinstance(fact.get("status"), str):
        return {
            "available": fact.get("status") == "available",
            "status": fact["status"],
            "limitation": fact.get("reason"),
        }
    attempt = run.get("attempt")
    if isinstance(attempt, dict) and isinstance(attempt.get("attempt_id"), str):
        return dict(_UNAVAILABLE_AUTHENTICATION)
    return dict(_NO_ATTEMPT_AUTHENTICATION)


def _role_entry(
    role: RunRole,
    run: dict[str, Any],
    *,
    candidate_db_id: int,
    candidate_public_id: str,
) -> dict[str, Any]:
    """ONE role's entry: its own scope facts, its authentication and its extension.

    The scoped identity is DECLARED by this reader -- the numeric candidate row and
    the public slug it was asked about -- and printed BESIDE the identity the retained
    payload carries, rather than in place of it. The two are different facts: a
    caller that reached this read with a numeric row reference must be able to see
    that the extension it received was matched against that exact row.
    """
    snapshot = run.get("snapshot")
    if not isinstance(snapshot, dict):
        snapshot = _absent_role_snapshot("no_retained_extension_for_this_run")
    identity = snapshot.get("identity")
    identity = identity if isinstance(identity, dict) else None
    attempt = run.get("attempt")
    scoped_attempt_identity = (
        attempt.get("attempt_id")
        if isinstance(attempt, dict) and isinstance(attempt.get("attempt_id"), str)
        else None
    )
    available = snapshot.get("available") is True
    backtest_id = run.get("backtest_id")
    stage = run.get("stage")
    if not isinstance(stage, str) or not stage:
        stage = identity.get("stage") if identity else None
    return {
        "role": role.value,
        "label": ROLE_SNAPSHOT_LABELS[role],
        "stage": stage,
        "scoped_candidate_db_id": candidate_db_id,
        "scoped_candidate_id": candidate_public_id,
        "backtest_id": backtest_id if isinstance(backtest_id, int) else None,
        # The two identities are DIFFERENT facts and both are carried. `run_identity`
        # and `attempt_identity` describe the extension that was actually returned --
        # and are `None` when nothing matched, so a reader can never read a matched
        # identity out of an absence. `scoped_attempt_identity` is the authenticated
        # attempt THIS reader resolved for the role, which is what the association was
        # matched against and is reported even when the extension is absent.
        "run_identity": identity.get("run_identity") if identity else None,
        "attempt_identity": identity.get("attempt_identity") if identity else None,
        "scoped_attempt_identity": scoped_attempt_identity,
        "availability": "available" if available else "unavailable",
        "unavailable_reason": None if available else snapshot.get("unavailable_reason"),
        "unavailable_detail": None if available else snapshot.get("unavailable_detail"),
        "authentication": _role_authentication(run, snapshot),
        "snapshot": snapshot,
    }


def _candidate_scope_refusal(
    conn: sqlite3.Connection,
    *,
    candidate_db_id: int,
    candidate_public_id: str,
) -> str | None:
    """The reason this (numeric row, public slug) pair cannot be read, or `None`.

    The candidate is declared TWICE to this read: the numeric row the association
    is matched against, and the public slug the caller asked about. The ONLY
    authority on whether those two name one candidate is the `candidates` record, so
    the pair is checked HERE -- against that record, BEFORE any role is projected.

    Without this check the numeric row alone answers for whatever the slug names: a
    slug naming a DIFFERENT candidate would return that candidate's extensions under
    the caller's own public identity, which is one candidate's values served as
    another's answer. A mismatch, or a numeric row with no record at all, is a
    refusal with its own reason and no values from either candidate.
    """
    row = conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_db_id,)
    ).fetchone()
    if row is None:
        return "no_candidate_record_for_the_requested_numeric_row"
    if str(row[0]) != candidate_public_id:
        return "candidate_public_id_does_not_match_the_numeric_candidate_row"
    return None


def _role_runs(
    conn: sqlite3.Connection,
    *,
    candidate_db_id: int,
    candidate_public_id: str,
    artifact_root: Path | None,
) -> dict[RunRole, dict[str, Any]]:
    """The three runs of ONE candidate, resolved the narrative's own way.

    When a recorded final evaluation exists, its ``_detail`` projection supplies all
    three runs -- including the single authenticated final-OOS attempt selector -- so
    this read cannot disagree with the narrative it is served beside. Otherwise the
    initial-IS stage binding, the accepted shortlist/revalidation attempt and the
    candidate's OWN committed final-OOS evidence are read directly through
    :func:`_final_oos_authentication` -- the SAME reader the narrative resolves its
    final run with -- and the SAME :func:`_attach_role_snapshots` attaches the
    extensions. Both paths therefore delegate to one projection, and a candidate
    whose completed evaluation is not projected yet still answers honestly from its
    own persisted evidence instead of reporting a fabricated absence.
    """
    item = get_final_evaluation(conn, candidate_public_id)
    if item is not None and str(item.candidate_id) == str(candidate_public_id):
        detail = _detail(conn, item, artifact_root)
        return {
            RunRole.INITIAL_IS: detail["exploratory_is"],
            RunRole.SELECTED_IS: detail["selected_model4_is"],
            RunRole.FINAL_OOS: detail["final_oos"],
        }
    exploratory = _stage_run(
        conn, candidate_db_id, "in-sample", ROLE_SNAPSHOT_LABELS[RunRole.INITIAL_IS], "M1"
    )
    selected = _selected_revalidation(conn, candidate_db_id, artifact_root)
    scope = conn.execute(
        "SELECT p.campaign_id FROM candidates c "
        "JOIN campaigns p ON p.id=c.campaign_id WHERE c.id=?",
        (candidate_db_id,),
    ).fetchone()
    if scope is None:
        # No candidate record to scope a campaign by, so nothing is resolved and no
        # campaign identity is invented for it.
        final = _unavailable_run(ROLE_SNAPSHOT_LABELS[RunRole.FINAL_OOS], None)
    else:
        final, _ = _final_oos_authentication(
            conn,
            candidate_db_id=candidate_db_id,
            candidate_public_id=candidate_public_id,
            campaign_id=str(scope[0]),
            selected_context=selected.get("receipt_context", {}),
            label=ROLE_SNAPSHOT_LABELS[RunRole.FINAL_OOS],
        )
    # The persisted stage is set by the COMMON final resolver above, so the
    # before-approval and after-approval reads of this role cannot disagree, and a
    # candidate with no matching association is never given an unconditional label.
    _attach_role_snapshots(
        conn,
        candidate_db_id=candidate_db_id,
        exploratory_is=exploratory,
        selected=selected,
        final=final,
    )
    return {
        RunRole.INITIAL_IS: exploratory,
        RunRole.SELECTED_IS: selected,
        RunRole.FINAL_OOS: final,
    }


def role_snapshots(
    conn: sqlite3.Connection,
    *,
    candidate_db_id: int,
    candidate_public_id: str,
    artifact_root: Path | None = None,
) -> dict[str, Any]:
    """The three RunRole retained extensions of ONE candidate, SELECT-only.

    This is the PUBLIC read model the API dossier and the standalone report both
    consume, and it recomputes nothing: every role's projection comes from the SAME
    reader the narrative uses, over the same run the narrative resolved, through the
    same :func:`_attach_role_snapshots`, so the API, the dossier and the page cannot
    disagree about a value, a basis or a version.

    The candidate is declared TWICE and both are carried: `candidate_db_id` is the
    numeric row the association is matched against, and `candidate_public_id` is the
    slug the caller asked about. That pair is CHECKED against the `candidates`
    record before any role is projected -- the numeric row alone would silently
    answer for whatever the slug names -- so a slug naming a different candidate, or
    a numeric row with no record, is refused with its own reason and NO role values,
    rather than served one candidate's extension under the other's identity.

    `roles` is an ORDERED LIST, not a mapping: the three entries appear in
    :data:`ROLE_SNAPSHOT_ROLE_ORDER` and a consumer renders them in place, so no
    surface depends on JSON object key order to keep its own order. A role with no
    readable extension reports ``unavailable`` with its persisted reason, never
    another role's row, never another candidate's, and never a zero.
    """
    refusal = _candidate_scope_refusal(
        conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
    )
    if refusal is None:
        runs = _role_runs(
            conn,
            candidate_db_id=candidate_db_id,
            candidate_public_id=candidate_public_id,
            artifact_root=artifact_root,
        )
        roles = [
            _role_entry(
                role,
                runs[role],
                candidate_db_id=candidate_db_id,
                candidate_public_id=candidate_public_id,
            )
            for role in ROLE_SNAPSHOT_ROLE_ORDER
        ]
    else:
        # A refused scope answers with the refusal and carries NO values: no run, no
        # backtest, no identity, no metric -- from this candidate or from any other.
        roles = [
            _role_entry(
                role,
                {"snapshot": _absent_role_snapshot(refusal)},
                candidate_db_id=candidate_db_id,
                candidate_public_id=candidate_public_id,
            )
            for role in ROLE_SNAPSHOT_ROLE_ORDER
        ]
    return {
        "available": any(entry["availability"] == "available" for entry in roles),
        "label": ROLE_SNAPSHOT_BLOCK_LABEL,
        "note": ROLE_SNAPSHOT_BLOCK_NOTE,
        "columns": dict(ROLE_SNAPSHOT_COLUMNS),
        "identity_labels": dict(ROLE_SNAPSHOT_IDENTITY_LABELS),
        "context_labels": dict(ROLE_SNAPSHOT_CONTEXT_LABELS),
        "roles": roles,
    }


class _SourceUnavailable(ValueError):
    def __init__(self, cause: str, schema: int | None = None) -> None:
        self.cause = cause
        self.schema = schema
        super().__init__(cause)


def _readonly_source(source: FinalResultsSource) -> sqlite3.Connection:
    """Open an already-existing declared source without migrations or writes.

    The CALLER owns the returned connection and closes it. Ownership is only
    transferred on success: every failure after ``sqlite3.connect()`` -- the
    ``query_only`` pragma, the schema probe query, the ``user_version``
    conversion, and the campaign-scope probe, plus any ``_SourceUnavailable``
    this raises itself -- closes the handle before the failure propagates. A
    refused source must not leave a read-only connection open, and a
    successful one must not be closed twice.
    """
    if not source.path.is_file():
        raise _SourceUnavailable("missing")
    with source.path.open("rb") as handle:
        if handle.read(16) != b"SQLite format 3\x00":
            raise _SourceUnavailable("not_sqlite")
    conn = sqlite3.connect(f"{source.path.resolve().as_uri()}?mode=ro", uri=True)
    handed_over = False
    try:
        conn.execute("PRAGMA query_only=ON")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        campaigns = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaigns'"
        ).fetchone()
        if campaigns is None:
            raise _SourceUnavailable("missing_schema", version)
        if version != latest_version():
            raise _SourceUnavailable("incompatible_schema", version)
        if source.campaign_id is not None and conn.execute(
            "SELECT 1 FROM campaigns WHERE campaign_id=?", (source.campaign_id,)
        ).fetchone() is None:
            raise _SourceUnavailable("missing_campaign", version)
        handed_over = True
        return conn
    finally:
        if not handed_over:
            conn.close()


def _source_card(
    source: FinalResultsSource, item: FinalEvaluation, conn: sqlite3.Connection
) -> dict[str, Any]:
    detail = _catalogue_detail(conn, item, source.artifact_root)
    identity = detail["identity"]
    card = {
        "candidate_id": item.candidate_id,
        "campaign_id": item.campaign_id,
        "verdict": item.verdict,
        "oos_outcome": item.oos_outcome,
        "oos_sample_advisory": item.oos_sample_advisory,
        "symbol": item.symbol,
        "timeframe": item.timeframe,
        "strategy_id": item.strategy_id,
        "display_name": identity["display_name"],
        "strategy_summary": identity["strategy_summary"],
        "design_id": identity["design_id"],
        "completed_at_utc": item.final_oos_recorded_at_utc,
        "metrics": _recorded_summary(item)["metrics"],
        "currency": _catalogue_currency(detail),
        "mini_series": detail["final_oos"].get("balance"),
        "opened_operations": detail["final_oos"]["opened_operations"],
        "source": {
            "id": source.source_id,
            "label": source.label,
            "campaign_id": source.campaign_id,
        },
        "result_key": f"{source.source_id}:{item.candidate_id}",
        "detail_url": f"/final-results-report/sources/{source.source_id}/{item.candidate_id}",
    }
    return card


def list_multi_source_report_catalogue(
    sources: tuple[FinalResultsSource, ...], **filters: Any
) -> dict[str, Any]:
    """Aggregate available declared sources before filtering and pagination."""
    all_items: list[tuple[FinalResultsSource, FinalEvaluation, sqlite3.Connection]] = []
    coverage: list[dict[str, Any]] = []
    opened: list[sqlite3.Connection] = []
    try:
        for source in sources:
            try:
                conn = _readonly_source(source)
                opened.append(conn)
                evaluations, _, _, _ = list_final_evaluations(
                    conn, verdict=None, symbol=None, timeframe=None,
                    campaign_id=source.campaign_id, search=None, limit=1_000_000, offset=0,
                )
                if evaluations or not source.discovered:
                    coverage.append(
                        {"source_id": source.source_id, "label": source.label,
                         "available": True, "count": len(evaluations),
                         "schema": latest_version(), "cause": None}
                    )
                all_items.extend((source, item, conn) for item in evaluations)
            except _SourceUnavailable as exc:
                coverage.append({"source_id": source.source_id, "label": source.label,
                                 "available": False, "count": 0, "schema": exc.schema,
                                 "cause": exc.cause})
            except (OSError, sqlite3.DatabaseError, ValueError):
                coverage.append({"source_id": source.source_id, "label": source.label,
                                 "available": False, "count": 0, "schema": None,
                                 "cause": "unreadable"})
        counts = {"approved": sum(item.verdict == "approved" for _, item, _ in all_items),
                  "rejected": sum(item.verdict == "rejected" for _, item, _ in all_items),
                  "positive_inconclusive": sum(item.verdict == "positive_inconclusive" for _, item, _ in all_items),
                  "total": len(all_items)}
        needle = filters["search"].casefold() if filters["search"] else None
        filtered = [entry for entry in all_items if
                    (filters["verdict"] is None or entry[1].verdict == filters["verdict"])
                    and (filters["symbol"] is None or entry[1].symbol == filters["symbol"])
                    and (filters["timeframe"] is None or entry[1].timeframe == filters["timeframe"])
                    and (
                        filters["campaign_id"] is None
                        or entry[1].campaign_id == filters["campaign_id"]
                    )
                    and (
                        needle is None
                        or needle in entry[1].candidate_id.casefold()
                        or needle in entry[1].strategy_id.casefold()
                    )]
        # Stable passes retain the root read model's candidate ASC tie-breaker
        # while applying the aggregate source ID only after a collision.
        filtered.sort(key=lambda entry: (entry[1].candidate_id, entry[0].source_id))
        filtered.sort(key=lambda entry: entry[1].final_oos_recorded_at_utc, reverse=True)
        groups: dict[tuple[str, str], int] = {}
        for _, item, _ in filtered:
            groups[(item.symbol, item.timeframe)] = groups.get((item.symbol, item.timeframe), 0) + 1
        page = filtered[filters["offset"]: filters["offset"] + filters["limit"]]
        return {
            "items": [_source_card(*entry) for entry in page],
            "total": len(filtered),
            "counters": counts,
            "groups": [
                {"symbol": symbol, "timeframe": timeframe, "count": count}
                for (symbol, timeframe), count in sorted(groups.items())
            ],
            "limit": filters["limit"],
            "offset": filters["offset"],
            "source_coverage": coverage,
            # The one schema this build reads: lets a client tell an OLDER source
            # (upgraded automatically on the next restart) from a NEWER one.
            "latest_schema": latest_version(),
        }
    finally:
        for conn in opened:
            conn.close()


def get_source_final_evaluation(
    sources: tuple[FinalResultsSource, ...], source_id: str, candidate_id: str
) -> FinalEvaluation | None:
    """Project ONE typed final evaluation from one confined read-only source.

    This is the typed sibling of :func:`get_multi_source_report_detail`: it
    answers with the same ``FinalEvaluation`` the operational read model
    returns, so the selected source decides the identity and the caller never
    reads across sources. An undeclared source, an unreadable or
    schema-incompatible source, a source whose declared campaign scope does
    not own the candidate, and an absent candidate all resolve to ``None`` --
    the caller fails closed rather than substituting another source's row.
    """
    source = next((item for item in sources if item.source_id == source_id), None)
    if source is None:
        return None
    try:
        conn = _readonly_source(source)
    except (OSError, sqlite3.DatabaseError, ValueError):
        return None
    try:
        item = get_final_evaluation(conn, candidate_id)
        if item is None or (
            source.campaign_id is not None and item.campaign_id != source.campaign_id
        ):
            return None
        return item
    except (TypeError, ValueError, sqlite3.DatabaseError):
        return None
    finally:
        conn.close()


def get_multi_source_report_detail(
    sources: tuple[FinalResultsSource, ...], source_id: str, candidate_id: str
) -> dict[str, Any] | None:
    source = next((item for item in sources if item.source_id == source_id), None)
    if source is None:
        return None
    try:
        conn = _readonly_source(source)
    except (OSError, sqlite3.DatabaseError, ValueError):
        return None
    try:
        item = get_final_evaluation(conn, candidate_id)
        if item is None or (
            source.campaign_id is not None and item.campaign_id != source.campaign_id
        ):
            return None
        detail = _detail(conn, item, source.artifact_root)
        _attach_trade_ledgers(conn, detail)
        detail["source"] = {
            "id": source.source_id,
            "label": source.label,
            "campaign_id": source.campaign_id,
        }
        detail["result_key"] = f"{source.source_id}:{item.candidate_id}"
        return detail
    finally:
        conn.close()
