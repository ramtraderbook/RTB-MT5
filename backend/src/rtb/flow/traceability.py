"""Traceability (change `rtb-flow-generation-front`, Slice 3, design §
"Traceability").

Links every design requirement (entry/exit signal description, the
risk rule, execution timing, each `acceptance_example`) to its
implementation evidence (which `StaticCheckCode`s passed, which
`ExampleVerdict`/`SemanticOutcome`, which `SignalEvalRecord.sequence`
numbers back it) and writes `traceability.json` deterministically -- no
clock, no randomness -- same discipline as `rtb.flow.generation`'s own
`manifest.json`.

`evidence` (the pre-existing REQUIRED string field on `TraceabilityEntry`)
stays a short human-readable one-line summary for every row; the
additive structured fields (`static_check_codes`/`semantic_verdict`/
`verification_record_ids`) are the machine-consumable projection of the
SAME fact -- never a second source of truth that could disagree with
`evidence`.

See `rtb.flow.semantics`'s own module docstring for why
`SemanticEvaluation` carries two fields (`records`,
`example_matched_sequences`) beyond the four the design's code block
literally shows -- this module reads them directly rather than
recomputing anything `evaluate_semantics()` already computed."""

from __future__ import annotations

import json
from pathlib import Path

from rtb.flow.models import EvaluationTiming, PositionSizingMode, StrategyDesign, TraceabilityEntry
from rtb.flow.semantics import (
    ANTI_LOOKAHEAD_VIOLATION_PREFIX,
    CONTINUOUS_EXPOSURE_VIOLATION_PREFIX,
    RISK_SIZING_VIOLATION_PREFIX,
    ExampleVerdict,
    SemanticEvaluation,
    longest_continuous_exposure_bars,
)
from rtb.flow.staticcheck import StaticCheckReport, StaticSeverity

__all__ = ["build_traceability_entries", "write_traceability"]

# Every STATIC code touching the trade/position/input contract (design
# § "Traceability", requirement-row table, `signals.entry_description`/
# `signals.exit_description` rows) -- `static_check_codes` on those two
# rows is the subset of this set that produced NO `fail`-severity
# finding (i.e. "every passing STATIC code").
_TRADE_INPUT_STATIC_CODES: tuple[str, ...] = (
    "TRADE_BYPASS",
    "POSITION_BYPASS",
    "INPUT_MISSING",
    "INPUT_TYPE_MISMATCH",
    "INPUT_EXTRA",
    "RESERVED_INPUT_MISSING",
)

_NEWBAR_GATE_CODE = "NEWBAR_GATE_MISSING"

# `ANTI_LOOKAHEAD_VIOLATION_PREFIX`/`RISK_SIZING_VIOLATION_PREFIX` --
# imported above from `rtb.flow.semantics`, the single source of truth
# for these message-prefix tags (see that module's `_check_*` helpers)
# -- used here purely to CLASSIFY which structural-check category
# fired, never to re-derive the violation's own truth (the loop's
# gating decision already happened via `semantic_evaluation.outcome`;
# this is forensics/reporting only).


def _passing_codes(
    static_report: StaticCheckReport, relevant_codes: tuple[str, ...]
) -> tuple[str, ...]:
    failed = {
        finding.code.value
        for finding in static_report.findings
        if finding.severity is StaticSeverity.FAIL
    }
    return tuple(code for code in relevant_codes if code not in failed)


def _entry_exit_record_ids(evaluation: SemanticEvaluation) -> tuple[int, ...]:
    return tuple(
        record.sequence for record in evaluation.records if record.signal.value != "none"
    )


def _risk_record_ids(evaluation: SemanticEvaluation) -> tuple[int, ...]:
    # Audit finding G3.2: MUST agree with `rtb.flow.semantics.
    # _check_risk_sizing()`'s own gating predicate (`lot == 0.0` is
    # skipped, every other lot -- including a NEGATIVE one -- is
    # evaluated). This filtered on `lot > 0.0` until this fix, so a run
    # whose only non-zero lots were negative was `REFUTED` by the
    # evaluator (G2.5: a negative lot is always a structural violation)
    # while this row's `verification_record_ids` stayed empty and its
    # `semantic_verdict` read `NOT_CHECKED` -- claiming the check never
    # ran when it in fact ran and refuted the design.
    return tuple(record.sequence for record in evaluation.records if record.lot != 0.0)


def _all_record_ids(evaluation: SemanticEvaluation) -> tuple[int, ...]:
    return tuple(record.sequence for record in evaluation.records)


