from __future__ import annotations

import sqlite3

from rtb.storage.schema import apply_migrations, latest_version


def test_divergence_decision_schema_is_additive_and_write_once() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)

    assert latest_version() == 59
    assert conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='divergence_incidents'"
    ).fetchone() == ("divergence_incidents",)
    assert conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='divergence_decisions'"
    ).fetchone() == ("divergence_decisions",)

    trigger = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='trigger' "
        "AND name='divergence_incidents_no_update'"
    ).fetchone()
    assert trigger is not None and "divergence incidents are immutable" in trigger[0]
