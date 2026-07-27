"""`rtb.storage` error types.

`StorageError` is the base for every typed error raised by
`rtb.storage`. `SchemaDowngradeError` and `UnknownSchemaVersionError`
are raised by `schema.apply_migrations()` — a downgrade or a request
for a schema version this codebase doesn't know about is always an
explicit exception, never a silent no-op or partial migration
(spec `strategy-persistence`, requirement "Migrations Are Additive and
Forward-Only"). `DuplicateStrategyVersionError` and
`DuplicateMagicNumberError` are raised by
`repositories.StrategyRepository.register()` when, respectively, the
`(strategy_id, version)` pair or the `magic_number` is already
registered (spec `strategy-persistence`, requirements "Strategies Are
Registered With Identity Fields" and "A New Strategy Version Is a New
Row Sharing Strategy-ID Lineage" — `strategy_id` is the stable lineage
key shared across versions; `magic_number` is unique per version).

`OOSWriteOnceViolationError` and `MissingLimitsError` (Phase 4,
`campaigns.py`) are additive: `OOSWriteOnceViolationError` is the
repository-layer refusal that mirrors the migration-002 write-once
triggers on `oos_results`/`candidates` (design decision "Enforcement
depth: 4 layers" — schema `UNIQUE` + `RAISE` triggers + repository
refusal + state-machine guard); `MissingLimitsError` is raised by
`CampaignRepository.create()` when any of the six required campaign
limits is absent or non-positive (spec `campaign-limits`, requirement
"Every Campaign MUST Declare All Six Limits at Creation").

`InvalidCandidateStateError` (Judgment Day ROUND-2 fix, change
`phase-4-campaign-state-machine`) is raised by
`campaigns.CandidateRepository.create()` when `state` is anything other
than the legitimate initial candidate state (`IDEA`) — repository-layer
defense in depth on top of migration 002's
`candidates_insert_must_be_initial_state` BEFORE INSERT trigger, which
enforces the same invariant independently, even against raw SQL that
bypasses this repository entirely (round-2 CONFIRMED finding: the
round-1 state-binding triggers were UPDATE-only, so INSERT-based paths —
including `INSERT OR REPLACE`, which is DELETE+INSERT — could still
fabricate a candidate that starts life already passed/approved).

`BaselineLineageMismatchError` (Judgment Day forensic R1 fix, change
`phase-3-jd-r1-integrity`) is raised by `repositories.BaselineRepository
.approve()` and `.create()` when the given `backtest_id` belongs to a
DIFFERENT `strategy_id` lineage than the baseline being written —
neither the schema's FK on `backtests` nor the partial unique index on
`baselines` catches a baseline pointing at some OTHER lineage's
backtest row; this is checked explicitly, in the same transaction as
the insert.

`StrategyBindingMismatchError` (Judgment Day forensic R1 fix, change
`phase-3-jd-r1-integrity`) is raised by `rtb.storage.ingest.
ingest_report()` when the caller-supplied `StrategyBinding`'s
`magic_number`/`symbol`/`timeframe` contradicts the ALREADY-REGISTERED
`strategies` row for `(binding.strategy_id, binding.version)` — the
`backtests` table's own foreign key only checks that the
`(strategy_id, version)` pair exists, not that the rest of the binding
agrees with what was actually registered for it.

`TransactionLockError` (Judgment Day forensic R1 fix, change
`phase-3-jd-r1-integrity`) is raised by `db.transaction()` when its own
`BEGIN IMMEDIATE` hits a locked/busy database — translating what would
otherwise be a raw `sqlite3.OperationalError` escaping from OUTSIDE the
function's `try` block into the same typed-error discipline every other
`rtb.storage` failure mode already follows.

`StrategyDesignStateError` (change `rtb-flow-generation-front`, Slice
4a, migration 015) is raised by `strategy_designs.
StrategyDesignRepository.finalize_generated()`/`.finalize_failed()` when
the CAS `UPDATE strategy_designs SET ... WHERE design_id = ? AND status
= 'DRAFTED'` affects `rowcount != 1` — the design row is stale
(concurrently finalized already), already terminal, or does not exist
at all. Mirrors `OOSWriteOnceViolationError`'s repository-layer refusal
shape: the underlying migration-015 `strategy_designs_terminal_
immutable` trigger enforces the identical write-once invariant
independently, even against raw SQL that bypasses this repository
entirely.

`SchemaAttestationMismatchError` and `MigrationLedgerMismatchError`
(change `rtb-storage-migration-attestation`, audit finding R2-C7) are
the two typed errors closing the gap where `PRAGMA user_version` alone
cannot distinguish a correctly-migrated database from a hand-edited or
partially-applied one. `SchemaAttestationMismatchError` is raised only
by `schema.apply_migrations()`, and only while migration 019 is
performing its one-shot verify-then-adopt of a pre-existing v18
database: the live schema's canonical hash disagrees with an in-memory
replay of migrations 1..18, and the caller did not pass
`adopt_mismatched_schema=True`. It is raised BEFORE any SQL string for
the adoption script is even constructed — the same no-mutation-before-
raise discipline `SchemaDowngradeError` already follows.
`MigrationLedgerMismatchError` is a DIFFERENT failure mode with a
DIFFERENT timing guarantee: it is raised only by the explicit audit
entry point, `attestation.verify_migration_attestation()` — never by
`apply_migrations()` — when a ledger row's recorded hash no longer
matches this codebase's current `MIGRATIONS` constants or the live
schema. By construction this is POST-COMMIT detection, not prevention:
the migration(s) that produced the drift this error reports already
committed, potentially long before the audit call that raises it.
"""

