"""Explicit read-only audit for the planted-rowid block (change
`storage-nonpositive-rowid-detection`).

WHAT THIS DETECTS. The `*_no_reinsert_*` guards added by migrations 011,
012, 021, 022 and 023 each carry an arm of the form
`WHERE <rowid alias> = NEW.<rowid alias>`. That arm is what stops an
`INSERT OR REPLACE` from overwriting a committed row by re-supplying its
rowid.

It has a side effect its authors did not intend. When an `INSERT` OMITS
the rowid alias -- which every production writer in this codebase does
-- `NEW.<alias>` inside a `BEFORE INSERT` trigger is neither NULL nor
the rowid the row will eventually receive: SQLite 3.50.4 reports **-1**,
a placeholder for "unassigned". Measured, not assumed; see
`test_storage_rowid_audit.py`, which probes it rather than asserting it.

So on every sanctioned insert that arm evaluates
`<alias> = -1`. Normally no row carries a non-positive rowid and the arm
matches nothing. But SQLite permits negative rowids, so a single
deliberately planted row --
`INSERT INTO deals (id, ...) VALUES (-1, ...)` -- makes the guard match
on EVERY subsequent legitimate insert and refuse it. Permanently, and
for the whole table.

WHY THIS IS AN AUDIT AND NOT A FIX. No code path in this repository can
reach that state on its own: no production `INSERT` anywhere under
`backend/src/rtb` names a rowid column, and SQLite's own assignment is
always positive. Reaching it requires a deliberate write through a raw
connection to the database file -- the same adversary the guards exist
to resist. Correcting the guards themselves means DROPping and
recreating triggers an earlier migration created, a DDL shape migration
019's `_canonical_schema_sha256_after()` deliberately refuses
(`UnsupportedMigrationShapeError`); extending that helper is a change to
the attestation engine every other storage guarantee rests on, and is
not justified by a condition nothing can currently produce.

What is justified is making the condition DIAGNOSABLE. Without this, the
symptom is "ingestion suddenly refuses every write and the message says
the row already exists" -- which reads as data corruption and sends you
looking in the wrong place. With it, the answer is one call.

Migration 024's `baselines_no_reinsert_existing` already writes the arm
as `(NEW.id > 0 AND id = NEW.id)`, which is immune. This audit derives
the affected set from the live schema rather than from a hand-written
list, so a table stops being reported the moment its guard is corrected,
and a NEW table with the vulnerable shape is picked up with no edit
here.

This module is never called from `db.connect()`, mirroring
`rtb.storage.attestation`'s own discipline: an audit you must ask for,
so it can never turn into an implicit startup cost or an implicit
mutation.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

__all__ = [
    "BlockedTable",
    "NonPositiveRowidReport",
    "UncheckableTable",
    "audit_non_positive_rowids",
]

# `<col> INTEGER PRIMARY KEY` is the rowid alias. It is NOT always named
# `id` -- `schema_migrations`' is `version` -- so the column is read from
# the table's own DDL rather than assumed.
_ROWID_ALIAS = re.compile(r"(\w+)\s+INTEGER\s+PRIMARY\s+KEY", re.IGNORECASE)


def _vulnerable_arm(trigger_sql: str, alias: str) -> bool:
    """True when `trigger_sql` compares the rowid alias to `NEW.<alias>`
    WITHOUT the `NEW.<alias> > 0` qualifier that makes the arm ignore an
    insert which did not supply a rowid."""
    flat = " ".join(trigger_sql.split())
    escaped = re.escape(alias)
    compares = re.search(
        rf"\b{escaped}\s*=\s*NEW\.{escaped}\b", flat, re.IGNORECASE
    )
    return bool(compares) and not _is_qualified(flat, alias)


def _is_qualified(flat_trigger_sql: str, alias: str) -> bool:
    """True when the arm carries the `NEW.<alias> > 0` qualifier that
    makes it ignore an insert which did not supply a rowid."""
    return bool(
        re.search(
            rf"\bNEW\.{re.escape(alias)}\s*>\s*0\b",
            flat_trigger_sql,
            re.IGNORECASE,
        )
    )


@dataclass(frozen=True, slots=True)
class BlockedTable:
    """A guarded table that currently holds at least one non-positive
    rowid, so its `BEFORE INSERT` guard refuses every sanctioned insert."""

    table: str
    trigger: str
    rowid_column: str
    rowids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class UncheckableTable:
    """A table carrying a `BEFORE INSERT` guard that this audit could not
    evaluate. Reported rather than skipped: a silently dropped table
    would make a clean verdict mean less than it appears to."""

    table: str
    trigger: str
    reason: str


@dataclass(frozen=True, slots=True)
class NonPositiveRowidReport:
    """`verdict` is `'clean'` only when every table carrying a vulnerable
    guard arm was successfully checked and none holds a non-positive
    rowid. A single uncheckable table yields `'incomplete'`, never
    `'clean'` -- an audit that cannot see everything must not report
    that everything is fine.

    `immune` lists guarded tables whose arm already carries the
    `NEW.<alias> > 0` qualifier. It is informational, and it is what
    tells a reader the corrective work landed.
    """

    verdict: str
    blocked: tuple[BlockedTable, ...]
    uncheckable: tuple[UncheckableTable, ...]
    checked: tuple[str, ...]
    immune: tuple[str, ...]


def audit_non_positive_rowids(conn: sqlite3.Connection) -> NonPositiveRowidReport:
    """Report guarded tables holding a non-positive rowid.

    Read-only: issues `SELECT`s only, opens no transaction, and mutates
    nothing. Safe against a live database and against a read-only
    connection.

    Never called from `db.connect()`. Call it when ingestion begins
    refusing writes with an "already exists" message on a table whose
    row genuinely is new, or as a periodic integrity sweep.
    """
    triggers = conn.execute(
        "SELECT name, tbl_name, sql FROM sqlite_master "
        "WHERE type = 'trigger' AND sql LIKE '%BEFORE INSERT%' "
        "ORDER BY tbl_name, name"
    ).fetchall()

    blocked: list[BlockedTable] = []
    uncheckable: list[UncheckableTable] = []
    checked: list[str] = []
    immune: list[str] = []

    for trigger, table, trigger_sql in triggers:
        if trigger_sql is None:
            uncheckable.append(
                UncheckableTable(table, trigger, "trigger has no readable SQL")
            )
            continue

        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        if row is None or row[0] is None:
            uncheckable.append(
                UncheckableTable(table, trigger, "table has no readable DDL")
            )
            continue

        match = _ROWID_ALIAS.search(row[0])
        if match is None:
            # No inline rowid alias: either WITHOUT ROWID, or a composite
            # key. Neither can carry the vulnerable arm, so this is not a
            # gap -- but say so rather than passing over it in silence.
            continue
        alias = match.group(1)

        if not _vulnerable_arm(trigger_sql, alias):
            if _is_qualified(" ".join(trigger_sql.split()), alias):
                immune.append(table)
            continue

        try:
            found = conn.execute(
                f'SELECT "{alias}" FROM "{table}" WHERE "{alias}" <= 0 '
                f'ORDER BY "{alias}"'
            ).fetchall()
        except sqlite3.Error as exc:
            uncheckable.append(UncheckableTable(table, trigger, str(exc)))
            continue

        checked.append(table)
        if found:
            blocked.append(
                BlockedTable(table, trigger, alias, tuple(int(r[0]) for r in found))
            )

    if uncheckable:
        verdict = "incomplete"
    elif blocked:
        verdict = "blocked"
    else:
        verdict = "clean"

    return NonPositiveRowidReport(
        verdict=verdict,
        blocked=tuple(blocked),
        uncheckable=tuple(uncheckable),
        checked=tuple(checked),
        immune=tuple(sorted(set(immune))),
    )
