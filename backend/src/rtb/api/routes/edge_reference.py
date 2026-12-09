"""Read-only reference sheets for one completed final evaluation."""

import json
import sqlite3
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from rtb.api.deps import get_settings
from rtb.api.routes.final_results import _report_sources
from rtb.robustness.reference import load_monte_carlo_reference
from rtb.sensitivity.reference import load_sensitivity_reference
from rtb.serialization import sanitize_non_finite
from rtb.storage.backtest_snapshots import snapshot_projection
from rtb.storage.campaigns import CandidateBacktestRepository, SensitivityResultRepository
from rtb.storage.evaluation_read_model import get_final_evaluation
from rtb.storage.final_results_report import _readonly_source
from rtb.storage.repositories import BacktestRepository

router = APIRouter()


def _recorded_model(conn: sqlite3.Connection, candidate_id: str, backtest_id: int,
                    stage: str) -> int | None:
    """Use only a uniquely resolved, validated snapshot of this exact run and stage."""
    try:
        projection = snapshot_projection(conn, backtest_id)
    except sqlite3.Error:
        return None
    if not projection['available']:
        return None
    identity = projection['identity']
    backtest = BacktestRepository(conn).get(backtest_id)
    if (identity['candidate_id'] != candidate_id or identity['stage'] != stage
            or identity['run_identity'] != backtest.run_hash):
        return None
    fact = projection['context']['model']
    value = fact.get('value')
    return value if fact.get('status') == 'available' and type(value) is int else None


@router.get('/final-results-report/sources/{source_id}/{candidate_id}/edge-reference')
def get_edge_reference(
    source_id: str, candidate_id: str, settings: Annotated[object, Depends(get_settings)]
) -> dict:
    source = next((s for s in _report_sources(settings) if s.source_id == source_id), None)
    if source is None:
        raise HTTPException(status_code=404, detail='completed final evaluation not found')
    try:
        conn = _readonly_source(source)
    except (OSError, sqlite3.DatabaseError, ValueError) as exc:
        raise HTTPException(status_code=404, detail='completed final evaluation not found') from exc
    try:
        item = get_final_evaluation(conn, candidate_id)
        if item is None or (
            source.campaign_id is not None and item.campaign_id != source.campaign_id
        ):
            raise HTTPException(status_code=404, detail='completed final evaluation not found')
        row = conn.execute('SELECT id, campaign_id FROM candidates WHERE candidate_id=?',
                           (candidate_id,)).fetchone()
        ids = {'candidate_row_id': row[0], 'campaign_row_id': row[1]}
        sensitivity = asdict(load_sensitivity_reference(conn, **ids))
        monte_carlo = asdict(load_monte_carlo_reference(conn, **ids))
        sensitivity['provenance'] = None
        monte_carlo['provenance'] = None
        if sensitivity['available']:
            evidence = SensitivityResultRepository(conn).get(row[0])
            points = json.loads(evidence.grid_metrics_json)
            models = []
            for point in points:
                stage = f"sensitivity:{point['index']}"
                bound = CandidateBacktestRepository(conn).get(row[0], stage)
                models.append(_recorded_model(conn, candidate_id, bound, stage)
                              if bound is not None and bound == point.get('backtest_id') else None)
            sensitivity_model = models[0] if models and all(
                model is not None and model == models[0] for model in models
            ) else None
            sensitivity['provenance'] = {
                'model': sensitivity_model,
                'from_utc': evidence.evaluation_from_utc,
                'to_utc': evidence.evaluation_to_utc,
                'grid_points': len(json.loads(evidence.grid_points_json)),
            }
        if monte_carlo['available']:
            baseline = CandidateBacktestRepository(conn).get_evidence(row[0], 'sensitivity:0')
            backtest = BacktestRepository(conn).get(baseline.backtest_id)
            monte_carlo['provenance'] = {
                'backtest_id': baseline.backtest_id, 'stage': 'sensitivity:0',
                'model': _recorded_model(conn, candidate_id, baseline.backtest_id,
                                         'sensitivity:0'),
                'from_utc': baseline.evaluation_from_utc,
                'to_utc': baseline.evaluation_to_utc, 'trade_count': backtest.total_trades,
                'deal_count': None,
            }
        return sanitize_non_finite({
            'candidate_id': candidate_id,
            'source': {'id': source.source_id, 'label': source.label,
                       'campaign_id': source.campaign_id},
            'sensitivity': sensitivity,
            'monte_carlo': monte_carlo,
        })
    finally:
        conn.close()
