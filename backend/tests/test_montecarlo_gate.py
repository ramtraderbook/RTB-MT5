"""Tests for `rtb.campaign.montecarlo_gate` (Phase 5 PR2, change
`phase-5-monte-carlo-robustness`; signature and aggregate-consistency
guard hardened by change `gate-aggregate-trust-hardening`; evidence-
binding guard added by Judgment Day round-1 FIX 1, `fix/phase-5-jd-r1`).

Mandatory RED tests (Phase 6 of the tasks artifact, plus the user's
explicit PR2 launch instructions): written before
`rtb/campaign/montecarlo_gate.py` existed. At that point every test in
this file failed at collection
(`ModuleNotFoundError: No module named 'rtb.campaign.montecarlo_gate'`).
They now pass against the implementation. See this change's
`apply-progress` Engram artifact for the exact captured RED output.

Covers spec `campaign-state-machine` delta, requirement "Monte Carlo
Gate Applies a Configurable Pass Criterion" -- the gate drives the
`SENSITIVITY_PASSED -> MONTE_CARLO_PASSED | CANDIDATE_REJECTED` edge
directly (Judgment Day atomicity fix: no longer via
`rtb.campaign.machine.transition()`, which would force the write into
two separate SQLite transactions); no new states/edges; OOS write-once
lock and structural state-binding triggers from Phase 4/4b are entirely
untouched; the WHOLE write sequence -- candidate state, the FAIL-only
campaign rejection, the `monte_carlo_results` evidence row, and every
`transition_log` audit append -- is ONE atomic `with transaction(conn):`
block, so a mid-write failure rolls back all of it together and the
gate is safely retryable afterward; the gate fails loud (RuntimeError)
if invoked while `conn` is already inside an open transaction,
mirroring `rtb.campaign.limits.enforce_campaign_limits()`'s own guard.

Change `gate-aggregate-trust-hardening` (PR3) additionally REQUIRES
`series`/`config` on every `evaluate_monte_carlo_gate()` call --
`_validate_monte_carlo_aggregates()` re-runs `run_monte_carlo(series,
config)` and rejects with `AggregateMismatchError` if the caller-
supplied `MonteCarloResult` does not match the re-run exactly. Every
`_make_result()` fixture in this file is therefore GENUINE
`run_monte_carlo()` output (never hand-built) -- see
`TestAggregateConsistencyGuard` for the guard's own dedicated coverage,
and `_series()`/`_config()` below for the shared honest fixture inputs
every other test class in this file also threads through.

Judgment Day round-1 FIX 1 (`_validate_monte_carlo_evidence()`) ADDS a
requirement every test in this file must now satisfy: `series`/
`real_max_drawdown`/`backtest_id` must be bound to the candidate's own
persisted `oos_results` row and its real backtest. `_make_candidate_at_
sensitivity_passed()` therefore seeds a REAL `backtests` row + matching
`deals` rows whose `extract_pnl_series()` output reproduces `_series()`
exactly (see `_mc_deals_for_series()`), sets `backtests.max_drawdown` to
the exact `real_max_drawdown` value the calling test is about to use,
and seeds `oos_results.backtest_id` with that real backtest id (never
NULL). `TestEvidenceBindingGuard` below is this fix's own dedicated
coverage: a fabricated `real_max_drawdown`, an unbound `series`, or a
`backtest_id` belonging to a different candidate are each independently
rejected with `MonteCarloEvidenceError`, before any mutation.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from typing import Any

import pytest

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignLimitExceededError,
    CandidateOwnershipError,
    MonteCarloEvidenceError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.montecarlo_gate import (
    default_monte_carlo_criterion,
    evaluate_monte_carlo_gate,
    monte_carlo_criterion_with_ruin_ceiling,
)
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign.states import CandidateState
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.input import PnLSeries
from rtb.robustness.models import MonteCarloResult
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.repositories import BacktestRepository, DealRepository, StrategyRepository
from rtb.walkforward.config import WalkForwardConfig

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


def _series() -> PnLSeries:
    """30 paired-trade net P&L values (15 losses of -100.0, 15 gains of
    90.0), deterministic and reused by every test in this file -- so
    every genuine `run_monte_carlo()` re-run inside the gate's own
    aggregate-consistency guard is byte-identical to this fixture's own
    honest computation. `_mc_deals_for_series()` below produces the REAL
    `deals` rows whose `extract_pnl_series()` reproduces this exact
    series (FIX 1 evidence binding)."""
    return PnLSeries(net_pnl=tuple([-100.0] * 15 + [90.0] * 15), starting_balance=10000.0)


def _config(**overrides: Any) -> MonteCarloConfig:
    """A `MonteCarloConfig` with a FIXED explicit `seed` (a literal is
    sufficient for deterministic replay across every test in this file
    -- no need to derive one via `rtb.robustness.input.derive_seed()`)
    and `ruin_threshold_pct=90.0` (rather than the engine's `50.0`
    default) so `_series()`'s genuine `run_monte_carlo()` output has a
    non-trivial, non-zero `risk_of_ruin` -- needed by
    `TestGateReject`'s ruin-ceiling tests, which must exercise a real
    `risk_of_ruin > 0` to prove the ceiling criterion actually rejects
    something the default criterion would pass."""
    params: dict[str, Any] = {
        "n_simulations": 500,
        "seed": 20260720,
        "ruin_threshold_pct": 90.0,
    }
    params.update(overrides)
    return MonteCarloConfig(**params)


def _make_result(
    *, series: PnLSeries | None = None, config: MonteCarloConfig | None = None
) -> MonteCarloResult:
    """The HONEST `MonteCarloResult` fixture -- genuine
    `run_monte_carlo(series, config)` output, never hand-built (change
    `gate-aggregate-trust-hardening`: the gate's own aggregate-
    consistency guard now re-runs the engine and rejects any hand-built
    result that disagrees with it)."""
    return run_monte_carlo(series if series is not None else _series(), config or _config())


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_mc", seed_config: bool = True
):
    campaign = CampaignRepository(conn).create(
        campaign_id=campaign_id,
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
    if seed_config:
        _seed_robustness_config(conn, campaign)
    return campaign


def _seed_robustness_config(conn: sqlite3.Connection, campaign) -> None:
    """Seeds `campaign`'s canonical robustness config row (Judgment Day
    round-1 "Residual A" closure) with the SAME `MonteCarloConfig`
    `_config()` builds by default -- every real `evaluate_monte_carlo_
    gate()` call in this file passes `config=_config()` (or a config
    that differs only in `seed`, which the canonical Monte-Carlo
    serialization normalizes away), so seeding this campaign's canonical
    `monte_carlo_json` with the SAME default here makes the gate's new
    config-binding guard a no-op for every EXISTING test in this file --
    `TestConfigBindingGuard` below is this fix's own dedicated coverage
    of a genuinely MISMATCHED config. `walk_forward_json`/
    `sensitivity_json`/`optimization_json` use arbitrary but fixed
    configs -- no test in this file exercises those gates' own
    (separate) config-binding surfaces, so their exact values are inert
    here beyond satisfying the NOT NULL columns."""
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json=canonical_config_json(WalkForwardConfig()),
        sensitivity_json=canonical_config_json(
            SensitivityConfig(perturbations=(ParameterPerturbation(name="period", step=1),))
        ),
        monte_carlo_json=canonical_monte_carlo_json(_config()),
        optimization_json=canonical_config_json(
            OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
        ),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )


def _stable_magic(name: str) -> int:
    """Deterministic per-`name` magic-number offset, stable across
    processes -- unlike the builtin `hash()`, which is `PYTHONHASHSEED`-
    salted and therefore NOT reproducible across processes (mirrors
    `rtb.robustness.input.derive_seed()`'s own `hashlib.sha256`-based
    derivation, and `test_orchestrator_driver.py`'s helper of the same
    name/shape)."""
    digest = hashlib.sha256(name.encode()).digest()
    return int.from_bytes(digest[:4], byteorder="big") % 90_000 + 900_000


def _mc_deal(
    *, seq: int, type: str, direction: str | None, profit: float = 0.0  # noqa: A002
) -> dict[str, object]:
    return {
        "seq": seq,
        "time_utc": "2020-05-01T00:00:00",
        "deal_ticket": 1000 + seq,
        "symbol": "EURUSD",
        "type": type,
        "direction": direction,
        "volume": 1.0,
        "price": 1.1000,
        "order_ticket": 2000 + seq,
        "commission": 0.0,
        "swap": 0.0,
        "profit": profit,
        "balance": None,
        "comment": "",
    }


def _mc_deals_for_series() -> list[dict[str, object]]:
    """30 round-trip (buy-in/sell-out) deals that pair, via
    `rtb.analytics.pairing.pair_deals()`, into EXACTLY `_series()`'s own
    `net_pnl` sequence -- 15 trades of -100.0 (in `seq` order), then 15
    of +90.0. `commission`/`swap` are 0.0 so each trade's net P&L equals
    its `profit` exactly. No leading `type='balance'` deal -- `rtb.
    robustness.input._resolve_starting_balance()` therefore falls back
    to `config.starting_balance` (the `MonteCarloConfig` default,
    `10000.0`), matching `_series()`'s own `starting_balance=10000.0`
    exactly (`_config()` never overrides `starting_balance`)."""
    deals: list[dict[str, object]] = []
    seq = 0
    for profit in [-100.0] * 15 + [90.0] * 15:
        deals.append(_mc_deal(seq=seq, type="buy", direction="in"))
        seq += 1
        deals.append(_mc_deal(seq=seq, type="sell", direction="out", profit=profit))
        seq += 1
    return deals


def _make_candidate_at_sensitivity_passed(
    conn: sqlite3.Connection,
    campaign_row_id: int,
    *,
    candidate_id: str,
    real_max_drawdown: float,
    deals: list[dict[str, object]] | None = None,
) -> tuple[Candidate, int]:
    """Correctly-staged raw staircase (change
    `state-machine-structural-hardening`): force-construct a candidate
    directly AT `SENSITIVITY_PASSED` -- mirrors
    `test_campaign_machine.py`'s `_make_candidate` helper: insert at the
    legitimate `IDEA` state, force `OPTIMIZED`, seed the same-campaign
    `passed=1` `oos_results` row the migration-002
    `candidates_oos_passed_requires_passed_result` trigger requires for
    every post-OOS state, advance to `OUT_OF_SAMPLE_PASSED`, insert a
    `passed=1` `walk_forward_results` row and advance to
    `WALK_FORWARD_PASSED`, THEN insert a `passed=1` `sensitivity_
    results` row BEFORE the final UPDATE to `SENSITIVITY_PASSED` --
    migration 008's INSERT-origin triggers on `walk_forward_results`/
    `sensitivity_results` require the candidate to be in each table's
    own exact prior state at insert time, and the matching
    evidence-required UPDATE triggers require each row to already exist
    before the candidate reaches its PASSED state.

    FIX 1 (Judgment Day round-1): registers a REAL `strategies` row and
    a REAL `backtests` row + 30 matching `deals` (`_mc_deals_for_series()`)
    whose `extract_pnl_series()` output reproduces `_series()` exactly,
    sets `backtests.max_drawdown = real_max_drawdown` (the EXACT value
    the calling test is about to pass as `evaluate_monte_carlo_gate()`'s
    own `real_max_drawdown` argument -- `_validate_monte_carlo_evidence()`
    requires exact float equality against this persisted column), and
    seeds `oos_results.backtest_id` with that real backtest id (never
    `NULL`, unlike the pre-FIX-1 fixture). Returns `(candidate,
    backtest_id)`."""
    strategy = StrategyRepository(conn).register(
        strategy_id=f"strat_{candidate_id}",
        version=1,
        magic_number=_stable_magic(candidate_id),
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    backtest = BacktestRepository(conn).create(
        run_hash=f"hash_{candidate_id}",
        strategy_id=strategy.strategy_id,
        strategy_version=strategy.version,
        magic_number=strategy.magic_number,
        symbol="EURUSD",
        timeframe="M15",
        ingested_at_utc="2020-01-01T00:00:00Z",
        total_net_profit=-100.0 * 15 + 90.0 * 15,
        gross_profit=90.0 * 15,
        gross_loss=-100.0 * 15,
        total_trades=30,
        max_drawdown=real_max_drawdown,
    )
    DealRepository(conn).create_many(
        backtest.id, _mc_deals_for_series() if deals is None else deals
    )

    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    CandidateBacktestRepository(conn).record(
        candidate_id=candidate.id,
        stage="sensitivity:0",
        backtest_id=backtest.id,
        recorded_at_utc="2020-01-01T00:00:00Z",
        inputs_json="{}",
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2021-01-01",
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
        "metrics_json, recorded_at_utc) VALUES (?, ?, ?, 1, '{}', '2020-01-01T00:00:00Z')",
        (campaign_row_id, candidate.id, backtest.id),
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
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id,
        base_params_json="{}",
        grid_points_json='[{"index":0,"param_name":null,"offset":0,"params":{}}]',
        grid_metrics_json=json.dumps(
            [{
                "index": 0, "param_name": None, "offset": 0,
                "net_profit": backtest.total_net_profit,
                "profit_factor": backtest.profit_factor,
                "expected_payoff": backtest.expected_payoff,
                "total_trades": backtest.total_trades,
                "max_drawdown": backtest.max_drawdown,
                "max_drawdown_percent": backtest.max_drawdown_percent,
                "backtest_id": backtest.id,
            }],
            separators=(",", ":"),
        ),
        robust_point_fraction=1.0,
        baseline_net_profit=backtest.total_net_profit,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2021-01-01",
        passed=True,
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id), backtest.id


class _FailAfterSQLProxy:
    """Duck-typed proxy around a real `sqlite3.Connection` (mirrors
    `test_storage_transaction_atomicity.py`'s helper of the same shape).
    After the first `execute()` call whose SQL text contains
    `fail_after_substring` (that statement is allowed to run for real
    first), raises `RuntimeError` -- simulating a crash immediately after
    that statement lands, before the caller's next statement runs."""

    def __init__(self, real_conn: sqlite3.Connection, *, fail_after_substring: str) -> None:
        self._real = real_conn
        self._fail_after_substring = fail_after_substring
        self._triggered = False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        cursor = self._real.execute(sql, params)
        if not self._triggered and self._fail_after_substring in sql:
            self._triggered = True
            raise RuntimeError(f"simulated failure after: {self._fail_after_substring!r}")
        return cursor

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class _NoSQLProxy:
    """Duck-typed proxy that raises `AssertionError` on the FIRST
    `execute()` call -- proves a guard raises before ANY SQL statement
    runs against `conn` (mirrors `test_walk_forward_gate.py`'s helper
    of the same shape). Only usable for guards that are PURE (no DB
    reads at all) -- see `_NoMutationSQLProxy` below for the FIX-1
    evidence-binding guard, which DOES read (but never writes)."""

    def __init__(self, real_conn: sqlite3.Connection) -> None:
        self._real = real_conn

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        raise AssertionError(
            f"aggregate-consistency guard executed SQL before raising: {sql!r}"
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class _NoMutationSQLProxy:
    """Duck-typed proxy that allows read-only `SELECT` statements to
    run for real (needed by the FIX-1 evidence-binding guard, which
    reads `oos_results`/`backtests`/`deals` BEFORE the aggregate guard
    runs), but raises `AssertionError` on any mutating statement
    (`INSERT`/`UPDATE`/`DELETE`) -- proves a guard rejects a tampered
    result before any WRITE ever reaches `conn`, even though the
    evidence-binding guard's own reads are expected and allowed."""

    def __init__(self, real_conn: sqlite3.Connection) -> None:
        self._real = real_conn

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        stripped = sql.lstrip().upper()
        if stripped.startswith(("INSERT", "UPDATE", "DELETE")):
            raise AssertionError(f"guard executed a MUTATING statement before raising: {sql!r}")
        return self._real.execute(sql, params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class TestGatePass:
    """Task 6.1: real max-DD <= MC p90, no override -> transition() to
    MONTE_CARLO_PASSED, atomic, audit row."""

    def test_real_dd_within_p90_passes_to_monte_carlo_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_pass", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value
        reloaded = CandidateRepository(conn).get("cand_pass")
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1
        assert candidate_logs[0].from_state == CandidateState.SENSITIVITY_PASSED.value
        assert candidate_logs[0].to_state == CandidateState.MONTE_CARLO_PASSED.value

        mc_row = MonteCarloResultRepository(conn).get(candidate.id)
        assert mc_row is not None
        assert mc_row.passed is True
        assert mc_row.real_max_drawdown == real_dd

        # Campaign untouched -- only a candidate-level pass, no campaign
        # side effect (spec: only post-OOS FAILURES reject the campaign).
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"

    def test_real_dd_exactly_at_p90_boundary_passes(self, conn: sqlite3.Connection) -> None:
        """Boundary: `<=`, not `<` -- exactly at p90 still passes."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_boundary")
        result = _make_result()
        real_dd = result.dd_p90
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_boundary", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateReject:
    """Task 6.2: real max-DD > MC p90 -> CANDIDATE_REJECTED +
    CAMPAIGN_REJECTED, atomic + audit row (spec `campaign-state-machine`
    delta, "Post-OOS-Touch Failures Reject the Campaign")."""

    def test_real_dd_exceeds_p90_rejects_candidate_and_campaign(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_reject")
        result = _make_result()
        real_dd = result.dd_p90 + 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_reject", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_candidate = CandidateRepository(conn).get("cand_reject")
        assert reloaded_candidate.state == CandidateState.CANDIDATE_REJECTED.value

        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        campaign_level_logs = [log for log in logs if log.candidate_id is None]
        assert len(candidate_logs) == 1
        assert candidate_logs[0].to_state == CandidateState.CANDIDATE_REJECTED.value
        assert len(campaign_level_logs) == 1
        assert campaign_level_logs[0].to_state == "CAMPAIGN_REJECTED"

        mc_row = MonteCarloResultRepository(conn).get(candidate.id)
        assert mc_row is not None
        assert mc_row.passed is False
        assert mc_row.real_max_drawdown == real_dd

    def test_ruin_ceiling_exceeded_rejects_when_configured(self, conn: sqlite3.Connection) -> None:
        """Task 6.3: optional configured risk-of-ruin ceiling exceeded ->
        CANDIDATE_REJECTED -- off unless configured (the default
        criterion never looks at `risk_of_ruin` at all). `_config()`'s
        `ruin_threshold_pct=90.0` gives `_series()`'s genuine
        `run_monte_carlo()` output a non-trivial `risk_of_ruin > 0`; the
        configured ceiling here is set BELOW that genuine value."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_ruin")
        # Real max-DD is comfortably WITHIN dd_p90 -- would PASS under the
        # default criterion -- but risk_of_ruin exceeds the configured
        # ceiling, so the ruin-aware criterion must still reject.
        result = _make_result()
        assert result.risk_of_ruin > 0.0
        ceiling = result.risk_of_ruin / 2.0
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_ruin", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            criterion=monte_carlo_criterion_with_ruin_ceiling(ceiling),
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.CANDIDATE_REJECTED.value

    def test_ruin_ceiling_off_by_default_same_result_passes_under_default_criterion(
        self, conn: sqlite3.Connection
    ) -> None:
        """The exact same `result`/`real_max_drawdown` pair that the ruin
        ceiling rejects above PASSES under the default criterion -- proves
        the ceiling is OFF unless the caller explicitly opts in."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_ruin_off")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_ruin_off", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateDeterministic:
    """Task 6.4: same inputs evaluated twice -> identical outcome
    (pure, deterministic, per-campaign-configurable criterion)."""

    def test_default_criterion_is_pure_and_repeatable(self) -> None:
        result = _make_result()
        outcomes = {default_monte_carlo_criterion(result, result.dd_p90 - 200.0) for _ in range(5)}
        assert outcomes == {True}
        outcomes_fail = {
            default_monte_carlo_criterion(result, result.dd_p90 + 200.0) for _ in range(5)
        }
        assert outcomes_fail == {False}

    def test_ruin_criterion_is_pure_and_repeatable(self) -> None:
        result = _make_result()
        assert result.risk_of_ruin > 0.0
        criterion = monte_carlo_criterion_with_ruin_ceiling(result.risk_of_ruin * 2.0)
        outcomes = {criterion(result, result.dd_p90 - 200.0) for _ in range(5)}
        assert outcomes == {True}

    def test_two_campaigns_different_criteria_same_result_diverge_independently(
        self, conn: sqlite3.Connection
    ) -> None:
        """Two campaigns configure different criteria; the SAME
        `MonteCarloResult`/`real_max_drawdown` pair yields a DIFFERENT
        outcome for each, and each evaluation is independently
        deterministic."""
        campaign_default = _make_campaign(conn, campaign_id="camp_mc_det_default")
        campaign_strict = _make_campaign(conn, campaign_id="camp_mc_det_strict")
        result = _make_result()
        assert result.risk_of_ruin > 0.0
        strict_ceiling = result.risk_of_ruin / 2.0
        real_dd = result.dd_p90 - 1.0
        candidate_default, backtest_id_default = _make_candidate_at_sensitivity_passed(
            conn, campaign_default.id, candidate_id="cand_det_default", real_max_drawdown=real_dd
        )
        candidate_strict, backtest_id_strict = _make_candidate_at_sensitivity_passed(
            conn, campaign_strict.id, candidate_id="cand_det_strict", real_max_drawdown=real_dd
        )

        outcome_default = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign_default,
            candidate=candidate_default,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id_default,
        )
        outcome_strict = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign_strict,
            candidate=candidate_strict,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            criterion=monte_carlo_criterion_with_ruin_ceiling(strict_ceiling),
            backtest_id=backtest_id_strict,
        )

        assert outcome_default.state == CandidateState.MONTE_CARLO_PASSED.value
        assert outcome_strict.state == CandidateState.CANDIDATE_REJECTED.value


class TestOOSLockAndStateBindingPreserved:
    """Task 6.5: the gate introduces no new states/edges; write-once
    `oos_results` immutability and the migration-002/003 structural
    triggers are entirely unaffected -- the gate's candidate-state
    `UPDATE` is a plain `UPDATE candidates SET state = ?`, so migration
    002's `candidates_oos_passed_requires_passed_result` BEFORE UPDATE
    trigger still gates entry into `MONTE_CARLO_PASSED` exactly as it
    would if `rtb.campaign.machine.transition()` had issued the same
    UPDATE."""

    def test_gate_reuses_transition_and_does_not_touch_oos_results(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_oos_lock")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_oos_lock", real_max_drawdown=real_dd
        )
        oos_count_before = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]

        evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        oos_count_after = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert oos_count_after == oos_count_before

        # The write-once triggers still hold -- a raw UPDATE/DELETE of the
        # existing oos_results row is still refused after the gate ran.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE oos_results SET passed = 0 WHERE candidate_id = ?", (candidate.id,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM oos_results WHERE candidate_id = ?", (candidate.id,))

    def test_candidate_without_passing_oos_row_cannot_reach_monte_carlo_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        """Invariant: migration 002's
        `candidates_oos_passed_requires_passed_result` trigger fires on
        the raw `UPDATE candidates SET state = 'MONTE_CARLO_PASSED'`
        regardless of caller -- the exact statement shape the gate itself
        issues -- so a candidate with no same-campaign `passed = 1`
        `oos_results` row can never reach `MONTE_CARLO_PASSED`, whether
        through the gate or any other raw SQL. (A candidate cannot even
        legitimately reach `SENSITIVITY_PASSED` without that row already
        existing -- this same trigger also gates every other post-OOS
        state -- so this is the trigger firing at the earliest point a
        test can construct: straight from a fresh, OOS-untouched
        candidate.)"""
        campaign = _make_campaign(conn, campaign_id="camp_mc_no_oos_row")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_no_oos_row",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?",
                (candidate.id,),
            )

    def test_candidate_at_idea_with_no_oos_binding_is_refused_by_evidence_guard(
        self, conn: sqlite3.Connection
    ) -> None:
        """No new edge is introduced: a candidate NOT at
        `SENSITIVITY_PASSED` (e.g. still `IDEA`) is refused BEFORE any
        write. FIX 1 update: a fresh `IDEA` candidate has no bound OOS
        evidence at all, so it is now caught by the (earlier-running)
        `MonteCarloEvidenceError` evidence-binding guard rather than
        reaching the transaction-block state guard -- see
        `test_candidate_bound_but_not_at_sensitivity_passed_is_refused_
        no_mutation` below for the state guard's own dedicated
        coverage (a candidate WITH real OOS evidence, but still short
        of `SENSITIVITY_PASSED`)."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_wrong_state")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_wrong_state",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        result = _make_result()

        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=result.dd_p90 - 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wrong_state")
        assert reloaded.state == "IDEA"
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_candidate_bound_but_not_at_sensitivity_passed_is_refused_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        """The transaction-block state guard's own dedicated coverage
        (FIX 1 update): a candidate WITH real, FIX-1-bound OOS evidence
        (clears the evidence-binding guard cleanly) but still only
        `OUT_OF_SAMPLE_PASSED` (never advanced through walk-forward/
        sensitivity) is refused by the state guard INSIDE the atomic
        transaction block -- `MonteCarloEvidenceError`, no mutation."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_wrong_state_bound")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        strategy = StrategyRepository(conn).register(
            strategy_id="strat_cand_wrong_state_bound",
            version=1,
            magic_number=_stable_magic("cand_wrong_state_bound"),
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        backtest = BacktestRepository(conn).create(
            run_hash="hash_cand_wrong_state_bound",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=-100.0 * 15 + 90.0 * 15,
            gross_profit=90.0 * 15,
            gross_loss=-100.0 * 15,
            total_trades=30,
            max_drawdown=real_dd,
        )
        DealRepository(conn).create_many(backtest.id, _mc_deals_for_series())
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_wrong_state_bound",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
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
            "metrics_json, recorded_at_utc) VALUES (?, ?, ?, 1, '{}', '2020-01-01T00:00:00Z')",
            (campaign.id, candidate.id, backtest.id),
        )
        conn.execute(
            "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
        candidate = CandidateRepository(conn).get("cand_wrong_state_bound")

        with pytest.raises(MonteCarloEvidenceError, match="sensitivity result"):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest.id,
            )

        reloaded = CandidateRepository(conn).get("cand_wrong_state_bound")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestGateAtomicity:
    """Judgment Day atomicity fix: the WHOLE write sequence -- candidate
    state, the FAIL-only campaign rejection, the `monte_carlo_results`
    evidence row, and every `transition_log` audit append -- is ONE
    atomic `with transaction(conn):` block. A mid-write failure at ANY
    point rolls back ALL of it together (candidate state, campaign
    state, evidence row, audit rows), never leaving the candidate
    durably transitioned with no matching campaign/evidence state, and
    the gate is safely retryable afterward on the same, still-
    `SENSITIVITY_PASSED` candidate."""

    def test_failure_after_candidate_update_rolls_back_everything_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        """A failure immediately after the candidate `UPDATE` (which ran
        for real, uncommitted) -- before the candidate's own
        `transition_log` append, the campaign rejection, or the
        Monte-Carlo result insert ever run -- rolls back the candidate
        UPDATE too. All of {candidate state, campaign state, evidence
        row, audit rows} come back exactly as they started, and a retry
        of the SAME candidate afterward succeeds."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_atomic_1")
        result = _make_result()
        real_dd = result.dd_p90 + 1.0  # would REJECT -- exercises the more complex path
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_atomic_1", real_max_drawdown=real_dd
        )
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE candidates SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_atomic_1")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        # Recoverability: a retry for the SAME candidate, after the
        # transient failure clears, succeeds -- the gate is safely
        # retryable, exactly what atomic rollback is for.
        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
            backtest_id=backtest_id,
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_after_retry = CandidateRepository(conn).get("cand_atomic_1")
        assert reloaded_after_retry.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_campaign_after_retry = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign_after_retry.state == "CAMPAIGN_REJECTED"
        assert MonteCarloResultRepository(conn).get(candidate.id) is not None

    def test_failure_after_campaign_reject_rolls_back_candidate_too_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        """A failure after the campaign-rejection `UPDATE` (which ran for
        real, uncommitted) -- on the REJECT path, AFTER the candidate's
        own `UPDATE` and `transition_log` append already ran for real,
        uncommitted, earlier in the SAME transaction -- rolls back
        EVERYTHING in this call together: the candidate `UPDATE` that ran
        earlier is undone too, not just the campaign `UPDATE`. This is
        the exact residual-state gap the pre-fix two-transaction design
        left open (candidate durably `CANDIDATE_REJECTED` with the
        campaign still `ACTIVE` and no evidence row, unrecoverable
        because the entry guard then refused any retry) -- the fix makes
        it impossible: the candidate is provably back at
        `SENSITIVITY_PASSED`, the campaign back at `ACTIVE`, no orphaned
        evidence row, no orphaned audit row of any kind, and retrying the
        SAME candidate afterward succeeds cleanly."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_atomic_2")
        result = _make_result()
        real_dd = result.dd_p90 + 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_atomic_2", real_max_drawdown=real_dd
        )
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE campaigns SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        assert conn.in_transaction is False
        # The candidate UPDATE that ran earlier in this SAME transaction
        # is rolled back too -- still SENSITIVITY_PASSED, not orphaned as
        # CANDIDATE_REJECTED with no matching campaign/evidence state.
        reloaded_candidate = CandidateRepository(conn).get("cand_atomic_2")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        # Campaign rejection rolled back -- still ACTIVE.
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        # No orphaned Monte-Carlo result row.
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        # No orphaned audit rows at all -- neither the candidate-level
        # transition nor the campaign-level rejection.
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        # Recoverability: guard 2 (SENSITIVITY_PASSED) does NOT refuse a
        # retry -- the candidate never left that state -- and the retry
        # succeeds cleanly.
        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
            backtest_id=backtest_id,
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_campaign_after_retry = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign_after_retry.state == "CAMPAIGN_REJECTED"
        assert MonteCarloResultRepository(conn).get(candidate.id) is not None
        logs_after_retry = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        campaign_level_logs = [log for log in logs_after_retry if log.candidate_id is None]
        assert len(campaign_level_logs) == 1

    def test_failure_inside_pass_path_result_insert_rolls_back_candidate_too(
        self, conn: sqlite3.Connection
    ) -> None:
        """The PASS path shares the same single-transaction block: a
        failure inside the `monte_carlo_results` INSERT (on the PASS
        path, no campaign-rejection step involved) rolls back the
        candidate `UPDATE` and its `transition_log` append too -- no
        candidate durably `MONTE_CARLO_PASSED` with no evidence row."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_atomic_3")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0  # would PASS
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_atomic_3", real_max_drawdown=real_dd
        )
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="INSERT INTO monte_carlo_results")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_atomic_3")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
            backtest_id=backtest_id,
        )
        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateFailsLoudInsideOpenTransaction:
    """Task 6.6: `evaluate_monte_carlo_gate()` raises `RuntimeError`,
    fail-loud, before touching anything, if `conn` is already inside an
    open transaction -- mirrors
    `rtb.campaign.limits.enforce_campaign_limits()`'s own guard."""

    def test_raises_runtime_error_when_conn_already_in_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_nested_guard")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_nested_guard", real_max_drawdown=real_dd
        )

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                evaluate_monte_carlo_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=result,
                    real_max_drawdown=real_dd,
                    series=_series(),
                    config=_config(),
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                    backtest_id=backtest_id,
                )

        # No mutation at all -- the guard fired before touching `conn`.
        reloaded = CandidateRepository(conn).get("cand_nested_guard")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_in_transaction_guard_runs_before_evidence_guard_even_with_tampered_result(
        self, conn: sqlite3.Connection
    ) -> None:
        """Cheap-before-expensive ordering: the O(1) `conn.in_transaction`
        check runs BEFORE the FIX-1 evidence-binding guard AND BEFORE
        `_validate_monte_carlo_aggregates()`'s full Monte-Carlo re-run.
        Proven here with a TAMPERED result (which the aggregate guard
        would otherwise reject) supplied inside an open transaction: the
        raised error is `RuntimeError` (the cheap guard), never
        `AggregateMismatchError`/`MonteCarloEvidenceError` (the more
        expensive guards) -- if either of those ran first, a different
        error type would be raised instead, since neither even reaches
        the `in_transaction` check."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_reorder_guard")
        honest = _make_result()
        real_dd = honest.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_reorder_guard", real_max_drawdown=real_dd
        )
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                evaluate_monte_carlo_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=tampered,
                    real_max_drawdown=real_dd,
                    series=_series(),
                    config=_config(),
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                    backtest_id=backtest_id,
                )

        reloaded = CandidateRepository(conn).get("cand_mc_reorder_guard")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_standalone_call_outside_any_transaction_still_works(
        self, conn: sqlite3.Connection
    ) -> None:
        """Sanity check: a normal, standalone call (the only legitimate
        way to call this function) still works -- the guard only fires
        when nested."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_standalone")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_standalone", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )
        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateEnforcesCampaignLimits:
    """Judgment Day round-2 correction: the round-1 atomicity rewrite
    dropped the ONLY call to `rtb.campaign.limits.
    enforce_campaign_limits()` on this edge (it used to run inside
    `rtb.campaign.machine.transition()`). This gate must still reject a
    campaign that has already exceeded one of its 6 hard ceilings at
    gate-eval time -- reinstated as a standalone step BEFORE the gate's
    own atomic write block (mirrors `transition()`'s and
    `record_oos_result()`'s own ordering)."""

    def test_usage_exceeding_a_limit_raises_and_rejects_campaign_candidate_untouched(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_limits_exceeded")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0  # would otherwise PASS
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_limits_exceeded", real_max_drawdown=real_dd
        )
        over_limit_usage = CampaignUsage(
            candidate_count=_LIMITS["max_candidates"] + 1,
            generation=1,
            optimization_passes=1,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )

        with pytest.raises(CampaignLimitExceededError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=over_limit_usage,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        # The campaign is rejected on the limits ceiling, durably --
        # this is a standalone, already-committed transaction, not
        # rolled back by the raise propagating out of this call.
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"

        # The candidate is NOT promoted -- no MC write ever happened,
        # it is left exactly where it started.
        reloaded_candidate = CandidateRepository(conn).get("cand_limits_exceeded")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

        # Correct limit-violation audit/reason row, campaign-level only
        # (no candidate-level transition ever happened for this call).
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 1
        assert logs[0].candidate_id is None
        assert logs[0].to_state == "CAMPAIGN_REJECTED"
        assert logs[0].reason == "limit:max_candidates"
        assert conn.in_transaction is False


class TestGateCandidateOwnership:
    """Judgment Day round-2 correction: cheap defense-in-depth mirroring
    `rtb.campaign.service.record_oos_result()`'s `CandidateOwnershipError`
    guard -- a caller passing a `candidate` that does not belong to
    `campaign` must be refused before any write, rather than being able
    to drive the WRONG campaign to `CAMPAIGN_REJECTED`."""

    def test_mismatched_candidate_campaign_raises_ownership_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        owning_campaign = _make_campaign(conn, campaign_id="camp_mc_owner")
        other_campaign = _make_campaign(conn, campaign_id="camp_mc_other")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, owning_campaign.id, candidate_id="cand_owner_mismatch", real_max_drawdown=real_dd
        )

        with pytest.raises(CandidateOwnershipError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=other_campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded_candidate = CandidateRepository(conn).get("cand_owner_mismatch")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        reloaded_other_campaign = CampaignRepository(conn).get(other_campaign.campaign_id)
        assert reloaded_other_campaign.state == "ACTIVE"
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(other_campaign.id)
        assert len(logs) == 0
        assert conn.in_transaction is False


class TestCampaignIdCASHardening:
    """Judgment Day Phase-9 audit round 2, item CF3: `evaluate_monte_
    carlo_gate()`'s fresh in-transaction re-read now ALSO fetches
    `campaign_id` and the terminal UPDATE gained the SAME `AND
    campaign_id = ?` + rowcount hardening as items 9/11
    (`optimization_gate`/`sensitivity_gate`) and this gate's own
    walk-forward sibling -- applied here for CONSISTENCY across all four
    gates that share this exact CAS shape.

    NO forged-snapshot/TOCTOU test is added for THIS gate specifically
    (unlike its three siblings, which all have one): it is genuinely
    UNREACHABLE here, not merely hard to construct. Two independent,
    already-existing facts jointly rule it out: (1) `migration 002`'s
    `candidates_campaign_id_immutable` trigger makes `candidates.
    campaign_id` UNCONDITIONALLY immutable at the DB layer -- no raw SQL
    can ever reassign it, so the ONLY way a caller's `candidate.
    campaign_id` can disagree with the row's true, persisted value is a
    FORGED in-memory snapshot (`dataclasses.replace()`), never a genuine
    TOCTOU; (2) THIS gate's own evidence-binding guard
    (`_validate_monte_carlo_evidence()`) independently resolves
    `OOSResultRepository(conn).get(campaign.id)` and requires
    `oos.candidate_id == candidate.id` BEFORE the transaction this fix's
    check lives in is ever reached -- so ANY `campaign` argument that
    disagrees with the candidate's true, immutable owning campaign
    already fails there, with `MonteCarloEvidenceError`, before the
    fresh re-read this item added is ever reached. `optimization_gate`/
    `sensitivity_gate`/`walk_forward_gate`'s own evidence-binding guards
    do NOT share this same campaign-scoped-OOS-lookup coupling, which is
    exactly why a forged-snapshot bypass IS constructible (and tested)
    for those three but not this one. The code change is still applied,
    as genuine defense-in-depth consistency across all four gates, even
    though it is provably dead code given the other two guards'
    combined strength for this specific gate today."""


class TestResultJsonSanitization:
    """Judgment Day Phase-9 audit round 2, item P1: `MonteCarloResult
    .to_json()` -- the one persisted-evidence serializer among the four
    gates that RC2 did not reach, since it lives in `rtb.robustness`
    rather than a `rtb.campaign.*_gate` module -- now sanitizes any
    non-finite (NaN/inf) float to `null` before serializing with
    `allow_nan=False`, closing the family for consistency. Reachability
    is theoretical (`rtb.robustness.input` already validates every input
    is finite before simulation runs), so this tampers a genuine,
    engine-produced result via `dataclasses.replace()` to prove the
    sanitizer -- not the engine's own good behavior -- is what makes
    `allow_nan=False` unreachable."""

    def test_non_finite_field_sanitized_in_to_json(self) -> None:
        result = _make_result()
        tampered = dataclasses.replace(result, dd_p90=float("nan"), risk_of_ruin=float("inf"))

        result_json = tampered.to_json()

        assert "NaN" not in result_json
        assert "Infinity" not in result_json
        parsed = json.loads(result_json)  # raises if not strict-valid JSON
        assert parsed["dd_p90"] is None
        assert parsed["risk_of_ruin"] is None
        assert parsed["dd_p50"] == result.dd_p50


class TestEvidenceBindingGuard:
    """Judgment Day round-1 FIX 1: `_validate_monte_carlo_evidence()`
    binds `series`/`real_max_drawdown`/`backtest_id` to the candidate's
    own persisted `oos_results` row and its real backtest -- the ONLY
    gate that previously trusted these numeric inputs unconditionally
    (a caller could pass `real_max_drawdown=0.0`, trivially `<=` any
    non-negative `dd_p90`, alongside a fabricated but self-consistent
    `series`, and pass this gate for ANY candidate)."""

    def test_fabricated_zero_real_max_drawdown_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """(a) `real_max_drawdown=0.0`, mismatching the persisted
        backtest's real (non-zero) `max_drawdown` -- the classic exploit
        this fix closes -- is now REJECTED with `MonteCarloEvidenceError`,
        even though `0.0 <= result.dd_p90` would trivially pass the
        default criterion."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_evidence_zero_dd")
        result = _make_result()
        # The REAL persisted backtest carries a non-zero max_drawdown.
        real_dd = 250.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_evidence_zero_dd", real_max_drawdown=real_dd
        )
        assert 0.0 <= result.dd_p90  # the fabricated 0.0 would trivially pass the criterion

        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=0.0,  # FABRICATED -- does not match the real 250.0
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get("cand_evidence_zero_dd")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_series_not_matching_candidates_real_deals_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """(b) A `series` that does NOT match the candidate's own
        persisted OOS deals (a fabricated, merely self-consistent P&L
        sequence) is REJECTED, even when `real_max_drawdown` and
        `backtest_id` are both honest and correctly bound."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_evidence_series")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_evidence_series", real_max_drawdown=real_dd
        )
        fabricated_series = PnLSeries(
            net_pnl=tuple([50.0] * 30), starting_balance=10000.0
        )

        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=fabricated_series,  # does not match the candidate's real deals
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get("cand_evidence_series")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_backtest_id_belonging_to_a_different_candidate_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """(c) A `backtest_id` that resolves to a REAL backtest row, but
        one belonging to a DIFFERENT candidate's own OOS look, is
        REJECTED -- the caller-supplied `backtest_id` must match THIS
        candidate's own persisted `oos_results.backtest_id`. The two
        candidates live in SEPARATE campaigns (the OOS write-once lock
        refuses a second candidate INSERT in a campaign whose OOS has
        already been touched by an earlier candidate)."""
        campaign_a = _make_campaign(conn, campaign_id="camp_mc_evidence_wrong_backtest_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_mc_evidence_wrong_backtest_b")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate_a, backtest_id_a = _make_candidate_at_sensitivity_passed(
            conn, campaign_a.id, candidate_id="cand_evidence_wrong_backtest_a",
            real_max_drawdown=real_dd,
        )
        _candidate_b, backtest_id_b = _make_candidate_at_sensitivity_passed(
            conn, campaign_b.id, candidate_id="cand_evidence_wrong_backtest_b",
            real_max_drawdown=real_dd,
        )
        assert backtest_id_a != backtest_id_b

        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign_a,
                candidate=candidate_a,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id_b,  # belongs to candidate_b, not candidate_a
            )

        reloaded = CandidateRepository(conn).get("cand_evidence_wrong_backtest_a")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate_a.id) is None
        assert conn.in_transaction is False

    def test_monte_carlo_uses_frozen_sensitivity_baseline_not_oos(
        self, conn: sqlite3.Connection
    ) -> None:
        """(d) The honest, fully-bound path -- real persisted backtest,
        matching `real_max_drawdown`, `series` re-derivable from the
        candidate's own deals, correct `backtest_id` -- still passes
        cleanly."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_evidence_honest")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_evidence_honest", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value
        mc_row = MonteCarloResultRepository(conn).get(candidate.id)
        assert mc_row is not None
        assert mc_row.backtest_id == backtest_id

    def test_monte_carlo_rejects_same_candidate_oos_backtest(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_reject_oos")
        real_dd = _make_result().dd_p90 - 1.0
        candidate, baseline_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_reject_oos", real_max_drawdown=real_dd
        )
        conn.execute(
            "INSERT INTO candidate_backtests "
            "(candidate_id,stage,backtest_id,recorded_at_utc) VALUES "
            "(?,'out-of-sample',?,'2020-01-01T00:00:00Z')",
            (candidate.id, baseline_id),
        )
        conn.commit()

        with pytest.raises(MonteCarloEvidenceError, match="out-of-sample"):
            evaluate_monte_carlo_gate(
                conn, campaign=campaign, candidate=candidate, result=_make_result(),
                real_max_drawdown=real_dd, series=_series(), config=_config(),
                usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z",
                backtest_id=baseline_id,
            )

    def test_no_oos_results_row_at_all_is_rejected(self, conn: sqlite3.Connection) -> None:
        """A candidate whose `oos_results.backtest_id` is `NULL` (the
        pre-FIX-1 fixture shape) is REJECTED -- there is no real backtest
        to bind the Monte-Carlo evidence to."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_evidence_null_backtest")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_evidence_null_backtest",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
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
            "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', "
            "'2020-01-01T00:00:00Z')",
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
            recorded_at_utc="2020-01-01T00:00:00Z",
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
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn.execute(
            "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
        candidate = CandidateRepository(conn).get("cand_evidence_null_backtest")
        result = _make_result()

        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=0.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_evidence_null_backtest")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None


class TestConfigBindingGuard:
    """Judgment Day round-1 "Residual A" closure (`rtb.campaign.
    robustness_config_store`): `_validate_monte_carlo_evidence()` now
    ALSO binds `config` to the campaign's own persisted canonical
    robustness config -- closing the previously-documented residual
    where a caller could pass an inflated `per_trade_cost`/
    `slippage_max` (deepening every simulated path, inflating `dd_p90`)
    and still satisfy `real_max_drawdown <= dd_p90` for a candidate
    whose real drawdown is genuinely too deep. `_make_campaign()` seeds
    every campaign's canonical `monte_carlo_json` with `_config()`'s own
    default -- these tests pass a MISMATCHED config directly."""

    def test_inflated_per_trade_cost_and_slippage_max_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """The A2 exploit itself: a caller-supplied `MonteCarloConfig`
        with inflated `per_trade_cost`/`slippage_max` -- disagreeing with
        the campaign's own persisted canonical config -- is now REJECTED
        with `MonteCarloEvidenceError`, before any mutation, regardless
        of whether the inflated config would otherwise inflate `dd_p90`
        enough to pass a genuinely-too-deep `real_max_drawdown`."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_config_inflated")
        real_dd = 250.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_config_inflated", real_max_drawdown=real_dd
        )
        inflated_config = _config(per_trade_cost=1000.0, slippage_max=1000.0)
        inflated_result = _make_result(config=inflated_config)

        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=inflated_result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=inflated_config,  # disagrees with the campaign's own persisted config
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get("cand_config_inflated")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    @pytest.mark.parametrize(
        ("persisted_json", "accepts"),
        [
            (
                canonical_monte_carlo_json(_config()).replace(
                    '"n_simulations":500', '"n_simulations":500.0'
                ),
                True,
            ),
            (
                canonical_monte_carlo_json(_config()).replace(
                    '"n_simulations":500', '"n_simulations":501'
                ),
                False,
            ),
            (
                canonical_monte_carlo_json(_config()).replace(
                    '"n_simulations":500', '"n_simulations":500,"n_simulations":500'
                ),
                False,
            ),
        ],
    )
    def test_persisted_config_numeric_equivalence_and_invalid_values(
        self, conn: sqlite3.Connection, persisted_json: str, accepts: bool
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_mc_config_{accepts}", seed_config=False)
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(WalkForwardConfig()),
            sensitivity_json=canonical_config_json(
                SensitivityConfig(perturbations=(ParameterPerturbation(name="period", step=1),))
            ),
            monte_carlo_json=persisted_json,
            optimization_json=canonical_config_json(
                OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
            ),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        real_dd = 250.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id=f"cand_mc_config_{accepts}", real_max_drawdown=real_dd
        )

        if accepts:
            updated = evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=_make_result(),
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )
            assert updated.state == CandidateState.MONTE_CARLO_PASSED.value
        else:
            with pytest.raises(MonteCarloEvidenceError):
                evaluate_monte_carlo_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=_make_result(),
                    real_max_drawdown=real_dd,
                    series=_series(),
                    config=_config(),
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                    backtest_id=backtest_id,
                )
            assert (
                CandidateRepository(conn).get(candidate.candidate_id).state
                == CandidateState.SENSITIVITY_PASSED.value
            )

    def test_missing_persisted_config_row_is_rejected(self, conn: sqlite3.Connection) -> None:
        """A campaign with NO persisted canonical robustness config row
        (e.g. one never driven through `rtb.orchestrator.driver.
        run_candidate_pipeline()`) is rejected -- the honest System-A
        driver always persists one before its dispatch loop, so a
        missing row here means this call did not go through that
        sanctioned path."""
        campaign = CampaignRepository(conn).create(
            campaign_id="camp_mc_config_unseeded",
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z",
            validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z",
            oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )  # deliberately NOT seeded via _make_campaign()'s own put_once() call
        real_dd = 250.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_config_unseeded", real_max_drawdown=real_dd
        )
        result = _make_result()

        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get("cand_config_unseeded")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_seed_only_difference_still_passes(self, conn: sqlite3.Connection) -> None:
        """`canonical_monte_carlo_json()` normalizes `seed` to `None`
        before comparing (the per-candidate derived seed is deliberately
        EXCLUDED from the canonical identity) -- a config that differs
        from the campaign's own persisted canonical config ONLY in
        `seed` still PASSES the config-binding guard."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_config_seed_only")
        real_dd = 250.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_config_seed_only", real_max_drawdown=real_dd
        )
        # _config()'s own default seed is 20260720 (seeded into the
        # campaign's canonical config by _make_campaign()) -- this uses a
        # DIFFERENT seed, everything else identical.
        different_seed_config = _config(seed=1)
        result = _make_result(config=different_seed_config)

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=different_seed_config,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


