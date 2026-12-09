from __future__ import annotations

from dataclasses import replace

import pytest

from rtb.clock import TimestampBasis
from rtb.portfolio import PortfolioError, ReturnSeries, align_return_matrix, build_return_series
from rtb.storage.repositories import Deal


def test_portfolio_refuses_mixed_utc_and_unknown_broker_months():
    def deal(asset: str, basis: TimestampBasis) -> Deal:
        stamp = '2024-02-01T00:30:00Z' if basis == TimestampBasis.UTC else '2024-02-01T00:30:00'
        return Deal(id=1, backtest_id=1, seq=0, time_value=stamp,
                    deal_ticket=1, symbol=asset, type='buy', direction='in', volume=1,
                    price=1, order_ticket=1, commission=0, swap=0, profit=1,
                    balance=101, comment=None, timestamp_basis=basis)

    server = build_return_series(
        'server', [deal('server', TimestampBasis.BROKER_SERVER_NAIVE_UNKNOWN_OFFSET)]
    )
    utc = build_return_series('utc', [deal('utc', TimestampBasis.UTC)])
    with pytest.raises(PortfolioError, match='clock'):
        align_return_matrix([server, utc], min_overlap=1)


def test_matching_tester_clock_series_preserve_alignment():
    clock = 'broker_server_naive_unknown_offset'
    one = ReturnSeries('one', ('2024-01',), (0.1,), clock=clock)
    two = ReturnSeries('two', ('2024-01',), (0.2,), clock=clock)
    result = align_return_matrix([one, two], min_overlap=1)
    assert result.matrix.tolist() == [[0.1, 0.2]]
    assert result.clock == clock


def test_undeclared_clocks_preserve_alignment():
    one = ReturnSeries('one', ('2024-01',), (0.1,))
    two = ReturnSeries('two', ('2024-01',), (0.2,))
    result = align_return_matrix([one, two], min_overlap=1)
    assert result.matrix.tolist() == [[0.1, 0.2]]
    assert result.clock is None


@pytest.mark.parametrize('declared_first', [True, False])
def test_undeclared_and_declared_clock_alignment_does_not_claim_a_common_clock(declared_first):
    declared = ReturnSeries('declared', ('2024-01',), (0.1,), clock='utc')
    undeclared = ReturnSeries('undeclared', ('2024-01',), (0.2,))
    series = [declared, undeclared] if declared_first else [undeclared, declared]
    result = align_return_matrix(series, min_overlap=1)
    assert result.matrix.tolist() == ([[0.1, 0.2]] if declared_first else [[0.2, 0.1]])
    assert result.clock is None


@pytest.mark.parametrize('stamp', ['2024-02-01T00:30:00', '2024-02-01T00:30:00+02:00'])
def test_utc_deal_requires_utc_timestamp(stamp):
    row = Deal(id=1, backtest_id=1, seq=0, time_value=stamp, deal_ticket=1, symbol='X',
               type='buy', direction='in', volume=1, price=1, order_ticket=1,
               commission=0, swap=0, profit=1, balance=101, comment=None,
               timestamp_basis=TimestampBasis.UTC)
    with pytest.raises(PortfolioError, match='clock'):
        build_return_series('X', [row])
    with pytest.raises(PortfolioError, match='clock'):
        build_return_series('X', [replace(row, time_value='2024-02-01T00:30:00Z'),
                                  replace(row, seq=1,
                                          timestamp_basis=TimestampBasis.BROKER_SERVER_NAIVE_UNKNOWN_OFFSET)])


def test_declared_utc_return_series_preserve_alignment():
    one = ReturnSeries('one', ('2024-01',), (0.1,), clock='utc')
    two = ReturnSeries('two', ('2024-01',), (0.2,), clock='utc')
    result = align_return_matrix([one, two], min_overlap=1)
    assert result.matrix.tolist() == [[0.1, 0.2]]
    assert one.to_dict()['clock'] == 'utc'
