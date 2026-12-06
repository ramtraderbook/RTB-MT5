import dataclasses
import json
import math

import pytest
from backend.tests.test_montecarlo_gate import (
    _make_campaign,
    _make_candidate_at_sensitivity_passed,
    _mc_deals_for_series,
)

from rtb.sensitivity.reference import load_sensitivity_reference
from rtb.storage import db
from rtb.storage.campaigns import CandidateBacktestRepository, SensitivityResultRepository
from rtb.storage.repositories import BacktestOpeningRepository, BacktestRepository, DealRepository


@pytest.fixture
def evidence(tmp_path):
    conn = db.connect(str(tmp_path / 'campaign.db'))
    campaign = _make_campaign(conn)
    candidate, baseline = _make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id='cand_reference', real_max_drawdown=10
    )
    conn.setconfig(__import__('sqlite3').SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    stored = SensitivityResultRepository(conn).get(candidate.id)
    points = json.loads(stored.grid_points_json)
    metrics = json.loads(stored.grid_metrics_json)
    metrics[0].update(net_profit=100, max_drawdown=10, max_drawdown_percent=5,
                      expected_payoff=3, total_trades=30)
    base = BacktestRepository(conn).get(baseline)
    for index, profit in enumerate((80, 120, 160), 1):
        bt = BacktestRepository(conn).create(
            run_hash=f'neighbour-{index}', strategy_id=base.strategy_id,
            strategy_version=base.strategy_version, magic_number=base.magic_number,
            symbol=base.symbol, timeframe=base.timeframe, ingested_at_utc=base.ingested_at_utc,
            total_net_profit=profit, gross_profit=profit, gross_loss=0, total_trades=30,
        )
        CandidateBacktestRepository(conn).record(candidate_id=candidate.id,
            stage=f'sensitivity:{index}', backtest_id=bt.id, recorded_at_utc='2020-01-01')
        points.append({'index': index, 'param_name': 'period', 'offset': index, 'params': {}})
        metrics.append(dict(metrics[0], index=index, param_name='period', offset=index,
                            net_profit=profit, backtest_id=bt.id))
    conn.execute('UPDATE sensitivity_results SET grid_points_json=?, grid_metrics_json=? '
                 'WHERE candidate_id=?',
                 (json.dumps(points), json.dumps(metrics), candidate.id))
    conn.commit()
    yield conn, campaign, candidate
    conn.close()


def load(evidence):
    conn, campaign, candidate = evidence
    changes = conn.total_changes
    result = load_sensitivity_reference(
        conn, campaign_row_id=campaign.id, candidate_row_id=candidate.id
    )
    assert conn.total_changes == changes
    return result


def test_median_and_missing_deals(evidence):
    result = load(evidence)
    assert result.available, result.reason
    assert result.neighbour_count == 3
    rows = {r.metric: r for r in result.rows}
    assert rows['net_profit'].original == 100
    assert rows['net_profit'].median == 120
    assert rows['net_profit'].median_as_percent_of_original == 120
    assert rows['stagnation_trades'].median is None
    assert rows['stagnation_trades'].available_neighbours == 0
    assert rows['stagnation_trades'].unavailable_neighbours == 3
    json.dumps(dataclasses.asdict(result), allow_nan=False)


@pytest.mark.parametrize('profit', [0, -1, None])
def test_nonpositive_or_missing_original_unavailable(evidence, profit):
    conn, _, candidate = evidence
    stored = SensitivityResultRepository(conn).get(candidate.id)
    metrics = json.loads(stored.grid_metrics_json)
    metrics[0]['net_profit'] = profit
    conn.execute('UPDATE sensitivity_results SET grid_metrics_json=? WHERE candidate_id=?',
                 (json.dumps(metrics), candidate.id))
    row = next(r for r in load(evidence).rows if r.metric == 'net_profit')
    assert row.median_as_percent_of_original is None
    assert row.percent_reason


def test_partial_deals_and_even_median(evidence):
    conn, _, candidate = evidence
    neighbour = CandidateBacktestRepository(conn).get(candidate.id, 'sensitivity:1')
    DealRepository(conn).create_many(neighbour, _mc_deals_for_series())
    stored = SensitivityResultRepository(conn).get(candidate.id)
    metrics = json.loads(stored.grid_metrics_json)
    metrics[3]['net_profit'] = None
    conn.execute('UPDATE sensitivity_results SET grid_metrics_json=? WHERE candidate_id=?',
                 (json.dumps(metrics), candidate.id))
    rows = {r.metric: r for r in load(evidence).rows}
    assert rows['net_profit'].median == 100
    assert rows['net_profit'].available_neighbours == 2
    assert rows['net_profit'].unavailable_neighbours == 1
    assert rows['stagnation_trades'].median is not None
    assert rows['stagnation_trades'].available_neighbours == 1
    assert rows['stagnation_trades'].unavailable_neighbours == 2
    assert rows['stagnation_days'].median is not None


def test_drawdown_fallback_requires_evidenced_capital(evidence):
    conn, _, candidate = evidence
    stored = SensitivityResultRepository(conn).get(candidate.id)
    metrics = json.loads(stored.grid_metrics_json)
    metrics[0]['max_drawdown_percent'] = None
    conn.execute('UPDATE sensitivity_results SET grid_metrics_json=? WHERE candidate_id=?',
                 (json.dumps(metrics), candidate.id))
    row_without_capital = next(r for r in load(evidence).rows if r.metric == 'max_drawdown_percent')
    backtest = CandidateBacktestRepository(conn).get(candidate.id, 'sensitivity:0')
    BacktestOpeningRepository(conn).record(backtest_id=backtest, opening_balance=10000,
                                         opening_balance_at_utc='2020-01-01T00:00:00')
    row = next(r for r in load(evidence).rows if r.metric == 'max_drawdown_percent')
    assert row.original == pytest.approx(15.0)
    assert row.original_reason is None
    assert row_without_capital.original is None
    assert row_without_capital.original_reason


def _synthetic_deals(scale):
    template = _mc_deals_for_series()
    deals = []
    for i, profit in enumerate((10, -5, 20, -10)):
        for closing in (False, True):
            deal = dict(template[2 * i + int(closing)])
            deal['time_utc'] = f'2020-05-0{i + 1}T00:00:00'
            deal['profit'] = profit * scale if closing else 0
            deals.append(deal)
    return deals


@pytest.fixture
def full_evidence(tmp_path):
    conn = db.connect(str(tmp_path / 'full.db'))
    campaign = _make_campaign(conn)
    candidate, baseline = _make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id='cand_full', real_max_drawdown=10,
        deals=_synthetic_deals(1),
    )
    conn.setconfig(__import__('sqlite3').SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    record = SensitivityResultRepository(conn).get(candidate.id)
    points = json.loads(record.grid_points_json)
    metrics = json.loads(record.grid_metrics_json)
    metrics[0].update(net_profit=15, max_drawdown=10, max_drawdown_percent=2,
                      expected_payoff=3.75, total_trades=4)
    base = BacktestRepository(conn).get(baseline)
    for index in range(1, 5):
        scale = index + 1
        bt = BacktestRepository(conn).create(
            run_hash=f'full-{index}', strategy_id=base.strategy_id,
            strategy_version=base.strategy_version, magic_number=base.magic_number,
            symbol=base.symbol, timeframe=base.timeframe, ingested_at_utc=base.ingested_at_utc,
            total_net_profit=15 * scale, gross_profit=30 * scale, gross_loss=-15 * scale,
            total_trades=4,
        )
        CandidateBacktestRepository(conn).record(candidate_id=candidate.id,
            stage=f'sensitivity:{index}', backtest_id=bt.id, recorded_at_utc='2020-01-01')
        DealRepository(conn).create_many(bt.id, _synthetic_deals(scale))
        points.append({'index': index, 'param_name': 'period', 'offset': index, 'params': {}})
        metrics.append(dict(metrics[0], index=index, param_name='period', offset=index,
                            net_profit=15 * scale, max_drawdown=10 * scale,
                            max_drawdown_percent=2 * scale, expected_payoff=3.75 * scale,
                            backtest_id=bt.id))
    conn.execute('UPDATE sensitivity_results SET grid_points_json=?, grid_metrics_json=? '
                 'WHERE candidate_id=?', (json.dumps(points), json.dumps(metrics), candidate.id))
    conn.commit()
    yield conn, campaign, candidate
    conn.close()


def test_all_reference_metrics_exact(full_evidence):
    result = load(full_evidence)
    assert result.available and result.neighbour_count == 4
    rows = {r.metric: r for r in result.rows}
    sqn = 7.5 / math.sqrt(568.75 / 3)
    expected = {
        'net_profit': (15, 52.5, 350),
        'max_drawdown_percent': (2, 7, 350),
        'return_to_drawdown': (1.5, 1.5, 100),
        'average_trade': (3.75, 13.125, 350),
        'payout_ratio': (2, 2, 100),
        'stagnation_trades': (1, 1, 100),
        'stagnation_days': (2, 2, 100),
        'sqn': (sqn, sqn, 100),
        'stability_r_squared': (81 / 148, 81 / 148, 100),
        'trade_count': (4, 4, 100),
    }
    assert set(rows) == set(expected)
    for name, (original, median, percent) in expected.items():
        row = rows[name]
        assert row.original == pytest.approx(original), name
        assert row.median == pytest.approx(median), name
        assert row.median_as_percent_of_original == pytest.approx(percent), name
        assert row.available_neighbours == 4 and row.unavailable_neighbours == 0
        assert row.original_reason is None and row.median_reason is None
        assert row.percent_reason is None


def test_missing_deals_and_nonfinite_neighbour(full_evidence):
    conn, _, candidate = full_evidence
    backtest = CandidateBacktestRepository(conn).get(candidate.id, 'sensitivity:4')
    conn.execute('DELETE FROM deals WHERE backtest_id=?', (backtest,))
    record = SensitivityResultRepository(conn).get(candidate.id)
    metrics = json.loads(record.grid_metrics_json)
    metrics[4]['net_profit'] = float('inf')
    conn.execute('UPDATE sensitivity_results SET grid_metrics_json=? WHERE candidate_id=?',
                 (json.dumps(metrics), candidate.id))
    rows = {r.metric: r for r in load(full_evidence).rows}
    assert rows['net_profit'].median == 45
    assert rows['net_profit'].available_neighbours == 3
    assert rows['net_profit'].unavailable_neighbours == 1
    assert rows['payout_ratio'].median == 2
    assert rows['payout_ratio'].available_neighbours == 3
    assert rows['payout_ratio'].unavailable_neighbours == 1


def test_missing_timestamps_are_unavailable(full_evidence):
    conn, _, candidate = full_evidence
    baseline = CandidateBacktestRepository(conn).get(candidate.id, 'sensitivity:0')
    conn.execute("UPDATE deals SET time_utc='' WHERE backtest_id=?", (baseline,))
    row = next(r for r in load(full_evidence).rows if r.metric == 'stagnation_days')
    assert row.original is None and row.original_reason
    assert row.median == 2


def test_missing_result(evidence):
    conn, _, candidate = evidence
    conn.execute('DELETE FROM sensitivity_results WHERE candidate_id=?', (candidate.id,))
    result = load(evidence)
    assert not result.available and 'result' in result.reason
