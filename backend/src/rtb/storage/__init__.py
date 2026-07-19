"""Persistence layer for RTB-MT5 (Phase 3 — COMPLETE, PR1-PR4).

`rtb.storage` wraps stdlib `sqlite3` only — no ORM. It owns the SQLite
schema (`schema.py`), connection/session setup (`db.py`), and a thin
repository layer (`repositories.py`) for `strategies`, `backtests`,
`deals`, and `baselines` (including `BaselineRepository.approve()`'s
demote-then-promote transaction, PR4).

Analytics (`rtb.analytics`, PR3-PR4) consumes DataFrames/dataclasses
built from this layer's repositories and never issues SQL directly
(design's "Two strictly separated packages" decision). Report
ingestion (`rtb.storage.ingest`, PR2) is the sole bridge from Phase-2's
`BacktestReport` into `backtests`/`deals`.

Public API re-exported here for convenience — equivalent to importing
from the individual submodules directly.
"""

from __future__ import annotations

from rtb.storage.db import connect
from rtb.storage.errors import (
    DuplicateMagicNumberError,
    DuplicateStrategyVersionError,
    SchemaDowngradeError,
    StorageError,
    UnknownSchemaVersionError,
)
from rtb.storage.ingest import IngestResult, StrategyBinding, ingest_report, run_hash
from rtb.storage.repositories import (
    Backtest,
    BacktestRepository,
    Baseline,
    BaselineRepository,
    Deal,
    DealRepository,
    Strategy,
    StrategyRepository,
)
from rtb.storage.schema import apply_migrations, current_version, latest_version

__all__ = [
    "Backtest",
    "BacktestRepository",
    "Baseline",
    "BaselineRepository",
    "Deal",
    "DealRepository",
    "DuplicateMagicNumberError",
    "DuplicateStrategyVersionError",
    "IngestResult",
    "SchemaDowngradeError",
    "Strategy",
    "StrategyBinding",
    "StrategyRepository",
    "StorageError",
    "UnknownSchemaVersionError",
    "apply_migrations",
    "connect",
    "current_version",
    "ingest_report",
    "latest_version",
    "run_hash",
]
