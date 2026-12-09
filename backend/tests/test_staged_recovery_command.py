import dataclasses
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from backend.tests.test_orchestrator_bootstrap import _valid_config
from backend.tests.test_staged_optimization_resume import _db, _receipt, _run

from rtb.fidelity import ExecutionFidelityPolicy
from rtb.operator_jobs.staged import _intent
from rtb.orchestrator import staged_recovery
from rtb.orchestrator.staged_recovery import (
    StagedRecoveryRefusal,
    _parser,
    recover_staged_dispatch,
)
from rtb.process_inventory import ProcessInfo, process_fingerprint
from rtb.storage.evidence import (
    ProfessionalAttemptRepository,
    StagedOptimizationRepository,
)
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.storage.operator_jobs import OperatorJobRepository


@pytest.fixture(autouse=True)
def _authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def _stuck(conn):
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    return StagedOptimizationRepository(conn).list_dispatches(1)[0]


def _failed_job(conn, database: Path, *, result_path=None):
    arguments = (
        sys.executable, "-m", "rtb.orchestrator", "--candidate-id", "cand-1",
        "--db", str(database.resolve()), "--terminal-id", "research_01",
        "--tick-pin-terminal-dir", str((database.parent / "Research-01").resolve()),
    )
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="c-1",
        terminal_id="research_01", arguments=arguments, action="drive",
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    repository.mark_running(
        job.id, pid=424242, process_started_at_utc="2026-08-24T00:00:00Z",
        executable=sys.executable, fingerprint="f" * 64,
    )
    repository.finish(
        job.id, state="failed", exit_code=1, stdout="", stderr="",
        result_path=result_path,
    )
    return repository.get(job.id)


def _failed_staged_job(conn, database: Path, dispatch_id: str, *, result_path=None):
    config = database.parent / "config" / "pipeline.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(_valid_config()), encoding="utf-8")
    arguments = (
        sys.executable, "-m", "rtb.orchestrator.staged_execution",
        "--candidate-id", "cand-1", "--dispatch-id", dispatch_id,
        "--db", str(database.resolve()), "--terminal-id", "research_01",
        "--config", str(config.resolve()),
        "--profile-sha256", hashlib.sha256(config.read_bytes()).hexdigest(),
        "--tick-pin-terminal-dir", str((database.parent / "Research-01").resolve()),
    )
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="staged_execution", candidate_public_id="cand-1",
        campaign_public_id="c-1", terminal_id="research_01", arguments=arguments,
        action="staged_execution", request_public_id=dispatch_id,
        intent_sha256=_intent(arguments), deadline_at_utc="2099-01-01T00:00:00Z",
    )
    started = "2026-08-24T00:00:00Z"
    identity = ProcessInfo(
        424243, sys.executable, subprocess.list2cmdline(arguments), started,
    )
    repository.mark_running(
        job.id, pid=identity.pid, process_started_at_utc=started,
        executable=sys.executable, fingerprint=process_fingerprint(identity),
    )
    repository.finish(
        job.id, state="failed", exit_code=1, stdout="", stderr="",
        result_path=result_path,
    )
    return repository.get(job.id)


