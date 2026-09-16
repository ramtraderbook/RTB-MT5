from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from rtb.operator_jobs import supervisor
from rtb.owned_process import OwnedProcessMetadata
from rtb.storage import db
from rtb.storage.evidence import ProfessionalAttemptRepository
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository, TreeEndAuthoritySource
from rtb.storage.schema import apply_migrations
from rtb.tester.receipt import ReservationIdentity

_OWNER_ABSENT_DIAGNOSTIC = "persisted owner is absent; kill-on-close ended its tree"


def _drive_arguments(path: Path) -> tuple[str, ...]:
    return (
        str(Path(sys.executable).resolve()),
        "-m",
        "rtb.orchestrator",
        "--candidate-id",
        "cand-1",
        "--db",
        str(path.resolve()),
        "--registry",
        str((path.parent / "terminals.yaml").resolve()),
        "--terminal-id",
        "research_01",
        "--config",
        str((path.parent / "pipeline.json").resolve()),
        "--profile-sha256",
        "a" * 64,
        "--symbol",
        "EURUSD",
        "--period",
        "H1",
        "--tick-pin-terminal-dir",
        str(path.parent.resolve()),
        "--oos-spend-confirmed",
        "true",
    )


def _reservation() -> ReservationIdentity:
    return ReservationIdentity(
        candidate_id="cand-1",
        campaign_id="camp-1",
        design_sha256="d" * 64,
        code_sha256="c" * 64,
        campaign_profile_sha256="b" * 64,
        requested_profile_sha256="e" * 64,
        causal_authority_sha256="a" * 64,
        terminal_id="research_01",
        terminal_build=6000,
        dataset_sha256="f" * 64,
        model=4,
        requested_period="H1",
        requested_parameters_json="{}",
        requested_window_from_utc="2026-08-14T00:00:00Z",
        requested_window_to_utc="2026-08-15T00:00:00Z",
    )


def _repositories(tmp_path: Path):
    path = tmp_path / "professional-release.db"
    conn = db.connect(path)
    apply_migrations(conn)
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'camp-1','{}','{\"max_candidates\":10}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01',"
        "'2024-03-01','2024-04-01','ACTIVE','now')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{}',1,0,1,1.0,'now')"
    )
    return conn, ProfessionalAttemptRepository(conn), OperatorJobRepository(conn)


_STARTED_AT = "2026-09-02T14:31:32.198288Z"
_DISPATCHED_AT = _CLAIMED_AT = "2026-09-02T14:31:33Z"
_FINISHED_AT = "2026-09-02T15:01:19.526067Z"


def _finish_terminal_drive(repository: OperatorJobRepository, job_id: str, *, state: str) -> None:
    with patch("rtb.storage.operator_jobs._now", return_value=_FINISHED_AT):
        repository.finish(
            job_id,
            state=state,
            exit_code=1,
            stdout="",
            stderr="",
            error=_OWNER_ABSENT_DIAGNOSTIC if state == "lost" else None,
        )


def _claimed_attempt(
    repository: ProfessionalAttemptRepository, jobs: OperatorJobRepository, path: Path,
    *, state: str = "lost",
) -> tuple[str, str, OperatorJob]:
    job = _terminal_drive(jobs, path, state="running")
    attempt = repository.reserve_durable(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_reservation(),
        dispatched_at_utc=_DISPATCHED_AT,
    )
    claim = "c" * 64
    # This fixture models a genuine pre-061 claim: its historical claim has no epoch.
    repository._conn.execute(
        "UPDATE professional_stage_attempts SET execution_claim_token=?,"
        "execution_claimed_at_utc=? WHERE attempt_id=?",
        (claim, _CLAIMED_AT, attempt.attempt_id),
    )
    repository._conn.commit()
    if state != "running":
        _finish_terminal_drive(jobs, job.id, state=state)
    return attempt.attempt_id, claim, jobs.get(job.id)


