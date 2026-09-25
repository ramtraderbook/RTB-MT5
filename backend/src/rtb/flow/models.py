"""Typed pydantic v2 contract for `rtb.flow` (change
`rtb-flow-generation-front`, Slice 1) — `StrategyRequest` (the
structured-params + free-form-`logic` input a human/LLM authoring
session submits) and `StrategyDesign` (the auditable design contract
produced from it), plus every nested value type both reference.

Every model in this module shares ONE discipline (design § "Models"):
`model_config = ConfigDict(extra="forbid", frozen=True,
allow_inf_nan=False)` — unknown fields are rejected outright, instances
are immutable after construction, and non-finite floats (`inf`/`-inf`/
`nan`) are rejected wherever a `float` is accepted (mirrors
`rtb.campaign.limits.CampaignLimits.from_mapping()`'s finite-number
discipline). Enums are `StrEnum` (mirrors `rtb.registry.models.Mode`,
`rtb.campaign.states.CandidateState`).

This module is SHAPE/TYPE validation only (pydantic's own job); the
SEMANTIC policy layer (caps, redundancy, capability-tier rejection) is
`rtb.flow.validator.validate_strategy_design()` — deliberately kept
separate so pydantic stays a thin, testable shape gate (design decision
"Pure validator, policy separate from pydantic shape").

NO MQL5 trade-mutation symbol (`order_send`, a `CTrade` buy/sell call,
...) appears anywhere in this module — the audited kernel that
legitimately contains those lives OUTSIDE `backend/src/rtb`, under
`backend/mql5/kernel/` (`backend/tests/test_flow_kernel_layout.py`);
this package's own placement under `backend/src/rtb/flow` is itself
covered by the existing whole-tree structural source-scan in
`backend/tests/test_permissions.py`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

__all__ = [
    "AcceptanceExample",
    "CapabilityDefinition",
    "CapabilityTier",
    "ConditionScale",
    "Direction",
    "EvaluationTiming",
    "ExecutionSettings",
    "MarketSpec",
    "ParameterDefinition",
    "ParameterType",
    "PositionSizing",
    "PositionSizingMode",
    "SignalSpec",
    "StrategyDesign",
    "StrategyRequest",
    "TraceabilityEntry",
]

# The MT5 timeframe token set (`ENUM_TIMEFRAMES` short-form names,
# `M1`..`MN1`) — the exact vocabulary `StrategyRequest.timeframe` and
# `MarketSpec.timeframe` are validated against (design § "Models",
# `StrategyRequest.timeframe`).
_MT5_TIMEFRAMES: frozenset[str] = frozenset(
    {
        "M1", "M2", "M3", "M4", "M5", "M6", "M10", "M12", "M15", "M20", "M30",
        "H1", "H2", "H3", "H4", "H6", "H8", "H12",
        "D1", "W1", "MN1",
    }
)

# A legal MQL5 `input` identifier: leading letter/underscore, then up to
# 62 more letters/digits/underscores (63 chars total) — design §
# "Models", `ParameterDefinition.name`: these names become MQL5 `input`s
# AND `params_json` keys consumed by `rtb.optimization.grid` / the
# sensitivity gate.
_PARAMETER_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")

# `StrategyDesign.strategy_id`'s slug regex (design § "Models") — lower-
# case alnum/`_`/`-`, 3-64 chars, starting with an alnum.
_STRATEGY_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")

# Judgment Day fix round finding H1 (schema/minting hardening round,
# confirmed by blind judge A AND the reliability lens): IDENTICAL value
# to `rtb.flow.diagnostics._RESERVED_SENTINEL_KEY` (audit finding G5.4),
# duplicated here per the SAME module-local-constant convention
# `rtb.flow.validator`/`rtb.flow.semantics` use for their own mirrored
# condition-tolerance constants (R2-B, design-round2.md § R2-B, moved
# those constants OUT of this module entirely; documentation drift
# corrected round 3, design-round3.md § R3-6, item 5 -- this comment used
# to point at "the condition-tolerance constants above", which no longer
# exist in this file at all) -- `models.py` is
# the shape layer and must never import from a downstream consumer of
# its own shapes (`rtb.flow.diagnostics` parses the log THIS schema's
# designs eventually get verified against). Before this fix, nothing at
# the authoring or validation layer stopped a design from naming an
# acceptance-example condition `end`: `AcceptanceExample.conditions` was
# free-form `Mapping[str, float]` checked only for non-emptiness, and
# `rtb.flow.validator` reserves MQL5 `input` identifiers
# (`RESERVED_INPUT_NAMES`), never diagnostic payload keys. Such a design
# validated cleanly at authoring time, then failed EVERY diagnostic-log
# parse forever -- `_parse_payload()` rejects any `end` key outside its
# one legal position (the mandatory trailing sentinel), so a condition
# literally named `end` can never be observed, making the design
# structurally unverifiable from the moment it is minted and silently
# burning the semantic repair budget on feedback the generator has no
# lever to act on (the condition NAME is a design fact; the generator's
# only repair path, `write_project_file`, rewrites `.mq5` source, never
# the design's own `conditions` keys). Rejecting it HERE, at
# construction time, fails fast with a message that names the sentinel
# and the reason, instead of surfacing many turns later as opaque
# repair feedback the generator cannot act on. The two modules' copies
# of this literal MUST be kept in sync by hand;
# `backend/tests/test_flow_models.py` and
# `backend/tests/test_flow_diagnostics.py` both assert the exact string
# value to catch drift between them.
_RESERVED_DIAGNOSTIC_SENTINEL_KEY = "end"

# `exit` (change `rtb-flow-exit-verification`, design § "`exit` as
# condition name"): `rtb.flow.diagnostics`'s OPTIONAL reserved key
# (`_OPTIONAL_SIGNAL_EVAL_KEYS`), excluded from that parser's `conditions`
# loop exactly like `_RESERVED_DIAGNOSTIC_SENTINEL_KEY` above. The
# CONSTANT stays HERE (the shape layer owns the literal, drift-guarded
# against `rtb.flow.diagnostics._OPTIONAL_SIGNAL_EVAL_KEYS` by
# `test_flow_diagnostics.py`'s `TestReservedExitConditionKeyStaysInSync
# WithDiagnosticsOptionalKey`) even though the REFUSAL that uses it does
# not: unlike `_RESERVED_DIAGNOSTIC_SENTINEL_KEY`'s `end` refusal
# immediately above (H1, deliberately kept at construction time), the
# `exit` refusal moved to `rtb.flow.validator.
# validate_strategy_design_for_registration()` (Judgment Day CRITICAL 2,
# bounded fix round) -- see this file's `_conditions_nonempty_when_
# present()` for why re-running it on every read-back would brick an
# already-registered design, the identical R2-B failure mode B1/B3/B5
# were moved out of this module to avoid. `rtb.flow.validator` imports
# this constant directly rather than re-declaring a third copy.
_RESERVED_EXIT_CONDITION_KEY = "exit"

_MODEL_CONFIG = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Direction(StrEnum):
    """A trade direction a strategy may take.

    The MEMBER NAMES (`LONG`/`SHORT`) are the closed vocabulary the reusable
    strategy library declares and reports directions in
    (`rtb.strategy_library.models.LIBRARY_DIRECTIONS` is derived from them);
    the VALUES stay lowercase because they are the tokens this module has
    always validated."""

    LONG = "long"
    SHORT = "short"


def _direction_member(value: str) -> Direction | None:
    """The `Direction` member a declared direction token names, or `None`.

    Case-insensitive on purpose (a JSON declaration may legitimately arrive as
    `LONG`, `long` or `Long`), and anchored to the enum's own MEMBER NAMES so
    the accepted tokens cannot drift from the closed set: a new member becomes
    representable without an edit here, and an unknown token is still refused.
    """
    normalized = value.strip().upper()
    for member in Direction:
        if member.name == normalized:
            return member
    return None


class ParameterType(StrEnum):
    """A declared `ParameterDefinition`'s numeric MQL5 `input` type."""

    INT = "int"
    DOUBLE = "double"