# Every field `MonteCarloResult` declares, in declared order -- used by
# `TestAggregateConsistencyGuard.test_each_field_tampered_individually_
# rejected` below (change `gate-aggregate-trust-hardening`, tasks 8.4/
# 8.5/8.6). Unlike `WalkForwardResult.fold_windows`/`SensitivityResult.
# base_params`, EVERY one of these 19 fields is independently
# detectable: `run_monte_carlo()` stamps `n_simulations`/`seed`/
# `methods`/`starting_balance` from the TRUSTED `config`/`series`
# arguments the guard re-runs with (never echoed from the caller-
# supplied `result`), and every remaining field is a genuine reduction
# over the re-run's own resampled matrix -- so a tamper on ANY field
# alone is always caught by the guard's fresh re-run.
_MC_FIELD_TAMPERS: list[tuple[str, Any]] = [
    ("n_simulations", lambda r: r.n_simulations + 1),
    ("seed", lambda r: r.seed + 1),
    ("methods", lambda r: r.methods[:-1]),
    ("starting_balance", lambda r: r.starting_balance + 1.0),
    ("dd_p50", lambda r: r.dd_p50 + 1.0),
    ("dd_p80", lambda r: r.dd_p80 + 1.0),
    ("dd_p90", lambda r: r.dd_p90 + 1.0),
    ("dd_p95", lambda r: r.dd_p95 + 1.0),
    ("profit_p10", lambda r: r.profit_p10 + 1.0),
    ("profit_p50", lambda r: r.profit_p50 + 1.0),
    ("profit_p90", lambda r: r.profit_p90 + 1.0),
    ("losing_streak_p50", lambda r: r.losing_streak_p50 + 1.0),
    ("losing_streak_p90", lambda r: r.losing_streak_p90 + 1.0),
    ("losing_streak_max", lambda r: r.losing_streak_max + 1),
    ("risk_of_ruin", lambda r: min(r.risk_of_ruin + 0.1, 1.0)),
    ("expectancy_ci_low", lambda r: r.expectancy_ci_low + 1.0),
    ("expectancy_ci_mid", lambda r: r.expectancy_ci_mid + 1.0),
    ("expectancy_ci_high", lambda r: r.expectancy_ci_high + 1.0),
    ("prob_end_negative", lambda r: min(r.prob_end_negative + 0.1, 1.0)),
]


