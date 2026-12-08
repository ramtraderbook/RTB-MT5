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


def test_true_wfo_budget_is_separate_and_requires_explicit_declaration(tmp_path: Path) -> None:
    kind = MissionExecutionBudgetKind("TRUE_WALK_FORWARD_MODEL4")
    limits = MissionExecutionBudgetLimits.model_validate({
        "true_walk_forward_model4_dispatches": 2, "wall_clock_seconds": 60,
    })
    conn, coordinator, mission = _active_mission(tmp_path / "wfo.db", limits=limits)
    try:
        assert _reserve(coordinator, mission.mission_id, kind, 1).reserved
        assert _reserve(coordinator, mission.mission_id, kind, 2).reserved
        with pytest.raises(ValueError, match="budget is exhausted"):
            _reserve(coordinator, mission.mission_id, kind, 3)
    finally:
        conn.close()
    conn, coordinator, mission = _active_mission(tmp_path / "no-wfo.db", limits=None)
    try:
        with pytest.raises(ValueError, match="true walk-forward.*budget"):
            _reserve(coordinator, mission.mission_id, kind, 1)
    finally:
        conn.close()


def test_true_wfo_ledger_guards_empty_and_cross_ledger_identities(tmp_path: Path) -> None:
    import sqlite3

    from rtb.storage.missions import mission_write_authority

    limits = MissionExecutionBudgetLimits(
        wall_clock_seconds=60, model1_dispatches=1, true_walk_forward_model4_dispatches=1,
    )
    conn, coordinator, mission = _active_mission(tmp_path / "wfo-identity.db", limits=limits)
    try:
        _reserve(coordinator, mission.mission_id, MissionExecutionBudgetKind.MODEL1, 1)
        with mission_write_authority(conn):
            for reservation in ("", "reservation-MODEL1-1"):
                with pytest.raises(sqlite3.IntegrityError):
                    conn.execute(
                        "INSERT INTO unattended_mission_true_wfo_budget_reservations "
                        "(mission_id,reservation_id,kind,logical_subject,intent_sha256,"
                        "reserved_at_utc) "
                        "VALUES (?,?,?,?,?,?)", (mission.mission_id, reservation,
                         "TRUE_WALK_FORWARD_MODEL4", "subject", _SHA, "2026-01-01T00:00:00Z"),
                    )
    finally:
        conn.close()


