"""Explicit read-only audit for the planted-rowid block (change
`storage-nonpositive-rowid-detection`).

WHAT THIS DETECTS. The `*_no_reinsert_*` guards added by migrations 011,
021, 022 and 023 each carry an arm of the form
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

Migration 028 closes the denial: it consumes the SAME live-schema
inspection contract as this audit and recreates every vulnerable guard
with `NEW.<alias> > 0`. Keeping the audit remains useful for old database
versions, tampered schemas, and explicit integrity sweeps. No production
writer names a rowid column, so healthy latest-version databases report
the guarded tables as `immune` rather than `checked`.

Migration 024's `baselines_no_reinsert_existing` already writes the arm
as `(NEW.id > 0 AND id = NEW.id)`, which is immune. This audit derives
the affected set from the live schema rather than from a hand-written
list, so a table stops being reported the moment its guard is corrected,
and a NEW table with the vulnerable shape is picked up with no edit
here.

Migration 029 and explicit attestation at schema 29+ also use this module to
derive every guarded `INTEGER PRIMARY KEY` and UNIQUE identity. Missing
column identities receive a separate guard; expression identities are
reported as uncheckable and fail closed rather than being falsely attested.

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
    "GuardedRowidIdentity",
    "MissingGuardIdentity",
    "NonPositiveRowidReport",
    "UncheckableTable",
    "audit_non_positive_rowids",
    "inspect_rowid_guards",
    "inspect_missing_guard_identities",
    "qualify_rowid_guard_sql",
]

# `<col> INTEGER PRIMARY KEY` is the rowid alias. It is NOT always named
# `id` -- `schema_migrations`' is `version` -- so the column is read from
# the table's own DDL rather than assumed.
_ROWID_ALIAS = re.compile(r"(\w+)\s+INTEGER\s+PRIMARY\s+KEY", re.IGNORECASE)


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
class GuardedRowidIdentity:
    """One live trigger arm that guards a table's real rowid alias."""

    table: str
    trigger: str
    rowid_column: str
    trigger_sql: str
    qualified: bool


@dataclass(frozen=True, slots=True)
class MissingGuardIdentity:
    """A primary or UNIQUE identity absent from a guarded table's triggers."""

    table: str
    columns: tuple[str, ...]
    kind: str
    partial: bool
    predicate: str | None = None


def _identifier_pattern(identifier: str) -> str:
    escaped = re.escape(identifier)
    return rf'(?:"{escaped}"|`{escaped}`|\[{escaped}\]|\b{escaped}\b)'


def _comparison_pattern(column: str) -> str:
    identifier = _identifier_pattern(column)
    return (
        rf"(?:{identifier}\s*=\s*NEW\.{identifier}|"
        rf"NEW\.{identifier}\s*=\s*{identifier})"
    )


def _trigger_covers_identity(trigger_sql: str, columns: tuple[str, ...]) -> bool:
    """Conservatively recognize one equality arm for an identity.

    Composite identities must appear as one contiguous AND conjunction. This
    deliberately refuses ambiguous Boolean shapes instead of attesting them.
    """
    flat = " ".join(trigger_sql.split())
    if len(columns) == 1:
        return bool(re.search(_comparison_pattern(columns[0]), flat, re.IGNORECASE))
    forward = r"\s+AND\s+".join(_comparison_pattern(column) for column in columns)
    reverse = r"\s+AND\s+".join(
        _comparison_pattern(column) for column in reversed(columns)
    )
    return bool(re.search(f"(?:{forward}|{reverse})", flat, re.IGNORECASE))


def inspect_missing_guard_identities(
    conn: sqlite3.Connection,
) -> tuple[tuple[MissingGuardIdentity, ...], tuple[UncheckableTable, ...]]:
    """Derive PK/UNIQUE identities missing from live write-once guards.

    A table is in scope when at least one readable ``BEFORE INSERT`` trigger
    performs a self-table identity lookup. Every single-column INTEGER PRIMARY
    KEY and every SQLite UNIQUE index must then be represented by an equality
    arm in one of that table's guards. Expression indexes are refused because
    their identity cannot be recreated safely from column metadata.
    """
    rows = conn.execute(
        "SELECT name, tbl_name, sql FROM sqlite_master "
        "WHERE type = 'trigger' AND sql LIKE '%BEFORE INSERT%' "
        "ORDER BY tbl_name, name"
    ).fetchall()
    by_table: dict[str, list[tuple[str, str]]] = {}
    for trigger, table, trigger_sql in rows:
        if trigger_sql is not None:
            by_table.setdefault(table, []).append((trigger, trigger_sql))

    missing: list[MissingGuardIdentity] = []
    uncheckable: list[UncheckableTable] = []
    for table, triggers in sorted(by_table.items()):
        table_pattern = _identifier_pattern(table)
        identity_guards = [
            sql
            for _, sql in triggers
            if re.search(
                rf"\bFROM\s+{table_pattern}",
                sql,
                re.IGNORECASE,
            )
            and "NEW." in sql.upper()
            and "EXISTS" in sql.upper()
        ]
        if not identity_guards:
            continue

        table_info = conn.execute(
            f'PRAGMA table_info("{table.replace(chr(34), chr(34) * 2)}")'
        ).fetchall()
        pk_rows = sorted((row for row in table_info if row[5]), key=lambda row: row[5])
        identities: list[MissingGuardIdentity] = []
        if len(pk_rows) == 1 and str(pk_rows[0][2]).upper() == "INTEGER":
            identities.append(
                MissingGuardIdentity(table, (str(pk_rows[0][1]),), "primary", False)
            )

        for index_row in conn.execute(
            f'PRAGMA index_list("{table.replace(chr(34), chr(34) * 2)}")'
        ):
            if not index_row[2] or index_row[3] == "pk":
                continue
            index_name = str(index_row[1]).replace('"', '""')
            columns = tuple(
                row[2]
                for row in conn.execute(f'PRAGMA index_info("{index_name}")')
            )
            if not columns or any(column is None for column in columns):
                uncheckable.append(
                    UncheckableTable(
                        table,
                        str(index_row[1]),
                        "UNIQUE expression identity cannot be derived safely",
                    )
                )
                continue
            predicate: str | None = None
            if index_row[4]:
                index_sql_row = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?",
                    (str(index_row[1]),),
                ).fetchone()
                index_sql = index_sql_row[0] if index_sql_row is not None else None
                match = (
                    re.search(r"\bWHERE\b(?P<predicate>.+?)\s*;?\s*$", index_sql, re.I | re.S)
                    if index_sql is not None
                    else None
                )
                if match is None:
                    uncheckable.append(
                        UncheckableTable(
                            table,
                            str(index_row[1]),
                            "partial UNIQUE predicate cannot be derived safely",
                        )
                    )
                    continue
                predicate = match.group("predicate").strip()
            identities.append(
                MissingGuardIdentity(
                    table,
                    tuple(str(column) for column in columns),
                    "unique",
                    bool(index_row[4]),
                    predicate,
                )
            )

        for identity in identities:
            if not any(
                _trigger_covers_identity(sql, identity.columns)
                for sql in identity_guards
            ):
                missing.append(identity)

    return tuple(missing), tuple(uncheckable)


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


