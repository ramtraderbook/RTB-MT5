"""Semantic comparator + verdict lattice (change
`rtb-flow-generation-front`, Slice 3, design § "Verdict lattice").

`evaluate_semantics()` is a PURE evaluation of a `StrategyDesign`'s
`acceptance_examples` and five design-wide structural invariants
(anti-lookahead, own-position bound, own-position telemetry,
risk-sizing consistency, continuous exposure) against
the parsed `SignalEvalRecord`s. Returns DATA (`SemanticEvaluation`),
never raises for a "the design failed verification" outcome -- mirrors
`rtb.flow.staticcheck`'s own findings-are-data discipline.

## Honesty invariant (design § "Honesty / open tension #1")

The verdict lattice is built so the overall result can never read as
"verified" unless something was actually, positively observed to
match. Absence of counter-evidence is never treated as evidence.
`NOT_APPLICABLE` (a design that supplied zero structured examples) is
kept distinct from `INCONCLUSIVE` (a design that DID supply structured
examples but none of them fired in the observed window) -- the two look
similar but are never displayed/logged as equivalent (design §
"Architecture Decisions").

## `SemanticEvaluation` extension beyond the design's four listed fields

The design's own pseudocode for `build_traceability_entries()`
(`rtb.flow.traceability`) needs per-record and per-example matched-bar
detail (e.g. "every SIGNAL_EVAL record with signal != none", "the
matching bars' sequences") that the four fields the design's code block
literally shows (`outcome`, `example_verdicts`, `structural_violations`,
`records_observed`) cannot supply on their own -- `build_traceability_
entries()`'s own signature receives only `semantic_evaluation`, never
the raw `records` tuple directly. Rather than re-threading a fifth
positional argument through the loop-wiring pseudocode the design
pins verbatim, this module ADDITIVELY carries that detail on
`SemanticEvaluation` itself, as two extra fields with safe defaults
(`records`, `example_matched_sequences`) -- every one of the four
documented fields keeps its documented name, type, and meaning
unchanged."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from rtb.flow.diagnostics import SignalDecision, SignalEvalRecord
from rtb.flow.models import (
    AcceptanceExample,
    ConditionScale,
    EvaluationTiming,
    PositionSizingMode,
    StrategyDesign,
)

__all__ = [
    "ANTI_LOOKAHEAD_VIOLATION_PREFIX",
    "CONTINUOUS_EXPOSURE_VIOLATION_PREFIX",
    "MINIMUM_VERIFIED_MATCHING_BARS",
    "RISK_SIZING_VIOLATION_PREFIX",
    "ExampleVerdict",
    "SemanticEvaluation",
    "SemanticOutcome",
    "evaluate_semantics",
    "example_exit_evidence_counts",
    "example_match_counts",
    "longest_continuous_exposure_bars",
    "reaches_the_evidence_floor",
    "verified_example_match_counts",
]

# Condition-matching tolerance (design § "Condition-matching
# tolerance") -- module constants, mirrors `rtb.flow.validator`'s own
# "caps as module constants" precedent. `acceptance_examples` are
# hand-authored approximate scenario descriptions ("RSI around 27"),
# not an exact-replay assertion.
_CONDITION_ABSOLUTE_TOLERANCE = 1e-6

# Audit finding G2.4: this was 1% (0.01) until the prior hardening
# round, then 0.5% (0.005). Cross-agent Judgment Day round 1, findings
# B1+B2 (design.md § "B1 + B2"): 0.5% was STILL too loose at price
# scale -- 0.5% of an EURUSD reading of 1.085 is 0.005425 (roughly 50
# pips), so a claim of `1.085` matched an actual of `1.090`, a genuinely
# wrong price, with NO explicit tolerance involved at all. Tightened
# here to 0.1% (0.001): 0.1% of 1.085 is 0.001085 (~11 pips), so that
# same 50-pip miss no longer matches by default, while an
# oscillator-scale claim (0.1% of 70 is 0.07) still comfortably matches
# ordinary float noise around the same "about one unit" readings the
# tolerance was designed around. A design that needs a DIFFERENT
# precision than this default provides -- tighter OR (within the
# proportional ceiling below) looser -- states it explicitly via
# `AcceptanceExample.condition_tolerances` (models.py) instead of
# relying on this module trying to guess it.
_CONDITION_RELATIVE_TOLERANCE = 0.001  # 0.1%

# Hard ceiling on the DEFAULT branch's relative term (unchanged role
# from before this round). Without it the default tolerance grows
# without bound with the magnitude of the expected value, which is fine
# for the oscillator readings this tolerance was designed around but
# absurd once a condition carries a large-magnitude reading: 0.1% of a
# BTCUSD level (60000) is a 60-dollar match window, wide enough to turn
# a genuinely WRONG condition into a match, which is exactly the
# failure mode the verdict lattice exists to prevent.
#
# The ceiling is expressed in the units the tolerance was conceived for:
# the bounded oscillators (RSI, Stochastic, MFI, Williams %R) all live
# on a 0-100 scale, where even the full ceiling is "one whole unit".
# Clamping the DEFAULT branch to it can only ever make matching
# STRICTER than an unbounded relative term would -- it can never let
# something match that would not have matched before.
#
# Cross-agent Judgment Day round 1, findings B1+B2 (design.md § "B1 +
# B2") AMEND `design-slice3.md`'s prior wording ("the ceiling is not
# optional... clamping can only ever make matching STRICTER" applies to
# BOTH branches) -- see the `AMENDED` note above `_condition_matches()`
# below for why that guarantee no longer holds, by design, for the
# EXPLICIT branch. This constant now also serves as the outer clamp for
# the EXPLICIT branch's UNDECLARED-scale fallback ceiling (change
# `rtb-flow-condition-scale-declaration`, `_explicit_condition_
# tolerance_ceiling()` below) -- it is no longer, on its own, the
# explicit branch's ceiling for every case.
_CONDITION_MAXIMUM_TOLERANCE = 1.0

# Cross-agent Judgment Day round 1, finding B1 (design.md § "B1 + B2"):
# the EXPLICIT branch of `_condition_matches()` used to clamp directly
# to `_CONDITION_MAXIMUM_TOLERANCE` (a FLAT 1.0 ceiling with no
# relationship to the reading it bounds), so `condition_tolerances=
# {"close": 1.0}` against `conditions={"close": 1.085}` matched ANY
# reading in `[0.085, 2.085]` -- nearly two full "big figures" wide,
# where the default branch would have granted only ~0.001085 for the
# same reading. `condition_tolerances` exists because the magnitude
# heuristic cannot distinguish an FX price from an oscillator reading --
# a design that legitimately needs about one RSI unit must be able to
# say so -- so forbidding any loosening beyond the default would make
# the field useless for its one purpose. The round-1 fix bounded the
# explicit branch PROPORTIONALLY, using the SAME "relative-to-the-
# reading" shape the default branch already uses, with a single flat
# relative factor (2%) shared by every reading regardless of what kind
# of reading it was.
#
# ARITHMETIC MEASURED, audit finding R2-S2 (CRITICAL): the round-1
# comment claimed that 2% factor bought "~22 pips" at FX scale, but 2%
# of 1.085 is 0.0217 -- **217 pips**, ten times looser than the
# reasoning that picked it. Measured end to end: a design declaring
# `condition_tolerances={"close": 0.02}` passed `rtb.flow.validator.
# validate_strategy_design_for_registration()` and then VERIFIED a bar
# 100 pips away from the reading its own acceptance example states. Not
# a typo in isolation -- it was the reasoning the factor was CHOSEN by:
# a single proportional factor cannot serve both regimes this field
# exists for (~0.2% buys the intended ~22 pips at FX scale; ~3.7% buys
# the one RSI unit that is the field's other legitimate purpose, and
# those are 18x apart), and magnitude alone cannot pick the regime
# either -- USDJPY at 150.25 and RSI at 70.0 are the same size, so any
# threshold that routes RSI to the wide band routes a major FX pair
# there too.
#
# RETIRED (change `rtb-flow-condition-scale-declaration`, design.md §
# "Decision 1"): `_CONDITION_MAX_RELATIVE_TOLERANCE` is replaced by a
# ceiling keyed to the DECLARED `ConditionScale` (`models.py`) for the
# `conditions` key an explicit tolerance bounds, never to that key's own
# numeric magnitude -- magnitude discrimination is refuted (obs #3352).
# `price` gets the CORRECTED 0.2% relative factor
# (`_PRICE_SCALE_MAX_RELATIVE_TOLERANCE` below: 0.002 * 1.085 == 0.00217,
# the intended ~22 pips, not the 10x-looser 217 pips the old flat 2%
# factor actually delivered); `indicator` gets a FLAT one-unit ceiling
# (the retired `_INDICATOR_SCALE_CEILING`, see change `rtb-flow-
# indicator-domain-declaration` below for why it was later replaced by a
# codebase-owned domain table) instead of a relative one, since "about
# one oscillator unit" does not scale with the reading; an
# UNDECLARED key fails CLOSED to the strict `price`-grade ceiling
# (`_explicit_condition_tolerance_ceiling()` below), so a design that
# never declares `condition_scales` at all gets exactly the ~22-pip
# behavior R2-S2's fix demands, keeping the `_CONDITION_MAXIMUM_
# TOLERANCE` outer clamp and the R2-C near-zero fallback (below)
# unchanged. `rtb.flow.validator.validate_strategy_design_for_
# registration()` independently enforces the SAME scale-keyed formula at
# REGISTRATION time (design.md § "Decision 2", "mirrored verbatim in
# both siblings"; R2-B, CRITICAL, design-round2.md § R2-B, moved that
# check OUT of `models.py`'s construction-time validators and into the
# authoring/registration boundary specifically so it stops re-firing
# against an already-registered design on every read-back); this module
# clamps to it again here because `_condition_matches()` is a pure
# function any caller may feed a value that bypassed that gate.
_PRICE_SCALE_MAX_RELATIVE_TOLERANCE = 0.002  # 0.2% -- verified: EURUSD
# 1.085 -> 0.00217 (21.7 pips, pip = 0.0001); USDJPY 150.25 -> 0.3005
# (30.05 pips, pip = 0.01); XAUUSD 2000.0 -> 4.00 USD; BTCUSD 60000.0 ->
# 120.0 USD -- all exactly 0.2% of the reading, unit-invariant by
# construction (the R2-S2 lesson: never pick a fixed relative factor by
# eyeballing a single instrument's pip size).

# RETIRED (change `rtb-flow-indicator-domain-declaration`, resolving
# Judgment Day escalated finding P0-1, proposal.md): `indicator` used a
# FLAT ceiling that never consulted the reading -- "about one oscillator
# unit" is correct ONLY for the 0-100 family (RSI/Stochastic/MFI/
# Williams %R) the constant was designed around, but an HONEST `indicator`
# declaration on any OTHER bounded family (a normalised 0-1 stochastic, a
# `[-1, 1]` correlation) bought a window wider than the reading's ENTIRE
# range -- a 0.72 reading with `condition_tolerances={"stoch": 1.0}` got
# `[-0.28, 1.72]`, matching every possible value, so the condition
# asserted nothing. The judges split CRITICAL/WARNING on severity, which
# is why it escalated rather than being decided by tightening a number.
#
# Replaced below by a DOMAIN table the codebase owns (never the author):
# an author selects a MEMBER (`percent_0_100`, `unit_interval`,
# `correlation`), and the ceiling is DERIVED from that member's fixed
# domain, never hand-picked per member. `indicator` itself becomes
# LEGACY (`models.py`'s own `ConditionScale` docstring) -- still a legal,
# constructible enum value forever (R2-B read-back lesson), but it now
# falls through to the SAME fail-closed strict `price`-grade ceiling an
# undeclared key receives (see the fallback branch of `_explicit_
# condition_tolerance_ceiling()` below), which is NEVER LOOSER than the
# retired flat `1.0` -- strictly stricter below `|expected| == 500`,
# equal to it at and above that threshold (see that branch's own comment
# for the corrected wording and the verified numbers) -- and can
# therefore only ever shrink a match set, never grow it.

# Bounded-domain scale kinds (change `rtb-flow-indicator-domain-
# declaration`, design.md § "2.1 The domain table"): the DOMAIN is owned
# by the codebase, not the author -- an author picks a MEMBER, never a
# `(lo, hi)` pair, closing the circularity a free-form `condition_ranges`
# map would reopen (a ceiling the author sets is not a ceiling). The
# ceiling for a bounded-domain member is `_BOUNDED_DOMAIN_CEILING_
# FRACTION` (1%) of the domain's WIDTH, further clamped so the two-sided
# acceptance window `[expected - tau, expected + tau]` stays INSIDE the
# domain (the "window containment" term, `_explicit_condition_tolerance_
# ceiling()` below) -- a derived width term alone would still let a 0-1
# reading MISdeclared as `percent_0_100` buy the full `1.0` width.
# `percent_0_100` reproduces the retired flat `_INDICATOR_SCALE_CEILING`
# (1.0) EXACTLY for the family it was designed around -- a re-derivation
# of the intended behaviour, not a re-tuning of it -- and the other two
# members are DERIVED by the identical formula rather than hand-picked:
#
#   | Member          | Domain     | Width | 1% of width |
#   |-----------------|------------|-------|-------------|
#   | percent_0_100   | [0, 100]   | 100.0 | 1.0         |
#   | unit_interval    | [0, 1]     | 1.0   | 0.01        |
#   | correlation      | [-1, 1]    | 2.0   | 0.02        |
_BOUNDED_DOMAIN_CEILING_FRACTION = 0.01  # 1% of the declared domain's WIDTH

_CONDITION_SCALE_DOMAINS: Mapping[ConditionScale, tuple[float, float]] = {
    ConditionScale.PERCENT_0_100: (0.0, 100.0),
    ConditionScale.UNIT_INTERVAL: (0.0, 1.0),
    ConditionScale.CORRELATION: (-1.0, 1.0),
}

# R2-C (WARNING, design-round2.md § R2-C): the plain proportional
# formula is undefined AT zero -- a zero-centred reading (a MACD
# histogram, a momentum oscillator, any difference series) carries no
# scale information in `expected`, so the relative term collapses to `0`
# and the ceiling floors out at `_CONDITION_ABSOLUTE_TOLERANCE` (1e-6)
# regardless of what an author explicitly declared. Reproduced:
# `_condition_matches(0.01, 0.0, explicit_tolerance=0.05)` -- a
# `condition_tolerances={"macd_diff": 0.05}` an author explicitly
# declared, legal before this round -- returned `False`, because the
# 1e-6 ceiling silently overrode the declared `0.05` down to nothing.
# Below `_ZERO_SCALE_THRESHOLD`, proportionality has nothing to be
# proportional to, so a bounded, EXPLICIT fallback ceiling applies
# instead. Mirrored EXACTLY in `rtb.flow.validator` (both layers must
# agree on what an explicit tolerance is allowed to mean); at FX scale
# (1.085) the ceiling is untouched (now 0.00217 -- change `rtb-flow-
# condition-scale-declaration` corrected the price-scale factor itself,
# see `_PRICE_SCALE_MAX_RELATIVE_TOLERANCE` above -- well above the
# threshold), so R2-C does not reopen B1.
#
# `zero_centered` (change `rtb-flow-condition-scale-declaration`,
# design.md § "Decision 1") DECLARES this exact same constant instead of
# introducing a new one -- still true. What change
# `flow-zero-centered-magnitude-aware` corrected is the SCOPE: the
# constant is justified for the NEAR-ZERO regime, and `zero_centered`
# was applying it at EVERY magnitude, which made declaring the scale
# buy a WIDER window than declaring nothing (measured: 5000x at a
# reading of 0.01). A declared `zero_centered` reading and this
# near-zero fallback are now the same number WHERE THE FALLBACK APPLIES,
# and price-grade proportional above it -- see
# `_explicit_condition_tolerance_ceiling()` below.
_ZERO_SCALE_THRESHOLD = 1e-3
_ZERO_SCALE_CEILING = 0.1

# R2-E (WARNING, design-round2.md § R2-E): `_check_risk_sizing` below
# reuses `_condition_matches()` for its `fixed_lot` comparison, so B1+B2
# tightening the CONDITION default (`_CONDITION_RELATIVE_TOLERANCE`,
# 0.5% -> 0.1%) silently tightened LOT comparison 5x too -- a caller
# B1+B2's own scoping never considered. Reproduced: `lot=0.2995` against
# a declared `fixed_lot=0.30` (a 0.167% deviation of exactly the kind
# broker volume-step normalisation produces) went from matching (0.5%
# window, 0.0015 wide) to REFUTING the whole design (0.1% window, 0.0003
# wide). This constant restores the PRE-round-1 window for this ONE
# caller, passed explicitly via `_condition_matches(..., relative_
# tolerance=_LOT_RELATIVE_TOLERANCE)` rather than left to silently share
# whatever the condition-matching default happens to be tuned to.
_LOT_RELATIVE_TOLERANCE = 0.005  # 0.5% -- the pre-round-1 default

_MISSING = object()

# Single source of truth for the structural-violation message prefixes
# `_check_anti_lookahead`/`_check_risk_sizing` emit below -- `rtb.flow.
# traceability` imports these SAME constants to classify which
# structural-check category fired (forensics/reporting only, never a
# second, independently-maintained copy of the literal wording that
# could silently drift out of sync -- design § "Traceability").
ANTI_LOOKAHEAD_VIOLATION_PREFIX = "anti-lookahead:"
RISK_SIZING_VIOLATION_PREFIX = "risk-sizing consistency:"
CONTINUOUS_EXPOSURE_VIOLATION_PREFIX = "continuous exposure:"


class ExampleVerdict(StrEnum):
    """One `AcceptanceExample`'s verification result (design § "Per-
    example verdict")."""

    VERIFIED = "VERIFIED"
    REFUTED = "REFUTED"
    NOT_OBSERVED = "NOT_OBSERVED"
    UNCHECKED = "UNCHECKED"
    # Change `rtb-flow-exit-verification`, design § "Non-VERIFIED, non-
    # REFUTED case": `expected_exit` is declared, matching bars exist
    # (so this is NOT `NOT_OBSERVED`), but every one of them has
    # `exit_reported is None` -- no record ever carried the `exit` key
    # at all. Absence of counter-evidence is never evidence FOR the
    # claim (this module's own "Honesty invariant"), so this is neither
    # `VERIFIED` nor `REFUTED`. `evaluate_semantics()`'s outcome
    # aggregation (`ExampleVerdict.REFUTED`/`VERIFIED` membership tests
    # only) composes with this new member with ZERO change -- it behaves
    # like `NOT_OBSERVED` there, falling through to `INCONCLUSIVE`
    # exactly as an unchecked/unmatched example would.
    EXIT_UNOBSERVED = "EXIT_UNOBSERVED"


