"""Automatic upgrade of isolated mission/pilot databases (odd/tasks/isolated-db-upgrade.md).

Every test builds a throwaway repository root with its own final-results registry
and discovery roots, so nothing here reads or writes a real research database.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from backend.tests.test_trade_metrics_ingest import _binding, _report

from rtb.final_results_sources import load_final_results_sources
from rtb.storage import isolated_upgrade
from rtb.storage.ingest import ingest_report
from rtb.storage.isolated_upgrade import upgrade_isolated_databases
from rtb.storage.repositories import StrategyRepository
from rtb.storage.schema import apply_migrations, latest_version

_NOW = "2026-11-02T18:00:00Z"
_STRATEGY = ("strategy-x", 1, 7, "XAUUSD", "H1", "2026-01-01T00:00:00Z")


def _old_database(path: Path, *, version: int | None = None, job_state: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        apply_migrations(conn, target_version=version or latest_version() - 1)
        conn.execute(
            "INSERT INTO strategies(strategy_id,version,magic_number,symbol,timeframe,"
            "created_at_utc) VALUES (?,?,?,?,?,?)",
            _STRATEGY,
        )
        if job_state is not None:
            conn.execute(
                "INSERT INTO operator_jobs(id,kind,state,candidate_public_id,arguments_json,"
                "created_at_utc,deadline_at_utc,owner_kind,owner_name,finished_at_utc) "
                "VALUES ('job-1','drive',?,'cand-1','[]',?,?,'windows-job','owner',?)",
                (job_state, _NOW, "2026-11-03T00:00:00Z",
                 None if job_state == "queued" else _NOW),
            )
        conn.commit()
    finally:
        conn.close()


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "backend/var/missions").mkdir(parents=True)
    (root / "backend/var/pilots").mkdir(parents=True)
    (root / "config/final-results-sources.json").write_text(
        json.dumps({
            "schema_version": 2,
            "sources": [{"id": "operational", "label": "Operational database", "database": "api"}],
            "discovery_roots": [
                {"root": "backend/var/pilots", "database": "pilot.db"},
                {"root": "backend/var/missions", "database": "research.db"},
            ],
        }),
        encoding="utf-8",
    )
    return root


def _sources(root: Path):
    return load_final_results_sources(
        root / "config/final-results-sources.json",
        api_db_path=root / "research.db",
        repo_root=root,
    )


def _run(root: Path):
    return upgrade_isolated_databases(
        _sources(root), repo_root=root, api_db_path=root / "research.db", now_utc=_NOW
    )


def _version(path: Path) -> int:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()


def _strategies(path: Path) -> list[tuple]:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT strategy_id,version,magic_number,symbol,timeframe,created_at_utc "
            "FROM strategies"
        ).fetchall()
    finally:
        conn.close()


def _database_with_deals(path: Path, *, version: int) -> int:
    _old_database(path, version=version)
    conn = sqlite3.connect(path)
    try:
        from rtb.storage.schema import register_sqlite_functions

        register_sqlite_functions(conn)
        StrategyRepository(conn).register(
            strategy_id='ea_alpha', version=1, magic_number=100001,
            symbol='EURUSD', timeframe='H1', created_at_utc='2026-01-01',
        )
        conn.commit()
        conn.execute('BEGIN')
        result = ingest_report(conn, _report(), _binding(), ingested_at_utc=_NOW)
        conn.commit()
        return result.backtest_id
    finally:
        conn.close()


def _metrics_count(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0]
    finally:
        conn.close()


@pytest.mark.parametrize('version_delta', [0, -1], ids=['current', 'old'])
def test_backfill_runs_on_verified_work_copy(tmp_path, monkeypatch, version_delta):
    root = _repo(tmp_path)
    db = root / 'backend/var/missions/20260101-metrics-001/research.db'
    _database_with_deals(db, version=latest_version() + version_delta)
    from rtb.storage import trade_metrics

    original = trade_metrics.backfill_trade_metrics
    seen = []

    def observe(conn):
        work = Path(conn.execute('PRAGMA database_list').fetchone()[2])
        seen.append(work)
        assert work.name == 'research.db.upgraded'
        assert _version(db) == latest_version() + version_delta
        return original(conn)

    monkeypatch.setattr(isolated_upgrade, 'backfill_trade_metrics', observe, raising=False)
    report = _run(root)
    entry = _entry(report, '20260101-metrics-001')
    assert entry.outcome == 'upgraded', entry.detail
    assert report.exit_code == 0
    assert len(seen) == 1
    assert _metrics_count(db) == 1
    assert entry.backup
    if version_delta == 0:
        assert _metrics_count(root / entry.backup) == 0
    assert 'inserted=1' in entry.detail
    assert any('inserted=1' in line for line in report.summary_lines())
    next_entry = _entry(_run(root), '20260101-metrics-001')
    assert next_entry.outcome == 'current'
    assert next_entry.backup is None


def test_backfill_failure_does_not_abort_upgrade(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    db = root / 'backend/var/missions/20260101-metrics-failure-001/research.db'
    _database_with_deals(db, version=latest_version() - 1)
    from rtb.storage import trade_metrics

    def fail(*args):
        raise ValueError('injected metrics error')

    monkeypatch.setattr(trade_metrics, 'compute_and_store_trade_metrics', fail)
    report = _run(root)
    entry = _entry(report, '20260101-metrics-failure-001')
    assert entry.outcome == 'upgraded', entry.detail
    assert report.exit_code == 0
    assert _version(db) == latest_version()
    assert _metrics_count(db) == 0
    assert 'failed=1' in entry.detail
    assert any('failed=1' in line for line in report.summary_lines())
    assert entry.backup


def test_current_backfill_preserves_existing_metric_rows(tmp_path):
    root = _repo(tmp_path)
    db = root / 'backend/var/missions/20260101-metrics-existing-001/research.db'
    first = _database_with_deals(db, version=latest_version())
    from rtb.storage.db import connect
    from rtb.storage.trade_metrics import compute_and_store_trade_metrics

    conn = connect(db)
    try:
        compute_and_store_trade_metrics(conn, first)
        before = conn.execute('SELECT * FROM backtest_trade_metrics').fetchall()
        conn.execute('BEGIN')
        second = ingest_report(conn, _report(21), _binding(), ingested_at_utc=_NOW).backtest_id
        conn.commit()
    finally:
        conn.close()
    entry = _entry(_run(root), '20260101-metrics-existing-001')
    assert entry.outcome == 'upgraded', entry.detail
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute('SELECT * FROM backtest_trade_metrics ORDER BY backtest_id').fetchall()
    finally:
        conn.close()
    assert len(rows) == 2
    assert rows[0] == before[0]
    assert rows[1][0] == second
    assert 'already_present=1' in entry.detail


def test_backfill_unexpected_exception_is_reported_without_failing_upgrade(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    db = root / 'backend/var/missions/20260101-backfill-error-001/research.db'
    _database_with_deals(db, version=latest_version() - 1)

    def fail(conn):
        raise ValueError('injected backfill error')

    monkeypatch.setattr(isolated_upgrade, 'backfill_trade_metrics', fail)
    report = _run(root)
    entry = _entry(report, '20260101-backfill-error-001')
    assert entry.outcome == 'upgraded', entry.detail
    assert report.exit_code == 0
    assert _version(db) == latest_version()
    assert _metrics_count(db) == 0
    assert 'backfill failed: ValueError: injected backfill error' in entry.detail
    assert any('injected backfill error' in line for line in report.summary_lines())


def test_backfill_must_not_change_existing_rows(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    db = root / 'backend/var/missions/20260101-metrics-drift-001/research.db'
    _database_with_deals(db, version=latest_version())
    before = db.read_bytes()

    def drift(conn):
        conn.execute(
            "INSERT INTO strategies(strategy_id,version,magic_number,symbol,timeframe,"
            "created_at_utc) VALUES ('extra',1,99,'GBPUSD','H1',?)", (_NOW,),
        )
        conn.commit()
        return {'inserted': 0}

    monkeypatch.setattr(isolated_upgrade, 'backfill_trade_metrics', drift)
    report = _run(root)
    entry = _entry(report, '20260101-metrics-drift-001')
    assert entry.outcome == 'failed'
    assert 'strategies' in entry.detail
    assert report.exit_code == 1
    assert db.read_bytes() == before
    assert entry.backup


def test_current_source_inspection_does_not_run_full_analytics(tmp_path, monkeypatch):
    from contextlib import closing

    from rtb.analytics import trade_metrics as analytics
    from rtb.storage.db import connect
    from rtb.storage.trade_metrics import compute_and_store_trade_metrics

    root = _repo(tmp_path)
    path = root / "backend/var/missions/20260101-current-metrics/research.db"
    run_id = _database_with_deals(path, version=latest_version())
    with closing(connect(path)) as conn:
        compute_and_store_trade_metrics(conn, run_id)
    before = path.read_bytes()

    def unexpected(**kwargs):
        pytest.fail("startup ran full analytics on a current source")

    monkeypatch.setattr(analytics, "compute_trade_metrics", unexpected)
    entry = _entry(_run(root), "20260101-current-metrics")
    assert entry.outcome == "current"
    assert entry.backup is None
    assert path.read_bytes() == before


@pytest.mark.parametrize("failure", ["malformed_sessions", "insert_error"])
def test_current_source_keeps_live_file_when_metrics_cannot_be_refreshed(
    tmp_path, monkeypatch, failure,
):
    from contextlib import closing

    from backend.tests.test_storage_ingest_race import _candidate_id

    from rtb.storage import trade_metrics
    from rtb.storage.db import connect
    from rtb.storage.ingest import CandidateStageBinding

    root = _repo(tmp_path)
    path = root / "backend/var/missions/20260101-metrics-refresh/research.db"
    _old_database(path, version=latest_version())
    with closing(connect(path)) as conn:
        binding = _binding()
        StrategyRepository(conn).register(
            strategy_id=binding.strategy_id, version=binding.version,
            magic_number=binding.magic_number, symbol=binding.symbol,
            timeframe=binding.timeframe, created_at_utc=_NOW,
        )
        candidate = _candidate_id(conn)
        result = ingest_report(
            conn, _report(), binding, ingested_at_utc=_NOW,
            candidate_stage=CandidateStageBinding(candidate, "in-sample", _NOW),
        )
        if failure == "malformed_sessions":
            profile = json.dumps({
                "sessions": {"value": [None], "verification": "verified"},
            })
            conn.execute(
                "INSERT INTO tester_execution_profiles VALUES (1,2,4,?,?,?)",
                (profile, "a" * 64, _NOW),
            )
            conn.execute("INSERT INTO campaign_execution_profiles VALUES (1,1,1,?)", (_NOW,))
        else:
            conn.execute(
                "INSERT INTO candidate_backtests "
                "(candidate_id,stage,backtest_id,recorded_at_utc) VALUES (?,'other',?,?)",
                (candidate, result.backtest_id, _NOW),
            )

            def fail(*args):
                raise sqlite3.OperationalError("injected metrics insert failure")

            monkeypatch.setattr(trade_metrics, "compute_and_store_trade_metrics", fail)

    before = path.read_bytes()
    for _ in range(2):
        entry = _entry(_run(root), "20260101-metrics-refresh")
        assert entry.outcome not in {"unavailable", "upgraded"}
        assert path.read_bytes() == before
        assert _metrics_count(path) == 1


def test_bad_fingerprint_is_isolated_and_other_runs_backfilled(tmp_path, monkeypatch):
    from contextlib import closing

    from rtb.storage import trade_metrics
    from rtb.storage.db import connect

    root = _repo(tmp_path)
    path = root / 'backend/var/missions/20260101-isolated-errors/research.db'
    first = _database_with_deals(path, version=latest_version())
    with closing(connect(path)) as conn:
        conn.execute('BEGIN')
        second = ingest_report(conn, _report(21), _binding(), ingested_at_utc=_NOW).backtest_id
        conn.commit()
    fingerprint = trade_metrics.trade_metric_fingerprint

    def fail_one(conn, backtest_id):
        if backtest_id == first:
            raise ValueError('bad run input')
        return fingerprint(conn, backtest_id)

    monkeypatch.setattr(trade_metrics, 'trade_metric_fingerprint', fail_one)
    entry = _entry(_run(root), '20260101-isolated-errors')
    assert entry.outcome == 'upgraded'
    assert f'backtest {first}: ValueError: bad run input' in entry.detail
    with sqlite3.connect(path) as conn:
        assert conn.execute('SELECT backtest_id FROM backtest_trade_metrics').fetchall() == [
            (second,)
        ]


def _entry(report, name: str):
    (match,) = [entry for entry in report.entries if name in entry.path]
    return match


def test_an_old_isolated_database_is_backed_up_upgraded_and_verified(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-old-001/research.db"
    _old_database(db)

    report = _run(root)

    entry = _entry(report, "20260101-old-001")
    assert entry.outcome == "upgraded"
    assert (entry.from_version, entry.to_version) == (latest_version() - 1, latest_version())
    assert _version(db) == latest_version()
    assert _strategies(db) == [_STRATEGY]
    backup = root / entry.backup
    assert backup.is_file()
    assert backup.is_relative_to(root / "backend/var/db-backups")
    assert "isolated-upgrade-20261102T180000Z" in backup.as_posix()
    assert backup.as_posix().endswith("backend/var/missions/20260101-old-001/research.db")
    assert _version(backup) == latest_version() - 1
    assert _strategies(backup) == [_STRATEGY]
    assert report.ok
    assert report.exit_code == 0


def test_a_current_database_is_untouched_and_gets_no_backup(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/pilots/20260101-current-001/pilot.db"
    _old_database(db, version=latest_version())
    before = db.read_bytes()

    report = _run(root)

    entry = _entry(report, "20260101-current-001")
    assert entry.outcome == "current"
    assert entry.backup is None
    assert db.read_bytes() == before
    assert not (root / "backend/var/db-backups").exists()


@pytest.mark.parametrize("state", ["queued", "running"])
def test_a_database_with_an_active_operator_job_is_never_migrated(
    tmp_path: Path, state: str
) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-busy-001/research.db"
    if state == "running":
        _old_database(db)
        conn = sqlite3.connect(db)
        conn.execute(
            "INSERT INTO operator_jobs(id,kind,state,candidate_public_id,arguments_json,"
            "created_at_utc,started_at_utc,heartbeat_at_utc,pid,process_started_at_utc,"
            "executable_path,command_fingerprint,owner_kind,owner_name,deadline_at_utc) "
            "VALUES ('job-1','drive','running','cand-1','[]',?,?,?,1,?, 'python.exe','f',"
            "'windows-job','owner',?)",
            (_NOW, _NOW, _NOW, _NOW, "2026-11-03T00:00:00Z"),
        )
        conn.commit()
        conn.close()
    else:
        _old_database(db, job_state=state)
    before = db.read_bytes()

    report = _run(root)

    entry = _entry(report, "20260101-busy-001")
    assert entry.outcome == "in_use"
    assert db.read_bytes() == before
    assert report.exit_code == 0


def test_a_newer_schema_is_reported_and_untouched(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-newer-001/research.db"
    _old_database(db, version=latest_version())
    conn = sqlite3.connect(db)
    conn.execute(f"PRAGMA user_version={latest_version() + 1}")
    conn.commit()
    conn.close()
    before = db.read_bytes()

    entry = _entry(_run(root), "20260101-newer-001")

    assert entry.outcome == "newer"
    assert db.read_bytes() == before


def test_foreign_or_non_sqlite_files_are_reported_and_untouched(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    junk = root / "backend/var/missions/20260101-junk-001/research.db"
    junk.parent.mkdir(parents=True)
    junk.write_bytes(b"not a database")
    foreign = root / "backend/var/missions/20260101-foreign-001/research.db"
    foreign.parent.mkdir(parents=True)
    conn = sqlite3.connect(foreign)
    conn.execute("CREATE TABLE notes(text TEXT)")
    conn.commit()
    conn.close()
    junk_before, foreign_before = junk.read_bytes(), foreign.read_bytes()

    report = _run(root)

    assert _entry(report, "20260101-junk-001").outcome == "unavailable"
    assert _entry(report, "20260101-foreign-001").outcome == "unavailable"
    assert junk.read_bytes() == junk_before
    assert foreign.read_bytes() == foreign_before
    assert report.exit_code == 0


def test_the_operational_database_is_never_part_of_the_upgrade(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _old_database(root / "research.db")
    before = (root / "research.db").read_bytes()

    report = _run(root)

    assert all("research.db" != Path(entry.path).name or "missions" in entry.path
               for entry in report.entries)
    assert (root / "research.db").read_bytes() == before


def test_a_failed_migration_leaves_the_original_database_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-fail-001/research.db"
    _old_database(db)
    original_version = _version(db)
    before = db.read_bytes()

    def boom(path):
        raise sqlite3.OperationalError("simulated migration failure")

    monkeypatch.setattr(isolated_upgrade, "db_connect", boom)
    report = _run(root)

    entry = _entry(report, "20260101-fail-001")
    assert entry.outcome == "failed"
    assert "simulated migration failure" in entry.detail
    assert _version(db) == original_version
    assert _strategies(db) == [_STRATEGY]
    assert db.read_bytes() == before
    assert not report.ok
    assert report.exit_code == 1


def test_a_migration_that_changes_existing_rows_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-drift-001/research.db"
    _old_database(db, job_state="succeeded")
    real_connect = isolated_upgrade.db_connect

    def drifting(path):
        conn = real_connect(path)
        conn.execute("DELETE FROM operator_jobs")
        conn.commit()
        return conn

    monkeypatch.setattr(isolated_upgrade, "db_connect", drifting)
    entry = _entry(_run(root), "20260101-drift-001")

    assert entry.outcome == "failed"
    assert "operator_jobs" in entry.detail
    assert _version(db) == latest_version() - 1
    assert _strategies(db) == [_STRATEGY]


def test_the_summary_names_every_non_current_database(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _old_database(root / "backend/var/missions/20260101-old-001/research.db")
    _old_database(root / "backend/var/missions/20260101-current-001/research.db",
                  version=latest_version())

    lines = _run(root).summary_lines()

    assert lines[0] == (
        "isolated databases: 2 checked, 1 upgraded, 1 current, 0 in use, 0 newer, "
        "0 unavailable, 0 failed (unchanged), 0 need attention"
    )
    assert any("20260101-old-001" in line and "upgraded" in line for line in lines[1:])
    assert not any("20260101-current-001" in line for line in lines[1:])


def test_the_cli_upgrades_and_prints_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from rtb.api import __main__ as api_main

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-old-001/research.db"
    _old_database(db)
    monkeypatch.setattr(api_main, "_repository_root", lambda: root)

    with pytest.raises(SystemExit) as exited:
        api_main.main(["--db", str(root / "research.db"), "--upgrade-isolated-databases"])

    assert exited.value.code == 0
    out = capsys.readouterr().out
    assert "isolated databases: 1 checked, 1 upgraded" in out
    assert _version(db) == latest_version()
    assert not (root / "research.db").exists()


def _schema_67_with_watchdog_policy(path: Path) -> None:
    _old_database(path, version=67, job_state="succeeded")
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO operator_job_watchdog_policies(job_id,mt5_stall_seconds,"
        "tick_stall_seconds,sample_seconds,source,configured_at_utc) "
        "VALUES ('job-1',120.0,60.0,5.0,'environment',?)",
        (_NOW,),
    )
    conn.commit()
    conn.close()


def test_migration_068_watchdog_relabel_is_the_one_sanctioned_rewrite(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/pilots/20260915-watchdog-001/pilot.db"
    _schema_67_with_watchdog_policy(db)

    entry = _entry(_run(root), "20260915-watchdog-001")

    assert entry.outcome == "upgraded", entry.detail
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT job_id,mt5_stall_seconds,tick_stall_seconds,sample_seconds,source,"
            "configured_at_utc FROM operator_job_watchdog_policies"
        ).fetchone()
    finally:
        conn.close()
    assert row == ("job-1", 120.0, 60.0, 5.0, "legacy_environment", _NOW)


@pytest.mark.parametrize(
    ("from_version", "before"),
    [(68, "environment"), (67, "admission")],
    ids=["not-crossing-068", "other-prior-value"],
)
def test_no_other_watchdog_relabel_is_accepted(from_version, before) -> None:
    rows = [("job-1", before)]
    expected = isolated_upgrade._sanctioned(
        "operator_job_watchdog_policies", ["job_id", "source"], rows,
        [("job-1", "legacy_environment")], from_version,
    )
    assert expected == rows


def test_the_relabel_only_accepts_legacy_environment_as_the_new_value() -> None:
    rows = [("job-1", "environment")]
    expected = isolated_upgrade._sanctioned(
        "operator_job_watchdog_policies", ["job_id", "source"], rows,
        [("job-1", "admission")], 67,
    )
    assert expected == [("job-1", "legacy_environment")]
    assert expected != [("job-1", "admission")]


def test_no_other_table_or_column_gets_the_relabel() -> None:
    rows = [("job-1", "environment")]
    assert isolated_upgrade._sanctioned("operator_jobs", ["id", "source"], rows, rows, 67) == rows
    assert isolated_upgrade._sanctioned(
        "operator_job_watchdog_policies", ["job_id", "origin"], rows, rows, 67
    ) == rows


def test_the_sanctioned_relabel_never_hides_another_column_change() -> None:
    columns = ["job_id", "mt5_stall_seconds", "source"]
    before = [("job-1", 120.0, "environment")]
    after = [("job-1", 999.0, "legacy_environment")]
    normalized = isolated_upgrade._sanctioned(
        "operator_job_watchdog_policies", columns, before, after, 67
    )
    assert normalized == [("job-1", 120.0, "legacy_environment")]
    assert normalized != after


def test_upgrade_rekeys_registered_strategy_library_origin_and_workspace(tmp_path: Path) -> None:
    from contextlib import closing

    from rtb.strategy_library.catalogue_origins import resolve_origin, resolve_origin_workspace
    from rtb.strategy_library.origins import register_origin, register_origin_workspace

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-origin-001/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"
    workspace = root / "backend/var/missions/20260101-origin-001/workspace"
    workspace.mkdir(parents=True)

    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
        register_origin_workspace(
            conn=conn, artifact_root=artifact_root, workspace_root=workspace
        )
    old_key = old_reg.origin_key
    old_origin_file = artifact_root / "origins" / f"{old_key}.json"
    old_ws_file = artifact_root / "workspace-origins" / f"{old_key}.json"
    assert old_origin_file.is_file()
    assert old_ws_file.is_file()

    report = _run(root)
    entry = _entry(report, "20260101-origin-001")
    assert entry.outcome == "upgraded"

    assert not old_origin_file.exists()
    assert not old_ws_file.exists()
    origin_files = list((artifact_root / "origins").glob("*.json"))
    ws_files = list((artifact_root / "workspace-origins").glob("*.json"))
    assert len(origin_files) == 1
    assert len(ws_files) == 1

    new_key = origin_files[0].stem
    assert new_key != old_key
    resolved = resolve_origin(artifact_root=artifact_root, origin_key=new_key)
    assert Path(resolved.database_path).resolve() == db.resolve()
    resolved_ws = resolve_origin_workspace(artifact_root=artifact_root, origin_key=new_key)
    assert resolved_ws is not None
    assert resolved_ws.resolve() == workspace.resolve()


def test_upgrade_leaves_unregistered_database_without_origin_artifacts(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-unreg-001/research.db"
    _old_database(db)

    entry = _entry(_run(root), "20260101-unreg-001")
    assert entry.outcome == "upgraded"
    assert not (root / "backend/var/strategy-library").exists()


def test_upgrade_refuses_tampered_origin_descriptor_without_mutating_it(tmp_path: Path) -> None:
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-tampered-001/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"

    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"
    tampered_bytes = b'{"schema_version":1,"origin_key":"tampered"}'
    old_origin_file.write_bytes(tampered_bytes)

    entry = _entry(_run(root), "20260101-tampered-001")
    assert entry.outcome == "upgraded"
    assert entry.detail is not None and "existing descriptor is invalid" in entry.detail
    assert old_origin_file.read_bytes() == tampered_bytes
    assert list((artifact_root / "origins").glob("*.json")) == [old_origin_file]


def _make_dir_alias(alias: Path, target: Path) -> None:
    import os
    import subprocess

    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(alias), str(target)],
            check=True,
            capture_output=True,
        )
    else:
        os.symlink(target, alias, target_is_directory=True)


def _remove_dir_alias(alias: Path) -> None:
    import os

    if not os.path.lexists(alias):
        return
    if os.name == "nt":
        os.rmdir(alias)
    else:
        os.unlink(alias)


def test_rekey_invalid_workspace_binding_leaves_old_origin_untouched_and_writes_no_new_key(
    tmp_path: Path,
) -> None:
    """JD-01: invalid workspace binding must fail before writing origins/<new_key>.json."""
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin, register_origin_workspace

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-jd01-001/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"
    workspace = root / "backend/var/missions/20260101-jd01-001/workspace"
    workspace.mkdir(parents=True)

    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
        register_origin_workspace(
            conn=conn, artifact_root=artifact_root, workspace_root=workspace
        )
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"
    old_ws_file = artifact_root / "workspace-origins" / f"{old_reg.origin_key}.json"
    old_origin_bytes = old_origin_file.read_bytes()
    bad_ws_bytes = b'{"schema_version":1,"origin_key":"bad"}'
    old_ws_file.write_bytes(bad_ws_bytes)

    entry = _entry(_run(root), "20260101-jd01-001")
    assert entry.outcome == "upgraded"
    assert entry.detail is not None and "strategy-library origin not re-keyed" in entry.detail
    assert old_origin_file.read_bytes() == old_origin_bytes
    assert old_ws_file.read_bytes() == bad_ws_bytes
    assert list((artifact_root / "origins").glob("*.json")) == [old_origin_file]
    assert list((artifact_root / "workspace-origins").glob("*.json")) == [old_ws_file]


def test_rekey_rolls_back_new_origin_when_workspace_publish_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JD-01: if workspace publish fails after new origin creation, roll back new origin."""
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin, register_origin_workspace

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-jd01-rb/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"
    workspace = root / "backend/var/missions/20260101-jd01-rb/workspace"
    workspace.mkdir(parents=True)

    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
        register_origin_workspace(
            conn=conn, artifact_root=artifact_root, workspace_root=workspace
        )
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"
    old_ws_file = artifact_root / "workspace-origins" / f"{old_reg.origin_key}.json"
    old_origin_bytes = old_origin_file.read_bytes()
    old_ws_bytes = old_ws_file.read_bytes()

    real_publish = isolated_upgrade._origin_publish_exclusive
    calls = 0

    def fail_on_workspace(target, document, *, validator):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated workspace publish failure")
        return real_publish(target, document, validator=validator)

    monkeypatch.setattr(isolated_upgrade, "_origin_publish_exclusive", fail_on_workspace)

    entry = _entry(_run(root), "20260101-jd01-rb")
    assert entry.outcome == "upgraded"
    assert entry.detail is not None and "strategy-library origin not re-keyed" in entry.detail
    assert old_origin_file.read_bytes() == old_origin_bytes
    assert old_ws_file.read_bytes() == old_ws_bytes
    assert list((artifact_root / "origins").glob("*.json")) == [old_origin_file]
    assert list((artifact_root / "workspace-origins").glob("*.json")) == [old_ws_file]


