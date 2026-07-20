"""`rtb.robustness` configuration (Phase 5 slice 1, task 1.2).

`MonteCarloConfig` is frozen and slotted -- every simulation run is a
pure function of `(series, config)`, no mutable global state (design
decision "single seeded Generator(PCG64(seed)); methods drawn in FIXED
order"). `methods` pins the per-simulation draw order over the ONE
shared `numpy.random.Generator` -- the default `("cost", "reorder",
"bootstrap", "dropout")` is the production-locked order (design
decision, spec `monte-carlo-robustness` requirement "Four Resampling
Methods With Defined Semantics"); the engine itself applies whatever
order this tuple holds, so a caller that reorders `methods` gets a
DIFFERENT (still deterministic) result -- see
`test_robustness_engine.py::TestLockedMethodOrder` for the guard
proving the engine does not silently canonicalize order.

`risk_of_ruin_ceiling` is NOT consumed by this engine -- it rides
along on the config for PR2's `rtb.campaign.montecarlo_gate` to read
as an optional additional pass criterion (spec
`campaign-state-machine` delta, "optionally also a risk-of-ruin
ceiling"); the engine only ever COMPUTES `risk_of_ruin` as an output
statistic (see `models.MonteCarloResult`), it never gates on it.

`__post_init__` validates fail-closed (Judgment Day / resilience fix,
mirroring `rtb.storage.campaigns._validate_limits`'s "raise a typed
error BEFORE any work is attempted" pattern): every rejection raises
`rtb.robustness.errors.RobustnessError` immediately at construction
time, so an invalid config can never reach `run_monte_carlo()` and
fail partway (or OOM) mid-run.
"""

from __future__ import annotations

from dataclasses import dataclass

from rtb.robustness.errors import RobustnessError

__all__ = ["MonteCarloConfig"]

MAX_N_SIMULATIONS = 100_000
"""Fail-closed OOM ceiling for `n_simulations` (resilience fix). Each
enabled method in `config.methods` materializes its OWN full
`(n_simulations, T)` `float64` matrix (8 bytes/element) -- e.g. the
default 4-method order holds up to four such matrices live across one
`run_monte_carlo()` call, on top of the `(n_simulations, T + 1)`
equity/drawdown reduction arrays. For `T` in the hundreds to low
thousands of paired trades, `100_000` simulations keeps a single
evaluation's peak memory in the single-digit-GB range; well above
that, one candidate's Monte-Carlo run can exhaust process memory on
its own. Raise this constant deliberately, with a reviewed reason, if
a real use case needs more -- never let a caller silently OOM the
process by passing an unbounded `n_simulations`."""


def _validate(config: MonteCarloConfig) -> None:
    if config.n_simulations <= 0:
        raise RobustnessError(
            f"MonteCarloConfig.n_simulations must be positive, got {config.n_simulations!r}"
        )
    if config.n_simulations > MAX_N_SIMULATIONS:
        raise RobustnessError(
            f"MonteCarloConfig.n_simulations={config.n_simulations!r} exceeds the "
            f"MAX_N_SIMULATIONS={MAX_N_SIMULATIONS!r} OOM ceiling -- see that constant's "
            "docstring for the memory reasoning"
        )
    if not (0.0 <= config.dropout_rate <= 1.0):
        raise RobustnessError(
            f"MonteCarloConfig.dropout_rate must be within [0, 1], got {config.dropout_rate!r}"
        )
    if not (0.0 < config.ruin_threshold_pct < 100.0):
        raise RobustnessError(
            "MonteCarloConfig.ruin_threshold_pct must be within (0, 100) exclusive -- "
            "a value <= 0 is meaningless, and a value >= 100 makes risk_of_ruin trivially "
            "1.0 for every run (equity[:, 0] == starting_balance already breaches a "
            f">= 100% threshold), got {config.ruin_threshold_pct!r}"
        )
    if config.min_trades < 1:
        raise RobustnessError(
            f"MonteCarloConfig.min_trades must be >= 1, got {config.min_trades!r}"
        )
    if config.per_trade_cost < 0.0:
        raise RobustnessError(
            f"MonteCarloConfig.per_trade_cost must be >= 0, got {config.per_trade_cost!r}"
        )
    if config.slippage_max < 0.0:
        raise RobustnessError(
            f"MonteCarloConfig.slippage_max must be >= 0, got {config.slippage_max!r}"
        )


@dataclass(frozen=True, slots=True)
class MonteCarloConfig:
    n_simulations: int = 1000
    # Locked default draw order (design decision) -- see module
    # docstring. The engine applies whatever order THIS tuple holds;
    # production callers should not override it without a reason.
    methods: tuple[str, ...] = ("cost", "reorder", "bootstrap", "dropout")
    dropout_rate: float = 0.10
    per_trade_cost: float = 0.0
    slippage_max: float = 0.0
    # Percentage of starting_balance; risk_of_ruin = fraction of sims
    # whose minimum equity breaches this threshold.
    ruin_threshold_pct: float = 50.0
    # Used only when `deals` has no leading `type='balance'` row for
    # extract_pnl_series() to derive the starting balance from.
    starting_balance: float = 10000.0
    min_trades: int = 30
    # Must be resolved to a concrete int before run_monte_carlo() is
    # called -- derive one with rtb.robustness.input.derive_seed().
    seed: int | None = None
    # Optional, engine-inert -- see module docstring.
    risk_of_ruin_ceiling: float | None = None

    def __post_init__(self) -> None:
        _validate(self)
