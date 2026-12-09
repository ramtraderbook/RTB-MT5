from __future__ import annotations

import json
import sqlite3

import pytest

from rtb.storage.db import connect

_COLUMNS = "backtest_id,formula_version,input_fingerprint,metrics_json,computed_at_utc"


@pytest.fixture
def assembled_db():
    conn = connect(':memory:')
    conn.execute('PRAGMA foreign_keys=OFF')
    conn.execute("INSERT INTO strategies VALUES (1,'s',1,1,'X','H1','now')")
    conn.execute("INSERT INTO backtests VALUES (1,'hash','s',1,1,'X','H1','now',0,0,0,0,0,0,0,0)")
    conn.execute("INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
                 "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
                 "created_at_utc) VALUES (1,'c','{}',?,'a','b','c','d','e','f','now')",
                 (json.dumps({'max_candidates': 10, 'max_generations': 10,
                              'max_optimization_passes': 10, 'max_campaign_runtime_seconds': 1000,
                              'max_parameter_count': 10, 'max_strategy_complexity_score': 10}),))
    conn.execute("INSERT INTO candidates (id,campaign_id,candidate_id,params_json,generation,"
                 "parameter_count,complexity_score,created_at_utc) "
                 "VALUES (1,1,'x','{}',1,1,1,'now')")
    yield conn
    conn.close()


def _populate(conn, *, missing=None, risk=50, opening=10000, deposit=10000,
              start_value='2024-01-01T00:00:00Z', end_value='2024-04-01T00:00:00Z',
              clock_value=None):
    profile = {}
    for key, value in {'deposit': deposit, 'sessions': ['mon-fri:09:00-17:00'],
                       'broker_clock': clock_value or {'kind': 'iana', 'timezone': 'UTC'}}.items():
        if key != missing and value is not None:
            profile[key] = {'value': value, 'verification': 'verified'}
    conn.execute('INSERT INTO tester_execution_profiles VALUES (1,2,4,?,?,?)',
                 (json.dumps(profile), 'a'*64, 'now'))
    conn.execute("INSERT INTO campaign_execution_profiles VALUES (1,1,1,'now')")
    params = {} if missing == 'planned_risk' else {'InpRiskPerTrade': risk}
    context = json.dumps({'parameters_json': json.dumps(params)})
    start = None if missing == 'window' else start_value
    end = None if missing == 'window' else end_value
    if missing == 'window':
        context = None
    conn.execute("INSERT INTO candidate_backtests "
                 "(id,candidate_id,stage,backtest_id,recorded_at_utc,inputs_json,"
                 "evaluation_from_utc,evaluation_to_utc) VALUES (1,1,'run',1,'now',?,?,?)",
                 (context, start, end))
    if opening is not None:
        conn.execute("INSERT INTO backtest_openings VALUES (1,1,?,'2024-01-01')", (opening,))
    if missing != 'deals':
        conn.execute("INSERT INTO deals VALUES (1,1,0,'2024-01-02T00:00:00',1,'X','buy',"
                     "'in',1,1,1,0,0,0,10000,'')")
        conn.execute("INSERT INTO deals VALUES (2,1,1,'2024-01-02T01:00:00',2,'X','sell',"
                     "'out',1,1,2,0,0,10,10010,'')")


@pytest.mark.parametrize('clock, expected', [
    (None, 'unavailable'),
    ({'kind': 'iana', 'timezone': 'Europe/Athens'}, 'available'),
])
def test_utc_date_window_uses_evidenced_broker_clock(assembled_db, clock, expected):
    from rtb.storage.trade_metrics import read_trade_metrics

    _populate(assembled_db, missing='broker_clock' if clock is None else None,
              start_value='2024-01-02', end_value='2024-01-02', clock_value=clock)
    before = assembled_db.total_changes
    result = read_trade_metrics(assembled_db, 1)
    assert assembled_db.total_changes == before
    assert result['exposure_pct']['status'] == expected
    assert result['monthly_returns']['status'] == expected
    if clock is None:
        assert result['exposure_pct']['reason'] == 'broker clock not evidenced'
        assert result['monthly_returns']['reason'] == 'broker clock not evidenced'
    else:
        assert result['exposure_pct']['value'] == 0
        assert sum(row['net_change'] for row in result['monthly_returns']['value']) == 0


