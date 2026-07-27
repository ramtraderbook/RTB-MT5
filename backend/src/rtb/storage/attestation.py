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
`schema.py`'s own primitives, called here, never re-implemented -- two
copies of an attestation rule would be exactly the drift hazard this
change exists to prevent.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Literal

from rtb.storage import schema
from rtb.storage.errors import MigrationLedgerMismatchError

__all__ = ["AttestationReport", "verify_migration_attestation"]

AttestationVerdict = Literal["verified", "verified-blessed-genesis", "ledger-absent-pre-019"]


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
        docstring). A legitimate, verified state -- not a failure -- but
        a reader must never conflate it with plain `'verified'`.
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
    1..`target_version`, in order. The ONLY hashing step is
    `schema._canonical_schema_sha256()`, called verbatim -- this
    function performs no hashing of its own. Mirrors the replay
    technique `schema._replay_migrations_1_through_18()` already uses
    for the PR1a adoption path, generalized to an arbitrary target
    version (that helper is fixed at 18 because it serves ONLY
    migration 019's own one-shot adoption decision)."""
    replay_conn = sqlite3.connect(":memory:")
    try:
        for version, sql_script in schema.MIGRATIONS:
            if version > target_version:
                break
            replay_conn.executescript(sql_script)
        return schema._canonical_schema_sha256(replay_conn)
    finally:
        replay_conn.close()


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
       `MIGRATIONS` constants, and the live schema's canonical hash
       either (a) equals a fresh replay of those same constants
       (`verdict='verified'`), or (b) does not, but the ledger records
       WHY via an acknowledged `source='blessed'` row
       (`verdict='verified-blessed-genesis'`).
    3. Any other disagreement -- missing/extra ledger rows, a
       `script_sha256` that no longer matches this codebase's own
       constants, a `schema_version >= 19` database with NO ledger
       table at all (which should never happen through legitimate use --
       migration 019 always creates the table atomically with the
       version bump; its absence here means the table was dropped or
       `PRAGMA user_version` was tampered with directly), or a
       live-vs-replay schema disagreement with no `'blessed'` row to
       explain it -- raises `MigrationLedgerMismatchError`.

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
            )
        raise MigrationLedgerMismatchError(
            f"schema_version is {schema_version} (>= 19) but no schema_migrations "
            "table exists on this connection -- the ledger was dropped, or "
            "PRAGMA user_version was tampered with directly, sometime after "
            "migration 019 committed. Detection only: this call cannot undo "
            "whatever produced this state (audit finding R2-C7)."
        )

    rows = conn.execute(
        "SELECT version, script_sha256, source FROM schema_migrations ORDER BY version"
    ).fetchall()
    versions_present = [version for version, _script_hash, _source in rows]
    expected_versions = list(range(1, schema_version + 1))
    if versions_present != expected_versions:
        raise MigrationLedgerMismatchError(
            f"schema_migrations does not exactly cover versions 1..{schema_version}: "
            f"found {versions_present}, expected {expected_versions}. Detection only "
            "-- whatever produced this gap already committed (audit finding R2-C7)."
        )

    migrations_by_version = dict(schema.MIGRATIONS)
    for version, script_hash, _source in rows:
        constant_text = migrations_by_version.get(version)
        if constant_text is None:
            raise MigrationLedgerMismatchError(
                f"schema_migrations row for version {version} has no matching entry "
                "in this codebase's own MIGRATIONS tuple -- cannot attest a version "
                "this codebase does not know about (audit finding R2-C7)."
            )
        expected_script_hash = schema._script_sha256(constant_text)
        if script_hash != expected_script_hash:
            raise MigrationLedgerMismatchError(
                f"schema_migrations row for version {version} records "
                f"script_sha256={script_hash!r}, but this codebase's current "
                f"MIGRATIONS constant for that version hashes to "
                f"{expected_script_hash!r} -- the recorded migration bytes no "
                "longer match this codebase's revision (or the ledger row itself "
                "was tampered with). Detection only -- the migration already "
                "committed (audit finding R2-C7)."
            )

    sources = [source for _version, _script_hash, source in rows]
    executed_count = sources.count("executed")
    backfilled_count = sources.count("backfilled")
    blessed_count = sources.count("blessed")

    replay_hash = _replay_canonical_hash_through(schema_version)
    live_hash = schema._canonical_schema_sha256(conn)

    verdict: AttestationVerdict
    if replay_hash == live_hash:
        verdict = "verified"
    elif blessed_count > 0:
        verdict = "verified-blessed-genesis"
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
    )
