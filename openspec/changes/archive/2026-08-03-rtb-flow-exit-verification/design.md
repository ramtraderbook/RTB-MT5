# Design: RTB-Flow Exit Verification

## Technical Approach

Add an optional reserved `exit` key (`0|1`) to the SIGNAL_EVAL contract, an additive `AcceptanceExample.expected_exit: bool | None`, fail-closed exit matching in `_verdict_for_matches`, and a shape-level static check. Declare-don't-infer (proposal Decision 1); trust model unchanged (`exit` joins the already-self-reported `own_count`/`lot`/`signal` — fabricability is a disclosed residual of the same class as `signal`, not a new assumption).

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Parser slot | New `_OPTIONAL_SIGNAL_EVAL_KEYS = ("exit",)`; excluded from the `conditions` loop alongside `_RESERVED_SIGNAL_EVAL_KEYS` | Adding to `_RESERVED_SIGNAL_EVAL_KEYS` | That tuple is the exact REQUIRED set (`extract_signal_evals()` raises on absence — named by function, not line number; corrected, bounded fix round item 8: this row previously cited `diagnostics.py:484`, already stale); `exit` must be optional. Left unknown, `exit=1` coerces into a `conditions` float and corrupts matching — reservation is the load-bearing constraint. |
| Optionality on record | `SignalEvalRecord.exit_reported: bool | None = None`; absent → `None`, `"0"` → `False`, `"1"` → `True`, any other present value → `DiagnosticParseError` | int coercion; treating absent as `False` | Strict literal comparison matches G2.6 ASCII strictness; absent-means-False would manufacture refutations. Defaulted field keeps existing keyword constructions and equality tests green; stored D1/H1 logs and every `fixtures/diagnostics/` file parse unchanged (`exit` verified absent from all). |
| Non-VERIFIED, non-REFUTED case | New `ExampleVerdict.EXIT_UNOBSERVED`: conditions matched but no matching record carried `exit` while `expected_exit` is declared | Reusing `NOT_OBSERVED`; counting as VERIFIED | Absence of counter-evidence is never evidence (module invariant). Aggregation (`evaluate_semantics()`'s own outcome-lattice block, named by function rather than line number — corrected, bounded fix round item 8: this row previously cited `semantics.py:889-892`, already stale) tests membership of REFUTED/VERIFIED only, so the new member composes with zero aggregation change — it behaves like NOT_OBSERVED there. Verdicts are never persisted, so the enum is safely extensible. `TestNoNewRefutedMonotonicity`'s reachability table must be extended, not weakened. Bounded fix round item 1 (Judgment Day CRITICAL 1): `rtb.flow.traceability._example_evidence()` originally had NO dedicated branch for this verdict and fell into a catch-all reading "at least one contradicted the expected signal" — a fabricated contradiction; it now has its own branch. |
| Evidence floor | An exit-only VERIFIED example DOES count toward `MINIMUM_VERIFIED_MATCHING_BARS`, but its count is distinct `bar_time`s of exit-bearing agreeing matches only | Counting all condition-matching bars | The floor's claim is "the behaviour repeats"; a bar without the key shows no exit behaviour. Restricting the count in `verified_example_match_counts()` (corrected, bounded fix round item 8: this row previously cited the nonexistent `verified_matching_bar_counts`) updates mint gate AND generation loop through the one shared predicate (F8 contract preserved). Bounded fix round item 3: the restriction is scoped to THIS function alone (via `_matched_bar_count_for_evidence()`) and no longer leaks into the sibling `example_match_counts()`, which reports the raw, unrestricted count as its own docstring promises. |
| Static check | `EXIT_EXPECTATION_UNREFERENCED`, severity **FAIL** | WARN | Convention: the two existing WARNs (`HANDLE_RELEASE_UNMATCHED`, non-optimizable `PARAM_UNREFERENCED`) mark degraded-but-honest states; FAIL marks unfulfillable declarations (optimizable `PARAM_UNREFERENCED`). Source never referencing `exit` condemns every `expected_exit` example to EXIT_UNOBSERVED forever — a silent never-verify outage, so FAIL. Shape: `\bexit\b` on the comment-free view, presence not dataflow, exactly `PARAM_UNREFERENCED`'s spirit. |
| `exit` as condition name | Refused at REGISTRATION, in `rtb.flow.validator.validate_strategy_design_for_registration()` (corrected, Judgment Day CRITICAL 2, bounded fix round: originally refused at the `models.py` shape layer, mirroring the `end` refusal there — but unlike `end`, this rule postdates already-registered designs, so refusing it at construction time re-fired on every read-back and could permanently brick a design that legitimately used `exit` as an ordinary key before this rule existed; moved to the admission-only registration boundary alongside B1/B3/B5, the identical R2-B class) | Refusing at the `models.py` shape layer; silent shadowing | A future design wanting an indicator literally named `exit` can no longer have one — remedy is renaming (e.g. `exit_score`); a design already stored before this rule existed still constructs and reads back unchanged. |

## Data Flow

    EA source ──emit "exit=0|1"──→ diagnostics._parse (reserved extraction)
        │                              │ exit_reported: bool|None
    staticcheck (EXIT_EXPECTATION_UNREFERENCED)   ↓
    models.AcceptanceExample.expected_exit ──→ _verdict_for_matches
        (requires conditions, same consistency validator)   │
        present+contradicts → REFUTED; all absent → EXIT_UNOBSERVED
        present+agrees on ≥1 → eligible VERIFIED → floor counts exit-bearing bars

## File Changes

| File | Action |
|---|---|
| `backend/src/rtb/flow/diagnostics.py` | Optional key tuple, `exit_reported` field, strict parse |
| `backend/src/rtb/flow/models.py` | `expected_exit`, consistency validator extension, `_RESERVED_EXIT_CONDITION_KEY` constant (shape layer's canonical copy of the literal) |
| `backend/src/rtb/flow/validator.py` | `_check_exit_condition_key_not_used_as_condition_name()`, registration-only (corrected, bounded fix round item 8: the `exit`-key refusal moved HERE from `models.py` — Judgment Day CRITICAL 2) |
| `backend/src/rtb/flow/semantics.py` | Verdict lattice, floor counting, per-example exit-evidence counts in `verify_semantic`/`freeze_and_mint` payloads |
| `backend/src/rtb/flow/traceability.py` | `_example_evidence()` dedicated `EXIT_UNOBSERVED` branch (bounded fix round, Judgment Day CRITICAL 1) |
| `backend/src/rtb/flow/staticcheck.py` | New code + check wiring |
| `openspec/specs/flow-kernel-trade-surface/spec.md` | Supersede exit-field half of the non-goal; retain SignalDecision half |
| `docs/NON-GOALS.md` | New entry: no fourth `SignalDecision` member; evidence `SignalDecision` (`diagnostics.py`, named by class, not line number); reversal condition: a design family needing per-direction-distinguishable exit claims (e.g. close-shorts-only on a hedging surface) that one boolean channel cannot express |

## Testing Strategy

Unchanged: all diagnostic-fixture parse tests; every pre-change design constructs via `model_validate_json`. Changed: `TestNoNewRefutedMonotonicity` reachability table; the spec-pinned "closing bar is a semantic non-event" scenario (narrowed). New: parser present/absent/malformed; validators; verdict lattice incl. absent-never-refutes/never-verifies; floor counting via shared predicate; static check fires/does-not-fire; regression — the measured D1 overstay episode plus an `expected_exit` example yields REFUTED.

Three sibling checks stay three questions: `TRADE_RESULT_UNCHECKED` (did the close CALL report?), `_check_continuous_exposure` (did exposure run away?), this change (did the exit fire when declared?). None subsumes another.

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary.

## Migration / Rollout

No DB migration; `design_json` is schema-carried. No `schema_version` gate (`max_continuous_exposure_bars` precedent). One-way door: `AcceptanceExample` is `extra="forbid"` and `design_json` write-once, so **rollback gate** = `SELECT COUNT(*) FROM strategy_designs WHERE design_json LIKE '%expected_exit%'`. Zero → full revert. Non-zero → field stays constructible forever (R2-B read-back safety); the only retreat is refuse-at-registration (legacy-`indicator` precedent), never field removal. Land code, run full suite against stored logs, only then register the first `expected_exit` design.

## Open Questions

None blocking.
