from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import nullcontext
from pathlib import Path

import pytest

import rtb.storage.operator_jobs as operator_jobs
from rtb.api import __main__ as api_main
from rtb.operator_jobs import recovery
from rtb.operator_jobs.mutex import ApiDatabaseMutex, database_identity, mutex_name
from rtb.operator_jobs.notifications import read_terminal_notification
from rtb.operator_jobs.recovery import _instant_epoch, recover_legacy_jobs
from rtb.operator_jobs.supervisor import reconcile_running_jobs
from rtb.process_inventory import ProcessInfo, process_fingerprint
from rtb.storage import db
from rtb.storage.errors import OperatorJobRecoveryError
from rtb.storage.operator_jobs import (
    OperatorJobRepository,
    is_canonical_drive_recovery_lineage_member,
)
from rtb.storage.schema import apply_migrations, latest_version


def _legacy_arguments(path: Path, job_id: str) -> tuple[str, ...]:
    return (
        sys.executable,
        "-m",
        "rtb.approved",
        "--candidate-id",
        f"cand-{job_id}",
        "--db",
        str(path.resolve()),
        "--dest",
        str((path.parent / "approved").resolve()),
        "--generation-root",
        str((path.parent / "generation").resolve()),
    )


def test_recovery_timestamp_normalization_supports_windows_inventory_shapes() -> None:
    iso = _instant_epoch("2026-08-14T12:00:00Z")
    assert _instant_epoch("20260814120000.000000+000") == iso
    assert _instant_epoch(f"/Date({int(iso * 1000)})/") == iso


def _legacy_db(path: Path, *, queued: bool = False, second: bool = False) -> None:
    conn = sqlite3.connect(path)
    apply_migrations(conn, target_version=31)
    rows = [("a", "queued" if queued else "running", 41)]
    if second:
        rows.append(("b", "running", 42))
    for job_id, state, pid in rows:
        arguments = _legacy_arguments(path, job_id)
        identity = ProcessInfo(
            pid, sys.executable, subprocess.list2cmdline(arguments), "2020-01-01T00:00:00Z"
        )
        conn.execute(
            "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
            "terminal_id,arguments_json,pid,process_started_at_utc,executable_path,"
            "command_fingerprint,created_at_utc,stdout,stderr,result_path,error) "
            "VALUES (?, 'export', ?, ?, NULL, NULL, ?, ?, '2020-01-01T00:00:00Z', ?, ?, 'now', "
            "'old stdout', 'old stderr', 'old result', 'original error')",
            (
                job_id,
                state,
                f"cand-{job_id}",
                json.dumps(arguments),
                pid,
                sys.executable,
                process_fingerprint(identity),
            ),
        )
    conn.commit()
    conn.close()


def test_recovery_preserves_profile_sha256_in_legacy_drive_argv(tmp_path: Path) -> None:
    """Recovery preserves legacy argv as evidence, including the durable profile digest."""
    path = tmp_path / "legacy-drive.db"
    arguments = (
        sys.executable, "-m", "rtb.orchestrator", "--candidate-id", "cand-a", "--db",
        str(path.resolve()), "--registry", str(path.with_suffix(".yaml").resolve()),
        "--terminal-id", "research_01", "--config", str(path.with_suffix(".json").resolve()),
        "--profile-sha256",
        "a" * 64, "--symbol", "EURUSD", "--period", "H1", "--tick-pin-terminal-dir",
        str(path.parent.resolve()), "--oos-spend-confirmed", "true",
    )
    conn = sqlite3.connect(path)
    apply_migrations(conn, target_version=31)
    identity = ProcessInfo(
        41, sys.executable, subprocess.list2cmdline(arguments), "2020-01-01T00:00:00Z"
    )
    conn.execute(
        "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
        "terminal_id,arguments_json,pid,process_started_at_utc,executable_path,"
        "command_fingerprint,created_at_utc,stdout,stderr,result_path,error) "
        "VALUES ('drive','drive','running','cand-a','campaign','research_01',"
        "?,?,?,?,?,'now','','','',NULL)",
        (
            json.dumps(arguments),
            41,
            identity.started_at_utc,
            sys.executable,
            process_fingerprint(identity),
        ),
    )
    conn.commit()
    conn.close()

    assert recover_legacy_jobs(
        path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
    ) == ("drive",)
    conn = db.connect(path)
    try:
        assert OperatorJobRepository(conn).get("drive").arguments == arguments
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def _no_real_mutex(monkeypatch):
    monkeypatch.setattr("rtb.operator_jobs.recovery.ApiDatabaseMutex", lambda _path: nullcontext())


