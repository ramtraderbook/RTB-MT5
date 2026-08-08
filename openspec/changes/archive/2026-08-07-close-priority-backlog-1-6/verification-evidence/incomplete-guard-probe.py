from __future__ import annotations

import sqlite3

from rtb.storage import schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.rowid_audit import audit_non_positive_rowids


connection = sqlite3.connect(":memory:")
schema.apply_migrations(connection, target_version=18)
connection.executescript(
    """
    CREATE TABLE incomplete_guard (
        id INTEGER PRIMARY KEY,
        code TEXT NOT NULL UNIQUE
    );
    CREATE TRIGGER incomplete_guard_no_reinsert_existing
    BEFORE INSERT ON incomplete_guard
    WHEN EXISTS (
        SELECT 1 FROM incomplete_guard WHERE id = NEW.id
    )
    BEGIN
        SELECT RAISE(ABORT, 'identity exists');
    END;
    """
)
schema.apply_migrations(
    connection,
    target_version=19,
    adopt_mismatched_schema=True,
)
schema.apply_migrations(connection)

print("version", schema.current_version(connection))
print("attestation", verify_migration_attestation(connection).verdict)
print("rowid", audit_non_positive_rowids(connection))
print(
    connection.execute(
        "SELECT sql FROM sqlite_master "
        "WHERE type='trigger' "
        "AND name='incomplete_guard_no_reinsert_existing'"
    ).fetchone()[0]
)