def _terminal_drive(repository: OperatorJobRepository, path: Path, *, state: str = "lost"):
    job = repository.create(
        kind="drive",
        candidate_public_id="cand-1",
        campaign_public_id="camp-1",
        terminal_id="research_01",
        arguments=_drive_arguments(path),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    repository.mark_running(
        job.id,
        pid=41,
        process_started_at_utc=_STARTED_AT,
        executable=sys.executable,
        fingerprint="f" * 64,
    )
    if state != "running":
        _finish_terminal_drive(repository, job.id, state=state)
    return repository.get(job.id)


def _release(conn, **kwargs):
    from rtb.operator_jobs.professional_claim_recovery import (
        release_execution_claim_for_proven_dead_operator_job,
    )

    return release_execution_claim_for_proven_dead_operator_job(conn, **kwargs)


def _release_arguments(attempt_id: str, operator_job_id: str, *, key: str = "release-1"):
    return {
        "attempt_id": attempt_id,
        "operator_job_id": operator_job_id,
        "actor": "operator@example.test",
        "idempotency_key": key,
        "owner_exists": lambda _owner_name: False,
        "now_fn": lambda: "2026-09-02T15:01:20Z",
    }


def test_proven_dead_terminal_drive_releases_claim_and_allows_reclaim(tmp_path: Path) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, claim, job = _claimed_attempt(attempts, jobs, tmp_path)

    released = _release(conn, **_release_arguments(attempt_id, job.id))

    assert (
        released.attempt_id,
        released.operator_job_id,
        released.actor,
        released.released_at_utc,
        released.proof_kind,
        released.claim_sha256,
    ) == (
        attempt_id,
        job.id,
        "operator@example.test",
        released.released_at_utc,
        "legacy_windows_job_owner_absent_kill_on_close",
        hashlib.sha256(claim.encode()).hexdigest(),
    )
    assert claim not in repr(released)
    current = attempts.get(attempt_id)
    assert current is not None
    assert current.state == "DISPATCHED"
    assert current.execution_claim_token is None
    assert current.execution_claimed_at_utc is None
    assert all(
        getattr(current, field) is None
        for field in (
            "outcome_json", "receipt_json", "receipt_sha256", "verdict", "committed_at_utc"
        )
    )
    assert attempts.claim_execution_durable(
        attempt_id, claim_token="d" * 64, claimed_at_utc="2026-08-14T00:00:04Z"
    ).execution_claim_token == "d" * 64


def test_running_job_refuses_release_without_mutating_claim(tmp_path: Path) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, claim, job = _claimed_attempt(attempts, jobs, tmp_path, state="running")

    with pytest.raises(ValueError, match="terminal|running|proof"):
        _release(conn, **_release_arguments(attempt_id, job.id))

    assert attempts.get(attempt_id).execution_claim_token == claim


def test_committed_attempt_refuses_release(tmp_path: Path) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, claim, job = _claimed_attempt(attempts, jobs, tmp_path)
    conn.execute("DROP TRIGGER professional_stage_attempts_commit_once")
    conn.execute(
        "UPDATE professional_stage_attempts SET state='COMMITTED',outcome_json='{}',"
        "verdict='FAIL',committed_at_utc='2026-08-14T00:00:02Z' WHERE attempt_id=?",
        (attempt_id,),
    )
    conn.commit()

    with pytest.raises(ValueError, match="COMMITTED|committed"):
        _release(conn, **_release_arguments(attempt_id, job.id))

    assert attempts.get(attempt_id).execution_claim_token == claim


def test_release_audit_is_immutable_and_idempotent_without_clearing_a_later_claim(
    tmp_path: Path,
) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, _claim, job = _claimed_attempt(attempts, jobs, tmp_path)
    arguments = _release_arguments(attempt_id, job.id)

    first = _release(conn, **arguments)
    attempts.claim_execution_durable(
        attempt_id, claim_token="e" * 64, claimed_at_utc="2026-08-14T00:00:04Z"
    )
    replay = _release(conn, **arguments)

    assert replay == first
    assert attempts.get(attempt_id).execution_claim_token == "e" * 64
    audit_rows = conn.execute(
        "SELECT release_id,attempt_id,operator_job_id,actor,released_at_utc,"
        "proof_kind,claim_sha256 "
        "FROM professional_claim_releases"
    ).fetchall()
    assert audit_rows == [
        (
            first.release_id,
            attempt_id,
            job.id,
            "operator@example.test",
            first.released_at_utc,
            "legacy_windows_job_owner_absent_kill_on_close",
            first.claim_sha256,
        )
    ]
    conflicting = _release_arguments(attempt_id, job.id, key="release-1")
    conflicting["actor"] = "another-operator@example.test"
    with pytest.raises((ValueError, sqlite3.IntegrityError), match="idempotency|material|conflict"):
        _release(conn, **conflicting)


def test_generic_indeterminate_lost_refuses_release(tmp_path: Path) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, claim, job = _claimed_attempt(attempts, jobs, tmp_path)
    conn.execute(
        "UPDATE operator_jobs SET error=? WHERE id=?",
        ("indeterminate: accounting mismatch", job.id),
    )
    conn.commit()

    with pytest.raises(ValueError, match="proof|diagnostic|lost"):
        _release(conn, **_release_arguments(attempt_id, job.id))

    assert attempts.get(attempt_id).execution_claim_token == claim


def test_legacy_restart_owner_absence_diagnostic_mints_canonical_authority(tmp_path: Path) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, _claim, job = _claimed_attempt(attempts, jobs, tmp_path)
    conn.execute(
        "UPDATE operator_jobs SET error=? WHERE id=?",
        ("persisted owner is absent after restart; kill-on-close ended its tree", job.id),
    )
    conn.commit()

    released = _release(conn, **_release_arguments(attempt_id, job.id))

    proof = conn.execute(
        "SELECT proof_json FROM operator_job_tree_end_authorities WHERE operator_job_id=?",
        (job.id,),
    ).fetchone()[0]
    assert released.proof_kind == "legacy_windows_job_owner_absent_kill_on_close"
    assert json.loads(proof)["diagnostic"] == (
        "persisted owner is absent after restart; kill-on-close ended its tree"
    )


def test_tree_end_operations_reject_caller_supplied_diagnostic_or_source(tmp_path: Path) -> None:
    _conn, _attempts, jobs = _repositories(tmp_path)
    job = _terminal_drive(jobs, tmp_path)

    with pytest.raises(TypeError):
        jobs.record_legacy_tree_end_authority(job.id, diagnostic="forged owner absence")
    with pytest.raises(ValueError, match="unsupported tree-end authority source"):
        jobs.mark_lost_with_tree_end_authority(job.id, source="forged")


def test_requester_shutdown_after_detached_handoff_does_not_kill_owner_tree(
    tmp_path: Path, monkeypatch
) -> None:
    conn, _attempts, jobs = _repositories(tmp_path)
    job = jobs.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="camp-1",
        terminal_id="research_01", arguments=_drive_arguments(tmp_path),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    finished: list[bool] = []

    class Owned:
        metadata = OwnedProcessMetadata(41, "2026-08-14T00:00:00Z", sys.executable, "drive")
        termination_forces_lost = False
        termination_diagnostic = None

        def resume(self):
            return None

        def request_termination(self):
            raise AssertionError("requester shutdown must not terminate a detached owner tree")

        def terminate_tree(self):
            raise AssertionError("requester shutdown must not terminate a detached owner tree")

        def communicate_tree(self):
            return 0, "", ""

        def close(self):
            return None

    class DetachedLauncher:
        def handoff(self, db_path, job_id, handoff_token):
            assert (
                supervisor._key(tmp_path / "professional-release.db", job.id)
                not in supervisor._OWNED
            )
            supervisor.run_owned_job(db_path, job_id, handoff_token)
            supervisor.shutdown_owned_jobs(tmp_path / "professional-release.db")
            finished.append(True)

    monkeypatch.setattr(supervisor, "DetachedOwnerLauncher", DetachedLauncher)
    monkeypatch.setattr(
        supervisor,
        "OwnedProcessLauncher",
        lambda: type(
            "Launcher", (), {"start": lambda *_args, **_kwargs: Owned()}
        )()
    )
    supervisor.launch_job(tmp_path / "professional-release.db", job.id, _drive_arguments(tmp_path))

    assert finished == [True]
    assert OperatorJobRepository(conn).get(job.id).state == "succeeded"


def test_detached_owner_still_terminates_for_deadline_and_persists_indeterminate_lost(
    tmp_path: Path, monkeypatch
) -> None:
    conn, _attempts, jobs = _repositories(tmp_path)
    job = jobs.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="camp-1",
        terminal_id="research_01", arguments=_drive_arguments(tmp_path),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
    conn.execute(
        "UPDATE operator_jobs SET deadline_at_utc='2099-01-01T00:00:00Z' WHERE id=?",
        (job.id,),
    )
    conn.commit()

    class Owned:
        metadata = OwnedProcessMetadata(41, "2026-08-14T00:00:00Z", sys.executable, "drive")
        termination_forces_lost = False
        termination_diagnostic = "indeterminate: accounting mismatch"
        terminated = False

        def resume(self):
            return None

        def request_termination(self):
            self.terminated = True
            self.termination_forces_lost = True

        def terminate_tree(self):
            self.terminated = True
            self.termination_forces_lost = True

        def communicate_tree(self):
            return 1, "", ""

        def close(self):
            return None

    owned = Owned()

    class DetachedLauncher:
        def handoff(self, db_path, job_id, handoff_token):
            supervisor.run_owned_job(db_path, job_id, handoff_token)

    monkeypatch.setattr(supervisor, "DetachedOwnerLauncher", DetachedLauncher)
    monkeypatch.setattr(
        supervisor, "_deadline_watch",
        lambda _db, _job, value, _stop, expired, *_args, **_kwargs: (
            value.request_termination(), expired.set()
        ),
    )
    monkeypatch.setattr(
        supervisor,
        "OwnedProcessLauncher",
        lambda: type(
            "Launcher", (), {"start": lambda *_args, **_kwargs: owned}
        )()
    )
    supervisor.launch_job(tmp_path / "professional-release.db", job.id, _drive_arguments(tmp_path))

    outcome = OperatorJobRepository(conn).get(job.id)
    assert owned.terminated is True
    assert outcome.state == "lost"
    assert "indeterminate" in (outcome.error or "")


def test_mcp_registers_and_dispatches_professional_claim_release(tmp_path: Path, fake_mt5) -> None:
    from rtb.mcp.professional_claim_recovery import ProfessionalClaimRecoveryContext
    from rtb.mcp.server import RtbMcpServer
    from rtb.mt5client.connection import MT5Connection
    from rtb.mt5client.types import TerminalConnectionConfig
    from rtb.registry.models import Mode, TerminalConfig
    from tests.test_mcp_server import authoring_context, verification_context

    authoring_context = authoring_context.__wrapped__(tmp_path)
    verification_context = verification_context.__wrapped__(tmp_path)
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, _claim, job = _claimed_attempt(attempts, jobs, tmp_path)
    connection = MT5Connection(
        api=fake_mt5,
        cfg=TerminalConnectionConfig(path=None, installed=True),
    )
    connection.connect()
    server = RtbMcpServer(
        TerminalConfig(
            id="research_01",
            path="C:/MT5/x/terminal64.exe",
            mode=Mode.RESEARCH,
            installed=False,
        ),
        connection,
        authoring_context=authoring_context,
        verification_context=verification_context,
        professional_claim_recovery_context=ProfessionalClaimRecoveryContext(
            conn=conn,
            owner_exists=lambda _owner_name: False,
            now_fn=lambda: datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        ),
    )

    assert "release_professional_attempt_claim" in server.tool_names
    payload = json.loads(server.dispatch("release_professional_attempt_claim", {
        "attempt_id": attempt_id,
        "operator_job_id": job.id,
        "actor": "operator@example.test",
        "idempotency_key": "mcp-release-1",
    })[0].text)
    assert payload["ok"] is True
    assert payload["status"] == "released"
    assert {
        "release_id", "attempt_id", "operator_job_id", "actor", "released_at_utc",
        "proof_kind", "claim_sha256",
    } <= set(payload)
    refusal = json.loads(server.dispatch("release_professional_attempt_claim", {
        "attempt_id": attempt_id,
        "operator_job_id": job.id,
        "actor": "operator@example.test",
    })[0].text)
    assert refusal["ok"] is False
    assert refusal["status"] == "error"


def _post_migration_claimed_job(
    conn, attempts, jobs, path: Path, *, claimed_at: str, operator_bound: bool = False,
):
    job = jobs.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="camp-1",
        terminal_id="research_01", arguments=_drive_arguments(path), intent_sha256="a" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    jobs.mark_running(
        job.id, pid=42, process_started_at_utc=claimed_at, executable=sys.executable,
        fingerprint="f" * 64,
    )
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=2, identity=_reservation(),
        dispatched_at_utc=claimed_at,
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="d" * 64, claimed_at_utc=claimed_at,
        operator_job_id=job.id if operator_bound else None,
        owner_name=job.owner_name if operator_bound else None,
    )
    return attempt.attempt_id, job


