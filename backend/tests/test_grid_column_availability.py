from datetime import datetime

import pytest

from rtb.reporting.builders import grid_from_sensitivity, grid_from_walk_forward
from rtb.reporting.html_grid import build_grid_payload
from rtb.reporting.models import GridPoint, GridSummary, RunIdentity
from rtb.sensitivity.models import GridPoint as SensitivityPoint
from rtb.sensitivity.models import GridPointResult, SensitivityResult
from rtb.walkforward.models import FoldResult, WalkForwardResult


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD"])
@pytest.mark.parametrize("kind", ["walk_forward", "sensitivity"])
def test_source_expectancy_reaches_grid_payload(symbol, kind):
    identity = RunIdentity(symbol=symbol)
    if kind == "walk_forward":
        fold = FoldResult(0, "2020-01-01", "2020-02-01", 10, 1.5, 0, 3, 5, 1)
        result = WalkForwardResult(1, (), (fold,), 10, 1, 1, 10)
        summary = grid_from_walk_forward(result, identity)
    else:
        point = SensitivityPoint(0, None, 0, {})
        outcome = GridPointResult(0, None, 0, 10, 1.5, 0, 3, 5, 1)
        result = SensitivityResult(1, {}, (point,), (outcome,), 10, 0, 0, 10)
        summary = grid_from_sensitivity(result, identity)
    payload = build_grid_payload(summary, datetime(2020, 1, 1))
    assert payload["points"][0]["expected_payoff"] == 0
    assert payload["detail_available"] == {
        "expected_payoff": True, "win_rate_percent": False, "max_stagnation_days": False
    }


def test_detail_columns_are_independent_and_zero_is_evidence():
    point = GridPoint("p", (), 0, None, 0, 0, None, None,
                      win_rate_percent=0, max_stagnation_days=2)
    summary = GridSummary(RunIdentity(), "optimization", (point,), (), None, None)
    payload = build_grid_payload(summary, datetime(2020, 1, 1))
    assert payload["detail_available"] == {
        "expected_payoff": False, "win_rate_percent": True, "max_stagnation_days": True
    }
    assert payload["points"][0]["expected_payoff"] is None
    assert payload["points"][0]["win_rate_percent"] == 0