class SemanticOutcome(StrEnum):
    """The overall, design-wide semantic verification result (design §
    "Overall verdict -- `SemanticOutcome`")."""

    VERIFIED = "VERIFIED"
    REFUTED = "REFUTED"
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True, slots=True)
class SemanticEvaluation:
    """The complete result of one `evaluate_semantics()` call (design §
    "Overall verdict"). `example_verdicts` iterates
    `design.acceptance_examples` in declared order (deterministic dict
    insertion order). `records`/`example_matched_sequences` are an
    additive extension -- see this module's own docstring."""

    outcome: SemanticOutcome
    example_verdicts: Mapping[str, ExampleVerdict]
    structural_violations: tuple[str, ...]
    records_observed: int
    records: tuple[SignalEvalRecord, ...] = ()
    example_matched_sequences: Mapping[str, tuple[int, ...]] = field(default_factory=dict)
    # Change `rtb-flow-exit-verification`: an additive reference back to
    # the `StrategyDesign` this evaluation was produced from, defaulting
    # `None` so a hand-constructed `SemanticEvaluation` (e.g.
    # `test_flow_traceability.py`'s directly-built fixture, bypassing
    # `evaluate_semantics()`) stays valid unchanged.
    # `_distinct_matched_bar_count()` uses this to look up whether a
    # given example declared `expected_exit`, which restricts its
    # matched-bar count to exit-bearing bars only (design § "Evidence
    # floor"). `evaluate_semantics()` is the only production caller and
    # always populates it.
    design: StrategyDesign | None = None


