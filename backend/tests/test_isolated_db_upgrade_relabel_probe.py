"""Independent L11/S4 row-verification boundaries; synthetic SQLite rows."""
import sqlite3
from types import SimpleNamespace

import pytest

from rtb.storage import isolated_upgrade as u

TABLE = "operator_job_watchdog_policies"
OLD = ("job", 120.0, "environment", None, b"\x00\xff")
NEW = ("job", 120.0, "legacy_environment", None, b"\x00\xff")


@pytest.mark.parametrize(
    "table,version,before,after,accepted",
    [
        (TABLE, 67, [OLD], [NEW], True),
        (TABLE, 66, [OLD], [NEW], True),
        (TABLE, 68, [OLD], [NEW], False),
        (TABLE, 97, [OLD], [NEW], False),
        (TABLE, 67, [OLD], [OLD], False),
        (TABLE, 67, [OLD], [("job", 120.0, "admission", None, b"\x00\xff")], False),
        (TABLE, 67, [("job", 120.0, "admission", None, b"\x00\xff")], [NEW], False),
        (TABLE, 67, [("job", 120.0, "Environment", None, b"\x00\xff")], [NEW], False),
        (TABLE, 67, [("job", 120.0, b"environment", None, b"\x00\xff")], [NEW], False),
        (TABLE, 67, [OLD], [("job", 121.0, "legacy_environment", None, b"\x00\xff")], False),
        (TABLE, 67, [OLD], [("job", 120.0, "legacy_environment", "", b"\x00\xff")], False),
        (TABLE, 67, [OLD], [("job", 120.0, "legacy_environment", None, "b'\x00\xff'")], False),
        (TABLE, 67, [OLD], [], False),
        (TABLE, 67, [], [NEW], False),
        (TABLE, 67, [OLD, OLD], [NEW], False),
        (TABLE, 67, [OLD], [NEW, NEW], False),
        (TABLE, 67, [OLD, OLD], [NEW, NEW], True),
        ("other_results", 67, [OLD], [NEW], False),
        ("other_results", 67, [OLD], [OLD], True),
        ("other_results", 67, [], [], True),
        ("other_results", 67, [OLD, OLD], [OLD], False),
        ("other_results", 67, [OLD], [OLD, OLD], False),
        ("other_results", 67, [OLD], [("job", 120.00000000000001, "environment", None,
                                     b"\x00\xff")], False),
    ],
)
def test_exact_exception_and_multiset(tmp_path, monkeypatch, table, version,
                                     before, after, accepted):
    backup = tmp_path / "reference.db"
    reference = sqlite3.connect(backup)
    migrated = sqlite3.connect(":memory:")
    try:
        for conn, rows in ((reference, before), (migrated, after)):
            conn.execute(f'CREATE TABLE "{table}" (job, amount, source, nullable, blob)')
            conn.executemany(f'INSERT INTO "{table}" VALUES (?,?,?,?,?)', rows)
            conn.commit()
        monkeypatch.setattr(u, "verify_migration_attestation",
                            lambda _conn: SimpleNamespace(verdict="verified"))
        if accepted:
            u._verify(migrated, backup, version)
        else:
            with pytest.raises(RuntimeError, match=f"stored rows in table {table} changed"):
                u._verify(migrated, backup, version)
    finally:
        reference.close()
        migrated.close()


def test_order_and_scalar_representations_are_lossless(tmp_path, monkeypatch):
    backup = tmp_path / "reference.db"
    reference = sqlite3.connect(backup)
    migrated = sqlite3.connect(":memory:")
    rows = [(None,), (b"\x00\xff",), ("None",), (1.25,), (1.2500000000000002,),
            (float("inf"),), (float("-inf"),), (5e-324,), (0,), ("b'\x00\xff'",)]
    rows += rows[:3]
    try:
        for conn, population in ((reference, rows), (migrated, list(reversed(rows)))):
            conn.execute("CREATE TABLE other_results(value)")
            conn.executemany("INSERT INTO other_results VALUES (?)", population)
            conn.commit()
        monkeypatch.setattr(u, "verify_migration_attestation",
                            lambda _conn: SimpleNamespace(verdict="verified"))
        u._verify(migrated, backup, 67)
        migrated.execute("DELETE FROM other_results WHERE rowid=1")
        migrated.commit()
        with pytest.raises(RuntimeError, match="stored rows in table other_results changed"):
            u._verify(migrated, backup, 67)
        assert sqlite3.connect(":memory:").execute("SELECT ?", (float("nan"),)).fetchone() \
            == (None,)
    finally:
        reference.close()
        migrated.close()