from __future__ import annotations

__all__ = [
    "BaselineLineageMismatchError",
    "DuplicateMagicNumberError",
    "DuplicateStrategyVersionError",
    "InvalidCampaignWindowError",
    "InvalidCandidateStateError",
    "MigrationLedgerMismatchError",
    "MissingLimitsError",
    "OOSWriteOnceViolationError",
    "SchemaAttestationMismatchError",
    "SchemaDowngradeError",
    "StorageError",
    "StrategyBindingMismatchError",
    "StrategyDesignStateError",
    "TransactionLockError",
    "UnknownSchemaVersionError",
    "UnsupportedMigrationShapeError",
]


class StorageError(Exception):
    """Base class for every typed error raised by `rtb.storage`."""


class SchemaDowngradeError(StorageError):
    """Raised when `apply_migrations()` is asked to move the schema to a
    version older than the database's current `PRAGMA user_version`.

    Raised BEFORE any statement that could mutate the database — the
    current version is read once, compared, and the function returns
    without touching `user_version` or any table (spec
    `strategy-persistence`, scenario "downgrade attempt raises explicit
    error, no mutation").
    """


class UnknownSchemaVersionError(StorageError):
    """Raised when `apply_migrations()` is asked for a `target_version`
    higher than the newest version this codebase's `MIGRATIONS` tuple
    knows how to reach."""


class SchemaAttestationMismatchError(StorageError):
    """Raised by `schema.apply_migrations()` (change
    `rtb-storage-migration-attestation`, audit finding R2-C7) when
    migration 019's one-shot verify-then-adopt of a pre-existing
    `PRAGMA user_version` 18 database finds that the live schema's
    canonical hash does NOT match an in-memory replay of migrations
    1..18, and the caller did not pass `apply_migrations(conn,
    adopt_mismatched_schema=True)`.

    Raised BEFORE any statement that could mutate the database — the
    replay-vs-live comparison runs and the mismatch is detected before
    the adoption script is even built, so on this path `PRAGMA
    user_version` stays at 18, the `schema_migrations` ledger table is
    never created, and no other table is touched (mirrors
    `SchemaDowngradeError`'s own no-mutation-before-raise discipline).
    The caller may retry with `adopt_mismatched_schema=True` to record
    the observed drift as a `source='blessed'` ledger row instead of
    refusing outright — see `apply_migrations()`'s own docstring."""


