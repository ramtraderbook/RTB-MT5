from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import schema
from rtb.storage.attestation import verify_migration_attestation


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def test_v35_upgrades_additively_to_request_workflow() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=35)
    before = _tables(conn)

    schema.apply_migrations(conn, target_version=36)

    assert schema.current_version(conn) == 36
    assert _tables(conn) - before == {
        "research_requests",
        "research_request_checkpoints",
        "research_request_actions",
    }
    assert verify_migration_attestation(conn).verdict == "verified"


@pytest.mark.parametrize(
    "table",
    ["research_requests", "research_request_checkpoints", "research_request_actions"],
)
def test_request_workflow_tables_refuse_update_and_delete(table: str) -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn)
    triggers = {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?",
            (table,),
        )
    }
    assert any(name.endswith("no_update") or "identity_write_once" in name for name in triggers)
    assert any(name.endswith("no_delete") for name in triggers)
    assert any("no_reinsert_identity" in name for name in triggers)
