"""Schema inventories derived from the migration definition under test."""

import sqlite3

from rtb.storage import schema


def tables_at(version: int) -> set[str]:
    conn = sqlite3.connect(":memory:")
    try:
        schema.apply_migrations(conn, target_version=version)
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        }
    finally:
        conn.close()
