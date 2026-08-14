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
from typing import Protocol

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

_MAX_PARAM_VALUE_LENGTH = 500
"""FIX-4: a conservative, hardcoded cap for individual `param.<key>`
string values -- `translate.py` imports no `mlflow` (see module
docstring), so it cannot read MLflow's own `MAX_PARAM_VAL_LENGTH`
directly; 500 chars is comfortably under every MLflow tracking-store
backend's own param-value limit."""


def run_params(strategy: Strategy, campaign: Campaign, candidate: Candidate) -> dict[str, object]:
    """Identity fields (strategy + campaign + candidate stable text ids)
    plus candidate scalars -- `complexity_score` via `repr()` (same
    reasoning as `build_manifest()`), every `int` field kept native.

    FIX-4: also parses `candidate.params_json` (browse-only, per design
    "Manifest artifact") and adds each of its top-level SCALAR entries
    as a namespaced `param.<key>` -- non-scalar values (nested
    dict/list) and over-long values (`_MAX_PARAM_VALUE_LENGTH`) are
    skipped rather than raised on, since a malformed/oversized single
    strategy parameter must never break run logging. `verbatim_artifacts()`
    additionally logs `params_json` itself as a byte-exact artifact, so
    the full original text survives even for entries skipped here."""
    params: dict[str, object] = {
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
    try:
        candidate_params = json.loads(candidate.params_json)
    except (json.JSONDecodeError, TypeError):
        candidate_params = None
    if isinstance(candidate_params, dict):
        for key, value in candidate_params.items():
            if isinstance(value, (dict, list)):
                continue  # non-scalar -- not a browsable MLflow param
            text = repr(value) if isinstance(value, float) else str(value)
            if len(text) > _MAX_PARAM_VALUE_LENGTH:
                continue
            params[f"param.{key}"] = text
    return params


_MC_RESERVED_METRIC_KEYS = frozenset({"passed", "real_max_drawdown"})
"""FIX-7(a): raw (un-namespaced) `MonteCarloResult`/record field names
that already have a FIXED, authoritative `mc.*` metric entry above --
the unpack loop below must never let a same-named `result_json` field
overwrite one of these (defensive; no current key collision, since
`passed`/`real_max_drawdown` live on `MonteCarloResultRecord`, not in
`MonteCarloResult.to_dict()`, but the loop must stay safe if that ever
changes)."""

_MC_IDENTITY_CONFIG_KEYS = frozenset({"seed", "n_simulations"})
"""FIX-7(b): int fields that are simulation IDENTITY/CONFIG, not a
numeric MEASUREMENT -- MLflow metrics are for measurements, so these
are never logged as `mc.*` metrics (they remain fully recoverable from
the byte-verbatim `evidence/monte_carlo_result.json` artifact)."""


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
    every genuine numeric MEASUREMENT field of
    `json.loads(monte_carlo.result_json)` (the read-only decode of
    `MonteCarloResult.to_dict()`'s own JSON) -- `methods` (a list of
    strings) is skipped, it is not a scalar metric; `seed`/
    `n_simulations` (`_MC_IDENTITY_CONFIG_KEYS`) are skipped, they are
    simulation identity/config, not measurements; and any field that
    collides with an already-fixed `mc.*` key
    (`_MC_RESERVED_METRIC_KEYS`) is skipped so the loop can never
    overwrite the fixed, authoritative entries set above it."""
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
        if key in _MC_RESERVED_METRIC_KEYS or key in _MC_IDENTITY_CONFIG_KEYS:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        metrics[f"mc.{key}"] = float(value)
    return metrics


def run_tags(
    *,
    strategy: Strategy,
    candidate: Candidate,
    backtest_run_hash: str,
    code_sha256: str | None = None,
) -> dict[str, str]:
    """`rtb.strategy_id`, `rtb.candidate_state` (FIX-8 -- the candidate's
    terminal state, e.g. `APPROVED_FOR_DEMO`, directly browsable from the
    run) and `rtb.run_hash` ALWAYS; `rtb.code_sha256` only when the
    caller supplies it (a candidate is only frozen into an approved
    package at the very end of the chain, so its code hash genuinely does
    not exist yet for earlier states).

    `backtest_run_hash` is the caller-supplied, ALREADY-COMPUTED
    `rtb.storage.ingest.run_hash()` output -- this module never hashes
    anything itself (design decision "Run identity").

    FIX-E1: `backtest_run_hash` is REQUIRED (no default) and its tag is
    emitted unconditionally. It was previously `str | None = None` and
    the tag was omitted when unset, so a successfully logged run could
    silently carry NO deterministic identity at all -- drift from the
    Phase-8c requirement that run identity reuses `run_hash()`, and a
    store where only SOME runs are addressable by run identity is not a
    reliable index. Requiring it is honest here because every candidate
    this module can log is reachable ONLY through the Monte-Carlo gate
    (`run_metrics()` needs a `MonteCarloResultRecord`), and that gate
    refuses to persist evidence unless the candidate has a same-candidate
    `oos_results` row with a non-null `backtest_id` resolving to a real
    `backtests` row -- whose `run_hash` column is `NOT NULL UNIQUE`. So
    the value is ALWAYS one repository read away from any legitimate
    caller; there is no call path that genuinely cannot know it, and
    therefore no honest reason to accept a run without identity.

    A blank/whitespace-only value is rejected rather than tagged: it is
    the one substitute a caller could pass to satisfy the signature while
    still producing an unidentifiable run. The FORMAT is deliberately not
    validated beyond that -- this module must not encode
    `ingest.run_hash()`'s digest scheme (design decision "Module layout"
    -- pure translation, no re-derivation of anything the caller already
    computed).

    `phase-8-consolidated-audit R2`: a non-`str` value is rejected by
    the SAME error rather than by a raw
    `AttributeError: 'NoneType' object has no attribute 'strip'`.
    `None` was the VALID default before FIX-E1 made the parameter
    required, so it is precisely the shape an out-of-tree caller written
    against the old signature still passes; a breaking change owes that
    caller a diagnosis, not a stack trace from `.strip()`."""
    if not isinstance(backtest_run_hash, str) or not backtest_run_hash.strip():
        raise ValueError(
            "backtest_run_hash must be the candidate's already-computed "
            "rtb.storage.ingest.run_hash() value (neither None nor a blank string "
            "is a run identity); "
            "read it from the candidate's own oos_results.backtest_id -> "
            "backtests.run_hash -- rtb.tracking is a pure observer and will "
            "never compute or fabricate one"
        )
    tags: dict[str, str] = {
        "rtb.strategy_id": strategy.strategy_id,
        "rtb.candidate_state": candidate.state,
        "rtb.run_hash": backtest_run_hash,
    }
    if code_sha256 is not None:
        tags["rtb.code_sha256"] = code_sha256
    return tags


def verbatim_artifacts(
    *,
    candidate: Candidate,
    oos: OOSResult,
    walk_forward: WalkForwardResultRecord,
    sensitivity: SensitivityResultRecord,
    monte_carlo: MonteCarloResultRecord,
) -> dict[str, str]:
    """Artifact path -> EXACT `*_json` column content, never
    re-serialized. The caller (`logger.log_candidate_run()`) MUST log
    each value via a byte-exact mechanism (never `mlflow.log_dict`,
    which would re-encode the string and break byte-verbatim
    discipline).

    FIX-4: `candidate.params_json` is ALWAYS included here (regardless
    of whether `code_sha256`/the manifest artifact is logged), so the
    candidate's actual strategy parameters are always present in the
    run in full-fidelity, browsable form -- complementing the scalar
    `param.<key>` entries `run_params()` adds."""
    return {
        "evidence/candidate_params.json": candidate.params_json,
        "evidence/oos_metrics.json": oos.metrics_json,
        "evidence/wf_fold_windows.json": walk_forward.fold_windows_json,
        "evidence/wf_fold_metrics.json": walk_forward.fold_metrics_json,
        "evidence/sensitivity_base_params.json": sensitivity.base_params_json,
        "evidence/sensitivity_grid_points.json": sensitivity.grid_points_json,
        "evidence/sensitivity_grid_metrics.json": sensitivity.grid_metrics_json,
        "evidence/monte_carlo_result.json": monte_carlo.result_json,
    }


def trial_observation(
    trials: tuple[TrialObservation, ...],
) -> tuple[dict[str, float], dict[str, str]]:
    """Translate persisted trial rows without granting tracking authority."""
    metrics = {"optimization.total_search_cost": float(len(trials))}
    artifacts = {
        f"evidence/optimization_trials/pass_{row.pass_number:03d}_trial_{row.ordinal:05d}.json":
        json.dumps(
            {
                "parameters_json": row.parameters_json,
                "metrics_json": row.metrics_json,
                "verdict": row.verdict,
                "tester_receipt_sha256": row.tester_receipt_sha256,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        for row in trials
    }
    return metrics, artifacts
class TrialObservation(Protocol):
    pass_number: int
    ordinal: int
    parameters_json: str
    metrics_json: str
    verdict: str
    tester_receipt_sha256: str