class TestAggregateConsistencyGuard:
    """Change `gate-aggregate-trust-hardening`: `_validate_monte_carlo_
    aggregates()` re-runs `run_monte_carlo(series, config)` and rejects
    with `AggregateMismatchError` on any mismatch against the supplied
    `MonteCarloResult`, before any mutation. The gate never calls
    `rtb.robustness.input.derive_seed()` itself -- the seed lives on
    `config.seed` alone. Every test below uses an HONEST, FIX-1-bound
    `series`/`real_max_drawdown`/`backtest_id` -- these tests exercise
    the AGGREGATE guard specifically, not the evidence-binding guard
    (which runs first and would otherwise mask these outcomes)."""

    def test_honest_result_matches_rerun_and_proceeds_no_false_reject(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_honest")
        result = _make_result()
        real_dd = result.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_honest", real_max_drawdown=real_dd
        )

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=real_dd,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value

    def test_tampered_dd_p90_rejected_before_any_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_dd_p90")
        honest = _make_result()
        real_dd = honest.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_dd_p90", real_max_drawdown=real_dd
        )
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get("cand_mc_agg_dd_p90")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    @pytest.mark.parametrize("field, tamper", _MC_FIELD_TAMPERS)
    def test_each_field_tampered_individually_rejected(
        self, conn: sqlite3.Connection, field: str, tamper
    ) -> None:
        """Task 8.5/8.6: every one of the 19 compared fields, tampered
        individually, is rejected. `seed` (task 8.6) is covered by this
        SAME generic parametrized path -- there is no separate check,
        proving it goes through the identical guard as every other
        field."""
        campaign = _make_campaign(conn, campaign_id=f"camp_mc_agg_{field}")
        honest = _make_result()
        real_dd = honest.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id=f"cand_mc_agg_{field}", real_max_drawdown=real_dd
        )
        tampered = dataclasses.replace(honest, **{field: tamper(honest)})

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get(f"cand_mc_agg_{field}")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_config_seed_none_launders_engine_value_error(self, conn: sqlite3.Connection) -> None:
        """Task 8.7: `config.seed=None` -- the engine's `ValueError` is
        laundered to `AggregateMismatchError`, never a bare `ValueError`;
        the guard MUST NOT call `derive_seed()` itself (design decision
        1) -- if it did, this call would silently succeed with a
        derived seed instead of failing closed on the caller's own
        unset `config.seed`."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_seed_none")
        honest = _make_result()
        real_dd = honest.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_seed_none", real_max_drawdown=real_dd
        )
        no_seed_config = _config(seed=None)

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=honest,
                real_max_drawdown=real_dd,
                series=_series(),
                config=no_seed_config,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get("cand_mc_agg_seed_none")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_guard_runs_before_transaction_zero_mutation_sql_executed(
        self, conn: sqlite3.Connection
    ) -> None:
        """FIX 1 update: the evidence-binding guard now reads real SQL
        (`oos_results`/`backtests`/`deals` SELECTs) BEFORE the aggregate
        guard runs -- `_NoSQLProxy` (which forbade ANY `execute()` call)
        no longer applies here. `_NoMutationSQLProxy` instead proves NO
        MUTATING statement (`INSERT`/`UPDATE`/`DELETE`) ever reaches
        `conn` before the tampered result is rejected -- reads are
        expected and allowed, writes are not."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_zero_sql")
        honest = _make_result()
        real_dd = honest.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_zero_sql", real_max_drawdown=real_dd
        )
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)
        proxy = _NoMutationSQLProxy(conn)

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

    def test_existing_structural_guards_remain_unaffected(self, conn: sqlite3.Connection) -> None:
        """Task 8.9: re-running the ownership/campaign-limits/atomicity
        behaviors (already exercised end-to-end by the classes above,
        now all threaded with `series=`/`config=`) confirms the new
        aggregate guard is additive -- e.g. ownership is STILL checked
        BEFORE the evidence-binding and aggregate guards even run, so a
        mismatched-ownership call raises `CandidateOwnershipError`, not
        `AggregateMismatchError`/`MonteCarloEvidenceError`, even when
        `result` is ALSO tampered."""
        owning_campaign = _make_campaign(conn, campaign_id="camp_mc_agg_ownership_first")
        other_campaign = _make_campaign(conn, campaign_id="camp_mc_agg_ownership_other")
        honest = _make_result()
        real_dd = honest.dd_p90 - 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, owning_campaign.id, candidate_id="cand_mc_agg_ownership_first",
            real_max_drawdown=real_dd,
        )
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)

        with pytest.raises(CandidateOwnershipError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=other_campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=real_dd,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
                backtest_id=backtest_id,
            )

        reloaded = CandidateRepository(conn).get("cand_mc_agg_ownership_first")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None