def test_true_wfo_mission_authority_reserves_and_refuses_missing_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from rtb.orchestrator.__main__ import _MissionExecutionAuthority
    from rtb.orchestrator.models import OperatorDecisionRequiredError

    monkeypatch.setattr("rtb.operator_jobs.progress.claim_attribution_from_environment",
                        lambda: ("job-1", "owner"))
    monkeypatch.setattr(_MissionExecutionAuthority, "_assert_current_attribution", lambda _: None)
    monkeypatch.setattr("rtb.orchestrator.__main__._now_utc_iso", lambda: "2026-01-01T00:00:00Z")
    monkeypatch.setattr("rtb.mission.MissionCoordinator", lambda conn: MissionCoordinator(
        conn, now_fn=lambda: _NOW,
    ))
    for budget in (None, 2):
        limits = MissionExecutionBudgetLimits(
            wall_clock_seconds=60, true_walk_forward_model4_dispatches=budget,
        )
        conn, _, mission = _active_mission(tmp_path / f"authority-{budget}.db", limits=limits)
        try:
            authority = _MissionExecutionAuthority(
                conn, mission_id=mission.mission_id,
                candidate=SimpleNamespace(id=1), campaign=SimpleNamespace(id=1),
            )
            if budget is None:
                with pytest.raises(OperatorDecisionRequiredError, match="budget"):
                    authority.require_true_wfo_budget()
                assert conn.execute(
                    "SELECT count(*) FROM unattended_mission_true_wfo_budget_reservations"
                ).fetchone() == (0,)
            else:
                authority.require_true_wfo_budget(required_dispatches=2)
                with pytest.raises(OperatorDecisionRequiredError, match="budget"):
                    authority.require_true_wfo_budget(required_dispatches=3)
                assert conn.execute(
                    "SELECT count(*) FROM unattended_mission_true_wfo_budget_reservations"
                ).fetchone() == (0,)
                subject = "candidate=c;stage=wfo-train-0;attempt=a"
                authority.reserve_true_wfo_before_claim("TRUE_WALK_FORWARD_MODEL4", subject)
                authority.reserve_true_wfo_before_claim("TRUE_WALK_FORWARD_MODEL4", subject)
                authority.revalidate_true_wfo("TRUE_WALK_FORWARD_MODEL4", subject)
                monkeypatch.setattr("rtb.orchestrator.__main__._now_utc_iso",
                                    lambda: "2026-01-01T00:01:00Z")
                with pytest.raises(ValueError, match="wall-clock"):
                    authority.revalidate_true_wfo("TRUE_WALK_FORWARD_MODEL4", subject)
                monkeypatch.setattr("rtb.orchestrator.__main__._now_utc_iso",
                                    lambda: "2026-01-01T00:00:00Z")
                authority("TRUE_WALK_FORWARD_MODEL4", "candidate=c;stage=wfo-validate-0;attempt=b")
                with pytest.raises(OperatorDecisionRequiredError, match="budget"):
                    authority("TRUE_WALK_FORWARD_MODEL4", "candidate=c;stage=wfo-train-1;attempt=c")
                assert conn.execute(
                    "SELECT count(*) FROM unattended_mission_true_wfo_budget_reservations"
                ).fetchone() == (2,)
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


# LT3 exercises storage admission directly; MCP wiring is deliberately separate.
def _duration_reserve(conn, mission_id, *, duration=None, now=_NOW, ordinal=1,
                      kind="MODEL1", omit=False):
    kwargs = {} if omit else {"minimum_remaining_seconds": duration}
    return MissionRepository(conn).reserve_execution_budget(
        mission_id, reservation_id=f"duration-{ordinal}", kind=kind,
        logical_subject=f"duration-subject-{ordinal}", intent_sha256=_SHA,
        now=now, **kwargs,
    )


@pytest.mark.parametrize(
    ("wall", "elapsed", "duration", "expiry_remaining", "accepted"),
    [(60, 0, 61, 86400, False), (5400, 4900, 600, 81500, False),
     (5400, 0, 600, 500, False), (5400, 4900, 500, 81500, True),
     (5400, 0, 500, 500, True), (60, 0, 0.25, 86400, True),
     (5400, 5400, 0.25, 81000, False), (5400, 0, 1e300, 86400, False)],
)
def test_duration_fits_actual_expiry_and_original_wall_atomically(
    tmp_path, wall, elapsed, duration, expiry_remaining, accepted,
):
    conn, coordinator, mission = _active_mission(
        tmp_path / "duration.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=3, wall_clock_seconds=wall),
    )
    try:
        # The immutable fixture expires at _NOW + one day. Move only the clock.
        now = _NOW + timedelta(seconds=86400 - expiry_remaining)
        if elapsed:
            _duration_reserve(conn, mission.mission_id, omit=True,
                              now=now - timedelta(seconds=elapsed), ordinal=0)
        before = list(conn.iterdump())
        if accepted:
            assert _duration_reserve(conn, mission.mission_id, duration=duration,
                                     now=now) == "reserved"
        else:
            with pytest.raises(ValueError, match="wall-clock|remaining.*expiry"):
                _duration_reserve(conn, mission.mission_id, duration=duration, now=now)
            assert list(conn.iterdump()) == before
    finally:
        conn.close()


@pytest.mark.parametrize("duration", [True, False, "600", 0, -1,
                                     float("nan"), float("inf"), -float("inf"),
                                     10 ** 1000])