def _risk_semantic_verdict(design: StrategyDesign, evaluation: SemanticEvaluation) -> str:
    """"VERIFIED"/"REFUTED"/"NOT_CHECKED" per the risk-sizing structural
    check SPECIFICALLY (design § "Traceability", risk row) -- not the
    whole-design `SemanticOutcome`. `NOT_CHECKED` when there is nothing
    for the check to have evaluated: a `fixed_cash_risk` design with
    neither `min_lot` nor `max_lot` declared, or zero `lot != 0` records
    observed.

    The REFUTED check runs FIRST, before either `NOT_CHECKED` short-
    circuit (fix accompanying G3.2/G2.5): `rtb.flow.semantics.
    _check_risk_sizing()` flags a NEGATIVE lot as a violation
    UNCONDITIONALLY, even for a `fixed_cash_risk` design with neither
    bound declared (G2.5) -- so "no bounds declared" can no longer be
    trusted to mean "the evaluator found nothing to flag here". Checking
    REFUTED first keeps this row from claiming `NOT_CHECKED` on exactly
    the case G2.5 exists to catch."""
    risk = design.risk
    if any(
        message.startswith(RISK_SIZING_VIOLATION_PREFIX)
        for message in evaluation.structural_violations
    ):
        return "REFUTED"
    if (
        risk.mode is PositionSizingMode.FIXED_CASH_RISK
        and risk.min_lot is None
        and risk.max_lot is None
    ):
        return "NOT_CHECKED"
    if not _risk_record_ids(evaluation):
        return "NOT_CHECKED"
    return "VERIFIED"


def _anti_lookahead_semantic_verdict(design: StrategyDesign, evaluation: SemanticEvaluation) -> str:
    """"VERIFIED"/"REFUTED"/"NOT_CHECKED" for the anti-lookahead
    structural check specifically (design § "Traceability", execution
    row). `NOT_CHECKED` when `evaluate_on != closed_bar` (documented
    non-goal) or zero records were observed at all."""
    if design.execution.evaluate_on.value != "closed_bar":
        return "NOT_CHECKED"
    if not evaluation.records:
        return "NOT_CHECKED"
    if any(
        message.startswith(ANTI_LOOKAHEAD_VIOLATION_PREFIX)
        for message in evaluation.structural_violations
    ):
        return "REFUTED"
    return "VERIFIED"


def _continuous_exposure_semantic_verdict(
    design: StrategyDesign, evaluation: SemanticEvaluation
) -> str:
    """"VERIFIED"/"REFUTED"/"NOT_CHECKED" for the continuous-exposure
    structural check specifically.

    It needs its OWN row rather than folding into the
    `execution.evaluate_on` row above: that row's verdict is computed by
    `_anti_lookahead_semantic_verdict`, which consults only the
    anti-lookahead prefix, so a design REFUTED purely on exposure would
    have been reported there as VERIFIED -- the traceability file
    contradicting the very outcome it exists to explain. The two are
    also genuinely different requirements that happen to share the
    `execution` namespace.

    `NOT_CHECKED` when zero records were observed -- the same "nothing to
    have evaluated" convention the risk row uses.

    The UNDECLARED-ceiling guard is a defensive PRECONDITION, not a
    reachable production branch (Judgment Day round 2): the caller omits
    this row entirely rather than emitting a `NOT_CHECKED` one, so an
    undeclared ceiling never reaches here through
    `build_traceability_entries`. It is kept because dropping it would
    make a direct call return `VERIFIED` for a check that never ran, and
    it is exercised directly by a test so it is covered rather than
    merely dead."""
    if design.execution.max_continuous_exposure_bars is None:
        return "NOT_CHECKED"
    if not evaluation.records:
        return "NOT_CHECKED"
    if any(
        message.startswith(CONTINUOUS_EXPOSURE_VIOLATION_PREFIX)
        for message in evaluation.structural_violations
    ):
        return "REFUTED"
    return "VERIFIED"