# Test-only operational values for a declared risk policy (T2a). They are not
# the user's examples and never act as program defaults.
_GATE_POLICY = {
    "version": 1,
    "max_drawdown_pct": 20.0,
    "drawdown_percentile": 90,
    "min_profit_p10_pct": -15.0,
    "ruin_enabled": False,
    "ruin_critical_loss_pct": None,
    "ruin_max_frequency_pct": None,
}


def _policy_config(**policy_changes: Any) -> MonteCarloConfig:
    return _config(risk_policy={**_GATE_POLICY, **policy_changes})


def _deposit_deals() -> list[dict[str, object]]:
    """`_mc_deals_for_series()` behind a recorded 10000.0 deposit row, so a
    declared policy has evidenced starting capital (same series values)."""
    deposit = {**_mc_deal(seq=0, type="balance", direction=None, profit=10000.0),
               "balance": 10000.0}
    shifted = [{**deal, "seq": int(deal["seq"]) + 1,
                "deal_ticket": int(deal["deal_ticket"]) + 1,
                "order_ticket": int(deal["order_ticket"]) + 1}
               for deal in _mc_deals_for_series()]
    return [deposit, *shifted]


def _pin_policy_campaign(conn: sqlite3.Connection, campaign_id: str, config: MonteCarloConfig):
    campaign = _make_campaign(conn, campaign_id=campaign_id, seed_config=False)
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json=canonical_config_json(WalkForwardConfig()),
        sensitivity_json=canonical_config_json(
            SensitivityConfig(perturbations=(ParameterPerturbation(name="period", step=1),))
        ),
        monte_carlo_json=canonical_monte_carlo_json(config),
        optimization_json=canonical_config_json(
            OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
        ),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    return campaign


