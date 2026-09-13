"""Explicit migration-attestation audit for `rtb.storage` (change
`rtb-storage-migration-attestation`, audit finding R2-C7, PR2).

`verify_migration_attestation(conn)` is EXPLICIT-CALL-ONLY: it is never
invoked from `db.connect()`, from `schema.apply_migrations()`, or from
anywhere else in this codebase's own hot paths. `db.connect()` is the
hot path -- every process start, every test -- and a database no writer
has touched cannot drift between connects; this codebase treats audits
as deliberate, explicit acts (System-B philosophy), never a background
or automatic check (design.md, "Decision 6: Where verification runs").
See `test_storage_attestation.py`'s own source-scan test for the
structural guarantee that `db.connect()` never calls this function.

POST-COMMIT DETECTION, NOT PREVENTION: every mismatch this module can
report describes a database that has ALREADY committed the migration(s)
(or the hand-edit) that produced the drift, potentially long before this
audit call ran. Raising `MigrationLedgerMismatchError` here does not
undo, block, or roll back anything -- see that error's own docstring
(`errors.py`) for the identical guarantee stated from the error's side.

Import direction (design.md, "Import direction"): this module imports
`rtb.storage.schema` at module level; `schema.py` never imports this
module at module level (only a function-local import would ever be
permitted, to avoid a cycle -- none exists as of this change). This
module performs NO independent hashing or replay logic of its own:
`schema._script_sha256()` and `schema._canonical_schema_sha256()` are
`schema.py`'s own hashing primitives, called here, never
re-implemented; `_replay_canonical_hash_through()` likewise delegates
its entire traversal to `schema._replay_migrations_1_through()`
(JD5 fix, Judgment Day round 1, `rtb-storage-attestation-pr2` --
this function used to re-walk `MIGRATIONS` with its own loop, a second
implementation of the exact traversal `schema._replay_migrations_1_
through_18()` already performed) -- two copies of an attestation rule
would be exactly the drift hazard this change exists to prevent.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Literal

from rtb.storage import schema
from rtb.storage.errors import MigrationLedgerMismatchError

__all__ = ["AttestationReport", "verify_migration_attestation"]

AttestationVerdict = Literal["verified", "verified-blessed-genesis", "ledger-absent-pre-019"]
Migration063Provenance = Literal["canonical", "historical-exact", "not-applicable"]


@dataclass(frozen=True, slots=True)
class AttestationReport:
    """The result of a passing `verify_migration_attestation()` call --
    never constructed on a failure path, which raises
    `MigrationLedgerMismatchError` instead (see that function's own
    docstring for the full three-outcome breakdown).

    `verdict`:
      - `'verified'` -- the ledger is present, covers every version
        1..`schema_version` with no gaps, every row's `script_sha256`
        matches this codebase's current `MIGRATIONS` constants, and the
        live database's canonical schema hash equals a fresh in-memory
        replay of those same constants: a clean, unblemished match.
      - `'verified-blessed-genesis'` -- identical checks pass, EXCEPT
        the ledger carries at least one `source='blessed'` row: this
        database's genesis (migration 019's one-shot adoption) recorded
        an ACKNOWLEDGED, permanent deviation from what a clean replay
        would produce (see `schema._migration_019_backfill_sql()`'s own
        docstring). The live schema must equal the immutable `schema_sha256`
        on the current ledger row; intermediate blessed-lineage hashes are
        not replayable or independently adjudicated. A blessed genesis excuses only
        that SPECIFIC, acknowledged deviation, never an arbitrary later
        one; any other live schema on a blessed database still raises.
        A legitimate, verified state -- not a failure -- but a reader
        must never conflate it with plain `'verified'`.
      - `'ledger-absent-pre-019'` -- `schema_version` is below 19 and
        the `schema_migrations` table does not exist at all: a
        legitimate pre-ledger database that has simply never had
        migration 019 (verify-then-adopt) applied yet. Reported as its
        OWN distinguishable outcome, never silently folded into
        `'verified'` -- there is nothing here to attest yet.

    `schema_version` is `PRAGMA user_version` at the moment of the call.
    `executed_count`/`backfilled_count`/`blessed_count` are the ledger's
    own row counts by `source` (all zero for `'ledger-absent-pre-019'`,
    since no ledger exists to count)."""

    verdict: AttestationVerdict
    schema_version: int
    executed_count: int
    backfilled_count: int
    blessed_count: int
    migration_063_provenance: Migration063Provenance


def _ledger_table_exists(conn: sqlite3.Connection) -> bool:
    """Whether `schema_migrations` exists on `conn` right now -- a plain
    `sqlite_master` presence check, not a hashing/replay operation."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    return row is not None


