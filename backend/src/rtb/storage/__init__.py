"""Persistence layer for RTB-MT5 (Phase 3 — COMPLETE, PR1-PR4; Phase 4
migration/repos — PR1 in progress, change `phase-4-campaign-state-machine`).

`rtb.storage` wraps stdlib `sqlite3` only — no ORM. It owns the SQLite
schema (`schema.py`), connection/session setup (`db.py`), and thin
repository layers: `repositories.py` for `strategies`, `backtests`,
`deals`, and `baselines` (including `BaselineRepository.approve()`'s
demote-then-promote transaction, PR4); `campaigns.py` (Phase 4) for
`campaigns`, `candidates`, `oos_results`, `transition_log` — the
write-once OOS lock lives here at the DB layer (migration 002 triggers)
plus the repository's own typed-error refusal.

Analytics (`rtb.analytics`, PR3-PR4) consumes DataFrames/dataclasses
built from this layer's repositories and never issues SQL directly
(design's "Two strictly separated packages" decision). Report
ingestion (`rtb.storage.ingest`, PR2) is the sole bridge from Phase-2's
`BacktestReport` into `backtests`/`deals`.

Public API re-exported here for convenience — equivalent to importing
from the individual submodules directly.
"""

from __future__ import annotations

from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    Candidate,
    CandidateRepository,
    MonteCarloResultRecord,
    MonteCarloResultRepository,
    OOSResult,
    TransitionLog,
    TransitionLogRepository,
)
from rtb.storage.db import connect
from rtb.storage.errors import (
    DuplicateMagicNumberError,
    DuplicateStrategyVersionError,
    InvalidCandidateStateError,
    MissingLimitsError,
    OOSWriteOnceViolationError,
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
    "Campaign",
    "CampaignRepository",
    "Candidate",
    "CandidateRepository",
    "Deal",
    "DealRepository",
    "DuplicateMagicNumberError",
    "DuplicateStrategyVersionError",
    "IngestResult",
    "InvalidCandidateStateError",
    "MissingLimitsError",
    "MonteCarloResultRecord",
    "MonteCarloResultRepository",
    "OOSResult",
    # NOTE: "OOSResultRepository" is deliberately NOT re-exported here
    # (Judgment Day fix, change `phase-4-campaign-state-machine`) — see
    # `rtb.storage.campaigns`'s `__all__` for the rationale; the only
    # sanctioned way to record a campaign's OOS "one look" is
    # `rtb.campaign.service.record_oos_result()`.
    "OOSWriteOnceViolationError",
    "SchemaDowngradeError",
    "Strategy",
    "StrategyBinding",
    "StrategyRepository",
    "StorageError",
    "TransitionLog",
    "TransitionLogRepository",
    "UnknownSchemaVersionError",
    "apply_migrations",
    "connect",
    "current_version",
    "ingest_report",
    "latest_version",
    "run_hash",
]