@pytest.mark.parametrize("claimed_at", ["2020-08-14T00:00:01Z", "2026-08-14T00:00:01Z"])
def test_post_061_direct_cli_claim_refuses_mcp_release(
    tmp_path: Path, claimed_at: str,
) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, job = _post_migration_claimed_job(
        conn, attempts, jobs, tmp_path, claimed_at=claimed_at,
    )
    with patch("rtb.storage.operator_jobs._now", return_value=_FINISHED_AT):
        jobs.mark_lost_with_tree_end_authority(job.id, source=TreeEndAuthoritySource.RECONCILE)

    with pytest.raises(ValueError, match="direct CLI claim is reboot-offline-only"):
        _release(conn, **_release_arguments(attempt_id, job.id))


def test_operator_bound_post_061_claim_releases(tmp_path: Path) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, job = _post_migration_claimed_job(
        conn, attempts, jobs, tmp_path, claimed_at="2020-08-14T00:00:01Z",
        operator_bound=True,
    )
    with patch("rtb.storage.operator_jobs._now", return_value=_FINISHED_AT):
        jobs.mark_lost_with_tree_end_authority(job.id, source=TreeEndAuthoritySource.RECONCILE)

    released = _release(conn, **_release_arguments(attempt_id, job.id))

    assert released.proof_kind == "bound_windows_job_owner_absent_kill_on_close"


