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
simulations`) remains part of the canonical identity.

WHERE THE CODE LIVES NOW (change `campaign-config-bound-at-creation`):
both functions were MOVED to `rtb.serialization` -- the codebase's
dependency-free serialization leaf -- and are re-exported here unchanged,
so every existing `from rtb.campaign.robustness_config_store import ...`
call site (the three robustness gates, `rtb.orchestrator.driver`,
`rtb.orchestrator.__main__`) keeps working byte-for-byte. The move was
forced by `rtb.api`: it must canonicalize a caller-declared robustness
config when a campaign is CREATED, and importing any `rtb.campaign`
submodule executes this package's eager `__init__`, which reaches
`rtb.campaign.pipeline` -> `rtb.tester.report` and so pulls the whole
`rtb.tester` process-launch surface into the API process -- forbidden by
spec `terminal-permissions` requirement "rtb.api Never Imports
rtb.tester" and pinned by a fresh-subprocess test. This module remains
the place to read WHY the canonical binding exists; `rtb.serialization`
holds the two implementations and their own per-function contracts."""

from __future__ import annotations

from rtb.serialization import canonical_config_json, canonical_monte_carlo_json

__all__ = ["canonical_config_json", "canonical_monte_carlo_json"]
