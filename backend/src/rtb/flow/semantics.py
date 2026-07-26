"""Semantic comparator + verdict lattice (change
`rtb-flow-generation-front`, Slice 3, design § "Verdict lattice").

`evaluate_semantics()` is a PURE evaluation of a `StrategyDesign`'s
`acceptance_examples` and three design-wide structural invariants
(anti-lookahead, own-position bound, risk-sizing consistency) against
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
    EvaluationTiming,
    PositionSizingMode,
    StrategyDesign,
)

__all__ = [
    "ANTI_LOOKAHEAD_VIOLATION_PREFIX",
    "RISK_SIZING_VIOLATION_PREFIX",
    "ExampleVerdict",
    "SemanticEvaluation",
    "SemanticOutcome",
    "evaluate_semantics",
]

# Condition-matching tolerance (design § "Condition-matching
# tolerance") -- module constants, mirrors `rtb.flow.validator`'s own
# "caps as module constants" precedent. `acceptance_examples` are
# hand-authored approximate scenario descriptions ("RSI around 27"),
# not an exact-replay assertion.
_CONDITION_ABSOLUTE_TOLERANCE = 1e-6

# Audit finding G2.4: this was 1% (0.01) until this fix. A single
# magnitude-derived relative percentage cannot distinguish "an FX price
# near 1.085" from "an oscillator near 70" -- both live in the SAME
# numeric neighbourhood (well under the ceiling below) a magnitude-only
# heuristic can see, yet the precision a design actually needs at those
# two scales differs by orders of magnitude. At the OLD 1% default, an
# EURUSD condition of `1.085` matched ANY reading within 0.01085 --
# roughly 100 pips, wide enough that a genuinely WRONG price condition
# (e.g. `1.095`, a full "big figure" away) was still accepted as a
# match. Tightened to 0.5% here so a price-scale claim like that no
# longer survives a 100-pip miss (0.5% of 1.085 is 0.005425, well under
# the 0.01 gap), while an oscillator-scale claim (0.5% of 70 is 0.35)
# keeps comfortably matching the same "about one unit" readings the
# tolerance was designed around. A design that needs a DIFFERENT
# precision than this default provides -- tighter OR looser -- states it
# explicitly via `AcceptanceExample.condition_tolerances` (models.py)
# instead of relying on this module trying to guess it.
_CONDITION_RELATIVE_TOLERANCE = 0.005  # 0.5%

# Hard ceiling on the RELATIVE term. Without it the tolerance grows
# without bound with the magnitude of the expected value, which is fine
# for the oscillator readings this tolerance was designed around but
# absurd once a condition carries a large-magnitude reading: 0.5% of a
# BTCUSD level (60000) is a 300-dollar match window, wide enough to turn
# a genuinely WRONG condition into a match, which is exactly the failure
# mode the verdict lattice exists to prevent.
#
# PRECISELY WHERE THIS BITES: with the 0.5% default above, the ceiling
# changes nothing below |expected| == 200, because only there does the
# relative term reach 1.0. A quoted FX level is NOT affected -- 0.5% of
# 1.0850 is 0.0054, far under the ceiling. The cases actually clamped
# are index, metal and crypto-scale readings, and any indicator whose
# natural range runs into the hundreds or beyond.
#
# The ceiling is expressed in the units the tolerance was conceived for:
# the bounded oscillators (RSI, Stochastic, MFI, Williams %R) all live
# on a 0-100 scale, where even the full ceiling is "one whole unit".
# Clamping to it can only ever make matching STRICTER -- it can never
# let something match that would not have matched before.
#
# Audit finding F6 (Judgment Day round 2): "the ceiling is not optional"
# (design-slice3.md § "Condition-matching tolerance") applies to BOTH
# branches of `_condition_matches()` below, not only the default
# (relative-term) one -- an explicit `AcceptanceExample.condition_
# tolerances` value is clamped to this SAME constant, so a design can
# never state a tolerance wide enough to loosen matching beyond what the
# default ever permits for any condition scale. `models.py` independently
# rejects an out-of-bounds explicit value at construction time.
_CONDITION_MAXIMUM_TOLERANCE = 1.0

_MISSING = object()

# Single source of truth for the structural-violation message prefixes
# `_check_anti_lookahead`/`_check_risk_sizing` emit below -- `rtb.flow.
# traceability` imports these SAME constants to classify which
# structural-check category fired (forensics/reporting only, never a
# second, independently-maintained copy of the literal wording that
# could silently drift out of sync -- design § "Traceability").
ANTI_LOOKAHEAD_VIOLATION_PREFIX = "anti-lookahead:"
RISK_SIZING_VIOLATION_PREFIX = "risk-sizing consistency:"


class ExampleVerdict(StrEnum):
    """One `AcceptanceExample`'s verification result (design § "Per-
    example verdict")."""

    VERIFIED = "VERIFIED"
    REFUTED = "REFUTED"
    NOT_OBSERVED = "NOT_OBSERVED"
    UNCHECKED = "UNCHECKED"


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


