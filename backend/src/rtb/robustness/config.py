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

import math
from collections.abc import Mapping
from dataclasses import dataclass, fields

from rtb.robustness.costs import MonteCarloCostStress, parse_cost_stress
from rtb.robustness.errors import RobustnessError

__all__ = [
    "MONTE_CARLO_RISK_POLICY_VERSION",
    "MonteCarloConfig",
    "MonteCarloRiskPolicy",
    "POLICY_DRAWDOWN_PERCENTILES",
]

MONTE_CARLO_RISK_POLICY_VERSION = 1
"""The only declared risk-policy version this codebase evaluates."""

POLICY_DRAWDOWN_PERCENTILES = (50, 80, 90, 95)
"""The adverse drawdown levels `MonteCarloResult` persists (`dd_p50` ..
`dd_p95`). A policy names one of them; no level is chosen for the operator."""

_KNOWN_METHODS = frozenset({"cost", "reorder", "bootstrap", "dropout"})
"""The only method names `rtb.robustness.engine.run_monte_carlo()`
recognizes (FIX 4a) -- `MonteCarloConfig.__post_init__` rejects an
empty `methods` tuple, an unknown name, or a duplicate at CONSTRUCTION
time, so the engine's own `else: raise ValueError(...)` branch (kept as
a defensive assert) is never reached mid-run over a config that should
have been rejected fail-closed before any simulation started.
Reordering the four known methods stays ALLOWED (design decision,
`config.py` module docstring) -- only emptiness/unknown-name/duplicates
are rejected."""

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