def test_judgment_context_and_missing_deals(assembled_db):
    from rtb.storage.trade_metrics import assemble_trade_metric_inputs, read_trade_metrics

    assembled_db.execute("INSERT INTO backtests VALUES "
                         "(2,'hash2','s',1,1,'X','H1','now',0,0,0,0,0,187,0,0)")
    assembled_db.execute("INSERT INTO candidate_backtests "
                         "(id,candidate_id,stage,backtest_id,recorded_at_utc,inputs_json,"
                         "evaluation_from_utc,evaluation_to_utc) VALUES (1,1,'run',2,'now',?,?,?)",
                         (json.dumps({'InpRiskPerTrade': 100}),
                          '2024-01-01T00:00:00Z', '2024-12-31'))
    inputs = assemble_trade_metric_inputs(assembled_db, 2)
    assert inputs['planned_risk'] == 100
    result = read_trade_metrics(assembled_db, 2)
    for key in ('trade_count', 'exposure_pct', 'monthly_returns', 'sharpe_monthly_annualized'):
        assert result[key]['reason'] == 'operaciones no retenidas'


def test_judgment_date_window_and_direct_risk(assembled_db):
    from rtb.storage.trade_metrics import read_trade_metrics

    _populate(assembled_db)
    assembled_db.execute("INSERT INTO candidate_backtests "
                         "(id,candidate_id,stage,backtest_id,recorded_at_utc,inputs_json,"
                         "evaluation_from_utc,evaluation_to_utc) "
                         "VALUES (2,1,'in-sample',2,'now',?,?,?)",
                         (json.dumps({'InpRiskPerTrade': 100}),
                          '2024-01-01T00:00:00Z', '2024-12-31'))
    assembled_db.execute("INSERT INTO backtests VALUES "
                         "(2,'hash2','s',1,1,'X','H1','now',0,0,0,0,0,1,0,0)")
    for old_id in (1, 2):
        assembled_db.execute(
            "INSERT INTO deals SELECT ?,2,seq,time_utc,deal_ticket,symbol,type,direction,"
            "volume,price,order_ticket,commission,swap,profit,balance,comment "
            "FROM deals WHERE id=?", (old_id + 2, old_id))
    result = read_trade_metrics(assembled_db, 2)
    assert result['expectancy_r']['value'] == .1
    assert result['provenance']['planned_risk'] == 'candidate_backtests.inputs_json.InpRiskPerTrade'
    assert result['monthly_returns']['status'] == 'available'
    assert len(result['monthly_returns']['value']) == 12
    assert result['sharpe_monthly_annualized']['status'] == 'available'


def test_judgment_association_changes(assembled_db):
    from rtb.storage.trade_metrics import (
        backfill_trade_metrics,
        compute_and_store_trade_metrics,
        read_trade_metrics,
    )

    _populate(assembled_db)
    compute_and_store_trade_metrics(assembled_db, 1)
    assembled_db.execute("INSERT INTO candidate_backtests "
                         "(id,candidate_id,stage,backtest_id,recorded_at_utc) "
                         "VALUES (2,1,'other',1,'now')")
    changed = read_trade_metrics(assembled_db, 1)
    assert changed['origin'] == 'computed_on_read'
    for key in ('expectancy_r', 'monthly_returns', 'exposure_pct'):
        assert changed[key]['status'] == 'unavailable'
        assert changed[key]['reason']
    assert backfill_trade_metrics(assembled_db)['inserted'] == 1
    assert read_trade_metrics(assembled_db, 1) == {**changed, 'origin': 'stored'}


def test_upgrade_scheduler_detects_changed_context(assembled_db, tmp_path):
    from rtb.storage.isolated_upgrade import _has_missing_trade_metrics
    from rtb.storage.trade_metrics import backfill_trade_metrics, compute_and_store_trade_metrics

    _populate(assembled_db)
    compute_and_store_trade_metrics(assembled_db, 1)
    assembled_db.execute("INSERT INTO candidate_backtests "
                         "(id,candidate_id,stage,backtest_id,recorded_at_utc) "
                         "VALUES (2,2,'other',1,'now')")
    assembled_db.commit()
    path = tmp_path / 'isolated.db'
    target = sqlite3.connect(path)
    assembled_db.backup(target)
    target.close()
    assert _has_missing_trade_metrics(path)
    assert backfill_trade_metrics(assembled_db)['inserted'] == 1
    target = sqlite3.connect(path)
    assembled_db.backup(target)
    target.close()
    assert not _has_missing_trade_metrics(path)


def test_assembly_all_inputs_and_provenance(assembled_db):
    from rtb.storage.trade_metrics import (
        assemble_trade_metric_inputs,
        compute_and_store_trade_metrics,
    )

    _populate(assembled_db)
    inputs = assemble_trade_metric_inputs(assembled_db, 1)
    assert inputs['initial_capital'] == 10000
    assert inputs['planned_risk'] == 50
    assert len(inputs['deals']) == 2
    assert inputs['window_start'] and inputs['window_end']
    assert inputs['sessions'] and inputs['broker_clock']
    compute_and_store_trade_metrics(assembled_db, 1)
    result = json.loads(
        assembled_db.execute('SELECT metrics_json FROM backtest_trade_metrics').fetchone()[0]
    )
    assert all(result['provenance'][key] != 'absent' for key in
               ('window', 'capital', 'planned_risk', 'sessions', 'broker_clock'))