def test_rekey_refuses_regular_file_at_workspace_origins(tmp_path: Path) -> None:
    """JD-02: a regular file at workspace-origins must be refused before any write/unlink."""
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-jd02-file/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"

    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"
    old_origin_bytes = old_origin_file.read_bytes()
    ws_file = artifact_root / "workspace-origins"
    ws_file.write_bytes(b"not a directory")

    entry = _entry(_run(root), "20260101-jd02-file")
    assert entry.outcome == "upgraded"
    assert entry.detail is not None and "not a directory" in entry.detail
    assert old_origin_file.read_bytes() == old_origin_bytes
    assert list((artifact_root / "origins").glob("*.json")) == [old_origin_file]
    assert ws_file.read_bytes() == b"not a directory"


def test_rekey_refuses_alias_at_strategy_library_and_workspace_origins(tmp_path: Path) -> None:
    """JD-02: aliased strategy-library or workspace-origins must be refused before traversal."""
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin

    # Case 1: strategy-library itself is a junction/symlink to an external empty directory
    root1 = _repo(tmp_path / "case1")
    db1 = root1 / "backend/var/missions/20260101-jd02-alias1/research.db"
    _old_database(db1)
    external_empty = tmp_path / "external_empty"
    external_empty.mkdir()
    lib_alias = root1 / "backend/var/strategy-library"
    _make_dir_alias(lib_alias, external_empty)
    try:
        entry1 = _entry(_run(root1), "20260101-jd02-alias1")
        assert entry1.outcome == "upgraded"
        assert entry1.detail is not None and "alias" in entry1.detail
    finally:
        _remove_dir_alias(lib_alias)

    # Case 2: workspace-origins is a junction/symlink to an external empty directory
    root2 = _repo(tmp_path / "case2")
    db2 = root2 / "backend/var/missions/20260101-jd02-alias2/research.db"
    _old_database(db2)
    artifact_root2 = root2 / "backend/var/strategy-library"
    with closing(sqlite3.connect(db2)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root2)
    old_origin_file = artifact_root2 / "origins" / f"{old_reg.origin_key}.json"
    old_origin_bytes = old_origin_file.read_bytes()
    ws_alias = artifact_root2 / "workspace-origins"
    _make_dir_alias(ws_alias, external_empty)
    try:
        entry2 = _entry(_run(root2), "20260101-jd02-alias2")
        assert entry2.outcome == "upgraded"
        assert entry2.detail is not None and "alias" in entry2.detail
        assert old_origin_file.read_bytes() == old_origin_bytes
        assert list((artifact_root2 / "origins").glob("*.json")) == [old_origin_file]
    finally:
        _remove_dir_alias(ws_alias)