def test_invalid_duration_refuses_before_database_access(duration):
    class NoDatabase:
        def __getattr__(self, name):
            pytest.fail(f"invalid duration accessed database: {name}")

    with pytest.raises(ValueError, match="minimum_remaining_seconds"):
        _duration_reserve(NoDatabase(), "missing", duration=duration)


@pytest.mark.parametrize("legacy", [False, True])
def test_duration_default_and_none_preserve_existing_admission(tmp_path, legacy):
    conn, coordinator, mission = _active_mission(
        tmp_path / "defaults.db",
        limits=None if legacy else MissionExecutionBudgetLimits(
            model1_dispatches=2, wall_clock_seconds=1),
    )
    try:
        expected = "legacy_unbounded" if legacy else "reserved"
        # Default requests do not prospectively require the historical 300 seconds.
        assert _duration_reserve(conn, mission.mission_id, omit=True) == expected
        assert _duration_reserve(conn, mission.mission_id, ordinal=2) == expected
    finally:
        conn.close()


def test_legacy_custom_duration_checks_expiry_without_reserving(tmp_path):
    conn, coordinator, mission = _active_mission(tmp_path / "legacy-fit.db", limits=None)
    try:
        before = list(conn.iterdump())
        with pytest.raises(ValueError, match="remaining.*expiry"):
            _duration_reserve(conn, mission.mission_id, duration=86401)
        assert _duration_reserve(conn, mission.mission_id, duration=86400) == "legacy_unbounded"
        assert list(conn.iterdump()) == before
    finally:
        conn.close()


def test_duration_replay_and_cross_operation_never_restart_tester_window(tmp_path):
    conn, coordinator, mission = _active_mission(
        tmp_path / "retained-clock.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=3, drive_admissions=1,
                                           wall_clock_seconds=5400),
    )
    try:
        assert _duration_reserve(conn, mission.mission_id, duration=600) == "reserved"
        before = list(conn.iterdump())
        assert _duration_reserve(conn, mission.mission_id, duration=99999,
                                 now=_NOW + timedelta(days=2)) == "replayed"
        assert list(conn.iterdump()) == before
        later = _NOW + timedelta(seconds=4900)
        assert _duration_reserve(conn, mission.mission_id, ordinal=2,
                                 kind="DRIVE_ADMISSION", now=later, omit=True) == "reserved"
        before = list(conn.iterdump())
        with pytest.raises(ValueError, match="remaining.*wall-clock"):
            _duration_reserve(conn, mission.mission_id, ordinal=3,
                              now=later, duration=600)
        assert list(conn.iterdump()) == before
    finally:
        conn.close()


# F1 fixtures use the native planner and public budget admission, not tester/report sinks.
def _f1_subjects(*, anchor_provenance=None):
    import hashlib

    from rtb.optimization.profile_config import EligibleParameter, PercentAxis
    from rtb.sensitivity.profile_config import PercentageOatConfig
    from rtb.sensitivity.profile_plan import build_percentage_oat_plan

    config = PercentageOatConfig(
        perturbations=tuple(PercentAxis(name) for name in ("fast", "slow", "risk")),
        eligible_parameters=tuple(
            EligibleParameter(name, "int", 100, 1, 200)
            for name in ("fast", "slow", "risk")
        ),
        strategy_id="synthetic-oat", strategy_revision="1",
    )
    plan = build_percentage_oat_plan(
        dict(fast=100, slow=100, risk=100), config, anchor_provenance=anchor_provenance,
    )
    subjects = []
    for point in plan.grid():
        inner = (
            f"config={config!r};point={point.index};params={dict(point.params)!r}"
            f";oat_plan={plan.envelope_json}"
        )
        digest = hashlib.sha256(inner.encode("utf-8")).hexdigest()
        subjects.append(
            f"candidate=synthetic-candidate;stage=sensitivity;{inner};sha256={digest}"
            ";driver-attempt=2"
        )
    return plan.envelope_json, subjects