def test_recovery_marks_proven_absent_legacy_job_lost_and_preserves_evidence(
    tmp_path: Path,
) -> None:
    path = tmp_path / "legacy.db"
    _legacy_db(path)

    recovered = recover_legacy_jobs(
        path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
    )

    assert recovered == ("a",)
    conn = db.connect(path)
    job = OperatorJobRepository(conn).get("a")
    assert (job.state, job.stdout, job.stderr, job.result_path) == (
        "lost",
        "old stdout",
        "old stderr",
        "old result",
    )
    assert job.error is not None and job.error.startswith("original error\n")
    notice = read_terminal_notification(path, "a")
    assert (notice["job_id"], notice["state"]) == ("a", "lost")
    conn.close()


def test_recovery_notice_failure_cannot_roll_back_lost_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "legacy-notice-failure.db"
    _legacy_db(path)

    def failed_emitter(_database: Path):
        def emit(_job) -> None:
            raise OSError("notification volume unavailable")
        return emit

    monkeypatch.setattr(
        "rtb.storage.operator_jobs.database_notification_emitter", failed_emitter
    )

    assert recover_legacy_jobs(
        path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
    ) == ("a",)
    conn = db.connect(path)
    try:
        assert OperatorJobRepository(conn).get("a").state == "lost"
    finally:
        conn.close()


def test_restart_reconciliation_appends_without_replacing_legacy_error(tmp_path: Path) -> None:
    path = tmp_path / "reconcile.db"
    _legacy_db(path)
    conn = sqlite3.connect(path)
    apply_migrations(conn)
    conn.close()

    reconcile_running_jobs(path)

    conn = db.connect(path)
    try:
        assert OperatorJobRepository(conn).get("a").error == (
            "original error\nlegacy job requires explicit offline recovery"
        )
    finally:
        conn.close()


@pytest.mark.parametrize("blocker", ["queued", "live", "foreign"])
def test_recovery_refuses_blockers_atomically(tmp_path: Path, blocker: str) -> None:
    path = tmp_path / f"{blocker}.db"
    _legacy_db(path, queued=blocker == "queued", second=True)
    identity = ProcessInfo(
        41,
        sys.executable,
        subprocess.list2cmdline(_legacy_arguments(path, "a")),
        "created",
    )
    inventory = ()
    if blocker == "live":
        inventory = (identity,)
    elif blocker == "foreign":
        inventory = (ProcessInfo(41, sys.executable, "foreign", "later"),)

    with pytest.raises(OperatorJobRecoveryError, match="without mutation"):
        recover_legacy_jobs(
            path, inventory=lambda: inventory, boot_time=lambda: "2021-01-01T00:00:00Z"
        )

    conn = db.connect(path)
    assert conn.execute(
        "SELECT id,state,stdout,stderr,result_path FROM operator_jobs ORDER BY id"
    ).fetchall() == [
        (
            "a",
            "queued" if blocker == "queued" else "running",
            "old stdout",
            "old stderr",
            "old result",
        ),
        ("b", "running", "old stdout", "old stderr", "old result"),
    ]
    conn.close()