@pytest.mark.parametrize(
    "case",
    ["bool_version", "float_version", "duplicate_key", "nan_constant"],
)
def test_rekey_rejects_malformed_origin_descriptor_parity(tmp_path: Path, case: str) -> None:
    """JD-03: bool/float schema_version, duplicate JSON keys, and NaN are rejected."""
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin

    root = _repo(tmp_path)
    db = root / f"backend/var/missions/20260101-jd03-{case}/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"
    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"
    base_doc = old_reg.to_document()
    if case == "bool_version":
        bad_bytes = json.dumps({**base_doc, "schema_version": True}).encode("utf-8")
    elif case == "float_version":
        bad_bytes = json.dumps({**base_doc, "schema_version": 1.0}).encode("utf-8")
    elif case == "duplicate_key":
        body = json.dumps(base_doc, sort_keys=True, separators=(",", ":"))
        bad_bytes = ('{"schema_version":1,' + body[1:]).encode("utf-8")
    else:
        bad_bytes = (
            json.dumps(base_doc, sort_keys=True, separators=(",", ":"))
            .replace(f'"device":{old_reg.device}', '"device":NaN')
            .encode("utf-8")
        )
    old_origin_file.write_bytes(bad_bytes)

    entry = _entry(_run(root), f"20260101-jd03-{case}")
    assert entry.outcome == "upgraded"
    assert entry.detail is not None and "strategy-library origin not re-keyed" in entry.detail
    assert old_origin_file.read_bytes() == bad_bytes
    assert list((artifact_root / "origins").glob("*.json")) == [old_origin_file]


