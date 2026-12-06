import math

import pytest

from rtb.analytics.series_metrics import trade_metrics


def test_known_trade_metrics():
    m = trade_metrics([10, -5, -5, 20], starting_capital=100)
    assert m.net_profit == 20
    assert m.profit_factor == 3
    assert m.win_rate_percent == 50
    assert m.expectancy == 5
    assert m.payout_ratio == 3
    assert m.max_loss == -5
    assert m.max_consecutive_losses == 2
    assert m.stagnation_trades == 2
    assert m.max_drawdown == 10
    assert m.max_drawdown_percent == pytest.approx(100 * 10 / 110)
    assert m.sqn == pytest.approx(math.sqrt(4) * 5 / math.sqrt(150))
    assert m.stability_r_squared == pytest.approx(9 / 28)


def test_undefined_metrics_are_unavailable():
    m = trade_metrics([], starting_capital=None)
    assert m.net_profit is None
    assert m.sqn is None
    assert m.stability_r_squared is None
    assert m.max_drawdown_percent is None
    m = trade_metrics([1, 1], starting_capital=None)
    assert m.sqn is None
    assert m.profit_factor is None
    assert m.payout_ratio is None
    assert m.max_loss is None
    assert m.max_drawdown_percent is None


def test_zero_trade_breaks_loss_streak_and_equal_peak_is_not_high():
    m = trade_metrics([-1, 0, -1, 2, 1], starting_capital=10)
    assert m.max_consecutive_losses == 1
    assert m.stagnation_trades == 4