@pytest.mark.parametrize("malicious_argv", [True, False])
def test_recovery_rejects_unbound_or_unsanctioned_argv_byte_identically(
    tmp_path: Path,
    malicious_argv: bool,
) -> None:
    path = tmp_path / f"argv-{malicious_argv}.db"
    _legacy_db(path)
    valid = _legacy_arguments(path, "a")
    stored_argv = (sys.executable, "-c", "malicious") if malicious_argv else valid
    other_command = (sys.executable, "-c", "different")
    inconsistent = ProcessInfo(
        41, sys.executable, subprocess.list2cmdline(other_command), "created"
    )
    conn = sqlite3.connect(path)
    conn.execute(
        "UPDATE operator_jobs SET arguments_json=?, command_fingerprint=? WHERE id='a'",
        (json.dumps(stored_argv), process_fingerprint(inconsistent)),
    )
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    before = path.read_bytes()

    with pytest.raises(OperatorJobRecoveryError, match="without mutation"):
        recover_legacy_jobs(path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z")

    assert path.read_bytes() == before
    conn = sqlite3.connect(path)
    assert conn.execute(
        "SELECT state,arguments_json,command_fingerprint FROM operator_jobs WHERE id='a'"
    ).fetchone() == ("running", json.dumps(stored_argv), process_fingerprint(inconsistent))
    conn.close()


def test_recovery_rejects_incomplete_identity_byte_identically(tmp_path: Path) -> None:
    path = tmp_path / "incomplete.db"
    _legacy_db(path)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE operator_jobs SET command_fingerprint=NULL WHERE id='a'")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    before = path.read_bytes()

    with pytest.raises(OperatorJobRecoveryError, match="without mutation"):
        recover_legacy_jobs(path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z")

    assert path.read_bytes() == before


def test_recovery_rejects_absent_root_without_reboot_even_with_orphan_grandchild(
    tmp_path: Path,
) -> None:
    path = tmp_path / "orphan.db"
    _legacy_db(path)
    orphan = ProcessInfo(99, sys.executable, "orphan", "2020-01-01T00:02:00Z", 98)
    before = path.read_bytes()

    with pytest.raises(OperatorJobRecoveryError, match="reboot boundary"):
        recover_legacy_jobs(
            path,
            inventory=lambda: (orphan,),
            boot_time=lambda: "2019-01-01T00:00:00Z",
        )

    assert path.read_bytes() == before


def test_recovery_refuses_another_exact_api_without_signalling(tmp_path: Path) -> None:
    path = tmp_path / "peer.db"
    _legacy_db(path)
    peer = ProcessInfo(
        999_999,
        sys.executable,
        f'{sys.executable} -m rtb.api --db "{path.resolve()}" --registry terminals.yaml',
        "now",
    )
    with pytest.raises(OperatorJobRecoveryError, match="another exact rtb.api"):
        recover_legacy_jobs(
            path, inventory=lambda: (peer,), boot_time=lambda: "2021-01-01T00:00:00Z"
        )


def test_recovery_rolls_back_v32_when_peer_appears_at_locked_boundary(tmp_path: Path) -> None:
    path = tmp_path / "peer-race.db"
    _legacy_db(path)
    peer = ProcessInfo(
        999_999,
        sys.executable,
        f'{sys.executable} -m rtb.api --db "{path.resolve()}" --registry terminals.yaml',
        "now",
    )
    inventories = iter(((), (peer,)))
    before = path.read_bytes()

    with pytest.raises(OperatorJobRecoveryError, match="appeared before the atomic"):
        recover_legacy_jobs(
            path,
            inventory=lambda: next(inventories),
            boot_time=lambda: "2021-01-01T00:00:00Z",
        )

    assert path.read_bytes() == before
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 31
        assert conn.execute("SELECT state FROM operator_jobs WHERE id='a'").fetchone() == (
            "running",
        )
    finally:
        conn.close()


def test_recovery_rejects_snapshot_interleaving_before_any_v32_ddl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "snapshot-race.db"
    _legacy_db(path)
    original = recovery._active_legacy_jobs
    calls = 0

    def peer_updates_after_snapshot(conn: sqlite3.Connection):
        nonlocal calls
        jobs = original(conn)
        calls += 1
        if calls == 1:
            peer = sqlite3.connect(path)
            try:
                peer.execute("UPDATE operator_jobs SET error='peer update' WHERE id='a'")
                peer.commit()
            finally:
                peer.close()
        return jobs

    monkeypatch.setattr(recovery, "_active_legacy_jobs", peer_updates_after_snapshot)

    with pytest.raises(OperatorJobRecoveryError, match="snapshot changed before mutation"):
        recover_legacy_jobs(
            path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
        )

    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 31
        assert conn.execute("SELECT state,error FROM operator_jobs WHERE id='a'").fetchone() == (
            "running",
            "peer update",
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(operator_jobs)")}
        assert {"owner_kind", "owner_name"}.isdisjoint(columns)
    finally:
        conn.close()


@pytest.mark.parametrize(("drift", "observed_version"), [("schema", 31), ("version", 30)])
def test_recovery_rejects_schema_drift_between_preparation_and_exclusive_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    drift: str,
    observed_version: int,
) -> None:
    path = tmp_path / "schema-race.db"
    _legacy_db(path)
    original = recovery._prepared_migration_statements

    def drift_after_preparation(conn: sqlite3.Connection, version: int):
        statements = original(conn, version)
        peer = sqlite3.connect(path)
        try:
            if drift == "schema":
                peer.execute("CREATE TABLE peer_schema_drift (id INTEGER PRIMARY KEY)")
            else:
                peer.execute("PRAGMA user_version = 30")
            peer.commit()
        finally:
            peer.close()
        return statements

    monkeypatch.setattr(recovery, "_prepared_migration_statements", drift_after_preparation)

    with pytest.raises(OperatorJobRecoveryError, match="schema changed before mutation"):
        recover_legacy_jobs(
            path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
        )

    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == observed_version
        assert conn.execute("SELECT state,error FROM operator_jobs WHERE id='a'").fetchone() == (
            "running",
            "original error",
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(operator_jobs)")}
        assert {"owner_kind", "owner_name"}.isdisjoint(columns)
    finally:
        conn.close()


def test_existing_api_root_exposes_mutually_exclusive_recovery(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "existing.db"
    path.write_bytes(b"db")
    called: list[Path] = []
    monkeypatch.setattr(api_main, "recover_legacy_jobs", lambda value: called.append(value) or ())

    api_main.main(["--db", str(path), "--recover-operator-jobs"])

    assert called == [path.resolve()]
    with pytest.raises(SystemExit):
        api_main._parse_args(["--db", str(path), "--init-db", "--recover-operator-jobs"])


def test_api_database_mutex_refuses_same_database_peer(tmp_path: Path) -> None:
    first = ApiDatabaseMutex(tmp_path / "same.db")
    second = ApiDatabaseMutex(tmp_path / "same.db")
    first.acquire()
    try:
        with pytest.raises(RuntimeError, match="another API or recovery"):
            second.acquire()
    finally:
        first.close()
    second.acquire()
    second.close()


def test_database_mutex_uses_machine_wide_namespace(tmp_path: Path) -> None:
    assert mutex_name(tmp_path / "same.db").startswith("Global\\RTB-MT5-API-")


def test_database_identity_recognizes_exact_sqlite_memory_token_before_stat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def invalid_windows_path(_self: Path):
        raise OSError(123, "The filename, directory name, or volume label syntax is incorrect")

    monkeypatch.setattr(Path, "stat", invalid_windows_path)

    assert database_identity(Path(":memory:")) == "sqlite-memory"


def test_database_identity_propagates_non_enoent_stat_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "locked.db"

    def denied_stat(_self: Path):
        raise PermissionError("sharing violation")

    monkeypatch.setattr(Path, "stat", denied_stat)

    with pytest.raises(PermissionError, match="sharing violation"):
        database_identity(path)


@pytest.mark.parametrize("db_path", [Path("other.db"), Path("file::memory:")])
def test_database_identity_does_not_suppress_non_enoent_stat_errors(
    db_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def invalid_windows_path(_self: Path):
        raise OSError(123, "The filename, directory name, or volume label syntax is incorrect")

    monkeypatch.setattr(Path, "stat", invalid_windows_path)

    with pytest.raises(OSError, match="filename") as exc_info:
        database_identity(db_path)

    assert exc_info.value.errno == 123


def test_database_identity_uses_path_fallback_only_for_missing_files(tmp_path: Path) -> None:
    path = tmp_path / "missing.db"

    assert database_identity(path) == "path:" + os.path.normcase(os.path.realpath(path))


def _failed_drive(path: Path, *, candidate: str = "candidate") -> str:
    conn = db.connect(path)
    try:
        job = OperatorJobRepository(conn).create(
            kind="drive", candidate_public_id=candidate, campaign_public_id="campaign",
            terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
            intent_sha256="i" * 64, deadline_at_utc="2099-01-01T00:00:00Z",
        )
        OperatorJobRepository(conn).finish(
            job.id, state="failed", exit_code=1, stdout="kept", stderr="kept", error="kept",
        )
        return job.id
    finally:
        conn.close()


@pytest.mark.parametrize("state", ["queued", "running", "succeeded", "lost", "refused"])
def test_failed_drive_replacement_refuses_nonfailed_predecessors(
    tmp_path: Path, state: str,
) -> None:
    path = tmp_path / f"{state}.db"
    conn = db.connect(path)
    try:
        repository = OperatorJobRepository(conn)
        job = repository.create(
            kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
            terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
            deadline_at_utc="2099-01-01T00:00:00Z",
        )
        if state == "running":
            repository.mark_running(
                job.id, pid=7, process_started_at_utc="2026-01-01T00:00:00Z",
                executable=sys.executable, fingerprint="f" * 64,
            )
        elif state != "queued":
            repository.finish(job.id, state=state, exit_code=0, stdout="", stderr="")
        with pytest.raises(ValueError, match="recoverable durable authority"):
            repository.recover_failed_drive(job.id, owner_absent=True)
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone() == (1,)
    finally:
        conn.close()


def test_failed_drive_replacement_is_atomic_deadline_bounded_and_concurrent(tmp_path: Path) -> None:
    path = tmp_path / "replacements.db"
    predecessor_id = _failed_drive(path)
    conn = db.connect(path)
    try:
        conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
        conn.execute(
            "UPDATE operator_jobs SET deadline_at_utc='2000-01-01T00:00:00Z' WHERE id=?",
            (predecessor_id,),
        )
        with pytest.raises(ValueError, match="deadline has elapsed"):
            OperatorJobRepository(conn).recover_failed_drive(predecessor_id, owner_absent=True)
        assert conn.execute("SELECT COUNT(*) FROM drive_recoveries").fetchone() == (0,)
        conn.execute(
            "UPDATE operator_jobs SET deadline_at_utc='2099-01-01T00:00:00Z' WHERE id=?",
            (predecessor_id,),
        )
    finally:
        conn.close()
    barrier = threading.Barrier(2)
    successors: list[str] = []

    def recover() -> None:
        with db.connect(path, check_same_thread=False) as local:
            barrier.wait()
            successor, _recovery, _created = OperatorJobRepository(local).recover_failed_drive(
                predecessor_id, owner_absent=True
            )
            successors.append(successor.id)

    threads = [threading.Thread(target=recover) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with db.connect(path) as check:
        predecessor = OperatorJobRepository(check).get(predecessor_id)
        assert len(set(successors)) == 1
        assert (predecessor.stdout, predecessor.stderr, predecessor.error) == (
            "kept", "kept", "kept"
        )
        assert check.execute("SELECT COUNT(*) FROM drive_recoveries").fetchone() == (1,)
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            check.execute("DELETE FROM drive_recoveries")


@pytest.mark.parametrize(
    ("target", "column", "value"),
    [
        ("first", "kind", "export"),
        ("first", "state", "succeeded"),
        ("first", "owner_kind", "legacy-unowned"),
        ("first", "owner_name", None),
        ("second", "kind", "export"),
        ("second", "action", "drive"),
        ("second", "candidate_public_id", "other-candidate"),
        ("second", "campaign_public_id", None),
        ("second", "terminal_id", "other-terminal"),
        ("second", "arguments_json", '["other"]'),
        ("second", "intent_sha256", "b" * 64),
        ("second", "idempotency_key", "other-recovery-key"),
    ],
)
def test_canonical_drive_recovery_lineage_member_revalidates_current_edges(
    tmp_path: Path, target: str, column: str, value: str | None,
) -> None:
    """Deadline is separately immutable; all other inherited identity fields are mutable."""
    path = tmp_path / "lineage.db"
    conn = db.connect(path)
    try:
        jobs = OperatorJobRepository(conn)
        original = jobs.create(
            kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
            terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
            action="drive", intent_sha256="a" * 64,
            deadline_at_utc="2099-01-01T00:00:00Z",
        )
        jobs.finish(original.id, state="failed", exit_code=1, stdout="", stderr="")
        first, _recovery, _created = jobs.recover_failed_drive(original.id, owner_absent=True)
        jobs.finish(first.id, state="failed", exit_code=1, stdout="", stderr="")
        second, _recovery, _created = jobs.recover_failed_drive(first.id, owner_absent=True)

        assert is_canonical_drive_recovery_lineage_member(conn, first.id)
        assert is_canonical_drive_recovery_lineage_member(conn, second.id)
        job_id = first.id if target == "first" else second.id
        conn.execute(f"UPDATE operator_jobs SET {column}=? WHERE id=?", (value, job_id))
        conn.commit()

        assert not is_canonical_drive_recovery_lineage_member(conn, second.id)
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("kind", "export"), ("action", "drive"),
        ("candidate_public_id", "other-candidate"), ("campaign_public_id", "other-campaign"),
        ("terminal_id", "other-terminal"), ("arguments_json", '["other"]'),
        ("intent_sha256", "b" * 64), ("deadline_at_utc", "2099-02-01T00:00:00Z"),
        ("idempotency_key", "other-recovery-key"),
    ],
)
def test_refused_drive_recovery_lineage_revalidates_successor_inheritance(
    monkeypatch: pytest.MonkeyPatch, column: str, value: str,
) -> None:
    """A stable refused predecessor still requires an exact successor inheritance edge."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript("""
            CREATE TABLE drive_recoveries(root_job_id TEXT, predecessor_job_id TEXT,
                successor_job_id TEXT, ordinal INTEGER, replacement_idempotency_key TEXT);
            CREATE TABLE operator_jobs(id TEXT, kind TEXT, action TEXT, state TEXT,
                owner_kind TEXT, owner_name TEXT, candidate_public_id TEXT,
                campaign_public_id TEXT, terminal_id TEXT, arguments_json TEXT,
                intent_sha256 TEXT, deadline_at_utc TEXT, idempotency_key TEXT);
        """)
        conn.execute(
            "INSERT INTO operator_jobs VALUES('root','drive','drive','refused','windows-job',"
            "'owner','candidate','campaign','research_01','[]',?,'2099-01-01T00:00:00Z','root')",
            ("a" * 64,),
        )
        conn.execute(
            "INSERT INTO operator_jobs VALUES('successor','drive','drive_recovery','queued',"
            "'windows-job','owner','candidate','campaign','research_01','[]',?,'2099-01-01T00:00:00Z','key')",
            ("a" * 64,),
        )
        conn.execute("INSERT INTO drive_recoveries VALUES('root','root','successor',1,'key')")
        conn.execute(f"UPDATE operator_jobs SET {column}=? WHERE id='successor'", (value,))
        monkeypatch.setattr(
            operator_jobs, "_is_known_mission_authentication_refusal", lambda *_args: True
        )

        assert not operator_jobs.is_canonical_drive_recovery_lineage_member(conn, "successor")
    finally:
        conn.close()


def test_canonical_drive_recovery_lineage_member_cannot_mutate_deadline(tmp_path: Path) -> None:
    path = tmp_path / "lineage-deadline.db"
    conn = db.connect(path)
    try:
        jobs = OperatorJobRepository(conn)
        original = jobs.create(
            kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
            terminal_id="research_01", arguments=(sys.executable,), action="drive",
            intent_sha256="a" * 64, deadline_at_utc="2099-01-01T00:00:00Z",
        )
        jobs.finish(original.id, state="failed", exit_code=1, stdout="", stderr="")
        successor, _recovery, _created = jobs.recover_failed_drive(original.id, owner_absent=True)

        with pytest.raises(sqlite3.IntegrityError, match="deadline is immutable"):
            conn.execute(
                "UPDATE operator_jobs SET deadline_at_utc='2099-02-01T00:00:00Z' WHERE id=?",
                (successor.id,),
            )
        assert is_canonical_drive_recovery_lineage_member(conn, successor.id)
    finally:
        conn.close()


def test_migration_051_preserves_populated_schema50_operator_evidence(tmp_path: Path) -> None:
    path = tmp_path / "schema50.db"
    conn = sqlite3.connect(path)
    try:
        apply_migrations(conn, target_version=50)
        conn.execute(
            "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
            "terminal_id,arguments_json,created_at_utc,stdout,stderr,error,owner_kind,owner_name,"
            "deadline_at_utc) VALUES ('failed','drive','failed','candidate','campaign',"
            "'research_01',"
            "'[]','before','stdout','stderr','error','windows-job','Global\\\\failed',"
            "'2099-01-01T00:00:00Z')"
        )
        conn.commit()
        assert apply_migrations(conn) == latest_version()
        assert conn.execute(
            "SELECT state,stdout,stderr,error FROM operator_jobs WHERE id='failed'"
        ).fetchone() == ("failed", "stdout", "stderr", "error")
        assert conn.execute("SELECT COUNT(*) FROM drive_recoveries").fetchone() == (0,)
    finally:
        conn.close()


def test_database_mutex_collapses_hardlink_aliases(tmp_path: Path) -> None:
    original = tmp_path / "original.db"
    alias = tmp_path / "alias.db"
    original.write_bytes(b"sqlite identity")
    os.link(original, alias)
    assert mutex_name(original) == mutex_name(alias)

    first = ApiDatabaseMutex(original)
    second = ApiDatabaseMutex(alias)
    first.acquire()
    try:
        with pytest.raises(RuntimeError, match="another API or recovery"):
            second.acquire()
    finally:
        first.close()


def test_recovery_rejects_hardlink_before_opening_alias_sidecars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = tmp_path / "legacy-original.db"
    alias = tmp_path / "legacy-alias.db"
    _legacy_db(original)
    os.link(original, alias)
    real_connect = sqlite3.connect
    live = real_connect(original)
    live.execute("PRAGMA journal_mode=WAL")
    live.execute("UPDATE operator_jobs SET error='uncheckpointed' WHERE id='a'")
    live.commit()
    assert Path(f"{original}-wal").exists()

    def sqlite_must_not_open(*_args, **_kwargs):
        raise AssertionError("hard-link refusal must precede sqlite3.connect")

    monkeypatch.setattr(recovery.sqlite3, "connect", sqlite_must_not_open)

    try:
        with pytest.raises(OperatorJobRecoveryError, match="hard links"):
            recover_legacy_jobs(
                alias, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
            )
    finally:
        live.close()

    assert not Path(f"{alias}-wal").exists()
    assert not Path(f"{alias}-shm").exists()
    conn = real_connect(original)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 31
        assert conn.execute("SELECT state FROM operator_jobs WHERE id='a'").fetchone() == (
            "running",
        )
    finally:
        conn.close()


def test_recovery_rechecks_hardlinks_after_acquiring_mutex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "mutex-race.db"
    alias = tmp_path / "mutex-race-alias.db"
    _legacy_db(path)

    class LinkingMutex:
        def __init__(self, _path: Path) -> None:
            pass

        def __enter__(self):
            os.link(path, alias)
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(recovery, "ApiDatabaseMutex", LinkingMutex)

    with pytest.raises(OperatorJobRecoveryError, match="hard links"):
        recover_legacy_jobs(
            path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
        )

    assert not Path(f"{alias}-wal").exists()
    assert not Path(f"{alias}-shm").exists()


def test_recovery_rechecks_hardlinks_after_inventory(
    tmp_path: Path,
) -> None:
    path = tmp_path / "inventory-race.db"
    alias = tmp_path / "inventory-race-alias.db"
    _legacy_db(path)

    def linking_inventory() -> tuple[ProcessInfo, ...]:
        if not alias.exists():
            os.link(path, alias)
        return ()

    with pytest.raises(OperatorJobRecoveryError, match="hard links"):
        recover_legacy_jobs(
            path,
            inventory=linking_inventory,
            boot_time=lambda: "2021-01-01T00:00:00Z",
        )

    assert not Path(f"{alias}-wal").exists()
    assert not Path(f"{alias}-shm").exists()


def test_recovery_rolls_back_if_hardlink_appears_before_ddl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "ddl-race.db"
    alias = tmp_path / "ddl-race-alias.db"
    _legacy_db(path)
    original = recovery._prepared_migration_statements

    def link_after_preparation(conn: sqlite3.Connection, version: int):
        statements = original(conn, version)
        os.link(path, alias)
        return statements

    monkeypatch.setattr(recovery, "_prepared_migration_statements", link_after_preparation)

    with pytest.raises(OperatorJobRecoveryError, match="hard links"):
        recover_legacy_jobs(
            path, inventory=lambda: (), boot_time=lambda: "2021-01-01T00:00:00Z"
        )

    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 31
        assert conn.execute("SELECT state FROM operator_jobs WHERE id='a'").fetchone() == (
            "running",
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(operator_jobs)")}
        assert {"owner_kind", "owner_name"}.isdisjoint(columns)
    finally:
        conn.close()


def test_hidden_owner_mode_requires_existing_file_and_calls_owner_once(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "existing.db"
    path.write_bytes(b"db")
    calls: list[tuple[Path, str]] = []
    monkeypatch.setattr(
        api_main,
        "run_owned_job",
        lambda db_path, job_id, handoff_token: calls.append((db_path, job_id, handoff_token)),
    )

    api_main.main([
        "--db", str(path), "--own-operator-job", "job-1", "--owner-handoff-token", "a" * 64,
    ])

    assert calls == [(path.resolve(), "job-1", "a" * 64)]
    with pytest.raises(SystemExit):
        api_main.main(["--db", str(path), "--own-operator-job", "job-1"])
    with pytest.raises(SystemExit, match="existing regular file"):
        api_main.main([
            "--db", str(tmp_path / "missing.db"), "--own-operator-job", "job-1",
            "--owner-handoff-token", "a" * 64,
        ])
