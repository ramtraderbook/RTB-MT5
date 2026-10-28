"""Offline append-only claim correlation, not native execution evidence."""
import sqlite3

from rtb.storage import schema


def test_095_upgrades_094_to_same_canonical_fresh_schema(tmp_path):
    conn = sqlite3.connect(tmp_path / "upgrade.db")
    fresh = sqlite3.connect(tmp_path / "fresh.db")
    try:
        schema.apply_migrations(conn, target_version=94)
        before = conn.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall()
        schema.apply_migrations(conn, target_version=95)
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                            ("post_mint_validation_claim_links",)).fetchone() is not None
        assert conn.execute("SELECT * FROM schema_migrations WHERE version<=94 "
                            "ORDER BY version").fetchall() == before
        schema.apply_migrations(fresh, target_version=95)
        query = ("SELECT type,name,tbl_name,sql FROM sqlite_master "
                 "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name")
        assert conn.execute(query).fetchall() == fresh.execute(query).fetchall()
        assert conn.execute("PRAGMA user_version").fetchone() == (95,)
        for database in (conn, fresh):
            assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert database.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
        fresh.close()