def test_conclusive_controlled_deadline_lost_releases_bound_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, job = _post_migration_claimed_job(
        conn, attempts, jobs, tmp_path, claimed_at="2099-09-02T14:31:33Z", operator_bound=True,
    )
    conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
    conn.execute(
        "UPDATE operator_jobs SET deadline_at_utc='2099-09-02T14:59:00Z' WHERE id=?", (job.id,)
    )
    conn.commit()
    from rtb.storage.operator_watchdog import OperatorWatchdogRepository

    with patch("rtb.storage.operator_watchdog._now", return_value="2099-09-02T15:00:01Z"):
        OperatorWatchdogRepository(conn).append_termination(
            job_id=job.id, cause="absolute_deadline", owner_name=str(job.owner_name), root_pid=42,
            termination_evidence="invoked_affected", total_processes=1, active_processes=0,
            observation_diagnostic=None, initiated_at_utc="2099-09-02T15:00:00Z",
            activity_id=f"{attempt_id}:mt5",
        )
    monkeypatch.setattr("rtb.storage.operator_jobs._now", lambda: "2099-09-02T15:01:00Z")
    jobs.finish(
        job.id, state="lost", exit_code=1, stdout="", stderr="",
        error="absolute-deadline controlled termination affected the owned tree",
    )

    released = _release(
        conn,
        **{
            **_release_arguments(attempt_id, job.id, key="controlled-deadline"),
            "now_fn": lambda: "2099-09-02T15:02:00Z",
        },
    )

    assert released.proof_kind == "bound_windows_job_owner_absent_kill_on_close"
    assert attempts.get(attempt_id).execution_claim_token is None
    assert conn.execute(
        "SELECT COUNT(*) FROM operator_job_tree_end_authorities WHERE operator_job_id=?", (job.id,)
    ).fetchone() == (1,)
    monkeypatch.setattr(
        "rtb.storage.operator_jobs._now",
        lambda: datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    )
    successor, recovery, created = jobs.recover_failed_drive(job.id, owner_absent=True)
    assert created is True
    assert recovery["predecessor_job_id"] == job.id
    assert successor.action == "drive_recovery"
    assert jobs.get(job.id).state == "lost"
    from rtb.storage.operator_jobs import is_canonical_drive_recovery_lineage_member
    assert is_canonical_drive_recovery_lineage_member(conn, successor.id)