def _f1_reserve(coordinator, mission_id, subject, ordinal=0, *, kind=None, now=_NOW):
    import hashlib

    return coordinator.reserve_execution_budget(
        mission_id, reservation_id=f"f1-reservation-{ordinal}",
        kind=kind or MissionExecutionBudgetKind.MODEL1, logical_subject=subject,
        intent_sha256=hashlib.sha256(subject.encode("utf-8")).hexdigest(), now=now,
    )


def _f1_storage(conn):
    envelopes = conn.execute(
        "SELECT envelope_sha256,envelope_json FROM mission_oat_subject_envelopes"
    ).fetchall()
    fragments = conn.execute(
        "SELECT reservation_id,mission_id,prefix,suffix,subject_layout_version,"
        "envelope_sha256,subject_sha256 FROM mission_oat_subject_fragments"
    ).fetchall()
    return envelopes, fragments


def test_f1_shared_exact_envelope_reopen_replay_and_logical_byte_reduction(
    tmp_path: Path, record_property,
) -> None:
    import hashlib

    path = tmp_path / "f1-shared.db"
    envelope, subjects = _f1_subjects()
    conn, coordinator, mission = _active_mission(
        path, limits=MissionExecutionBudgetLimits(model1_dispatches=len(subjects),
                                                wall_clock_seconds=60),
    )
    try:
        for ordinal, subject in enumerate(subjects):
            assert _f1_reserve(coordinator, mission.mission_id, subject, ordinal).reserved
        envelopes, fragments = _f1_storage(conn)
        envelope_sha = hashlib.sha256(envelope.encode("utf-8")).hexdigest()
        assert envelopes == [(envelope_sha, envelope)]
        assert len(fragments) == len(subjects)
        rows = conn.execute(
            "SELECT reservation_id,logical_subject,subject_layout_version,intent_sha256 "
            "FROM unattended_mission_budget_reservations ORDER BY rowid"
        ).fetchall()
        by_id = {fragment[0]: fragment for fragment in fragments}
        for ordinal, (reservation_id, stored, version, intent) in enumerate(rows):
            fragment = by_id[reservation_id]
            assert reservation_id == f"f1-reservation-{ordinal}"
            assert version == fragment[4] == 1
            assert fragment[1] == mission.mission_id
            assert fragment[5] == envelope_sha
            assert fragment[2] + envelope + fragment[3] == subjects[ordinal]
            assert fragment[6] == intent == hashlib.sha256(
                subjects[ordinal].encode("utf-8")
            ).hexdigest()
            assert envelope not in stored
        # Count ALL persisted string payloads, including IDs/digests and refs.
        stored_bytes = sum(len(value.encode("utf-8")) for row in rows
                           for value in row if isinstance(value, str))
        stored_bytes += sum(len(value.encode("utf-8")) for row in envelopes + fragments
                            for value in row if isinstance(value, str))
        naive_bytes = sum(len(subject.encode("utf-8")) for subject in subjects)
        record_property("f1_stored_logical_utf8_bytes", stored_bytes)
        record_property("f1_naive_subject_utf8_bytes", naive_bytes)
        assert stored_bytes < naive_bytes, (stored_bytes, naive_bytes)
    finally:
        conn.close()
    reopened = db.connect(path)
    try:
        coordinator = MissionCoordinator(reopened, now_fn=lambda: _NOW)
        for ordinal, subject in enumerate(subjects):
            assert _f1_reserve(coordinator, mission.mission_id, subject, ordinal).replayed
        with pytest.raises(ValueError, match="different reservation"):
            _f1_reserve(coordinator, mission.mission_id, subjects[0] + "x")
        assert _f1_storage(reopened) == (envelopes, fragments)
        with pytest.raises(ValueError, match="budget is exhausted"):
            _f1_reserve(coordinator, mission.mission_id, subjects[0], 100)
    finally:
        reopened.close()


