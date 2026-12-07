import logging
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from backend.tests.test_trade_metrics_ingest import _binding, _report

from rtb.storage.db import connect, transaction
from rtb.storage.ingest import ingest_report
from rtb.storage.repositories import StrategyRepository


@pytest.fixture(autouse=True)
def backup_root(tmp_path, monkeypatch):
    from rtb.storage import operational_trade_metrics

    monkeypatch.setattr(operational_trade_metrics, '_REPO_ROOT', tmp_path, raising=False)


@pytest.fixture
def conn():
    conn = connect(':memory:')
    StrategyRepository(conn).register(strategy_id='ea_alpha', version=1, magic_number=100001,
                                      symbol='EURUSD', timeframe='H1', created_at_utc='2026-01-01')
    yield conn
    conn.close()


def _ingest_without_metrics(conn, profit):
    conn.execute('BEGIN')
    result = ingest_report(conn, _report(profit), _binding(), ingested_at_utc='2026-01-02')
    conn.commit()
    return result.backtest_id


def test_backfill_counts_and_is_idempotent(conn):
    from rtb.storage.trade_metrics import backfill_trade_metrics

    _ingest_without_metrics(conn, 20)
    conn.execute('BEGIN')
    ingest_report(conn, replace(_report(22), deals=()), _binding(),
                  ingested_at_utc='2026-01-02')
    conn.commit()
    with transaction(conn):
        ingest_report(conn, _report(21), _binding(), ingested_at_utc='2026-01-02')
    assert backfill_trade_metrics(conn) == {
        'eligible': 3, 'inserted': 2, 'already_present': 1, 'failed': 0,
        'skipped_no_deals': 0,
    }
    assert backfill_trade_metrics(conn) == {
        'eligible': 3, 'inserted': 0, 'already_present': 3, 'failed': 0,
        'skipped_no_deals': 0,
    }


def test_failure_is_counted_and_remaining_backtests_continue(conn, monkeypatch, caplog):
    from rtb.storage import trade_metrics

    bad = _ingest_without_metrics(conn, 20)
    good = _ingest_without_metrics(conn, 21)
    original = trade_metrics.compute_and_store_trade_metrics

    def compute(conn, backtest_id):
        if backtest_id == bad:
            raise ValueError('bad inputs')
        return original(conn, backtest_id)

    monkeypatch.setattr(trade_metrics, 'compute_and_store_trade_metrics', compute)
    with caplog.at_level(logging.ERROR):
        summary = trade_metrics.backfill_trade_metrics(conn)
    assert summary == {'eligible': 2, 'inserted': 1, 'already_present': 0,
                       'failed': 1, 'skipped_no_deals': 0}
    assert 'bad inputs' in caplog.text
    assert conn.execute('SELECT backtest_id FROM backtest_trade_metrics').fetchall() == [(good,)]


def _operational_db(path):
    conn = connect(path)
    try:
        StrategyRepository(conn).register(
            strategy_id='ea_alpha', version=1, magic_number=100001,
            symbol='EURUSD', timeframe='H1', created_at_utc='2026-01-01',
        )
        _ingest_without_metrics(conn, 20)
    finally:
        conn.close()


def test_backup_restores_and_verification_escapes_hash(tmp_path):
    from rtb.storage.migration_cli import main, verify_database
    from rtb.storage.operational_trade_metrics import backfill_operational_trade_metrics

    path = tmp_path / 'operational#test.db'
    _operational_db(path)
    assert verify_database(path)['integrity'] == 'ok'
    backup, summary = backfill_operational_trade_metrics(path)
    assert summary['inserted'] == 1
    assert backup.parent.parent == tmp_path / 'backend' / 'var' / 'db-backups'
    assert backup.parent.name.startswith('trade-metrics-')
    assert backup.with_name(backup.name + '.sha256').is_file()
    assert main(['restore', '--db', str(path), '--backup', str(backup)]) == 0
    with closing(sqlite3.connect(path)) as restored:
        assert restored.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0] == 0


def test_operational_cli_backs_up_before_writes_and_prints_summary(tmp_path, monkeypatch, capsys):
    from rtb.api import __main__ as api
    from rtb.storage import isolated_upgrade

    path = tmp_path / 'operational.db'
    _operational_db(path)
    real_backup = isolated_upgrade._backup
    backups = []

    def backup(source, destination, *, immutable=False):
        assert source == path
        conn = sqlite3.connect(f'{source.as_uri()}?mode=ro&immutable=1', uri=True)
        try:
            assert conn.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0] == 0
        finally:
            conn.close()
        real_backup(source, destination, immutable=immutable)
        backups.append(destination)

    monkeypatch.setattr(isolated_upgrade, '_backup', backup)
    api.main(['--db', str(path), '--backfill-trade-metrics'])
    out = capsys.readouterr().out
    assert len(backups) == 1
    assert str(backups[0]) in out
    assert 'eligible=1' in out and 'inserted=1' in out and 'failed=0' in out
    with closing(sqlite3.connect(backups[0])) as backup_conn:
        assert backup_conn.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0] == 0
    with closing(sqlite3.connect(path)) as live:
        assert live.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0] == 1


def test_operational_cli_reports_per_backtest_failure_and_exits_nonzero(
    tmp_path, monkeypatch, capsys
):
    from rtb.api import __main__ as api
    from rtb.storage import trade_metrics

    path = tmp_path / 'operational.db'
    _operational_db(path)

    def fail(*args):
        raise ValueError('injected metrics error')

    monkeypatch.setattr(trade_metrics, 'compute_and_store_trade_metrics', fail)
    with pytest.raises(SystemExit) as exc:
        api.main(['--db', str(path), '--backfill-trade-metrics'])
    assert exc.value.code == 1
    assert 'failed=1' in capsys.readouterr().out
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0] == 0
    backups = list((tmp_path / 'backend/var/db-backups').glob('trade-metrics-*/operational.db'))
    assert len(backups) == 1


