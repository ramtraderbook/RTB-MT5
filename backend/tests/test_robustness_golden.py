"""Golden-fixture test for `rtb.robustness` (Phase 5 slice 1, RED task
2.9): a fixed 30-trade deal series + a fixed seed pins concrete
expected `MonteCarloResult` values end to end (`extract_pnl_series()`
-> `run_monte_carlo()`).

Written before `rtb.robustness` existed -- fails at collection time
(`ModuleNotFoundError`) until the full Phase 3 implementation lands.
The pinned values below were captured from a single real run of the
GREEN implementation (seed `20260720`, `n_simulations=1000`) and serve
as a byte-level regression guard, within a pinned numpy version: any
future change to draw order, vectorization, or reduction math that
shifts these numbers is a DELIBERATE, reviewed change, never a silent
drift (spec `monte-carlo-robustness`, requirement "Full Determinism
From Seed, Deals, and Config").

RE-CAPTURED (Judgment Day dropout-math fix, reliability finding): the
`losing_streak_*`/`expectancy_ci_*` values below changed from their
original capture because `losing_streak` and `expectancy` are now
computed over KEPT (non-dropped) trades only, instead of dropped
trades being wrongly treated as zero-P&L "not-a-loss" entries that
both broke losing runs and diluted the expectancy average -- see
`rtb.robustness.engine._longest_losing_streak()` /
`_expectancy_per_sim()`. `dd_p50/p80/p90/p95`, `profit_p10/p50/p90`,
`risk_of_ruin`, and `prob_end_negative` are UNCHANGED by that fix (the
equity/drawdown/risk-of-ruin path still treats a dropped trade as a
flat `0.0` step, deliberately).

This snapshot is no longer the ONLY proof of reduction correctness:
`test_robustness_engine.py::TestReductionOracle` independently
hand-computes every reduced statistic (including the dropout-aware
losing-streak/expectancy case and the zero-kept-trades edge case) from
a tiny, fully known matrix, bypassing the RNG -- this golden fixture
now serves purely as an end-to-end byte-regression guard on top of
that independent proof, not as the sole correctness authority for the
reduction math.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.input import extract_pnl_series
from rtb.storage.repositories import Deal

_PROFITS = (
    120.0, -80.0, 45.0, -30.0, 200.0, -150.0, 60.0, -20.0, 90.0, -110.0,
    30.0, -40.0, 75.0, -60.0, 100.0, -25.0, 55.0, -95.0, 130.0, -70.0,
    40.0, -15.0, 85.0, -50.0, 65.0, -35.0, 110.0, -45.0, 95.0, -65.0,
)  # fmt: skip


def _deal(
    seq: int,
    type: str,  # noqa: A002 - matches Deal's own field name
    direction: str | None,
    *,
    price: float = 1.1000,
    profit: float = 0.0,
    commission: float = 0.0,
    swap: float = 0.0,
    balance: float | None = None,
) -> Deal:
    return Deal(
        id=seq + 1,
        backtest_id=1,
        seq=seq,
        # Monotonically increasing by `seq` (never wraps like a bare
        # `seq % 28` day-of-month would) -- pairing's negative-duration
        # ambiguity guard (Judgment Day forensic R1, change
        # `phase-3-jd-r1-integrity`, task FIX-9) requires every paired
        # exit to be chronologically AFTER its own entry.
        time_value=(datetime(2026, 1, 1) + timedelta(hours=seq)).isoformat(),
        deal_ticket=1000 + seq,
        symbol="EURUSD",
        type=type,
        direction=direction,
        volume=1.0,
        price=price,
        order_ticket=2000 + seq,
        commission=commission,
        swap=swap,
        profit=profit,
        balance=balance,
        comment="",
    )


def _golden_deals() -> tuple[Deal, ...]:
    """One leading deposit + 30 clean buy/sell round trips, alternating
    winners/losers with distinct magnitudes (hand-picked, not random)."""
    deals: list[Deal] = [_deal(0, "balance", None, profit=10_000.0, balance=10_000.0)]
    seq = 1
    for i, profit in enumerate(_PROFITS):
        deals.append(_deal(seq, "buy", "in", price=1.1000))
        seq += 1
        deals.append(
            _deal(
                seq,
                "sell",
                "out",
                price=1.1000 + 0.0001 * (i + 1),
                profit=profit,
                commission=-1.0,
                swap=-0.1,
            )
        )
        seq += 1
    return tuple(deals)


class TestGoldenFixturePinnedStatistics:
    def test_golden_deals_seed_produces_pinned_statistics(self) -> None:
        deals = _golden_deals()
        config = MonteCarloConfig(seed=20260720, n_simulations=1000, min_trades=30)

        series = extract_pnl_series(deals, config)
        assert series.starting_balance == pytest.approx(10_000.0)
        assert len(series.net_pnl) == 30

        result = run_monte_carlo(series, config)

        assert result.n_simulations == 1000
        assert result.seed == 20260720
        assert result.methods == ("cost", "reorder", "bootstrap", "dropout")
        assert result.starting_balance == pytest.approx(10_000.0)

        assert result.dd_p50 == pytest.approx(301.85000000000036)
        assert result.dd_p80 == pytest.approx(436.7000000000004)
        assert result.dd_p90 == pytest.approx(549.8999999999995)
        assert result.dd_p95 == pytest.approx(638.2700000000002)

        assert result.profit_p10 == pytest.approx(-208.7100000000004)
        assert result.profit_p50 == pytest.approx(335.2999999999993)
        assert result.profit_p90 == pytest.approx(873.2099999999986)

        assert result.losing_streak_p50 == pytest.approx(4.0)
        assert result.losing_streak_p90 == pytest.approx(6.0)
        assert result.losing_streak_max == 12

        assert result.risk_of_ruin == pytest.approx(0.0)

        assert result.expectancy_ci_low == pytest.approx(-17.587547892720305)
        assert result.expectancy_ci_mid == pytest.approx(12.383397190293742)
        assert result.expectancy_ci_high == pytest.approx(45.24895833333334)

        assert result.prob_end_negative == pytest.approx(0.206)

    def test_golden_result_is_json_serializable_with_fixed_key_order(self) -> None:
        deals = _golden_deals()
        config = MonteCarloConfig(seed=20260720, n_simulations=1000, min_trades=30)
        series = extract_pnl_series(deals, config)

        result = run_monte_carlo(series, config)

        expected_key_order = [
            "n_simulations", "seed", "methods", "starting_balance",
            "dd_p50", "dd_p80", "dd_p90", "dd_p95",
            "profit_p10", "profit_p50", "profit_p90",
            "losing_streak_p50", "losing_streak_p90", "losing_streak_max",
            "risk_of_ruin",
            "expectancy_ci_low", "expectancy_ci_mid", "expectancy_ci_high",
            "prob_end_negative",
            # T4.2: appended last; a result without it keeps the old order exactly.
            "distribution",
        ]  # fmt: skip

        assert list(result.to_dict().keys()) == expected_key_order
