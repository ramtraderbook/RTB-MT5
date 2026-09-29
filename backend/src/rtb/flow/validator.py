"""Pure, no-IO semantic-policy validator for `StrategyDesign` (change
`rtb-flow-generation-front`, Slice 1).

`validate_strategy_design()` enforces SEMANTIC policy pydantic's own
shape/type validation cannot express — deterministic, first-violation-
wins order (mirrors `rtb.campaign.limits.first_violated_limit()`'s
purity discipline): no IO, no clock, no randomness; identical input
always yields the identical outcome (return `None`, or raise the SAME
typed error).

Rule order (design § "Validator (`validator.py`) — rules and caps"):

1. Contradictions (`ContradictionError`) — defense-in-depth re-check of
   the position-sizing mode, over `PositionSizing`'s own pydantic
   cross-field validator.
2. Bounds (`ParameterBoundsError`) — per parameter, in declared order:
   `step > 0`, `minimum < maximum`, `minimum <= default <= maximum`.
3. Redundancy (`ParameterPolicyError`) — one forward pass over
   `parameters` (declared order): duplicate (case-insensitive) names;
   names colliding with a kernel-reserved `Inp*` input; an
   `optimizable` parameter whose range yields exactly one value
   (unoptimizable range = redundant declaration).
4. Caps (`ParameterPolicyError`) — `MAX_PARAMETERS` (total declared
   count), `MAX_OPTIMIZABLE_PARAMETERS` (`optimizable=True` count),
   `MAX_TOTAL_GRID_COMBINATIONS` (product over optimizable parameters
   of per-axis value counts, computed with `fractions.Fraction` so a
   float `step`'s platform-dependent rounding can never change the
   count — overflow-safe, short-circuits the moment the running
   product exceeds the cap).
5. Capabilities (`CapabilityPolicyError`) — `tier == sensitive`
   rejected fail-closed (DLLs/WebRequest/external processes/
   credentials); duplicate capability names rejected.

Non-goal (Slice 1, documented): `evaluate_on == tick` combined with
prose acceptance examples that reference closed-bar semantics is NOT
detected here — that requires Slice 3's semantic-evidence layer.

## STRUCTURAL vs ADMISSION policy (R2-B, CRITICAL, design-round2.md § R2-B)

`validate_strategy_design()` above is the STRUCTURAL function: every
rule in it is safe to re-run against an ALREADY-REGISTERED design,
because `minting.py` calls it DEFENSIVELY against a design freshly
re-read from a write-once `strategy_designs.design_json` column
(`verification.py`'s `_load_design`, called by every `verify_*`/
`freeze_and_mint`). Read-back IS construction/re-validation — a rule
added here that a previously-legal design could fail permanently
BRICKS that design the moment it is next verified or minted, with no
repair path once migration 016 made `design_json` write-once.

Round 1 got this wrong for THREE new rules (design.md § "B1 + B2", § "B3"):
B1's tolerance-ceiling check lived in `models.py` (a `model_validator`,
running on every construction); B3's risk-envelope requirement lived
INSIDE `_check_contradiction()` below, part of the shared structural
`validate_strategy_design()`; B5's contradictory-expectation rule was
added alongside B1 in `models.py`. All three are ADMISSION policy --
rules that should gate a design's FIRST registration, never its later
re-validation. `validate_strategy_design_for_registration()` is the
fix: it calls the structural function first, then applies B1, B3, and
B5 -- called ONLY from the authoring/registration boundary
(`rtb.flow.authoring.register_strategy_design()`). `minting.py`'s
defensive re-check stays on the STRUCTURAL function, unchanged.

CORRECTED (round 3, design-round3.md § R3-6, item 6) -- this paragraph
used to also name B4's bool-rejection among the rules that "lived in
`models.py`" here, alongside B1, which was true of its LOCATION but
wrongly implied it shared B1/B3/B5's read-back-bricking failure mode.
B4 (below) explains why it correctly stayed in `models.py` instead of
moving here; the opening is now consistent with that explanation rather
than contradicting it thirteen lines later.

B4 (bool rejected in `AcceptanceExample.conditions`) stays in
`models.py`, NOT moved here, despite design-round2.md § R2-B initially
grouping it with B1/B3/B5 -- see `models.py`'s own `_conditions_values_
not_bool` docstring for why B4 does not share the read-back-bricking
failure mode those three do, and why moving it would silently disable
it instead of merely relocating it.

T4a (feature `rtbmt5-001-pivot-r2-verification`) adds ONE more ADMISSION
rule to that same list: a new design must DECLARE its supported
directions, so `validate_strategy_design_for_registration()` refuses an
absent/`null` `declared_directions` (`DirectionDeclarationError`). The
same gate also re-checks the declaration's SHAPE -- an EMPTY declaration
and a member that is not a `Direction` are refused there too, because
`model_copy(update=...)` re-runs no field validator and therefore carries
shapes past `models.py`'s construction-time
`_canonical_declared_directions`. It is appended LAST so every rule above
keeps its existing precedence, and it
lives here rather than in `models.py` for exactly the R2-B reason: the
field's ABSENCE is what every pre-field stored design carries, so a
shape-layer or structural refusal would brick it on the next read-back.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from rtb.flow.errors import (
    AcceptanceExamplePolicyError,
    CapabilityPolicyError,
    ContradictionError,
    DirectionDeclarationError,
    ParameterBoundsError,
    ParameterPolicyError,
)
from rtb.flow.models import (
    _RESERVED_EXIT_CONDITION_KEY,
    CapabilityTier,
    ConditionScale,
    Direction,
    ParameterDefinition,
    PositionSizingMode,
    StrategyDesign,
)

__all__ = [
    "MAX_OPTIMIZABLE_PARAMETERS",
    "MAX_PARAMETERS",
    "MAX_TOTAL_GRID_COMBINATIONS",
    "RESERVED_INPUT_NAMES",
    "validate_strategy_design",
    "validate_strategy_design_for_registration",
]

# R2-C (WARNING, design-round2.md § R2-C) mirrors `rtb.flow.semantics`'s
# own copies of these constants EXACTLY, per the SAME per-module
# local-constant convention `models.py` used to document for the SAME
# values before R2-B relocated the check that needed them here
# (`validator.py` is a downstream consumer of `models.py`'s SHAPES and
# must never import from `semantics.py`, which is a sibling module, not
# an ancestor -- importing from it would not be circular, but the
# module-local-constant convention is kept anyway so a drift-guard test
# can assert both copies stay numerically identical, mirroring the
# existing `end`-sentinel drift test).
#
# RETIRED (change `rtb-flow-condition-scale-declaration`, audit finding
# R2-S2, CRITICAL, documented in full above `rtb.flow.semantics`'s copy
# of this constant -- read that note before changing any of the values
# below): the single flat `_CONDITION_MAX_RELATIVE_TOLERANCE` (2%)
# granted ~217 pips at FX scale, not the ~22 pips the reasoning that
# picked it assumed -- because no single proportional factor can serve
# both regimes this field exists for (an FX price and an oscillator
# reading routinely share the same numeric magnitude). Replaced by a
# ceiling keyed to the DECLARED `ConditionScale` (`models.py`) for the
# `conditions` key an explicit tolerance bounds, never to that key's own
# magnitude (magnitude discrimination is refuted, obs #3352). The two
# copies (this file, `rtb.flow.semantics`) must move TOGETHER (the
# drift guard, `test_flow_semantics.py`'s
# `TestValidatorSemanticsConditionToleranceConstantsStayInSync`), so a
# fix lands in both files or in neither.
_CONDITION_ABSOLUTE_TOLERANCE = 1e-6
_PRICE_SCALE_MAX_RELATIVE_TOLERANCE = 0.002  # 0.2% -- verified: EURUSD
# 1.085 -> 0.00217 (21.7 pips, pip = 0.0001), the intended ~22-pip
# ceiling the retired 2% factor's own justification assumed but never
# delivered (2% of 1.085 is 0.0217 -- 217 pips, 10x looser).
_CONDITION_MAXIMUM_TOLERANCE = 1.0

# RETIRED (change `rtb-flow-indicator-domain-declaration`, resolving
# Judgment Day escalated finding P0-1): the flat `_INDICATOR_SCALE_
# CEILING = 1.0` never consulted the reading -- see `rtb.flow.
# semantics`'s copy of this comment for the full rationale. Replaced by
# the codebase-owned domain table below, mirrored EXACTLY from `rtb.flow.
# semantics` (both modules must move together -- the drift guard,
# `test_flow_semantics.py`'s `TestValidatorSemanticsConditionTolerance
# ConstantsStayInSync`, now also covers this table, the fraction, and the
# containment term).
_BOUNDED_DOMAIN_CEILING_FRACTION = 0.01  # 1% of the declared domain's WIDTH

_CONDITION_SCALE_DOMAINS: Mapping[ConditionScale, tuple[float, float]] = {
    ConditionScale.PERCENT_0_100: (0.0, 100.0),   # width 100.0 -> ceiling 1.0
    ConditionScale.UNIT_INTERVAL: (0.0, 1.0),     # width 1.0   -> ceiling 0.01
    ConditionScale.CORRELATION: (-1.0, 1.0),      # width 2.0   -> ceiling 0.02
}

# R2-C (WARNING, design-round2.md § R2-C): the plain proportional
# formula is undefined AT zero -- a zero-centred reading (a MACD
# histogram, a momentum oscillator, any difference series) carries no
# scale information in `expected`, so a relative factor times `0 == 0`
# collapses the ceiling to the `_CONDITION_ABSOLUTE_TOLERANCE` floor
# regardless of what an author explicitly declared. Reproduced:
# `conditions={"macd_diff": 0.0}` with `condition_tolerances=
# {"macd_diff": 0.05}` -- legal before this round -- was rejected here,
# and the identical formula in `rtb.flow.semantics._condition_matches()`
# silently collapsed the SAME explicit `0.05` down to `1e-6` at match
# time. Below this threshold, proportionality has nothing to be
# proportional to, so a bounded, explicit fallback ceiling applies
# instead -- mirrored EXACTLY in `rtb.flow.semantics` (both layers must
# agree, or an admission-time rejection here could disagree with what
# match time would actually have accepted, or vice versa). Declared
# `zero_centered` (change `rtb-flow-condition-scale-declaration`) reuses
# this exact constant -- no new one (design.md § "Decision 1") -- but
# NOT at every magnitude: change `flow-zero-centered-magnitude-aware`
# scoped it to the near-zero regime the constant is actually justified
# for, with price-grade proportionality above it. Applying it flat
# everywhere had made DECLARING the scale looser than declaring nothing.
_ZERO_SCALE_THRESHOLD = 1e-3
_ZERO_SCALE_CEILING = 0.1


def _explicit_condition_tolerance_ceiling(
    expected: float, *, scale: ConditionScale | None
) -> float:
    """Change `rtb-flow-condition-scale-declaration` (design.md §
    "Decision 2"): the ceiling an explicit `condition_tolerances` value
    may approach but never exceed, keyed to the DECLARED `scale` for the
    `conditions` key it bounds. Mirrors `rtb.flow.semantics._explicit_
    condition_tolerance_ceiling()` EXACTLY -- see that function's own
    docstring, and this module's own top-of-file comment, for the full
    rationale. `scale` is keyword-required (no default) so every call
    site decides explicitly.

    UPDATED (change `rtb-flow-indicator-domain-declaration`, design.md §
    "2.2 The ceiling formula", resolving Judgment Day escalated finding
    P0-1): a bounded-domain member is keyed to a codebase-owned domain --
    width term AND window containment, floored at the module's absolute
    tolerance. The LEGACY `indicator` kind falls through to the SAME
    fail-closed path as `scale is None` at the bottom -- see `rtb.flow.
    semantics`'s copy of this function for the full rationale.

    UPDATED AGAIN (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 1 (F1)"): the width term is now EARNED, not
    merely declared -- mirrors `rtb.flow.semantics._explicit_condition_
    tolerance_ceiling()` VERBATIM; see that copy's own comment, below,
    for the full rationale."""
    if scale in _CONDITION_SCALE_DOMAINS:
        lo, hi = _CONDITION_SCALE_DOMAINS[scale]
        # Width term: change `rtb-flow-earned-ceiling-and-evidence-
        # floor`, design.md § "Decision 1 (F1)" -- EARNED, not merely
        # declared. The old width term (1% of the DECLARED domain's
        # width alone) let a reading MISdeclared onto a WIDER domain
        # still buy a window up to that wider domain's boundary (a
        # `unit_interval`-shaped `0.72` declared `percent_0_100` bought
        # `1.0`, not `0.01`). The width term is now the NARROWEST
        # codebase-owned domain `expected` is CONSISTENT WITH, falling
        # back to the declared domain's own width when no domain
        # contains it (registration's own `_check_bounded_domain_
        # reading_within_domain()` already refuses that case before this
        # function is reached; the fallback exists purely so `min()` is
        # never called on an empty sequence). This is NOT the refuted
        # magnitude heuristic (obs #3352): magnitude never CHOOSES a
        # family here -- it only SUBTRACTS. The declared domain always
        # contains `expected` for any registered design, so the declared
        # domain's own width is itself always one of the candidates
        # `min()` considers, which makes `earned_width <= declared_width`
        # structural, not incidental -- every ceiling this branch can
        # produce is `<=` what the retired declared-width-only formula
        # would have produced (pinned by an executable sweep, `test_flow_
        # semantics.py`'s `TestEarnedDomainCeilingNeverWidensTheOldCeiling`).
        containing_widths = [
            _BOUNDED_DOMAIN_CEILING_FRACTION * (domain_hi - domain_lo)
            for domain_lo, domain_hi in _CONDITION_SCALE_DOMAINS.values()
            if domain_lo <= expected <= domain_hi
        ]
        earned_width = (
            min(containing_widths)
            if containing_widths
            else _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        )
        # Containment terms: UNCHANGED, still keyed to the DECLARED
        # domain -- see `rtb.flow.semantics`'s copy of this branch for the
        # full rationale.
        return max(
            _CONDITION_ABSOLUTE_TOLERANCE,
            min(
                earned_width,
                expected - lo,
                hi - expected,
            ),
        )
    if scale is ConditionScale.ZERO_CENTERED:
        # Change `flow-zero-centered-magnitude-aware` -- mirrors `rtb.
        # flow.semantics`'s copy of this branch, where the full
        # rationale lives. In short: this used to return a FLAT ceiling
        # that never consulted `expected`, which made DECLARING the
        # scale looser than failing closed for any reading in roughly
        # [1e-3, 50) -- verbatim the property that retired
        # `_INDICATOR_SCALE_CEILING`. The constant was right for the
        # near-zero regime and wrong at every other magnitude, so the
        # branch now defers to the same strict, magnitude-aware ceiling
        # the UNDECLARED fallback uses.
        return _undeclared_condition_tolerance_ceiling(expected)
    if scale is ConditionScale.PRICE:
        # No outer clamp at `_CONDITION_MAXIMUM_TOLERANCE` -- see `rtb.
        # flow.semantics`'s copy of this branch for the full "quote-unit
        # accident" rationale.
        return max(
            _CONDITION_ABSOLUTE_TOLERANCE, _PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected)
        )
    # `scale is None` (UNDECLARED) OR the LEGACY `ConditionScale.
    # INDICATOR`: fail closed to the strict `price`-grade ceiling (R2-S2's
    # fix) -- `indicator` is refused at REGISTRATION (see
    # `_check_no_legacy_indicator_scale_declared()` below), so this
    # branch only matters for a design already past that gate,
    # re-evaluated by `rtb.flow.semantics`; it is kept here purely for
    # numeric mirroring, never exercised by this module's own callers.
    return _undeclared_condition_tolerance_ceiling(expected)


def _undeclared_condition_tolerance_ceiling(expected: float) -> float:
    """The strict, magnitude-aware ceiling -- numerically identical to
    `rtb.flow.semantics`'s function of the same name, per this module's
    standing mirroring convention.

    Extracted by change `flow-zero-centered-magnitude-aware` so the
    UNDECLARED/LEGACY fallback and the declared `zero_centered` branch
    share one body instead of two copies that happen to agree."""
    if abs(expected) < _ZERO_SCALE_THRESHOLD:
        return _ZERO_SCALE_CEILING
    return max(
        _CONDITION_ABSOLUTE_TOLERANCE,
        min(_PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected), _CONDITION_MAXIMUM_TOLERANCE),
    )


def _bounded_domain_ceiling_binding_term(expected: float, lo: float, hi: float) -> str:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "2.4 Registration checks added", item 3): names WHICH of the two
    terms in `_explicit_condition_tolerance_ceiling()`'s bounded-domain
    branch actually bound the ceiling -- the domain WIDTH term or the
    WINDOW CONTAINMENT term -- so `_check_condition_tolerance_ceiling()`
    below can report an unambiguous remedy instead of only the resulting
    number. Message-only: never itself used to compute a ceiling, so it
    does not need to be mirrored in `rtb.flow.semantics` (that module
    never emits a rejection message).

    UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 1 (F1)", tasks.md 2.3): now distinguishes THREE
    binding terms, not two -- the DECLARED domain's own width, the
    EARNED width term (STRICTLY narrower than the declared width
    whenever a nested codebase-owned domain also contains `expected`),
    and window containment. Reusing the plain `"domain width"` label
    when `earned == declared` keeps every EXISTING caller/test that
    checked for that label working unchanged for a reading outside the
    domain overlap (design.md § 1.4's `70.0`/`27.0`/`-0.5` rows)."""
    declared_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
    containing_widths = [
        _BOUNDED_DOMAIN_CEILING_FRACTION * (domain_hi - domain_lo)
        for domain_lo, domain_hi in _CONDITION_SCALE_DOMAINS.values()
        if domain_lo <= expected <= domain_hi
    ]
    earned_width_term = min(containing_widths) if containing_widths else declared_width_term
    containment_term = min(expected - lo, hi - expected)
    if earned_width_term <= containment_term:
        return "domain width" if earned_width_term == declared_width_term else "earned domain width"
    return "window containment"


def _narrowest_containing_domain_scale(expected: float) -> ConditionScale:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
    "Decision 1 (F1)": the SCALE KIND (not a bare number) whose codebase-
    owned domain is narrowest among every domain containing `expected` --
    used ONLY to NAME the earned domain in `_check_condition_tolerance_
    ceiling()`'s rejection message below (task 2.2), never to compute a
    ceiling itself (that stays in `_explicit_condition_tolerance_
    ceiling()`/`_bounded_domain_ceiling_binding_term()` above, which never
    construct a `ConditionScale` value, only a numeric width). The three
    domain widths (100.0, 1.0, 2.0) are pairwise distinct, so there is
    never a tie to break. Always returns a member when called from
    `_check_condition_tolerance_ceiling()` below, because that caller
    only reaches here for a key whose reading already passed `_check_
    bounded_domain_reading_within_domain()` -- i.e. its OWN declared
    domain necessarily contains it, so `containing` is never empty."""
    containing = [
        (hi - lo, scale)
        for scale, (lo, hi) in _CONDITION_SCALE_DOMAINS.items()
        if lo <= expected <= hi
    ]
    return min(containing)[1]


MAX_PARAMETERS = 16
"""Total declared-parameter ceiling (design § "Validator", cap 4a) --
generous but bounded; mirrors the campaign `max_parameter_count`
discipline without a DB read."""

MAX_OPTIMIZABLE_PARAMETERS = 8
"""`optimizable=True` parameter ceiling (design § "Validator", cap 4b)
-- sensitivity (OAT) and walk-forward re-optimization cost grow with
axis count; 8 keeps downstream Phase-5/9b engines tractable."""

MAX_TOTAL_GRID_COMBINATIONS = 10_000
"""Product-over-optimizable-axes value-count ceiling (design §
"Validator", cap 4c), leaving headroom for MT5's own genetic optimizer
while staying finite (AgentQuant lesson: an unbounded search space is
overfitting fuel).

The figure was originally derived as 100x
`rtb.optimization.config.MAX_GRID_POINTS`, which was then 100. That
ceiling is now 2000 (change `grid-ceiling-and-honest-count`), so the
multiple is 5x. The 10_000 was deliberately NOT re-derived: it bounds a
DIFFERENT thing -- how many values a design may declare as optimizable
at all, which is a shape check at registration -- and re-deriving it
from a moving constant would make an admission rule drift every time
the wall-clock budget is retuned. The relationship is historical; the
number stands on its own."""

RESERVED_INPUT_NAMES: frozenset[str] = frozenset(
    {"InpMagicNumber", "InpMaxPositions", "InpRiskPerTrade", "InpFixedLot", "InpDiagnosticMode"}
)
"""The kernel's own reserved `input` namespace (design § "Kernel public
interface contract") -- no `ParameterDefinition.name` may collide with
one of these, CASE-INSENSITIVELY (MQL5 identifiers are case-sensitive at
compile time, but a near-miss casing still shadows operator intent
identically to the sibling case-insensitive duplicate-name rule; design
§ "Validator", rule 3)."""

_RESERVED_INPUT_NAMES_LOWER: frozenset[str] = frozenset(
    name.lower() for name in RESERVED_INPUT_NAMES
)


def _check_contradiction(design: StrategyDesign) -> None:
    """Rule 1: defense-in-depth re-check of `design.risk`'s sizing
    mode, over `PositionSizing`'s own pydantic cross-field validator.
    The general `min_lot <= max_lot` bound sanity-check runs BEFORE the
    mode-specific `fixed_lot` checks below, so a design with both a
    degenerate `min_lot`/`max_lot` pair AND a `fixed_lot` outside it
    raises the more fundamental bound violation first."""
    sizing = design.risk
    if (
        sizing.min_lot is not None
        and sizing.max_lot is not None
        and sizing.min_lot > sizing.max_lot
    ):
        raise ContradictionError(
            f"risk.min_lot ({sizing.min_lot!r}) must be <= risk.max_lot ({sizing.max_lot!r})"
        )
    if sizing.mode is PositionSizingMode.FIXED_CASH_RISK:
        if sizing.risk_per_trade is None or sizing.risk_per_trade <= 0:
            raise ContradictionError(
                "risk.mode == fixed_cash_risk requires risk_per_trade > 0"
            )
        if sizing.fixed_lot is not None:
            raise ContradictionError(
                "risk.mode == fixed_cash_risk must not also declare fixed_lot"
            )
        # B3 used to be enforced HERE -- see `_check_risk_envelope_
        # declared()` below for why R2-B (CRITICAL, design-round2.md
        # § R2-B) moved it OUT of this shared structural function.
    elif sizing.mode is PositionSizingMode.FIXED_LOT:
        if sizing.fixed_lot is None or sizing.fixed_lot <= 0:
            raise ContradictionError("risk.mode == fixed_lot requires fixed_lot > 0")
        if sizing.risk_per_trade is not None:
            raise ContradictionError(
                "risk.mode == fixed_lot must not also declare risk_per_trade"
            )
        if sizing.min_lot is not None and sizing.fixed_lot < sizing.min_lot:
            raise ContradictionError(
                f"risk.mode == fixed_lot: fixed_lot ({sizing.fixed_lot!r}) must be >= "
                f"min_lot ({sizing.min_lot!r})"
            )
        if sizing.max_lot is not None and sizing.fixed_lot > sizing.max_lot:
            raise ContradictionError(
                f"risk.mode == fixed_lot: fixed_lot ({sizing.fixed_lot!r}) must be <= "
                f"max_lot ({sizing.max_lot!r})"
            )


def _check_bounds(parameter: ParameterDefinition) -> None:
    """Validate ranged axes and the canonical single-value fixed form.

    ``minimum == maximum == default`` is meaningful only for a
    non-optimizable MQL input.  Optimizable axes retain the strict range
    contract; legacy non-optimizable declarations with wider bounds remain
    readable, while new callers can express a fixed value without inventing
    fake optimization bounds.
    """
    if parameter.step <= 0:
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: step must be > 0, got {parameter.step!r}"
        )
    if parameter.minimum > parameter.maximum or (
        parameter.minimum == parameter.maximum and parameter.optimizable
    ):
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: minimum ({parameter.minimum!r}) must be < "
            f"maximum ({parameter.maximum!r})"
        )
    if (
        parameter.minimum == parameter.maximum
        and parameter.default != parameter.minimum
    ):
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: fixed value must equal default, minimum, "
            "and maximum"
        )
    if not (parameter.minimum <= parameter.default <= parameter.maximum):
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: default ({parameter.default!r}) must be within "
            f"[minimum, maximum] = [{parameter.minimum!r}, {parameter.maximum!r}]"
        )


def _axis_value_count(parameter: ParameterDefinition) -> int:
    """Exact, drift-free axis value count (design § "Validator", cap
    4c): `floor((max - min) / step) + 1`, computed over
    `Fraction(str(x))` for every one of the three operands so a float
    `step` never introduces platform-dependent rounding drift into the
    combination count (e.g. `minimum=0, maximum=0.3, step=0.1` -> 4
    values, not a float-drift-corrupted count)."""
    span = Fraction(str(parameter.maximum)) - Fraction(str(parameter.minimum))
    step = Fraction(str(parameter.step))
    return int(span / step) + 1


def _check_redundancy(parameters: tuple[ParameterDefinition, ...]) -> None:
    """Rule 3: one forward pass, in declared order -- duplicate
    (case-insensitive) names; reserved-input-name collisions; an
    `optimizable` parameter whose range yields exactly one value."""
    seen_lower: dict[str, str] = {}
    for parameter in parameters:
        lowered = parameter.name.lower()
        if lowered in seen_lower:
            raise ParameterPolicyError(
                f"parameter name {parameter.name!r} collides case-insensitively with "
                f"already-declared {seen_lower[lowered]!r}"
            )
        seen_lower[lowered] = parameter.name

        if lowered in _RESERVED_INPUT_NAMES_LOWER:
            raise ParameterPolicyError(
                f"parameter name {parameter.name!r} collides with a kernel-reserved "
                f"input name ({sorted(RESERVED_INPUT_NAMES)!r})"
            )

        if parameter.optimizable:
            value_count = _axis_value_count(parameter)
            if value_count <= 1:
                raise ParameterPolicyError(
                    f"parameter {parameter.name!r} is optimizable but its range yields "
                    f"exactly {value_count} value(s) -- an unoptimizable range is a "
                    "redundant declaration"
                )


def _check_caps(parameters: tuple[ParameterDefinition, ...]) -> None:
    """Rule 4: `MAX_PARAMETERS`, `MAX_OPTIMIZABLE_PARAMETERS`,
    `MAX_TOTAL_GRID_COMBINATIONS` (overflow-safe, short-circuits once
    the running product exceeds the cap)."""
    if len(parameters) > MAX_PARAMETERS:
        raise ParameterPolicyError(
            f"design declares {len(parameters)} parameter(s), exceeding MAX_PARAMETERS "
            f"({MAX_PARAMETERS})"
        )

    optimizable = [parameter for parameter in parameters if parameter.optimizable]
    if len(optimizable) > MAX_OPTIMIZABLE_PARAMETERS:
        raise ParameterPolicyError(
            f"design declares {len(optimizable)} optimizable parameter(s), exceeding "
            f"MAX_OPTIMIZABLE_PARAMETERS ({MAX_OPTIMIZABLE_PARAMETERS})"
        )

    total_combinations = 1
    for parameter in optimizable:
        total_combinations *= _axis_value_count(parameter)
        if total_combinations > MAX_TOTAL_GRID_COMBINATIONS:
            raise ParameterPolicyError(
                f"design's optimizable parameters generate {total_combinations}+ grid "
                f"combinations, exceeding MAX_TOTAL_GRID_COMBINATIONS "
                f"({MAX_TOTAL_GRID_COMBINATIONS})"
            )


def _check_capabilities(design: StrategyDesign) -> None:
    """Rule 5: `tier == sensitive` rejected fail-closed; duplicate
    capability names rejected."""
    seen_names: set[str] = set()
    for capability in design.required_capabilities:
        if capability.tier is CapabilityTier.SENSITIVE:
            raise CapabilityPolicyError(
                f"capability {capability.name!r} declares tier=sensitive -- sensitive "
                "capabilities (DLLs/WebRequest/external processes/credentials) are "
                "rejected fail-closed"
            )
        if capability.name in seen_names:
            raise CapabilityPolicyError(
                f"capability name {capability.name!r} is declared more than once"
            )
        seen_names.add(capability.name)


def validate_strategy_design(design: StrategyDesign) -> None:
    """Enforce every semantic policy rule against `design`, in
    first-violation-wins order (rules 1-5, this module's own
    docstring). Pure: no IO, no clock, no randomness. Returns `None` if
    every rule passes; raises the first violated rule's typed error
    otherwise.

    STRUCTURAL only (this module's own top-of-file "STRUCTURAL vs
    ADMISSION policy" section, R2-B): safe to re-run against an
    ALREADY-REGISTERED design read back from storage. Never gains a
    rule a previously-legal stored design could newly fail -- that is
    what `validate_strategy_design_for_registration()` below is for."""
    _check_contradiction(design)
    for parameter in design.parameters:
        _check_bounds(parameter)
    _check_redundancy(design.parameters)
    _check_caps(design.parameters)
    _check_capabilities(design)


def _check_risk_envelope_declared(design: StrategyDesign) -> None:
    """B3 (cross-agent Judgment Day round 1, design.md § "B3") -- ADMISSION
    policy, R2-B (CRITICAL, design-round2.md § R2-B): `rtb.flow.semantics.
    _check_risk_sizing` evaluates a `fixed_cash_risk` design's observed
    lots against `min_lot`/`max_lot` "wherever present". With NEITHER
    declared, the only rejection left is a negative lot (audit finding
    G2.5) -- ANY positive lot whatsoever is then consistent with the
    declared policy, so the risk requirement is structurally
    unverifiable. `build_traceability_entries()` reports this honestly
    (`NOT_CHECKED`, `rtb.flow.traceability._risk_semantic_verdict()`) --
    the pipeline never LIES about it -- but a candidate would still mint
    with its risk rule never checked against anything at all.

    Originally enforced INSIDE `_check_contradiction()` (part of the
    shared STRUCTURAL `validate_strategy_design()`), which meant
    `minting.py`'s defensive re-validation of an ALREADY-REGISTERED
    `fixed_cash_risk` design with no declared bounds -- legal under the
    contract in force when it was registered -- refuted it at the very
    END of `freeze_and_mint()`, after a full diagnostic backtest had
    already been spent. Moved here, called ONLY from `validate_strategy_
    design_for_registration()`, so it gates FIRST registration and never
    re-fires against a design already past that gate."""
    sizing = design.risk
    if (
        sizing.mode is PositionSizingMode.FIXED_CASH_RISK
        and sizing.min_lot is None
        and sizing.max_lot is None
    ):
        raise ContradictionError(
            "risk.mode == fixed_cash_risk must declare min_lot, max_lot, or both -- with "
            "neither bound declared, any positive lot is consistent with the policy, "
            "making the risk rule structurally unverifiable against observed evidence "
            "(cross-agent Judgment Day round 1, finding B3)"
        )


def _check_condition_tolerance_ceiling(design: StrategyDesign) -> None:
    """B1 (cross-agent Judgment Day round 1, design.md § "B1 + B2") --
    ADMISSION policy, R2-B (CRITICAL, design-round2.md § R2-B): every
    `AcceptanceExample.condition_tolerances` value must not exceed a
    PROPORTIONAL ceiling computed from that KEY's own `conditions[key]`
    reading (`_explicit_condition_tolerance_ceiling()` above -- the SAME
    formula `rtb.flow.semantics._condition_matches()` clamps to
    independently at match time).

    Originally a `model_validator` on `AcceptanceExample` (`models.py`),
    which ran on EVERY construction including `StrategyDesign.model_
    validate_json(record.design_json)` at read-back -- permanently
    bricking a previously-registered design whose stored tolerance was
    legal under an OLDER (or absent) ceiling. Moved here, called ONLY
    from `validate_strategy_design_for_registration()`. A grandfathered
    design that predates this ceiling is never rejected on read-back;
    `_condition_matches()`'s own independent clamp still closes the
    dishonest-verdict hole at match time regardless.

    R3-7 (design-round3.md § R3-7): the rejection message now names the
    computed per-key CEILING alongside the offending value -- this
    function already computes it and previously discarded it, leaving an
    operator (or the LLM driving the bounded authoring loop) to reverse-
    engineer `_explicit_condition_tolerance_ceiling()`'s formula just to
    produce a compliant value.

    UPDATED (change `rtb-flow-condition-scale-declaration`, design.md §
    "Decision 2"): the ceiling is now keyed to the key's DECLARED
    `AcceptanceExample.condition_scales` entry, mirroring `rtb.flow.
    semantics.evaluate_semantics()`'s own scale-keyed clamp exactly. An
    UNDECLARED key is evaluated against the strict `price`-grade ceiling
    (fail-closed, R2-S2's fix) -- declaring `price` explicitly for that
    same key changes nothing (both use the identical formula); only
    `indicator`/`zero_centered` widen the ceiling, and only when the
    author states so. The message now also names the declared (or
    undeclared) scale kind and the remedy, so an operator does not have
    to guess that declaring `condition_scales` is the fix.

    UPDATED (change `rtb-flow-indicator-domain-declaration`, design.md §
    "2.4 Registration checks added", item 3): for a bounded-domain scale
    kind, the message now ALSO names WHICH term bound the ceiling --
    domain WIDTH or window CONTAINMENT (`_bounded_domain_ceiling_binding_
    term()` above) -- so a misdeclared reading's remedy is unambiguous
    (the fix for a width-bound rejection is a tighter tolerance; the fix
    for a containment-bound one is re-checking the declared scale kind
    itself, since the reading may be misdeclared).

    UPDATED AGAIN (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 1 (F1)", tasks.md 2.2): when the EARNED width is
    narrower than the declared domain's own width, the message now ALSO
    names the narrower kind the reading is consistent with -- an author
    who misdeclared a reading onto a wider domain can see the narrower
    domain their own reading is also honest under, rather than having to
    reverse-engineer `_narrowest_containing_domain_scale()`'s formula."""
    too_wide: dict[str, str] = {}
    for example in design.acceptance_examples:
        if example.condition_tolerances is None:
            continue
        assert example.conditions is not None  # AcceptanceExample's own shape guarantee
        for key, tolerance in example.condition_tolerances.items():
            scale = (
                None if example.condition_scales is None else example.condition_scales.get(key)
            )
            reading = example.conditions[key]
            ceiling = _explicit_condition_tolerance_ceiling(reading, scale=scale)
            if tolerance > ceiling:
                scale_label = (
                    scale.value if scale is not None else "undeclared (strict price-grade)"
                )
                detail = f"{tolerance!r} exceeds {scale_label} ceiling {ceiling!r}"
                if scale in _CONDITION_SCALE_DOMAINS:
                    lo, hi = _CONDITION_SCALE_DOMAINS[scale]
                    binding_term = _bounded_domain_ceiling_binding_term(reading, lo, hi)
                    detail += f" (binding term: {binding_term})"
                    if binding_term == "earned domain width":
                        earned_scale = _narrowest_containing_domain_scale(reading)
                        earned_lo, earned_hi = _CONDITION_SCALE_DOMAINS[earned_scale]
                        detail += (
                            f"; reading is also consistent with the narrower "
                            f"{earned_scale.value} domain [{earned_lo!r}, {earned_hi!r}]"
                        )
                too_wide[f"{example.example_id}.{key}"] = detail
    if too_wide:
        raise AcceptanceExamplePolicyError(
            "acceptance_examples declare condition_tolerances value(s) that must not exceed "
            f"their own reading's declared-scale ceiling, got {too_wide!r} -- an explicit "
            "tolerance may TIGHTEN matching below this ceiling but must never loosen it beyond "
            "what its DECLARED condition_scales kind permits (cross-agent Judgment Day round 1, "
            "finding B1; change `rtb-flow-condition-scale-declaration` replaced the flat "
            "proportional ceiling with one keyed to the declared scale kind, audit finding "
            "R2-S2; R3-7, design-round3.md § R3-7, added the ceiling itself to this message; "
            "declare condition_scales[<key>] to state the intended scale kind if the reading "
            "genuinely needs a wider window than the strict price-grade default permits)"
        )


def _check_structured_expectation_contradiction(design: StrategyDesign) -> None:
    """B5 (cross-agent Judgment Day round 1, tasks.md 2.4) -- ADMISSION
    policy, R2-B (CRITICAL, design-round2.md § R2-B): both
    `expected_long_signal`/`expected_short_signal` set to the SAME value
    is a mutually contradictory (or discrimination-free) expectation --
    BOTH `True` can never reach `VERIFIED` (`SignalEvalRecord.signal` is
    a single enum value, never both `long` and `short` at once); BOTH
    `False` provides zero discriminating evidence (satisfiable by any
    design, including a completely broken one that never signals at
    all).

    Originally a `model_validator` on `AcceptanceExample` (`models.py`),
    which -- unlike B4's bool-coercion check -- round-trips LOSSLESSLY
    through JSON (a `bool` field never gets silently coerced the way a
    `float` field does), so it ran on every read-back and permanently
    bricked a previously-registered design carrying this exact shape
    under the pre-round-1 contract. Moved here, called ONLY from
    `validate_strategy_design_for_registration()`."""
    contradictory: list[str] = []
    for example in design.acceptance_examples:
        if example.expected_long_signal is None or example.expected_short_signal is None:
            continue
        if example.expected_long_signal is example.expected_short_signal:
            contradictory.append(example.example_id)
    if contradictory:
        raise AcceptanceExamplePolicyError(
            f"acceptance_example(s) {sorted(contradictory)!r} declare expected_long_signal "
            "and expected_short_signal set to the SAME value -- BOTH True can never reach "
            "VERIFIED (a single matching bar's signal can never be both long and short at "
            "once) and BOTH False provides no discriminating evidence at all (any design, "
            "including one that never signals under any condition, would trivially satisfy "
            "it) (cross-agent Judgment Day round 1, finding B5)"
        )


def _check_schema_version_when_condition_scales_declared(design: StrategyDesign) -> None:
    """Change `rtb-flow-condition-scale-declaration` (design.md §
    "Decision 4.3"): ADMISSION-only, first-registration rule --
    `StrategyDesign.schema_version` must be `2` when any
    `acceptance_example` declares `condition_scales` (`schema_version ==
    2` WITHOUT any declared scales stays legal; the version documents
    intent, it never itself gates evaluator/validator behavior, which
    keys off declaration presence alone). Read-back safe by construction
    -- this rule can only ever be satisfied or violated at the moment a
    design is first authored with a given `schema_version`/`condition_
    scales` combination; `condition_scales`'s own presence never changes
    on read-back (write-once `design_json`, migration 016), so this
    check never re-fires with a different verdict against an
    already-registered design. Called ONLY from `validate_strategy_
    design_for_registration()`, mirroring B1/B3/B5's admission-only
    placement."""
    declares_scales = any(
        example.condition_scales is not None for example in design.acceptance_examples
    )
    if declares_scales and design.schema_version != 2:
        raise AcceptanceExamplePolicyError(
            f"design declares condition_scales in at least one acceptance_example but "
            f"schema_version is {design.schema_version!r} -- schema_version must be 2 when "
            "any acceptance_example declares condition_scales (change "
            "`rtb-flow-condition-scale-declaration`, design.md § \"Decision 4.3\")"
        )


def _check_no_legacy_indicator_scale_declared(design: StrategyDesign) -> None:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "2.4 Registration checks added", item 1; resolving Judgment Day
    escalated finding P0-1) -- ADMISSION policy: registration REFUSES any
    key declared with the LEGACY `ConditionScale.INDICATOR` kind. The
    ambiguous NAME is the defect the escalated finding is about ("it is
    an indicator" says nothing about which bounded family), so authoring
    must state a DOMAIN instead -- the message names all three explicit-
    domain replacements and their domains so the remedy is immediate.

    ADMISSION-only, R2-B lesson: `models.py`'s own `ConditionScale`
    keeps `INDICATOR` constructible FOREVER (any already-persisted
    `design_json` carrying it must remain readable via `model_validate_
    json()`); this rule fires ONLY at first registration, from
    `validate_strategy_design_for_registration()`, and never re-runs
    against an already-registered design read back from storage.

    UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 3 (F3)", tasks.md 3.2): the message now ALSO
    routes an UNBOUNDED reading (no true range, e.g. CCI or the MACD
    line -- neither of which fits any bounded-domain member) to `price`
    or `zero_centered`, so an author who reaches for `indicator` because
    none of the three bounded domains fit is not left guessing."""
    legacy_keys: list[str] = []
    for example in design.acceptance_examples:
        if example.condition_scales is None:
            continue
        for key, scale in example.condition_scales.items():
            if scale is ConditionScale.INDICATOR:
                legacy_keys.append(f"{example.example_id}.{key}")
    if legacy_keys:
        raise AcceptanceExamplePolicyError(
            "acceptance_example(s) declare the LEGACY condition_scales kind 'indicator' for "
            f"key(s) {sorted(legacy_keys)!r} -- 'indicator' is refused at registration (change "
            "`rtb-flow-indicator-domain-declaration`, resolving Judgment Day escalated finding "
            "P0-1): declare percent_0_100 (domain [0, 100]), unit_interval (domain [0, 1]), or "
            "correlation (domain [-1, 1]) instead, whichever matches the reading's actual "
            "bounded range -- an UNBOUNDED reading with no true range (e.g. CCI or the MACD "
            "line) fits none of those three: declare price if it stays away from zero "
            "(proportional, unit-invariant) or zero_centered if it crosses zero (flat only "
            "while the reading is near zero, proportional above that -- change "
            "`flow-zero-centered-magnitude-aware`; it buys no wider window than declaring "
            "nothing)"
        )


def _check_bounded_domain_reading_within_domain(design: StrategyDesign) -> None:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "2.4 Registration checks added", item 2) -- ADMISSION policy:
    registration REFUSES a bounded-domain key (`percent_0_100`,
    `unit_interval`, `correlation`) whose own `conditions[key]` reading
    falls OUTSIDE its own declared domain. Better than the silent near-
    zero collapse `_explicit_condition_tolerance_ceiling()`'s containment
    term would otherwise produce for such a reading (e.g. a `correlation`
    reading of `1.4`, already outside `[-1, 1]`, would compute a negative
    containment term and floor at `_CONDITION_ABSOLUTE_TOLERANCE` with no
    explanation) -- this rejects the misdeclaration explicitly, reporting
    the key, the reading, and the domain it violates.

    ADMISSION-only: fires ONLY at first registration, never on read-back
    of an already-registered design -- mirrors B1/B3/B5/the legacy-
    indicator check's placement.

    UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 3 (F3)", tasks.md 3.2): the message now ALSO
    routes an UNBOUNDED reading to `price`/`zero_centered`, mirroring the
    legacy-`indicator` refusal's own routing above -- an out-of-domain
    reading is frequently the SAME authoring mistake (an unbounded
    reading forced onto a bounded-domain kind), so the same remedy
    applies."""
    out_of_domain: dict[str, str] = {}
    for example in design.acceptance_examples:
        if example.condition_scales is None:
            continue
        assert example.conditions is not None  # AcceptanceExample's own shape guarantee
        for key, scale in example.condition_scales.items():
            if scale not in _CONDITION_SCALE_DOMAINS:
                continue
            lo, hi = _CONDITION_SCALE_DOMAINS[scale]
            reading = example.conditions[key]
            if not (lo <= reading <= hi):
                out_of_domain[f"{example.example_id}.{key}"] = (
                    f"reading {reading!r} is outside the declared {scale.value} domain "
                    f"[{lo!r}, {hi!r}]"
                )
    if out_of_domain:
        raise AcceptanceExamplePolicyError(
            "acceptance_example(s) declare a bounded-domain condition_scales kind whose own "
            f"conditions reading falls outside its declared domain, got {out_of_domain!r} -- "
            "a reading outside the domain it is declared to live on is a false statement on "
            "the record (change `rtb-flow-indicator-domain-declaration`, design.md § "
            "\"Residual, stated plainly\"); correct either the reading or the declared scale "
            "kind -- if the reading is genuinely UNBOUNDED (no true range, e.g. CCI or the "
            "MACD line), declare price if it stays away from zero or zero_centered if it "
            "crosses zero instead of a bounded-domain kind (change `rtb-flow-earned-ceiling-"
            "and-evidence-floor`, design.md § \"Decision 3 (F3)\")"
        )


def _check_exit_condition_key_not_used_as_condition_name(design: StrategyDesign) -> None:
    """Change `rtb-flow-exit-verification` -- ADMISSION policy (Judgment
    Day CRITICAL 2, bounded fix round, resolving an R2-B-class violation):
    `AcceptanceExample.conditions` must not use `exit` as a key.

    Originally a `field_validator` on `AcceptanceExample` in `models.py`
    (design § "`exit` as condition name"), which ran on EVERY
    construction, INCLUDING `StrategyDesign.model_validate_json()`
    read-back -- exactly the failure mode R2-B moved B1/B3/B5 out of the
    shape layer to avoid: a design registered before this rule existed,
    whose conditions legitimately used `exit` as an ordinary key name,
    would become permanently unconstructible the moment it was next read
    back, with no repair path once migration 016 made `design_json`
    write-once. `end` (`_RESERVED_DIAGNOSTIC_SENTINEL_KEY`) correctly
    stays a `models.py` construction-time refusal (H1) because it predates
    every stored design this codebase has ever minted through RTB-Flow's
    generation front and is a pre-existing decision this fix round does
    not revisit -- `exit` is the new one this fix corrects. Moved here,
    called ONLY from `validate_strategy_design_for_registration()`: new
    designs are refused, an already-registered design still reads back
    (verified empirically, as of this fix: zero stored designs currently
    use `exit` as a conditions key).

    `_RESERVED_EXIT_CONDITION_KEY` is imported from `models.py` (the shape
    layer's own canonical copy of the literal, drift-guarded against
    `rtb.flow.diagnostics._OPTIONAL_SIGNAL_EVAL_KEYS` by
    `test_flow_diagnostics.py`'s `TestReservedExitConditionKeyStaysInSync
    WithDiagnosticsOptionalKey`) rather than re-declared a third time
    here."""
    offending: list[str] = []
    for example in design.acceptance_examples:
        if example.conditions is not None and _RESERVED_EXIT_CONDITION_KEY in example.conditions:
            offending.append(example.example_id)
    if offending:
        raise AcceptanceExamplePolicyError(
            f"acceptance_example(s) {sorted(offending)!r} declare a condition named "
            f"{_RESERVED_EXIT_CONDITION_KEY!r} -- it is rtb.flow.diagnostics's optional "
            "reserved exit-signal key, never an ordinary indicator reading; a condition "
            f"named {_RESERVED_EXIT_CONDITION_KEY!r} would construct but then never surface "
            "in a parsed record's conditions mapping, making this design silently "
            "unverifiable -- rename the condition (e.g. exit_score) instead"
        )


def _check_declared_directions_declared(design: StrategyDesign) -> None:
    """T4a (feature `rtbmt5-001-pivot-r2-verification`) -- ADMISSION
    policy: a NEW design must DECLARE the directions it supports.

    `StrategyDesign.declared_directions is None` means UNKNOWN -- never
    "trades nothing" -- and every design registered before that field
    existed carries exactly that, which is why this rule is admission-only
    (R2-B): `minting.py`'s defensive re-check re-reads an already-
    registered `design_json` and must keep accepting them, so this runs
    ONLY from `validate_strategy_design_for_registration()`.

    DECLARED, NEVER INFERRED. The check reads the field and nothing else.
    It does not consult `StrategyRequest.directions` (an authoring
    INTENT, never persisted into a design), the `logic` prose, the
    acceptance examples, the authored source, or the market, because none
    of those is the author stating which directions the strategy
    supports -- and a codebase that guessed one would be recording a
    support claim nobody made. The refusal is retryable and side-effect
    free: it raises before scaffold/DB draft, so a corrected declaration
    registers on the next ordinary attempt.

    `[]` and an unknown token are refused by `models.py`'s own
    `_canonical_declared_directions` at construction time, for every
    ordinary consumer of the model -- but that refusal is NOT sufficient
    here, and the paragraph this one replaces claimed it was. A
    `model_copy(update=...)` splice re-runs no field validator, so `()`,
    `('SIDEWAYS',)`, `(1,)` and a bare `"LONG"` all reached this gate and
    were ADMITTED: the only thing standing between the record and an
    empty or invented direction declaration was the shape layer's own
    validation, which an anonymous splice never triggers. So the gate
    re-checks the declaration's own shape and refuses each case itself,
    mirroring the construction-time validator's refusals without widening
    its vocabulary: `Direction` members only, at least one of them.

    STILL ADMISSION-only and STILL read-back safe (R2-B): a stored
    `design_json` is read back through `model_validate_json()`, which
    canonicalizes the field on the way in, so no design that could ever
    have been persisted is newly refused by this re-check, and
    `validate_strategy_design()` (the function `minting.py` re-runs
    defensively) never reads the field at all.

    The container guard (`str`/`bytes`/non-`Sequence`) is the SAME one
    `rtb.strategy_library.models.declared_direction_labels()` applies
    before it looks a direction up by MEMBER -- an uncanonical raw token
    like `"long"` is unusable downstream, and refusing it at the earliest
    boundary is the point rather than a duplicate of that later refusal.
    """
    declared = design.declared_directions
    if declared is None:
        raise DirectionDeclarationError(
            f"declared_directions is absent on strategy design "
            f"{design.strategy_id!r} -- a design registered from here on must DECLARE the "
            "direction(s) it supports: LONG, SHORT, or both. `null`/omitted means UNKNOWN "
            "and is refused at admission, because a published version whose supported "
            "direction nobody stated cannot be checked against a later reuse request; "
            "declaring a direction is a statement by the author about the strategy and is "
            "never inferred here from the request, the description, the acceptance "
            "examples or the source. Add `declared_directions` (e.g. [\"LONG\"] or "
            "[\"LONG\", \"SHORT\"]) and register again"
        )
    if isinstance(declared, (str, bytes)) or not isinstance(declared, Sequence):
        raise DirectionDeclarationError(
            f"declared_directions on strategy design {design.strategy_id!r} is "
            f"{declared!r}, not a sequence of direction values (LONG/SHORT) -- a bare "
            "value is not a declaration, and iterating a bare STRING would yield its "
            "own characters, none of them a direction. Declare a list/tuple such as "
            "[\"LONG\"] or [\"LONG\", \"SHORT\"], or omit the field to leave the "
            "direction UNKNOWN"
        )
    if not declared:
        raise DirectionDeclarationError(
            f"declared_directions on strategy design {design.strategy_id!r} is an EMPTY "
            "declaration -- an empty declaration asserts that the strategy trades no "
            "direction at all, which is never the support claim of a verifiable design "
            "(it is a positive statement about the strategy, not an absent one). Declare "
            "at least one direction (LONG, SHORT, or both), or omit the field to leave "
            "the direction UNKNOWN"
        )
    not_a_direction = [member for member in declared if not isinstance(member, Direction)]
    if not_a_direction:
        raise DirectionDeclarationError(
            f"declared_directions on strategy design {design.strategy_id!r} contains "
            f"member(s) {not_a_direction!r} that are not "
            f"{[member.name for member in Direction]!r} direction values -- a direction "
            "is declared by name and nothing else, and no unknown token may be recorded "
            "as a supported direction. Declare a `Direction` member, or omit the field to "
            "leave the direction UNKNOWN"
        )


def validate_strategy_design_for_registration(design: StrategyDesign) -> None:
    """R2-B (CRITICAL, design-round2.md § R2-B): the FULL admission gate
    for a design's FIRST registration -- `validate_strategy_design()`'s
    structural rules, THEN the admission-only rules that must never
    re-fire against an already-registered design (B3's risk envelope,
    change `rtb-flow-indicator-domain-declaration`'s legacy-`indicator`
    refusal and out-of-domain-reading refusal, B1's tolerance ceiling,
    B5's contradictory expectations, change `rtb-flow-condition-
    scale-declaration`'s `schema_version == 2`-when-scales rule, and
    change `rtb-flow-exit-verification`'s `exit`-as-condition-name
    refusal (Judgment Day CRITICAL 2, bounded fix round); see this
    module's own top-of-file "STRUCTURAL vs ADMISSION policy" section for
    B4's deliberate exclusion). Called ONLY from `rtb.flow.authoring.
    register_strategy_design()` -- the authoring/registration boundary,
    never from `minting.py`'s defensive re-check, which stays on the
    structural `validate_strategy_design()` alone.

    T4a (feature `rtbmt5-001-pivot-r2-verification`) adds the
    direction-declaration rule, and it is appended LAST on purpose: the
    rules above keep their existing first-violation-wins precedence, so a
    design that is BOTH undeclared and, say, missing its risk envelope
    still reports B3's error rather than the newer, more general one. That
    rule re-checks the declaration's SHAPE (presence, non-empty, members
    only) as well as its presence -- see `_check_declared_directions_
    declared()` for why the shape layer's own refusal is not sufficient
    once `model_copy(update=...)` can splice a field past it.

    The legacy-indicator and out-of-domain checks run BEFORE the
    tolerance-ceiling check: a design declaring `indicator`, or a
    bounded-domain reading outside its own domain, is a more fundamental
    authoring defect than any resulting tolerance-ceiling number, and
    computing that number for either case would otherwise produce a
    confusing near-zero ceiling with no explanation."""
    validate_strategy_design(design)
    _check_risk_envelope_declared(design)
    _check_no_legacy_indicator_scale_declared(design)
    _check_bounded_domain_reading_within_domain(design)
    _check_condition_tolerance_ceiling(design)
    _check_structured_expectation_contradiction(design)
    _check_schema_version_when_condition_scales_declared(design)
    _check_exit_condition_key_not_used_as_condition_name(design)
    _check_declared_directions_declared(design)