@pytest.mark.parametrize(
    'missing', ['window', 'capital', 'planned_risk', 'sessions', 'broker_clock', 'deals']
)
def test_assembly_missing_pieces(assembled_db, missing):
    from rtb.storage.trade_metrics import assemble_trade_metric_inputs

    _populate(assembled_db, missing=missing, opening=None if missing == 'capital' else 10000,
              deposit=None if missing == 'capital' else 10000)
    inputs = assemble_trade_metric_inputs(assembled_db, 1)
    key = {'window': 'window_start', 'capital': 'initial_capital', 'planned_risk': 'planned_risk',
           'sessions': 'sessions', 'broker_clock': 'broker_clock', 'deals': 'deals'}[missing]
    assert inputs[key] == ([] if missing == 'deals' else None)


@pytest.mark.parametrize(('opening', 'deposit', 'expected', 'source'), [
    (None, 10000, 10000, 'tester_execution_profiles.profile_json.deposit'),
    (9000, None, 9000, 'backtest_openings.opening_balance'),
])
def test_capital_sources(assembled_db, opening, deposit, expected, source):
    from rtb.storage.trade_metrics import assemble_trade_metric_inputs

    _populate(assembled_db, opening=opening, deposit=deposit)
    inputs = assemble_trade_metric_inputs(assembled_db, 1)
    assert inputs['initial_capital'] == expected
    assert inputs['provenance']['capital'] == source


def test_capital_conflict_and_unparsable_risk(assembled_db):
    from rtb.storage.trade_metrics import (
        assemble_trade_metric_inputs,
        compute_and_store_trade_metrics,
    )

    _populate(assembled_db, opening=9000, risk='not-a-number')
    inputs = assemble_trade_metric_inputs(assembled_db, 1)
    assert inputs['initial_capital'] is None
    assert inputs['planned_risk'] is None
    compute_and_store_trade_metrics(assembled_db, 1)
    result = json.loads(
        assembled_db.execute('SELECT metrics_json FROM backtest_trade_metrics').fetchone()[0]
    )
    assert result['sharpe_monthly_annualized']['reason'] == 'capital en conflicto'


def test_fingerprint_covers_formula_and_each_input(monkeypatch):
    from rtb.analytics.trade_metrics import compute_trade_metrics

    inputs = dict(deals=[], window_start='2024-01-01', window_end='2024-04-01',
                  initial_capital=10000, chart_period='H1', planned_risk=10, sessions=None,
                  timezone=None, broker_clock=None)
    original = compute_trade_metrics(**inputs)['input_fingerprint']
    assert compute_trade_metrics(**inputs)['input_fingerprint'] == original
    for key, value in dict(deals=[{'type': 'balance'}], window_start=None, window_end=None,
                           initial_capital=1, chart_period='M1', planned_risk=None,
                           sessions=['mon-fri:09:00-17:00'], timezone='broker',
                           broker_clock={'kind': 'iana', 'timezone': 'UTC'}).items():
        changed = {**inputs, key: value}
        assert compute_trade_metrics(**changed)['input_fingerprint'] != original, key
    monkeypatch.setattr('rtb.analytics.trade_metrics.FORMULA_VERSION', 'test-formula')
    assert compute_trade_metrics(**inputs)['input_fingerprint'] != original


