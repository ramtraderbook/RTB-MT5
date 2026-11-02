"""Independent S2-S6/S9 safety regressions. Uses only pytest tmp_path."""
import os
import sqlite3
from pathlib import Path

from rtb.storage import isolated_upgrade as upgrade
from rtb.storage.schema import latest_version
from tests.test_isolated_db_upgrade import _old_database, _repo, _run, _version


def test_s2_operational_hardlink_is_excluded(tmp_path):
    root = _repo(tmp_path)
    operational = root / "research.db"
    _old_database(operational)
    alias = root / "backend/var/missions/alias/research.db"
    alias.parent.mkdir(parents=True)
    os.link(operational, alias)
    before = operational.read_bytes()
    report = _run(root)
    print("HARDLINK", report.summary_lines(), "operational version", _version(operational))
    assert operational.read_bytes() == before
    assert not report.entries


def test_s4_s9_concurrent_commit_survives(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    path = root / "backend/var/missions/writer/research.db"
    _old_database(path)
    backup = upgrade._backup

    def commit_after_backup(source, target):
        backup(source, target)
        other = sqlite3.connect(source)
        other.execute(
            "INSERT INTO strategies(strategy_id,version,magic_number,symbol,timeframe,"
            "created_at_utc) "
            "VALUES ('concurrent-evidence',1,8,'XAUUSD','H1','2026-01-01T00:00:00Z')"
        )
        other.commit()
        other.close()

    monkeypatch.setattr(upgrade, "_backup", commit_after_backup)
    report = _run(root)
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT strategy_id FROM strategies ORDER BY strategy_id").fetchall()
    print("CONCURRENT", report.summary_lines(), "retained rows", rows)
    assert ("concurrent-evidence",) in rows


def test_s5_job_admitted_after_inspection_is_not_migrated(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    path = root / "backend/var/missions/new-job/research.db"
    _old_database(path)
    backup = upgrade._backup

    def admit_then_backup(source, target):
        with sqlite3.connect(source) as conn:
            conn.execute(
                "INSERT INTO operator_jobs(id,kind,state,candidate_public_id,arguments_json,"
                "created_at_utc,deadline_at_utc,owner_kind,owner_name) "
                "VALUES ('job-1','drive','queued','cand-1','[]',"
                "'2026-11-02T18:00:00Z','2026-11-03T00:00:00Z','windows-job','owner')"
            )
        backup(source, target)

    monkeypatch.setattr(upgrade, "_backup", admit_then_backup)
    report = _run(root)
    print("NEW_JOB", report.summary_lines())
    assert _version(path) == latest_version() - 1
    assert report.entries[0].outcome == "in_use"


def test_s5_s6_damaged_sqlite_is_reported_without_aborting(tmp_path):
    root = _repo(tmp_path)
    bad = root / "backend/var/missions/a-damaged/research.db"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)
    good = root / "backend/var/missions/z-good/research.db"
    _old_database(good)
    before = bad.read_bytes()
    report = _run(root)
    assert report.entries[0].outcome == "unavailable"
    assert report.entries[1].outcome == "upgraded"
    assert report.exit_code == 0
    assert bad.read_bytes() == before


def test_s4_actual_completed_migration_then_exception_restores(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    path = root / "backend/var/missions/failure/research.db"
    _old_database(path)
    real_connect = upgrade.db_connect

    def migrate_then_fail(path):
        conn = real_connect(path)
        conn.close()
        raise RuntimeError("after committed migration")

    monkeypatch.setattr(upgrade, "db_connect", migrate_then_fail)
    before = path.read_bytes()
    report = _run(root)
    print("AFTER_MIGRATION_FAILURE", report.summary_lines())
    assert report.exit_code == 1
    # Parent adaptation: the original is never migrated in place, so a failure
    # leaves it byte-identical (stronger than "restored from the backup").
    assert report.entries[0].outcome == "failed"
    assert path.read_bytes() == before
    assert not Path(str(path) + "-wal").exists()
    assert not Path(str(path) + "-shm").exists()


def test_s3_concurrent_backup_collision_never_overwrites(tmp_path):
    # Parent adaptation: the backup is written through one exclusive create and
    # never reopened for writing, so the collision is a file that appears first.
    path = tmp_path / "source.db"
    _old_database(path)
    backup = tmp_path / "backup.db"
    with sqlite3.connect(backup) as conn:
        conn.execute("CREATE TABLE prior_backup(value)")
        conn.execute("INSERT INTO prior_backup VALUES (7)")
    evidence = backup.read_bytes()
    try:
        upgrade._backup(path, backup)
    except (OSError, sqlite3.Error, upgrade._Refused):
        pass
    assert backup.read_bytes() == evidence


def test_s3_backup_directory_alias_never_escapes(tmp_path):
    root = _repo(tmp_path)
    path = root / "backend/var/missions/a/research.db"
    _old_database(path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "backend/var/db-backups").symlink_to(outside, target_is_directory=True)
    before = path.read_bytes()
    report = _run(root)
    print("BACKUP_ALIAS", report.summary_lines())
    assert path.read_bytes() == before
    assert not list(outside.rglob("*.db"))


def test_s4_s6_locked_wal_never_falsely_claims_restoration(tmp_path):
    root = _repo(tmp_path)
    path = root / "backend/var/missions/a/research.db"
    _old_database(path)
    writer = upgrade._open(path, readonly=False)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("BEGIN IMMEDIATE")
    try:
        report = _run(root)
    finally:
        writer.rollback()
        writer.close()
    print("LOCKED_WAL", report.summary_lines())
    entry = report.entries[0]
    assert not ("RESTORE FAILED" in (entry.detail or "") and entry.outcome == "restored")


def test_aside_fingerprint_error_recovers_or_reports_attention(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    path = root / "backend/var/missions/a/research.db"
    _old_database(path)
    before = path.read_bytes()

    def unreadable(_aside):
        raise PermissionError("transient fingerprint read failure")

    monkeypatch.setattr(upgrade, "_fingerprint_of_aside", unreadable)
    report = _run(root)
    assert report.exit_code == 1
    entry = report.entries[0]
    if entry.outcome == "failed":
        assert path.read_bytes() == before
    else:
        assert entry.outcome == "attention"
        aside = Path(str(root / entry.backup) + ".original")
        assert aside.read_bytes() == before
        assert str(aside) in entry.detail