@pytest.mark.parametrize(
    "case",
    ["relative_path", "bool_version", "duplicate_key", "negative_device", "zero_file_index"],
)
def test_rekey_rejects_malformed_workspace_binding_parity(tmp_path: Path, case: str) -> None:
    """JD-03: relative workspace_path, bool version, duplicate keys, bad identity are rejected."""
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin, register_origin_workspace

    root = _repo(tmp_path)
    db = root / f"backend/var/missions/20260101-jd03-ws-{case}/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"
    workspace = root / f"backend/var/missions/20260101-jd03-ws-{case}/workspace"
    workspace.mkdir(parents=True)
    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
        register_origin_workspace(
            conn=conn, artifact_root=artifact_root, workspace_root=workspace
        )
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"
    old_ws_file = artifact_root / "workspace-origins" / f"{old_reg.origin_key}.json"
    old_origin_bytes = old_origin_file.read_bytes()
    ws_doc = json.loads(old_ws_file.read_text(encoding="utf-8"))
    if case == "relative_path":
        ws_doc["workspace_path"] = "relative/workspace"
        bad_bytes = json.dumps(ws_doc).encode("utf-8")
    elif case == "bool_version":
        ws_doc["schema_version"] = True
        bad_bytes = json.dumps(ws_doc).encode("utf-8")
    elif case == "duplicate_key":
        body = json.dumps(ws_doc, sort_keys=True, separators=(",", ":"))
        bad_bytes = ('{"schema_version":1,' + body[1:]).encode("utf-8")
    elif case == "negative_device":
        ws_doc["workspace_identity"]["device"] = -1
        bad_bytes = json.dumps(ws_doc).encode("utf-8")
    else:
        ws_doc["workspace_identity"]["file_index"] = 0
        bad_bytes = json.dumps(ws_doc).encode("utf-8")
    old_ws_file.write_bytes(bad_bytes)

    entry = _entry(_run(root), f"20260101-jd03-ws-{case}")
    assert entry.outcome == "upgraded"
    assert entry.detail is not None and "strategy-library origin not re-keyed" in entry.detail
    assert old_origin_file.read_bytes() == old_origin_bytes
    assert old_ws_file.read_bytes() == bad_bytes
    assert list((artifact_root / "origins").glob("*.json")) == [old_origin_file]
    assert list((artifact_root / "workspace-origins").glob("*.json")) == [old_ws_file]