def _example_evidence(
    verdict: ExampleVerdict, matched_ids: tuple[int, ...], *, declares_exit: bool = False
) -> str:
    """`declares_exit` names WHICH claim the VERIFIED/REFUTED strings
    are about. Without it both read "the expected signal" even when
    an `expected_exit` example was the one verified or contradicted --
    the same class of false statement in a durable artifact that the
    `EXIT_UNOBSERVED` branch below was added to stop, left in the two
    branches beside it. Exit refutations are no longer hypothetical:
    a real EURUSD D1 design produced 12 of them."""
    if verdict is ExampleVerdict.UNCHECKED:
        return "no acceptance evidence requested (prose-only example)"
    if verdict is ExampleVerdict.NOT_OBSERVED:
        return "0 matching bar(s) observed for this example's declared conditions"
    if verdict is ExampleVerdict.VERIFIED:
        claim = "expected_exit claim" if declares_exit else "expected signal"
        return f"{len(matched_ids)}/{len(matched_ids)} matching bar(s) verified the {claim}"
    if verdict is ExampleVerdict.EXIT_UNOBSERVED:
        # Bounded fix round, CRITICAL 1: this verdict means condition-
        # matching bars WERE observed (this is deliberately NOT
        # `NOT_OBSERVED`) but none of them ever carried the `exit` key at
        # all -- `rtb.flow.semantics._verdict_for_matches()`'s own
        # "absence of counter-evidence is never evidence" invariant.
        # Before this branch existed, `EXIT_UNOBSERVED` fell through to
        # the catch-all below, which reads "at least one contradicted the
        # expected signal" -- a fabricated contradiction that never
        # happened, persisted verbatim into `traceability.json`. This
        # branch states what was actually observed instead.
        return (
            f"{len(matched_ids)} matching bar(s) observed; none of them reported an exit "
            "outcome, so the expected_exit claim is neither confirmed nor refuted"
        )
    claim = "expected_exit claim" if declares_exit else "expected signal"
    return (
        f"{len(matched_ids)} matching bar(s) observed; at least one contradicted the "
        f"{claim}"
    )


def build_traceability_entries(
    design: StrategyDesign,
    *,
    static_report: StaticCheckReport,
    semantic_evaluation: SemanticEvaluation,
) -> tuple[TraceabilityEntry, ...]:
    """Build one `TraceabilityEntry` per requirement row (design §
    "Traceability", requirement-row table): `signals.entry_description`,
    `signals.exit_description`, the risk rule, execution timing, and
    each `acceptance_examples[i]`. Pure, no IO -- `write_traceability()`
    is the separate IO step."""
    entries: list[TraceabilityEntry] = []

    passing_trade_input_codes = _passing_codes(static_report, _TRADE_INPUT_STATIC_CODES)
    entry_exit_ids = _entry_exit_record_ids(semantic_evaluation)
    overall_outcome = semantic_evaluation.outcome.value

    entries.append(
        TraceabilityEntry(
            requirement=design.signals.entry_description,
            code_ref="signals.entry",
            evidence=(
                f"{overall_outcome}: {len(passing_trade_input_codes)} static check(s) passed "
                f"for the trade/position/input contract; {len(entry_exit_ids)} SIGNAL_EVAL "
                "record(s) with a non-none signal observed"
            ),
            static_check_codes=passing_trade_input_codes,
            semantic_verdict=overall_outcome,
            verification_record_ids=entry_exit_ids,
        )
    )
    entries.append(
        TraceabilityEntry(
            requirement=design.signals.exit_description,
            code_ref="signals.exit",
            evidence=(
                f"{overall_outcome}: {len(passing_trade_input_codes)} static check(s) passed "
                f"for the trade/position/input contract; {len(entry_exit_ids)} SIGNAL_EVAL "
                "record(s) with a non-none signal observed"
            ),
            static_check_codes=passing_trade_input_codes,
            semantic_verdict=overall_outcome,
            verification_record_ids=entry_exit_ids,
        )
    )

    risk_ids = _risk_record_ids(semantic_evaluation)
    risk_verdict = _risk_semantic_verdict(design, semantic_evaluation)
    entries.append(
        TraceabilityEntry(
            requirement=f"risk.mode={design.risk.mode.value}",
            code_ref="risk",
            evidence=(
                f"{risk_verdict}: risk.mode={design.risk.mode.value}; {len(risk_ids)} "
                "SIGNAL_EVAL record(s) with lot != 0 observed"
            ),
            static_check_codes=None,
            semantic_verdict=risk_verdict,
            verification_record_ids=risk_ids,
        )
    )

    all_ids = _all_record_ids(semantic_evaluation)
    # Audit finding G3.3: `staticcheck._check_newbar_gate()` returns
    # immediately, WITHOUT evaluating anything, whenever
    # `design.execution.evaluate_on != closed_bar` -- it never emits a
    # FAIL finding in that case, but not because the design passed the
    # check; the check never ran at all. `_passing_codes()` alone cannot
    # tell "ran and passed" apart from "never ran" (both look like "no
    # FAIL finding present"), so reporting `NEWBAR_GATE_MISSING` as
    # passing here unconditionally would contradict `semantics.py`'s own
    # "absence of counter-evidence is never treated as evidence"
    # discipline, AND would disagree with `execution_verdict` below,
    # which already correctly reports `NOT_CHECKED` for exactly this
    # case. `None` (never "passing empty") mirrors the risk row's own
    # "nothing to report" convention a few lines above.
    newbar_gate_applicable = design.execution.evaluate_on is EvaluationTiming.CLOSED_BAR
    newbar_gate_codes = (
        _passing_codes(static_report, (_NEWBAR_GATE_CODE,)) if newbar_gate_applicable else None
    )
    execution_verdict = _anti_lookahead_semantic_verdict(design, semantic_evaluation)
    entries.append(
        TraceabilityEntry(
            requirement=f"execution.evaluate_on={design.execution.evaluate_on.value}",
            code_ref="execution.evaluate_on",
            evidence=(
                f"{execution_verdict}: execution.evaluate_on="
                f"{design.execution.evaluate_on.value}; {len(all_ids)} SIGNAL_EVAL "
                "record(s) observed"
            ),
            static_check_codes=newbar_gate_codes,
            semantic_verdict=execution_verdict,
            verification_record_ids=all_ids,
        )
    )

    exposure_ceiling = design.execution.max_continuous_exposure_bars
    if exposure_ceiling is not None:
        exposure_verdict = _continuous_exposure_semantic_verdict(design, semantic_evaluation)
        observed_exposure = longest_continuous_exposure_bars(semantic_evaluation.records)
        entries.append(
            TraceabilityEntry(
                requirement=(
                    f"execution.max_continuous_exposure_bars={exposure_ceiling}"
                ),
                code_ref="execution.max_continuous_exposure_bars",
                evidence=(
                    f"{exposure_verdict}: longest uninterrupted exposure observed was "
                    f"{observed_exposure} distinct bar(s) against a declared ceiling of "
                    f"{exposure_ceiling}; {len(all_ids)} SIGNAL_EVAL record(s) observed"
                ),
                static_check_codes=None,
                semantic_verdict=exposure_verdict,
                verification_record_ids=all_ids,
            )
        )

    for example in design.acceptance_examples:
        verdict = semantic_evaluation.example_verdicts[example.example_id]
        matched_ids = semantic_evaluation.example_matched_sequences.get(example.example_id, ())
        entries.append(
            TraceabilityEntry(
                requirement=f"{example.given} -> {example.expect}",
                code_ref=example.example_id,
                evidence=_example_evidence(
                    verdict, matched_ids, declares_exit=example.expected_exit is not None
                ),
                static_check_codes=None,
                semantic_verdict=verdict.value,
                verification_record_ids=matched_ids,
            )
        )

    return tuple(entries)