class PositionSizingMode(StrEnum):
    """A `PositionSizing`'s primary sizing method — mutually exclusive
    with each other (`ContradictionError`/model-validator enforced)."""

    FIXED_LOT = "fixed_lot"
    FIXED_CASH_RISK = "fixed_cash_risk"


class EvaluationTiming(StrEnum):
    """When `ExecutionSettings.evaluate_on` gates strategy evaluation."""

    CLOSED_BAR = "closed_bar"
    TICK = "tick"


class CapabilityTier(StrEnum):
    """The verification tier a `CapabilityDefinition` requires. The
    registry decides WHAT LEVEL of verification a capability needs,
    never WHETHER it may be used — `sensitive` capabilities are
    rejected fail-closed by `rtb.flow.validator.validate_strategy_design()`
    (security policy, not this shape layer)."""

    AUDITED = "audited"
    NATIVE = "native"
    CUSTOM = "custom"
    SENSITIVE = "sensitive"


class ConditionScale(StrEnum):
    """A declared scale kind for one `AcceptanceExample.conditions` key
    (change `rtb-flow-condition-scale-declaration`, Slice A -- schema
    only, behavior-inert; change `rtb-flow-indicator-domain-declaration`,
    design.md § "Decision 2 (P0-1)", ADDS the three explicit-domain
    members below and marks `INDICATOR` LEGACY). `rtb.flow.semantics`
    keys the explicit `condition_tolerances` ceiling to this DECLARATION,
    never to the reading's own numeric magnitude -- magnitude
    discrimination was refuted (obs #3352; R2-S2 found that an undeclared
    0.02 tolerance against an EURUSD `close=1.085` condition silently
    accepted a ~217-pip window, ~10x the intended ~22-pip ceiling, because
    a magnitude-only heuristic cannot tell "a price near 1.085" from "an
    oscillator near 70" -- both numbers live in the same neighbourhood).

    `PRICE` is a raw instrument quote (proportional ceiling, unchanged by
    this member's own addition). `ZERO_CENTERED` is a scale-free reading
    centered near zero: its ceiling is the R2-C near-zero constant ONLY
    while the reading is genuinely near zero, and price-grade
    proportional above that (change
    `flow-zero-centered-magnitude-aware`). It was flat at every
    magnitude until then, which made DECLARING it looser than declaring
    nothing -- the property that retired `_INDICATOR_SCALE_CEILING`. It
    now equals the undeclared ceiling exactly, so it buys no extra
    window at any reading.

    `PERCENT_0_100`, `UNIT_INTERVAL`, `CORRELATION` are explicit-domain
    members (change `rtb-flow-indicator-domain-declaration`, resolving
    Judgment Day escalated finding P0-1, proposal.md): each is bound to a
    FIXED numeric domain the CODEBASE owns -- `[0, 100]`, `[0, 1]`,
    `[-1, 1]` respectively. An author selects a MEMBER, never a domain,
    so the derived ceiling (1% of the domain's width, additionally
    clamped so the two-sided acceptance window stays inside the domain --
    `rtb.flow.semantics._explicit_condition_tolerance_ceiling()`) can
    never be widened by declaration. `PERCENT_0_100` reproduces the
    retired flat `1.0` `INDICATOR` ceiling EXACTLY for the RSI/Stochastic/
    MFI/Williams %R family it was designed around, so this is a
    re-derivation of the intended behaviour, not a re-tuning of it.

    `INDICATOR` is LEGACY (change `rtb-flow-indicator-domain-declaration`,
    P0-1): an under-specified NAME attached to an over-specified flat
    ceiling -- "it is an indicator" said nothing about WHICH bounded
    family, so an honest declaration on a normalised 0-1 stochastic or a
    `[-1, 1]` correlation bought a window wider than the reading's ENTIRE
    range, every possible value matched, and the condition asserted
    nothing. It remains a legal, constructible enum value FOREVER (R2-B
    lesson: any stored `design_json` carrying it must remain constructible
    via `model_validate_json()` -- `extra="forbid"` + write-once `design_
    json`, migration 016, means removal would permanently brick that row
    with no repair path). Its refusal lives ONLY in `rtb.flow.validator.
    validate_strategy_design_for_registration()` -- NEVER here, and NEVER
    on read-back; at evaluation it falls through to the same fail-closed
    strict `price`-grade ceiling an undeclared key gets (`rtb.flow.
    semantics._explicit_condition_tolerance_ceiling()`), which is NEVER
    LOOSER than the retired flat `1.0` -- strictly stricter for every
    `|expected| < 500`, equal to it at and above that threshold (see that
    function's own fallback-branch comment for the verified numbers) --
    and can therefore only ever shrink a match set, never grow it.

    UNBOUNDED readings -- no true range, e.g. CCI (routinely exceeds
    `+/-100`) or the MACD line -- belong to NEITHER a bounded-domain
    member NOR `indicator` (change `rtb-flow-earned-ceiling-and-
    evidence-floor`, design.md § "Decision 3 (F3)"): the existing
    vocabulary already serves them, nothing said so before this note.

    An unbounded reading that stays away from zero belongs to `price`
    (0.2% of the reading -- proportional, unit-invariant, no outer
    clamp -- e.g. CCI `150.0` -> `0.3`). An unbounded reading that
    crosses zero belongs to `zero_centered`. Its ceiling is the flat
    near-zero constant only WHILE the reading is near zero -- where
    proportionality has nothing to be proportional to -- and price-grade
    proportional above that (change `flow-zero-centered-magnitude-aware`;
    a MACD line reading `0.02` therefore gets `4e-05`, not `0.1`). Read
    this as routing advice, not as a wider window: `zero_centered` is
    numerically identical to declaring no scale at all.

    NO member is added for an unbounded oscillator (CCI, the MACD line):
    a member declaring a fabricated domain (e.g. `[-200, 200]` for CCI,
    which has no true range at all) would be the CODEBASE making exactly
    the kind of false domain declaration Decision 1 (F1) exists to
    neutralise, and a member with a hand-picked flat ceiling would
    reintroduce the retired `_INDICATOR_SCALE_CEILING` defect (P0-1).

    Declared here, in the shape layer, so `rtb.flow.validator` and `rtb.
    flow.semantics` (which never cross-import each other) both import the
    SAME enum from their shared ancestor instead of maintaining two
    independent copies."""

    PRICE = "price"
    INDICATOR = "indicator"
    ZERO_CENTERED = "zero_centered"
    PERCENT_0_100 = "percent_0_100"
    UNIT_INTERVAL = "unit_interval"
    CORRELATION = "correlation"


