"""Canonical serialization for the four robustness-engine configs
(`rtb.walkforward.config.WalkForwardConfig`, `rtb.sensitivity.config.
SensitivityConfig`, `rtb.robustness.config.MonteCarloConfig`,
`rtb.optimization.config.OptimizationConfig`) -- closes "Residual A"
(Judgment Day round-1, `fix/phase-5-jd-r1`, documented in
`montecarlo_gate._validate_monte_carlo_evidence()`'s prior "KNOWN
RESIDUAL" paragraph): before this module existed, `rtb.orchestrator.
models.PipelineConfigs` was a purely in-memory, per-call run bundle --
there was no persisted campaign-level canonical config for a robustness
gate's caller-supplied `config` to bind to, so a caller could pass an
inflated `MonteCarloConfig.per_trade_cost`/`slippage_max` (deepening
every simulated path, inflating `dd_p90`) and still satisfy the default
criterion `real_max_drawdown <= dd_p90` for a candidate whose real
drawdown is genuinely too deep.

`rtb.storage.campaigns.CampaignRobustnessConfigRepository` (migration
013) now persists exactly ONE write-once row per campaign, holding all
four configs' canonical JSON (see that repository's own docstring).
Each of the three robustness gates (`montecarlo_gate`, `sensitivity_
gate`, `walk_forward_gate`) compares its own caller-supplied config's
canonical JSON against that persisted row and refuses to evaluate on a
mismatch -- binding by canonical-STRING equality, never by
deserializing the stored JSON back into a dataclass (there is no
`json_to_config()` here, deliberately: the only operation this module
needs is "does this caller-supplied config canonically equal the
persisted one", which a one-way canonicalize-and-compare answers
without ever reconstructing a `Callable`-free config value from JSON).

`canonical_config_json()` is generic -- `dataclasses.asdict()` recurses
through every nested frozen dataclass this codebase's four robustness
configs contain (`SensitivityConfig.perturbations`, `OptimizationConfig.
axes`, both tuples of `ParameterPerturbation`/`OptimizationAxis`), and
`json.dumps(..., sort_keys=True, separators=(",", ":"))` produces one
deterministic string per distinct config value -- tuples serialize as
JSON arrays, so element ORDER is still part of the canonical identity
(e.g. `MonteCarloConfig.methods`' locked draw order stays significant).

`canonical_monte_carlo_json()` is the ONE deliberate exception: it
forces `seed` to `None` before serializing, dropping it from the
canonical identity entirely. `MonteCarloConfig.seed` is `None` at
config-declaration time and REPLACED per-candidate by `rtb.orchestrator.
driver._step_sensitivity_passed()` via `rtb.robustness.input.
derive_seed()` (`driver.py`, change `phase-9a-single-candidate-driver`)
-- it is deterministic PER CANDIDATE, never a fixed part of the
campaign's own declared Monte-Carlo config the way `per_trade_cost`/
`slippage_max`/`methods`/etc. are. Binding the RAW (candidate-derived)
seed into the canonical identity would make every candidate's `config`
canonically DIFFERENT from the campaign's own persisted row, defeating
the binding entirely; every other `MonteCarloConfig` field (`per_trade_
cost`, `slippage_max`, `methods`, `dropout_rate`, `ruin_threshold_pct`,
`starting_balance`, `min_trades`, `risk_of_ruin_ceiling`, `n_
simulations`) remains part of the canonical identity."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

__all__ = ["canonical_config_json", "canonical_monte_carlo_json"]


def canonical_config_json(config: Any) -> str:
    """The canonical JSON serialization of any frozen-dataclass
    robustness config (`WalkForwardConfig`, `SensitivityConfig`,
    `OptimizationConfig`) -- `dataclasses.asdict()` recurses through
    nested frozen dataclasses/tuples, `sort_keys=True` makes key order
    irrelevant, and the fixed `separators=(",", ":")` makes whitespace
    irrelevant, so two config values built through DIFFERENT
    construction order or keyword-vs-positional call shape still produce
    byte-identical strings.

    CORRECTED CLAIM (fix): the guarantee is byte-identical output for
    STRUCTURALLY identical configs -- same field VALUES *and* the same
    field TYPES/representations -- not for every pair of configs a human
    would call "equal". This serialization is type/representation
    sensitive: an `int` field holding `0` and a `float` field (or the
    same field) holding `0.0` serialize as `0` vs `0.0` respectively
    (`json.dumps` does not normalize numeric type), and IEEE-754
    `-0.0`/`0.0` -- numerically `==` in Python -- also serialize as
    distinct JSON literals (`-0.0` vs `0.0`). This is always safe,
    though: `put_once()`/every gate's config-binding guard compares
    canonical STRINGS, never deserialized values, so a representation
    mismatch always fails CLOSED -- a hard reject, never a false pass --
    it can only ever cause an honest, structurally-equal-by-value config
    to be (correctly, conservatively) treated as different, never the
    reverse. The honest driver's own single-call path
    (`rtb.orchestrator.driver.run_candidate_pipeline()` builds one
    `PipelineConfigs` per campaign drive and forwards the SAME config
    object to both `put_once()` and every gate call) is immune to this
    entirely: the identical Python object at persist-time and at
    gate-time always canonicalizes to the identical string, regardless
    of this function's type sensitivity."""
    return json.dumps(dataclasses.asdict(config), sort_keys=True, separators=(",", ":"))


def canonical_monte_carlo_json(config: Any) -> str:
    """The canonical JSON serialization of a `MonteCarloConfig`, with
    `seed` forced to `None` before serializing -- see this module's own
    docstring for why `seed` is deliberately dropped from the canonical
    identity (it is a per-candidate derived value, never a fixed part of
    the campaign's own declared config)."""
    return json.dumps(
        {**dataclasses.asdict(config), "seed": None}, sort_keys=True, separators=(",", ":")
    )
