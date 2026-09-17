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

`IngestResult`/`StrategyBinding`/`ingest_report`/`run_hash` (bugfix,
`jd-fix-round-1` FIX-7, change `phase-8a-web-api`) are re-exported
LAZILY, via the module `__getattr__` below (PEP 562), rather than
eagerly at this package's own import time. `rtb.storage.ingest` imports
`rtb.tester.report` at ITS OWN module level — an eager re-export here
meant importing `rtb.storage` (and therefore `rtb.storage.db`, and
therefore `rtb.api`, which depends on it) always pulled the whole
`rtb.tester` process-launch surface into `sys.modules` as a side effect,
even though `rtb.api`'s own source never imports `rtb.tester` directly.
That made the structural "`rtb.api` never imports `rtb.tester`" guarantee
(`backend/tests/test_permissions.py::TestApiModuleCoveredByStructuralScan`)
true only of direct imports, not of the actual runtime module graph.
Lazy re-export closes that gap: `rtb.storage.ingest` (and `rtb.tester`)
is now imported only on first access of one of these four names, not
merely by importing `rtb.storage`/`rtb.storage.db`. `from rtb.storage
import IngestResult` and `import rtb.storage.ingest` both keep working
unchanged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rtb.storage.attempt_memory import (
    SATURATION_ATTEMPT_FLOOR,
    AttemptMemoryRepository,
    DeclaredAxis,
    FamilyMemory,
    PriorAttempt,
)
from rtb.storage.campaigns import (
    Campaign,
    CampaignExecutionProfileInput,
    CampaignExecutionProfileProjection,
    CampaignRepository,
    Candidate,
    CandidateRepository,
    ExecutionProfileRecord,
    ExecutionProfileRepository,
    MonteCarloResultRecord,
    MonteCarloResultRepository,
    OOSResult,
    TransitionLog,
    TransitionLogRepository,
)
from rtb.storage.db import connect
from rtb.storage.errors import (
    BaselineLineageMismatchError,
    DuplicateMagicNumberError,
    DuplicateStrategyVersionError,
    InvalidCandidateStateError,
    MissingLimitsError,
    OOSWriteOnceViolationError,
    OperatorJobRecoveryError,
    SchemaDowngradeError,
    StorageError,
    StrategyBindingMismatchError,
    TransactionLockError,
    UnknownSchemaVersionError,
)
from rtb.storage.missions import MissionRepository
from rtb.storage.repositories import (
    Backtest,
    BacktestOpening,
    BacktestOpeningRepository,
    BacktestRepository,
    Baseline,
    BaselineRepository,
    Deal,
    DealRepository,
    Strategy,
    StrategyRepository,
)
from rtb.storage.schema import apply_migrations, current_version, latest_version

if TYPE_CHECKING:
    # Type-checking only -- never executed, so this import never forces
    # `rtb.tester` to load merely by type-checking this module.
    from rtb.storage.ingest import IngestResult, StrategyBinding, ingest_report, run_hash

_LAZY_INGEST_ATTRS = frozenset({"IngestResult", "StrategyBinding", "ingest_report", "run_hash"})

__all__ = [
    "SATURATION_ATTEMPT_FLOOR",
    "AttemptMemoryRepository",
    "FamilyMemory",
    "DeclaredAxis",
    "PriorAttempt",
    "Backtest",
    "BacktestOpening",
    "BacktestOpeningRepository",
    "BacktestRepository",
    "Baseline",
    "BaselineLineageMismatchError",
    "BaselineRepository",
    "Campaign",
    "CampaignExecutionProfileInput",
    "CampaignExecutionProfileProjection",
    "CampaignRepository",
    "Candidate",
    "CandidateRepository",
    "Deal",
    "DealRepository",
    "DuplicateMagicNumberError",
    "DuplicateStrategyVersionError",
    "ExecutionProfileRecord",
    "ExecutionProfileRepository",
    "IngestResult",
    "InvalidCandidateStateError",
    "MissingLimitsError",
    "MonteCarloResultRecord",
    "MissionRepository",
    "MonteCarloResultRepository",
    "OOSResult",
    # NOTE: "OOSResultRepository" is deliberately NOT re-exported here
    # (Judgment Day fix, change `phase-4-campaign-state-machine`) — see
    # `rtb.storage.campaigns`'s `__all__` for the rationale; the only
    # sanctioned way to record a campaign's OOS "one look" is
    # `rtb.campaign.service.record_oos_result()`.
    "OOSWriteOnceViolationError",
    "OperatorJobRecoveryError",
    "SchemaDowngradeError",
    "Strategy",
    "StrategyBinding",
    "StrategyBindingMismatchError",
    "StrategyRepository",
    "StorageError",
    "TransactionLockError",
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


def __getattr__(name: str) -> object:
    """PEP 562 lazy module attribute lookup -- imports `rtb.storage.ingest`
    (and, transitively, `rtb.tester`) only on first access of one of
    `_LAZY_INGEST_ATTRS`, not at `rtb.storage` package-import time (bugfix,
    `jd-fix-round-1` FIX-7). Every other attribute not already bound above
    is a genuine `AttributeError`, matching normal module behavior."""
    if name in _LAZY_INGEST_ATTRS:
        from rtb.storage import ingest as _ingest

        return getattr(_ingest, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Introspection-only (PEP 562): merges the module's own globals with
    `_LAZY_INGEST_ATTRS` so `dir(rtb.storage)` surfaces the four lazily
    re-exported names too, not just what is eagerly bound above. No
    behavior change -- `__getattr__` above is still the only thing that
    actually resolves them."""
    return sorted(set(globals()) | _LAZY_INGEST_ATTRS)
