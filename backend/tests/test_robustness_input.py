"""RED->GREEN tests for `rtb.robustness.input` (Phase 5 slice 1,
Phase 2 tasks 2.1-2.3, 2.5).

Written before `rtb.robustness` existed -- fail at collection time
(`ModuleNotFoundError`) until `errors.py`/`config.py`/`input.py` land
(Phase 3), same RED-first discipline as `rtb.analytics`'s own test
suite (`test_analytics_deals.py`).
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.errors import DegradedInputError, EmptyInputError, InsufficientTradesError
from rtb.robustness.input import derive_seed, extract_pnl_series
from rtb.storage.repositories import Deal

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _deal(
    *,
    seq: int,
    type: str,  # noqa: A002 - matches Deal's own field name
    direction: str | None,
    volume: float = 1.0,
    price: float = 1.1000,
    profit: float = 0.0,
    commission: float = 0.0,
    swap: float = 0.0,
    balance: float | None = None,
    symbol: str = "EURUSD",
    time_value: str = "2026-01-01T00:00:00",
) -> Deal:
    return Deal(
        id=seq + 1,
        backtest_id=1,
        seq=seq,
        time_value=time_value,
        deal_ticket=1000 + seq,
        symbol=symbol,
        type=type,
        direction=direction,
        volume=volume,
        price=price,
        order_ticket=2000 + seq,
        commission=commission,
        swap=swap,
        profit=profit,
        balance=balance,
        comment="",
    )


def _round_trip_deals(n_trades: int, *, with_leading_balance: bool = False) -> tuple[Deal, ...]:
    """`n_trades` clean buy/sell round trips on EURUSD, each with a
    distinct profit so per-trade P&L values are all different."""
    deals: list[Deal] = []
    seq = 0
    if with_leading_balance:
        deals.append(
            _deal(seq=seq, type="balance", direction=None, profit=10_000.0, balance=10_000.0)
        )
        seq += 1
    for i in range(n_trades):
        deals.append(_deal(seq=seq, type="buy", direction="in", price=1.1000))
        seq += 1
        deals.append(
            _deal(
                seq=seq,
                type="sell",
                direction="out",
                price=1.1000 + 0.0001 * (i + 1),
                profit=float(i + 1),
            )
        )
        seq += 1
    return tuple(deals)


class TestFailClosed:
    """Spec `monte-carlo-robustness`, requirement "Fail-Closed on
    Degraded or Insufficient Deal Input"."""

    def test_empty_deals_raises_empty_input_error(self) -> None:
        with pytest.raises(EmptyInputError):
            extract_pnl_series((), MonteCarloConfig())

    def test_degraded_pairing_raises_degraded_input_error(self) -> None:
        # A closing deal with no matching open entry -> pairing_ok=False
        # (same ambiguity rtb.analytics.pairing.pair_deals() detects).
        deals = (_deal(seq=0, type="sell", direction="out", profit=42.0),)
        with pytest.raises(DegradedInputError):
            extract_pnl_series(deals, MonteCarloConfig())

    def test_below_min_trades_raises_insufficient_trades_error(self) -> None:
        deals = _round_trip_deals(2)  # 2 paired trades, default min_trades=30
        with pytest.raises(InsufficientTradesError) as excinfo:
            extract_pnl_series(deals, MonteCarloConfig())
        assert "2" in str(excinfo.value)

    def test_nan_net_pnl_raises_degraded_input_error(self) -> None:
        """FIX 3: a paired-trade net P&L containing NaN (e.g. a
        corrupted `profit`/`commission`/`swap` value) fails closed."""
        deals = list(_round_trip_deals(3))
        # Corrupt the closing leg of the first pair to a NaN profit.
        corrupted = deals[1]
        deals[1] = _deal(
            seq=corrupted.seq,
            type=corrupted.type,
            direction=corrupted.direction,
            price=corrupted.price,
            profit=float("nan"),
        )
        with pytest.raises(DegradedInputError):
            extract_pnl_series(tuple(deals), MonteCarloConfig(min_trades=3))

    def test_inf_net_pnl_raises_degraded_input_error(self) -> None:
        """FIX 3: a paired-trade net P&L containing +/-inf fails closed."""
        deals = list(_round_trip_deals(3))
        corrupted = deals[1]
        deals[1] = _deal(
            seq=corrupted.seq,
            type=corrupted.type,
            direction=corrupted.direction,
            price=corrupted.price,
            profit=float("inf"),
        )
        with pytest.raises(DegradedInputError):
            extract_pnl_series(tuple(deals), MonteCarloConfig(min_trades=3))

    def test_nan_leading_balance_deal_raises_degraded_input_error(self) -> None:
        """FIX 3: a resolved starting_balance that is NaN (e.g. a
        corrupted leading `type='balance'` deal row) fails closed."""
        deals = _round_trip_deals(3, with_leading_balance=True)
        deals = (
            _deal(seq=0, type="balance", direction=None, profit=float("nan"), balance=float("nan")),
            *deals[1:],
        )
        with pytest.raises(DegradedInputError):
            extract_pnl_series(deals, MonteCarloConfig(min_trades=3))

    def test_fail_closed_paths_never_return_a_partial_series(self) -> None:
        """Every fail-closed path above raises BEFORE any `PnLSeries`
        construction -- no partial/garbage result can leak out."""
        for deals, config, error in (
            ((), MonteCarloConfig(), EmptyInputError),
            (
                (_deal(seq=0, type="sell", direction="out", profit=1.0),),
                MonteCarloConfig(),
                DegradedInputError,
            ),
            (_round_trip_deals(2), MonteCarloConfig(), InsufficientTradesError),
        ):
            with pytest.raises(error):
                extract_pnl_series(deals, config)


