"""Shared fixtures for the two `rtb.reporting.recall` test modules.

NOT a `test_*.py`, matching `tests/reporting_builders.py`: pytest does not
collect it, and neither test module has to import the other. Both need the
same thing -- a campaign whose candidate carries the persisted robustness
rows -- and two copies would drift the moment the schema gained a column.

The rows are written by the REAL repositories, and the evidence chain each
state requires is laid down in pipeline order rather than around it, so
what these build are rows the schema itself accepts.
"""

from __future__ import annotations

import json
import sqlite3

from rtb.campaign.limits import CampaignUsage
from rtb.campaign.pipeline import generate_candidate
from rtb.campaign.states import CandidateState
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.serialization import canonical_config_json, canonical_monte_carlo_json
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.walkforward.config import WalkForwardConfig

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}
_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

# THE PINNED CONFIGS, BUILT FROM THE REAL DATACLASSES.
#
# Hand-written dicts would be self-consistent with `recall._threshold()`'s
# key literals by construction, so renaming a config field would break
# every recall in production while this suite stayed green. Going through
# the same `canonical_config_json()` the campaign actually pins ties the
# two together: the keys these carry are the keys `dataclasses.asdict()`
# emits, and nothing here chooses them.
_WALK_FORWARD_CONFIG = json.loads(canonical_config_json(WalkForwardConfig()))
_SENSITIVITY_CONFIG = json.loads(
    canonical_config_json(
        SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1.0, n_steps=2),)
        )
    )
)
_MONTE_CARLO_CONFIG = json.loads(canonical_monte_carlo_json(MonteCarloConfig()))


def _fold(index: int, net: float) -> dict:
    return {
        "index": index,
        "from_date": f"{2018 + index}-01-01",
        "to_date": f"{2018 + index}-12-31",
        "net_profit": net,
        "profit_factor": 1.2,
        "expected_payoff": net / 30.0,
        "total_trades": 30,
        "max_drawdown": 100.0,
        "max_drawdown_percent": 1.0,
    }


def _window(fold: dict) -> dict:
    return {
        "index": fold["index"],
        "from_date": fold["from_date"],
        "to_date": fold["to_date"],
    }


def _point(index: int, param: str | None, offset: int, net: float) -> dict:
    return {
        "index": index,
        "param_name": param,
        "offset": offset,
        "net_profit": net,
        "profit_factor": 1.2,
        "expected_payoff": net / 40.0,
        "total_trades": 40,
        "max_drawdown": 180.0,
        "max_drawdown_percent": 1.8,
    }


def _grid_point(index: int, param: str | None, offset: int, value: int) -> dict:
    return {
        "index": index,
        "param_name": param,
        "offset": offset,
        "params": {"period": value},
    }


_MONTE_CARLO_RESULT = {
    "n_simulations": 1000,
    "seed": 8134729,
    "methods": ["cost", "reorder"],
    "starting_balance": 10000.0,
    "dd_p50": 142.0,
    "dd_p80": 196.0,
    "dd_p90": 208.0,
    "dd_p95": 241.0,
    "profit_p10": -58.0,
    "profit_p50": 151.0,
    "profit_p90": 372.0,
    "losing_streak_p50": 5.0,
    "losing_streak_p90": 8.0,
    "losing_streak_max": 13,
    "risk_of_ruin": 0.0,
    "expectancy_ci_low": -0.09,
    "expectancy_ci_mid": 1.16,
    "expectancy_ci_high": 2.41,
    "prob_end_negative": 0.21,
}


