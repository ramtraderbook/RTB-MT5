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
"""

from __future__ import annotations

__all__ = [
    "DuplicateMagicNumberError",
    "DuplicateStrategyVersionError",
    "InvalidCandidateStateError",
    "MissingLimitsError",
    "OOSWriteOnceViolationError",
    "SchemaDowngradeError",
    "StorageError",
    "UnknownSchemaVersionError",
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


class InvalidCandidateStateError(StorageError):
    """Raised by `campaigns.CandidateRepository.create()` when `state` is
    not the legitimate initial candidate state (`IDEA`) — checked
    explicitly before the insert, no row persisted. Migration 002's
    `candidates_insert_must_be_initial_state` BEFORE INSERT trigger
    enforces the same invariant independently, even against raw SQL
    (including `INSERT OR REPLACE`) that bypasses this repository
    entirely (Judgment Day ROUND-2 fix, change
    `phase-4-campaign-state-machine`)."""