class TestStartingBalanceResolution:
    """User-directed resolution of the design's open question:
    starting_balance is derived from the leading `balance` deal row
    when available, else required in config."""

    def test_leading_balance_deal_overrides_config_default(self) -> None:
        deals = _round_trip_deals(3, with_leading_balance=True)
        config = MonteCarloConfig(min_trades=3, starting_balance=999.0)

        series = extract_pnl_series(deals, config)

        assert series.starting_balance == pytest.approx(10_000.0)

    def test_falls_back_to_config_when_no_leading_balance_deal(self) -> None:
        deals = _round_trip_deals(3, with_leading_balance=False)
        config = MonteCarloConfig(min_trades=3, starting_balance=5_000.0)

        series = extract_pnl_series(deals, config)

        assert series.starting_balance == pytest.approx(5_000.0)


class TestDeriveSeedUsesSha256NotBuiltinHash:
    """Spec `monte-carlo-robustness`, requirement "Full Determinism
    From Seed, Deals, and Config"; design GOTCHA: builtin `hash()` is
    salted per-process, `hashlib` is stable across processes."""

    def test_seed_matches_manual_sha256_derivation(self) -> None:
        # Mirrors `derive_seed()`'s own length-prefixed construction
        # (Judgment Day collision fix, see `test_robustness_input.py::
        # TestDeriveSeedCollisionResistance`) -- NOT a bare
        # `f"{campaign_id}:{candidate_id}"` join.
        campaign = b"campaign-1"
        candidate = b"candidate-1"
        payload = (
            len(campaign).to_bytes(8, byteorder="big")
            + campaign
            + len(candidate).to_bytes(8, byteorder="big")
            + candidate
        )
        expected = int.from_bytes(hashlib.sha256(payload).digest()[:8], byteorder="big")

        assert derive_seed("campaign-1", "candidate-1") == expected

    def test_seed_is_stable_across_two_fresh_processes(self) -> None:
        """The strongest possible proof this is NOT the builtin
        `hash()`: builtin `hash()` of a string is salted per-process
        (`PYTHONHASHSEED` randomization) by default, so two fresh
        interpreter processes would almost never agree on it.
        `hashlib.sha256` has no such salt -- two fresh processes MUST
        agree, and must also agree with the in-process value."""
        code = (
            "from rtb.robustness.input import derive_seed; "
            "print(derive_seed('campaign-1', 'candidate-1'))"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(_REPO_ROOT / "backend" / "src")

        first = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            cwd=str(_REPO_ROOT),
            env=env,
        )
        second = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            cwd=str(_REPO_ROOT),
            env=env,
        )
        in_process = derive_seed("campaign-1", "candidate-1")

        assert first.stdout.strip() == second.stdout.strip() == str(in_process)


class TestDeriveSeedCollisionResistance:
    """Judgment Day suggestion fix: a bare `f"{campaign_id}:{candidate_id}"`
    join let a `:` inside either id collide two distinct pairs onto the
    same hashed payload, e.g. `("a:b", "c")` and `("a", "b:c")` both
    used to hash `"a:b:c"`. `derive_seed()` now length-prefixes each
    component before hashing, so these ambiguous pairs MUST derive
    different seeds."""

    def test_colon_ambiguous_pairs_derive_different_seeds(self) -> None:
        seed_ab_c = derive_seed("a:b", "c")
        seed_a_bc = derive_seed("a", "b:c")

        assert seed_ab_c != seed_a_bc