def _condition_matches(
    actual: float, expected: float, *, explicit_tolerance: float | None = None
) -> bool:
    if explicit_tolerance is not None:
        # G2.4: `AcceptanceExample.condition_tolerances` -- the design
        # itself states the precision this key's claim carries, so this
        # module never has to guess it from `expected`'s bare magnitude.
        # Still floored at the module's own absolute tolerance: a design
        # cannot request a strictly-zero-width comparison, which float
        # non-determinism across a real backtest run would turn into a
        # spurious refutation on every replay.
        #
        # Audit finding F6 (Judgment Day round 2): this branch used to
        # have NO ceiling at all -- `condition_tolerances={"rsi": 1000.0}`
        # matched literally any reading, reopening the exact "a wrong
        # reading gets read as a match" hole the default branch's own
        # `_CONDITION_MAXIMUM_TOLERANCE` clamp below exists to close.
        # `models.py` now also rejects an out-of-bounds value at
        # construction time (the design-facing shape gate), but this is a
        # PURE function any caller may feed directly, so it clamps to the
        # SAME ceiling independently rather than trusting that gate alone
        # (design-slice3.md § "Condition-matching tolerance": "The
        # ceiling is not optional... Clamping can only ever make matching
        # STRICTER" -- that guarantee must hold for BOTH branches, not
        # just the default one).
        tolerance = max(
            _CONDITION_ABSOLUTE_TOLERANCE,
            min(explicit_tolerance, _CONDITION_MAXIMUM_TOLERANCE),
        )
    else:
        tolerance = max(
            _CONDITION_ABSOLUTE_TOLERANCE,
            min(_CONDITION_RELATIVE_TOLERANCE * abs(expected), _CONDITION_MAXIMUM_TOLERANCE),
        )
    return abs(actual - expected) <= tolerance


def _bar_matches(
    record: SignalEvalRecord,
    conditions: Mapping[str, float],
    tolerances: Mapping[str, float] | None,
) -> bool:
    for key, expected in conditions.items():
        actual = record.conditions.get(key, _MISSING)
        if actual is _MISSING:
            # A condition key the example declares that no observed bar
            # ever carries at all counts as "no match" for that bar --
            # never a crash (design § "Per-example verdict").
            return False
        explicit_tolerance = None if tolerances is None else tolerances.get(key)
        if not _condition_matches(actual, expected, explicit_tolerance=explicit_tolerance):  # type: ignore[arg-type]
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
        if _bar_matches(record, example.conditions, example.condition_tolerances)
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
            if not _condition_matches(record.lot, risk.fixed_lot):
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


def evaluate_semantics(
    design: StrategyDesign, records: tuple[SignalEvalRecord, ...]
) -> SemanticEvaluation:
    """Evaluate every `design.acceptance_examples[i]` plus the three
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
    )
