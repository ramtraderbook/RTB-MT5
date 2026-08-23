from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import schema


def test_migration_044_adds_write_once_campaign_true_walk_forward_binding() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn, target_version=43)
    conn.execute(
        "INSERT INTO campaigns "
        "(campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,"
        "created_at_utc) VALUES ('c','{}','{}','a','b','c','d','e','f','ACTIVE','now')"
    )
    conn.commit()

    assert schema.apply_migrations(conn, target_version=44) == 44
    conn.execute(
        "INSERT INTO campaign_true_walk_forward_configs VALUES (1,'{}','now')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute(
            "UPDATE campaign_true_walk_forward_configs SET config_json='[]'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("DELETE FROM campaign_true_walk_forward_configs")