def _replay_canonical_hash_through(target_version: int) -> str:
    """The canonical schema hash a fresh, in-memory replay of
    `schema.MIGRATIONS` (raw DDL only -- no ledger wrapper, no INSERT
    literals) would produce after applying every version
    1..`target_version`, in order.

    JD5 fix (Judgment Day round 1, `rtb-storage-attestation-pr2`): this
    used to re-walk the same replay loop `schema._replay_migrations_1_
    through_18()` already performs (that helper fixed at 18, serving
    only migration 019's own one-shot adoption decision), contradicting
    this module's own "no independent replay logic" docstring claim --
    only the hashing primitive was actually shared, not the traversal.
    Delegates entirely to `schema._replay_migrations_1_through()`, the
    single shared traversal both this function and `_replay_migrations_
    1_through_18()` are now built on -- this function performs no
    replay loop, and no hashing, of its own.

    JD-R2 fix (Judgment Day round 2, `rtb-storage-attestation-pr2`,
    R2-C7): `schema._replay_migrations_1_through()` returns an EMPTY
    tuple for any `target_version < 1` (its own replay loop breaks
    before appending a single lineage hash), so indexing `[-1]` on that
    empty tuple used to raise a bare `IndexError` instead of the
    documented `MigrationLedgerMismatchError`. The only way `verify_
    migration_attestation()` reaches this call with `target_version < 1`
    is a `schema_migrations` table that exists (so the ledger-absent
    early return is skipped) yet `PRAGMA user_version` reports 0 -- a
    ledger present with zero rows on a version-0 database, an incoherent
    state that can never arise through legitimate use (migration 019
    always creates the ledger table atomically with the version bump to
    19). Report it explicitly rather than let an untyped `IndexError`
    escape."""
    if target_version < 1:
        raise MigrationLedgerMismatchError(
            f"cannot replay migrations to establish a canonical hash for "
            f"target_version={target_version}: schema_migrations exists on this "
            "connection but PRAGMA user_version reports a value below 1, so there "
            "is no migration 1..target_version to replay -- the ledger table was "
            "created (or user_version was reset) outside migration 019's atomic "
            "adoption path. Detection only: this call cannot undo whatever "
            "produced this state (audit finding R2-C7, JD-R2)."
        )
    return schema._replay_migrations_1_through(target_version)[-1]