def test_controlled_release_refuses_non_mt5_activity_even_with_preexisting_authority(
    tmp_path: Path,
) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    attempt_id, job = _post_migration_claimed_job(
        conn, attempts, jobs, tmp_path, claimed_at="2026-09-02T14:31:33Z", operator_bound=True,
    )
    conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
    conn.execute(
        "UPDATE operator_jobs SET deadline_at_utc='2099-09-02T14:59:00Z' WHERE id=?", (job.id,)
    )
    conn.commit()
    from rtb.storage.operator_watchdog import OperatorWatchdogRepository

    with patch("rtb.storage.operator_watchdog._now", return_value="2099-09-02T15:00:01Z"):
        OperatorWatchdogRepository(conn).append_termination(
            job_id=job.id, cause="absolute_deadline", owner_name=str(job.owner_name), root_pid=42,
            termination_evidence="invoked_affected", total_processes=1, active_processes=0,
            observation_diagnostic=None, initiated_at_utc="2099-09-02T15:00:00Z",
            activity_id=f"{attempt_id}:other",
        )
    with patch("rtb.storage.operator_jobs._now", return_value=_FINISHED_AT):
        jobs.finish(job.id, state="lost", exit_code=1, stdout="", stderr="", error="lost")
    jobs.record_controlled_termination_tree_end_authority(job.id)

    with pytest.raises(ValueError, match="exact termination activity"):
        _release(conn, **_release_arguments(attempt_id, job.id, key="wrong-controlled-activity"))

    assert attempts.get(attempt_id).execution_claim_token == "d" * 64