def write_traceability(project_dir: Path, entries: tuple[TraceabilityEntry, ...]) -> None:
    """Write `project_dir/traceability.json` as a canonical JSON array
    (design § "Traceability") -- `json.dumps([...], indent=2,
    sort_keys=True)` over each entry's own `model_dump(mode="json")`.
    No wall clock, no randomness -- byte-identical for identical
    `entries` ACROSS PLATFORMS (cross-agent Judgment Day round 1,
    finding D3, tasks.md 3.4).

    `json.dumps()` always emits plain `\\n` between lines, but the
    original `Path.write_text(payload, encoding="utf-8")` opened its
    file in TEXT mode with the default `newline=None`, which enables
    Python's universal-newline TRANSLATION on write: every `\\n` in
    `payload` is rewritten to `os.linesep` -- `\\r\\n` on Windows, the
    platform `run_generation_loop()` actually runs on (see `CLAUDE.md`'s
    own Windows-hosted toolchain). The prior docstring's "byte-identical
    for identical `entries`" claim was therefore FALSE on Windows: the
    written bytes depended on the writing platform, not just on
    `entries`, contradicting the claim outright. Fixed exactly like
    `rtb/tracking/logger.py`'s own `_log_text_artifact_verbatim()`
    (`backend/src/rtb/tracking/logger.py:74-80`, that module's own
    established convention for this identical problem): open with
    `newline=""` (disables ALL newline translation, on both read and
    write) and `.write()` the payload directly, so the bytes on disk are
    `payload.encode("utf-8")` exactly, containing only the `\\n` `json.
    dumps()` itself ever emits -- never a `\\r`."""
    with open(
        Path(project_dir) / "traceability.json", "w", encoding="utf-8", newline=""
    ) as handle:
        handle.write(
            json.dumps(
                [entry.model_dump(mode="json") for entry in entries],
                indent=2,
                sort_keys=True,
            )
        )