class MigrationLedgerMismatchError(StorageError):
    """Raised ONLY by `attestation.verify_migration_attestation()`
    (change `rtb-storage-migration-attestation`, audit finding R2-C7,
    PR2) — NEVER by `schema.apply_migrations()` — when an explicit
    audit call finds a `schema_migrations` ledger row whose recorded
    `script_sha256` no longer matches this codebase's current
    `MIGRATIONS` constants, or the live schema's canonical hash
    disagrees with what the ledger records.

    On a database with NO `source='blessed'` row, the live schema must
    equal a fresh in-memory replay of `MIGRATIONS` 1..`schema_version`.
    On a database WITH a `source='blessed'` row (JD1 fix, Judgment Day
    round 1, `rtb-storage-attestation-pr2`), the live schema must equal
    EITHER that same clean replay OR the `schema_sha256` recorded on
    the ledger's version-19 row at adoption time — the specific,
    acknowledged deviation migration 019's one-shot adoption recorded.
    A blessed genesis excuses only THAT deviation, never an arbitrary
    later one: any live schema matching neither reference raises this
    error, even on an already-blessed database.

    This check runs strictly AFTER the migration(s) that produced the
    mismatch already committed: it is POST-COMMIT detection, not
    prevention. Raising this error does not undo, block, or roll back
    anything — the drift it reports has already existed in the
    database since whatever wrote it, potentially long before this
    audit call ran."""


class UnsupportedMigrationShapeError(StorageError):
    """Raised by `schema._canonical_schema_sha256_after()` when it cannot
    precompute a correct canonical schema hash for the migration DDL it
    was handed. TWO distinct triggers, one error because in both cases
    the helper's answer is the same — "I cannot compute this, and I will
    not guess". The REMEDY is not always the same, and this docstring
    used to claim it was (Judgment Day round 1 on the translation
    change, judge B): for trigger 2's ambiguous sub-case — DDL that
    legitimately references an object present only in a blessed/adopted
    live database — neither "fix the migration" nor "extend the helper"
    is actually available, because a replay-based hasher cannot execute
    DDL against an object that exists in no migration script. That case
    needs a human decision about the deviation itself, not a code change
    here. What IS always true: suppressing this error is never the
    answer.

    1. **The DDL executes, but the hash would be wrong.** It is not
       additive at the `sqlite_master` ROW level — it modifies, removes,
       or renames an object an earlier migration created, or creates an
       object the live database already carries. Detailed below.
    2. **The DDL does not execute at all** against a clean replay of
       migrations `1..(version - 1)`, so what rows it would create is
       unknowable. The raw `sqlite3.Error` is chained as `__cause__` and
       quoted in the message; this path translates rather than masks,
       and it deliberately does not guess whether the DDL referenced a
       blessed/adopted live-only object or was simply invalid — SQLite
       reports both identically.

    Trigger 1 in detail:

    That helper precomputes the canonical schema hash a migration WILL
    produce, because the value must be embedded as an INSERT literal
    inside the very script that applies the DDL, before it runs. It does
    so by merging the live database's `sqlite_master` rows with the rows
    the DDL newly creates, and that merge is only sound while each
    `(type, name)` identity appears exactly once. `ALTER TABLE ... ADD
    COLUMN` breaks it silently: SQLite REWRITES the table's
    `sqlite_master.sql`, so the altered row reads as brand new while the
    live row still carries the pre-ALTER text, and the merged set ends up
    holding the same table twice.

    Why this is fail-closed rather than best-effort: the wrong hash would
    be written into a `schema_migrations` row that is WRITE-ONCE by
    trigger, so the error would be permanent and unfixable in place —
    every later `verify_migration_attestation()` call would report a
    mismatch, recoverable only by re-adopting the database with
    `adopt_mismatched_schema=True` and thereby degrading its genesis to
    `'blessed'` forever. Refusing to compute a hash it cannot compute
    correctly costs a failed migration; computing it anyway costs the
    attestation chain.

    Raised BEFORE any statement that could mutate the database — the
    helper runs entirely against the live connection (read-only) and a
    throwaway in-memory scratch connection, and it is called while
    `_build_ledgered_migration_script()` is still assembling SQL TEXT, so
    nothing has been executed against the real database yet (mirrors
    `SchemaDowngradeError`'s own no-mutation-before-raise discipline).

    KNOWN RESIDUAL GAP (Judgment Day round 1, judge A, WARNING — recorded
    rather than closed, because closing it needs a design decision this
    change does not own). The two checks are "the DDL supersedes an object
    the REPLAYED PREFIX created" and "the DDL creates an object the LIVE
    database already carries". Neither sees a DDL that removes an object
    present ONLY in the live schema — a blessed/adopted deviation absent
    from the replay. `DROP TABLE IF EXISTS <live-only-object>` is a silent
    no-op against the scratch connection, so it yields no superseded key
    and no new row, yet it deletes the live row when the script really
    runs, leaving that row in the hash. Reaching it needs BOTH a blessed
    database AND a migration that already violates this module's
    append-only contract, so it is a residual gap rather than a live
    defect — but this error's coverage is those two checks, not the full
    generality its first sentence might suggest.

    The remedy is to EXTEND `_canonical_schema_sha256_after()` to handle
    the new shape (replacing superseded rows rather than appending them),
    never to suppress this error."""


