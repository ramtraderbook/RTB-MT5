"""Persisted screening review projection shared by CLI and research MCP."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime

from rtb.storage.campaigns import Campaign, Candidate

__all__ = ["screening_review_document"]

def _as_json_value(value: object) -> object:
    """Serialize persisted evidence without inventing a parallel projection."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _as_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_json_value(item) for item in value]
    return value


def _reconstruct_in_sample_report(conn: sqlite3.Connection, candidate_id: int):
    """Recreate the persisted in-sample report consumed by the shared summarizer."""
    from rtb.storage.campaigns import CandidateBacktestRepository
    from rtb.storage.repositories import (
        BacktestOpeningRepository,
        BacktestRepository,
        DealRepository,
    )
    from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal

    backtest_id = CandidateBacktestRepository(conn).get(candidate_id, "in-sample")
    if backtest_id is None:
        return None
    backtest = BacktestRepository(conn).get(backtest_id)
    if backtest.expected_payoff is None or backtest.max_drawdown is None:
        raise ValueError("persisted in-sample report lacks required summary metrics")
    opening = BacktestOpeningRepository(conn).get(backtest_id)
    deals = tuple(
        TesterDeal(
            time=datetime.fromisoformat(deal.time_value.replace("Z", "+00:00")),
            deal=deal.deal_ticket,
            symbol=deal.symbol,
            type=deal.type,
            direction=deal.direction or "",
            volume=deal.volume,
            price=deal.price,
            order=deal.order_ticket or 0,
            commission=deal.commission,
            swap=deal.swap,
            profit=deal.profit,
            balance=_required_deal_balance(deal.balance),
            comment=deal.comment or "",
        )
        for deal in DealRepository(conn).list_for_backtest(backtest_id)
    )
    return BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=backtest.total_net_profit,
            gross_profit=backtest.gross_profit,
            gross_loss=backtest.gross_loss,
            profit_factor=backtest.profit_factor,
            expected_payoff=backtest.expected_payoff,
            total_trades=backtest.total_trades,
            max_drawdown=backtest.max_drawdown,
            max_drawdown_percent=backtest.max_drawdown_percent,
        ),
        deals=deals,
        opening_balance=None if opening is None else opening.opening_balance,
        opening_balance_at=(
            None
            if opening is None
            else datetime.fromisoformat(opening.opening_balance_at_utc.replace("Z", "+00:00"))
        ),
    )


def _required_deal_balance(balance: float | None) -> float:
    if balance is None:
        raise ValueError("persisted in-sample deal lacks a balance")
    return balance


def _result_evidence(record: object, fields: tuple[str, ...]) -> dict[str, object] | None:
    if record is None:
        return None
    payload = {field: getattr(record, field) for field in fields}
    for field in tuple(payload):
        if field.endswith("_json"):
            payload[field.removesuffix("_json")] = json.loads(payload.pop(field))
    return _as_json_value(payload)  # type: ignore[return-value]


def _report_links(report_slugs: list[str], report_base_url: str) -> list[dict[str, str]]:
    """Expose only reports actually present under the configured reports root."""
    from rtb.reports_root import default_reports_root

    root = default_reports_root()
    links: list[dict[str, str]] = []
    for slug in report_slugs:
        directory = root / slug
        if not directory.is_dir():
            continue
        for report in sorted(directory.glob("*.html")):
            resolved = report.resolve()
            links.append(
                {
                    "file": resolved.as_uri(),
                    "http": f"{report_base_url.rstrip('/')}/reports/{slug}/{report.name}",
                }
            )
    return links


def screening_review_document(
    conn: sqlite3.Connection, candidate: Candidate, campaign: Campaign, report_base_url: str
) -> dict[str, object]:
    """Build a read-only review from persisted M1 evidence; never open MT5."""
    from rtb.api.routes.campaigns import _candidate_dossier
    from rtb.fidelity import ExecutionFidelityPolicy
    from rtb.storage.campaigns import (
        MonteCarloResultRepository,
        OptimizationResultRepository,
        SensitivityResultRepository,
        WalkForwardResultRepository,
    )
    from rtb.storage.funnel import FunnelCalibrationRepository
    from rtb.tester.performance import summarize_backtest_report

    dossier = _candidate_dossier(conn, candidate, campaign).model_dump(mode="json")
    report = _reconstruct_in_sample_report(conn, candidate.id)
    summary = None if report is None else _as_json_value(asdict(summarize_backtest_report(report)))
    selected = OptimizationResultRepository(conn).latest_passed(candidate.id)
    calibration = None
    if campaign.screening_opt_in:
        policy = ExecutionFidelityPolicy()
        calibration = _as_json_value(asdict(FunnelCalibrationRepository(conn).summary(policy)))
    dossier["screening_review"] = {
        "in_sample_performance": summary,
        "selected_grid_point": _result_evidence(
            selected,
            (
                "pass_number", "best_index", "best_params_json", "best_score", "objective_name",
                "evaluation_from_utc", "evaluation_to_utc", "passed", "recorded_at_utc",
            ),
        ),
        "robustness": {
            "walk_forward": _result_evidence(
                WalkForwardResultRepository(conn).get(candidate.id),
                (
                    "passed", "profitable_fold_fraction", "max_fold_profit_share",
                    "fold_windows_json", "fold_metrics_json", "recorded_at_utc",
                ),
            ),
            "sensitivity": _result_evidence(
                SensitivityResultRepository(conn).get(candidate.id),
                (
                    "passed", "robust_point_fraction", "baseline_net_profit",
                    "grid_points_json", "grid_metrics_json", "evaluation_from_utc",
                        "evaluation_to_utc", "recorded_at_utc",
                ),
            ),
            "monte_carlo": _result_evidence(
                MonteCarloResultRepository(conn).get(candidate.id),
                ("passed", "real_max_drawdown", "result_json", "recorded_at_utc"),
            ),
        },
        "calibration": calibration,
        "calibration_warnings": [
            (
                "Global scope: calibration aggregates all candidates under the policy, "
                "not this campaign alone."
            ),
            (
                "Operator-continuation selection bias: only candidates continued by an "
                "operator acquire Model4 results."
            ),
            (
                "No rate while CALIBRATING: counts are shown, but pass rates remain "
                "unavailable until the policy minimum observations."
            ),
            "Swap drift: Model1 and Model4 runs use swap rates in force at different times.",
        ],
        "model4_continuation_cost": (
            "Continuation spends one Model4 shortlist revalidation over the full training "
            "window plus the final Model4 OOS run -- two decisive runs -- and a third if "
            "the first shortlist member fails and the predeclared second is attempted. "
            "M1 screening never approves."
        ),
        "report_links": _report_links(dossier["report_slugs"], report_base_url),
    }
    return dossier