def test_trade_metrics_rows_are_write_once() -> None:
    conn = connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        values = (1, "trade-metrics-v2", "a" * 64, "{}", "2026-01-01T00:00:00Z")
        conn.execute(f"INSERT INTO backtest_trade_metrics ({_COLUMNS}) VALUES (?,?,?,?,?)", values)
        for statement in (
            "UPDATE backtest_trade_metrics SET metrics_json='{}'",
            "DELETE FROM backtest_trade_metrics",
            f"INSERT OR REPLACE INTO backtest_trade_metrics ({_COLUMNS}) "
            "VALUES (1,'trade-metrics-v2','b','{}','now')",
            f"INSERT OR REPLACE INTO backtest_trade_metrics (id,{_COLUMNS}) "
            "VALUES (1,2,'v2','b','{}','now')",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(statement)
        assert conn.execute(f"SELECT {_COLUMNS} FROM backtest_trade_metrics").fetchall() == [values]
    finally:
        conn.close()


def test_repository_is_idempotent_and_rejects_conflicting_fingerprint() -> None:
    from rtb.storage.trade_metrics import TradeMetricsConflictError, TradeMetricsRepository

    conn = connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        repo = TradeMetricsRepository(conn)
        assert repo.insert_if_absent(1, "v2", "abc", "{}", "now") is True
        assert repo.insert_if_absent(1, "v2", "abc", '{"changed":true}', "later") is False
        assert repo.get(1, "v2") == (1, "v2", "abc", "{}", "now")
        assert repo.get(1, "v1") is None
        with pytest.raises(TradeMetricsConflictError):
            repo.insert_if_absent(1, "v2", "different", "{}", "later")
        assert repo.get(1, "v2") == (1, "v2", "abc", "{}", "now")
    finally:
        conn.close()


@pytest.mark.parametrize("rowid", [0, -1, -2])
def test_explicit_nonpositive_rowid_cannot_replace_trade_metrics(assembled_db, rowid):
    conn = assembled_db
    conn.execute("PRAGMA recursive_triggers=OFF")
    sql = "INTO backtest_trade_metrics VALUES (?, 1, ?, ?, '{}', 'now')"
    try:
        conn.execute("INSERT " + sql, (rowid, "original-formula", "original-input"))
    except sqlite3.IntegrityError:
        # Refusing nonpositive IDs at insertion also closes the bypass.
        assert conn.execute("SELECT COUNT(*) FROM backtest_trade_metrics").fetchone() == (0,)
        return

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT OR REPLACE " + sql, (rowid, "other-formula", "other-input"))
    assert conn.execute(
        "SELECT id, formula_version, input_fingerprint FROM backtest_trade_metrics"
    ).fetchall() == [(rowid, "original-formula", "original-input")]


def test_upgrade_from_99_with_legacy_minus_one_allows_omitted_id():
    from contextlib import closing

    from rtb.storage.attestation import verify_migration_attestation
    from rtb.storage.schema import apply_migrations

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        apply_migrations(conn, target_version=99)
        conn.execute("PRAGMA recursive_triggers=OFF")
        conn.execute("INSERT INTO strategies VALUES (1,'s',1,1,'X','H1','now')")
        conn.execute(
            "INSERT INTO backtests VALUES (1,'hash','s',1,1,'X','H1','now',0,0,0,0,0,0,0,0)"
        )
        conn.execute(
            "INSERT INTO backtest_trade_metrics VALUES (-1,1,'legacy','old','{}','now')"
        )
        insert = (
            "INSERT INTO backtest_trade_metrics "
            "(backtest_id,formula_version,input_fingerprint,metrics_json,computed_at_utc) "
            "VALUES (1,?,'input','{}','now')"
        )
        conn.execute(insert, ("before-upgrade",))

        apply_migrations(conn)
        assert verify_migration_attestation(conn).verdict == "verified"
        cursor = conn.execute(insert, ("after-upgrade",))
        assert cursor.lastrowid > 0
        assert conn.execute(
            "SELECT input_fingerprint FROM backtest_trade_metrics WHERE formula_version='legacy'"
        ).fetchone() == ("old",)


def test_upgrade_preserves_legacy_rows_and_positive_ids():
    from contextlib import closing

    from rtb.storage.schema import apply_migrations

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        apply_migrations(conn, target_version=99)
        conn.execute("PRAGMA recursive_triggers=OFF")
        rows = [(-2, 1, 'a', 'finger-a', '{"a":1}', 'time-a'),
                (0, 1, 'b', 'finger-b', '{"b":2}', 'time-b'),
                (5, 1, 'c', 'finger-c', '{"c":3}', 'time-c')]
        conn.executemany("INSERT INTO backtest_trade_metrics VALUES (?,?,?,?,?,?)", rows)
        apply_migrations(conn)
        actual = conn.execute(
            "SELECT id, backtest_id, formula_version, input_fingerprint, metrics_json, "
            "computed_at_utc FROM backtest_trade_metrics ORDER BY formula_version"
        ).fetchall()
        assert [row[1:] for row in actual] == [row[1:] for row in rows]
        assert all(row[0] > 0 for row in actual)
        assert actual[2][0] == 5
        assert len({row[0] for row in actual}) == 3


def test_trade_metrics_references_backtest() -> None:
    conn = connect(":memory:")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"INSERT INTO backtest_trade_metrics ({_COLUMNS}) VALUES (?,?,?,?,?)",
                (999, "trade-metrics-v2", "a" * 64, "{}", "2026-01-01T00:00:00Z"),
            )
    finally:
        conn.close()