def _seed_campaign(
    connection: sqlite3.Connection,
    *,
    campaign_id: str = "camp-recall",
    candidate_id: str = "cand-recall",
    walk_forward: dict | None = None,
    monte_carlo: dict | None = None,
    lineage_strategy_id: str | None = None,
    sensitivity: dict | None = None,
) -> None:
    """One campaign with its pinned config and one candidate at IDEA.

    `walk_forward` and `monte_carlo` override the pinned configs so a
    caller can pin a DELIBERATELY INCOMPLETE one -- the config table is
    write-once and refuses UPDATE outright, so a second campaign is the
    only way to test a missing threshold.
    """
    campaign = CampaignRepository(connection).create(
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
    CampaignRobustnessConfigRepository(connection).put_once(
        campaign.id,
        walk_forward_json=json.dumps(
            _WALK_FORWARD_CONFIG if walk_forward is None else walk_forward, sort_keys=True
        ),
        sensitivity_json=json.dumps(
            _SENSITIVITY_CONFIG if sensitivity is None else sensitivity, sort_keys=True
        ),
        monte_carlo_json=json.dumps(
            _MONTE_CARLO_CONFIG if monte_carlo is None else monte_carlo, sort_keys=True
        ),
        optimization_json="{}",
        recorded_at_utc="2026-08-04T00:00:00Z",
    )
    generate_candidate(
        connection,
        campaign=campaign,
        usage=_USAGE,
        candidate_id=candidate_id,
        params_json='{"period": 14}',
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
        lineage_strategy_id=lineage_strategy_id,
    )
    connection.commit()


def _candidate_row_id(connection: sqlite3.Connection, candidate_id="cand-recall") -> int:
    return CandidateRepository(connection).get(candidate_id).id


def _at_state(
    connection: sqlite3.Connection, state: CandidateState, candidate_id="cand-recall"
) -> None:
    """Park the candidate in `state` by direct UPDATE.

    NOT through `machine.transition()`, and that is not a shortcut: the
    machine deliberately REFUSES `OPTIMIZED` and every robustness state
    outside its own gate (`RobustnessGateWriteOnceViolationError`), which
    is the write-once protection those gates exist to give.

    The established pattern in this suite for exactly that -- see
    `test_walk_forward_gate._make_candidate_at_out_of_sample_passed()`,
    which this mirrors, and `test_storage_schema_migration_011`/`015`/
    `017`.
    """
    connection.execute(
        "UPDATE candidates SET state = ? WHERE candidate_id = ?",
        (state.value, candidate_id),
    )
    connection.commit()


def _seed_out_of_sample(
    connection: sqlite3.Connection,
    campaign_id="camp-recall",
    candidate_id="cand-recall",
    *,
    backtest_id=None,
) -> None:
    """The evidence chain `OUT_OF_SAMPLE_PASSED` is backed by.

    Migration 002's triggers make each state provable rather than
    declarable: `OPTIMIZED` needs a passed `optimization_results` row and
    `OUT_OF_SAMPLE_PASSED` needs a same-campaign passed `oos_results`
    row. That depth is exactly why the recall path is worth having -- a
    row that satisfied all of it is real evidence, not a note someone
    left. So the fixture lays the chain down rather than around it.

    Idempotent: `_insert_sensitivity` and `_insert_monte_carlo` each
    build their own prefix, and a test may have built part of it already.
    """
    row_id = _candidate_row_id(connection, candidate_id)
    if connection.execute(
        "SELECT 1 FROM oos_results WHERE candidate_id = ?", (row_id,)
    ).fetchone():
        return
    campaign_row_id = CampaignRepository(connection).get(campaign_id).id
    _at_state(connection, CandidateState.BACKTESTED, candidate_id)
    connection.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (row_id,),
    )
    _at_state(connection, CandidateState.OPTIMIZED, candidate_id)
    connection.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, ?, 1, '{}', "
        "'2020-01-01T00:00:00Z')",
        (campaign_row_id, row_id, backtest_id),
    )
    _at_state(connection, CandidateState.OUT_OF_SAMPLE_PASSED, candidate_id)


