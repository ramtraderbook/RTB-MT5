import logging
from datetime import datetime

import pytest

from rtb.storage.db import connect, transaction
from rtb.storage.ingest import StrategyBinding, ingest_report
from rtb.storage.repositories import StrategyRepository
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal


def _binding():
    return StrategyBinding('ea_alpha', 1, 100001, 'EURUSD', 'H1')


def _report(total_net_profit=20):
    metrics = BacktestMetrics(total_net_profit, 30, -10, 3, 10, 1, -2, -0.02)
    deals = tuple(_TesterDeal(datetime(2026, 1, 1, 10, n), 100+n, 'EURUSD',
                             'buy' if n == 0 else 'sell', 'in' if n == 0 else 'out',
                             0.1, 1.1, 200+n, -0.5, 0, 0 if n == 0 else 20,
                             10000, '') for n in range(2))
    return BacktestReport(metrics=metrics, deals=deals)


@pytest.fixture
def conn():
    conn = connect(':memory:')
    StrategyRepository(conn).register(strategy_id='ea_alpha', version=1, magic_number=100001,
                                      symbol='EURUSD', timeframe='H1', created_at_utc='2026-01-01')
    yield conn
    conn.close()


def ingest(conn):
    return ingest_report(conn, _report(), _binding(), ingested_at_utc='2026-01-02T00:00:00Z')


def count(conn, table):
    return conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]


def test_assembly_missing_optional_evidence(conn):
    from rtb.storage.trade_metrics import assemble_trade_metric_inputs

    result = ingest(conn)
    inputs = assemble_trade_metric_inputs(conn, result.backtest_id)
    assert len(inputs['deals']) == 2
    assert inputs['chart_period'] == 'H1'
    for key in ('window_start', 'window_end', 'initial_capital', 'planned_risk',
                'sessions', 'timezone', 'broker_clock'):
        assert inputs[key] is None


def test_standalone_and_duplicate(conn):
    first = ingest(conn)
    assert count(conn, 'backtest_trade_metrics') == 1
    assert ingest(conn).backtest_id == first.backtest_id
    assert count(conn, 'backtest_trade_metrics') == 1


def test_outer_commit_and_rollback(conn):
    with transaction(conn):
        ingest(conn)
        assert count(conn, 'backtest_trade_metrics') == 0
    assert count(conn, 'backtest_trade_metrics') == 1
    with pytest.raises(ValueError), transaction(conn):
        ingest_report(conn, _report(total_net_profit=22), _binding(), ingested_at_utc='2026-01-02')
        raise ValueError('rollback')
    assert count(conn, 'backtests') == 1
    assert count(conn, 'backtest_trade_metrics') == 1


def test_external_transaction_defers_metrics(conn, caplog):
    conn.execute('BEGIN')
    with caplog.at_level(logging.INFO):
        ingest(conn)
    conn.commit()
    assert count(conn, 'backtests') == 1
    assert count(conn, 'deals') == 2
    assert count(conn, 'backtest_trade_metrics') == 0
    assert 'backfill' in caplog.text


def test_existing_run_association_schedules_metrics_after_commit(conn):
    from rtb.storage.ingest import CandidateStageBinding
    from rtb.storage.trade_metrics import read_trade_metrics

    conn.execute('PRAGMA foreign_keys=OFF')
    binding = CandidateStageBinding(1, 'in-sample', '2026-01-02',
                                    '{"InpRiskPerTrade": 50}', '2026-01-01', '2026-02-01')
    first = ingest_report(conn, _report(), _binding(), ingested_at_utc='2026-01-02',
                          candidate_stage=binding)
    binding = CandidateStageBinding(2, 'in-sample', '2026-01-02',
                                    '{"InpRiskPerTrade": 50}', '2026-01-01', '2026-02-01')
    with transaction(conn):
        duplicate = ingest_report(conn, _report(), _binding(), ingested_at_utc='2026-01-02',
                                  candidate_stage=binding)
        assert duplicate.backtest_id == first.backtest_id
        assert count(conn, 'backtest_trade_metrics') == 1
    assert count(conn, 'backtest_trade_metrics') == 2
    assert read_trade_metrics(conn, first.backtest_id)['origin'] == 'stored'


def test_replaying_identical_association_does_not_materialize_metrics(conn):
    from backend.tests.test_storage_ingest_race import _candidate_id

    from rtb.storage.ingest import CandidateStageBinding

    stage = CandidateStageBinding(_candidate_id(conn), "in-sample", "2026-01-02")
    conn.execute("BEGIN")
    first = ingest_report(
        conn, _report(), _binding(), ingested_at_utc="2026-01-02",
        candidate_stage=stage,
    )
    conn.commit()
    assert count(conn, "backtest_trade_metrics") == 0

    replay = ingest_report(
        conn, _report(), _binding(), ingested_at_utc="2026-01-02",
        candidate_stage=stage,
    )

    assert not replay.created
    assert replay.backtest_id == first.backtest_id
    assert count(conn, "candidate_backtests") == 1
    assert count(conn, "backtest_trade_metrics") == 0


def test_metrics_failure_does_not_undo_ingest(conn, monkeypatch, caplog):
    def fail(*args):
        raise RuntimeError('metrics failure')
    monkeypatch.setattr('rtb.storage.ingest.compute_and_store_trade_metrics', fail)
    with caplog.at_level(logging.ERROR):
        ingest(conn)
    assert count(conn, 'backtests') == 1
    assert count(conn, 'deals') == 2
    assert count(conn, 'backtest_trade_metrics') == 0
    assert 'metrics failure' in caplog.text