def _validate_timeframe(value: str) -> str:
    if value not in _MT5_TIMEFRAMES:
        raise ValueError(
            f"timeframe must be one of the MT5 timeframe tokens {sorted(_MT5_TIMEFRAMES)!r}, "
            f"got {value!r}"
        )
    return value


def _validate_nonempty(value: str, *, field_name: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must be a non-empty string")
    return stripped


def _reject_bool[T](value: T, *, field_name: str) -> T:
    """Rejects `bool` for a numeric field (Judgment Day audit finding 1)
    -- mirrors the `isinstance(x, bool)` guard convention already
    established by `rtb.optimization.grid`/`config` and
    `rtb.campaign.limits`: `bool` is a `int` subclass in Python, so an
    ordinary `isinstance(x, (int, float))` check silently accepts
    `True`/`False` as `1`/`0` unless explicitly excluded first. Must run
    as a `mode="before"` field validator -- pydantic's own numeric
    coercion turns `True`/`False` into `1`/`1.0` before any
    `mode="after"` validator would see them."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must not be a bool, got {value!r}")
    return value


class PositionSizing(BaseModel):
    """Position-sizing declaration: exactly one primary method
    (`fixed_lot` XOR `fixed_cash_risk`), with `min_lot`/`max_lot`
    always-permitted clamps (design § "Models")."""

    model_config = _MODEL_CONFIG

    mode: PositionSizingMode
    risk_per_trade: float | None = None
    fixed_lot: float | None = None
    min_lot: float | None = None
    max_lot: float | None = None

    @field_validator("risk_per_trade", "fixed_lot", "min_lot", "max_lot", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: object, info: ValidationInfo) -> object:
        # `mode="before"` -- pydantic's own `int`/`float` coercion
        # silently turns `True`/`False` into `1`/`1.0` before an
        # `mode="after"` validator would ever see it, so the bool check
        # MUST run on the raw, pre-coercion input (Judgment Day audit
        # finding 1).
        if value is None:
            return value
        return _reject_bool(value, field_name=info.field_name)

    @model_validator(mode="after")
    def _check_sizing_mode(self) -> PositionSizing:
        if self.mode is PositionSizingMode.FIXED_CASH_RISK:
            if self.risk_per_trade is None or self.risk_per_trade <= 0:
                raise ValueError(
                    "PositionSizing.mode == fixed_cash_risk requires risk_per_trade > 0"
                )
            if self.fixed_lot is not None:
                raise ValueError(
                    "PositionSizing.mode == fixed_cash_risk must not also declare fixed_lot"
                )
        elif self.mode is PositionSizingMode.FIXED_LOT:
            if self.fixed_lot is None or self.fixed_lot <= 0:
                raise ValueError("PositionSizing.mode == fixed_lot requires fixed_lot > 0")
            if self.risk_per_trade is not None:
                raise ValueError(
                    "PositionSizing.mode == fixed_lot must not also declare risk_per_trade"
                )
        if self.min_lot is not None and self.min_lot <= 0:
            raise ValueError(f"PositionSizing.min_lot must be > 0, got {self.min_lot!r}")
        if self.max_lot is not None and self.max_lot <= 0:
            raise ValueError(f"PositionSizing.max_lot must be > 0, got {self.max_lot!r}")
        if (
            self.min_lot is not None
            and self.max_lot is not None
            and self.min_lot > self.max_lot
        ):
            raise ValueError(
                f"PositionSizing.min_lot ({self.min_lot!r}) must be <= max_lot "
                f"({self.max_lot!r})"
            )
        return self


class ExecutionSettings(BaseModel):
    """Evaluation timing + concurrent-position ceiling."""

    model_config = _MODEL_CONFIG

    evaluate_on: EvaluationTiming
    max_positions: int = Field(ge=1)
    max_continuous_exposure_bars: int | None = Field(default=None, ge=1)

    @field_validator("max_positions", mode="before")
    @classmethod
    def _max_positions_not_bool(cls, value: object) -> object:
        return _reject_bool(value, field_name="max_positions")

    @field_validator("max_continuous_exposure_bars", mode="before")
    @classmethod
    def _max_continuous_exposure_bars_not_bool(cls, value: object) -> object:
        """Optional DECLARED ceiling on how many consecutive bars the
        strategy may stay CONTINUOUSLY IN THE MARKET, enforced by
        `rtb.flow.semantics`' continuous-exposure structural check.

        Read the name literally: this bounds UNINTERRUPTED EXPOSURE, not
        the lifetime of any individual position, and the distinction is
        load-bearing rather than pedantic. `SignalEvalRecord` carries
        only the AGGREGATE `own_count`; no position identity reaches the
        semantic layer at all. So two positions that overlap, or that
        abut without a bar in between on which nothing was open, are
        indistinguishable from one long position and count as a single
        exposure run. Under `max_positions > 1` that is the common case,
        and it is the measurement behaving correctly -- an earlier draft
        of this field called itself a per-position holding ceiling, which
        the telemetry cannot support and which would have refused
        designs whose every individual position honoured the bound.

        The detection power that motivated the field is unaffected for
        the designs it is meant for: a strategy whose exit rule has
        stopped firing shows one uninterrupted run orders of magnitude
        past any sane ceiling (545 bars, measured).

        The converse is NOT that only a broken design produces a long
        run. A legitimate always-in-market design -- stop-and-reverse,
        say -- abuts every position against the next with no flat bar
        between them, so its exposure run is the whole window while every
        exit fires exactly as declared. Such a design should simply not
        declare a ceiling; leaving it undeclared is the supported answer,
        not a workaround.

        Declared rather than inferred, for the reason the whole
        condition-scale line of changes settled: nothing about a design
        lets the codebase GUESS how long continuous exposure is allowed
        to last. A trend follower legitimately stays in for months; a
        mean-reversion rule that exits "at the first close above the
        previous high" cannot legitimately stay in for two years. The
        two are indistinguishable from the telemetry alone, so the
        author states the bound and the checker enforces it.

        UNDECLARED (`None`) leaves the check inert -- it is not a
        fail-closed default, deliberately. Every design registered
        before this field existed carries `None`, and refusing them on
        read-back would make stored designs unconstructible, which the
        R2-B read-back rule forbids.

        No `schema_version` gate, and that departure from
        `condition_scales`' precedent is intentional rather than an
        oversight. The version gate exists there because a declared
        scale CHANGES how an already-present field
        (`condition_tolerances`) is interpreted, so an author had to
        opt in to new semantics for old data. This field interprets
        nothing that already exists: absent means no check, present
        means the check the author just asked for. A second explicit
        act would buy nothing."""
        return _reject_bool(value, field_name="max_continuous_exposure_bars")


class MarketSpec(BaseModel):
    """The `symbol` + `timeframe` a `StrategyDesign` targets (design §
    "Models", `StrategyDesign.market`)."""

    model_config = _MODEL_CONFIG

    symbol: str
    timeframe: str

    @field_validator("symbol")
    @classmethod
    def _symbol_nonempty(cls, value: str) -> str:
        return _validate_nonempty(value, field_name="symbol")

    @field_validator("timeframe")
    @classmethod
    def _timeframe_valid(cls, value: str) -> str:
        return _validate_timeframe(value)


class StrategyRequest(BaseModel):
    """The structured-params + free-form-`logic` input a human/LLM
    authoring session submits (design § "Models")."""

    model_config = _MODEL_CONFIG

    symbol: str
    timeframe: str
    directions: frozenset[Direction]
    reference_capital: float = Field(gt=0)
    position_sizing: PositionSizing
    execution: ExecutionSettings
    logic: str

    @field_validator("symbol")
    @classmethod
    def _symbol_nonempty(cls, value: str) -> str:
        return _validate_nonempty(value, field_name="symbol")

    @field_validator("timeframe")
    @classmethod
    def _timeframe_valid(cls, value: str) -> str:
        return _validate_timeframe(value)

    @field_validator("reference_capital", mode="before")
    @classmethod
    def _reference_capital_not_bool(cls, value: object) -> object:
        return _reject_bool(value, field_name="reference_capital")

    @field_validator("logic")
    @classmethod
    def _logic_nonempty(cls, value: str) -> str:
        return _validate_nonempty(value, field_name="logic")

    @field_validator("directions")
    @classmethod
    def _directions_nonempty(cls, value: frozenset[Direction]) -> frozenset[Direction]:
        if not value:
            raise ValueError("directions must be non-empty")
        return value


class ParameterDefinition(BaseModel):
    """One declared strategy parameter — becomes an MQL5 `input` (same
    `name`, `type`, `default`) AND a `params_json` key the existing
    optimization (9b) and sensitivity (Phase 5) engines can perturb
    (design § "Models")."""

    model_config = _MODEL_CONFIG

    name: str
    type: ParameterType
    default: int | float
    minimum: int | float
    maximum: int | float
    step: int | float
    optimizable: bool

    @field_validator("name")
    @classmethod
    def _name_is_legal_mql5_identifier(cls, value: str) -> str:
        if not _PARAMETER_NAME_PATTERN.fullmatch(value):
            raise ValueError(
                f"name {value!r} is not a legal MQL5 input identifier -- must match "
                f"{_PARAMETER_NAME_PATTERN.pattern!r}"
            )
        return value

    @field_validator("default", "minimum", "maximum", "step", mode="before")
    @classmethod
    def _numeric_field_not_bool(cls, value: object, info: ValidationInfo) -> object:
        return _reject_bool(value, field_name=info.field_name)

    @model_validator(mode="after")
    def _check_int_integrality(self) -> ParameterDefinition:
        if self.type is ParameterType.INT:
            for field_name in ("default", "minimum", "maximum", "step"):
                value = getattr(self, field_name)
                if isinstance(value, float):
                    if not value.is_integer():
                        raise ValueError(
                            f"ParameterDefinition({self.name!r}).{field_name} = {value!r} is "
                            "not integral, but type == int"
                        )
                    # Canonicalize an integral float (e.g. `14.0`) to
                    # `int` (`14`) so the representation consumed by
                    # `rtb.optimization.grid` / MQL5 `input int` is
                    # unambiguous (Judgment Day audit finding 3).
                    object.__setattr__(self, field_name, int(value))
        return self


class CapabilityDefinition(BaseModel):
    """One required MQL5 capability and the verification tier its
    registry entry places it in (design § "Models")."""

    model_config = _MODEL_CONFIG

    name: str
    tier: CapabilityTier
    rationale: str


class AcceptanceExample(BaseModel):
    """One given/expect acceptance example (design § "Models"). Slice 1
    shipped these as prose-only; Slice 3 (change `rtb-flow-generation-
    front`, design-slice3.md § "Model extension") ADDITIVELY extends
    this with three optional fields so an example may ALSO carry a
    machine-checkable, log-replay-verifiable claim: `conditions` (the
    indicator readings a matching bar must satisfy) plus
    `expected_long_signal`/`expected_short_signal` (the direction that
    match must produce). Every field defaults `None`, so every EXISTING
    Slice 1 prose-only construction (`example_id`, `given`, `expect`
    only) remains valid, unchanged, and `is_structured is False`.

    ## Choosing an example: it must be a bar the MARKET produces

    An example whose `conditions` describe a bar the instrument never
    prints costs nothing and buys nothing. It is not wrong -- it reports
    `ExampleVerdict.NOT_OBSERVED` with a match count of zero, which is
    the honest verdict and never a false verification -- but it
    contributes no evidence, and it will contribute none on the next run
    either, because the reason is the instrument rather than the window.

    Measured, and this is why the note exists: a design declared
    `no-entry-when-risk-cannot-be-sized`, asserting no long signal when
    a breakout could not be sized at the declared cash risk. It matched
    ZERO bars across ten in-sample runs on two timeframes. For it to
    match, `2 * ATR` on EURUSD would have to exceed roughly 500 pips --
    which does not happen on H1 or H4, so one of seven examples was
    permanently inert while looking exactly like the other six in the
    design.

    The heuristic that would have caught it before authoring: state the
    market condition in words and ask how often the instrument has
    printed it. "RSI below 15 in an uptrend" happens weekly; "an ATR
    fifty times its normal size" does not happen at all. Prefer the
    boundary the design actually operates near.

    Nothing here refuses such an example, deliberately. A condition that
    is unreachable on one instrument may be routine on another (that same
    sizing example is reachable on an instrument whose stop distance can
    genuinely outrun the risk budget), and the shape layer cannot know
    the market. `example_match_counts` in the `verify_semantic` and
    `freeze_and_mint` payloads reports the count per example; a zero
    there is the signal, and it is worth reading before spending another
    round on the design.

    `conditions` set without either expectation, or either expectation
    set without `conditions`, is a half-specified example -- rejected
    HERE, at the SHAPE layer, so `rtb.flow.semantics.evaluate_semantics()`
    never has to reason about that ambiguity itself.

    `condition_tolerances` (audit finding G2.4, design-slice3.md §
    "Condition-matching tolerance") ADDITIVELY extends this with a
    fourth optional field: an explicit, per-condition-key absolute
    match tolerance. `rtb.flow.semantics._condition_matches()` can only
    GUESS a match window from `expected`'s bare magnitude, and that
    guess cannot, by construction, distinguish "an FX price near 1.085"
    (needs a sub-pip window) from "an oscillator near 70" (needs about
    one whole unit) -- both live in the SAME numeric neighbourhood a
    magnitude-only heuristic can see. A design that knows the precision
    its own claim carries can say so explicitly here, keyed identically
    to `conditions` (mirrors that field's own shape), rather than
    depending on a module-wide default tuned for one scale to also be
    safe for every other. Every key present here MUST also be a key of
    `conditions` -- a tolerance for a condition the example never
    declares is meaningless. Every value MUST be a strictly positive,
    finite, non-bool number.

    A PROPORTIONAL ceiling on every `condition_tolerances` value, keyed
    to that key's own `conditions[key]` reading, is enforced -- but NOT
    here. R2-B (CRITICAL, design-round2.md § R2-B) moved that ceiling
    check (cross-agent Judgment Day round 1, findings B1+B2) OUT of this
    shape layer entirely, into `rtb.flow.validator.validate_strategy_
    design_for_registration()`: a `model_validator` HERE runs on every
    construction, INCLUDING `StrategyDesign.model_validate_json(record.
    design_json)` at every `verify_*`/`freeze_and_mint` read-back
    (`verification.py`'s `_load_design`) -- so tightening this ceiling
    (as round 1 did, replacing a flat 1.0 with a per-key proportional
    formula) permanently bricked any already-registered design whose
    stored `condition_tolerances` value was legal under the OLD ceiling
    but not the new one, with no repair path once migration 016 made
    `design_json` write-once. Read-back IS construction; round 1's own
    "Migration impact" note claiming otherwise (design.md, superseded by
    design-round2.md § R2-B) was wrong. `rtb.flow.semantics.
    _condition_matches()` still floors the effective tolerance at its own
    absolute tolerance and independently clamps to the identical per-key
    proportional ceiling `validate_strategy_design_for_registration()`
    enforces at authoring time -- a grandfathered design that predates
    the ceiling simply gets clamped there instead of rejected here,
    closing the same dishonest-verdict hole without bricking anything
    already registered."""

    model_config = _MODEL_CONFIG

    example_id: str
    given: str
    expect: str
    conditions: Mapping[str, float] | None = None
    expected_long_signal: bool | None = None
    expected_short_signal: bool | None = None
    # `expected_exit` (change `rtb-flow-exit-verification`, design §
    # "Design Contract Supports an Optional Exit Expectation"). Additive
    # and optional, same class/shape rules as `expected_long_signal`/
    # `expected_short_signal` above: joins `structured_intent` in
    # `_check_structured_consistency` below, so `conditions` set with
    # ONLY `expected_exit` set (no long/short expectation) is a valid,
    # structured example, and `expected_exit` set without `conditions` is
    # rejected exactly like its siblings.
    #
    # ROLLBACK GATE (design.md § "Migration / Rollout"): `model_config =
    # _MODEL_CONFIG` above is `extra="forbid"` and `strategy_designs.
    # design_json` is write-once (migration 016), so once ANY row is
    # persisted with an `expected_exit` key, this field can never be
    # removed -- only refused at registration (legacy-`indicator`
    # precedent). Before removing it, run:
    #   SELECT COUNT(*) FROM strategy_designs
    #   WHERE design_json LIKE '%expected_exit%'
    # A non-zero count means this field is already load-bearing.
    expected_exit: bool | None = None
    condition_tolerances: Mapping[str, float] | None = None
    # `condition_scales` (change `rtb-flow-condition-scale-declaration`,
    # Slice A -- schema only, behavior-inert: no module under
    # `backend/src/rtb` reads this field yet; Slice B is the enforcement
    # half). OPTIONAL and additive, same class as `condition_tolerances`
    # above -- an already-registered design's stored `design_json` never
    # contains it, so its ABSENCE triggers no validator here (see
    # `_check_structured_consistency` below), keeping every pre-change
    # row constructible via `StrategyDesign.model_validate_json()`
    # forever.
    #
    # ROLLBACK GATE (design.md § "Decision 3: `extra="forbid"` rollback"):
    # `model_config = _MODEL_CONFIG` above is `extra="forbid"`, so once
    # ANY `strategy_designs.design_json` row is persisted WITH a
    # `condition_scales` key, this field (and this whole Slice A commit)
    # MUST NOT be reverted -- read-back of that row via `model_validate_
    # json()` would then reject the unrecognized `condition_scales` key
    # outright, permanently bricking that design (write-once `design_
    # json`, migration 016, no repair path). Before reverting Slice A,
    # run:
    #   SELECT COUNT(*) FROM strategy_designs
    #   WHERE design_json LIKE '%condition_scales%'
    # A non-zero count means this field is already load-bearing for a
    # stored design and Slice A is permanently one-way.
    condition_scales: Mapping[str, ConditionScale] | None = None

    @field_validator("conditions", mode="before")
    @classmethod
    def _conditions_values_not_bool(cls, value: object) -> object:
        """B4 (cross-agent Judgment Day round 1, tasks.md 2.3):
        `conditions={"rsi": True}` used to coerce silently to `{"rsi":
        1.0}` -- pydantic's own numeric coercion treats `bool` as an
        `int` subclass, so a design author's typo (or an LLM's
        occasional confusion between a boolean flag and a numeric
        reading) produced a condition that looked like an ordinary float
        reading everywhere downstream, with no signal anything unusual
        happened. Mirrors `_condition_tolerances_values_not_bool` below
        EXACTLY (same rationale, same `mode="before"` requirement --
        pydantic's own coercion runs BEFORE a `mode="after"`/plain
        `field_validator` would ever see the raw `True`/`False`).

        DELIBERATELY NOT MOVED by R2-B (design-round2.md § R2-B), unlike
        B1/B5: design-round2.md grouped B4 with the ceiling/contradiction
        rules that brick a grandfathered design on read-back, but B4 does
        not share that failure mode and CANNOT be relocated to a post-
        construction check without silently disabling it. A `mode=
        "before"` validator is the ONLY place `True`/`False` is still
        distinguishable from `1.0`/`0.0` -- pydantic's own coercion has
        already collapsed a bool into a `float` by the time ANY
        `model_validator`/downstream function could inspect the field,
        and that coercion happens at the design's FIRST construction, so
        `design_json` itself can never contain a raw JSON boolean in
        this position in the first place (either this check rejected it
        before it was ever persisted, or -- pre-round-1 -- it was already
        silently coerced to a float before being persisted). Read-back
        can therefore never re-trigger this specific check: there is no
        bool left in stored bytes for it to find. Keeping it here is
        correct, not merely convenient."""
        if isinstance(value, Mapping):
            for key, raw in value.items():
                if isinstance(raw, bool):
                    raise ValueError(
                        f"AcceptanceExample.conditions[{key!r}] must not be a bool, got {raw!r}"
                    )
        return value

    @field_validator("conditions")
    @classmethod
    def _conditions_nonempty_when_present(
        cls, value: Mapping[str, float] | None
    ) -> Mapping[str, float] | None:
        if value is not None and not value:
            raise ValueError(
                "AcceptanceExample.conditions must be None or a non-empty mapping -- an "
                "empty dict has nothing to match a bar's readings against"
            )
        # H1: `end` is `rtb.flow.diagnostics`'s reserved sentinel key --
        # legal ONLY as the parser's own mandatory trailing `end=1`
        # payload segment, never as an ordinary indicator reading. A
        # condition named `end` would validate here and then fail every
        # diagnostic-log parse forever, making the design structurally
        # unverifiable (see `_RESERVED_DIAGNOSTIC_SENTINEL_KEY`'s own
        # comment above for the full rationale). Rejected at the SHAPE
        # layer, at construction time, rather than left to surface as
        # opaque repair feedback many turns later.
        if value is not None and _RESERVED_DIAGNOSTIC_SENTINEL_KEY in value:
            raise ValueError(
                f"AcceptanceExample.conditions must not use the key "
                f"{_RESERVED_DIAGNOSTIC_SENTINEL_KEY!r} -- it is rtb.flow.diagnostics's "
                "reserved sentinel key, legal ONLY as the parser's own mandatory trailing "
                "'end=1' payload segment (audit finding G5.4); a condition named "
                f"{_RESERVED_DIAGNOSTIC_SENTINEL_KEY!r} would validate here but then be "
                "rejected by every diagnostic-log parse forever, making this design "
                "permanently unverifiable (Judgment Day fix round finding H1)"
            )
        # `exit` (change `rtb-flow-exit-verification`, design §
        # "`exit` as condition name") USED TO be refused HERE, mirroring
        # the `end` refusal immediately above -- but unlike `end`
        # (H1, kept here deliberately: see that refusal's own comment),
        # this one round-trips through EVERY `StrategyDesign.model_
        # validate_json()` read-back exactly like B1/B3/B5 did (this
        # module's own `_RESERVED_EXIT_CONDITION_KEY` above), which is
        # the identical R2-B failure mode those three were moved out of
        # `models.py` to avoid (Judgment Day CRITICAL 2, this bounded fix
        # round): a design registered before this rule existed, whose
        # conditions legitimately used `exit` as an ordinary key name,
        # would become permanently unconstructible the moment it was
        # next read back, with no repair path once migration 016 made
        # `design_json` write-once. Moved to `rtb.flow.validator.
        # validate_strategy_design_for_registration()` -- see that
        # module's `_check_exit_condition_key_not_used_as_condition_
        # name()` for the refusal itself. `test_flow_models.py`'s
        # `TestAcceptanceExampleExpectedExitExtension` now PINS that
        # construction alone no longer rejects this key.
        return value

    @field_validator("condition_tolerances", mode="before")
    @classmethod
    def _condition_tolerances_values_not_bool(cls, value: object) -> object:
        # `mode="before"` -- pydantic's own numeric coercion turns
        # `True`/`False` into `1`/`1.0` before an `mode="after"`
        # validator would ever see them (mirrors `_reject_bool_numeric`
        # on `PositionSizing` above).
        if isinstance(value, Mapping):
            for key, raw in value.items():
                if isinstance(raw, bool):
                    raise ValueError(
                        f"AcceptanceExample.condition_tolerances[{key!r}] must not be a bool, "
                        f"got {raw!r}"
                    )
        return value

    @field_validator("condition_tolerances")
    @classmethod
    def _condition_tolerances_nonempty_and_positive(
        cls, value: Mapping[str, float] | None
    ) -> Mapping[str, float] | None:
        if value is None:
            return value
        if not value:
            raise ValueError(
                "AcceptanceExample.condition_tolerances must be None or a non-empty mapping -- "
                "an empty dict declares precision for nothing"
            )
        non_positive = {key: v for key, v in value.items() if not v > 0}
        if non_positive:
            raise ValueError(
                f"AcceptanceExample.condition_tolerances values must all be > 0, got "
                f"{non_positive!r} -- a non-positive tolerance can never widen a match window"
            )
        # The scale-PROPORTIONAL ceiling (cross-agent Judgment Day round
        # 1, findings B1+B2) is enforced separately, at the authoring/
        # registration boundary -- `rtb.flow.validator.validate_
        # strategy_design_for_registration()`'s `_check_condition_
        # tolerance_ceiling()` -- NOT here. R2-B (CRITICAL, design-
        # round2.md § R2-B) moved it out of this shape layer entirely: a
        # `model_validator` here ran on EVERY construction, including
        # read-back from a write-once, already-registered `design_json`,
        # which permanently bricked a previously-legal stored design the
        # moment this ceiling tightened. See `rtb.flow.validator`'s own
        # module docstring for the full rationale.
        return value

    @field_validator("condition_scales")
    @classmethod
    def _condition_scales_nonempty_when_present(
        cls, value: Mapping[str, ConditionScale] | None
    ) -> Mapping[str, ConditionScale] | None:
        if value is not None and not value:
            raise ValueError(
                "AcceptanceExample.condition_scales must be None or a non-empty mapping -- "
                "an empty dict declares a scale for nothing"
            )
        return value

    @model_validator(mode="after")
    def _check_structured_consistency(self) -> AcceptanceExample:
        # `expected_exit` (change `rtb-flow-exit-verification`) joins
        # `structured_intent` on equal footing with its long/short
        # siblings -- `conditions` set with ONLY `expected_exit` set is a
        # valid, structured, exit-only example.
        structured_intent = (
            self.expected_long_signal is not None
            or self.expected_short_signal is not None
            or self.expected_exit is not None
        )
        if self.conditions is not None and not structured_intent:
            raise ValueError(
                "AcceptanceExample.conditions is set but none of expected_long_signal, "
                "expected_short_signal, or expected_exit is set -- conditions without an "
                "expectation is meaningless (nothing to assert once a matching bar is found)"
            )
        if structured_intent and self.conditions is None:
            raise ValueError(
                "AcceptanceExample declares expected_long_signal/expected_short_signal/"
                "expected_exit but conditions is None -- an expectation with nothing to locate "
                "matching bars by"
            )
        # B5 (cross-agent Judgment Day round 1, tasks.md 2.4) used to be
        # enforced HERE -- both `expected_long_signal`/`expected_short_
        # signal` set to the SAME value is a mutually contradictory (or
        # discrimination-free) expectation. R2-B (CRITICAL, design-
        # round2.md § R2-B) moved it OUT of this shape layer: unlike B4
        # above, `bool` fields round-trip losslessly through JSON (no
        # coercion erases the information), so a design that legitimately
        # carried this shape under the PRE-round-1 contract would re-fail
        # this check on EVERY read-back (`StrategyDesign.model_validate_
        # json()` at every `verify_*`/`freeze_and_mint` call), forever,
        # once migration 016 made `design_json` write-once. B5 now lives
        # in `rtb.flow.validator.validate_strategy_design_for_
        # registration()`, applied only at the authoring/registration
        # boundary, never on read-back.
        if self.condition_tolerances is not None:
            if self.conditions is None:
                raise ValueError(
                    "AcceptanceExample.condition_tolerances is set but conditions is None -- "
                    "a tolerance has nothing to attach precision to"
                )
            unknown_keys = set(self.condition_tolerances) - set(self.conditions)
            if unknown_keys:
                raise ValueError(
                    f"AcceptanceExample.condition_tolerances declares key(s) "
                    f"{sorted(unknown_keys)!r} that are not also in conditions "
                    f"{sorted(self.conditions)!r} -- a tolerance for a condition the example "
                    "never declares is meaningless"
                )
        # `condition_scales` (Slice A, change `rtb-flow-condition-scale-
        # declaration`): same subset-of-`conditions` shape check as
        # `condition_tolerances` immediately above, and same read-back-
        # safe class -- established at first construction, round-trips
        # losslessly through JSON, and this rule is never tightened after
        # the fact (design.md "File Changes" row for `models.py`). When
        # `condition_scales` is absent (`None`), NOTHING here fires --
        # the whole point of Slice A being behavior-inert.
        if self.condition_scales is not None:
            if self.conditions is None:
                raise ValueError(
                    "AcceptanceExample.condition_scales is set but conditions is None -- "
                    "a scale declaration has nothing to attach precision context to"
                )
            unknown_scale_keys = set(self.condition_scales) - set(self.conditions)
            if unknown_scale_keys:
                raise ValueError(
                    f"AcceptanceExample.condition_scales declares key(s) "
                    f"{sorted(unknown_scale_keys)!r} that are not also in conditions "
                    f"{sorted(self.conditions)!r} -- a scale for a condition the example "
                    "never declares is meaningless"
                )
        return self

    @property
    def is_structured(self) -> bool:
        """`True` iff this example carries a machine-checkable claim
        (`conditions is not None`, which `_check_structured_consistency`
        guarantees implies at least one expected-signal field is also
        set). `False` for a Slice 1 prose-only example -- the semantic
        evaluator (Slice 3) reports `ExampleVerdict.UNCHECKED` for
        those, never crashes or silently skips them."""
        return self.conditions is not None


class TraceabilityEntry(BaseModel):
    """One requirement -> code-reference -> evidence row (design §
    "Models") -- schema only in Slice 1; Slice 3 (change
    `rtb-flow-generation-front`, design-slice3.md § "Traceability")
    ADDITIVELY populates the machine-consumable projection of the same
    fact via three new optional fields, never a second source of truth
    that could disagree with the pre-existing REQUIRED `evidence`
    string. Every EXISTING Slice 1/2 schema-only construction
    (`requirement`, `code_ref`, `evidence` only) remains valid,
    unchanged."""

    model_config = _MODEL_CONFIG

    requirement: str
    code_ref: str
    evidence: str
    static_check_codes: tuple[str, ...] | None = None
    semantic_verdict: str | None = None
    verification_record_ids: tuple[int, ...] | None = None


class SignalSpec(BaseModel):
    """Entry/exit signal prose (design § "Models",
    `StrategyDesign.signals`)."""

    model_config = _MODEL_CONFIG

    entry_description: str
    exit_description: str


class StrategyDesign(BaseModel):
    """The auditable design contract produced from a `StrategyRequest`
    (design § "Models") -- the typed intent contract Slice 2's
    generate-and-repair loop and this slice's own
    `rtb.flow.validator.validate_strategy_design()` both consume."""

    model_config = _MODEL_CONFIG

    # Widened `Literal[1]` -> `Literal[2]` -> `Literal[1, 2]` (change
    # `rtb-flow-condition-scale-declaration`, design.md Decision 4.3):
    # `2` marks "this design MAY declare `condition_scales`" -- it
    # DOCUMENTS the contract version only and never itself gates
    # evaluator/validator behavior (that keys off whether a given
    # example's `condition_scales` is present, not off this field).
    # Slice B's admission-only rule (`validate_strategy_design_for_
    # registration()`) requires `schema_version == 2` when any example
    # declares `condition_scales`; `schema_version == 2` with no
    # declared scales anywhere is legal. `1` remains legal forever --
    # every pre-change stored design has `schema_version == 1`.
    schema_version: Literal[1, 2]
    strategy_id: str
    market: MarketSpec
    # `declared_directions` (feature `reusable-strategy-library`, work unit
    # T4a). OPTIONAL, immutable, and the ONLY structured direction fact a
    # `StrategyDesign` has ever carried -- `StrategyRequest.directions`
    # describes an authoring INTENT and is deliberately not persisted into the
    # design, so nothing downstream can read a direction out of a design
    # before this field exists.
    #
    # ABSENT MEANS UNKNOWN, NEVER "NEITHER". Every design registered before
    # this field existed carries `None`, and read-back through
    # `StrategyDesign.model_validate_json()` must stay constructible forever
    # (R2-B): so `None` is reported by every consumer as "this version has no
    # direction declaration" (the reusable library's `unknown`), never as a
    # claim that the strategy trades no direction at all.
    #
    # DECLARED, NEVER INFERRED, AND CONFIRMED BY THE AUTHOR. This is a
    # DECLARATION the author makes -- the human confirms the exact interpreted
    # strategy at the existing preparation boundary
    # (`docs/AUTHOR_INTENT_CONFIRMATION.md`), and the declaration is part of
    # that interpretation. Nothing in this codebase derives it from
    # `StrategyRequest.directions`, from the `logic` prose, from the accepted
    # `acceptance_examples`, from the authored source, or from a lifecycle
    # state, and this shape layer does not claim to enforce the human
    # approval: it records what the author declared. A server that guessed a
    # direction here would be minting a support claim nobody made.
    #
    # IT IS A DECLARATION, NOT EVIDENCE, AND NOT AN APPROVAL. Declaring a
    # direction grants nothing: the library treats a declared direction as
    # usable for a proposed evaluation ONLY when this same immutable design
    # carries a matching `AcceptanceExample` that a native semantic run
    # actually VERIFIED (`expected_long_signal=True` /
    # `expected_short_signal=True` on the same example id), bound to the exact
    # published version. It scopes nothing else: no mint gate, no campaign
    # policy, no OOS permission and no profitability claim reads it.
    #
    # CANONICALIZED, because `strategy_designs.design_json` is write-once and
    # `mint_generated_candidate()` byte-compares the fresh design against
    # stored text (apart from the exact legacy omission of this field). A case-insensitive,
    # deduplicated, enum-ordered tuple makes the persisted bytes a function of
    # the declared SET rather than of the author's casing or ordering.
    declared_directions: tuple[Direction, ...] | None = None
    behavior: str
    signals: SignalSpec
    risk: PositionSizing
    execution: ExecutionSettings
    required_capabilities: tuple[CapabilityDefinition, ...]
    parameters: tuple[ParameterDefinition, ...]
    assumptions: tuple[str, ...]
    acceptance_examples: tuple[AcceptanceExample, ...] = Field(min_length=1)

    @field_validator("strategy_id")
    @classmethod
    def _strategy_id_is_legal_slug(cls, value: str) -> str:
        if not _STRATEGY_ID_PATTERN.fullmatch(value):
            raise ValueError(
                f"strategy_id {value!r} is not a legal slug -- must match "
                f"{_STRATEGY_ID_PATTERN.pattern!r}"
            )
        return value

    @field_validator("declared_directions", mode="before")
    @classmethod
    def _canonical_declared_directions(cls, value: object) -> object:
        """Canonicalize the declared directions, or refuse the declaration.

        `mode="before"` so a raw JSON array of strings is normalized before
        pydantic's own enum coercion sees it, which is what makes `LONG`,
        `long` and `Long` one declaration instead of three.

        AN EMPTY LIST IS REFUSED rather than treated as "no directions": the
        field's ABSENCE is the representation of "unknown", and an explicitly
        empty declaration would be a positive claim that the strategy trades
        nothing -- a statement no strategy in this codebase can honour and one
        a reader would have no way to tell apart from a satisfied condition.
        Omitting the field is the honest way to say nothing.
        """
        if value is None:
            return None
        if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
            raise ValueError(
                "declared_directions must be a list of direction values (LONG/SHORT) or null"
            )
        declared: set[Direction] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError(
                    f"declared_directions entries must be strings, got {item!r} -- a "
                    "direction is declared by name and nothing else"
                )
            member = _direction_member(item)
            if member is None:
                raise ValueError(
                    f"declared direction {item!r} is not one of "
                    f"{[candidate.name for candidate in Direction]!r}"
                )
            declared.add(member)
        if not declared:
            raise ValueError(
                "declared_directions must declare at least one direction when it is present; "
                "an empty declaration asserts that the strategy trades no direction at all. "
                "Omit the field to leave the directions unknown"
            )
        return tuple(member for member in Direction if member in declared)

    @field_validator("acceptance_examples")
    @classmethod
    def _example_ids_are_unique(
        cls, value: tuple[AcceptanceExample, ...]
    ) -> tuple[AcceptanceExample, ...]:
        """`example_id` is the KEY the semantic verdict map is built on
        (`rtb.flow.semantics.evaluate_semantics()` writes
        `example_verdicts[example.example_id]`). A repeated id therefore
        makes the later example silently overwrite the earlier one's
        verdict -- and because the overall outcome is computed from that
        map's VALUES, a `REFUTED` example could be erased by a
        later-declared duplicate that happened to verify, flipping the
        whole design to `VERIFIED`. Rejecting duplicates here is what
        makes that map faithful to the declared examples."""
        seen: set[str] = set()
        duplicates: list[str] = []
        for example in value:
            if example.example_id in seen:
                duplicates.append(example.example_id)
            seen.add(example.example_id)
        if duplicates:
            raise ValueError(
                f"acceptance_examples declares duplicate example_id(s) {sorted(set(duplicates))!r}"
                " -- each example_id keys its own verdict and must be unique"
            )
        return value