def _failed_drive_job(
    conn, database: Path, *, attestation_failure: str | None = None,
    report_binding: dict | None = None, symbol: str = "EURUSD", on_running=None,
):
    config = database.parent / "config" / "pipeline.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(_valid_config()), encoding="utf-8")
    arguments = (
        sys.executable, "-m", "rtb.orchestrator", "--candidate-id", "cand-1",
        "--db", str(database.resolve()), "--registry", "terminals.yaml",
        "--terminal-id", "research_01", "--config", str(config.resolve()),
        "--profile-sha256", hashlib.sha256(config.read_bytes()).hexdigest(),
        "--symbol", symbol, "--period", "H1", "--tick-pin-terminal-dir",
        str((database.parent / "Research-01").resolve()),
    )
    intent = hashlib.sha256(json.dumps(
        {"action": "drive", "arguments": arguments},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="c-1",
        terminal_id="research_01", arguments=arguments, action="drive",
        intent_sha256=intent, deadline_at_utc="2099-01-01T00:00:00Z",
    )
    started = "2026-08-18T00:00:00Z"
    identity = ProcessInfo(
        424244, sys.executable, subprocess.list2cmdline(arguments), started,
    )
    repository.mark_running(
        job.id, pid=identity.pid, process_started_at_utc=started,
        executable=sys.executable, fingerprint=process_fingerprint(identity),
    )
    if on_running is not None:
        on_running(repository.get(job.id))
    stdout = ""
    if attestation_failure is not None:
        stdout = json.dumps({
            "kind": "FAILED", "candidate_id": "cand-1", "campaign_id": "c-1",
            "failure": attestation_failure, "report_binding": report_binding,
        })
    repository.finish(job.id, state="failed", exit_code=1, stdout=stdout, stderr="")
    return repository.get(job.id)


def _failed_drive_recovery_job(conn, database: Path, *, append_later_successor: bool = False):
    predecessor = _failed_drive_job(conn, database)
    repository = OperatorJobRepository(conn)
    successor, _recovery, _created = repository.recover_failed_drive(
        predecessor.id, owner_absent=True,
    )
    started = "2026-08-19T00:00:00Z"
    identity = ProcessInfo(
        424245, sys.executable, subprocess.list2cmdline(successor.arguments), started,
    )
    repository.mark_running(
        successor.id, pid=identity.pid, process_started_at_utc=started,
        executable=sys.executable, fingerprint=process_fingerprint(identity),
    )
    repository.finish(successor.id, state="failed", exit_code=1, stdout="", stderr="")
    if append_later_successor:
        later, _recovery, _created = repository.recover_failed_drive(
            successor.id, owner_absent=True,
        )
        repository.finish(later.id, state="failed", exit_code=1, stdout="", stderr="")
    return repository.get(successor.id)


def _recover(
    conn, database: Path, dispatch_id: str, job_id: str, processes=(),
    now="2026-12-09T15:15:15Z",
):
    ExecutionFidelityRepository(conn).pin(
        campaign_id=1, policy=ExecutionFidelityPolicy(), recorded_at_utc="2026-01-01T00:00:00Z",
    )
    return recover_staged_dispatch(
        conn, database=database, candidate_public_id="cand-1",
        dispatch_id=dispatch_id, failed_job_id=job_id, inventory=lambda: processes,
        now_fn=lambda: now,
    )


def test_recovery_consumes_the_same_profile_bytes_it_admits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    job = _failed_staged_job(conn, database, dispatch.dispatch_id)
    config = database.parent / "config" / "pipeline.json"
    initial = json.loads(config.read_text(encoding="utf-8"))
    replacement = {**initial, "smoke": {**initial["smoke"], "window_days": 31}}
    original_loader = staged_recovery.load_profile_document
    loaded: list[Path] = []
    consumed: list[int] = []

    def load_once(path: Path):
        document = original_loader(path)
        loaded.append(path)
        path.write_text(json.dumps(replacement), encoding="utf-8")
        return document

    monkeypatch.setattr(staged_recovery, "load_profile_document", load_once, raising=False)
    monkeypatch.setattr(
        "rtb.orchestrator.__main__._verify_campaign_config",
        lambda _conn, _campaign, configs: consumed.append(configs.smoke.window_days),
    )

    result = _recover(conn, database, dispatch.dispatch_id, job.id)

    assert result["status"] == "recovered"
    assert loaded == [config]
    assert consumed == [initial["smoke"]["window_days"]]


def test_exact_offline_recovery_is_idempotent_and_does_not_touch_oos(tmp_path: Path) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    job = _failed_staged_job(conn, database, dispatch.dispatch_id)

    first = _recover(conn, database, dispatch.dispatch_id, job.id)
    with pytest.raises(StagedRecoveryRefusal, match="persisted recovery authority"):
        _recover(conn, database, dispatch.dispatch_id, "definitely-missing")
    second = _recover(conn, database, dispatch.dispatch_id, job.id, now="much-later")

    assert second == first
    assert first["original_dispatch_id"] == dispatch.dispatch_id
    assert first["original_attempt_ordinal"] == 1
    assert first["replacement_attempt_ordinal"] == 2
    assert first["oos_before"] == first["oos_after"] == {
        "global_results": 0, "target_results": 0, "target_dispatch_owners": 0,
        "target_final_owners": 0, "target_final_bindings": 0,
    }
    assert conn.execute("SELECT COUNT(*) FROM staged_attempt_recoveries").fetchone()[0] == 1


def test_offline_recovery_atomically_replaces_linked_professional_attempt(
    tmp_path: Path,
) -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    dispatch = next(
        row for row in StagedOptimizationRepository(conn).list_dispatches(1)
        if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0
    )
    reservation = dataclasses.replace(
        _receipt().reservation_identity,
        candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json='{"p":0}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1,
        identity=reservation, dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="e" * 64,
        claimed_at_utc="2026-08-19T00:00:01Z",
    )
    database = tmp_path / "custom-root" / "research.db"
    job = _failed_drive_recovery_job(conn, database, append_later_successor=True)
    terminal = database.parent / "Research-01"
    terminal.mkdir()
    config = database.parent / "config" / "pipeline.json"

    def recover():
        return _recover(conn, database, dispatch.dispatch_id, job.id)

    ambiguous = config.parent.parent / "backend/var/tester_jobs/professional" / attempt.attempt_id
    config.write_text("{}", encoding="utf-8")
    with pytest.raises(StagedRecoveryRefusal, match="profile changed after failed job admission"):
        recover()
    assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None
    config.write_text(json.dumps(_valid_config()), encoding="utf-8")
    ambiguous.mkdir(parents=True)
    with pytest.raises(StagedRecoveryRefusal, match="tester config is absent or ambiguous"):
        recover()
    tester_config = ambiguous / "tester.ini"
    tester_config.write_text("Report=../escape", encoding="utf-16-le")
    with pytest.raises(StagedRecoveryRefusal, match="report identity is ambiguous"):
        recover()
    tester_config.write_text("Report=terminal-only", encoding="utf-16-le")
    terminal_report = terminal / "terminal-only.htm"
    terminal_report.touch()
    with pytest.raises(StagedRecoveryRefusal, match="terminal report"):
        recover()
    terminal_report.unlink()
    result = recover()

    replacement = StagedOptimizationRepository(conn).get_dispatch(
        result["replacement_dispatch_id"]
    )
    assert result["failed_job_id"] == job.id
    assert result["original_professional_attempt_id"] == attempt.attempt_id
    assert result["replacement_professional_ordinal"] == 4
    assert json.loads(replacement.identity_json)["professional_ordinal"] == 4


def test_failed_drive_can_recover_only_the_dispatch_claimed_during_its_run(
    tmp_path: Path,
) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    job = _failed_drive_job(conn, database)

    result = _recover(conn, database, dispatch.dispatch_id, job.id)

    assert result["failed_job_id"] == job.id
    assert result["replacement_attempt_ordinal"] == 2
    payload = json.loads(conn.execute(
        "SELECT payload_json FROM staged_attempt_recoveries WHERE dispatch_id=?",
        (dispatch.dispatch_id,),
    ).fetchone()[0])
    assert payload["proof"]["failure_authority"] == {
        "kind": "failed_drive_job", "job_id": job.id,
        "intent_sha256": job.intent_sha256,
        "request_public_id": dispatch.dispatch_id,
    }


def test_unlinked_drive_recovery_action_refuses_staged_recovery(tmp_path: Path) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    original = _failed_drive_job(conn, database)
    repository = OperatorJobRepository(conn)
    forged = repository.create(
        kind="drive", candidate_public_id=original.candidate_public_id,
        campaign_public_id=original.campaign_public_id, terminal_id=original.terminal_id,
        arguments=original.arguments, action="drive_recovery",
        intent_sha256=original.intent_sha256, deadline_at_utc="2099-01-01T00:00:00Z",
    )
    started = "2020-01-01T00:00:00Z"
    identity = ProcessInfo(
        424246, sys.executable, subprocess.list2cmdline(forged.arguments), started,
    )
    repository.mark_running(
        forged.id, pid=identity.pid, process_started_at_utc=started,
        executable=sys.executable, fingerprint=process_fingerprint(identity),
    )
    repository.finish(forged.id, state="failed", exit_code=1, stdout="", stderr="")

    with pytest.raises(StagedRecoveryRefusal, match="exact failed execution job"):
        _recover(conn, database, dispatch.dispatch_id, forged.id)
    assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None


@pytest.mark.parametrize(
    ("failure", "recovers"),
    [
        ("TickAttestationError('ordered digest mismatch')", False),
        ("ValidMarketDivergence('validated market tick divergence')", False),
        ("ValidMarketDivergence('altered market tick divergence')", False),
        ("ValidMarketDivergenceError('validated market tick divergence')", False),
    ],
)
def test_failed_drive_attestation_recovery_preserves_untrusted_report(
    tmp_path: Path, failure: str, recovers: bool,
) -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    dispatch = next(
        row for row in StagedOptimizationRepository(conn).list_dispatches(1)
        if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0
    )
    reservation = dataclasses.replace(
        _receipt().reservation_identity,
        candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json='{"p":0}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1,
        identity=reservation, dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="e" * 64,
        claimed_at_utc="2026-08-19T00:00:01Z",
    )
    database = tmp_path / "research.db"
    job = _failed_drive_job(conn, database, attestation_failure=failure)
    terminal = database.parent / "Research-01"
    terminal.mkdir()
    work_dir = database.parent / "backend/var/tester_jobs/professional" / attempt.attempt_id
    work_dir.mkdir(parents=True)
    (work_dir / "tester.ini").write_text("Report=untrusted", encoding="utf-16-le")
    report = work_dir / "report.htm"
    report.write_text("untrusted metrics", encoding="utf-8")

    if not recovers:
        with pytest.raises(StagedRecoveryRefusal, match="linked professional attempt has a report"):
            _recover(conn, database, dispatch.dispatch_id, job.id)
        assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None
        return

    result = _recover(conn, database, dispatch.dispatch_id, job.id)

    assert result["replacement_attempt_ordinal"] == 2
    assert report.read_text(encoding="utf-8") == "untrusted metrics"
    proof = json.loads(conn.execute(
        "SELECT payload_json FROM staged_attempt_recoveries WHERE dispatch_id=?",
        (dispatch.dispatch_id,),
    ).fetchone()[0])["proof"]
    expected_manifest = [{
        "name": "work/report.htm",
        "sha256": hashlib.sha256(b"untrusted metrics").hexdigest(),
    }]
    assert proof["untrusted_report_sha256"] == hashlib.sha256(json.dumps(
        expected_manifest, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    assert proof["failure_authority"]["kind"] == "failed_drive_attestation_job"
    assert proof["failure_authority"]["failure_sha256"] == hashlib.sha256(
        failure.encode("utf-8")
    ).hexdigest()


def test_legacy_recovery_requires_verified_post_claim_reboot(tmp_path: Path) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    terminal = tmp_path / "Research-01"
    terminal.mkdir()

    with pytest.raises(StagedRecoveryRefusal, match="historical pre-SHA jobs are evidence only"):
        recover_staged_dispatch(
            conn, database=tmp_path / "research.db", candidate_public_id="cand-1",
            dispatch_id=dispatch.dispatch_id, failed_job_id=None, inventory=lambda: (),
            now_fn=lambda: "later", terminal_dir=terminal, terminal_id="research_01",
            config_path=tmp_path / "missing" / "config" / "pipeline.json",
            boot_time_fn=lambda: "2020-01-01T00:00:00Z",
        )

    config = tmp_path / "config" / "pipeline.json"
    config.parent.mkdir()
    config.write_text(json.dumps(_valid_config()), encoding="utf-8")
    with pytest.raises(StagedRecoveryRefusal, match="historical pre-SHA jobs are evidence only"):
        recover_staged_dispatch(
            conn, database=tmp_path / "research.db", candidate_public_id="cand-1",
            dispatch_id=dispatch.dispatch_id, failed_job_id=None, inventory=lambda: (),
            now_fn=lambda: "later", terminal_dir=terminal, terminal_id="research_01",
            config_path=config, boot_time_fn=lambda: "2099-01-01T00:00:00Z",
        )

@pytest.mark.parametrize("blocker", ["process", "report", "job", "drive", "candidate", "dispatch"])
def test_recovery_refusal_matrix_mutates_nothing(tmp_path: Path, blocker: str) -> None:
    conn = _db()
    ExecutionFidelityRepository(conn).pin(
        campaign_id=1, policy=ExecutionFidelityPolicy(), recorded_at_utc="2026-01-01T00:00:00Z",
    )
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    job = (_failed_job(conn, database) if blocker == "drive" else _failed_staged_job(
        conn, database, dispatch.dispatch_id,
        result_path="report.htm" if blocker == "report" else None,
    ))
    processes = (
        (ProcessInfo(job.pid or 0, sys.executable, "owned"),)
        if blocker == "process" else ()
    )
    job_id = "missing" if blocker == "job" else job.id
    candidate_id = "wrong" if blocker == "candidate" else "cand-1"
    dispatch_id = "0" * 64 if blocker == "dispatch" else dispatch.dispatch_id

    with pytest.raises((StagedRecoveryRefusal, KeyError)):
        recover_staged_dispatch(
            conn, database=database, candidate_public_id=candidate_id,
            dispatch_id=dispatch_id, failed_job_id=job_id,
            inventory=lambda: processes, now_fn=lambda: "later",
        )
    assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0


def test_active_drive_and_target_oos_refuse_before_recovery(tmp_path: Path) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    failed = _failed_staged_job(conn, database, dispatch.dispatch_id)
    active = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id="other", campaign_public_id="other",
        terminal_id="research_01", arguments=("python",), action="drive",
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    with pytest.raises(StagedRecoveryRefusal, match="active drive"):
        _recover(conn, database, dispatch.dispatch_id, failed.id)
    OperatorJobRepository(conn).finish(
        active.id, state="failed", exit_code=1, stdout="", stderr="",
    )
    conn.execute(
        "INSERT INTO oos_dispatch_owners (campaign_id,candidate_id,recorded_at_utc) "
        "VALUES (1,1,'now')"
    )
    with pytest.raises(StagedRecoveryRefusal, match="OOS evidence"):
        _recover(conn, database, dispatch.dispatch_id, failed.id)
    assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None


def test_command_requires_explicit_authorization_and_json() -> None:
    with pytest.raises(SystemExit):
        _parser().parse_args([
            "--db", "x", "--candidate-id", "c", "--dispatch-id", "d",
            "--failed-job-id", "j", "--json",
        ])
    parsed = _parser().parse_args([
        "--db", "x", "--candidate-id", "c", "--dispatch-id", "d",
        "--failed-job-id", "j", "--authorize-abandon", "--json",
    ])
    assert parsed.authorize_abandon is parsed.json is True


def test_recovery_module_has_no_launch_or_performance_capability() -> None:
    source = Path("backend/src/rtb/orchestrator/staged_recovery.py").read_text(encoding="utf-8")
    assert "launch_job" not in source and "run_backtest" not in source
    assert "metrics_json" not in source and "SELECT metrics" not in source