def test_second_resolution_claim_release_normalizes_subsecond_job_start(
    tmp_path: Path, monkeypatch,
) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    dispatched_at = claimed_at = "2026-09-03T15:32:31Z"
    started_at = "2026-09-03T15:32:31.021263Z"
    finished_at = "2026-09-03T15:32:32.000001Z"
    released_at = "2026-09-03T15:32:33.000001Z"
    job = jobs.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="camp-1",
        terminal_id="research_01", arguments=_drive_arguments(tmp_path),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    jobs.mark_running(
        job.id, pid=42, process_started_at_utc=started_at, executable=sys.executable,
        fingerprint="f" * 64,
    )
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=2, identity=_reservation(),
        dispatched_at_utc=dispatched_at,
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="d" * 64, claimed_at_utc=claimed_at,
        operator_job_id=job.id, owner_name=job.owner_name,
    )
    monkeypatch.setattr("rtb.storage.operator_jobs._now", lambda: finished_at)
    jobs.mark_lost_with_tree_end_authority(job.id, source=TreeEndAuthoritySource.RECONCILE)

    released = _release(
        conn, **{
            **_release_arguments(attempt.attempt_id, job.id, key="second-resolution-release"),
            "now_fn": lambda: released_at,
        }
    )

    assert released.proof_kind == "bound_windows_job_owner_absent_kill_on_close"
    assert attempts.get(attempt.attempt_id).execution_claim_token is None