def inspect_rowid_guards(
    conn: sqlite3.Connection,
) -> tuple[tuple[GuardedRowidIdentity, ...], tuple[UncheckableTable, ...]]:
    """Derive guarded rowid identities from the live schema.

    The migration repair and the read-only audit intentionally share
    this contract so neither owns a hand-maintained table/trigger list.
    """
    triggers = conn.execute(
        "SELECT name, tbl_name, sql FROM sqlite_master "
        "WHERE type = 'trigger' AND sql LIKE '%BEFORE INSERT%' "
        "ORDER BY tbl_name, name"
    ).fetchall()
    identities: list[GuardedRowidIdentity] = []
    uncheckable: list[UncheckableTable] = []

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
            continue
        alias = match.group(1)
        flat = " ".join(trigger_sql.split())
        escaped = re.escape(alias)
        if re.search(rf"\b{escaped}\s*=\s*NEW\.{escaped}\b", flat, re.IGNORECASE):
            identities.append(
                GuardedRowidIdentity(
                    table=table,
                    trigger=trigger,
                    rowid_column=alias,
                    trigger_sql=trigger_sql,
                    qualified=_is_qualified(flat, alias),
                )
            )

    return tuple(identities), tuple(uncheckable)


def qualify_rowid_guard_sql(identity: GuardedRowidIdentity) -> str:
    """Return the trigger DDL with every vulnerable rowid arm qualified.

    Only the rowid comparison is wrapped; domain/UNIQUE identity arms
    and the original trigger body remain byte-for-byte otherwise.
    """
    if identity.qualified:
        return identity.trigger_sql
    alias = re.escape(identity.rowid_column)
    pattern = re.compile(
        rf"\b({alias})\s*=\s*NEW\.({alias})\b",
        re.IGNORECASE,
    )
    repaired, count = pattern.subn(
        lambda match: (
            f"(NEW.{identity.rowid_column} > 0 AND "
            f"{match.group(1)} = NEW.{match.group(2)})"
        ),
        identity.trigger_sql,
    )
    if count == 0:
        raise ValueError(
            f"trigger {identity.trigger!r} no longer contains its derived "
            f"{identity.rowid_column!r} rowid arm"
        )
    return repaired


def audit_non_positive_rowids(conn: sqlite3.Connection) -> NonPositiveRowidReport:
    """Report guarded tables holding a non-positive rowid.

    Read-only: issues `SELECT`s only, opens no transaction, and mutates
    nothing. Safe against a live database and against a read-only
    connection.

    Never called from `db.connect()`. Call it when ingestion begins
    refusing writes with an "already exists" message on a table whose
    row genuinely is new, or as a periodic integrity sweep.
    """
    blocked: list[BlockedTable] = []
    checked: list[str] = []
    immune: list[str] = []
    identities, uncheckable_items = inspect_rowid_guards(conn)
    uncheckable = list(uncheckable_items)

    for identity in identities:
        if identity.qualified:
            immune.append(identity.table)
            continue

        try:
            found = conn.execute(
                f'SELECT "{identity.rowid_column}" FROM "{identity.table}" '
                f'WHERE "{identity.rowid_column}" <= 0 '
                f'ORDER BY "{identity.rowid_column}"'
            ).fetchall()
        except sqlite3.Error as exc:
            uncheckable.append(
                UncheckableTable(identity.table, identity.trigger, str(exc))
            )
            continue

        checked.append(identity.table)
        if found:
            blocked.append(
                BlockedTable(
                    identity.table,
                    identity.trigger,
                    identity.rowid_column,
                    tuple(int(r[0]) for r in found),
                )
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
