"""SELECT-only projections for completed final candidate evaluations.

Completion is evidence-based: an approved result requires its frozen package and
same-candidate final OOS pass; a rejected result requires a same-candidate final
OOS failure. Candidate state alone is deliberately insufficient.
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from typing import Literal

from rtb.analytics.errors import AnalyticsError
from rtb.analytics.performance import return_to_max_drawdown
from rtb.oos_metrics import raw_backtest_metrics_json
from rtb.oos_outcome_explanation import explain_oos_decision
from rtb.storage.oos_sample_evidence import oos_sample_advisory_for_candidate

Verdict = Literal["approved", "rejected", "positive_inconclusive"]


@dataclass(frozen=True, slots=True)
class FinalEvaluation:
    candidate_id: str
    campaign_id: str
    verdict: Verdict
    completion: Literal["complete"]
    evidence_integrity: Literal["verified", "inconclusive"]
    final_oos_recorded_at_utc: str
    strategy_id: str
    strategy_version: int
    symbol: str
    timeframe: str
    total_net_profit: float
    profit_factor: float | None
    return_to_max_drawdown: float | None
    max_drawdown: float | None
    max_drawdown_percent: float | None
    total_trades: int
    final_oos_metrics: dict[str, object] | None
    approved_package_available: bool
    oos_outcome: dict[str, object]
    oos_sample_advisory: dict[str, object] | None


@dataclass(frozen=True, slots=True)
class FinalAssetCount:
    symbol: str
    timeframe: str
    count: int


_BASE_QUERY = """
SELECT c.candidate_id, campaign.campaign_id,
       o.passed, o.metrics_json, o.recorded_at_utc,
       b.strategy_id, b.strategy_version, b.symbol, b.timeframe,
       b.total_net_profit, b.profit_factor, b.max_drawdown, b.max_drawdown_percent,
       b.total_trades, package.id IS NOT NULL, c.id, c.state
FROM candidates AS c
JOIN campaigns AS campaign ON campaign.id = c.campaign_id
JOIN oos_results AS o ON o.candidate_id = c.id AND o.campaign_id = c.campaign_id
JOIN backtests AS b ON b.id = o.backtest_id
LEFT JOIN approved_packages AS package ON package.candidate_id = c.id
WHERE (
    (c.state = 'APPROVED_FOR_DEMO' AND o.passed = 1 AND package.id IS NOT NULL)
    OR (c.state = 'CANDIDATE_REJECTED' AND o.passed = 0)
    OR (c.state = 'CANDIDATE_POSITIVE_INCONCLUSIVE' AND o.passed = 0
        AND json_valid(o.metrics_json)
        AND json_extract(o.metrics_json, '$.oos_promotion.verdict') = 'POSITIVE_INCONCLUSIVE')
)
"""


def _project(conn: sqlite3.Connection, row: tuple[object, ...]) -> FinalEvaluation | None:
    (
        candidate_id,
        campaign_id,
        passed,
        metrics_json,
        recorded_at_utc,
        strategy_id,
        strategy_version,
        symbol,
        timeframe,
        total_net_profit,
        profit_factor,
        max_drawdown,
        max_drawdown_percent,
        total_trades,
        has_package,
        candidate_row_id,
        state,
    ) = row
    try:
        metrics = json.loads(raw_backtest_metrics_json(str(metrics_json)))
    except (TypeError, ValueError, json.JSONDecodeError):
        metrics = None
    if not isinstance(metrics, dict) or "total_net_profit" not in metrics:
        return None
    try:
        ratio = (
            return_to_max_drawdown(
                net_profit=float(total_net_profit), max_drawdown=float(max_drawdown)
            )
            if max_drawdown is not None
            else None
        )
    except (AnalyticsError, TypeError, ValueError):
        ratio = None
    verdict: Verdict = ("positive_inconclusive" if state == "CANDIDATE_POSITIVE_INCONCLUSIVE"
                        else "approved" if passed else "rejected")
    advisory = oos_sample_advisory_for_candidate(conn, int(candidate_row_id))
    return FinalEvaluation(
        candidate_id=str(candidate_id),
        campaign_id=str(campaign_id),
        verdict=verdict,
        completion="complete",
        evidence_integrity="verified" if metrics is not None else "inconclusive",
        final_oos_recorded_at_utc=str(recorded_at_utc),
        strategy_id=str(strategy_id),
        strategy_version=int(strategy_version),
        symbol=str(symbol),
        timeframe=str(timeframe),
        total_net_profit=float(total_net_profit),
        profit_factor=float(profit_factor) if profit_factor is not None else None,
        return_to_max_drawdown=ratio,
        max_drawdown=float(max_drawdown) if max_drawdown is not None else None,
        max_drawdown_percent=(
            float(max_drawdown_percent) if max_drawdown_percent is not None else None
        ),
        total_trades=int(total_trades),
        final_oos_metrics=metrics,
        approved_package_available=bool(has_package),
        oos_outcome=explain_oos_decision(str(metrics_json)).to_dict(),
        oos_sample_advisory=advisory.to_dict() if advisory else None,
    )


def list_final_evaluations(
    conn: sqlite3.Connection,
    *,
    verdict: Verdict | None,
    symbol: str | None,
    timeframe: str | None,
    campaign_id: str | None,
    search: str | None,
    limit: int,
    offset: int,
) -> tuple[list[FinalEvaluation], int, dict[str, int], list[FinalAssetCount]]:
    """Validate every eligible evidence row before counting or paging it."""
    rows = conn.execute(
        _BASE_QUERY + " ORDER BY o.recorded_at_utc DESC, c.candidate_id ASC"
    ).fetchall()
    evaluations = [item for row in rows if (item := _project(conn, row)) is not None]
    counts = {
        "approved": sum(item.verdict == "approved" for item in evaluations),
        "rejected": sum(item.verdict == "rejected" for item in evaluations),
        "positive_inconclusive": sum(
            item.verdict == "positive_inconclusive" for item in evaluations
        ),
        "total": len(evaluations),
    }
    needle = search.casefold() if search is not None else None
    filtered = [
        item
        for item in evaluations
        if (verdict is None or item.verdict == verdict)
        and (symbol is None or item.symbol == symbol)
        and (timeframe is None or item.timeframe == timeframe)
        and (campaign_id is None or item.campaign_id == campaign_id)
        and (
            needle is None
            or needle in item.candidate_id.casefold()
            or needle in item.strategy_id.casefold()
        )
    ]
    assets = Counter((item.symbol, item.timeframe) for item in filtered)
    asset_counts = [
        FinalAssetCount(symbol=asset_symbol, timeframe=asset_timeframe, count=count)
        for (asset_symbol, asset_timeframe), count in sorted(assets.items())
    ]
    return (filtered[offset : offset + limit], len(filtered), counts, asset_counts)


def get_final_evaluation(conn: sqlite3.Connection, candidate_id: str) -> FinalEvaluation | None:
    row = conn.execute(_BASE_QUERY + " AND c.candidate_id = ?", (candidate_id,)).fetchone()
    return _project(conn, row) if row is not None else None


__all__ = [
    "FinalAssetCount",
    "FinalEvaluation",
    "get_final_evaluation",
    "list_final_evaluations",
]