def _explicit_condition_tolerance_ceiling(
    expected: float, *, scale: ConditionScale | None
) -> float:
    """Change `rtb-flow-condition-scale-declaration` (design.md §
    "Decision 2"): the ceiling an explicit `condition_tolerances` value
    may approach but never exceed, keyed to the DECLARED `scale` for the
    `conditions` key it bounds -- never to `expected`'s bare magnitude
    (magnitude discrimination is refuted, obs #3352; see this module's
    own R2-S2 comment above `_PRICE_SCALE_MAX_RELATIVE_TOLERANCE`).
    `scale` is keyword-required (no default) so every call site decides
    explicitly rather than silently falling back to undeclared. Mirrors
    `rtb.flow.validator._explicit_condition_tolerance_ceiling()`
    EXACTLY -- an automated drift guard
    (`test_flow_semantics.py`'s `TestValidatorSemanticsConditionTolerance
    ConstantsStayInSync`) proves both the constants and this function's
    branch structure stay numerically identical across both modules.

    UPDATED (change `rtb-flow-indicator-domain-declaration`, design.md §
    "2.2 The ceiling formula", resolving Judgment Day escalated finding
    P0-1): a bounded-domain member (`percent_0_100`, `unit_interval`,
    `correlation`) is keyed to a codebase-owned domain, never a flat
    per-member constant -- the ceiling is the smaller of 1% of the
    domain's width and the distance from `expected` to each domain
    boundary (window containment), floored at the module's absolute
    tolerance. The LEGACY `indicator` kind is deliberately absent from
    this branch and falls through to the SAME fail-closed path as
    `scale is None` at the bottom -- see that branch's own comment.

    UPDATED AGAIN (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 1 (F1)"): the width term is now EARNED, not
    merely declared -- see the bounded-domain branch's own comment below
    for the full rationale (the residual `rtb-flow-indicator-domain-
    declaration` left open: a reading MISdeclared onto a WIDER domain
    still bought a window up to that wider domain's own boundary)."""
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
        # contains it (a case registration already refuses before this
        # function is ever reached for a first-registered design; this
        # fallback exists purely so `min()` is never called on an empty
        # sequence for a caller that reaches this pure function some
        # other way). This is NOT the refuted magnitude heuristic (obs
        # #3352): magnitude never CHOOSES a family here -- it only
        # SUBTRACTS. The declared domain always contains `expected` for
        # any registered design, so the declared domain's own width is
        # itself always one of the candidates `min()` considers, which
        # makes `earned_width <= declared_width` structural, not
        # incidental -- every ceiling this branch can produce is `<=`
        # what the retired declared-width-only formula would have
        # produced (pinned by an executable sweep, `test_flow_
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
        # domain -- the declared domain remains the admission gate (it is
        # what registration checks `expected` against) and still supplies
        # containment, keeping the two-sided acceptance window
        # `[expected - tau, expected + tau]` INSIDE the domain the author
        # actually declared (design.md § "Window containment"). Only the
        # WIDTH term above changed.
        return max(
            _CONDITION_ABSOLUTE_TOLERANCE,
            min(
                earned_width,
                expected - lo,
                hi - expected,
            ),
        )
    if scale is ConditionScale.ZERO_CENTERED:
        # Change `flow-zero-centered-magnitude-aware`. This branch used
        # to `return _ZERO_SCALE_CEILING` UNCONDITIONALLY -- the only
        # branch in this function that never consulted `expected`, which
        # is verbatim the property that got `_INDICATOR_SCALE_CEILING`
        # retired as escalated finding P0-1.
        #
        # WHAT WAS WRONG, and it was the SCOPE rather than the constant.
        # `_ZERO_SCALE_CEILING` is justified for the NEAR-ZERO regime --
        # there, proportionality has nothing to be proportional to.
        # `zero_centered` reused it at EVERY magnitude, so declaring the
        # scale bought a WIDER window than failing closed for any
        # reading in roughly [1e-3, 50). Measured before this change:
        # `expected=0.01` bought 0.1 against an undeclared 2e-05 (5000x),
        # `0.5` -> 100x, `1.0` -> 50x. A design could VERIFY on bars that
        # contradicted its own acceptance example.
        #
        # But a reading of 30.0 is not near zero by any reading of the
        # word, and admits proportional tolerance exactly as a price of
        # 30.0 does. `zero_centered` is special only where its own
        # justification applies.
        #
        # So the branch now falls through to the SAME shape the
        # UNDECLARED fallback uses at the end of this function: flat
        # near zero, price-grade proportional above it. That reconciles
        # the two records that appeared to conflict rather than
        # overturning either -- `design.md § "Decision 1"` said this
        # reuses the same constant and introduces no new one (still
        # true), and `openspec/specs/rtb-flow-authoring/spec.md` says a
        # hand-picked FLAT ceiling reintroduces the retired defect (no
        # longer flat). Near zero the two were ALREADY identical, so the
        # regime `zero_centered` exists for is untouched.
        #
        # CONSEQUENCE, stated plainly: `zero_centered` now buys nothing
        # -- it is exactly equal to failing closed, never looser and
        # never stricter. It survives as a declaration of intent and as
        # a registration/routing signal, which is the shape `indicator`'s
        # demotion took, minus the refusal. Existing designs stay
        # constructible and none becomes unreadable (the R2-B lesson).
        return _undeclared_condition_tolerance_ceiling(expected)
    if scale is ConditionScale.PRICE:
        # Declared `price` carries NO outer clamp at
        # `_CONDITION_MAXIMUM_TOLERANCE` -- an absolute clamp here would
        # reintroduce the quote-unit accident R2-S2 closed: 0.2% of a
        # BTCUSD reading of 60000 is 120, and that IS the declared
        # semantic, not a bug to be clamped away. Still floored at the
        # module's absolute tolerance -- near zero, proportionality has
        # nothing to be proportional to, and the author's remedy is
        # `zero_centered`, not `price` (design.md § "Decision 1").
        return max(
            _CONDITION_ABSOLUTE_TOLERANCE, _PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected)
        )
    # `scale is None` (UNDECLARED) OR the LEGACY `ConditionScale.
    # INDICATOR` (change `rtb-flow-indicator-domain-declaration`, design.
    # md § "2.3 `indicator` becomes LEGACY"): both fail closed to the
    # strict `price`-grade ceiling (R2-S2's fix), keeping the R2-C
    # near-zero fallback AND the `_CONDITION_MAXIMUM_TOLERANCE` outer
    # clamp unchanged. The evaluator must NOT reject `indicator` outright
    # (that would brick an already-registered design on read-back, the
    # R2-B lesson) -- routing it through the strictest plausible branch
    # instead is always SAFE: this ceiling is NEVER LOOSER than the
    # retired flat `1.0`. CORRECTED (fix round 1, bounded review -- the
    # previous wording overclaimed "strictly stricter" unconditionally):
    # it is strictly stricter only for `|expected| < 500`; at and above
    # that threshold (`_CONDITION_MAXIMUM_TOLERANCE /
    # _PRICE_SCALE_MAX_RELATIVE_TOLERANCE == 1.0 / 0.002 == 500`) the
    # outer clamp makes it EQUAL to `1.0`, not below it -- verified:
    # `expected=499.0 -> 0.998`, `expected=500.0 -> 1.0`,
    # `expected=60000.0 -> 1.0`. The monotonicity conclusion is UNAFFECTED
    # by this correction: "shrink or stay equal" is what Decision 1's
    # contract needs, and that still holds -- this is a wording fix, not
    # a safety change.
    return _undeclared_condition_tolerance_ceiling(expected)


