"""Read-only evidence projection for the standalone final-results report.

This module reads only candidate-bound rows and never treats
``candidates.params_json`` as selected-run provenance.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Any

from rtb.analytics import return_to_max_drawdown
from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
from rtb.final_results_sources import FinalResultsSource
from rtb.storage.evaluation_read_model import (
    FinalEvaluation,
    get_final_evaluation,
    list_final_evaluations,
)
from rtb.storage.final_results_artifacts import archived_selected_report, historical_report
from rtb.storage.final_results_evidence import (
    authenticate_final_oos_binding,
    authenticate_receipt_row,
    canonical_raw_metrics,
    exact_sha256_matches,
    final_balance,
    provenance,
    receipt_authentication,
)
from rtb.storage.schema import latest_version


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
    except ValueError:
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
        return {"available": True, "initial": opening[0], "at_utc": opening[1]}
    first = conn.execute(
        "SELECT balance,time_utc FROM deals WHERE backtest_id=? AND balance IS NOT NULL "
        "ORDER BY seq LIMIT 1",
        (backtest_id,),
    ).fetchone()
    return (
        {"available": True, "initial": first[0], "at_utc": first[1], "derived": True}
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
                metrics["return_to_max_drawdown"] = return_to_max_drawdown(net_profit=metrics["total_net_profit"], max_drawdown=metrics["max_drawdown"])
                metrics["final_balance"] = final_balance({"balance": series})["value"]
                run.update(available=True, backtest_id=None, balance=series, metrics=metrics, capital={"available": opening is not None, "initial": report.opening_balance, "at_utc": opening[1] if opening else None}, artifact_provenance={"kind": "receipt_hash_bound_native_archive", "sha256": context["report_sha256"]})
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


def _journey(
    conn: sqlite3.Connection,
    candidate_id: int,
    *,
    selected: dict[str, Any] | None = None,
    final: dict[str, Any] | None = None,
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
    return [
        {"key": "exploratory_is_m1", "label": "IS exploratorio M1", "kind": "run",
         "evidence": _stage_run(conn, candidate_id, "in-sample", "IS exploratorio M1", "M1")},
        {"key": "optimization", "label": "Optimización", "kind": "optimization",
         "available": bool(optimization), "passes": passes},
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


def _detail(conn: sqlite3.Connection, item: FinalEvaluation, artifact_root: Path | None = None) -> dict[str, Any]:
    candidate = conn.execute(
        "SELECT id FROM candidates WHERE candidate_id=?", (item.candidate_id,)
    ).fetchone()
    assert candidate is not None
    candidate_db_id = int(candidate[0])
    # Always expose the exact recorded OOS backtest first. Authentication only
    # adds a label; it never chooses a substitute run.
    oos = conn.execute(
        "SELECT id,campaign_id,candidate_id,backtest_id,metrics_json FROM oos_results "
        "WHERE candidate_id=? AND campaign_id=(SELECT campaign_id FROM candidates WHERE id=?)",
        (candidate_db_id, candidate_db_id),
    ).fetchone()
    final = _run(conn, int(oos[3]) if oos and oos[3] is not None else None, label="OOS final")
    unavailable = "final OOS authenticated Model4 binding is unavailable"
    context: dict[str, Any] = {"available": False, "reason": unavailable}
    selected = _selected_revalidation(conn, candidate_db_id, artifact_root)
    selected_context = selected.get("receipt_context", {})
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
        stage = conn.execute("SELECT backtest_id FROM candidate_backtests WHERE candidate_id=? AND stage='out-of-sample'", (candidate_db_id,)).fetchone()
        if attempt_row is not None:
            attempt = {"attempt_id": attempt_row[0], "ordinal": attempt_row[1], "verdict": attempt_row[2],
                       "state": attempt_row[3], "dispatched_at_utc": attempt_row[4], "committed_at_utc": attempt_row[5],
                       "identity": _json(attempt_row[6]), "receipt": _json(attempt_row[8]), "receipt_sha256": attempt_row[9]}
            final["attempt"] = attempt
            receipt_context = _receipt_context(attempt_row[8], candidate_id=item.candidate_id,
                campaign_id=item.campaign_id, attempt_identity=attempt["identity"], receipt_sha256=attempt["receipt_sha256"])
            raw_metrics = canonical_raw_metrics(oos[4])
            binding_ok = (
                binding[0] == oos[1] and binding[1] == oos[2] and binding[2] == attempt_row[0]
                and attempt_row[2] == "PASS" and attempt_row[3] == "COMMITTED"
                and binding[3] == attempt_row[9] and exact_sha256_matches(attempt_row[8], binding[3])
                and receipt_context.get("available") and binding[4] == receipt_context.get("report_sha256")
                and exact_sha256_matches(attempt_row[7], binding[5])
                and binding[6] == oos[3] and stage is not None and stage[0] == oos[3]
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
    selected["authentication"] = selected.get(
        "receipt_context", {}
    ).get("authentication", provenance("recorded_only", "selected receipt is unavailable"))
    selected.setdefault("curve_authentication", provenance(
        "candidate_stage_only",
        "no explicit attempt binding was verified for this selected curve",
    ))
    journey = _journey(conn, candidate_db_id, selected=selected, final=final)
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
    historical = historical_report(artifact_root, {
        "candidate_id": item.candidate_id, "campaign_id": item.campaign_id,
        "design_id": design.get("design_id"), "code_sha256": design.get("code_sha256"),
        "symbol": item.symbol, "period": item.timeframe, "stage": "in-sample",
    }) if not selected["available"] else {"available": False}
    selected_display = selected if selected["available"] else historical if historical.get("available") else selected
    entry = design.get("behavior", {}).get("entry_description", {})
    summary = entry.get("value") if entry.get("available") else None
    return {
        "candidate_id": item.candidate_id,
        "campaign_id": item.campaign_id,
        "verdict": item.verdict,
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


def list_report_catalogue(conn: sqlite3.Connection, **filters: Any) -> dict[str, Any]:
    items, total, counters, groups = list_final_evaluations(conn, **filters)
    cards = []
    for item in items:
        final = _detail(conn, item)["final_oos"]
        cards.append(
            {
                "candidate_id": item.candidate_id,
                "campaign_id": item.campaign_id,
                "verdict": item.verdict,
                "symbol": item.symbol,
                "timeframe": item.timeframe,
                "strategy_id": item.strategy_id,
                "completed_at_utc": item.final_oos_recorded_at_utc,
                "metrics": _recorded_summary(item)["metrics"],
                "mini_series": final.get("balance"),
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


def get_report_detail(conn: sqlite3.Connection, candidate_id: str) -> dict[str, Any] | None:
    item = get_final_evaluation(conn, candidate_id)
    return _detail(conn, item) if item is not None else None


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
    detail = _detail(conn, item)
    identity = detail["identity"]
    card = {
        "candidate_id": item.candidate_id,
        "campaign_id": item.campaign_id,
        "verdict": item.verdict,
        "symbol": item.symbol,
        "timeframe": item.timeframe,
        "strategy_id": item.strategy_id,
        "display_name": identity["display_name"],
        "strategy_summary": identity["strategy_summary"],
        "design_id": identity["design_id"],
        "completed_at_utc": item.final_oos_recorded_at_utc,
        "metrics": _recorded_summary(item)["metrics"],
        "mini_series": detail["final_oos"].get("balance"),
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
        detail["source"] = {
            "id": source.source_id,
            "label": source.label,
            "campaign_id": source.campaign_id,
        }
        detail["result_key"] = f"{source.source_id}:{item.candidate_id}"
        return detail
    finally:
        conn.close()
