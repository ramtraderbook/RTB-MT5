"""Strict public-contract coverage for durable unattended-mission budgets."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from rtb.mission import (
    MissionAuthorization,
    MissionCoordinator,
    MissionExecutionBudgetKind,
    MissionExecutionBudgetLimits,
)
from rtb.storage import db
from rtb.storage.missions import MissionRepository

_NOW = datetime(2026, 1, 1, tzinfo=UTC)
_SHA = "a" * 64


def _authorization(*, limits: MissionExecutionBudgetLimits | None) -> MissionAuthorization:
    return MissionAuthorization(
        mission_digest=_SHA,
        expires_at_utc="2026-01-02T00:00:00Z",
        execution_budget=limits,
    )


def _active_mission(path: Path, *, limits: MissionExecutionBudgetLimits | None):
    conn = db.connect(path)
    coordinator = MissionCoordinator(conn, now_fn=lambda: _NOW)
    authorization = _authorization(limits=limits)
    mission = MissionRepository(conn).authorize(
        authorization.mission_digest,
        authorization.model_dump_json(exclude_none=True),
        authorization.expires_at_utc,
    )
    return conn, coordinator, coordinator._create(mission.mission_id)


def _reserve(
    coordinator: MissionCoordinator,
    mission_id: str,
    kind: MissionExecutionBudgetKind,
    ordinal: int,
    *,
    now: datetime = _NOW,
):
    return coordinator.reserve_execution_budget(
        mission_id,
        reservation_id=f"reservation-{kind.value}-{ordinal}",
        kind=kind,
        logical_subject=f"subject-{ordinal}",
        intent_sha256=f"{ordinal:064x}",
        now=now,
    )


@pytest.mark.parametrize(
    ("kind", "limit_field"),
    (
        (MissionExecutionBudgetKind.MODEL1, "model1_dispatches"),
        (MissionExecutionBudgetKind.MODEL4_REVALIDATION, "model4_revalidation_dispatches"),
        (MissionExecutionBudgetKind.FINAL_OOS, "final_oos_dispatches"),
        (MissionExecutionBudgetKind.DRIVE_ADMISSION, "drive_admissions"),
        (MissionExecutionBudgetKind.TRANSIENT_RETRY, "global_transient_retries"),
    ),
)
def test_every_count_budget_refuses_n_plus_one_after_n_minus_one_and_n(
    tmp_path: Path,
    kind: MissionExecutionBudgetKind,
    limit_field: str,
) -> None:
    limits = MissionExecutionBudgetLimits(**{limit_field: 2, "wall_clock_seconds": 60})
    conn, coordinator, mission = _active_mission(tmp_path / f"{kind}.db", limits=limits)
    try:
        assert _reserve(coordinator, mission.mission_id, kind, 1).reserved is True
        assert _reserve(coordinator, mission.mission_id, kind, 2).reserved is True
        with pytest.raises(ValueError, match="budget is exhausted"):
            _reserve(coordinator, mission.mission_id, kind, 3)
    finally:
        conn.close()


def test_first_tester_dispatch_starts_persisted_clock_and_deadline_blocks_every_later_kind(
    tmp_path: Path,
) -> None:
    limits = MissionExecutionBudgetLimits(
        model1_dispatches=1,
        drive_admissions=1,
        global_transient_retries=1,
        wall_clock_seconds=10,
    )
    conn, coordinator, mission = _active_mission(tmp_path / "clock.db", limits=limits)
    try:
        assert _reserve(
            coordinator, mission.mission_id, MissionExecutionBudgetKind.DRIVE_ADMISSION, 1
        ).reserved
        assert _reserve(
            coordinator, mission.mission_id, MissionExecutionBudgetKind.MODEL1, 2
        ).reserved
        with pytest.raises(ValueError, match="wall-clock budget has expired"):
            _reserve(
                coordinator,
                mission.mission_id,
                MissionExecutionBudgetKind.TRANSIENT_RETRY,
                3,
                now=_NOW + timedelta(seconds=10),
            )
    finally:
        conn.close()


def test_fractional_tester_deadline_survives_reopen_without_losing_precision(
    tmp_path: Path,
) -> None:
    path = tmp_path / "fractional-clock.db"
    limits = MissionExecutionBudgetLimits(
        model1_dispatches=1,
        global_transient_retries=2,
        wall_clock_seconds=10,
    )
    started_at = _NOW + timedelta(microseconds=500_000)
    conn, coordinator, mission = _active_mission(path, limits=limits)
    try:
        assert _reserve(
            coordinator,
            mission.mission_id,
            MissionExecutionBudgetKind.MODEL1,
            1,
            now=started_at,
        ).reserved
        assert conn.execute(
            "SELECT reserved_at_utc FROM unattended_mission_budget_reservations "
            "WHERE mission_id=?",
            (mission.mission_id,),
        ).fetchone() == ("2026-01-01T00:00:00.500000Z",)
    finally:
        conn.close()

    reopened = db.connect(path)
    try:
        coordinator = MissionCoordinator(reopened, now_fn=lambda: started_at)
        assert _reserve(
            coordinator,
            mission.mission_id,
            MissionExecutionBudgetKind.TRANSIENT_RETRY,
            2,
            now=started_at + timedelta(seconds=9, microseconds=999_999),
        ).reserved
        with pytest.raises(ValueError, match="wall-clock budget has expired"):
            _reserve(
                coordinator,
                mission.mission_id,
                MissionExecutionBudgetKind.TRANSIENT_RETRY,
                3,
                now=started_at + timedelta(seconds=10),
            )
    finally:
        reopened.close()


def test_reservations_survive_restart_and_uncertain_work_remains_counted(tmp_path: Path) -> None:
    path = tmp_path / "restart.db"
    limits = MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60)
    conn, coordinator, mission = _active_mission(path, limits=limits)
    try:
        assert _reserve(
            coordinator, mission.mission_id, MissionExecutionBudgetKind.MODEL1, 1
        ).reserved
    finally:
        conn.close()
    reopened = db.connect(path)
    try:
        coordinator = MissionCoordinator(reopened, now_fn=lambda: _NOW + timedelta(seconds=1))
        with pytest.raises(ValueError, match="budget is exhausted"):
            _reserve(coordinator, mission.mission_id, MissionExecutionBudgetKind.MODEL1, 2)
        assert reopened.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations WHERE mission_id=?",
            (mission.mission_id,),
        ).fetchone() == (1,)
    finally:
        reopened.close()


def test_same_reservation_identity_is_exactly_idempotent_and_conflicts_refuse(
    tmp_path: Path,
) -> None:
    limits = MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60)
    conn, coordinator, mission = _active_mission(tmp_path / "replay.db", limits=limits)
    try:
        first = coordinator.reserve_execution_budget(
            mission.mission_id,
            reservation_id="same",
            kind=MissionExecutionBudgetKind.MODEL1,
            logical_subject="subject",
            intent_sha256=_SHA,
            now=_NOW,
        )
        replay = coordinator.reserve_execution_budget(
            mission.mission_id,
            reservation_id="same",
            kind=MissionExecutionBudgetKind.MODEL1,
            logical_subject="subject",
            intent_sha256=_SHA,
            now=_NOW + timedelta(seconds=1),
        )
        assert first.reserved is True
        assert replay.replayed is True
        with pytest.raises(ValueError, match="different reservation"):
            coordinator.reserve_execution_budget(
                mission.mission_id,
                reservation_id="same",
                kind=MissionExecutionBudgetKind.MODEL1,
                logical_subject="other",
                intent_sha256=_SHA,
                now=_NOW,
            )
    finally:
        conn.close()


def test_concurrent_last_unit_has_one_winner(tmp_path: Path) -> None:
    path = tmp_path / "concurrent.db"
    limits = MissionExecutionBudgetLimits(model4_revalidation_dispatches=1, wall_clock_seconds=60)
    conn, _coordinator, mission = _active_mission(path, limits=limits)
    conn.close()

    def reserve(ordinal: int) -> bool:
        other = db.connect(path)
        try:
            return MissionCoordinator(other, now_fn=lambda: _NOW).reserve_execution_budget(
                mission.mission_id,
                reservation_id=f"race-{ordinal}",
                kind=MissionExecutionBudgetKind.MODEL4_REVALIDATION,
                logical_subject=f"subject-{ordinal}",
                intent_sha256=f"{ordinal:064x}",
                now=_NOW,
            ).reserved
        except ValueError:
            return False
        finally:
            other.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(reserve, (1, 2))).count(True) == 1


def test_budgetless_legacy_mission_returns_typed_unbounded_without_ledger_write(
    tmp_path: Path,
) -> None:
    conn, coordinator, mission = _active_mission(tmp_path / "legacy.db", limits=None)
    try:
        outcome = _reserve(coordinator, mission.mission_id, MissionExecutionBudgetKind.MODEL1, 1)
        assert outcome.legacy_unbounded is True
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)
    finally:
        conn.close()


def test_malformed_limits_are_refused_before_authorization() -> None:
    with pytest.raises(ValidationError):
        MissionExecutionBudgetLimits.model_validate(
            {"model1_dispatches": -1, "wall_clock_seconds": 60}
        )
    with pytest.raises(ValidationError):
        MissionExecutionBudgetLimits.model_validate({"wall_clock_seconds": float("inf")})


def test_refused_reservation_never_reaches_the_external_boundary(tmp_path: Path) -> None:
    limits = MissionExecutionBudgetLimits(drive_admissions=0, wall_clock_seconds=60)
    conn, coordinator, mission = _active_mission(tmp_path / "callback.db", limits=limits)
    calls: list[str] = []

    def reserve_then_call() -> None:
        coordinator.reserve_execution_budget(
            mission.mission_id,
            reservation_id="blocked",
            kind=MissionExecutionBudgetKind.DRIVE_ADMISSION,
            logical_subject="job",
            intent_sha256=_SHA,
            now=_NOW,
        )
        calls.append("external")

    try:
        with pytest.raises(ValueError, match="budget is exhausted"):
            reserve_then_call()
        assert calls == []
    finally:
        conn.close()