class DuplicateStrategyVersionError(StorageError):
    """Raised by `StrategyRepository.register()` when the
    `(strategy_id, version)` pair is already registered — i.e. this
    exact version of this strategy lineage already exists. Checked
    explicitly inside the same transaction as the insert — never left
    to an opaque `sqlite3.IntegrityError` bubbling up from the bare
    `UNIQUE (strategy_id, version)` constraint.

    Registering a NEW version of an existing lineage (same
    `strategy_id`, a different `version`, a new `magic_number`) is NOT
    an error — see `DuplicateMagicNumberError` for the sibling check on
    `magic_number`."""


class DuplicateMagicNumberError(StorageError):
    """Raised by `StrategyRepository.register()` when `magic_number` is
    already registered by any existing row (any strategy_id/version).
    `magic_number` is unique per deployed version, globally, across the
    whole table — never a shared lineage key. Checked explicitly inside
    the same transaction as the insert — never left to an opaque
    `sqlite3.IntegrityError` bubbling up from the bare
    `UNIQUE (magic_number)` constraint."""


class OOSWriteOnceViolationError(StorageError):
    """Raised by `campaigns.CandidateRepository.create()` and
    `campaigns.OOSResultRepository._record()` when the requested write is
    refused because a campaign's `oos_results` row already exists — the
    repository-layer refusal in the 4-layer OOS write-once enforcement
    (schema `UNIQUE(campaign_id)` + `RAISE` triggers + this typed error +
    the `rtb.campaign` state-machine guard). The underlying migration-002
    triggers (`oos_results_no_update`, `oos_results_no_delete`,
    `oos_results_one_per_campaign`,
    `candidates_no_insert_after_campaign_oos`,
    `candidates_freeze_after_campaign_oos`,
    `candidates_no_regression_after_own_oos`) enforce the same invariant
    independently, even against raw SQL that bypasses every repository
    (spec `oos-write-once-lock`, requirement "OOS Result Rows Are
    Write-Once at the Database Layer")."""


class MissingLimitsError(StorageError):
    """Raised by `campaigns.CampaignRepository.create()` when any of the
    six required campaign limits (`max_candidates`, `max_generations`,
    `max_optimization_passes`, `max_campaign_runtime_seconds`,
    `max_parameter_count`, `max_strategy_complexity_score`) is absent or
    not a positive value — checked explicitly before the insert, no row
    persisted (spec `campaign-limits`, requirement "Every Campaign MUST
    Declare All Six Limits at Creation" — no "unlimited" sentinel is ever
    accepted)."""