def _is_int(value: object) -> bool:
    """A REAL int: `bool` is an `int` subclass in Python, and `True == 1`
    slips through every numeric comparison below unnoticed. Mirrors
    `rtb.walkforward.config._is_int()`."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_whole_number(value: object) -> bool:
    """A real int, OR a float with no fractional part (`30.0`). Mirrors
    `rtb.walkforward.config._is_whole_number()` -- see that helper's
    docstring for why the looser admission is deliberate and not a
    weakening: `min_trades` is only ever COMPARED (`rtb.robustness.input.
    extract_pnl_series()`'s `len(trades) < config.min_trades`), so a float
    behaves identically to the equivalent int there, and a config already
    pinned into a write-once `campaign_robustness_configs` row with
    `"min_trades": 30.0` must remain constructible."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and value.is_integer()


def _is_numeric(value: object) -> bool:
    """A real int or float, never a bool -- guards `math.isfinite()`
    (and every bare comparison below it) against a value it cannot accept
    (`None`, a string) raising an UNCAUGHT `TypeError` instead of this
    module's own typed `RobustnessError`. Mirrors `rtb.sensitivity.
    config._validate_bound()`'s identical `isinstance` guard."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate(config: MonteCarloConfig) -> None:
    # TYPE FIRST, then range (change `campaign-config-bound-at-creation`
    # Judgment Day fix): mirrors `rtb.walkforward.config._validate()`'s
    # discipline, applied to EVERY numeric field here because `POST
    # /campaigns` sending ANY `monte_carlo.<numeric field>=null` reached a
    # bare comparison against `None` -- `config.n_simulations <= 0`,
    # `0.0 <= config.dropout_rate <= 1.0`, `math.isfinite(config.
    # per_trade_cost)`, etc. -- and every one of those raises an UNCAUGHT
    # `TypeError` on `None` (measured: all seven numeric fields, not just
    # `n_simulations`/`min_trades`), which escapes pydantic's
    # `ValueError`-only conversion and FastAPI's `ValidationError`-only
    # handling as an unhandled 500. A bare `<= 0`/`< 1` comparison also
    # fails OPEN on NaN (`nan <= 0` and `nan < 1` are both `False`), which
    # is why `n_simulations`/`min_trades` previously admitted
    # `float("nan")` silently while `dropout_rate`/`ruin_threshold_pct`
    # below (both `not (a <= x <= b)`-shaped) already rejected it on VALUE
    # -- but neither shape rejects `None` on its own, hence the explicit
    # `_is_numeric()` guard on every field below.
    #
    # `n_simulations` requires a STRICT int, not merely a whole number:
    # `rtb.robustness.engine.run_monte_carlo()` passes it into
    # `numpy.random.Generator.integers(..., size=(n, t))`, and a float
    # `size` element was ALREADY an uncaught `TypeError` there before this
    # fix -- exactly the same "strands nobody" reasoning `WalkForwardConfig.
    # n_folds` documents for its own strict-int field. `min_trades` gets the
    # looser `_is_whole_number` admission instead (see that helper's
    # docstring) because it is only ever compared, never used as a shape.
    if not _is_int(config.n_simulations):
        raise RobustnessError(
            f"MonteCarloConfig.n_simulations must be an int, got {config.n_simulations!r}"
        )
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
    if not _is_numeric(config.dropout_rate) or not (0.0 <= config.dropout_rate <= 1.0):
        # Also fail-closes NaN/inf (FIX 3): a NaN comparison is always
        # `False`, so `0.0 <= nan <= 1.0` is `False` and this branch
        # already raises on VALUE -- the `_is_numeric()` guard is what
        # additionally catches `None`/non-numeric before that comparison
        # is even attempted.
        raise RobustnessError(
            f"MonteCarloConfig.dropout_rate must be within [0, 1], got {config.dropout_rate!r}"
        )
    if not _is_numeric(config.ruin_threshold_pct) or not (
        0.0 < config.ruin_threshold_pct < 100.0
    ):
        # Also fail-closes NaN/inf (FIX 3), same reasoning as above.
        raise RobustnessError(
            "MonteCarloConfig.ruin_threshold_pct must be within (0, 100) exclusive -- "
            "a value <= 0 is meaningless, and a value >= 100 makes risk_of_ruin trivially "
            "1.0 for every run (equity[:, 0] == starting_balance already breaches a "
            f">= 100% threshold), got {config.ruin_threshold_pct!r}"
        )
    if not _is_whole_number(config.min_trades) or config.min_trades < 1:
        raise RobustnessError(
            "MonteCarloConfig.min_trades must be a whole number >= 1, got "
            f"{config.min_trades!r}"
        )
    if (
        not _is_numeric(config.per_trade_cost)
        or not math.isfinite(config.per_trade_cost)
        or config.per_trade_cost < 0.0
    ):
        raise RobustnessError(
            f"MonteCarloConfig.per_trade_cost must be finite and >= 0, got "
            f"{config.per_trade_cost!r}"
        )
    if (
        not _is_numeric(config.slippage_max)
        or not math.isfinite(config.slippage_max)
        or config.slippage_max < 0.0
    ):
        raise RobustnessError(
            f"MonteCarloConfig.slippage_max must be finite and >= 0, got "
            f"{config.slippage_max!r}"
        )
    if (
        not _is_numeric(config.starting_balance)
        or not math.isfinite(config.starting_balance)
        or config.starting_balance <= 0.0
    ):
        raise RobustnessError(
            f"MonteCarloConfig.starting_balance must be finite and > 0, got "
            f"{config.starting_balance!r}"
        )
    if config.risk_of_ruin_ceiling is not None and (
        not _is_numeric(config.risk_of_ruin_ceiling)
        or not math.isfinite(config.risk_of_ruin_ceiling)
        or config.risk_of_ruin_ceiling < 0.0
    ):
        # `risk_of_ruin_ceiling` is engine-inert (module docstring) but is
        # still persisted verbatim into the write-once campaign config --
        # previously unvalidated at all, so `NaN`/`inf`/a negative value
        # bound here via `POST /campaigns` would wedge the campaign with a
        # ceiling `rtb.campaign.montecarlo_gate` could never honestly
        # compare `risk_of_ruin` against, with no recovery (change
        # `campaign-config-bound-at-creation` Judgment Day fix).
        raise RobustnessError(
            "MonteCarloConfig.risk_of_ruin_ceiling must be a finite non-negative "
            f"numeric value or None, got {config.risk_of_ruin_ceiling!r}"
        )
    if not config.methods:
        raise RobustnessError(
            "MonteCarloConfig.methods must be non-empty -- got an empty tuple (FIX 4a)"
        )
    unknown = [method for method in config.methods if method not in _KNOWN_METHODS]
    if unknown:
        raise RobustnessError(
            f"MonteCarloConfig.methods contains unknown method name(s) {unknown!r} -- "
            f"only {sorted(_KNOWN_METHODS)!r} are recognized (FIX 4a)"
        )
    if len(set(config.methods)) != len(config.methods):
        raise RobustnessError(
            f"MonteCarloConfig.methods must not contain duplicates, got "
            f"{config.methods!r} (FIX 4a)"
        )


def _validate_policy_consistency(config: MonteCarloConfig) -> None:
    """A declared policy never coexists with a conflicting legacy setting."""
    policy = config.risk_policy
    if policy is None:
        return
    if config.risk_of_ruin_ceiling is not None:
        raise RobustnessError(
            "MonteCarloConfig.risk_of_ruin_ceiling is not evaluated when a risk_policy is "
            "declared; declare the ruin limit in the policy and leave the ceiling null"
        )
    if policy.ruin_enabled:
        floor = 100.0 - float(policy.ruin_critical_loss_pct)
        if not math.isclose(config.ruin_threshold_pct, floor, rel_tol=0.0, abs_tol=1e-9):
            raise RobustnessError(
                "MonteCarloConfig.ruin_threshold_pct is the REMAINING-balance floor and "
                f"must equal 100 - ruin_critical_loss_pct = {floor!r}, got "
                f"{config.ruin_threshold_pct!r}"
            )


def _validate_cost_stress_order(config: MonteCarloConfig) -> None:
    """A declared cost stress is drawn per trade in the `cost` step, so that
    step must exist and run while every slot still holds its own trade: before
    `reorder` and `bootstrap`. A preceding `dropout` keeps trade order and its
    mask zeroes a dropped trade's cost. Never silently reordered."""
    if config.cost_stress is None:
        return
    methods = config.methods
    if "cost" not in methods:
        raise RobustnessError(
            "MonteCarloConfig.cost_stress is declared but methods has no 'cost' step; "
            "a declared stress is never silently skipped"
        )
    position = methods.index("cost")
    misplaced = [m for m in ("reorder", "bootstrap") if m in methods[:position]]
    if misplaced:
        raise RobustnessError(
            f"MonteCarloConfig.cost_stress requires the 'cost' step before {misplaced!r}: "
            "per-trade costs must stay with their own trades"
        )


def _require_finite_number(name: str, value: object) -> float:
    if not _is_numeric(value) or not math.isfinite(value):
        raise RobustnessError(
            f"MonteCarloRiskPolicy.{name} must be a finite number, got {value!r}"
        )
    return float(value)


@dataclass(frozen=True, slots=True)
class MonteCarloRiskPolicy:
    """A declared, versioned Monte Carlo acceptance policy (T2a).

    Every operational value is explicit and has no default: the operator
    supplies the drawdown budget, the adverse drawdown level it is read at,
    the minimum P10 net profit, and whether a ruin limit applies. Budget and
    profit are percentages of the same evidenced starting capital and cover
    the whole evaluated period. Ruin is two separate percentages: the
    critical LOSS (40 means a 60 % remaining-balance floor) and the maximum
    share of simulations allowed to reach it (5 means 0.05).
    """

    version: int
    max_drawdown_pct: float
    drawdown_percentile: int
    min_profit_p10_pct: float
    ruin_enabled: bool
    ruin_critical_loss_pct: float | None
    ruin_max_frequency_pct: float | None

    def __post_init__(self) -> None:
        if not _is_int(self.version) or self.version != MONTE_CARLO_RISK_POLICY_VERSION:
            raise RobustnessError(
                f"MonteCarloRiskPolicy.version must be {MONTE_CARLO_RISK_POLICY_VERSION}, "
                f"got {self.version!r} -- an unknown policy version is never evaluated"
            )
        budget = _require_finite_number("max_drawdown_pct", self.max_drawdown_pct)
        if not 0.0 < budget <= 100.0:
            raise RobustnessError(
                f"MonteCarloRiskPolicy.max_drawdown_pct must be within (0, 100], got {budget!r}"
            )
        if (
            not _is_int(self.drawdown_percentile)
            or self.drawdown_percentile not in POLICY_DRAWDOWN_PERCENTILES
        ):
            raise RobustnessError(
                "MonteCarloRiskPolicy.drawdown_percentile must be one of the persisted "
                f"levels {POLICY_DRAWDOWN_PERCENTILES!r}, got {self.drawdown_percentile!r}"
            )
        floor = _require_finite_number("min_profit_p10_pct", self.min_profit_p10_pct)
        if floor <= -100.0:
            raise RobustnessError(
                "MonteCarloRiskPolicy.min_profit_p10_pct must be greater than -100 "
                f"(losing the whole capital), got {floor!r}"
            )
        if not isinstance(self.ruin_enabled, bool):
            raise RobustnessError(
                f"MonteCarloRiskPolicy.ruin_enabled must be a boolean, got {self.ruin_enabled!r}"
            )
        if not self.ruin_enabled:
            if self.ruin_critical_loss_pct is not None or self.ruin_max_frequency_pct is not None:
                raise RobustnessError(
                    "MonteCarloRiskPolicy ruin values must be null when ruin_enabled is false"
                )
            return
        loss = _require_finite_number("ruin_critical_loss_pct", self.ruin_critical_loss_pct)
        if not 0.0 < loss < 100.0:
            raise RobustnessError(
                f"MonteCarloRiskPolicy.ruin_critical_loss_pct must be within (0, 100), got {loss!r}"
            )
        frequency = _require_finite_number("ruin_max_frequency_pct", self.ruin_max_frequency_pct)
        if not 0.0 <= frequency <= 100.0:
            raise RobustnessError(
                "MonteCarloRiskPolicy.ruin_max_frequency_pct must be within [0, 100], "
                f"got {frequency!r}"
            )


def _parse_risk_policy(raw: Mapping[object, object]) -> MonteCarloRiskPolicy:
    """Strict decoding: the version first, then the exact key set."""
    names = {item.name for item in fields(MonteCarloRiskPolicy)}
    if "version" in raw and raw["version"] != MONTE_CARLO_RISK_POLICY_VERSION:
        raise RobustnessError(
            f"MonteCarloConfig.risk_policy version {raw['version']!r} is not supported "
            f"(only version {MONTE_CARLO_RISK_POLICY_VERSION})"
        )
    missing = sorted(names - set(raw))
    unknown = sorted(str(key) for key in set(raw) - names)
    if missing or unknown:
        raise RobustnessError(
            "MonteCarloConfig.risk_policy must declare every value explicitly -- "
            f"missing {missing!r}, unknown {unknown!r}"
        )
    return MonteCarloRiskPolicy(**{name: raw[name] for name in names})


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
    # Optional declared policy. Absent means the legacy criterion, and an
    # absent value is omitted from every canonical serialization so legacy
    # pins, provenance and mission digests stay byte-identical.
    risk_policy: MonteCarloRiskPolicy | None = None
    # Optional declared additional adverse cost (T3b, `rtb.robustness.costs`).
    # Absent is omitted from every canonical serialization, like risk_policy.
    cost_stress: MonteCarloCostStress | None = None

    def __post_init__(self) -> None:
        if isinstance(self.cost_stress, Mapping):
            object.__setattr__(self, "cost_stress", parse_cost_stress(self.cost_stress))
        elif self.cost_stress is not None and not isinstance(
            self.cost_stress, MonteCarloCostStress
        ):
            raise RobustnessError(
                "MonteCarloConfig.cost_stress must be a mapping, a MonteCarloCostStress "
                f"or None, got {self.cost_stress!r}"
            )
        if isinstance(self.risk_policy, Mapping):
            object.__setattr__(self, "risk_policy", _parse_risk_policy(self.risk_policy))
        elif self.risk_policy is not None and not isinstance(
            self.risk_policy, MonteCarloRiskPolicy
        ):
            raise RobustnessError(
                "MonteCarloConfig.risk_policy must be a mapping, a MonteCarloRiskPolicy "
                f"or None, got {self.risk_policy!r}"
            )
        _validate(self)
        _validate_policy_consistency(self)
        _validate_cost_stress_order(self)