def _undeclared_condition_tolerance_ceiling(expected: float) -> float:
    """The strict, magnitude-aware ceiling: flat `_ZERO_SCALE_CEILING`
    where the reading is too close to zero for proportionality to mean
    anything, price-grade proportional above that, clamped by
    `_CONDITION_MAXIMUM_TOLERANCE`.

    Extracted by change `flow-zero-centered-magnitude-aware` so the
    UNDECLARED/LEGACY fallback and the declared `zero_centered` branch
    are the SAME CODE rather than two copies that agree today. They are
    required to be numerically identical, and a shared function makes
    that structural instead of a promise a later edit can break in one
    place."""
    if abs(expected) < _ZERO_SCALE_THRESHOLD:
        return _ZERO_SCALE_CEILING
    return max(
        _CONDITION_ABSOLUTE_TOLERANCE,
        min(_PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected), _CONDITION_MAXIMUM_TOLERANCE),
    )


def _condition_matches(
    actual: float,
    expected: float,
    *,
    explicit_tolerance: float | None = None,
    relative_tolerance: float | None = None,
    scale: ConditionScale | None = None,
) -> bool:
    """AMENDED (cross-agent Judgment Day round 1, findings B1+B2,
    design.md § "B1 + B2"): `design-slice3.md`'s prior wording for the
    explicit branch -- "it may never LOOSEN it beyond what the default
    would have granted for the same reading" -- is corrected here rather
    than merely re-satisfied. That guarantee was never actually
    deliverable: forbidding ANY loosening makes `condition_tolerances`
    useless for its one legitimate purpose (a design that needs about
    one RSI unit of slack, wider than the tiny default an oscillator
    reading gets, has no other way to say so). The delivered guarantee
    instead is "explicit is bounded by a ceiling keyed to the DECLARED
    scale kind of the reading it bounds, so no scale gets an absurd
    window" (change `rtb-flow-condition-scale-declaration`, replacing
    the single flat relative factor R2-S2 found 10x too loose --
    `_explicit_condition_tolerance_ceiling()` below).

    `scale` (change `rtb-flow-condition-scale-declaration`) is the
    caller's own `AcceptanceExample.condition_scales.get(key)` value for
    the `conditions` key being matched -- `None` when the key is
    undeclared, which fails closed to the strict `price`-grade ceiling.

    `relative_tolerance` (R2-E, WARNING, design-round2.md § R2-E) lets a
    caller OTHER than an `AcceptanceExample`'s own condition matching
    (`rtb.flow.semantics._check_risk_sizing`, comparing an observed lot
    against a declared `fixed_lot`) use this same proportional-default
    shape with ITS OWN relative factor instead of `_CONDITION_RELATIVE_
    TOLERANCE` -- see `_LOT_RELATIVE_TOLERANCE`'s own comment for why
    that caller must not share the module-wide default. That caller
    never passes `explicit_tolerance`, so `scale` is never consulted for
    it."""
    if explicit_tolerance is not None:
        # B1: the per-reading ceiling the explicit branch is now bounded
        # by -- see `_explicit_condition_tolerance_ceiling()`'s own
        # docstring for the full before/after rationale. `rtb.flow.
        # validator.validate_strategy_design_for_registration()`
        # independently rejects an out-of-scale explicit value at
        # REGISTRATION time using this SAME formula, but this is a PURE
        # function any caller may feed a value that bypassed that gate,
        # so it clamps to the ceiling again here rather than trusting
        # that gate alone.
        explicit_ceiling = _explicit_condition_tolerance_ceiling(expected, scale=scale)
        # Still floored at the module's own absolute tolerance: a design
        # cannot request a strictly-zero-width comparison, which float
        # non-determinism across a real backtest run would turn into a
        # spurious refutation on every replay.
        tolerance = max(
            _CONDITION_ABSOLUTE_TOLERANCE,
            min(explicit_tolerance, explicit_ceiling),
        )
    else:
        relative_factor = (
            _CONDITION_RELATIVE_TOLERANCE if relative_tolerance is None else relative_tolerance
        )
        tolerance = max(
            _CONDITION_ABSOLUTE_TOLERANCE,
            min(relative_factor * abs(expected), _CONDITION_MAXIMUM_TOLERANCE),
        )
    return abs(actual - expected) <= tolerance