def verify_migration_attestation(conn: sqlite3.Connection) -> AttestationReport:
    """Explicit audit entry point (change `rtb-storage-migration-
    attestation`, audit finding R2-C7, PR2) -- NEVER called from `db.
    connect()`, `schema.apply_migrations()`, or any other hot path in
    this codebase; see this module's own docstring.

    Three distinguishable outcomes:

    1. Ledger absent AND `schema_version < 19` -- a legitimate pre-019
       database that has never been adopted. Returns an
       `AttestationReport` with `verdict='ledger-absent-pre-019'`
       rather than raising: this is not itself a failure, merely
       "nothing to attest yet".
    2. Ledger present, exact row coverage 1..`schema_version`, every
       row's `script_sha256` matches this codebase's current
       `MIGRATIONS` constants, except exact historical migration 063, and:
       (a) NO `source='blessed'` row exists and the live schema's
           canonical hash equals a fresh replay of those same
           constants (`verdict='verified'`); or
       (b) a `source='blessed'` row exists and the live schema's
           canonical hash equals the immutable `schema_sha256` on the
           current ledger row (`verdict='verified-blessed-genesis'`).
           Intermediate blessed-lineage schema hashes are not replayed or
           independently validated; a blessed database is NEVER reported as
           plain `'verified'`.
    3. Any other disagreement -- missing/extra ledger rows, a
       `script_sha256` that no longer matches this codebase's own
       constants, a `schema_version >= 19` database with NO ledger
       table at all (which should never happen through legitimate use --
       migration 019 always creates the table atomically with the
       version bump; its absence here means the table was dropped or
       `PRAGMA user_version` was tampered with directly), a
       live-vs-replay schema disagreement with no `'blessed'` row to
       explain it, or a live schema on a BLESSED database that does not
       match its current immutable ledger anchor -- raises
       `MigrationLedgerMismatchError`.

    POST-COMMIT DETECTION, NOT PREVENTION (see `errors.
    MigrationLedgerMismatchError`'s own docstring): every mismatch this
    function can report describes a database that already committed
    whatever produced the drift -- this call cannot undo, block, or
    roll back anything, only report it."""
    schema_version = schema.current_version(conn)
    ledger_exists = _ledger_table_exists(conn)

    if not ledger_exists:
        if schema_version < 19:
            return AttestationReport(
                verdict="ledger-absent-pre-019",
                schema_version=schema_version,
                executed_count=0,
                backfilled_count=0,
                blessed_count=0,
                migration_063_provenance="not-applicable",
            )
        raise MigrationLedgerMismatchError(
            f"schema_version is {schema_version} (>= 19) but no schema_migrations "
            "table exists on this connection -- the ledger was dropped, or "
            "PRAGMA user_version was tampered with directly, sometime after "
            "migration 019 committed. Detection only: this call cannot undo "
            "whatever produced this state (audit finding R2-C7)."
        )

    rows = conn.execute(
        "SELECT version, script_sha256, schema_sha256, source FROM schema_migrations "
        "ORDER BY version"
    ).fetchall()
    versions_present = [version for version, _script_hash, _schema_hash, _source in rows]
    expected_versions = list(range(1, schema_version + 1))
    if versions_present != expected_versions:
        raise MigrationLedgerMismatchError(
            f"schema_migrations does not exactly cover versions 1..{schema_version}: "
            f"found {versions_present}, expected {expected_versions}. Detection only "
            "-- whatever produced this gap already committed (audit finding R2-C7)."
        )

    if schema_version < 1:
        _replay_canonical_hash_through(schema_version)
    migrations_by_version = dict(schema.MIGRATIONS)
    blessed = any(row[3] == "blessed" for row in rows)
    provenance: Migration063Provenance = "not-applicable"
    if schema_version >= 63:
        historical_lineage = schema._replay_migrations_1_through(
            schema_version, historical_migration_063=True
        )
        row63 = rows[62]
        historical_tuple = (
            schema._script_sha256(schema.HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS),
            historical_lineage[62],
            "executed",
        )
        canonical_tuple = (
            schema._script_sha256(schema._MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS),
            _replay_canonical_hash_through(63),
            "executed",
        )
        if (row63[1], row63[3]) == (historical_tuple[0], "executed") and (
            blessed or tuple(row63[1:]) == historical_tuple
        ):
            provenance = "historical-exact"
        elif (row63[1], row63[3]) == (canonical_tuple[0], "executed") and (
            blessed or tuple(row63[1:]) == canonical_tuple
        ):
            provenance = "canonical"
        else:
            raise MigrationLedgerMismatchError(
                "migration-063 ledger tuple is neither canonical nor the exact historical lineage"
            )
    lineage = (
        schema._replay_migrations_1_through(schema_version, historical_migration_063=True)
        if provenance == "historical-exact"
        else schema._replay_migrations_1_through(schema_version)
    )
    for version, script_hash, schema_hash, source in rows:
        constant_text = migrations_by_version.get(version)
        if provenance == "historical-exact" and version == 63:
            constant_text = schema.HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS
        if constant_text is None:
            raise MigrationLedgerMismatchError(
                f"schema_migrations row for version {version} has no matching entry "
                "in this codebase's own MIGRATIONS tuple -- cannot attest a version "
                "this codebase does not know about (audit finding R2-C7)."
            )
        expected_script_hash = schema._script_sha256(constant_text)
        expected_source = "backfilled" if version < 19 else "executed"
        if version == 18 and blessed:
            expected_source = "blessed"
        if script_hash != expected_script_hash or source != expected_source or (
            not blessed and schema_hash != lineage[version - 1]
        ):
            raise MigrationLedgerMismatchError(
                f"schema_migrations row for version {version} records "
                f"script_sha256={script_hash!r}, but this codebase's current "
                f"MIGRATIONS constant for that version hashes to "
                f"{expected_script_hash!r} -- the recorded migration bytes no "
                "longer match this codebase's revision (or the ledger row itself "
                "was tampered with). Detection only -- the migration already "
                "committed (audit finding R2-C7)."
            )

    sources = [source for _version, _script_hash, _schema_hash, source in rows]
    executed_count = sources.count("executed")
    backfilled_count = sources.count("backfilled")
    blessed_count = sources.count("blessed")

    if schema_version >= 29:
        from rtb.storage.rowid_audit import inspect_missing_guard_identities

        missing, uncheckable = inspect_missing_guard_identities(conn)
        if missing or uncheckable:
            details = [
                f"{item.table}({', '.join(item.columns)}) [{item.kind}]"
                for item in missing
            ]
            details.extend(
                f"{item.trigger} on {item.table}: {item.reason}"
                for item in uncheckable
            )
            raise MigrationLedgerMismatchError(
                "schema version 29+ does not cover every guarded INTEGER PRIMARY "
                f"KEY and UNIQUE identity: {'; '.join(details)}. Refusing a false "
                "attestation."
            )

    replay_hash = lineage[-1]
    live_hash = schema._canonical_schema_sha256(conn)

    verdict: AttestationVerdict
    if blessed_count > 0:
        # Blessed lineage validates only its immutable current ledger anchor.
        # JD-R1 fix (Judgment Day round 2, `rtb-storage-attestation-pr2`,
        # R2-C7): the `next(...)` lookup above used to have no `default=`,
        # so on a ledger carrying a blessed row but no version-19 row it
        # raised an untyped `StopIteration` instead of the documented
        # `MigrationLedgerMismatchError`. That state IS reachable through
        # the exact tamper class this module exists to report: drop
        # `schema_migrations_no_delete`, delete row 19, set `PRAGMA
        # user_version = 18` -- the coverage gate above computes
        # `expected_versions = range(1, 19)` and passes, `blessed_count`
        # stays > 0, and this lookup then finds nothing. Report it
        # explicitly rather than let a bare `StopIteration` escape.
        recorded_schema_sha256_v19 = next(
            (schema_hash for version, _script_hash, schema_hash, _source in rows if version == 19),
            None,
        )
        if recorded_schema_sha256_v19 is None:
            raise MigrationLedgerMismatchError(
                f"schema_migrations carries a 'blessed' row but has no version=19 "
                f"row (versions present: {versions_present}) -- the version-19 row "
                "records the exact canonical hash the live database was expected "
                "to report at adoption time, and without it there is nothing to "
                "excuse this blessed genesis against. Detection only: this call "
                "cannot undo whatever produced this state (audit finding R2-C7, "
                "JD-R1)."
            )
        # Every later executed row records the exact result derived from
        # the live lineage. After a superseding migration, the v19 hash
        # is necessarily historical; the current row is the immutable
        # checkpoint that preserves the blessed deviation while still
        # detecting any post-commit edit.
        recorded_current_schema_sha256 = rows[-1][2]
        if live_hash == recorded_current_schema_sha256:
            verdict = "verified-blessed-genesis"
        else:
            raise MigrationLedgerMismatchError(
                f"live schema canonical hash ({live_hash}) does not match the "
                "schema_sha256 recorded on this ledger's current version "
                f"({recorded_current_schema_sha256}) -- this blessed "
                "genesis excuses only the SPECIFIC, acknowledged deviation recorded "
                "when migration 019 committed, never an arbitrary later drift. "
                "Detection only: this call cannot undo the edit, only report it "
                "(audit finding R2-C7, JD1)."
            )
    elif replay_hash == live_hash:
        verdict = "verified"
    else:
        raise MigrationLedgerMismatchError(
            f"live schema canonical hash ({live_hash}) does not match a fresh "
            f"in-memory replay of MIGRATIONS 1..{schema_version} ({replay_hash}), "
            "and the ledger records no acknowledged 'blessed' row to explain the "
            "divergence -- the live schema was hand-edited after migration "
            f"{schema_version} already committed. Detection only: this call "
            "cannot undo the edit, only report it (audit finding R2-C7)."
        )

    return AttestationReport(
        verdict=verdict,
        schema_version=schema_version,
        executed_count=executed_count,
        backfilled_count=backfilled_count,
        blessed_count=blessed_count,
        migration_063_provenance=provenance,
    )
