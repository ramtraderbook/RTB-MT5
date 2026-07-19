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
"""

from __future__ import annotations

__all__ = [
    "DuplicateMagicNumberError",
    "DuplicateStrategyVersionError",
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