def test_rekey_rejects_invalid_old_identity(tmp_path: Path) -> None:
    """JD-03: old_dev < 0 or old_ino <= 0 must be refused before reading/writing."""
    import os

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-jd03-id/research.db"
    _old_database(db)
    live = os.lstat(db)
    new_identity = (live.st_dev, live.st_ino)
    origins_dir = root / "backend/var/strategy-library/origins"
    origins_dir.mkdir(parents=True)

    for bad_old in ((-1, 1), (0, 0), (True, 1), (1, False)):
        assert (
            isolated_upgrade._rekey_strategy_library_origin(
                db, old_identity=bad_old, new_identity=new_identity, root=root
            )
            is None
        )
    assert list(origins_dir.glob("*.json")) == []


@pytest.mark.parametrize("target_kind", ["oversized", "conflicting"])
def test_rekey_never_overwrites_oversized_or_conflicting_new_key_descriptor(
    tmp_path: Path, target_kind: str
) -> None:
    """JD-04: oversized or conflicting <new_key>.json is refused and never overwritten."""
    import os
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin

    root = _repo(tmp_path)
    db = root / f"backend/var/missions/20260101-jd04-{target_kind}/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"
    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
    old_identity = (old_reg.device, old_reg.file_index)
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"
    old_origin_bytes = old_origin_file.read_bytes()

    # Replace db with a fresh inode at the same path
    replacement = db.with_name("research.db.new")
    replacement.write_bytes(db.read_bytes())
    db.unlink()
    replacement.rename(db)
    new_stat = os.lstat(db)
    new_identity = (new_stat.st_dev, new_stat.st_ino)
    assert new_identity != old_identity

    new_key = isolated_upgrade._origin_key_for(old_reg.database_path, *new_identity)
    new_origin_file = artifact_root / "origins" / f"{new_key}.json"
    if target_kind == "oversized":
        existing_bytes = b"{" + b" " * 4096 + b"}"
    else:
        existing_bytes = json.dumps(
            {
                "schema_version": 1,
                "origin_key": new_key,
                "database_path": old_reg.database_path + ".other",
                "database_identity": {"device": new_identity[0], "file_index": new_identity[1]},
            }
        ).encode("utf-8")
    new_origin_file.write_bytes(existing_bytes)

    detail = isolated_upgrade._rekey_strategy_library_origin(
        db, old_identity=old_identity, new_identity=new_identity, root=root.resolve()
    )
    assert detail is not None and "strategy-library origin not re-keyed" in detail
    assert new_origin_file.read_bytes() == existing_bytes
    assert old_origin_file.read_bytes() == old_origin_bytes


