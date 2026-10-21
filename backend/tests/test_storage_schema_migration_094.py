"""Offline synthetic migration contract, not native execution evidence."""
import sqlite3

from rtb.storage import schema


def test_094_adds_isolated_grants_and_one_use_reservations(tmp_path):
    conn = sqlite3.connect(tmp_path / "upgrade.db")
    try:
        schema.apply_migrations(conn, target_version=93)
        schema.apply_migrations(conn)
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        assert {"post_mint_validation_grants", "post_mint_validation_reservations"} <= tables
        fresh = sqlite3.connect(tmp_path / "fresh.db")
        try:
            schema.apply_migrations(fresh)
            query = ("SELECT type,name,tbl_name,sql FROM sqlite_master "
                     "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name")
            assert conn.execute(query).fetchall() == fresh.execute(query).fetchall()
            assert fresh.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        finally:
            fresh.close()
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        conn.close()