class TestDeclaredRiskPolicyGate:
    """A pinned declared policy is the criterion, with a persisted reason."""

    def _evaluate(self, conn, config, *, candidate_id, deals=None, **kwargs):
        campaign = _pin_policy_campaign(conn, f"camp_{candidate_id}", config)
        result = _make_result(config=config)
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id=candidate_id,
            real_max_drawdown=result.dd_p90 + 9999.0,
            deals=_deposit_deals() if deals is None else deals,
        )
        updated = evaluate_monte_carlo_gate(
            conn, campaign=campaign, candidate=candidate, result=result,
            real_max_drawdown=result.dd_p90 + 9999.0, series=_series(), config=config,
            usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id,
            **kwargs,
        )
        logs = [log for log in TransitionLogRepository(conn).list_for_campaign(campaign.id)
                if log.candidate_id == candidate.id]
        return updated, result, logs

    def test_policy_passes_even_when_the_legacy_p90_comparison_would_reject(self, conn) -> None:
        updated, result, logs = self._evaluate(conn, _policy_config(), candidate_id="cand_pol_ok")
        assert result.dd_p90 <= 0.2 * 10000.0 and result.profit_p10 >= -0.15 * 10000.0
        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value
        assert logs[-1].reason == "montecarlo:policy-v1:passed"

    def test_policy_rejection_names_the_failing_checks(self, conn) -> None:
        config = _policy_config(max_drawdown_pct=0.5, min_profit_p10_pct=50.0)
        updated, _, logs = self._evaluate(conn, config, candidate_id="cand_pol_rej")
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        assert logs[0].reason == "montecarlo:policy-v1:rejected:drawdown,profit_p10"
        row = MonteCarloResultRepository(conn).get(updated.id)
        assert row is not None and row.passed is False

    def test_policy_cannot_be_overridden_by_a_caller_criterion(self, conn) -> None:
        with pytest.raises(ValueError, match="declared risk policy"):
            self._evaluate(conn, _policy_config(max_drawdown_pct=0.5),
                           candidate_id="cand_pol_override",
                           criterion=lambda result, real_dd: True)
        reloaded = CandidateRepository(conn).get("cand_pol_override")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(reloaded.id) is None

    def test_policy_refuses_an_unevidenced_capital_without_mutation(self, conn) -> None:
        with pytest.raises(MonteCarloEvidenceError):
            self._evaluate(conn, _policy_config(), candidate_id="cand_pol_capital",
                           deals=_mc_deals_for_series())
        reloaded = CandidateRepository(conn).get("cand_pol_capital")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(reloaded.id) is None

    def test_absent_policy_keeps_the_legacy_reason_and_criterion(self, conn) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_legacy_reason")
        result = _make_result()
        real_dd = result.dd_p90 + 1.0
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_legacy_reason", real_max_drawdown=real_dd
        )
        updated = evaluate_monte_carlo_gate(
            conn, campaign=campaign, candidate=candidate, result=result,
            real_max_drawdown=real_dd, series=_series(), config=_config(),
            usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id,
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        logs = [log for log in TransitionLogRepository(conn).list_for_campaign(campaign.id)
                if log.candidate_id == candidate.id]
        assert logs[0].reason == "montecarlo:rejected"


class TestDeclaredPolicyRecordedOpeningCapital:
    def test_policy_gate_accepts_the_recorded_opening_pair_as_capital(self, conn) -> None:
        from rtb.storage.repositories import BacktestOpeningRepository

        config = _policy_config()
        campaign = _pin_policy_campaign(conn, "camp_cand_opening", config)
        result = _make_result(config=config)
        candidate, backtest_id = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_opening",
            real_max_drawdown=result.dd_p90, deals=_mc_deals_for_series(),
        )
        BacktestOpeningRepository(conn).record(
            backtest_id=backtest_id, opening_balance=10000.0,
            opening_balance_at_utc="2020-05-01T00:00:00",
        )
        conn.commit()
        updated = evaluate_monte_carlo_gate(
            conn, campaign=campaign, candidate=candidate, result=result,
            real_max_drawdown=result.dd_p90, series=_series(), config=config,
            usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id,
        )
        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value