def test_operational_cli_second_run_is_idempotent(tmp_path, capsys):
    from rtb.api import __main__ as api

    path = tmp_path / 'operational.db'
    _operational_db(path)
    api.main(['--db', str(path), '--backfill-trade-metrics'])
    api.main(['--db', str(path), '--backfill-trade-metrics'])
    output = capsys.readouterr().out
    assert 'already_present=1' in output
    assert 'inserted=0' in output
    backups = list((tmp_path / 'backend/var/db-backups').glob('trade-metrics-*/operational.db'))
    assert len(backups) == 2
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0] == 1


def test_operational_refuses_database_changed_during_backup(tmp_path, monkeypatch):
    from rtb.api import __main__ as api
    from rtb.storage import isolated_upgrade

    path = tmp_path / 'operational.db'
    _operational_db(path)
    backup = isolated_upgrade._backup

    def mutate(source, destination, *, immutable=False):
        backup(source, destination, immutable=immutable)
        with closing(sqlite3.connect(source)) as conn, conn:
            conn.execute(
                "INSERT INTO strategies(strategy_id,version,magic_number,symbol,timeframe,"
                "created_at_utc) VALUES ('another',1,22,'EURUSD','H1','2026')"
            )

    monkeypatch.setattr(isolated_upgrade, '_backup', mutate)
    with pytest.raises(SystemExit, match='changed during backup'):
        api.main(['--db', str(path), '--backfill-trade-metrics'])
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute('SELECT COUNT(*) FROM backtest_trade_metrics').fetchone()[0] == 0
    backups = list((tmp_path / 'backend/var/db-backups').glob('trade-metrics-*/operational.db'))
    assert len(backups) == 1


@pytest.mark.parametrize('kind', ['missing', 'old', 'sidecar', 'active', 'foreign', 'backup'])
def test_operational_cli_refusals_do_not_write(tmp_path, monkeypatch, capsys, kind):
    from rtb.api import __main__ as api
    from rtb.storage import isolated_upgrade
    from rtb.storage.schema import latest_version

    path = tmp_path / 'operational.db'
    if kind != 'missing':
        _operational_db(path)
        if kind == 'old':
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute(f'PRAGMA user_version={latest_version() - 1}')
        elif kind == 'foreign':
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute('CREATE TABLE foreign_table (id INTEGER)')
        elif kind == 'sidecar':
            Path(str(path) + '-wal').write_bytes(b'')
        elif kind == 'active':
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute(
                    "INSERT INTO operator_jobs(id,kind,state,candidate_public_id,arguments_json,"
                    "created_at_utc,deadline_at_utc,owner_kind,owner_name) "
                    "VALUES ('job-1','drive','queued','cand-1','[]',"
                    "'2026-01-01','2026-01-02','windows-job','owner')"
                )
    before = path.read_bytes() if path.exists() else None
    if kind == 'backup':
        def fail(*args, **kwargs):
            raise OSError('injected backup failure')
        monkeypatch.setattr(isolated_upgrade, '_backup', fail)
    with pytest.raises(SystemExit) as exc:
        api.main(['--db', str(path), '--backfill-trade-metrics'])
    expected = {'missing': 'regular', 'old': 'schema version', 'sidecar': 'sidecars',
                'active': 'active operator job', 'foreign': 'live schema canonical hash',
                'backup': 'injected backup failure'}
    assert expected[kind] in str(exc.value)
    assert capsys.readouterr().out == ''
    assert (path.read_bytes() if path.exists() else None) == before
    assert not list(tmp_path.glob('*.trade-metrics-backup-*'))


def test_operational_cli_refuses_hot_rollback_journal(tmp_path):
    import subprocess
    import sys

    from rtb.api import __main__ as api
    from rtb.storage.schema import register_sqlite_functions

    path = tmp_path / "operational.db"
    _operational_db(path)
    with closing(sqlite3.connect(path)) as conn, conn:
        register_sqlite_functions(conn)
        assert conn.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        conn.executemany(
            "INSERT INTO operator_jobs(id,kind,state,candidate_public_id,arguments_json,"
            "created_at_utc,deadline_at_utc,owner_kind,owner_name,finished_at_utc,stdout) "
            "VALUES (?,'drive','succeeded','candidate','[]','2026-11-02T18:00:00Z',"
            "'2026-11-03T00:00:00Z','windows-job','probe','2026-11-02T18:01:00Z',?)",
            [(f"verify-hot-{i}", "a" * 3000) for i in range(40)],
        )
    crash = """
import os, sqlite3, sys
from rtb.storage.schema import register_sqlite_functions
conn = sqlite3.connect(sys.argv[1])
register_sqlite_functions(conn)
conn.execute("PRAGMA cache_size=1")
conn.execute("PRAGMA synchronous=FULL")
conn.execute("BEGIN IMMEDIATE")
conn.execute("UPDATE operator_jobs SET stdout=replace(stdout,'a','b')")
os._exit(23)
"""
    assert subprocess.run([sys.executable, "-c", crash, str(path)], check=False).returncode == 23
    journal = path.with_name(path.name + "-journal")
    before = path.read_bytes(), journal.read_bytes()
    assert before[1].startswith(bytes.fromhex("d9d505f920a163d7"))

    with pytest.raises(SystemExit, match=r"not offline.*-journal") as exc:
        api.main(["--db", str(path), "--backfill-trade-metrics"])
    assert isinstance(exc.value.code, str)  # string-valued SystemExit is process exit 1
    assert (path.read_bytes(), journal.read_bytes()) == before
    assert not list(tmp_path.glob("*.trade-metrics-backup-*"))
