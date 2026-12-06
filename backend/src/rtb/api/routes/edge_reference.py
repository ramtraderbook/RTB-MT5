"""Read-only reference sheets for one completed final evaluation."""

import sqlite3
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from rtb.api.deps import get_settings
from rtb.api.routes.final_results import _report_sources
from rtb.robustness.reference import load_monte_carlo_reference
from rtb.sensitivity.reference import load_sensitivity_reference
from rtb.serialization import sanitize_non_finite
from rtb.storage.evaluation_read_model import get_final_evaluation
from rtb.storage.final_results_report import _readonly_source

router = APIRouter()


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
        return sanitize_non_finite({
            'candidate_id': candidate_id,
            'source': {'id': source.source_id, 'label': source.label,
                       'campaign_id': source.campaign_id},
            'sensitivity': asdict(load_sensitivity_reference(conn, **ids)),
            'monte_carlo': asdict(load_monte_carlo_reference(conn, **ids)),
        })
    finally:
        conn.close()