class InvalidCampaignWindowError(StorageError):
    """Raised by `campaigns.CampaignRepository.create()` (Judgment Day
    Phase-9 audit round 2, items CF7 + RC7) when any of the SIX window
    fields -- `train_start_utc`/`train_end_utc`/`validation_start_utc`/
    `validation_end_utc`/`oos_start_utc`/`oos_end_utc` -- cannot each be
    parsed as a contractually-UTC timestamp (mirrors `rtb.walkforward.
    folds.parse_utc_date()`'s own non-UTC-offset refusal -- a
    silently-taken local calendar date could shift the campaign's own
    IS/OOS confinement boundary), OR when the train/OOS four do not
    satisfy `train_start <= train_end <= oos_start < oos_end` (item
    CF7) -- the adjacent shape (`train_end_utc == oos_start_utc`) is
    explicitly ALLOWED (the standard campaign shape this codebase's own
    IS/OOS half-open `[train_start, oos_start)` convention expects), but
    an inverted or otherwise degenerate window (e.g. `oos_end_utc <=
    oos_start_utc`, or `oos_start_utc < train_end_utc`) is refused
    BEFORE any row is persisted -- OR when `validation_start_utc`/
    `validation_end_utc` do not satisfy `train_start <=
    validation_start <= validation_end <= oos_start` (item RC7; a
    degenerate, zero-length validation window is explicitly ALLOWED).
    This repository-layer check was previously the ONLY campaign-shape
    gate absent from `CampaignRepository.create()` (limits were
    validated, the window never was), letting a caller construct a
    campaign whose in-sample window could never honestly produce a
    valid dispatch downstream. Note `validation_start_utc`/
    `validation_end_utc` are validated for internal consistency only --
    no gate, driver, or confinement check anywhere in this codebase
    reads them back today."""


class InvalidCandidateStateError(StorageError):
    """Raised by `campaigns.CandidateRepository.create()` when `state` is
    not the legitimate initial candidate state (`IDEA`) — checked
    explicitly before the insert, no row persisted. Migration 002's
    `candidates_insert_must_be_initial_state` BEFORE INSERT trigger
    enforces the same invariant independently, even against raw SQL
    (including `INSERT OR REPLACE`) that bypasses this repository
    entirely (Judgment Day ROUND-2 fix, change
    `phase-4-campaign-state-machine`)."""


class BaselineLineageMismatchError(StorageError):
    """Raised by `repositories.BaselineRepository.approve()` and
    `.create()` when `backtest_id` names a row whose OWN `strategy_id`
    differs from the `strategy_id` the baseline is being written for —
    i.e. a baseline pointing at a different lineage's backtest.
    Checked explicitly, inside the same transaction as the insert,
    before the row is ever written — no baseline row is left pointing
    cross-lineage (Judgment Day forensic R1, change
    `phase-3-jd-r1-integrity`)."""


class StrategyBindingMismatchError(StorageError):
    """Raised by `rtb.storage.ingest.ingest_report()` when the caller
    -supplied `StrategyBinding`'s `magic_number`, `symbol`, or
    `timeframe` contradicts the ALREADY-REGISTERED `strategies` row for
    `(binding.strategy_id, binding.version)`. Checked explicitly before
    any write — an UNREGISTERED binding still falls through to the
    existing `sqlite3.IntegrityError` FK-violation path unchanged
    (Judgment Day forensic R1, change `phase-3-jd-r1-integrity`)."""


class TransactionLockError(StorageError):
    """Raised by `db.transaction()` when its own `BEGIN IMMEDIATE` fails
    because the database is locked/busy — translating what would
    otherwise be a raw `sqlite3.OperationalError` into the same typed-
    error discipline every other `rtb.storage` failure mode follows.
    Raised BEFORE any transaction is open — there is nothing to roll
    back (Judgment Day forensic R1, change `phase-3-jd-r1-integrity`).
    Detected primarily via `exc.sqlite_errorcode` being
    `sqlite3.SQLITE_BUSY`/`SQLITE_LOCKED`, with a message-substring
    check kept only as a secondary fallback (Judgment Day forensic R2,
    change `phase-3-jd-r2-followups`) — see `db.transaction()`'s own
    docstring for the full rationale."""


class StrategyDesignStateError(StorageError):
    """Raised by `strategy_designs.StrategyDesignRepository.
    finalize_generated()`/`.finalize_failed()` when the CAS `UPDATE ...
    WHERE design_id = ? AND status = 'DRAFTED'` affects `rowcount != 1`
    — the design row is stale (already finalized by a concurrent
    writer), already terminal, or unknown entirely. Migration 015's
    `strategy_designs_terminal_immutable` trigger enforces the same
    write-once invariant independently, even against raw SQL that
    bypasses this repository entirely (change
    `rtb-flow-generation-front`, Slice 4a)."""
