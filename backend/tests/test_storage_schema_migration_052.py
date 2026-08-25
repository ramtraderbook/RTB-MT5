"""Migration 052 makes real-tick admission explicit without rewriting history."""

from __future__ import annotations

import json
import sqlite3

import pytest

from rtb.storage import schema


def _campaign(conn: sqlite3.Connection, name: str) -> int:
    limits = json.dumps(
        {
            "max_candidates": 1,
            "max_generations": 1,
            "max_optimization_passes": 1,
            "max_campaign_runtime_seconds": 1,
            "max_parameter_count": 1,
            "max_strategy_complexity_score": 1,
        }
    )
    return conn.execute(
        "INSERT INTO campaigns VALUES(NULL,?,?,?,'a','b','b','c','c','d','ACTIVE','now') "
        "RETURNING id",
        (name, "{}", limits),
    ).fetchone()[0]


def test_v52_preserves_populated_history_as_explicit_legacy_and_stays_write_once() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn, target_version=51)
    historical = _campaign(conn, "historical")
    conn.execute(
        "INSERT INTO campaign_robustness_configs VALUES(NULL,?,?,?,?,?,?)",
        (historical, "{}", "{}", "{}", "{}", "before"),
    )
    conn.commit()

    assert schema.apply_migrations(conn, target_version=52) == 52
    assert conn.execute(
        "SELECT real_tick_admission_policy FROM campaign_robustness_configs"
    ).fetchone() == ("legacy-unspecified",)
    current = _campaign(conn, "current")
    conn.execute(
        "INSERT INTO campaign_robustness_configs VALUES(NULL,?,?,?,?,?,?,?)",
        (current, "{}", "{}", "{}", "{}", "after", "real-ticks-only"),
    )
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute(
            "UPDATE campaign_robustness_configs SET real_tick_admission_policy="
            "'real-ticks-only' WHERE campaign_id=?",
            (historical,),
        )