def _bar_matches(
    record: SignalEvalRecord,
    conditions: Mapping[str, float],
    tolerances: Mapping[str, float] | None,
    scales: Mapping[str, ConditionScale] | None,
) -> bool:
    for key, expected in conditions.items():
        actual = record.conditions.get(key, _MISSING)
        if actual is _MISSING:
            # A condition key the example declares that no observed bar
            # ever carries at all counts as "no match" for that bar --
            # never a crash (design § "Per-example verdict").
            return False
        explicit_tolerance = None if tolerances is None else tolerances.get(key)
        # Change `rtb-flow-condition-scale-declaration`: the per-key
        # DECLARED scale, threaded from `example.condition_scales`
        # through `_matching_bars` -- `None` (undeclared) when the key
        # has no declaration, which `_condition_matches` fails closed on.
        scale = None if scales is None else scales.get(key)
        if not _condition_matches(
            actual, expected, explicit_tolerance=explicit_tolerance, scale=scale  # type: ignore[arg-type]
        ):
            return False
    return True


def _matching_bars(
    example: AcceptanceExample, records: tuple[SignalEvalRecord, ...]
) -> tuple[SignalEvalRecord, ...]:
    if not example.is_structured:
        return ()
    assert example.conditions is not None  # `is_structured` guarantees this
    return tuple(
        record
        for record in records
        if _bar_matches(
            record, example.conditions, example.condition_tolerances, example.condition_scales
        )
    )


def _verdict_for_matches(
    example: AcceptanceExample, matches: tuple[SignalEvalRecord, ...]
) -> ExampleVerdict:
    if not example.is_structured:
        return ExampleVerdict.UNCHECKED
    if not matches:
        return ExampleVerdict.NOT_OBSERVED
    # Fail-closed: ONE contradicting matching bar refutes the whole
    # example -- a design does not get to explain away a counter-example
    # by pointing at other bars that happened to agree.
    for record in matches:
        if (
            example.expected_long_signal is not None
            and (record.signal is SignalDecision.LONG) != example.expected_long_signal
        ):
            return ExampleVerdict.REFUTED
        if (
            example.expected_short_signal is not None
            and (record.signal is SignalDecision.SHORT) != example.expected_short_signal
        ):
            return ExampleVerdict.REFUTED
        # Change `rtb-flow-exit-verification`, design § "Exit Verdict Is
        # Fail-Closed": a matching record whose `exit_reported` is
        # PRESENT and contradicts `expected_exit` refutes the whole
        # example, exactly like the long/short checks above. A record
        # whose `exit_reported` is `None` makes no claim either way and
        # is never itself a contradiction.
        if (
            example.expected_exit is not None
            and record.exit_reported is not None
            and record.exit_reported != example.expected_exit
        ):
            return ExampleVerdict.REFUTED
    # Absence of counter-evidence is never evidence FOR the claim (this
    # module's own "Honesty invariant"): when `expected_exit` is declared
    # and NONE of the matching records ever carried the `exit` key at
    # all, this example is neither verified nor refuted.
    if example.expected_exit is not None and not any(
        record.exit_reported is not None for record in matches
    ):
        return ExampleVerdict.EXIT_UNOBSERVED
    return ExampleVerdict.VERIFIED


def _check_anti_lookahead(
    design: StrategyDesign, records: tuple[SignalEvalRecord, ...]
) -> str | None:
    """Structural check 1 (design § "Structural checks"): only when
    `evaluate_on == closed_bar`; `shift < 1` is a lookahead violation.
    No-op (vacuously fine) on `tick` -- documented non-goal."""
    if design.execution.evaluate_on != EvaluationTiming.CLOSED_BAR:
        return None
    violating = tuple(record.sequence for record in records if record.shift < 1)
    if not violating:
        return None
    return (
        f"{ANTI_LOOKAHEAD_VIOLATION_PREFIX} {len(violating)} SIGNAL_EVAL record(s) evaluated "
        f"with shift < 1 despite execution.evaluate_on == closed_bar "
        f"(sequences: {list(violating)})"
    )


def _check_own_position_count(records: tuple[SignalEvalRecord, ...]) -> str | None:
    """Structural check 2a (design § "Structural checks"): any record
    with `own_count > max_positions` (kernel-reported bound violated)."""
    violating = tuple(
        record.sequence for record in records if record.own_count > record.max_positions
    )
    if not violating:
        return None
    return (
        f"own-position bound: {len(violating)} SIGNAL_EVAL record(s) report own_count > "
        f"max_positions (sequences: {list(violating)})"
    )


def _check_own_position_telemetry(
    design: StrategyDesign, records: tuple[SignalEvalRecord, ...]
) -> str | None:
    """Structural check 2b (design § "Structural checks"): the emitted
    `max_positions` telemetry disagrees with `design.execution.
    max_positions` -- evidence `InpMaxPositions` was not correctly
    wired to `ctx.max_positions`."""
    declared = design.execution.max_positions
    violating = tuple(record.sequence for record in records if record.max_positions != declared)
    if not violating:
        return None
    return (
        f"own-position bound: {len(violating)} SIGNAL_EVAL record(s) report max_positions "
        f"disagreeing with design.execution.max_positions ({declared}) "
        f"(sequences: {list(violating)})"
    )


