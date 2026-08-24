import sqlite3

import pytest
from backend.tests.test_storage_schema_migration_045 import (
    _insert_campaign,
    _insert_sensitivity,
    _stage_to_optimized,
    _stage_to_walk_forward_passed,
)

from rtb.storage import schema


def _insert_result(conn: sqlite3.Connection, table: str, candidate_id: int) -> None:
    columns, values = (
        ("fold_windows_json,fold_metrics_json,profitable_fold_fraction,"
         "max_fold_profit_share,passed", "'[]','[]',1.0,0.2,1")
        if table == "walk_forward_results"
        else ("backtest_id,passed,real_max_drawdown,result_json", "NULL,1,10.0,'{}'")
    )
    conn.execute(
        f"INSERT INTO {table} (candidate_id,{columns},recorded_at_utc) "
        f"VALUES (?,{values},'now')", (candidate_id,),
    )


def test_schema_47_admits_pre_oos_rows_only_from_optimized() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=46)
    _, optimized = _insert_campaign(conn, "optimized-47")
    _stage_to_optimized(conn, optimized)
    _, idea = _insert_campaign(conn, "idea-47")
    _, backtested = _insert_campaign(conn, "backtested-47")
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=?", (backtested,))
    conn.commit()
    assert schema.apply_migrations(conn, target_version=47) == 47
    for table in ("walk_forward_results", "monte_carlo_results"):
        _insert_result(conn, table, optimized)
        for candidate_id in (idea, backtested):
            with pytest.raises(sqlite3.IntegrityError, match="OPTIMIZED"):
                _insert_result(conn, table, candidate_id)


def test_existing_approved_legacy_candidate_remains_readable() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=46)
    campaign_id, candidate_id = _insert_campaign(conn, "approved-legacy-47")
    _stage_to_walk_forward_passed(conn, campaign_id, candidate_id)
    _insert_sensitivity(conn, candidate_id)
    conn.execute("UPDATE candidates SET state='SENSITIVITY_PASSED' WHERE id=?", (candidate_id,))
    _insert_result(conn, "monte_carlo_results", candidate_id)
    conn.execute("UPDATE candidates SET state='MONTE_CARLO_PASSED' WHERE id=?", (candidate_id,))
    conn.execute(
        "INSERT INTO approved_packages VALUES "
        "(NULL,?,'{}',printf('%064d',0),printf('%064d',1),'now')", (candidate_id,),
    )
    conn.execute("UPDATE candidates SET state='APPROVED_FOR_DEMO' WHERE id=?", (candidate_id,))
    conn.commit()
    assert schema.apply_migrations(conn, target_version=47) == 47
    assert conn.execute("SELECT state FROM candidates WHERE id=?", (candidate_id,)).fetchone() == (
        "APPROVED_FOR_DEMO",
    )
