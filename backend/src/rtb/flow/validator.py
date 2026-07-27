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
"""

from __future__ import annotations

from fractions import Fraction

from rtb.flow.errors import (
    AcceptanceExamplePolicyError,
    CapabilityPolicyError,
    ContradictionError,
    ParameterBoundsError,
    ParameterPolicyError,
)
from rtb.flow.models import (
    CapabilityTier,
    ConditionScale,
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
_INDICATOR_SCALE_CEILING = 1.0  # flat -- see `rtb.flow.semantics`'s
# copy of this constant for the full "one oscillator unit does not
# scale with the reading" rationale (design.md § "Decision 1").
_CONDITION_MAXIMUM_TOLERANCE = 1.0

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
# this exact ceiling verbatim -- no new constant (design.md §
# "Decision 1").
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
    site decides explicitly."""
    if scale is ConditionScale.INDICATOR:
        return _INDICATOR_SCALE_CEILING
    if scale is ConditionScale.ZERO_CENTERED:
        return _ZERO_SCALE_CEILING
    if scale is ConditionScale.PRICE:
        # No outer clamp at `_CONDITION_MAXIMUM_TOLERANCE` -- see `rtb.
        # flow.semantics`'s copy of this branch for the full "quote-unit
        # accident" rationale.
        return max(
            _CONDITION_ABSOLUTE_TOLERANCE, _PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected)
        )
    # `scale is None` -- UNDECLARED: fail closed to the strict
    # `price`-grade ceiling (R2-S2's fix).
    if abs(expected) < _ZERO_SCALE_THRESHOLD:
        return _ZERO_SCALE_CEILING
    return max(
        _CONDITION_ABSOLUTE_TOLERANCE,
        min(_PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected), _CONDITION_MAXIMUM_TOLERANCE),
    )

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
"Validator", cap 4c) -- 100x `rtb.optimization.config.MAX_GRID_POINTS`
(100), leaving headroom for MT5's own genetic optimizer while staying
finite (AgentQuant lesson: an unbounded search space is overfitting
fuel)."""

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
    """Rule 2, per parameter: `step > 0`, `minimum < maximum`,
    `minimum <= default <= maximum`."""
    if parameter.step <= 0:
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: step must be > 0, got {parameter.step!r}"
        )
    if parameter.minimum >= parameter.maximum:
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: minimum ({parameter.minimum!r}) must be < "
            f"maximum ({parameter.maximum!r})"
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
    to guess that declaring `condition_scales` is the fix."""
    too_wide: dict[str, str] = {}
    for example in design.acceptance_examples:
        if example.condition_tolerances is None:
            continue
        assert example.conditions is not None  # AcceptanceExample's own shape guarantee
        for key, tolerance in example.condition_tolerances.items():
            scale = (
                None if example.condition_scales is None else example.condition_scales.get(key)
            )
            ceiling = _explicit_condition_tolerance_ceiling(example.conditions[key], scale=scale)
            if tolerance > ceiling:
                scale_label = (
                    scale.value if scale is not None else "undeclared (strict price-grade)"
                )
                too_wide[f"{example.example_id}.{key}"] = (
                    f"{tolerance!r} exceeds {scale_label} ceiling {ceiling!r}"
                )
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


def validate_strategy_design_for_registration(design: StrategyDesign) -> None:
    """R2-B (CRITICAL, design-round2.md § R2-B): the FULL admission gate
    for a design's FIRST registration -- `validate_strategy_design()`'s
    structural rules, THEN the admission-only rules that must never
    re-fire against an already-registered design (B3's risk envelope,
    B1's tolerance ceiling, B5's contradictory expectations, and change
    `rtb-flow-condition-scale-declaration`'s `schema_version == 2`-when-
    scales rule; see this module's own top-of-file "STRUCTURAL vs
    ADMISSION policy" section for B4's deliberate exclusion). Called
    ONLY from `rtb.flow.authoring.register_strategy_design()` -- the
    authoring/registration boundary, never from `minting.py`'s defensive
    re-check, which stays on the structural `validate_strategy_design()`
    alone."""
    validate_strategy_design(design)
    _check_risk_envelope_declared(design)
    _check_condition_tolerance_ceiling(design)
    _check_structured_expectation_contradiction(design)
    _check_schema_version_when_condition_scales_declared(design)
