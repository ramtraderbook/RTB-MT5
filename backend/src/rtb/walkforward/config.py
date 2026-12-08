"""`rtb.walkforward` configuration (change `campaign-walk-forward`, PR1,
task 1.2).

`WalkForwardConfig` is frozen and slotted -- fold generation and
orchestration are pure functions of `(train_start_utc, oos_start_utc,
config)`, no mutable global state (mirrors `rtb.robustness.config.
MonteCarloConfig`'s discipline). `__post_init__` validates fail-closed,
mirroring `MonteCarloConfig.__post_init__` (design decision "fail-closed
`__post_init__`... every rejection raises a typed error BEFORE any work
is attempted"): every rejection raises `rtb.walkforward.errors.
WalkForwardError` immediately at construction time, so an invalid
config can never reach `generate_fold_windows()` or
`run_walk_forward()` and fail partway through.

There is deliberately NO `seed` field anywhere on this config (design
decision "Determinism" -- "NO randomness anywhere ... walk-forward is
deterministic ORCHESTRATION over N individually-deterministic
backtests; adding a seed would imply nonexistent RNG").
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, fields
from enum import StrEnum

from rtb.serialization import canonical_json_matches
from rtb.walkforward.errors import FoldWindowError, WalkForwardError

__all__ = [
    "DEFAULT_MAX_FOLD_PROFIT_SHARE",
    "DEFAULT_MIN_TRADES_PER_FOLD",
    "DEFAULT_MIN_PROFITABLE_FOLD_FRACTION",
    "MAX_N_FOLDS",
    "ProfessionalWalkForwardConfig",
    "WalkForwardConfig",
    "WalkForwardMode",
]


class WalkForwardMode(StrEnum):
    ROLLING = "ROLLING"
    ANCHORED = "ANCHORED"


DEFAULT_MIN_PROFITABLE_FOLD_FRACTION = 0.6
"""Single source of truth for the default profitable-window fraction."""

DEFAULT_MAX_FOLD_PROFIT_SHARE = 0.65
"""Single source of truth for the default maximum window profit share."""

DEFAULT_MIN_TRADES_PER_FOLD = 10
"""Single source of truth for the minimum per-window trade evidence floor."""


@dataclass(frozen=True, slots=True)
class ProfessionalWalkForwardConfig:
    mode: WalkForwardMode
    n_windows: int
    train_days: int
    validation_days: int
    step_days: int
    min_trades_per_forward_window: int = DEFAULT_MIN_TRADES_PER_FOLD
    min_profitable_fold_fraction: float = DEFAULT_MIN_PROFITABLE_FOLD_FRACTION
    max_fold_profit_share: float = DEFAULT_MAX_FOLD_PROFIT_SHARE
    funnel_stage: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.funnel_stage, bool):
            raise FoldWindowError("funnel_stage must be a boolean")
        if not isinstance(self.mode, WalkForwardMode):
            raise FoldWindowError("mode must be a WalkForwardMode")
        for name in ("n_windows", "train_days", "validation_days", "step_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise FoldWindowError(f"{name} must be a positive integer")
        if (
            isinstance(self.min_trades_per_forward_window, bool)
            or not isinstance(self.min_trades_per_forward_window, int)
            or self.min_trades_per_forward_window < 1
        ):
            raise FoldWindowError("min_trades_per_forward_window must be a positive integer")
        for name in ("min_profitable_fold_fraction", "max_fold_profit_share"):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not (0.0 < value <= 1.0)
            ):
                raise FoldWindowError(f"{name} must be a non-bool number within (0, 1]")

    def canonical_json(self) -> str:
        values = dataclasses.asdict(self)
        if not self.funnel_stage:
            del values["funnel_stage"]
        return json.dumps(values, sort_keys=True, separators=(",", ":"), allow_nan=False)

    @classmethod
    def from_persisted_json(
        cls, value: str | Mapping[str, object]
    ) -> ProfessionalWalkForwardConfig:
        """Decode a historical immutable pin with dataclass defaults.

        The first five fields predate the three promotion thresholds.  A
        persisted configuration that omitted those thresholds must therefore
        reconstruct with the defaults in force at the time, while any stored
        explicit value still reaches the dataclass unchanged.  Field discovery
        is deliberately dataclass-driven so adding a future defaulted field
        does not require another hand-maintained decoder.
        """
        raw = cls._persisted_mapping(value)
        known = {field.name for field in fields(cls)}
        unknown = set(raw) - known
        if unknown:
            raise FoldWindowError(
                "persisted true walk-forward configuration has unknown key(s) "
                f"{sorted(unknown)!r}"
            )
        try:
            return cls(**{**raw, "mode": WalkForwardMode(raw.get("mode"))})
        except (TypeError, ValueError) as exc:
            raise FoldWindowError(
                "persisted true walk-forward configuration is malformed"
            ) from exc

    def matches_persisted_json(self, value: str | Mapping[str, object]) -> bool:
        """Match a current pin exactly, or a legacy pin after default expansion."""
        try:
            raw = self._persisted_mapping(value)
            decoded = type(self).from_persisted_json(raw)
        except FoldWindowError:
            return False
        current_fields = {field.name for field in fields(type(self))}
        if set(raw) == current_fields or (
            not self.funnel_stage and set(raw) == current_fields - {"funnel_stage"}
        ):
            return (
                canonical_json_matches(value, self.canonical_json())
                if isinstance(value, str)
                else decoded == self
            )
        legacy_fields = {
            field.name for field in fields(type(self)) if field.default is dataclasses.MISSING
        }
        return set(raw) == legacy_fields and decoded == self

    @staticmethod
    def _persisted_mapping(value: str | Mapping[str, object]) -> dict[str, object]:
        try:
            raw = json.loads(value) if isinstance(value, str) else dict(value)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise FoldWindowError("persisted true walk-forward configuration is malformed") from exc
        if not isinstance(raw, dict):
            raise FoldWindowError("persisted true walk-forward configuration must be an object")
        return raw

MAX_N_FOLDS = 20
"""Fail-closed wall-clock ceiling for `n_folds` (mirrors
`rtb.robustness.config.MAX_N_SIMULATIONS`'s OOM-ceiling reasoning, but
for wall-clock cost): each fold is ONE sequential `run_backtest()` call
against a real (or faked) MT5 strategy tester run -- an unbounded fold
count could make a single walk-forward evaluation take an unreasonable
amount of wall-clock time. Raise this constant deliberately, with a
reviewed reason, if a real use case needs more."""


def _is_int(value: object) -> bool:
    """A REAL int: `bool` is an `int` subclass in Python, and `True == 1`
    slips through every numeric comparison below unnoticed."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_whole_number(value: object) -> bool:
    """A real int, OR a float with no fractional part (`30.0`).

    The looser admission is deliberate and is NOT a weakening: `.
    is_integer()` is False for NaN and for both infinities, so this
    still closes the entire fail-open class the strict check closes. It
    differs only in accepting a value that ALREADY WORKED.

    That distinction matters because of where these fields are used.
    `min_fold_days` and `min_trades_per_fold` are only ever COMPARED
    (`folds.py`'s `fold_length_days < config.min_fold_days`,
    `runner.py`'s trade-count floor), so a float behaved identically to
    the equivalent int and an operator config carrying `"min_fold_days":
    30.0` drove campaigns correctly. Such a config was then pinned
    VERBATIM into the write-once `campaign_robustness_configs` row, and
    that pin is deliberately non-amendable (`docs/NON-GOALS.md` entry
    6): a resume drive must supply a config canonicalizing to the same
    JSON. Had this admission tightened to int-only, no constructible
    config could ever reproduce `30.0` again, the drive would be refused
    at `_load_configs` before any recovery path, and the campaign would
    be strandable for good -- the exact wedge class change
    `orchestrator-walkforward-preflight` exists to prevent, introduced
    by the fix meant to harden this module. Raised by one of two blind
    judges; the live database happens to carry no such row, which makes
    it a near miss rather than an averted outage.

    `n_folds` deliberately does NOT get this treatment: it reaches
    `range(config.n_folds)`, so a float there was ALWAYS a `TypeError`
    and no working campaign can have been pinned with one. Strict `int`
    strands nobody there.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and value.is_integer()


def _is_float(value: object) -> bool:
    """A real numeric, non-bool value. Ints are accepted for the fraction
    fields -- `min_profitable_fold_fraction=1` is a legitimate "every
    fold must be profitable"."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate(config: WalkForwardConfig) -> None:
    # TYPE FIRST, then range -- change `walkforward-config-nan-hardening`,
    # completing Judgment Day Phase-9 audit item CF4, which applied this
    # exact discipline to `rtb.sensitivity.config.SensitivityConfig` and
    # `rtb.optimization.config.OptimizationConfig` and left this sibling
    # out.
    #
    # The mechanism, because it decides which checks were already safe:
    # EVERY comparison against NaN is False. So the `not (a <= x <= b)`
    # form used by the range checks REJECTS a NaN (the inner test is
    # False, `not` makes it True), while a bare `x < k` ACCEPTS one --
    # `float('nan') < 1` is False. That is why `n_folds` and the two
    # fraction fields were already NaN-safe and `min_fold_days` /
    # `min_trades_per_fold` were not: not a difference in care, a
    # difference in comparison shape. Measured before this change:
    # `min_fold_days=nan` constructed fine and then made
    # `generate_fold_windows()` emit INVERTED (`from_date > to_date`)
    # windows instead of the documented `FoldWindowError`, and
    # `min_trades_per_fold=nan` vacated the per-fold evidence floor
    # (`0 < nan` is False, so no fold is ever rejected) -- fail-open.
    #
    # An explicit int/float type check subsumes the whole class rather
    # than the two spellings of it: an `int` can never be NaN, a `bool`
    # can never masquerade as `1`, and `n_folds=5.0` can no longer reach
    # `range()` and surface as an UNTYPED `TypeError` far downstream,
    # which this module's own docstring promises cannot happen.
    if not _is_int(config.n_folds) or not (2 <= config.n_folds <= MAX_N_FOLDS):
        raise WalkForwardError(
            f"WalkForwardConfig.n_folds must be an int within [2, {MAX_N_FOLDS}], "
            f"got {config.n_folds!r}"
        )
    if not _is_whole_number(config.min_fold_days) or config.min_fold_days < 1:
        raise WalkForwardError(
            "WalkForwardConfig.min_fold_days must be a whole number >= 1, got "
            f"{config.min_fold_days!r}"
        )
    if not _is_whole_number(config.min_trades_per_fold) or config.min_trades_per_fold < 1:
        raise WalkForwardError(
            "WalkForwardConfig.min_trades_per_fold must be a whole number >= 1, got "
            f"{config.min_trades_per_fold!r}"
        )
    if not _is_float(config.min_profitable_fold_fraction) or not (
        0.0 < config.min_profitable_fold_fraction <= 1.0
    ):
        raise WalkForwardError(
            "WalkForwardConfig.min_profitable_fold_fraction must be a non-bool "
            f"number within (0, 1], got {config.min_profitable_fold_fraction!r}"
        )
    if not _is_float(config.max_fold_profit_share) or not (
        0.0 < config.max_fold_profit_share <= 1.0
    ):
        raise WalkForwardError(
            "WalkForwardConfig.max_fold_profit_share must be a non-bool number "
            f"within (0, 1], got {config.max_fold_profit_share!r}"
        )


@dataclass(frozen=True, slots=True)
class WalkForwardConfig:
    n_folds: int = 5
    min_fold_days: int = 30
    min_trades_per_fold: int = DEFAULT_MIN_TRADES_PER_FOLD
    min_profitable_fold_fraction: float = DEFAULT_MIN_PROFITABLE_FOLD_FRACTION
    max_fold_profit_share: float = DEFAULT_MAX_FOLD_PROFIT_SHARE
    # NO seed field -- no randomness exists anywhere in walk-forward
    # orchestration (design decision "Determinism").

    def __post_init__(self) -> None:
        _validate(self)
