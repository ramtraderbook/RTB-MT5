# Proposal: RTB-Flow Exit Verification

## Intent

The semantic layer verifies ENTRIES only: `AcceptanceExample` expresses `expected_long_signal`/`expected_short_signal` and nothing else (`models.py:612-618`); `SignalSpec.exit_description` is unchecked prose. Measured consequence: on a real EURUSD D1 run, three positions outlived their own exit rule — one for 545 bars, 46% of the window — and `run_semantic` returned VERIFIED over 1557 SIGNAL_EVAL records containing the whole episode. For mean-reversion designs the exit IS the edge (0.428 payoff ratio is an exit property). Existing guards bound the gap but miss it: `TRADE_RESULT_UNCHECKED` (`staticcheck.py:165,2691`) catches the discarded-return MECHANISM; `_check_continuous_exposure` (`semantics.py:808-884`) catches the runaway-exposure SYMPTOM, only when declared. Neither catches an exit firing at the WRONG TIMES (wrong bar reference, unreachable condition masked by the stop, premature exit).

## Scope

### In Scope
- Optional reserved SIGNAL_EVAL payload key declaring "an exit happened on this bar" (parser: `diagnostics.py`).
- `AcceptanceExample.expected_exit: bool | None`, additive, requires `conditions` (mirrors sibling expectations).
- Fail-closed verdict extension in `_verdict_for_matches` (`semantics.py:628-649`): a matching record with the key ABSENT is evidence for neither side; refutation requires a present, contradicting key.
- Shape-level static check (spirit of `PARAM_UNREFERENCED`): a design declaring `expected_exit` must reference the exit key in source. No dataflow.
- Delta narrowing `flow-kernel-trade-surface` "Exit Signal Vocabulary Stays Unchanged (Non-Goal)" (spec.md:138-149).

### Out of Scope
- `SignalDecision` stays `none|long|short` — the exit is a separate key, never a fourth decision value.
- Repairing `rsi2-connors-h1`/`rsi2-connors-d1` (known `g_dir` bug, handled separately).
- Amending stored designs: `design_json` is write-once (`schema.py:1816`, `strategy_designs_design_json_immutable`) — adoption is by registering NEW designs only.

## Decisions (verified, do not reopen)

1. **Declare, do not infer.** Inferring exits from `own_count` transitions is unsound: `Signal_Log` (`SignalLogger.mqh:85-97`) is a generic string emitter — the EA chooses emission point, so nothing pins whether `own_count` is pre- or post-close. Verified.
2. **Trust model unchanged.** `own_count`/`lot`/`signal` are already EA-self-reported (`_RESERVED_SIGNAL_EVAL_KEYS`, `diagnostics.py:272-279`); one more self-reported field adds no new trust assumption.
3. **Optionality mechanism.** `_RESERVED_SIGNAL_EVAL_KEYS` is the exact REQUIRED set; unknown keys already flow into `conditions`. The new key becomes OPTIONAL-reserved: extracted/typed when present, `SignalEvalRecord` field `None` when absent — every stored D1/H1 log parses unchanged. (It MUST be reserved: left unknown, an emitted `exit=1` silently coerces into a `conditions` float.)
4. **No `schema_version` gate** — `expected_exit` reinterprets no existing field, unlike `condition_scales` (precedent: `max_continuous_exposure_bars`).
5. **Non-goal half-superseded.** The requirement forbids two things; only "no exit-specific field is present or expected" (and the `AcceptanceExample` prohibition) is superseded — its reversal condition holds now (measured VERIFIED overstay). It was never entered in `docs/NON-GOALS.md`, so it carried no reversal condition. The RETAINED half (SignalDecision unchanged) SHOULD enter the register, with reversal condition: a design family needing exits distinguishable per-direction that one boolean key cannot express.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `flow-kernel-trade-surface`: narrow the non-goal requirement to SignalDecision-only.
- `rtb-flow-verification`: exit-expectation matching, fail-closed absent-evidence rule, parser optional-reserved key.
- `rtb-flow-authoring`: `expected_exit` model field + registration validation + shape static check.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/flow/diagnostics.py` | Modified | Optional reserved exit key |
| `backend/src/rtb/flow/models.py` | Modified | `expected_exit` field |
| `backend/src/rtb/flow/semantics.py` | Modified | Verdict extension |
| `backend/src/rtb/flow/staticcheck.py` | Modified | Shape check |
| `backend/mql5/kernel/` | Possibly none | Emission stays EA-side free text |
| `openspec/specs/flow-kernel-trade-surface/spec.md` | Modified | Non-goal delta |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| One-way rollback: `extra="forbid"` bricks read-back once any `design_json` carries `expected_exit` (models.py:629-641 precedent) | High (by design) | Rollback gate query below |
| Self-reported key is fabricable | Med | Disclosed residual, same class as `signal` (SignalLogger.mqh G5.3 note) |
| Absent-key rule silently weakens examples to NOT-VERIFIED | Low | Payload reports per-example exit-evidence counts |

## Rollback Plan

Revertible until the first `strategy_designs.design_json` row persists `expected_exit`:
`SELECT COUNT(*) FROM strategy_designs WHERE design_json LIKE '%expected_exit%'` — non-zero means the field must stay constructible forever (write-once, migration 016, no repair path). Parser key and verdict logic revert freely; stored logs never require the key.

## Dependencies

- None external. Precedents: `condition_scales` (additive field), G2.3 lattice decision, F8 shared-predicate contract.

## Success Criteria

- [ ] The measured D1 overstay episode, replayed with an `expected_exit` example, produces REFUTED — not VERIFIED.
- [ ] All stored diagnostic logs parse unchanged; every pre-change design constructs via `model_validate_json`.
- [ ] A matching record without the exit key never VERIFIES an `expected_exit` claim.
- [ ] `SignalDecision` diff is empty; safety-invariant scan passes.

## Proposal question round

Constraints arrived pre-decided; assumptions needing operator review: (a) exact reserved key name (proposal assumes `exit`, value `0|1`; `end` is taken); (b) retained SignalDecision non-goal enters `docs/NON-GOALS.md` with the reversal condition above; (c) refutation semantics — one present-and-contradicting matching bar refutes (mirrors existing fail-closed rule), absent keys never refute.