def _check_risk_sizing(
    design: StrategyDesign, records: tuple[SignalEvalRecord, ...]
) -> str | None:
    """Structural check 3 (design § "Structural checks"): only
    evaluated on records with `lot != 0` (`lot == 0.0` is `RiskSizing.
    mqh`'s own fail-closed "do not trade" sentinel, never itself a
    violation). `fixed_lot` mode: `lot` must equal `design.risk.
    fixed_lot` within tolerance. `fixed_cash_risk` mode: `lot` must
    satisfy declared `min_lot`/`max_lot` bounds wherever present --
    an undeclared bound is not checked EXCEPT that a negative lot is
    always a violation regardless of declared bounds (audit finding
    G2.5): a negative trade volume is never an executable order, so it
    cannot be "within policy" just because a design never bothered to
    declare a `min_lot`/`max_lot` floor to catch it. Previously, a
    `fixed_cash_risk` design with neither bound declared let `lot=-0.5`
    through with no violation at all."""
    risk = design.risk
    violating: list[int] = []
    for record in records:
        if record.lot == 0.0:
            continue
        # Defense in depth against a non-finite lot. `rtb.flow.
        # diagnostics` now refuses to parse one at all, but this module
        # is a PURE function over records that any caller may construct,
        # and every bound test below is a `<`/`>` comparison -- all of
        # which are FALSE for NaN. Without this guard a NaN lot would be
        # silently accepted as consistent with any declared risk policy,
        # which is the opposite of the fail-closed reading intended
        # here.
        if not math.isfinite(record.lot):
            violating.append(record.sequence)
            continue
        # G2.5: a negative volume is never executable, independent of
        # whatever bounds (or lack thereof) the design declared -- this
        # runs BEFORE the mode-specific bound checks below so a
        # `fixed_cash_risk` design with no declared `min_lot`/`max_lot`
        # can no longer let a negative lot through unflagged. `rtb.flow.
        # diagnostics.extract_signal_evals()` now also refuses to parse
        # a negative `lot` at all (see that module's own docstring), but
        # this module is a PURE function over records any caller may
        # construct and keeps this defense independently.
        if record.lot < 0.0:
            violating.append(record.sequence)
            continue
        if risk.mode is PositionSizingMode.FIXED_LOT:
            assert risk.fixed_lot is not None
            # R2-E: this caller's OWN relative tolerance
            # (`_LOT_RELATIVE_TOLERANCE`), not the condition-matching
            # module default -- see that constant's own comment.
            if not _condition_matches(
                record.lot, risk.fixed_lot, relative_tolerance=_LOT_RELATIVE_TOLERANCE
            ):
                violating.append(record.sequence)
        elif risk.mode is PositionSizingMode.FIXED_CASH_RISK:
            if risk.min_lot is not None and record.lot < risk.min_lot:
                violating.append(record.sequence)
            elif risk.max_lot is not None and record.lot > risk.max_lot:
                violating.append(record.sequence)
    if not violating:
        return None
    return (
        f"{RISK_SIZING_VIOLATION_PREFIX} {len(violating)} SIGNAL_EVAL record(s) report a lot "
        f"value inconsistent with design.risk (mode={risk.mode.value}) "
        f"(sequences: {violating})"
    )


def longest_continuous_exposure_bars(records: tuple[SignalEvalRecord, ...]) -> int:
    """The greatest number of DISTINCT bars across which `own_count`
    stayed at or above 1 without interruption -- the longest stretch of
    UNINTERRUPTED MARKET EXPOSURE, measured in the only unit the
    telemetry actually carries.

    NOT a per-position holding period, and the difference is real rather
    than terminological. `SignalEvalRecord` carries the AGGREGATE
    `own_count` and no position identity whatsoever, so two positions
    that overlap -- or that abut with no bar between them on which
    nothing was open -- are indistinguishable from one long position and
    are counted as a single run. Under `max_positions > 1` that is
    routine. This function reports exposure, claims exposure, and is
    named for exposure precisely so a caller cannot read a per-position
    guarantee into a number that never carried one.

    Distinct `bar_time`, never record count: a `tick` design emits many
    `SIGNAL_EVAL` records per bar, and counting records would report a
    holding period tens of times longer than the one that happened.
    Same counting rule as `_distinct_matched_bar_count`, for the same
    reason.

    Records are sorted by `sequence` first. The other structural checks
    only ever FILTER, so input order is immaterial to them; a run-length
    measurement is the one place it is load-bearing, and the emission
    order of a diagnostic log is not something this module should be
    trusting implicitly."""
    ordered = sorted(records, key=lambda record: record.sequence)
    longest = 0
    run_bars: set[object] = set()
    for record in ordered:
        if record.own_count >= 1:
            run_bars.add(record.bar_time)
            continue
        longest = max(longest, len(run_bars))
        run_bars = set()
    return max(longest, len(run_bars))


def _check_continuous_exposure(
    design: StrategyDesign, records: tuple[SignalEvalRecord, ...]
) -> str | None:
    """Structural check 4: uninterrupted market exposure observed across
    more distinct bars than `design.execution.max_continuous_exposure_bars`
    declares. (Numbered 4 because `_check_risk_sizing` above is 3; the
    module and `evaluate_semantics` docstrings said "three structural
    invariants" while four already ran, and now say five.)

    Inert when the ceiling is UNDECLARED, which is every design
    registered before the field existed -- see
    `ExecutionSettings.max_continuous_exposure_bars`' own docstring for why that is
    the correct default rather than a fail-open concession.

    What this catches is exposure that outlives the design's own exit
    rule: the rule stops firing (a discarded close result, a disarmed
    guard, a condition that can no longer be reached) and the position
    survives until something external -- a stop loss -- ends it. Under
    `max_positions = 1` that also silently suppresses every later entry,
    so the damage is never confined to the one trade.

    Three measurement caveats, all in the PERMISSIVE direction for a
    ceiling, stated rather than left for a reader to rediscover:

    1. The emission point is NOT pinned by any contract. `own_count` may
       be the value before or after a given bar's close executes, at the
       generated Expert's discretion, so an exactly-at-the-ceiling run
       can read one bar either way.
    2. A bar on which the Expert returns early without emitting (a
       `CopyBuffer` shortfall, say) carries no record, so a run spanning
       it is UNDERCOUNTED rather than split.
    3. A run is broken only by an OBSERVED `own_count == 0`. An Expert
       that stops emitting mid-run shrinks its own measured exposure.

    None of the three matters for what this check is for: it catches
    runaway exposure, which misses its ceiling by orders of magnitude,
    not off-by-ones. Authors declare against the OBSERVABLE (bars on
    which something is seen open), never against an intended time
    stop."""
    ceiling = design.execution.max_continuous_exposure_bars
    if ceiling is None:
        return None
    observed = longest_continuous_exposure_bars(records)
    if observed <= ceiling:
        return None
    return (
        f"{CONTINUOUS_EXPOSURE_VIOLATION_PREFIX} something stayed open across {observed} "
        f"consecutive bars of uninterrupted exposure, exceeding the declared "
        f"execution.max_continuous_exposure_bars of {ceiling} (aggregate exposure, not one "
        "position -- the telemetry carries no position identity)"
    )


