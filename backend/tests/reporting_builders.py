"""Shared `BacktestReport` builders for the reporting test modules.

The comparison, cost and significance suites all need the same thing: a
tester report whose summary grid AGREES with its deal rows, because
`summarize_performance()` cross-checks `trade_count` against
`closing_profits` and a fixture that disagreed would fail inside the code
under test for a reason unrelated to the behaviour being exercised.

Kept in one module rather than copied into four, so a change to what a
consistent report looks like cannot leave three suites testing a shape
the fourth no longer produces.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal

__all__ = ["build_report", "round_trips"]

_OPENING_BALANCE = 100_000.0


def round_trips(
    profits: list[float],
    *,
    volume: float = 0.03,
    commission_per_leg: float = 0.0,
    hold_days: int = 3,
    start: datetime | None = None,
) -> tuple[tuple[TesterDeal, ...], float]:
    """One entry/exit deal pair per entry in `profits`.

    Returns the deals AND the closing balance, so a caller can build a
    summary grid that agrees with them without re-deriving the running
    total -- which is the one thing a fixture must never get subtly
    wrong.
    """
    first = start or datetime(2020, 1, 6)
    deals: list[TesterDeal] = []
    balance = _OPENING_BALANCE
    for index, profit in enumerate(profits):
        entry = first + timedelta(days=index * (hold_days + 1))
        exit_at = entry + timedelta(days=hold_days)
        deals.append(
            _deal(
                when=entry,
                ticket=index * 2 + 1,
                direction="in",
                deal_type="buy",
                price=1.1000,
                profit=0.0,
                commission=-commission_per_leg,
                balance=balance - commission_per_leg,
                volume=volume,
            )
        )
        balance = balance - commission_per_leg + profit - commission_per_leg
        deals.append(
            _deal(
                when=exit_at,
                ticket=index * 2 + 2,
                direction="out",
                deal_type="sell",
                price=1.1050,
                profit=profit,
                commission=-commission_per_leg,
                balance=balance,
                volume=volume,
            )
        )
    return tuple(deals), balance


def build_report(
    profits: list[float],
    *,
    volume: float = 0.03,
    commission_per_leg: float = 0.0,
    max_drawdown: float = 250.0,
    hold_days: int = 3,
    start: datetime | None = None,
) -> BacktestReport:
    """A consistent report over `profits`, one round trip each.

    `profits` are the tester's GROSS closing results, which is what a
    real report's `profit` column carries; commission is charged
    separately on each leg exactly as MT5 records it, so the round trip's
    NET is `profit - 2 * commission_per_leg` and the two bases stay
    distinguishable -- which is the whole point of the fixture for the
    cost and significance suites.
    """
    deals, final_balance = round_trips(
        profits,
        volume=volume,
        commission_per_leg=commission_per_leg,
        hold_days=hold_days,
        start=start,
    )
    gross_profit = sum(profit for profit in profits if profit > 0.0)
    gross_loss = sum(profit for profit in profits if profit < 0.0)
    net = final_balance - _OPENING_BALANCE
    return BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=net,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            profit_factor=(gross_profit / abs(gross_loss)) if gross_loss else 1.0,
            expected_payoff=net / len(profits) if profits else 0.0,
            total_trades=len(profits),
            max_drawdown=max_drawdown,
            max_drawdown_percent=100.0 * max_drawdown / _OPENING_BALANCE,
            total_deals=len(deals),
        ),
        deals=deals,
        opening_balance=_OPENING_BALANCE,
        opening_balance_at=(start or datetime(2020, 1, 6)) - timedelta(days=1),
    )


def _deal(
    *,
    when: datetime,
    ticket: int,
    direction: str,
    deal_type: str,
    price: float,
    profit: float,
    balance: float,
    volume: float,
    commission: float = 0.0,
) -> TesterDeal:
    return TesterDeal(
        time=when,
        deal=ticket,
        symbol="EURUSD",
        type=deal_type,
        direction=direction,
        volume=volume,
        price=price,
        order=ticket,
        commission=commission,
        swap=0.0,
        profit=profit,
        balance=balance,
        comment="",
    )
