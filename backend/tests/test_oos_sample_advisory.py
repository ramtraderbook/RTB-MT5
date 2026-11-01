"""Advisory estimate of expected vs needed OOS trades (never a gate)."""

from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

from rtb import oos_sample_advisory as module
from rtb.oos_sample_advisory import (
    LIKELY_CONCLUSIVE,
    LIKELY_INCONCLUSIVE,
    NO_IN_SAMPLE_EDGE,
    UNAVAILABLE,
    advise_oos_sample,
)

_IS = {"in_sample_start": date(2024, 1, 1), "in_sample_end": date(2024, 12, 31)}


def _nets(wins: int, losses: int, *, win: float = 3.0, loss: float = -1.0) -> list[float]:
    return [win] * wins + [loss] * losses


def test_expected_and_needed_follow_the_documented_formulas() -> None:
    # p=0.4, payoff=3 -> breakeven 0.25, margin 0.15:
    # ceil(1.96^2 * 0.4 * 0.6 / 0.15^2) = 41; IS 365 days, OOS 182 days.
    advisory = advise_oos_sample(
        _nets(40, 60), **_IS, oos_start=date(2025, 1, 1), oos_end=date(2025, 7, 2)
    )
    assert advisory.trades_needed == 41
    assert advisory.in_sample_days == 365 and advisory.oos_days == 182
    assert advisory.expected_oos_trades == 100 * 182 / 365
    assert round(advisory.in_sample_net_hit_rate_percent, 6) == 40.0
    assert round(advisory.breakeven_hit_rate_percent, 6) == 25.0
    assert advisory.status == LIKELY_CONCLUSIVE


def test_a_short_window_is_flagged_likely_inconclusive() -> None:
    advisory = advise_oos_sample(
        _nets(40, 60), **_IS, oos_start=date(2025, 1, 1), oos_end=date(2025, 2, 1)
    )
    assert advisory.expected_oos_trades < advisory.trades_needed
    assert advisory.status == LIKELY_INCONCLUSIVE


def test_the_normal_approximation_floor_raises_the_needed_count() -> None:
    # Huge margin: the interval formula alone would ask for ~2 trades, but the
    # gate also needs n*(1-p) >= 5 -> ceil(5 / 0.1) = 50.
    advisory = advise_oos_sample(
        _nets(90, 10, win=10.0), **_IS, oos_start=date(2025, 1, 1), oos_end=date(2025, 12, 31)
    )
    assert advisory.trades_needed == 50


def test_no_in_sample_edge_is_its_own_status() -> None:
    advisory = advise_oos_sample(
        _nets(20, 80), **_IS, oos_start=date(2025, 1, 1), oos_end=date(2025, 12, 31)
    )
    assert advisory.status == NO_IN_SAMPLE_EDGE
    assert advisory.trades_needed is None


def test_missing_evidence_is_unavailable_never_zero() -> None:
    assert advise_oos_sample([], **_IS, oos_start=None, oos_end=None).status == UNAVAILABLE
    only_wins = advise_oos_sample(
        [1.0, 2.0], **_IS, oos_start=date(2025, 1, 1), oos_end=date(2025, 2, 1)
    )
    assert only_wins.status == UNAVAILABLE and only_wins.trades_needed is None
    no_dates = advise_oos_sample(_nets(40, 60), in_sample_start=None, in_sample_end=None,
                                 oos_start=None, oos_end=None)
    assert no_dates.status == UNAVAILABLE and no_dates.expected_oos_trades is None
    assert no_dates.trades_needed == 41


def test_the_module_is_a_stdlib_leaf() -> None:
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    imported = {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name.split(".")[0]
        for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
    }
    assert "rtb" not in imported