def _insert_walk_forward(
    connection, *, nets, passed=True, fraction=None, share=None,
    campaign_id="camp-recall", candidate_id="cand-recall",
):
    """Idempotent, and that is load-bearing rather than tidy.

    `_insert_sensitivity` and `_insert_monte_carlo` each build their own
    prefix in pipeline order, so a test that wants BOTH a walk-forward
    row of its own choosing and a sensitivity row calls this once
    directly and once transitively. `walk_forward_results.candidate_id`
    is `NOT NULL UNIQUE` and the table is write-once, so the second
    insert raised `IntegrityError` -- an earlier docstring claimed the
    prefix builders were idempotent when only `_seed_out_of_sample` was.

    The FIRST call wins: a test that states its own fold set gets it, and
    a prefix builder that runs afterwards leaves it alone rather than
    silently replacing the numbers the test is asserting on.
    """
    _seed_out_of_sample(connection, campaign_id, candidate_id)
    row_id = _candidate_row_id(connection, candidate_id)
    if WalkForwardResultRepository(connection).get(row_id) is not None:
        return
    folds = [_fold(index + 1, net) for index, net in enumerate(nets)]
    winning = [net for net in nets if net > 0]
    WalkForwardResultRepository(connection).insert(
        candidate_id=_candidate_row_id(connection, candidate_id),
        fold_windows_json=json.dumps([_window(fold) for fold in folds]),
        fold_metrics_json=json.dumps(folds),
        profitable_fold_fraction=(
            fraction if fraction is not None else len(winning) / len(nets)
        ),
        max_fold_profit_share=(
            share
            if share is not None
            else (max(winning) / sum(winning) if winning else 0.0)
        ),
        passed=passed,
        recorded_at_utc="2026-08-04T00:00:00Z",
    )
    connection.commit()


def _insert_sensitivity(
    connection, *, baseline, neighbours, passed=True, fraction=None,
    campaign_id="camp-recall", candidate_id="cand-recall",
):
    # THE ROW COMES FIRST, THEN THE STATE, and the schema is deliberately
    # circular about it: entering WALK_FORWARD_PASSED needs a passed
    # walk-forward row, and inserting a sensitivity row needs the
    # candidate already in WALK_FORWARD_PASSED. So the prefix has to be
    # laid down in pipeline order, which is what the driver does too.
    _insert_walk_forward(
        connection, nets=[40.0, 50.0, 60.0],
        campaign_id=campaign_id, candidate_id=candidate_id,
    )
    _at_state(connection, CandidateState.WALK_FORWARD_PASSED, candidate_id)
    if SensitivityResultRepository(connection).get(
        _candidate_row_id(connection, candidate_id)
    ) is not None:
        return
    grid = [_grid_point(0, None, 0, 14)]
    results = [_point(0, None, 0, baseline)]
    for position, net in enumerate(neighbours, start=1):
        offset = position if position % 2 else -position
        grid.append(_grid_point(position, "period", offset, 14 + offset))
        results.append(_point(position, "period", offset, net))
    threshold = (1 - _SENSITIVITY_CONFIG["max_neighbor_profit_degradation"]) * baseline
    robust = [net for net in neighbours if net > 0 and net >= threshold]
    SensitivityResultRepository(connection).insert(
        candidate_id=_candidate_row_id(connection, candidate_id),
        base_params_json=json.dumps({"period": 14}),
        grid_points_json=json.dumps(grid),
        grid_metrics_json=json.dumps(results),
        robust_point_fraction=(
            fraction if fraction is not None else len(robust) / len(neighbours)
        ),
        baseline_net_profit=baseline,
        evaluation_from_utc="2020-01-01T00:00:00Z",
        evaluation_to_utc="2021-01-01T00:00:00Z",
        passed=passed,
        recorded_at_utc="2026-08-04T00:00:00Z",
    )
    connection.commit()


def _insert_monte_carlo(
    connection, *, real_drawdown, passed=True, result=None, backtest_id=None,
    campaign_id="camp-recall", candidate_id="cand-recall",
):
    _insert_sensitivity(
        connection, baseline=155.3, neighbours=[140.0, 150.0],
        campaign_id=campaign_id, candidate_id=candidate_id,
    )
    _at_state(connection, CandidateState.SENSITIVITY_PASSED, candidate_id)
    MonteCarloResultRepository(connection).insert(
        candidate_id=_candidate_row_id(connection, candidate_id),
        backtest_id=backtest_id,
        passed=passed,
        real_max_drawdown=real_drawdown,
        result_json=json.dumps(result or _MONTE_CARLO_RESULT),
        recorded_at_utc="2026-08-04T00:00:00Z",
    )
    connection.commit()