def evaluate_semantics(
    design: StrategyDesign, records: tuple[SignalEvalRecord, ...]
) -> SemanticEvaluation:
    """Evaluate every `design.acceptance_examples[i]` plus the five
    design-wide structural invariants against `records` (design §
    "Verdict lattice"). Pure, deterministic, no IO -- never raises for
    a failed-verification outcome."""
    example_verdicts: dict[str, ExampleVerdict] = {}
    example_matched_sequences: dict[str, tuple[int, ...]] = {}
    for example in design.acceptance_examples:
        matches = _matching_bars(example, records)
        example_verdicts[example.example_id] = _verdict_for_matches(example, matches)
        example_matched_sequences[example.example_id] = tuple(
            record.sequence for record in matches
        )

    structural_violations = tuple(
        message
        for message in (
            _check_anti_lookahead(design, records),
            _check_own_position_count(records),
            _check_own_position_telemetry(design, records),
            _check_risk_sizing(design, records),
            _check_continuous_exposure(design, records),
        )
        if message is not None
    )

    if structural_violations or ExampleVerdict.REFUTED in example_verdicts.values():
        outcome = SemanticOutcome.REFUTED
    elif ExampleVerdict.VERIFIED in example_verdicts.values():
        outcome = SemanticOutcome.VERIFIED
    elif any(verdict is not ExampleVerdict.UNCHECKED for verdict in example_verdicts.values()):
        outcome = SemanticOutcome.INCONCLUSIVE
    else:
        outcome = SemanticOutcome.NOT_APPLICABLE

    return SemanticEvaluation(
        outcome=outcome,
        example_verdicts=example_verdicts,
        structural_violations=structural_violations,
        records_observed=len(records),
        records=records,
        example_matched_sequences=example_matched_sequences,
        design=design,
    )


# Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
# "Decision 2 (F2)" (fix round 1, Judgment Day FIXES 1+2): the minting
# evidence floor and its match-count helpers -- ORIGINALLY defined in
# `rtb.flow.verification` alone (mint-gate only, mirroring audit finding
# G2.3's placement) -- now live HERE instead, because `rtb.flow.
# generation`'s bounded-generation loop (FIX 2) must call the SAME
# predicate `freeze_and_mint` calls, or the two gates can drift apart
# again exactly the way audit finding F8 already closed for
# `NOT_APPLICABLE`. `rtb.flow.verification` imports FROM `rtb.flow.
# generation` (`GenerationResult`, `GenerationOutcomeKind`), so
# `rtb.flow.generation` importing back from `rtb.flow.verification`
# would be circular; `semantics.py` is the one module both already
# import, and it already owns `SemanticEvaluation`/`ExampleVerdict`, so
# this is where the shared predicate belongs. A design must carry at
# least one `VERIFIED` acceptance example resting on `>= 2` matching
# bars before it is treated as earning success at either gate -- `1` is
# a singleton, unable to distinguish "the declared rule fired" from "a
# coincidence on a single bar"; `2` is the smallest count that requires
# the declared behaviour to REPEAT, and every larger value is tuning
# with no principled stopping point (design.md § "2.1 Why two, and why
# not a tuned number"). This claims exactly what `2` buys and no more --
# it is NOT a claim of statistical power.
MINIMUM_VERIFIED_MATCHING_BARS = 2