def test_rekey_accepts_whitespace_equivalent_valid_v1_new_key_idempotently(
    tmp_path: Path,
) -> None:
    """JD-04: whitespace-equivalent valid v1 <new_key>.json is accepted without overwrite."""
    import os
    from contextlib import closing

    from rtb.strategy_library.origins import register_origin

    root = _repo(tmp_path)
    db = root / "backend/var/missions/20260101-jd04-idem/research.db"
    _old_database(db)
    artifact_root = root / "backend/var/strategy-library"
    with closing(sqlite3.connect(db)) as conn:
        old_reg = register_origin(conn=conn, artifact_root=artifact_root)
    old_identity = (old_reg.device, old_reg.file_index)
    old_origin_file = artifact_root / "origins" / f"{old_reg.origin_key}.json"

    replacement = db.with_name("research.db.new")
    replacement.write_bytes(db.read_bytes())
    db.unlink()
    replacement.rename(db)
    new_stat = os.lstat(db)
    new_identity = (new_stat.st_dev, new_stat.st_ino)
    assert new_identity != old_identity

    new_key = isolated_upgrade._origin_key_for(old_reg.database_path, *new_identity)
    new_origin_file = artifact_root / "origins" / f"{new_key}.json"
    pretty_bytes = (
        json.dumps(
            {
                "origin_key": new_key,
                "schema_version": 1,
                "database_identity": {"file_index": new_identity[1], "device": new_identity[0]},
                "database_path": old_reg.database_path,
            },
            indent=2,
        )
        .replace("\n", "\r\n")
        .encode("utf-8")
    )
    new_origin_file.write_bytes(pretty_bytes)
    before_stat = os.lstat(new_origin_file)

    detail = isolated_upgrade._rekey_strategy_library_origin(
        db, old_identity=old_identity, new_identity=new_identity, root=root.resolve()
    )
    assert detail is None
    assert not old_origin_file.exists()
    assert new_origin_file.read_bytes() == pretty_bytes
    after_stat = os.lstat(new_origin_file)
    assert (after_stat.st_dev, after_stat.st_ino) == (before_stat.st_dev, before_stat.st_ino)