def test_full_precision_claim_release_refuses_subsecond_inversion(
    tmp_path: Path, monkeypatch,
) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    dispatched_at = claimed_at = "2026-09-03T15:32:31.000001Z"
    started_at = "2026-09-03T15:32:31.021263Z"
    finished_at = "2026-09-03T15:32:32.000001Z"
    released_at = "2026-09-03T15:32:33.000001Z"
    job = jobs.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="camp-1",
        terminal_id="research_01", arguments=_drive_arguments(tmp_path),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    jobs.mark_running(
        job.id, pid=42, process_started_at_utc=started_at, executable=sys.executable,
        fingerprint="f" * 64,
    )
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=2, identity=_reservation(),
        dispatched_at_utc=dispatched_at,
    )
    attempts._conn.execute(
        "UPDATE professional_stage_attempts SET execution_claim_token=?,"
        "execution_claimed_at_utc=? WHERE attempt_id=?",
        ("d" * 64, claimed_at, attempt.attempt_id),
    )
    attempts._conn.commit()
    monkeypatch.setattr("rtb.storage.operator_jobs._now", lambda: finished_at)
    jobs.mark_lost_with_tree_end_authority(job.id, source=TreeEndAuthoritySource.RECONCILE)

    with pytest.raises(ValueError, match="strict lifecycle interval"):
        _release(
            conn, **{
                **_release_arguments(attempt.attempt_id, job.id, key="inverted-seconds-release"),
                "now_fn": lambda: released_at,
            }
        )

    assert attempts.get(attempt.attempt_id).execution_claim_token == "d" * 64


def test_candidate_22_release_preserves_real_lifecycle_causal_order(
    tmp_path: Path, monkeypatch,
) -> None:
    conn, attempts, jobs = _repositories(tmp_path)
    started_at = "2026-09-02T14:31:32.198288Z"
    dispatched_at = claimed_at = "2026-09-02T14:31:33Z"
    finished_at = "2026-09-02T15:01:19.526067Z"
    released_at = "2026-09-02T15:01:20Z"
    job = jobs.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="camp-1",
        terminal_id="research_01", arguments=_drive_arguments(tmp_path),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    jobs.mark_running(
        job.id, pid=42, process_started_at_utc=started_at, executable=sys.executable,
        fingerprint="f" * 64,
    )
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=2, identity=_reservation(),
        dispatched_at_utc=dispatched_at,
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="d" * 64, claimed_at_utc=claimed_at,
        operator_job_id=job.id, owner_name=job.owner_name,
    )
    monkeypatch.setattr("rtb.storage.operator_jobs._now", lambda: finished_at)
    jobs.mark_lost_with_tree_end_authority(job.id, source=TreeEndAuthoritySource.RECONCILE)

    assert started_at <= dispatched_at <= claimed_at <= finished_at <= released_at
    arguments = _release_arguments(attempt.attempt_id, job.id, key="candidate-22-release")
    arguments["now_fn"] = lambda: released_at
    released = _release(conn, **arguments)

    assert released.proof_kind == "bound_windows_job_owner_absent_kill_on_close"
    current = attempts.get(attempt.attempt_id)
    assert current is not None
    assert current.execution_claim_token is None
    assert current.execution_claimed_at_utc is None
