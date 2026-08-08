"""Tests for `rtb.audit.runner` (change `phase-7-audit-tooling`, PR3).

Covers spec `audit-verdict` scenarios: full happy path produces a PASS
record; no active baseline / adapter failure block; run_audit() wires
the vertical fail-closed end-to-end; idempotent re-run.

Uses `FakeMT5` (see `conftest.py`) so every test here runs without a
real, running MT5 terminal.

Deviation from the literal task-list wording (documented, see
`rtb.audit.errors.ApprovedPackageNotFoundError`'s own docstring):
"approved package not found" raises BEFORE any persistence attempt --
`audit_results.approved_package_id` is `NOT NULL REFERENCES
approved_packages`, so there is no valid FK target to write a row
against in that one case. Every other BLOCKED path writes exactly one
persisted row, per spec.
"""

from __future__ import annotations

import json
import math
import sqlite3
import types
from datetime import UTC, datetime

import pytest

from rtb.analytics.baseline import _METRIC_NAMES, BaselineComparison, MetricDeviation
from rtb.audit import runner as runner_module
from rtb.audit.config import AuditThresholdConfig, MetricTolerance
from rtb.audit.criterion import VERDICT_BLOCKED, VERDICT_FAIL, VERDICT_PASS
from rtb.audit.errors import ApprovedPackageNotFoundError
from rtb.audit.identity import AUDIT_HASH_SCHEMA_VERSION, compute_audit_hash
from rtb.audit.runner import run_audit
from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.mt5client.account import AccountInfoUnavailableError
from rtb.mt5client.connection import MT5Connection, TerminalConnectionConfig
from rtb.mt5client.history import HistoryUnavailableError
from rtb.storage import db, schema
from rtb.storage.audits import AuditResultRepository
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.repositories import (
    BacktestRepository,
    BaselineRepository,
    DealRepository,
    StrategyRepository,
)
from tests.conftest import FakeMT5

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

_VALID_CODE_SHA256 = "c" * 64

_NET_PROFIT_ONLY_CONFIG = AuditThresholdConfig(
    tolerances=(MetricTolerance("net_profit", "below", 50.0),),
    min_trades=1,
)


def _iso(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _setup_approved_package(conn: sqlite3.Connection, *, suffix: str, with_baseline: bool = True):
    """Register a strategy, optionally approve one offline baseline
    backtest for it (one round-trip trade, net_profit=100), then stage
    and freeze a candidate all the way to an `approved_packages` row.
    Returns `(strategy, candidate, package)`."""
    strategy = StrategyRepository(conn).register(
        strategy_id=f"strat_{suffix}",
        version=1,
        magic_number=hash(suffix) % 100_000 + 700_000,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )

    if with_baseline:
        backtest = BacktestRepository(conn).create(
            run_hash=f"run_{suffix}",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=100.0,
            gross_profit=100.0,
            gross_loss=0.0,
            total_trades=1,
        )
        DealRepository(conn).create_many(
            backtest.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 101,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 201,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": None,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 102,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 202,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 100.0,
                    "balance": None,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy.strategy_id,
            backtest_id=backtest.id,
            analytics_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
        )

    campaign = CampaignRepository(conn).create(
        campaign_id=f"camp_{suffix}",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id=f"cand_{suffix}",
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (candidate.id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2020-01-01T00:00:00Z')",
        (campaign.id, candidate.id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=True,
        recorded_at_utc="2020-01-02T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id,
        passed=True,
        real_max_drawdown=10.0,
        result_json="{}",
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    candidate = CandidateRepository(conn).get(candidate.candidate_id)

    _, package = freeze_approved_package(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        code_sha256=_VALID_CODE_SHA256,
        usage=_SAFE_USAGE,
        now_utc="2020-01-05T00:00:00Z",
    )
    return strategy, candidate, package


def _sound_fake_mt5(*, sell_profit: float = 100.0, trade_mode: int = 0) -> FakeMT5:
    """A `FakeMT5` double whose deal history is a verified balance
    anchor followed by one closed round-trip trade, and whose account
    balance matches the reconstructed total exactly."""
    fake = FakeMT5()
    fake._account.trade_mode = trade_mode
    fake._account.balance = 1_000.0 + sell_profit
    fake._deals = [
        _raw_deal(fake, ticket=1, time=1_700_000_000.0, type=2, entry=0, profit=1_000.0),
        _raw_deal(
            fake, ticket=2, time=1_700_000_100.0, type=0, entry=0, profit=0.0, position_id=10
        ),
        _raw_deal(
            fake,
            ticket=3,
            time=1_700_000_200.0,
            type=1,
            entry=1,
            profit=sell_profit,
            position_id=10,
        ),
    ]
    return fake


def _raw_deal(fake: FakeMT5, **kwargs: object):
    from tests.conftest import _RawDeal

    defaults = {
        "order": 0,
        "symbol": "EURUSD",
        "volume": 0.1,
        "price": 1.1,
        "commission": 0.0,
        "swap": 0.0,
        "fee": 0.0,
        "position_id": 0,
    }
    defaults.update(kwargs)
    return _RawDeal(**defaults)


def _with_date_aware_history(fake: FakeMT5) -> FakeMT5:
    """Patches `fake.history_deals_get()` (bugfix, `jd-fix-round-2`
    tests only) to actually respect its `date_from`/`date_to` args.

    The SHARED `FakeMT5` in `conftest.py` deliberately keeps ignoring
    its date args -- changing that class-wide would risk the hundreds
    of OTHER tests across the suite that rely on its current
    always-return-everything behavior. Patching just this one instance
    is enough to prove `run_audit()`'s fetch bound actually moved from
    `window_end_utc` to `now_utc` (bugfix, `jd-fix-round-2`)."""

    def _history_deals_get(self: FakeMT5, date_from, date_to, *args: object, **kwargs: object):
        self.history_deals_get_calls.append(((date_from, date_to, *args), kwargs))
        from_ts = date_from.timestamp()
        to_ts = date_to.timestamp()
        return [d for d in self._deals if from_ts <= d.time <= to_ts]

    fake.history_deals_get = types.MethodType(_history_deals_get, fake)
    return fake


def _with_none_history(fake: FakeMT5) -> FakeMT5:
    """Patches `fake.history_deals_get()` (`jd-fix-round-5` FIX-1 test
    only) to return `None` -- the MT5 IPC-error signal
    `mt5client.history.get_deals()` maps to `HistoryUnavailableError`
    (see that module's own docstring). The SHARED `FakeMT5` in
    `conftest.py` always returns a list; patching just this one instance
    is enough to prove `run_audit()`'s own handling of that exception
    without risking the hundreds of OTHER tests across the suite that
    rely on the default always-return-a-list behavior (mirrors
    `_with_date_aware_history` above, same rationale)."""

    def _history_deals_get(self: FakeMT5, *args: object, **kwargs: object):
        self.history_deals_get_calls.append((args, kwargs))
        return None

    fake.history_deals_get = types.MethodType(_history_deals_get, fake)
    return fake


def _with_none_account_info_after_n_calls(fake: FakeMT5, *, calls_before_failure: int) -> FakeMT5:
    """Patches `fake.account_info()` (`jd-fix-round-6` R2-2 test only)
    to answer normally for the first `calls_before_failure` calls, then
    return `None` (the MT5 IPC-error signal
    `mt5client.account.get_account_info()` maps to
    `AccountInfoUnavailableError`) for every call after that.

    `run_audit()` reads `account_info()` TWICE: once early (pre-
    provenance, at `account_login`/`trade_mode` resolution -- documented
    to raise, untouched by this fix) and once again, separately, right
    after the full-history fetch (the balance crosscheck -- this fix's
    target). `calls_before_failure=1` reproduces the degraded-link
    scenario where the connection is still good for the FIRST read but
    has dropped by the SECOND."""
    call_count = 0

    def _account_info(self: FakeMT5):
        nonlocal call_count
        call_count += 1
        if call_count > calls_before_failure:
            return None
        return self._account

    fake.account_info = types.MethodType(_account_info, fake)
    return fake


def _with_changed_account_after_n_calls(
    fake: FakeMT5,
    *,
    calls_before_change: int,
    login: int | None = None,
    trade_mode: int | None = None,
) -> FakeMT5:
    """Patches `fake.account_info()` (`jd-fix-round-8` account-identity
    test only) to answer with the ORIGINAL `fake._account` for the
    first `calls_before_change` calls, then a DIFFERENT `_RawAccount`
    (only `login`/`trade_mode` overridden, per caller; every other
    field unchanged) for every call after that -- reproducing a
    terminal re-pointed at a different account (or its `trade_mode`
    flipping) BETWEEN `run_audit()`'s two `get_account_info()` reads.
    Mirrors `_with_none_account_info_after_n_calls()`'s own pattern."""
    import dataclasses

    call_count = 0
    original_account = fake._account
    changed_account = dataclasses.replace(
        original_account,
        login=login if login is not None else original_account.login,
        trade_mode=trade_mode if trade_mode is not None else original_account.trade_mode,
    )

    def _account_info(self: FakeMT5):
        nonlocal call_count
        call_count += 1
        if call_count > calls_before_change:
            return changed_account
        return original_account

    fake.account_info = types.MethodType(_account_info, fake)
    return fake


def _connected(fake_mt5: FakeMT5) -> MT5Connection:
    cfg = TerminalConnectionConfig(path="C:/fake/terminal64.exe", installed=True)
    conn = MT5Connection(api=fake_mt5, cfg=cfg)
    conn.connect()
    return conn


_WINDOW_START = _iso(1_700_000_050.0)
_WINDOW_END = _iso(1_700_000_300.0)


class TestHappyPath:
    """Spec scenario: Full happy path produces a PASS record."""

    def test_valid_window_sound_adaptation_passing_comparison_yields_pass(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="happy")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_PASS
        assert result.blocked_reason is None
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1
        assert rows[0].id == result.id


class TestBlockedPaths:
    """Spec scenarios: no active baseline blocks; adapter failure
    blocks -- one case per BLOCKED path, each writes exactly one row
    (except "approved package not found", which raises before any
    persistence attempt -- see module docstring)."""

    def test_approved_package_not_found_raises_before_persistence(
        self, conn: sqlite3.Connection
    ) -> None:
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)

        with pytest.raises(ApprovedPackageNotFoundError):
            run_audit(
                conn,
                mt5_conn,
                candidate_id=999_999,
                terminal_id="darwinex_demo",
                window_start_utc=_WINDOW_START,
                window_end_utc=_WINDOW_END,
                config=_NET_PROFIT_ONLY_CONFIG,
                now_utc="2020-06-01T00:00:00Z",
            )

    def test_no_active_baseline_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(
            conn, suffix="no_baseline", with_baseline=False
        )
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "no active baseline" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_adapter_failure_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="adapter_fail")
        fake_mt5 = FakeMT5()
        fake_mt5._account.trade_mode = 0
        fake_mt5._account.balance = 999.0
        # No balance-anchor deal at all -- adapter must refuse.
        fake_mt5._deals = [
            _raw_deal(
                fake_mt5,
                ticket=1,
                time=1_700_000_100.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=10,
            ),
        ]
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "live-deal adaptation failed" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_zero_window_deals_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="zero_window")
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            # a window that ends before the trade even opens
            window_start_utc=_iso(1_699_000_000.0),
            window_end_utc=_iso(1_699_000_100.0),
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "zero deals" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_inverted_window_bounds_blocks_before_history_fetch(
        self, conn: sqlite3.Connection
    ) -> None:
        """`jd-fix-round-9`, G4: `window_start_utc > window_end_utc` is
        rejected as its OWN `blocked_stage="inverted_window_bounds"`
        BLOCKED row, distinct from -- and never falling through to --
        the generic `zero_window_deals` BLOCKED path a genuinely inverted
        window would otherwise land in (both bounds are independently
        valid canonical UTC text, just in the wrong order, so neither
        per-bound parse alone catches this). `rtb.api.models.
        AuditRunRequest`'s own `model_validator` catches this earlier, at
        the API layer (422, no row at all) -- this guard is for direct,
        non-API callers of `run_audit()`."""
        _, candidate, package = _setup_approved_package(conn, suffix="inverted_window")
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_END,
            window_end_utc=_WINDOW_START,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "inverted" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_inverted_window_bounds_is_idempotent_like_every_other_blocked_path(
        self, conn: sqlite3.Connection
    ) -> None:
        """`jd-fix-round-9`, C8: `inverted_window_bounds`, like every
        other BLOCKED stage, must be write-once -- a second identical
        audit over the same inverted bounds returns the SAME persisted
        row, not a second one."""
        _, candidate, package = _setup_approved_package(conn, suffix="inverted_window_idem")

        first = run_audit(
            conn,
            _connected(_sound_fake_mt5()),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_END,
            window_end_utc=_WINDOW_START,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        second = run_audit(
            conn,
            _connected(_sound_fake_mt5()),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_END,
            window_end_utc=_WINDOW_START,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert first.verdict == VERDICT_BLOCKED
        assert second.id == first.id
        assert second.audit_hash == first.audit_hash
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1

    def test_trade_count_below_min_trades_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="min_trades")
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("net_profit", "below", 50.0),), min_trades=5
        )

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "trade_count" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestWindowRebaseOverflowBlocks:
    """`jd-fix-round-9`, C1: `_exclude_cash_flow_deals()` performs its
    OWN, independent running-balance recomputation over the window's
    cash-flow-EXCLUDED deals -- a SEPARATE accumulation from
    `rtb.audit.adapter.adapt_live_deals()`'s own guarded one. Because it
    EXCLUDES the cash-flow deal(s) the adapter's accumulation INCLUDES,
    its partial sums follow a DIFFERENT trajectory and can overflow to a
    non-finite value even where the adapter's own full-history chain
    stayed finite throughout."""

    @staticmethod
    def _overflowing_deals(fake: FakeMT5) -> list:
        # Anchor deposit, then a trading deal (+9e307), then a cash-flow
        # WITHDRAWAL (-9e307) that exactly cancels the trading deal's
        # contribution in the ADAPTER's full-history running sum
        # (keeping the adapter's own reconstruction finite: 1000 ->
        # 9e307 -> 0.0 -> 9e307), then a second trading deal (+9e307).
        # `_exclude_cash_flow_deals()` drops the withdrawal from ITS OWN
        # sum, so its trajectory is 1000 -> 1000+9e307 ->
        # (1000+9e307)+9e307, which overflows to `inf` -- a genuinely
        # DIFFERENT trajectory from the adapter's, not a re-derivation of
        # the same overflow the adapter already guards.
        return [
            _raw_deal(fake, ticket=1, time=1_700_000_000.0, type=2, entry=0, profit=1_000.0),
            _raw_deal(
                fake,
                ticket=2,
                time=1_700_000_100.0,
                type=0,
                entry=0,
                profit=9e307,
                position_id=10,
            ),
            _raw_deal(fake, ticket=3, time=1_700_000_150.0, type=2, entry=0, profit=-9e307),
            _raw_deal(
                fake,
                ticket=4,
                time=1_700_000_200.0,
                type=1,
                entry=1,
                profit=9e307,
                position_id=11,
            ),
        ]

    def test_adapter_itself_accepts_this_exact_history(self) -> None:
        """Proves the two accumulations genuinely DIVERGE: the adapter's
        own full-history reconstruction does NOT reject this history --
        every reconstructed balance along the way stays finite -- so the
        BLOCKED verdict `run_audit()` yields below (from
        `_exclude_cash_flow_deals()`) is a SEPARATE guard catching a
        SEPARATE overflow, not a duplicate of the adapter's own check."""
        from rtb.audit.adapter import adapt_live_deals

        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 9e307 + 1_000.0
        deals = self._overflowing_deals(fake)

        adapted = adapt_live_deals(deals, terminal_balance=fake._account.balance)

        assert [d.balance for d in adapted] == [1_000.0, 9e307, 0.0, 9e307]
        assert all(math.isfinite(d.balance) for d in adapted)

    def test_window_rebase_overflow_yields_persisted_blocked_row(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="window_rebase_overflow")
        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 9e307 + 1_000.0
        fake._deals = self._overflowing_deals(fake)
        mt5_conn = _connected(fake)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_iso(1_700_000_000.0),
            window_end_utc=_iso(1_700_000_300.0),
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "non-finite" in result.blocked_reason
        assert "cash-flow-excluded window rebase" in result.blocked_reason
        assert result.comparison_json is None
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1
        assert rows[0].id == result.id


