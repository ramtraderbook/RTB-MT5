"""Pure translation from already-persisted campaign/robustness records
into MLflow params/metrics/tags/artifacts (Phase 8c, change
`phase-8c-mlflow-tracking`).

No `mlflow` import anywhere in this module (design decision "Module
layout" -- pure translation must stay unit-testable without an MLflow
store). Mirrors `rtb.campaign.manifest.build_manifest()`'s own field
mapping and VERBATIM/`repr()` discipline: every `*_json` column is
logged EXACTLY as persisted, never re-serialized, and every float
parameter goes through `repr()` for the same reason `build_manifest()`
does (see that module's docstring). Reads only -- no argument is ever
mutated."""

from __future__ import annotations

import json

from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    MonteCarloResultRecord,
    OOSResult,
    SensitivityResultRecord,
    WalkForwardResultRecord,
)
from rtb.storage.repositories import Strategy

__all__ = ["run_metrics", "run_params", "run_tags", "verbatim_artifacts"]


def run_params(strategy: Strategy, campaign: Campaign, candidate: Candidate) -> dict[str, object]:
    """Identity fields (strategy + campaign + candidate stable text ids)
    plus candidate scalars -- `complexity_score` via `repr()` (same
    reasoning as `build_manifest()`), every `int` field kept native."""
    return {
        "strategy_id": strategy.strategy_id,
        "strategy_version": strategy.version,
        "magic_number": strategy.magic_number,
        "symbol": strategy.symbol,
        "timeframe": strategy.timeframe,
        "campaign_id": campaign.campaign_id,
        "candidate_id": candidate.candidate_id,
        "generation": candidate.generation,
        "optimization_passes": candidate.optimization_passes,
        "parameter_count": candidate.parameter_count,
        "complexity_score": repr(candidate.complexity_score),
    }


def run_metrics(
    *,
    oos: OOSResult,
    walk_forward: WalkForwardResultRecord,
    sensitivity: SensitivityResultRecord,
    monte_carlo: MonteCarloResultRecord,
) -> dict[str, float]:
    """Namespaced (`oos.*`/`wf.*`/`sens.*`/`mc.*`) float metrics for the
    four evidence sub-records. `passed` columns become `0.0`/`1.0`
    (MLflow metrics are always numeric). `mc.*` additionally unpacks
    every numeric field of `json.loads(monte_carlo.result_json)` (the
    read-only decode of `MonteCarloResult.to_dict()`'s own JSON) --
    `methods` (a list of strings) is skipped, it is not a scalar
    metric."""
    metrics: dict[str, float] = {
        "oos.passed": 1.0 if oos.passed else 0.0,
        "wf.profitable_fold_fraction": walk_forward.profitable_fold_fraction,
        "wf.max_fold_profit_share": walk_forward.max_fold_profit_share,
        "wf.passed": 1.0 if walk_forward.passed else 0.0,
        "sens.robust_point_fraction": sensitivity.robust_point_fraction,
        "sens.baseline_net_profit": sensitivity.baseline_net_profit,
        "sens.passed": 1.0 if sensitivity.passed else 0.0,
        "mc.real_max_drawdown": monte_carlo.real_max_drawdown,
        "mc.passed": 1.0 if monte_carlo.passed else 0.0,
    }
    mc_dict = json.loads(monte_carlo.result_json)
    for key, value in mc_dict.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        metrics[f"mc.{key}"] = float(value)
    return metrics


def run_tags(
    *,
    strategy: Strategy,
    code_sha256: str | None = None,
    backtest_run_hash: str | None = None,
) -> dict[str, str]:
    """`rtb.strategy_id` always; `rtb.run_hash` and `rtb.code_sha256`
    only when the caller supplies them. `backtest_run_hash` is the
    caller-supplied, ALREADY-COMPUTED `rtb.storage.ingest.run_hash()`
    output -- this module never hashes anything itself (design decision
    "Run identity")."""
    tags: dict[str, str] = {"rtb.strategy_id": strategy.strategy_id}
    if backtest_run_hash is not None:
        tags["rtb.run_hash"] = backtest_run_hash
    if code_sha256 is not None:
        tags["rtb.code_sha256"] = code_sha256
    return tags


def verbatim_artifacts(
    *,
    oos: OOSResult,
    walk_forward: WalkForwardResultRecord,
    sensitivity: SensitivityResultRecord,
    monte_carlo: MonteCarloResultRecord,
) -> dict[str, str]:
    """Artifact path -> EXACT `*_json` column content, never
    re-serialized. The caller (`logger.log_candidate_run()`) MUST log
    each value via `mlflow.log_text`, never `mlflow.log_dict` -- the
    latter would re-encode the string and break byte-verbatim
    discipline."""
    return {
        "evidence/oos_metrics.json": oos.metrics_json,
        "evidence/wf_fold_windows.json": walk_forward.fold_windows_json,
        "evidence/wf_fold_metrics.json": walk_forward.fold_metrics_json,
        "evidence/sensitivity_base_params.json": sensitivity.base_params_json,
        "evidence/sensitivity_grid_points.json": sensitivity.grid_points_json,
        "evidence/sensitivity_grid_metrics.json": sensitivity.grid_metrics_json,
        "evidence/monte_carlo_result.json": monte_carlo.result_json,
    }