@pytest.mark.parametrize("subject", ["job-id", "oat-ref-v1:opaque", "plain;oat_plan=not-json"])
def test_f1_opaque_non_oat_and_raw_recovery_identity_stay_inline(tmp_path, subject):
    conn, coordinator, mission = _active_mission(
        tmp_path / "inline.db",
        limits=MissionExecutionBudgetLimits(drive_admissions=1, wall_clock_seconds=60),
    )
    try:
        kind = MissionExecutionBudgetKind.DRIVE_ADMISSION
        assert _f1_reserve(coordinator, mission.mission_id, subject, kind=kind).reserved
        assert conn.execute(
            "SELECT logical_subject,subject_layout_version "
            "FROM unattended_mission_budget_reservations"
        ).fetchone() == (subject, 0)
        assert _f1_storage(conn) == ([], [])
        assert _f1_reserve(coordinator, mission.mission_id, subject, kind=kind).replayed
    finally:
        conn.close()


@pytest.mark.parametrize("kind", [MissionExecutionBudgetKind.MODEL4_REVALIDATION,
                                  MissionExecutionBudgetKind.TRANSIENT_RETRY])
def test_f1_other_kinds_do_not_factor_even_valid_oat(tmp_path, kind):
    conn, coordinator, mission = _active_mission(
        tmp_path / "other-kind.db",
        limits=MissionExecutionBudgetLimits(model4_revalidation_dispatches=1,
                                            global_transient_retries=1,
                                            wall_clock_seconds=60),
    )
    try:
        subject = _f1_subjects()[1][0]
        assert _f1_reserve(coordinator, mission.mission_id, subject, kind=kind).reserved
        assert conn.execute(
            "SELECT logical_subject,subject_layout_version "
            "FROM unattended_mission_budget_reservations"
        ).fetchone() == (subject, 0)
        assert _f1_storage(conn) == ([], [])
    finally:
        conn.close()


@pytest.mark.parametrize("damage", ["plan_digest", "inner_digest"])
def test_f1_recognized_invalid_oat_cannot_escape_to_inline(tmp_path, damage):
    envelope, subjects = _f1_subjects()
    subject = subjects[0]
    if damage == "plan_digest":
        import json
        digest = json.loads(envelope)["plan_digest"]
        subject = subject.replace(digest, "0" * 64)
        import hashlib
        start = subject.index("config=")
        end = subject.rindex(";sha256=")
        inner_digest = hashlib.sha256(subject[start:end].encode("utf-8")).hexdigest()
        subject = subject[:end] + ";sha256=" + inner_digest + ";driver-attempt=2"
    else:
        start = subject.rindex(";sha256=") + len(";sha256=")
        subject = subject[:start] + "0" * 64 + subject[start + 64:]
    conn, coordinator, mission = _active_mission(
        tmp_path / "invalid.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60),
    )
    try:
        with pytest.raises(ValueError):
            _f1_reserve(coordinator, mission.mission_id, subject)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)
        assert _f1_storage(conn) == ([], [])
    finally:
        conn.close()


@pytest.mark.parametrize("failure", ["budget", "expiry", "fragment_insert"])
def test_f1_failed_admission_rolls_back_every_storage_row(tmp_path, failure):
    import sqlite3

    conn, coordinator, mission = _active_mission(
        tmp_path / "rollback.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=0 if failure == "budget" else 1,
                                            wall_clock_seconds=60),
    )
    try:
        if failure == "fragment_insert":
            conn.execute(
                "CREATE TRIGGER f1_injected_failure BEFORE INSERT "
                "ON mission_oat_subject_fragments BEGIN "
                "SELECT RAISE(ABORT,'f1 injected insert failure'); END"
            )
            conn.commit()
        with pytest.raises((ValueError, sqlite3.IntegrityError)):
            _f1_reserve(coordinator, mission.mission_id, _f1_subjects()[1][0],
                        now=_NOW + timedelta(days=2) if failure == "expiry" else _NOW)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)
        assert _f1_storage(conn) == ([], [])
    finally:
        conn.close()