class TestHistoryUnavailableBlocks:
    """Bugfix (`jd-fix-round-5`, FIX-1, the real regression): commit
    `2715873` made `mt5client.history.get_deals()` raise
    `HistoryUnavailableError` when the MT5 API returns `None` (an IPC
    error). `run_audit()` called `get_deals()` with NO
    `try`/`except`, AFTER account provenance (`account_login`/
    `account_kind`) was already resolved -- violating this module's own
    documented contract that every path past that point "returns a
    BLOCKED AuditResult, never raises" (see module docstring). Proven
    here directly: an MT5 IPC failure during the full-history fetch
    must yield a PERSISTED BLOCKED row, never an uncaught
    `HistoryUnavailableError` escaping `run_audit()`."""

    def test_history_unavailable_yields_persisted_blocked_row_not_a_raise(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="history_unavailable")
        fake_mt5 = _with_none_history(_sound_fake_mt5())
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "history unavailable" in result.blocked_reason
        assert result.deal_count == 0
        assert result.comparison_json is None
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1
        assert rows[0].id == result.id

    def test_history_unavailable_is_idempotent_like_every_other_blocked_path(
        self, conn: sqlite3.Connection
    ) -> None:
        """A second identical audit over the same still-unavailable
        history returns the SAME persisted row -- exactly like every
        other BLOCKED path's idempotency guarantee."""
        _, candidate, package = _setup_approved_package(conn, suffix="history_unavailable_idem")

        first = run_audit(
            conn,
            _connected(_with_none_history(_sound_fake_mt5())),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        second = run_audit(
            conn,
            _connected(_with_none_history(_sound_fake_mt5())),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert first.id == second.id
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_get_deals_itself_raises_history_unavailable_error_on_none(
        self, conn: sqlite3.Connection
    ) -> None:
        """Sanity check on the fixture: confirms `_with_none_history()`
        genuinely reproduces the exact exception `run_audit()` must
        catch -- proves this test is exercising the real regression, not
        an unrelated failure mode."""
        from rtb.mt5client import history as mt5_history

        fake_mt5 = _with_none_history(FakeMT5())
        mt5_conn = _connected(fake_mt5)

        with pytest.raises(HistoryUnavailableError):
            mt5_history.get_deals(
                mt5_conn, datetime.fromtimestamp(0, tz=UTC), datetime.fromtimestamp(1, tz=UTC)
            )


class TestAccountInfoUnavailableAtCrosscheckBlocks:
    """Bugfix (`jd-fix-round-6`, R2-2): the SECOND `get_account_info()`
    read -- the balance crosscheck, taken right after the full-history
    fetch, NOT the first pre-provenance read -- was left unguarded right
    after `jd-fix-round-5` FIX-1's `get_deals()` guard. A degraded MT5
    link dropping BETWEEN the history fetch and this second read raised
    `AccountInfoUnavailableError` straight out of `run_audit()`, AFTER
    account provenance was already resolved -- contradicting this
    module's own documented "every OTHER path returns BLOCKED, never
    raises" contract, which the `jd-fix-round-5` docstring edit had
    (incorrectly) already claimed as true. Proven here directly: the
    FIRST `get_account_info()` read still succeeds (provenance resolves
    normally), only the SECOND one fails."""

    def test_crosscheck_account_info_unavailable_yields_persisted_blocked_row(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="crosscheck_unavailable")
        fake_mt5 = _with_none_account_info_after_n_calls(
            _sound_fake_mt5(), calls_before_failure=1
        )
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "account info unavailable at balance crosscheck" in result.blocked_reason
        assert result.deal_count == 0
        assert result.comparison_json is None
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1
        assert rows[0].id == result.id

    def test_first_pre_provenance_read_is_untouched_and_still_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        """The FIRST `get_account_info()` read (pre-provenance) must
        stay documented-to-raise, unaffected by this fix -- reproduced
        here by failing on the VERY FIRST call (`calls_before_failure=0`),
        which must raise BEFORE any persistence, never a BLOCKED row."""
        _, candidate, package = _setup_approved_package(
            conn, suffix="crosscheck_first_read_untouched"
        )
        fake_mt5 = _with_none_account_info_after_n_calls(
            _sound_fake_mt5(), calls_before_failure=0
        )
        mt5_conn = _connected(fake_mt5)

        with pytest.raises(AccountInfoUnavailableError):
            run_audit(
                conn,
                mt5_conn,
                candidate_id=candidate.id,
                terminal_id="darwinex_demo",
                window_start_utc=_WINDOW_START,
                window_end_utc=_WINDOW_END,
                config=_NET_PROFIT_ONLY_CONFIG,
                now_utc="2020-06-01T00:00:00Z",
            )
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 0


class TestAccountIdentityChangedBetweenReadsBlocks:
    """`jd-fix-round-8` (NaN/idempotency hardening): the connected terminal's
    account identity (`login`/`trade_mode`) must be the SAME across
    both `get_account_info()` reads. A terminal re-pointed at a
    different account (or its `trade_mode` flipping, e.g. demo<->real)
    between the FIRST, pre-provenance read and the SECOND, balance-
    crosscheck read must BLOCK rather than silently persist a row whose
    `account_login`/`account_kind` (sourced from the FIRST read, per
    `_persist()`) describes a DIFFERENT account than the one the
    balance/deal history was actually verified against."""

    def test_login_change_between_reads_blocks_with_first_reads_login_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="identity_login_change")
        fake_mt5 = _with_changed_account_after_n_calls(
            _sound_fake_mt5(), calls_before_change=1, login=999_999
        )
        first_login = fake_mt5._account.login
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "account identity changed" in result.blocked_reason
        assert result.account_login == first_login
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1
        assert rows[0].id == result.id

    def test_trade_mode_change_between_reads_blocks_with_first_reads_login_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(
            conn, suffix="identity_trade_mode_change"
        )
        fake_mt5 = _with_changed_account_after_n_calls(
            _sound_fake_mt5(trade_mode=0), calls_before_change=1, trade_mode=2
        )
        first_login = fake_mt5._account.login
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "account identity changed" in result.blocked_reason
        assert result.account_login == first_login
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1
        assert rows[0].id == result.id


class TestAuditHashRegressionsSecondRound:
    """`jd-fix-round-8` (NaN/idempotency hardening): FIX-4 (`blocked_reason`
    now binds into `compute_audit_hash()`) and FIX-5 (`deal_count` now
    binds into it too) regression coverage, plus a same-input
    idempotency guard proving neither addition regresses the existing
    no-op contract `TestIdempotentReRun` already covers."""

    def test_two_distinct_adapter_failure_causes_yield_two_distinct_rows(
        self, conn: sqlite3.Connection
    ) -> None:
        """FIX-4: two adapter failures that share the SAME
        `blocked_stage='adapter_failure'` (no verified anchor vs. a
        duplicate ticket) -- both pass the SAME empty `deals_sha256`
        and `deal_count=0` to `compute_audit_hash()` -- must still
        persist as two DISTINCT rows, each keeping its OWN
        `blocked_reason`. Pre-fix, `blocked_reason` was not part of the
        hash: the second call collided on the first call's hash and
        `AuditResultRepository.record()` silently returned the FIRST
        row, with its stale (wrong) `blocked_reason`, unchanged."""
        _, candidate, package = _setup_approved_package(
            conn, suffix="fix4_two_adapter_causes"
        )

        no_anchor_mt5 = FakeMT5()
        no_anchor_mt5._account.trade_mode = 0
        no_anchor_mt5._account.balance = 999.0
        no_anchor_mt5._deals = [
            _raw_deal(
                no_anchor_mt5,
                ticket=1,
                time=1_700_000_100.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=10,
            ),
        ]
        first = run_audit(
            conn,
            _connected(no_anchor_mt5),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert first.verdict == VERDICT_BLOCKED
        assert "does not start at a verified anchor" in first.blocked_reason

        duplicate_ticket_mt5 = FakeMT5()
        duplicate_ticket_mt5._account.trade_mode = 0
        duplicate_ticket_mt5._account.balance = 1_000.0
        duplicate_ticket_mt5._deals = [
            _raw_deal(
                duplicate_ticket_mt5,
                ticket=1,
                time=1_700_000_000.0,
                type=2,
                entry=0,
                profit=1_000.0,
            ),
            _raw_deal(
                duplicate_ticket_mt5,
                ticket=1,
                time=1_700_000_100.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=10,
            ),
        ]
        second = run_audit(
            conn,
            _connected(duplicate_ticket_mt5),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert second.verdict == VERDICT_BLOCKED
        assert "duplicate deal ticket" in second.blocked_reason
        assert second.id != first.id
        assert second.blocked_reason != first.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 2

    def test_extra_in_window_cash_flow_deal_yields_distinct_row_despite_same_deals_sha256(
        self, conn: sqlite3.Connection
    ) -> None:
        """FIX-5: an extra in-window cash-flow deal, positioned strictly
        AFTER the window's last trading deal (so the analytics-only
        trading deals keep their exact same `seq`/content, and
        `deals_sha256` -- which reflects only the trading-only analytics
        input, see `_exclude_cash_flow_deals()` -- is therefore byte-
        identical between the two runs), still changes `deal_count` (the
        full audited-window deal count). Pre-fix, `deal_count` was not
        part of the hash, so this second run would have collided on the
        first run's hash and silently returned its stale row."""
        _, candidate, package = _setup_approved_package(conn, suffix="fix5_deal_count")

        no_extra_mt5 = _sound_fake_mt5(sell_profit=100.0)
        no_extra_result = run_audit(
            conn,
            _connected(no_extra_mt5),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert no_extra_result.verdict != VERDICT_BLOCKED
        assert no_extra_result.deal_count == 2

        with_extra_mt5 = _sound_fake_mt5(sell_profit=100.0)
        # An in-window deposit strictly AFTER the sell (the window's
        # last trading deal) -- shifts nothing about the buy/sell deals'
        # own `seq`/content, only adds to the raw window deal count.
        with_extra_mt5._deals.append(
            _raw_deal(
                with_extra_mt5, ticket=4, time=1_700_000_250.0, type=2, entry=0, profit=500.0
            )
        )
        with_extra_mt5._account.balance = 1_000.0 + 100.0 + 500.0
        with_extra_result = run_audit(
            conn,
            _connected(with_extra_mt5),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert with_extra_result.verdict != VERDICT_BLOCKED
        assert with_extra_result.deal_count == 3
        assert with_extra_result.deals_sha256 == no_extra_result.deals_sha256
        assert with_extra_result.audit_hash != no_extra_result.audit_hash
        assert with_extra_result.id != no_extra_result.id
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 2

    def test_identical_re_audit_still_returns_same_row_no_regression(
        self, conn: sqlite3.Connection
    ) -> None:
        """Keeps the existing idempotency guarantee intact alongside the
        FIX-4/FIX-5 additions above -- a genuinely identical re-audit is
        still a no-op (same assertion shape as `TestIdempotentReRun`)."""
        _, candidate, package = _setup_approved_package(
            conn, suffix="fix4_fix5_idempotent"
        )
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        first = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        second = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert first.id == second.id
        assert first.audit_hash == second.audit_hash
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestIdempotentReRun:
    """Identical re-audit is a no-op: same row returned, no duplicate
    insert."""

    def test_identical_re_audit_returns_same_row(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="idempotent")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        first = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        second = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert first.id == second.id
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestAuditHashSchemaVersionBoundToConstant:
    """C1 (Judgment Day, `jd-fix-round-8`): genuine, failing-capable
    regression proving `run_audit()` itself binds `compute_audit_hash()`'s
    `schema_version` to the fixed `AUDIT_HASH_SCHEMA_VERSION` constant
    (9), never the mutable, ever-growing `rtb.storage.schema.
    latest_version()`. A prior version of this coverage
    (`test_audit_identity.py::TestAuditHashSchemaVersionPinned`) called
    `compute_audit_hash()` directly with an explicit `schema_version`
    kwarg and asserted two such calls were equal -- a TAUTOLOGY that
    passes regardless of what `run_audit()` itself passes; it would
    still pass even if `runner.py`'s `_persist()` were reverted to
    `schema_version=schema.latest_version()`. This test instead drives a
    REAL audit through `run_audit()`, then INDEPENDENTLY recomputes the
    expected `audit_hash` from the SAME inputs the runner used, with
    `schema_version=AUDIT_HASH_SCHEMA_VERSION` pinned explicitly HERE
    (never read off the runner) -- so a reversion to
    `schema.latest_version()` (currently 14, asserted `!=` 9 below so
    this test itself fails loudly if that ever stops holding) changes
    the PERSISTED row's `audit_hash` without changing this test's
    independent recomputation, and the final assertion fails."""

    def test_persisted_audit_hash_matches_recomputation_with_pinned_constant(
        self, conn: sqlite3.Connection
    ) -> None:
        # This inequality is what makes the regression failing-capable:
        # if AUDIT_HASH_SCHEMA_VERSION and schema.latest_version() were
        # ever equal, a reversion to the global version would silently
        # produce the SAME hash and this test could no longer catch it.
        assert AUDIT_HASH_SCHEMA_VERSION == 9
        assert schema.latest_version() != AUDIT_HASH_SCHEMA_VERSION

        strategy, candidate, package = _setup_approved_package(
            conn, suffix="c1_schema_version_regression"
        )
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert result.verdict == VERDICT_PASS

        active_baseline = BaselineRepository(conn).get_active_for_version(
            strategy.strategy_id, strategy.version
        )
        expected_hash = compute_audit_hash(
            package_sha256=package.package_sha256,
            terminal_id="darwinex_demo",
            account_login=result.account_login,
            account_kind=result.account_kind,
            window_start_utc=result.window_start_utc,
            window_end_utc=result.window_end_utc,
            threshold_config_json=result.threshold_config_json,
            deals_sha256=result.deals_sha256,
            deal_count=result.deal_count,
            schema_version=AUDIT_HASH_SCHEMA_VERSION,
            active_baseline_identity=str(active_baseline.backtest_id),
            blocked_stage=None,
            blocked_reason=None,
        )
        assert result.audit_hash == expected_hash

        # Sanity check on the fixture: the SAME inputs but keyed on
        # schema.latest_version() instead must NOT match -- proving the
        # assertion above is actually sensitive to which schema_version
        # is used, not vacuously true regardless of the value.
        wrong_schema_hash = compute_audit_hash(
            package_sha256=package.package_sha256,
            terminal_id="darwinex_demo",
            account_login=result.account_login,
            account_kind=result.account_kind,
            window_start_utc=result.window_start_utc,
            window_end_utc=result.window_end_utc,
            threshold_config_json=result.threshold_config_json,
            deals_sha256=result.deals_sha256,
            deal_count=result.deal_count,
            schema_version=schema.latest_version(),
            active_baseline_identity=str(active_baseline.backtest_id),
            blocked_stage=None,
            blocked_reason=None,
        )
        assert wrong_schema_hash != result.audit_hash


class TestAuditHashKeyedOnActiveBaselineIdentity:
    """Bugfix `jd-fix-round-1`, FIX-1: `compute_audit_hash()` now
    carries the active baseline's own STABLE identity for the
    EVALUATED (PASS/FAIL) path, and a BLOCKED-stage discriminator for
    every BLOCKED path -- so a stale idempotent row is never returned
    for an identical re-audit after the active baseline has changed
    (or newly appeared), and two DIFFERENT BLOCKED reasons over an
    otherwise-identical re-audit are never collapsed into the SAME
    row."""

    def test_baseline_activated_after_blocked_run_yields_fresh_evaluated_row(
        self, conn: sqlite3.Connection
    ) -> None:
        """(a) BLOCKED-no-baseline, then activate a baseline, re-run
        the identical window -> a NEW row with a real PASS/FAIL
        verdict, never the stale BLOCKED one."""
        strategy, candidate, package = _setup_approved_package(
            conn, suffix="fix1_activate", with_baseline=False
        )
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        first = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert first.verdict == VERDICT_BLOCKED
        assert "no active baseline" in first.blocked_reason

        backtest = BacktestRepository(conn).create(
            run_hash="fix1_activate_backtest",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=100.0,
            gross_profit=100.0,
            gross_loss=0.0,
            total_trades=1,
        )
        DealRepository(conn).create_many(
            backtest.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 501,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 601,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": None,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 502,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 602,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 100.0,
                    "balance": None,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy.strategy_id,
            backtest_id=backtest.id,
            analytics_json="{}",
            created_at_utc="2020-06-01T00:00:00Z",
        )

        second = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert second.id != first.id
        assert second.verdict != VERDICT_BLOCKED
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 2

    def test_baseline_swapped_after_pass_yields_fresh_row(self, conn: sqlite3.Connection) -> None:
        """(b) PASS against baseline A, `approve()` baseline B for the
        SAME strategy/version, re-run the identical window -> a NEW
        row."""
        strategy, candidate, package = _setup_approved_package(conn, suffix="fix1_swap")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        first = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert first.verdict == VERDICT_PASS

        backtest_b = BacktestRepository(conn).create(
            run_hash="fix1_swap_backtest_b",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=50.0,
            gross_profit=50.0,
            gross_loss=0.0,
            total_trades=1,
        )
        DealRepository(conn).create_many(
            backtest_b.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 511,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 611,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": None,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 512,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 612,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 50.0,
                    "balance": None,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy.strategy_id,
            backtest_id=backtest_b.id,
            analytics_json="{}",
            created_at_utc="2020-06-01T00:00:00Z",
        )

        second = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert second.id != first.id
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 2

    def test_two_distinct_blocked_reasons_over_same_window_yield_two_rows(
        self, conn: sqlite3.Connection
    ) -> None:
        """(c) adapter-failure BLOCKED and zero-window-deals BLOCKED
        share the SAME empty `deals_sha256` -- without a stage
        discriminator, the second call would silently return the
        FIRST call's row (and its unrelated `blocked_reason`)."""
        _, candidate, package = _setup_approved_package(conn, suffix="fix1_collision")

        # Run 1: adapter failure -- no verified balance anchor at all.
        adapter_fail_mt5 = FakeMT5()
        adapter_fail_mt5._account.trade_mode = 0
        adapter_fail_mt5._account.balance = 999.0
        adapter_fail_mt5._deals = [
            _raw_deal(
                adapter_fail_mt5,
                ticket=1,
                time=1_700_000_100.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=10,
            ),
        ]
        first = run_audit(
            conn,
            _connected(adapter_fail_mt5),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert first.verdict == VERDICT_BLOCKED
        assert "live-deal adaptation failed" in first.blocked_reason

        # Run 2: sound adaptation, but every deal falls OUTSIDE the
        # SAME window bounds -- zero window deals, not an adapter
        # failure.
        zero_window_mt5 = FakeMT5()
        zero_window_mt5._account.trade_mode = 0
        zero_window_mt5._account.balance = 1_100.0
        zero_window_mt5._deals = [
            _raw_deal(
                zero_window_mt5, ticket=1, time=1_699_000_000.0, type=2, entry=0, profit=1_000.0
            ),
            _raw_deal(
                zero_window_mt5,
                ticket=2,
                time=1_699_000_100.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=10,
            ),
            _raw_deal(
                zero_window_mt5,
                ticket=3,
                time=1_699_000_200.0,
                type=1,
                entry=1,
                profit=100.0,
                position_id=10,
            ),
        ]
        second = run_audit(
            conn,
            _connected(zero_window_mt5),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert second.verdict == VERDICT_BLOCKED
        assert "zero deals" in second.blocked_reason
        assert second.id != first.id
        assert second.blocked_reason != first.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 2


class TestActiveBaselineResolvedOnce:
    """Bugfix `jd-fix-round-3`, FIX-8: `run_audit()` resolves the
    active baseline via `BaselineRepository.get_active_for_version()`
    exactly ONCE per evaluated audit, then threads that SAME resolved
    `Baseline` object into `compare_run_to_active_baseline()` -- never
    a second, independent internal re-resolution that could observe a
    DIFFERENT baseline under a concurrent `BaselineRepository.
    approve()` (TOCTOU) between the runner's own lookup (used to key
    `compute_audit_hash()`'s `active_baseline_identity`) and the
    comparison."""

    def test_get_active_for_version_called_exactly_once_per_evaluated_audit(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, candidate, _ = _setup_approved_package(conn, suffix="fix8_once")

        call_count = 0
        original = BaselineRepository.get_active_for_version

        def _spy(self: BaselineRepository, strategy_id: str, version: int):
            nonlocal call_count
            call_count += 1
            return original(self, strategy_id, version)

        monkeypatch.setattr(BaselineRepository, "get_active_for_version", _spy)

        fake_mt5 = _sound_fake_mt5()
        result = run_audit(
            conn,
            _connected(fake_mt5),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict != VERDICT_BLOCKED
        assert call_count == 1


class TestWindowBoundNormalization:
    """Bugfix `jd-fix-round-1`, FIX-3: window bounds are parsed to a
    UTC instant and re-rendered to the canonical storage format before
    either the membership filter or `compute_audit_hash()` see them --
    the same instant expressed in different (but equally valid)
    ISO-8601 shapes filters and hashes identically."""

    def test_equivalent_window_bound_formats_yield_the_same_row(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="fix3_formats")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)

        # The buy (1_700_000_100.0) and sell (1_700_000_200.0) deals'
        # own canonical instants, expressed three different (but
        # equally valid) ways -- boundary-inclusive on both ends.
        start_variants = [
            "2023-11-14T22:15:00Z",
            "2023-11-14T22:15:00+00:00",
            "2023-11-14 22:15:00Z",
        ]
        end_variants = [
            "2023-11-14T22:16:40Z",
            "2023-11-14T22:16:40+00:00",
            "2023-11-14 22:16:40Z",
        ]

        results = []
        for start, end in zip(start_variants, end_variants, strict=True):
            mt5_conn = _connected(fake_mt5)
            results.append(
                run_audit(
                    conn,
                    mt5_conn,
                    candidate_id=candidate.id,
                    terminal_id="darwinex_demo",
                    window_start_utc=start,
                    window_end_utc=end,
                    config=_NET_PROFIT_ONLY_CONFIG,
                    now_utc="2020-06-01T00:00:00Z",
                )
            )

        assert results[0].id == results[1].id == results[2].id
        assert all(r.deal_count == 2 for r in results)
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_invalid_window_bound_yields_blocked_not_a_crash(
        self, conn: sqlite3.Connection
    ) -> None:
        """Before the fix, a malformed window bound propagated an
        uncaught `ValueError` straight out of `datetime.fromisoformat()`
        -- fail-closed now means a persisted BLOCKED row instead."""
        _, candidate, package = _setup_approved_package(conn, suffix="fix3_invalid")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc="not-a-valid-instant",
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "invalid audit window bound" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestCashFlowExcludedFromAnalyticsWindow:
    """Bugfix `jd-fix-round-1`, FIX-4: a mid-window deposit/withdrawal
    is excluded (and its dollar contribution rebased away) from the
    analytics/comparison input -- an otherwise-identical window with a
    mid-window deposit produces the SAME `max_drawdown_percent` and the
    SAME verdict as the deposit-free window."""

    def _approve_drawdown_baseline(self, conn: sqlite3.Connection, strategy) -> None:
        backtest = BacktestRepository(conn).create(
            run_hash=f"fix4_baseline_backtest_{strategy.strategy_id}",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=800.0,
            gross_profit=1_000.0,
            gross_loss=-200.0,
            total_trades=2,
        )
        DealRepository(conn).create_many(
            backtest.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 701,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 801,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 0.0,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 702,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 802,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 1_000.0,
                    "balance": 1_000.0,
                    "comment": None,
                },
                {
                    "seq": 2,
                    "time_utc": "2019-01-03T00:00:00Z",
                    "deal_ticket": 703,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 803,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 1_000.0,
                    "comment": None,
                },
                {
                    "seq": 3,
                    "time_utc": "2019-01-04T00:00:00Z",
                    "deal_ticket": 704,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.0,
                    "order_ticket": 804,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": -200.0,
                    "balance": 800.0,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy.strategy_id,
            backtest_id=backtest.id,
            analytics_json="{}",
            created_at_utc="2020-06-01T00:00:00Z",
        )

    def _round_trip_deals(self, fake: FakeMT5) -> None:
        fake._deals = [
            _raw_deal(fake, ticket=1, time=1_600_000_000.0, type=2, entry=0, profit=1_000.0),
            _raw_deal(
                fake, ticket=2, time=1_700_000_010.0, type=0, entry=0, profit=0.0, position_id=10
            ),
            _raw_deal(
                fake, ticket=3, time=1_700_000_020.0, type=1, entry=1, profit=-300.0, position_id=10
            ),
            _raw_deal(
                fake, ticket=4, time=1_700_000_030.0, type=0, entry=0, profit=0.0, position_id=20
            ),
            _raw_deal(
                fake, ticket=5, time=1_700_000_040.0, type=1, entry=1, profit=500.0, position_id=20
            ),
            _raw_deal(
                fake, ticket=6, time=1_700_000_050.0, type=0, entry=0, profit=0.0, position_id=30
            ),
            _raw_deal(
                fake, ticket=7, time=1_700_000_060.0, type=1, entry=1, profit=-800.0, position_id=30
            ),
            _raw_deal(
                fake, ticket=8, time=1_700_000_070.0, type=0, entry=0, profit=0.0, position_id=40
            ),
            _raw_deal(
                fake, ticket=9, time=1_700_000_080.0, type=1, entry=1, profit=200.0, position_id=40
            ),
        ]

    def test_mid_window_deposit_does_not_change_max_drawdown_percent_or_verdict(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, candidate_no_deposit, _ = _setup_approved_package(
            conn, suffix="fix4_no_deposit", with_baseline=False
        )
        self._approve_drawdown_baseline(conn, strategy)

        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("max_drawdown_percent", "above", 10_000.0),),
            min_trades=1,
        )

        no_deposit_mt5 = FakeMT5()
        no_deposit_mt5._account.trade_mode = 0
        no_deposit_mt5._account.balance = 600.0  # 1000 -300+500-800+200
        self._round_trip_deals(no_deposit_mt5)

        no_deposit_result = run_audit(
            conn,
            _connected(no_deposit_mt5),
            candidate_id=candidate_no_deposit.id,
            terminal_id="darwinex_demo",
            window_start_utc=_iso(1_700_000_000.0),
            window_end_utc=_iso(1_700_000_100.0),
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert no_deposit_result.verdict != VERDICT_BLOCKED

        strategy_b, candidate_with_deposit, _ = _setup_approved_package(
            conn, suffix="fix4_with_deposit", with_baseline=False
        )
        self._approve_drawdown_baseline(conn, strategy_b)

        with_deposit_mt5 = FakeMT5()
        with_deposit_mt5._account.trade_mode = 0
        with_deposit_mt5._account.balance = 5_600.0  # 600 + a 5000 mid-window deposit
        self._round_trip_deals(with_deposit_mt5)
        # Insert a 5000 mid-window deposit right after the first
        # round-trip closes (ticket 3) and before the second opens
        # (ticket 4) -- every deal from here on has its own absolute
        # balance level inflated by 5000 (the exact masking this fix
        # closes).
        with_deposit_mt5._deals.insert(
            3,
            _raw_deal(
                with_deposit_mt5, ticket=10, time=1_700_000_025.0, type=2, entry=0, profit=5_000.0
            ),
        )

        with_deposit_result = run_audit(
            conn,
            _connected(with_deposit_mt5),
            candidate_id=candidate_with_deposit.id,
            terminal_id="darwinex_demo",
            window_start_utc=_iso(1_700_000_000.0),
            window_end_utc=_iso(1_700_000_100.0),
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert with_deposit_result.verdict != VERDICT_BLOCKED

        assert with_deposit_result.verdict == no_deposit_result.verdict

        no_deposit_dd = json.loads(no_deposit_result.comparison_json)
        with_deposit_dd = json.loads(with_deposit_result.comparison_json)

        def _max_dd_pct(payload: dict) -> float:
            for deviation in payload["deviations"]:
                if deviation["name"] == "max_drawdown_percent":
                    return deviation["current"]
            raise AssertionError("max_drawdown_percent not found in comparison payload")

        assert _max_dd_pct(no_deposit_dd) == _max_dd_pct(with_deposit_dd)


class TestOpeningDrawdownWindowYieldsRealVerdict:
    """Bugfix `jd-fix-round-3`, FIX-7: a window whose FIRST trading
    deals are a losing streak (opening drawdown before any cumulative
    profit) must still yield a real numeric `max_drawdown_percent` and
    a real PASS/FAIL verdict -- never a `None`-deviation BLOCKED. The
    pre-fix behavior rebased the window's running balance to an
    artificial 0.0 anchor; a losing streak right from the window's
    first trading deals then kept the running peak at (or below)
    exactly 0.0, tripping `_max_drawdown()`'s peak==0 guard."""

    def _approve_drawdown_baseline(self, conn: sqlite3.Connection, strategy) -> None:
        backtest = BacktestRepository(conn).create(
            run_hash=f"fix7_baseline_backtest_{strategy.strategy_id}",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=800.0,
            gross_profit=1_000.0,
            gross_loss=-200.0,
            total_trades=2,
        )
        DealRepository(conn).create_many(
            backtest.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 901,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 951,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 0.0,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 902,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 952,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 1_000.0,
                    "balance": 1_000.0,
                    "comment": None,
                },
                {
                    "seq": 2,
                    "time_utc": "2019-01-03T00:00:00Z",
                    "deal_ticket": 903,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 953,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 1_000.0,
                    "comment": None,
                },
                {
                    "seq": 3,
                    "time_utc": "2019-01-04T00:00:00Z",
                    "deal_ticket": 904,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.0,
                    "order_ticket": 954,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": -200.0,
                    "balance": 800.0,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy.strategy_id,
            backtest_id=backtest.id,
            analytics_json="{}",
            created_at_utc="2020-06-01T00:00:00Z",
        )

    def test_opening_losing_streak_yields_real_max_drawdown_percent_and_verdict(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, candidate, _ = _setup_approved_package(
            conn, suffix="fix7_opening_drawdown", with_baseline=False
        )
        self._approve_drawdown_baseline(conn, strategy)

        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("max_drawdown_percent", "above", 10_000.0),),
            min_trades=1,
        )

        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 700.0  # 1000 (pre-window anchor) + 0 - 300
        fake._deals = [
            _raw_deal(fake, ticket=1, time=1_600_000_000.0, type=2, entry=0, profit=1_000.0),
            _raw_deal(
                fake, ticket=2, time=1_700_000_010.0, type=0, entry=0, profit=0.0, position_id=10
            ),
            _raw_deal(
                fake,
                ticket=3,
                time=1_700_000_020.0,
                type=1,
                entry=1,
                profit=-300.0,
                position_id=10,
            ),
        ]

        result = run_audit(
            conn,
            _connected(fake),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_iso(1_700_000_000.0),
            window_end_utc=_iso(1_700_000_100.0),
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict != VERDICT_BLOCKED
        assert result.comparison_json is not None
        comparison = json.loads(result.comparison_json)
        deviations = {d["name"]: d for d in comparison["deviations"]}
        max_dd_pct = deviations["max_drawdown_percent"]["current"]
        assert max_dd_pct is not None
        assert max_dd_pct == pytest.approx(30.0)

    def test_idempotent_rerun_of_opening_drawdown_window_unchanged(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, candidate, _ = _setup_approved_package(
            conn, suffix="fix7_idempotent", with_baseline=False
        )
        self._approve_drawdown_baseline(conn, strategy)

        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("max_drawdown_percent", "above", 10_000.0),),
            min_trades=1,
        )

        def _make_fake() -> FakeMT5:
            fake = FakeMT5()
            fake._account.trade_mode = 0
            fake._account.balance = 700.0
            fake._deals = [
                _raw_deal(fake, ticket=1, time=1_600_000_000.0, type=2, entry=0, profit=1_000.0),
                _raw_deal(
                    fake,
                    ticket=2,
                    time=1_700_000_010.0,
                    type=0,
                    entry=0,
                    profit=0.0,
                    position_id=10,
                ),
                _raw_deal(
                    fake,
                    ticket=3,
                    time=1_700_000_020.0,
                    type=1,
                    entry=1,
                    profit=-300.0,
                    position_id=10,
                ),
            ]
            return fake

        kwargs = {
            "candidate_id": candidate.id,
            "terminal_id": "darwinex_demo",
            "window_start_utc": _iso(1_700_000_000.0),
            "window_end_utc": _iso(1_700_000_100.0),
            "config": config,
            "now_utc": "2020-06-01T00:00:00Z",
        }

        first = run_audit(conn, _connected(_make_fake()), **kwargs)
        second = run_audit(conn, _connected(_make_fake()), **kwargs)

        assert first.id == second.id
        assert first.audit_hash == second.audit_hash
        assert first.comparison_json == second.comparison_json


class TestSinceInceptionWindowSeedsBalanceByPosition:
    """Bugfix `jd-fix-round-4`, FIX-9: a "since-inception" window --
    `window_start_utc` AT (not just before) the account's anchor-deposit
    timestamp -- must seed the window's running balance from the
    anchor's REAL absolute balance (by position in the full ordered
    reconstruction), never from the pre-fix `time_utc < window_start`
    timestamp filter. That filter matches NO deal when `window_start_utc`
    is at or before the anchor's own timestamp (the anchor is always
    `adapted[0]`), silently falling back to an artificial `0.0` seed --
    which turns a true ~28.6% drawdown into a wildly wrong 600%."""

    def _approve_drawdown_baseline(self, conn: sqlite3.Connection, strategy) -> None:
        backtest = BacktestRepository(conn).create(
            run_hash=f"fix9_baseline_backtest_{strategy.strategy_id}",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=800.0,
            gross_profit=1_000.0,
            gross_loss=-200.0,
            total_trades=2,
        )
        DealRepository(conn).create_many(
            backtest.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 1001,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 1101,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 0.0,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 1002,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 1102,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 1_000.0,
                    "balance": 1_000.0,
                    "comment": None,
                },
                {
                    "seq": 2,
                    "time_utc": "2019-01-03T00:00:00Z",
                    "deal_ticket": 1003,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 1103,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 1_000.0,
                    "comment": None,
                },
                {
                    "seq": 3,
                    "time_utc": "2019-01-04T00:00:00Z",
                    "deal_ticket": 1004,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.0,
                    "order_ticket": 1104,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": -200.0,
                    "balance": 800.0,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy.strategy_id,
            backtest_id=backtest.id,
            analytics_json="{}",
            created_at_utc="2020-06-01T00:00:00Z",
        )

    def test_since_inception_window_yields_correct_max_drawdown_percent(
        self, conn: sqlite3.Connection
    ) -> None:
        """`window_start_utc` == the anchor deposit's own timestamp --
        the realistic "audit the account's entire history since
        inception" window. Anchor 1000, then a round-trip netting +50
        followed by a round-trip netting -300: true
        `max_drawdown_percent` = 300 / 1050 * 100 ~= 28.5714%. Under the
        pre-fix `0.0`-fallback seed the SAME deals instead compute
        300 / 50 * 100 = 600% -- fail-before/pass-after proof."""
        strategy, candidate, _ = _setup_approved_package(
            conn, suffix="fix9_since_inception", with_baseline=False
        )
        self._approve_drawdown_baseline(conn, strategy)

        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("max_drawdown_percent", "above", 10_000.0),),
            min_trades=1,
        )

        anchor_time = 1_700_000_000.0
        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 750.0  # 1000 (anchor) + 50 - 300
        fake._deals = [
            _raw_deal(fake, ticket=1, time=anchor_time, type=2, entry=0, profit=1_000.0),
            _raw_deal(
                fake, ticket=2, time=anchor_time + 10.0, type=0, entry=0, profit=0.0, position_id=10
            ),
            _raw_deal(
                fake,
                ticket=3,
                time=anchor_time + 20.0,
                type=1,
                entry=1,
                profit=50.0,
                position_id=10,
            ),
            _raw_deal(
                fake, ticket=4, time=anchor_time + 30.0, type=0, entry=0, profit=0.0, position_id=20
            ),
            _raw_deal(
                fake,
                ticket=5,
                time=anchor_time + 40.0,
                type=1,
                entry=1,
                profit=-300.0,
                position_id=20,
            ),
        ]

        result = run_audit(
            conn,
            _connected(fake),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            # AT the anchor's own timestamp, not strictly before it --
            # this is exactly the case the pre-fix `< window_start`
            # timestamp filter could never match.
            window_start_utc=_iso(anchor_time),
            window_end_utc=_iso(anchor_time + 100.0),
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict != VERDICT_BLOCKED
        assert result.comparison_json is not None
        comparison = json.loads(result.comparison_json)
        deviations = {d["name"]: d for d in comparison["deviations"]}
        max_dd_pct = deviations["max_drawdown_percent"]["current"]
        assert max_dd_pct is not None
        assert max_dd_pct == pytest.approx(300.0 / 1050.0 * 100.0)
        assert max_dd_pct != pytest.approx(600.0)


def _approve_nonzero_drawdown_baseline(conn: sqlite3.Connection, strategy, *, suffix: str) -> None:
    """Approve a baseline whose OWN `max_drawdown_percent` is a real,
    non-`None`/non-zero value (a win followed by a loss) -- required so
    a test gating on `max_drawdown_percent` reaches an EVALUATED
    PASS/FAIL verdict rather than BLOCKED on a `None` baseline
    deviation (mirrors `TestSinceInceptionWindowSeedsBalanceByPosition.
    _approve_drawdown_baseline`'s shape; duplicated here, not shared,
    to avoid touching that unrelated test class)."""
    backtest = BacktestRepository(conn).create(
        run_hash=f"round5_baseline_backtest_{suffix}",
        strategy_id=strategy.strategy_id,
        strategy_version=strategy.version,
        magic_number=strategy.magic_number,
        symbol="EURUSD",
        timeframe="M15",
        ingested_at_utc="2020-01-01T00:00:00Z",
        total_net_profit=-100.0,
        gross_profit=100.0,
        gross_loss=-200.0,
        total_trades=2,
    )
    DealRepository(conn).create_many(
        backtest.id,
        [
            {
                "seq": 0,
                "time_utc": "2019-01-01T00:00:00Z",
                "deal_ticket": 2001,
                "symbol": "EURUSD",
                "type": "buy",
                "direction": "in",
                "volume": 0.1,
                "price": 1.1,
                "order_ticket": 2101,
                "commission": 0.0,
                "swap": 0.0,
                "profit": 0.0,
                "balance": 1_000.0,
                "comment": None,
            },
            {
                "seq": 1,
                "time_utc": "2019-01-02T00:00:00Z",
                "deal_ticket": 2002,
                "symbol": "EURUSD",
                "type": "sell",
                "direction": "out",
                "volume": 0.1,
                "price": 1.2,
                "order_ticket": 2102,
                "commission": 0.0,
                "swap": 0.0,
                "profit": 100.0,
                "balance": 1_100.0,
                "comment": None,
            },
            {
                "seq": 2,
                "time_utc": "2019-01-03T00:00:00Z",
                "deal_ticket": 2003,
                "symbol": "EURUSD",
                "type": "buy",
                "direction": "in",
                "volume": 0.1,
                "price": 1.1,
                "order_ticket": 2103,
                "commission": 0.0,
                "swap": 0.0,
                "profit": 0.0,
                "balance": 1_100.0,
                "comment": None,
            },
            {
                "seq": 3,
                "time_utc": "2019-01-04T00:00:00Z",
                "deal_ticket": 2004,
                "symbol": "EURUSD",
                "type": "sell",
                "direction": "out",
                "volume": 0.1,
                "price": 1.0,
                "order_ticket": 2104,
                "commission": 0.0,
                "swap": 0.0,
                "profit": -200.0,
                "balance": 900.0,
                "comment": None,
            },
        ],
    )
    BaselineRepository(conn).approve(
        strategy_id=strategy.strategy_id,
        backtest_id=backtest.id,
        analytics_json="{}",
        created_at_utc="2020-06-01T00:00:00Z",
    )


class TestRound5CashFlowSeedSemanticsPins:
    """PIN tests, `jd-fix-round-5`: no behavior change -- these assert
    the CURRENT, INTENDED `_exclude_cash_flow_deals()`/`run_audit()`
    window-seed behavior documented in that function's own docstring
    (FIX-9, `jd-fix-round-4`): the seed is the absolute reconstructed
    balance immediately before the window's FIRST IN-WINDOW TRADING
    deal, by position. An in-window cash-flow deal landing BEFORE that
    first trade is therefore folded into the seed as starting capital
    (commensurable with the cash-flow-free backtest baseline); an
    in-window cash-flow deal AFTER the first trade is still excluded
    from the running sum (FIX-4's anti-masking property, unchanged)."""

    def test_all_cash_flow_window_blocks_fail_closed(self, conn: sqlite3.Connection) -> None:
        """A window whose in-window deals are ALL `type=='balance'` (no
        trading deals at all) must never crash and must never PASS/FAIL
        -- `_exclude_cash_flow_deals()` excludes every one of them,
        leaving zero analytics deals, so `compute_deal_analytics()`
        reports `trade_count=0`, which is below `min_trades=1` ->
        `evaluate_audit()`'s fail-closed `min_trades` gate persists
        BLOCKED."""
        _, candidate, package = _setup_approved_package(conn, suffix="round5_all_cash_flow")
        anchor_time = 1_700_000_000.0
        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 1_200.0  # 1000 (anchor) + 200 (in-window deposit)
        fake._deals = [
            # Anchor deposit, BEFORE the window -- required reconstruction
            # anchor, not itself an in-window deal.
            _raw_deal(fake, ticket=1, time=anchor_time, type=2, entry=0, profit=1_000.0),
            # The ONLY in-window deal: a cash-flow (balance) deposit, no
            # trading deals in-window at all.
            _raw_deal(fake, ticket=2, time=anchor_time + 60.0, type=2, entry=0, profit=200.0),
        ]

        result = run_audit(
            conn,
            _connected(fake),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_iso(anchor_time + 50.0),
            window_end_utc=_iso(anchor_time + 100.0),
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "trade_count" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_pre_first_trade_in_window_deposit_is_starting_capital(
        self, conn: sqlite3.Connection
    ) -> None:
        """A window opens, an in-window deposit lands BEFORE the first
        in-window trading deal, then a losing round-trip trade draws the
        balance down. The deposit is folded into the seed as starting
        capital (documented, intended -- FIX-9): seed = 1000 (anchor) +
        200 (pre-first-trade in-window deposit) = 1200. Trading deals:
        buy-open profit=0.0 -> balance 1200; sell-close profit=-300.0 ->
        balance 900. `max_drawdown` = peak(1200) - trough(900) = 300;
        `max_drawdown_percent` = 300 / 1200 * 100 = 25.0 -- computed by
        hand here to pin the deposit-inclusive seed, NOT the naive
        (pre-FIX-9) `1000`-seed alternative, which would instead yield
        300 / 1000 * 100 = 30.0 for the SAME deals."""
        strategy, candidate, package = _setup_approved_package(
            conn, suffix="round5_pre_trade_deposit", with_baseline=False
        )
        _approve_nonzero_drawdown_baseline(conn, strategy, suffix="round5_pre_trade_deposit")
        anchor_time = 1_700_000_000.0
        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 900.0  # 1000 (anchor) + 200 (deposit) + 0 - 300
        fake._deals = [
            _raw_deal(fake, ticket=1, time=anchor_time, type=2, entry=0, profit=1_000.0),
            # In-window deposit, BEFORE the first in-window trading deal.
            _raw_deal(
                fake, ticket=2, time=anchor_time + 60.0, type=2, entry=0, profit=200.0
            ),
            _raw_deal(
                fake,
                ticket=3,
                time=anchor_time + 70.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=10,
            ),
            _raw_deal(
                fake,
                ticket=4,
                time=anchor_time + 80.0,
                type=1,
                entry=1,
                profit=-300.0,
                position_id=10,
            ),
        ]
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("max_drawdown_percent", "above", 10_000.0),),
            min_trades=1,
        )

        result = run_audit(
            conn,
            _connected(fake),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_iso(anchor_time + 50.0),
            window_end_utc=_iso(anchor_time + 100.0),
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict != VERDICT_BLOCKED
        assert result.comparison_json is not None
        comparison = json.loads(result.comparison_json)
        deviations = {d["name"]: d for d in comparison["deviations"]}
        max_dd_pct = deviations["max_drawdown_percent"]["current"]
        assert max_dd_pct is not None
        assert max_dd_pct == pytest.approx(25.0)
        assert max_dd_pct != pytest.approx(30.0)
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestEndToEndFailVerdict:
    """Test gap (`jd-fix-round-1`, FIX-6): a runner-level test driving
    `run_audit()` all the way to a persisted `verdict='FAIL'` row
    (`blocked_reason` NULL, `comparison_json` NOT NULL), satisfying
    migration 009's CHECK constraints."""

    def test_breached_tolerance_persists_a_fail_row(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="fix6_fail")
        # baseline net_profit=100.0 (see _setup_approved_package); a
        # live sell_profit of 10.0 is a 90% adverse drop -- breaches
        # the default 50% max_adverse_pct tolerance.
        fake_mt5 = _sound_fake_mt5(sell_profit=10.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_FAIL
        assert result.blocked_reason is None
        assert result.comparison_json is not None
        json.loads(result.comparison_json)  # persisted comparison_json is valid JSON

        row = conn.execute(
            "SELECT verdict, blocked_reason, comparison_json FROM audit_results WHERE id = ?",
            (result.id,),
        ).fetchone()
        assert row[0] == "FAIL"
        assert row[1] is None
        assert row[2] is not None
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestFullHistoryReconstructionToNow:
    """Bugfix `jd-fix-round-2`: the balance-reconstruction cross-check
    fetches and reconstructs the FULL account history from epoch to
    NOW (never merely to `window_end_utc`), so `window_end_utc` may be
    ANY point in the past. Before this fix, `run_audit()` fetched only
    `epoch -> window_end_utc` yet cross-checked the reconstruction
    against the terminal's CURRENT `AccountInfo.balance` -- any account
    with activity after `window_end_utc` failed that precondition and
    the audit was ALWAYS BLOCKED, defeating the entire retrospective-
    audit use case."""

    def test_activity_after_window_end_yields_real_verdict_not_blocked(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fail-before/pass-after: a deposit AND a closed round-trip
        trade both landing strictly AFTER `_WINDOW_END` used to make
        this BLOCKED (partial reconstruction != current balance); now
        the full chain reconciles and a real verdict is produced."""
        _, candidate, package = _setup_approved_package(conn, suffix="fix2_post_activity")
        fake_mt5 = _with_date_aware_history(_sound_fake_mt5(sell_profit=100.0))
        # Post-window activity: a mid-history deposit, then another
        # closed round-trip trade -- both strictly AFTER `_WINDOW_END`
        # (1_700_000_300.0).
        fake_mt5._deals.append(
            _raw_deal(fake_mt5, ticket=10, time=1_700_000_400.0, type=2, entry=0, profit=500.0)
        )
        fake_mt5._deals.append(
            _raw_deal(
                fake_mt5,
                ticket=11,
                time=1_700_000_500.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=20,
            )
        )
        fake_mt5._deals.append(
            _raw_deal(
                fake_mt5,
                ticket=12,
                time=1_700_000_600.0,
                type=1,
                entry=1,
                profit=250.0,
                position_id=20,
            )
        )
        # Full chain: 1000 (anchor) + 100 (in-window sell) + 500 (post-
        # window deposit) + 250 (post-window sell) = 1850.0 -- the
        # CURRENT terminal balance a sound full reconstruction reaches.
        fake_mt5._account.balance = 1_850.0
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc=_iso(1_700_000_700.0),
        )

        assert result.verdict != VERDICT_BLOCKED
        assert result.verdict in (VERDICT_PASS, VERDICT_FAIL)
        # Only the two in-window trading deals (buy, sell) -- the post-
        # window deposit/trade are part of the reconstruction but NOT
        # the analytics window.
        assert result.deal_count == 2
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_broken_full_chain_still_blocks(self, conn: sqlite3.Connection) -> None:
        """The cross-check still catches a genuinely unsound full
        reconstruction: post-window activity is present, but the
        terminal's reported CURRENT balance does not match what the
        full (epoch -> now) chain reconstructs to -- e.g. a deal
        missing from the fetched history. Still fails closed to
        BLOCKED, exactly like before this fix."""
        _, candidate, package = _setup_approved_package(conn, suffix="fix2_broken_chain")
        fake_mt5 = _with_date_aware_history(_sound_fake_mt5(sell_profit=100.0))
        fake_mt5._deals.append(
            _raw_deal(fake_mt5, ticket=10, time=1_700_000_400.0, type=2, entry=0, profit=500.0)
        )
        fake_mt5._deals.append(
            _raw_deal(
                fake_mt5,
                ticket=11,
                time=1_700_000_500.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=20,
            )
        )
        fake_mt5._deals.append(
            _raw_deal(
                fake_mt5,
                ticket=12,
                time=1_700_000_600.0,
                type=1,
                entry=1,
                profit=250.0,
                position_id=20,
            )
        )
        # Sound full reconstruction reaches 1_850.0 (see the sibling
        # test above) -- but the terminal reports a balance that
        # implies a deal is missing from the fetched history (e.g. an
        # un-synced/dropped deal), so the full chain does NOT reconcile.
        fake_mt5._account.balance = 5_000.0
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc=_iso(1_700_000_700.0),
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "live-deal adaptation failed" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_reaudit_of_same_historical_window_stays_idempotent(
        self, conn: sqlite3.Connection
    ) -> None:
        """Idempotency is preserved across the fetch-to-now change: a
        re-audit of the SAME historical window, run AFTER more real-
        world activity has landed (a later `now_utc`, more post-window
        deals, a higher current balance), still returns the EXISTING
        row -- the window slice's own content, and therefore
        `audit_hash`, never changes."""
        _, candidate, package = _setup_approved_package(conn, suffix="fix2_idempotent")
        fake_mt5 = _with_date_aware_history(_sound_fake_mt5(sell_profit=100.0))
        fake_mt5._deals.append(
            _raw_deal(fake_mt5, ticket=10, time=1_700_000_400.0, type=2, entry=0, profit=500.0)
        )
        fake_mt5._account.balance = 1_600.0  # 1000 + 100 (window) + 500 (deposit)
        mt5_conn = _connected(fake_mt5)

        first = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc=_iso(1_700_000_500.0),
        )
        assert first.verdict != VERDICT_BLOCKED

        # More real-world time passes: another closed round-trip trade
        # lands, well after the window and after the first audit's
        # `now_utc` -- the account's CURRENT balance moves accordingly.
        fake_mt5._deals.append(
            _raw_deal(
                fake_mt5,
                ticket=11,
                time=1_700_000_600.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=20,
            )
        )
        fake_mt5._deals.append(
            _raw_deal(
                fake_mt5,
                ticket=12,
                time=1_700_000_700.0,
                type=1,
                entry=1,
                profit=300.0,
                position_id=20,
            )
        )
        fake_mt5._account.balance = 1_900.0  # 1_600 + 300

        second = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc=_iso(1_700_000_900.0),
        )

        assert second.id == first.id
        assert second.verdict == first.verdict
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


def _comparison(
    **overrides: tuple[float | int | None, float | int | None],
) -> BaselineComparison:
    """Build a `BaselineComparison` over every known metric, neutral
    finite defaults, overridden per-metric via
    `overrides={metric_name: (baseline, current)}` -- `jd-fix-round-10`
    tests only; mirrors `test_audit_criterion.py`'s own `_comparison()`
    helper so a precise non-finite/`None` deviation can be crafted
    without engineering arithmetic overflow through the full live
    analytics pipeline."""
    deviations = []
    for name in _METRIC_NAMES:
        if name in overrides:
            baseline, current = overrides[name]
        elif name == "trade_count":
            baseline, current = (10, 12)
        else:
            baseline, current = (100.0, 110.0)
        if baseline is None or current is None:
            delta_raw = None
            delta_pct = None
        else:
            delta_raw = float(current) - float(baseline)
            delta_pct = (delta_raw / float(baseline) * 100.0) if baseline != 0 else None
        deviations.append(
            MetricDeviation(
                name=name,
                baseline=baseline,
                current=current,
                delta_raw=delta_raw,
                delta_pct=delta_pct,
            )
        )
    return BaselineComparison(deviations=tuple(deviations))


def _patch_comparison(monkeypatch: pytest.MonkeyPatch, comparison: BaselineComparison) -> None:
    """Bypass `compare_run_to_active_baseline()`'s real computation
    (`jd-fix-round-10` tests only) so `run_audit()` runs end-to-end over
    the SAME sound `_sound_fake_mt5()` account fixture while the
    comparison payload itself is a precisely crafted
    `BaselineComparison` -- patches the name as bound into
    `rtb.audit.runner`'s own module namespace (`from rtb.analytics.
    baseline import compare_run_to_active_baseline`), mirroring
    `TestActiveBaselineResolvedOnce`'s own `monkeypatch.setattr(...)`
    pattern above."""

    def _fake_compare(**_kwargs: object) -> BaselineComparison:
        return comparison

    monkeypatch.setattr(runner_module, "compare_run_to_active_baseline", _fake_compare)


class TestNonFiniteComparisonBlocks:
    """`jd-fix-round-10`: a comparison payload containing a non-finite
    (NaN/inf) deviation -- on a gated OR a non-gated metric -- forces a
    persisted BLOCKED row with `comparison_json=None`, never a poisoned
    serialized payload (`json.dumps`'s default `allow_nan=True` would
    otherwise emit a non-standard `NaN`/`Infinity` token that 500s on
    every subsequent HTTP read via Starlette's `allow_nan=False`
    `JSONResponse`). See `rtb.audit.runner`'s inline comment for why
    this guard lives in the caller and not in
    `BaselineComparison.to_json()` (the reverted `jd-fix-round-9`, C9
    attempt)."""

    def test_non_finite_deviation_on_gated_metric_yields_blocked_with_no_comparison_json(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`net_profit` IS gated by `_NET_PROFIT_ONLY_CONFIG` --
        `evaluate_audit()` already returns BLOCKED for a non-finite
        `net_profit` deviation on its own; before this fix, that
        already-BLOCKED row still carried a poisoned `comparison_json`
        (a NaN serialized straight through)."""
        _, candidate, package = _setup_approved_package(conn, suffix="r10_gated_nan")
        comparison = _comparison(net_profit=(100.0, float("nan")))
        _patch_comparison(monkeypatch, comparison)
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.comparison_json is None
        assert result.blocked_reason is not None
        assert "net_profit" in result.blocked_reason
        # Discriminates the diagnosis-preservation branch specifically
        # (`runner.py`'s gated `if evaluation.verdict == VERDICT_BLOCKED
        # and evaluation.blocked_reason is not None` branch): the plain
        # `"net_profit" in result.blocked_reason` assertion above does
        # NOT pin this branch on its own, because "net_profit" also
        # appears in the shared, non-branch-specific prefix (the
        # `non_finite_metrics!r` tuple repr). Only this assertion proves
        # `evaluate_audit()`'s own pre-existing ungateable-metric
        # diagnosis text was concatenated onto the guard's message,
        # rather than silently dropped.
        assert "original gated-metric diagnosis" in result.blocked_reason
        original_diagnosis = result.blocked_reason.split(
            "original gated-metric diagnosis: ", 1
        )[1]
        assert "have an undefined or non-finite deviation" in original_diagnosis
        assert "cannot soundly gate" in original_diagnosis
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_non_finite_deviation_on_non_gated_metric_yields_blocked_with_no_comparison_json(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`gross_loss` is NOT one of `_NET_PROFIT_ONLY_CONFIG.tolerances`
        (only `net_profit` is gated) -- `evaluate_audit()` never
        inspects it, so before this fix a non-finite `gross_loss`
        deviation slipped straight through to a persisted PASS row with
        a poisoned `comparison_json`. This is the core regression this
        round closes."""
        assert all(t.metric != "gross_loss" for t in _NET_PROFIT_ONLY_CONFIG.tolerances)
        _, candidate, package = _setup_approved_package(conn, suffix="r10_ungated_inf")
        comparison = _comparison(gross_loss=(100.0, float("inf")))
        _patch_comparison(monkeypatch, comparison)
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.comparison_json is None
        assert result.blocked_reason is not None
        assert "gross_loss" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_identical_reaudit_of_non_finite_comparison_stays_idempotent(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`blocked_stage="non_finite_comparison"` is idempotent, same
        as every sibling BLOCKED stage: an identical re-audit returns
        the SAME row, never a second insert."""
        _, candidate, package = _setup_approved_package(conn, suffix="r10_idempotent")
        comparison = _comparison(net_profit=(100.0, float("nan")))
        _patch_comparison(monkeypatch, comparison)
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        first = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        second = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert first.verdict == VERDICT_BLOCKED
        assert second.verdict == VERDICT_BLOCKED
        assert first.id == second.id
        assert first.audit_hash == second.audit_hash
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestNonFiniteComparisonGuardIgnoresLegitimateNone:
    """False-positive guard, as important as the blocking cases above:
    a comparison whose deviations legitimately contain `None` (a zero
    baseline, or `profit_factor` with zero losses -- `MetricDeviation`'s
    own documented behavior) must still reach its normal, pre-existing
    verdict path. `None` is not non-finite.

    These are coverage tests for the false-positive guard, NOT
    regression tests: `_non_finite_metric_names()`'s own docstring
    enumerates several distinct legitimate-`None` shapes (a zero
    baseline, a `None` baseline, a `None` current, and degraded/unpaired
    duration metrics under `MetricDeviation`'s own documented
    behavior); each test below exercises one of those shapes to prove
    it is not mistakenly flagged -- they do not pin any prior bug."""

    def test_legitimate_none_deltas_from_a_zero_baseline_reach_the_normal_pass_path(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="r10_none_ok")
        # `gross_loss` has a 0.0 baseline -> `delta_pct` is legitimately
        # `None` (division-by-zero-baseline guard; see
        # `MetricDeviation`'s own docstring). NOT gated by
        # `_NET_PROFIT_ONLY_CONFIG` (only `net_profit` is), and
        # `net_profit` itself moved favorably (+10%, not adverse) --
        # `evaluate_audit()` should reach a plain PASS, untouched by
        # this round's guard.
        comparison = _comparison(gross_loss=(0.0, 50.0), net_profit=(100.0, 110.0))
        _patch_comparison(monkeypatch, comparison)
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_PASS
        assert result.comparison_json is not None
        parsed = json.loads(result.comparison_json)
        gross_loss_entry = next(
            d for d in parsed["deviations"] if d["name"] == "gross_loss"
        )
        assert gross_loss_entry["delta_pct"] is None
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_legitimate_none_baseline_and_current_with_all_none_deltas_reach_the_normal_pass_path(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Coverage test, not a regression test: a `None`
        `baseline`/`current` pair -- e.g. a duration metric under a
        degraded/unpaired run (`MetricDeviation`'s own docstring) --
        legitimately yields `delta_raw=None` AND `delta_pct=None` (both,
        not just `delta_pct`, unlike the zero-baseline case above).
        `_non_finite_metric_names()` must not flag it: `None` is
        explicitly excluded from every `is not None and not
        math.isfinite(value)` check. Not gated by
        `_NET_PROFIT_ONLY_CONFIG` (only `net_profit` is), and
        `net_profit` itself moved favorably -- `evaluate_audit()` should
        reach a plain PASS, untouched by this round's guard."""
        _, candidate, package = _setup_approved_package(conn, suffix="r10_none_baseline_current")
        comparison = _comparison(
            avg_trade_duration_seconds=(None, None), net_profit=(100.0, 110.0)
        )
        _patch_comparison(monkeypatch, comparison)
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_PASS
        assert result.comparison_json is not None
        parsed = json.loads(result.comparison_json)
        duration_entry = next(
            d for d in parsed["deviations"] if d["name"] == "avg_trade_duration_seconds"
        )
        assert duration_entry["baseline"] is None
        assert duration_entry["current"] is None
        assert duration_entry["delta_raw"] is None
        assert duration_entry["delta_pct"] is None
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestNormalAuditStillPersistsComparisonJson:
    """No-regression guard: a normal, all-finite audit still persists a
    non-`None` `comparison_json` -- this round's fail-closed guard must
    never fire on sound data."""

    def test_all_finite_audit_persists_non_none_comparison_json(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="r10_no_regression")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_PASS
        assert result.comparison_json is not None
        assert json.loads(result.comparison_json)["deviations"]
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestWindowOpeningLevelReachesTheDrawdownSeries:
    """Bugfix `audit-window-opening-balance`: the level a WINDOW opens at
    is carried by no deal row -- the first rebased deal's `balance` is
    already that level plus its own result -- so the running peak used to
    start one deal in, and a decline from the window's own opening level
    was reported as no drawdown at all.

    The shape that exposes it is the normal one for any "audit the last N
    days" request: the window's first in-window trading deal is the
    closing `out` of a position opened BEFORE the window, carrying that
    whole trade's loss. `run_audit()` already computed the opening level
    as `window_start_balance` for its rebase seed; it now also passes it
    to `compute_deal_analytics()`, which is what puts it in the series.

    This matters more than an inaccurate number: `max_drawdown_percent`
    is gated with `adverse="above"`, so understating it can only ever
    read as an IMPROVEMENT -- never a breach, never BLOCKED. The defect
    was fail-open on a gated metric.
    """

    def _fake_mt5_opening_mid_position(self) -> FakeMT5:
        """Anchor deposit and a position OPEN both before the window;
        that position's losing close, then a profitable round trip,
        inside it. Window opens at balance 1_000.0, the pre-window
        position closes -500.0, a round trip makes +300.0."""
        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 800.0
        fake._deals = [
            _raw_deal(fake, ticket=1, time=1_700_000_000.0, type=2, entry=0, profit=1_000.0),
            # Position opened BEFORE the window starts (1_700_000_050).
            _raw_deal(
                fake, ticket=2, time=1_700_000_010.0, type=0, entry=0,
                profit=0.0, position_id=10,
            ),
            # ...and closed INSIDE it, at a loss. This is the window's
            # first in-window trading deal.
            _raw_deal(
                fake, ticket=3, time=1_700_000_100.0, type=1, entry=1,
                profit=-500.0, position_id=10,
            ),
            _raw_deal(
                fake, ticket=4, time=1_700_000_150.0, type=0, entry=0,
                profit=0.0, position_id=20,
            ),
            _raw_deal(
                fake, ticket=5, time=1_700_000_200.0, type=1, entry=1,
                profit=300.0, position_id=20,
            ),
        ]
        return fake

    def test_a_decline_from_the_window_opening_level_is_measured(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, _package = _setup_approved_package(conn, suffix="open_level")
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("max_drawdown_percent", "above", 10_000.0),),
            min_trades=1,
        )

        result = run_audit(
            conn,
            _connected(self._fake_mt5_opening_mid_position()),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )

        # The verdict here is BLOCKED, and correctly so for a reason
        # unrelated to this fix: the backtest baseline's own
        # `max_drawdown_percent` is absent, so the deviation is
        # undefined and the gate fails closed. The comparison payload is
        # still produced, and the CURRENT value is what this test is
        # about -- the number the gate would have compared.
        payload = json.loads(result.comparison_json)
        current = None
        for deviation in payload["deviations"]:
            if deviation["name"] == "max_drawdown_percent":
                current = deviation["current"]
                break
        assert current is not None, "max_drawdown_percent absent from comparison payload"

        # Window opens at 1_000.0 and drops to 500.0: a 500.0 decline
        # from a 1_000.0 peak. Before this fix the series began at 500.0,
        # the peak never exceeded it, and this read 0.0 -- a real 50%
        # drawdown reported as none.
        assert current == pytest.approx(50.0)


class TestPreWindowPeakReachesTheDrawdownSeries:
    def test_window_drawdown_uses_the_relevant_pre_window_peak(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, _package = _setup_approved_package(conn, suffix="prior_peak")
        fake = FakeMT5()
        fake._account.trade_mode = 0
        fake._account.balance = 1_000.0
        fake._deals = [
            _raw_deal(fake, ticket=1, time=1_700_000_000.0, type=2, entry=0, profit=1_000.0),
            _raw_deal(
                fake, ticket=2, time=1_700_000_010.0, type=0, entry=0,
                profit=0.0, position_id=10,
            ),
            _raw_deal(
                fake, ticket=3, time=1_700_000_020.0, type=1, entry=1,
                profit=200.0, position_id=10,
            ),
            _raw_deal(
                fake, ticket=4, time=1_700_000_030.0, type=0, entry=0,
                profit=0.0, position_id=20,
            ),
            _raw_deal(
                fake, ticket=5, time=1_700_000_040.0, type=1, entry=1,
                profit=-200.0, position_id=20,
            ),
            # This position opens before the window and closes inside it.
            _raw_deal(
                fake, ticket=6, time=1_700_000_050.0, type=0, entry=0,
                profit=0.0, position_id=30,
            ),
            _raw_deal(
                fake, ticket=7, time=1_700_000_100.0, type=1, entry=1,
                profit=-100.0, position_id=30,
            ),
            _raw_deal(
                fake, ticket=8, time=1_700_000_150.0, type=0, entry=0,
                profit=0.0, position_id=40,
            ),
            _raw_deal(
                fake, ticket=9, time=1_700_000_200.0, type=1, entry=1,
                profit=100.0, position_id=40,
            ),
        ]

        result = run_audit(
            conn,
            _connected(fake),
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=AuditThresholdConfig(
                tolerances=(MetricTolerance("max_drawdown_percent", "above", 10_000.0),),
                min_trades=1,
            ),
            now_utc="2020-06-01T00:00:00Z",
        )

        payload = json.loads(result.comparison_json)
        current = next(
            deviation["current"]
            for deviation in payload["deviations"]
            if deviation["name"] == "max_drawdown_percent"
        )
        # Peak 1_200 occurs before the window. The window opens at
        # 1_000 and falls to 900, so the relevant decline is 300/1_200.
        assert current == pytest.approx(25.0)