def _distinct_matched_bar_count(evaluation: SemanticEvaluation, example_id: str) -> int:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor` (fix round 1,
    Judgment Day FIX 1): DISTINCT bar count for one example's matched
    sequences, never a raw matched-RECORD count. `evaluation.
    example_matched_sequences` holds one entry per matched `SIGNAL_EVAL`
    RECORD (a `record.sequence` value), but `EvaluationTiming.TICK` is a
    legal `execution.evaluate_on` value (`models.py`) whose anti-
    lookahead check is an explicit no-op for it (`_check_anti_lookahead`
    above), so an honest tick design can legitimately emit MULTIPLE
    `SIGNAL_EVAL` records for the SAME bar -- without this distinction,
    the evidence floor cleared on two ticks of ONE bar, while
    `MINIMUM_VERIFIED_MATCHING_BARS`, the mint-gate rejection message,
    and this change's own spec (`specs/rtb-flow-verification/spec.md`,
    "rests on two or more matching bars") all promise BARS, not records.

    Maps each matched `sequence` back to its originating record's
    `bar_time` (`SignalEvalRecord.bar_time`, `diagnostics.py`) via
    `evaluation.records`, then counts the DISTINCT set of `bar_time`
    values.

    CORRECTED (fix round 2, Judgment Day round 2): fix round 1 counted a
    matched `sequence` with no resolvable record as its OWN distinct bar,
    justified as "undercounting evidence is the unsafe direction". That
    reasoning is INVERTED for a FLOOR. This count is only ever compared
    against `MINIMUM_VERIFIED_MATCHING_BARS` as a lower bound, so
    OVER-counting is the permissive direction -- it lets an evaluation
    whose `records` are empty or incomplete clear the floor on N
    unresolvable sequences, re-enabling exactly the record-counting
    behaviour FIX 1 closed. UNDER-counting can only cause a REJECTION at
    the mint gate or a repair in the generation loop, which is fail
    closed. So an unresolvable `sequence` is now DROPPED.

    Unreachable on both production paths either way -- `freeze_and_mint`
    and `rtb.flow.generation`'s loop both feed an `evaluate_semantics()`
    result, which populates `records` and `example_matched_sequences`
    from the SAME record tuple, and `SignalEvalRecord.bar_time` is a
    required `str` -- but `SemanticEvaluation.records` defaults to `()`,
    so a future caller constructing one directly would otherwise inherit
    the permissive arm silently.

    Bounded fix round, item 3 (this function used to ALSO apply the
    exit-bearing restriction below, which leaked into `example_match_
    counts()` -- see that function's own docstring for the full defect):
    this is now the RAW, UNRESTRICTED distinct-bar count only. The
    exit-bearing restriction lives in `_distinct_exit_bearing_matched_
    bar_count()` below, applied only on the floor/exit-evidence path via
    `_matched_bar_count_for_evidence()`."""
    sequence_to_bar_time = {record.sequence: record.bar_time for record in evaluation.records}
    matched_sequences = evaluation.example_matched_sequences.get(example_id, ())
    return len(
        {
            sequence_to_bar_time[sequence]
            for sequence in matched_sequences
            if sequence in sequence_to_bar_time
        }
    )


def _distinct_exit_bearing_matched_bar_count(
    evaluation: SemanticEvaluation, example_id: str
) -> int:
    """Change `rtb-flow-exit-verification`, design § "Evidence floor":
    the counted sequences are restricted to EXIT-BEARING matches only
    (`SignalEvalRecord.exit_reported is not None`) -- a condition-
    matching bar that never carried the `exit` key at all shows no exit
    behaviour, so it cannot contribute evidence that a declared exit
    claim REPEATS.

    Extracted from `_distinct_matched_bar_count()` (bounded fix round,
    item 3): the restriction used to live INSIDE that function and apply
    unconditionally whenever the example declared `expected_exit`, which
    made it fire for `example_match_counts()` too -- a payload key its
    own docstring promises is the UNRESTRICTED count for every example.
    Two bad consequences followed: `example_match_counts` silently
    changed meaning for `expected_exit`-declared examples, and
    `example_exit_evidence_counts()` became value-identical to it (the
    raw count was surfaced nowhere). This function is now called ONLY
    from `_matched_bar_count_for_evidence()` (the floor path) and
    directly from `example_exit_evidence_counts()` (which only ever asks
    about `expected_exit`-declared examples in the first place, so it
    always wants this restricted count, never the raw one)."""
    sequence_to_bar_time = {record.sequence: record.bar_time for record in evaluation.records}
    matched_sequences = evaluation.example_matched_sequences.get(example_id, ())
    sequence_to_exit_reported = {
        record.sequence: record.exit_reported for record in evaluation.records
    }
    exit_bearing_sequences = tuple(
        sequence
        for sequence in matched_sequences
        if sequence_to_exit_reported.get(sequence) is not None
    )
    return len(
        {
            sequence_to_bar_time[sequence]
            for sequence in exit_bearing_sequences
            if sequence in sequence_to_bar_time
        }
    )


def _matched_bar_count_for_evidence(evaluation: SemanticEvaluation, example_id: str) -> int:
    """The bar count the EVIDENCE FLOOR uses for one example (bounded fix
    round, item 3): the exit-bearing-restricted count when the example
    declares `expected_exit`, the raw/unrestricted count otherwise --
    exactly `_distinct_matched_bar_count()`'s PRE-fix behaviour, now
    named and scoped to the one caller (`verified_example_match_counts()`)
    that legitimately needs the restriction. `evaluation.design` (set by
    `evaluate_semantics()`, `None` for a hand-constructed evaluation) is
    how this looks up the example's own `expected_exit`; when
    `evaluation.design` is `None`, or the example is not found there, or
    it declares no `expected_exit`, this falls through to the raw count,
    unchanged from before change `rtb-flow-exit-verification`."""
    example = None
    if evaluation.design is not None:
        example = next(
            (ex for ex in evaluation.design.acceptance_examples if ex.example_id == example_id),
            None,
        )
    if example is not None and example.expected_exit is not None:
        return _distinct_exit_bearing_matched_bar_count(evaluation, example_id)
    return _distinct_matched_bar_count(evaluation, example_id)


def example_match_counts(evaluation: SemanticEvaluation) -> dict[str, int]:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
    "Decision 2 (F2)", § "2.4 Payload": per-example matched DISTINCT-BAR
    count for EVERY example (not only `VERIFIED` ones), derived from
    `evaluation.example_matched_sequences` resolved through `_distinct_
    matched_bar_count` (fix round 1, FIX 1 -- records, not bars, prior to
    this). Surfaced in both `verify_semantic`'s and `freeze_and_mint`'s
    payloads so thin evidence is visible during ADVISORY triage, not only
    at the closing mint gate. Additive only -- a new key, never a change
    to an existing one.

    Bounded fix round, item 3: this is ALWAYS the raw, unrestricted
    count, even for an `expected_exit`-declared example -- a condition-
    matching bar that never carried the `exit` key still counts here
    (only the evidence-floor path, `verified_example_match_counts()`,
    restricts to exit-bearing bars). Before this fix, the restriction
    leaked in here too, silently changing this key's meaning for
    `expected_exit`-declared examples and making `example_exit_evidence_
    counts()` value-identical to this one."""
    return {
        example_id: _distinct_matched_bar_count(evaluation, example_id)
        for example_id in evaluation.example_verdicts
    }


def example_exit_evidence_counts(evaluation: SemanticEvaluation) -> dict[str, int]:
    """Change `rtb-flow-exit-verification`, design § "Surface per-example
    exit-evidence counts": per-example DISTINCT exit-bearing matched-bar
    count, for every example that declares `expected_exit` (regardless of
    its verdict) -- the SAME restricted count the evidence floor already
    applies to an exit-declared example's floor contribution (design §
    "Evidence floor"), made explicitly VISIBLE during ADVISORY triage
    (`verify_semantic`) and at the closing gate (`freeze_and_mint`),
    rather than only implicitly shaping the pass/fail decision. Mirrors
    `example_match_counts`'s own "surfaced in both payloads" placement
    and additive-only discipline: a design with no `expected_exit`
    examples at all yields an empty mapping, and `evaluation.design is
    None` (a hand-constructed evaluation) likewise yields an empty
    mapping rather than raising.

    Bounded fix round, item 3: calls `_distinct_exit_bearing_matched_bar_
    count()` directly (never the raw `_distinct_matched_bar_count()`) --
    every example iterated here already declares `expected_exit`, so the
    restricted count is always the right one; this is now genuinely
    DIFFERENT from `example_match_counts()`'s raw count whenever a
    condition-matching bar never carried the `exit` key, closing the
    "surfaced nowhere" gap the leaked restriction used to cause."""
    if evaluation.design is None:
        return {}
    return {
        example.example_id: _distinct_exit_bearing_matched_bar_count(evaluation, example.example_id)
        for example in evaluation.design.acceptance_examples
        if example.expected_exit is not None
    }


def verified_example_match_counts(evaluation: SemanticEvaluation) -> dict[str, int]:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
    "Decision 2 (F2)", § "2.3 Data source": matched DISTINCT-BAR count for
    every `VERIFIED` example ONLY -- the subset `reaches_the_evidence_
    floor()` below checks against `MINIMUM_VERIFIED_MATCHING_BARS`, and
    the exact payload `freeze_and_mint`'s (and, since FIX 2, `rtb.flow.
    generation`'s loop's own) evidence-floor rejection reports so the
    remedy (which example(s) are thin) is immediate.

    Bounded fix round, item 3: uses `_matched_bar_count_for_evidence()`,
    which restricts to exit-bearing bars ONLY for an `expected_exit`-
    declared example -- the floor's own narrowing is unaffected by this
    fix; only `example_match_counts()` (a different, sibling function)
    stopped inheriting that restriction."""
    return {
        example_id: _matched_bar_count_for_evidence(evaluation, example_id)
        for example_id, verdict in evaluation.example_verdicts.items()
        if verdict is ExampleVerdict.VERIFIED
    }


def reaches_the_evidence_floor(evaluation: SemanticEvaluation) -> bool:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
    "Decision 2 (F2)": `True` iff at least one `VERIFIED` acceptance
    example rests on `>= MINIMUM_VERIFIED_MATCHING_BARS` DISTINCT matching
    bars. Called from `freeze_and_mint` (`rtb.flow.verification`) AFTER
    the existing `REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE` outcome
    rejection, and (fix round 1, FIX 2) from `rtb.flow.generation`'s
    bounded-generation loop at the equivalent point in its own SEMANTIC
    stage -- the two gates share this ONE predicate rather than each
    maintaining an independent copy of the rule. `evaluate_semantics()`'s
    own outcome is unaffected by it (mint-gate/loop-gate ONLY, G2.3
    precedent)."""
    return any(
        count >= MINIMUM_VERIFIED_MATCHING_BARS
        for count in verified_example_match_counts(evaluation).values()
    )


def unobserved_declared_exit_ids(evaluation: SemanticEvaluation) -> tuple[str, ...]:
    """Return declared exit claims whose proof is INCOMPLETE.

    A declared claim (`example.expected_exit is not None`) whose evidence
    never exercised it is missing proof -- neither a satisfied claim nor a
    refutation. Two verdicts mean exactly that: `EXIT_UNOBSERVED`, when
    matching bars existed but NONE carried the `exit` key, and
    `NOT_OBSERVED`, when NO bar matched that example at all, so its claim was
    never exercised in the first place. `REFUTED` is deliberately NOT one of
    them: that is a STRATEGY refutation, rejected by the outcome branch, and
    reporting it here would mislabel measured counter-evidence as absent
    evidence.

    This single predicate is shared by the generation repair loop and the
    closing mint gate so an exit claim cannot be accepted by one boundary
    and refused by the other.
    """
    if evaluation.design is None:
        return ()
    declared = {
        example.example_id
        for example in evaluation.design.acceptance_examples
        if example.expected_exit is not None
    }
    return tuple(
        example_id
        for example_id, verdict in evaluation.example_verdicts.items()
        if example_id in declared
        and verdict in (ExampleVerdict.EXIT_UNOBSERVED, ExampleVerdict.NOT_OBSERVED)
    )
