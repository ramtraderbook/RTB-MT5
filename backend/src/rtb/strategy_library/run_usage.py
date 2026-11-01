"""SELECT-only projection of where one library strategy was RUN in one database.

The catalogue answers WHERE an EA was already evaluated -- campaign, symbol,
timeframe -- and whether that RUN reached a completed final evaluation. It never
restates a performance figure: the final-results report owns those.

Three append-only records name a RUN that used a strategy:

- `strategy_library_evaluation_links`: a reuse of a published version
  (integer campaign/candidate row ids, plus the RUN's own symbol/timeframe);
- `strategy_library_registration_pending`: an authoring RUN whose publication
  metadata is incomplete (public ids);
- `strategy_library_technical_evidence`: native checks recorded against a
  version by the RUN that produced them (public ids).

`None` means the library tables of this database could not be read, which is
unknown -- never the empty list that states "no recorded use".
"""

from __future__ import annotations

import json
import sqlite3

from rtb.storage.evaluation_read_model import get_final_evaluation

RunUsage = dict[str, object]


def project_run_usage(conn: sqlite3.Connection, library_strategy_id: str) -> list[RunUsage] | None:
    """Every RUN in `conn` that used `library_strategy_id`, ordered by campaign id."""
    try:
        return _project(conn, library_strategy_id)
    except sqlite3.Error:
        return None


def _project(conn: sqlite3.Connection, library_strategy_id: str) -> list[RunUsage]:
    version_ids = [row[0] for row in conn.execute(
        "SELECT version_id FROM strategy_library_versions WHERE library_strategy_id = ?",
        (library_strategy_id,),
    )]
    campaigns = {row[0]: (row[1], row[2]) for row in conn.execute(
        "SELECT id, campaign_id, spec_json FROM campaigns"
    )}
    candidates = {row[0]: row[1] for row in conn.execute("SELECT id, candidate_id FROM candidates")}
    runs: dict[str, dict[str, object]] = {}

    def note(campaign_id: str | None, candidate_id: str | None,
             symbol: str | None = None, timeframe: str | None = None) -> None:
        if not campaign_id:
            return
        run = runs.setdefault(campaign_id, {"candidates": [], "symbol": None, "timeframe": None})
        if candidate_id and candidate_id not in run["candidates"]:
            run["candidates"].append(candidate_id)
        run["symbol"] = run["symbol"] or symbol
        run["timeframe"] = run["timeframe"] or timeframe

    marks = ",".join("?" for _ in version_ids)
    if version_ids:
        for campaign_row, candidate_row, symbol, timeframe in conn.execute(
            "SELECT campaign_id, candidate_id, symbol, timeframe "
            f"FROM strategy_library_evaluation_links WHERE version_id IN ({marks}) ORDER BY id",
            version_ids,
        ):
            campaign = campaigns.get(campaign_row)
            campaign_id = campaign[0] if campaign else None
            note(campaign_id, candidates.get(candidate_row), symbol, timeframe)
        for campaign_id, candidate_id in conn.execute(
            "SELECT campaign_id, candidate_id FROM strategy_library_technical_evidence "
            f"WHERE version_id IN ({marks}) ORDER BY id",
            version_ids,
        ):
            note(campaign_id, candidate_id)
    for campaign_id, candidate_id in conn.execute(
        "SELECT campaign_id, candidate_id FROM strategy_library_registration_pending "
        "WHERE library_strategy_id = ? ORDER BY id",
        (library_strategy_id,),
    ):
        note(campaign_id, candidate_id)

    specs = {public: spec for public, spec in campaigns.values()}
    result: list[RunUsage] = []
    for campaign_id in sorted(runs):
        run = runs[campaign_id]
        symbol, timeframe = run["symbol"], run["timeframe"]
        if symbol is None or timeframe is None:
            spec_symbol, spec_timeframe = _spec_market(specs.get(campaign_id))
            symbol, timeframe = symbol or spec_symbol, timeframe or spec_timeframe
        candidate_id, verdict = _final(conn, run["candidates"])
        result.append({
            "campaign_id": campaign_id,
            "candidate_id": candidate_id,
            "symbol": symbol,
            "timeframe": timeframe,
            "final_verdict": verdict,
        })
    return result


def _final(conn: sqlite3.Connection, candidate_ids: list[str]) -> tuple[str | None, str | None]:
    """The candidate whose final evaluation completed, else the first one named."""
    for candidate_id in candidate_ids:
        evaluation = get_final_evaluation(conn, candidate_id)
        if evaluation is not None:
            return candidate_id, evaluation.verdict
    return (candidate_ids[0] if candidate_ids else None), None


def _spec_market(spec_json: object) -> tuple[str | None, str | None]:
    try:
        spec = json.loads(spec_json) if isinstance(spec_json, str) else None
    except ValueError:
        return None, None
    if not isinstance(spec, dict):
        return None, None
    symbol, timeframe = spec.get("symbol"), spec.get("timeframe")
    return (symbol if isinstance(symbol, str) and symbol else None,
            timeframe if isinstance(timeframe, str) and timeframe else None)
