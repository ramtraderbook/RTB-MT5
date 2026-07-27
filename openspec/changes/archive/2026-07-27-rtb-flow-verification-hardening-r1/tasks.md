# Tasks: RTB-Flow verification-pipeline hardening (cross-agent round 1)

Branch: `fix/rtb-flow-verification-round1-consolidated`
Baseline before any change: **2998 passed, 7 deselected**.

Run the suite with:
`./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`

Every task states the observable behaviour that must change. Where a probe
already exists in the audit, the task carries it verbatim as the regression test
to add.

---

## Unit 1 — Static-check evasions (Group A)

### 1.1 — A1: new-bar gate must consume its result
- [x] Add shared helper `_call_is_in_statement_position(code_view, call_start) -> bool`
      in `staticcheck.py`, per `design.md` § A1's preceding-character table.
      Scan backward over whitespace from `call_start`; start-of-view counts as
      statement position.
- [x] Rewrite `_check_newbar_gate` to keep the presence rule AND add the
      consumption rule. A design with occurrences that are ALL in statement
      position fires `NEWBAR_GATE_MISSING` (FAIL) with a message naming the
      dead-call reason.
- [x] Test: `if(false) Context_IsNewBar(g_ctx);` fires `NEWBAR_GATE_MISSING`.
- [x] Test: the canonical `if(!Context_IsNewBar(g_ctx)) return;` still passes.
- [x] Test: `bool fresh = Context_IsNewBar(g_ctx);` passes (assignment consumes).
- [x] Test: `evaluate_on == tick` still short-circuits without evaluating either
      rule (documented non-goal, unchanged).

### 1.2 — A2: `COPYBUFFER_UNCHECKED` must not depend on line layout
- [x] Delete `_COPYBUFFER_STATEMENT_PATTERN`'s line anchoring; drive
      `_check_copybuffer` off `\bCopyBuffer\s*\(` plus the shared helper from 1.1.
- [x] Test each row of `design.md` § A2's table, both directions. The two
      newly-caught rows are `int z=0; CopyBuffer(...);` and
      `if(true) CopyBuffer(...);`.
- [x] Test: a call whose ARGUMENTS wrap across physical lines is still
      classified correctly (guards the G4.4 tolerance the rewrite supersedes).

### 1.3 — A3: order/deal history surface is uncovered
- [x] Add a new deny set `_HISTORY_BYPASS_NAMES` covering at minimum:
      `HistorySelect`, `HistorySelectByPosition`, `HistoryDealsTotal`,
      `HistoryOrdersTotal`, `HistoryDealGetTicket`, `HistoryDealGetInteger`,
      `HistoryDealGetDouble`, `HistoryDealGetString`, `HistoryOrderGetTicket`,
      `HistoryOrderGetInteger`, `HistoryOrderGetDouble`, `HistoryOrderGetString`,
      `OrderSelect`, `OrdersTotal`, `OrderGetTicket`, `OrderGetInteger`,
      `OrderGetDouble`, `OrderGetString`.
- [x] Fire under the existing `POSITION_BYPASS` code (same contract: "own
      position/order state has exactly one definition"), FAIL severity, with a
      message distinguishing the history surface from the position surface.
- [x] Wire the bare variant into `_check_define_alias` exactly as the position
      arm already is, so `#define H HistorySelect` cannot alias past it.
- [x] Test: `HistorySelect(0, TimeCurrent()); HistoryDealGetDouble(0, DEAL_PROFIT);`
      fires. Test: `OrderSelect(0);` fires. Test: the `#define` alias fires.
- [x] Confirm the audited kernel does not itself use any of these names
      (`backend/mql5/kernel/*.mqh`) — it does not today; the check must not
      start contradicting the kernel it is written to protect.

### 1.4 — A4: folder capabilities escape the file-IO deny pattern
- [x] Extend the blocked-capability file-IO coverage to `FolderCreate`,
      `FolderDelete`, `FolderClean`. Prefer a second explicit pattern over
      widening `\bFile\w*\(`, so the label in the finding stays accurate.
- [x] Add the bare variant to `_BLOCKED_CAPABILITY_BARE_PATTERNS` for the alias
      arm, matching how the other blocked capabilities are wired.
- [x] Test: `FolderCreate("x");` fires `BLOCKED_CAPABILITY`. Test: `FileOpen`
      still fires (no regression).
- [x] Note in the code comment: `CopyFile`/`MoveFileEx` are Win32, reachable
      only via `#import`, which `_IMPORT_DIRECTIVE_PATTERN` already bans. Do not
      add them to an MQL5 deny list where they do not belong.

### 1.5 — A5: reserved inputs are validated by name only, never by type
- [x] Add a reserved-input TYPE table to `staticcheck.py`
      (`InpMagicNumber: long`, `InpMaxPositions: int`, `InpRiskPerTrade: double`,
      `InpFixedLot: double`, `InpDiagnosticMode: bool`) sourced from the kernel's
      own `Context_Init` signature.
- [x] In `_check_input_contract`, when a reserved input IS present, verify its
      declared MQL5 type against that table; mismatch fires
      `INPUT_TYPE_MISMATCH` (FAIL) at the declaration's line.
- [x] Test: `input string InpMagicNumber = "1";` fires `INPUT_TYPE_MISMATCH`.
- [x] Test: `good.mq5` unchanged still passes (its reserved inputs are correct).

### 1.6 — A6: a `#define` with no replacement escapes both define patterns
- [x] Make `_DEFINE_DIRECTIVE_PATTERN` (or an added companion) recognise
      `#define NAME` with no replacement token.
- [x] Emit `MACRO_UNSAFE_REPLACEMENT` (FAIL) — an empty replacement is not a
      "safe constant", and admitting it silently is the coverage hole.
- [x] Test: `#define BARE` fires. Test: `#define OK 14` still passes.

---

## Unit 2 — Verdict honesty (Group B)

### 2.1 — B1 + B2: scale-proportional condition tolerance
- [x] `semantics.py`: replace `_CONDITION_RELATIVE_TOLERANCE = 0.005` with
      `0.001`; keep `_CONDITION_ABSOLUTE_TOLERANCE = 1e-6` and
      `_CONDITION_MAXIMUM_TOLERANCE = 1.0` (now documented as the large-magnitude
      backstop, not the explicit-branch ceiling); add
      `_CONDITION_MAX_RELATIVE_TOLERANCE = 0.02`.
- [x] Rewrite `_condition_matches()` per `design.md` § B1+B2's formula. The
      explicit branch clamps to `explicit_ceiling(expected)`, NOT to the flat
      constant.
- [x] `models.py`: replace the flat `_MAX_CONDITION_TOLERANCE` check with a
      scale-aware validator that computes the per-key ceiling from
      `conditions[key]`. It must run as a `model_validator(mode="after")`, since
      it needs BOTH fields; the existing key-subset rule already guarantees every
      tolerance key is a conditions key.
- [x] Rewrite the module-level comment blocks in BOTH files. They currently
      assert the old guarantee ("clamping can only ever make matching stricter",
      "tighter OR looser") in several places. Leaving stale prose that contradicts
      the new model is exactly the drift these comments exist to prevent.
- [x] Test: `conditions={"close": 1.085}, condition_tolerances={"close": 1.0}`
      is REJECTED at construction.
- [x] Test: `condition_tolerances={"close": 0.02}` is accepted (under the
      0.0217 ceiling) and `0.03` is rejected.
- [x] Test: `_condition_matches(1.090, 1.085)` is now False by default (was True).
- [x] Test: `_condition_matches(2.05, 1.085, explicit_tolerance=1.0)` is False —
      the pure function clamps independently of the shape gate.
- [x] Test: RSI-scale behaviour preserved — `conditions={"rsi": 27.0}` with an
      explicit `0.5` accepted and matching `27.4`.
- [x] Test: the two modules' constant values are numerically identical (drift
      guard, mirroring the existing `end`-sentinel drift test).
- [x] Update `design-slice3.md` § "Condition-matching tolerance": the clause
      "it may never LOOSEN it beyond what the default would have granted for the
      same reading" is AMENDED to the proportional-ceiling rule. Amend, do not
      delete — leave the superseded wording visible with a pointer to this
      change, per the ledger convention used by earlier rounds.

### 2.2 — B3: `fixed_cash_risk` must declare a risk envelope
- [x] `validator.py` `_check_contradiction`: `mode == fixed_cash_risk` with both
      `min_lot is None` and `max_lot is None` raises `ContradictionError` naming
      the unverifiability reason.
- [x] Test: such a design is rejected; declaring either bound alone is accepted.
- [x] KEEP `_risk_semantic_verdict()`'s `NOT_CHECKED` branch (pure function over
      any design — see `design.md` § B3) and add a test that pins it, so a later
      round does not delete it as dead code.
- [x] Sweep existing fixtures/tests for `fixed_cash_risk` designs with no bounds
      and add bounds; several will need updating.

### 2.3 — B4: `conditions` accepts bool
- [x] `models.py`: add a `mode="before"` field validator on `conditions` that
      rejects `bool` values, mirroring `_condition_tolerances_values_not_bool`
      exactly.
- [x] Test: `conditions={"rsi": True}` is rejected (today it coerces to `1.0`).

### 2.4 — B5: mutually contradictory expectations
- [x] `models.py` `_check_structured_consistency`: reject
      `expected_long_signal is True and expected_short_signal is True`, and the
      both-`False` case, with a message explaining the example can never be
      satisfied.
- [x] Test both rejected shapes; test that `True`/`False` and single-sided
      expectations still validate.

---

## Unit 3 — Parser and artifact integrity (Groups C, D)

### 3.1 — C1: `_parse_finite_float` accepts coercions the integer path refuses
- [x] `diagnostics.py`: add an ASCII-decimal float shape pattern (sign, digits,
      optional fraction, optional ASCII exponent) and `fullmatch` `raw` against
      it BEFORE calling `float()`. Keep the existing `math.isfinite` post-check.
- [x] Test: `1_0`, `١٢`, `" 1.0 "` are all rejected for `lot` AND for a
      `conditions` key. Test: `1.0`, `-0.5`, `1e-3`, `0` still parse.
- [x] Update the module docstring's "Reserved-key range validation" section: the
      plain-ASCII discipline now covers both the integer and the float paths.

### 3.2 — D1: `_hash_ex5` never validates what it actually read
- [x] After the read loop, raise `ValueError` when `total_read == 0`, and when
      `total_read != size` (the file changed under the hash). The existing
      `size == 0` check runs against `stat()`, not against the bytes hashed.
- [x] Test: a file truncated to zero between stat and read raises rather than
      returning the empty-input digest. Simulate by monkeypatching `Path.open`
      or by injecting a handle whose `read` returns `b""` immediately.

### 3.3 — D2: only the leaf is checked for symlinks
- [x] Add a shared `_assert_no_symlink_ancestor(path, *, base)` helper in
      `verification.py` (or reuse `authoring.py`'s `_check_no_symlink_ancestor`
      if its shape fits — prefer reuse over a second implementation) and call it
      at each of the existing leaf `is_symlink()` sites for `mq5_path` and
      `ex5_path`, walking from `base` down to the leaf's parent.
- [x] Test: a symlinked intermediate directory is refused.
- [x] Skip-guard the test on platforms/permissions where symlink creation is not
      available (Windows without developer mode), mirroring how the existing
      symlink tests handle it.

### 3.4 — D3: `write_traceability` translates line endings
- [x] Write with explicit `newline="\n"` (via `open(..., newline="")` +
      `write`, matching `rtb/tracking/logger.py:74-80`'s established convention)
      so the bytes are identical across platforms.
- [x] Test: the written bytes contain no `\r`.
- [x] Correct the docstring's determinism claim to state it plainly.

---

## Unit 4 — Regression harness

### 4.1 — Evasion probe suite
- [x] Add `backend/tests/test_flow_staticcheck_evasion.py` holding EVERY probe
      from the audit as a named test, including the ones that already pass, so
      the file is a standing evasion corpus rather than a one-round artifact.
- [x] Include the refuted probes too, asserting their CURRENT correct behaviour
      (e.g. `PositionSelect("GBPUSD")` fires; the `#define P FastPeriod` alias
      does NOT false-positive). That pins the refutations so a later round does
      not "fix" a non-defect.

---

## Definition of green

- [x] Full suite green, no test deleted to achieve it. Report the new count
      against the 2998 baseline and account for the delta.
- [x] `ruff` clean.
- [x] Every probe in `test_flow_staticcheck_evasion.py` behaves as documented.
- [ ] Judgment Day + 4R over the resulting diff reports no fix-caused defect.

## Contract amendment note

This change AMENDS `design-slice3.md`'s condition-tolerance clause (task 2.1).
That is a deliberate contract change, not an implementation detail: the previous
wording promised a guarantee ("explicit may never loosen") that the previous
implementation did not deliver and that the new proportional model deliberately
does not adopt either. Record it as an amendment with the rationale, so the next
audit round compares against the intended contract rather than the old prose.

---

# Round 2 — closing the defects round 1's own fixes caused

Six independent reviewers (2 blind Judgment Day judges + the 4R lens set) swept
the round-1 fix delta; 13 of the findings were fix-caused. Full spec:
`design-round2.md`. Baseline before round 2: **3060 passed, 7 deselected**.

## R2-A (CRITICAL) — statement-level `_call_is_in_statement_position`

- [x] Rewrite `_call_is_in_statement_position` (`staticcheck.py`) as
      statement-level analysis, built on the existing
      `_telemetry_forgery_statement_spans` primitive (`_statement_span_start`,
      `_strip_trailing_noise`, `_find_matching_open_paren`,
      `_is_operand_boundary`) -- design-round2.md § R2-A.
- [x] Direct unit tests for every classification branch
      (`TestCallIsInStatementPositionDirectUnitTests`, `test_flow_staticcheck.py`).
- [x] Every round2 evasion/false-positive/preserved shape added to the
      standing corpus (`test_flow_staticcheck_evasion.py`): case-label,
      switch/default-label, negated constant-false guard, comma operator
      (both directions), cast false-positive, `return`-in-function
      false-positive, plus the preserved shapes.

## R2-B (CRITICAL) — split structural vs admission policy

- [x] `validator.py`: `validate_strategy_design()` stays structural.
      New `validate_strategy_design_for_registration()` calls it, then
      applies B1 (`_check_condition_tolerance_ceiling`), B3
      (`_check_risk_envelope_declared`), B5
      (`_check_structured_expectation_contradiction`).
- [x] `models.py`: removed the B1 `model_validator` and its now-dead
      constants, and B5's two blocks from `_check_structured_consistency`.
      B4 (bool-in-`conditions`) DELIBERATELY KEPT in `models.py` -- see
      `_conditions_values_not_bool`'s docstring and the apply report for why
      moving it would silently disable it rather than merely relocate it.
- [x] `authoring.register_strategy_design()` now calls
      `validate_strategy_design_for_registration`; `minting.py`'s defensive
      call stays on the structural `validate_strategy_design`.
- [x] New `AcceptanceExamplePolicyError` (`errors.py`) for the two moved
      admission rules.
- [x] Tests: moved B1/B5 REJECTION tests to `test_flow_validator.py`;
      `test_flow_models.py` now PINS that construction alone accepts both
      grandfathered shapes; `test_flow_validator.py` also proves the
      STRUCTURAL function alone does not reject either shape (the
      read-back-bricking regression test).
- [x] Grandfathered round-trip proof (`TestGrandfatheredDesignsSurviveReadBack`,
      `test_flow_models.py`): `condition_tolerances={"close": 0.5}` against
      `conditions={"close": 1.085}`, and
      `expected_long_signal=False, expected_short_signal=False`, both
      round-trip through `StrategyDesign.model_validate_json` cleanly.
- [x] `design.md` amended: "Where it is enforced" + "Migration impact"
      (REPLACED, per design-round2.md's own instruction -- it was wrong,
      not incomplete) sections corrected for the new enforcement location.

## R2-C (WARNING) — near-zero fallback ceiling

- [x] `semantics.py`/`validator.py`: `_explicit_condition_tolerance_ceiling()`
      (mirrored in both modules) applies `_ZERO_SCALE_CEILING` (0.1) below
      `_ZERO_SCALE_THRESHOLD` (1e-3), instead of collapsing to the 1e-6 floor.
- [x] Tests: `TestConditionMatchesNearZeroFallbackCeiling`
      (`test_flow_semantics.py`) -- reproduced MACD-zero vector, FX-scale
      non-regression, fallback-ceiling-itself-is-a-hard-cutoff boundary.
- [x] Drift-guard test extended to also compare
      `_ZERO_SCALE_THRESHOLD`/`_ZERO_SCALE_CEILING` between `validator.py`
      and `semantics.py`.

## R2-D (WARNING) — junction detection + exists()-before-islink() ordering

- [x] `workspace_paths._is_symlink_or_junction()` (new shared helper,
      `os.path.isjunction` + `os.path.islink`), used by
      `reject_symlinked_design_root`, `authoring._check_no_symlink_ancestor`
      (both the write-base check and the ancestor loop), `authoring`'s leaf
      check, and all seven `verification.py` leaf checks.
- [x] `_check_no_symlink_ancestor`'s ancestor loop no longer gates the link
      test on `current.exists()` (which follows the link and hides a
      dangling one) -- the link test runs unconditionally, first.
- [x] Tests: `test_dangling_ancestor_symlink_raises_before_any_write` and
      `test_junction_ancestor_raises_before_any_write`
      (`test_flow_authoring.py`) -- NOT skipped on Windows; both PASS
      (not skipped) on this machine, proving real coverage.

## R2-E (WARNING) — `_check_risk_sizing`'s own lot tolerance

- [x] `semantics.py`: new `_LOT_RELATIVE_TOLERANCE = 0.005` (the pre-round-1
      default), passed explicitly via `_condition_matches(...,
      relative_tolerance=_LOT_RELATIVE_TOLERANCE)` from `_check_risk_sizing`.
      `_condition_matches()` gained the `relative_tolerance` parameter.
- [x] Boundary tests pinning the restored window
      (`TestRiskSizingStructuralCheck`, `test_flow_semantics.py`).

## R2-F — prose/test corrections

- [x] Item 1 (drift-guard comment): moot after R2-B relocated the
      constants entirely out of `models.py`; the drift-guard test itself
      now compares `validator.py` against `semantics.py` (not `models.py`).
- [x] Item 2: `test_flow_semantics.py`'s stale present-tense "0.5% default"
      wording corrected to 0.1%.
- [x] Item 3: `test_explicit_condition_tolerance_overrides_the_default_to_
      require_tighter_precision` rewritten with a discriminating vector
      (0.05 gap) and both directions asserted (tightened -> NOT_OBSERVED,
      default-only -> VERIFIED).
- [x] Item 4: `design-slice3.md`'s amendment block extended (ledger
      convention, round-2 addendum) to correct all four stale passages
      plus the R2-B/R2-C follow-on corrections; the separate, older "1%"
      Open Questions bullet also corrected.

## R2-G (SUGGESTION) — residual completeness

- [x] `HistoryDealSelect`/`HistoryOrderSelect` added to the A3 deny set
      (`_HISTORY_BYPASS_NAMES`) + evasion-corpus test.
- [x] `design.md` § A1 "Residual" extended to name the two shapes
      R2-A's statement-level analysis still cannot see (a consuming call
      inside provably-dead code; a consumed-but-unread assignment).
- [x] `design.md`:176's method-name reference corrected as part of the
      R2-B "Where it is enforced" amendment (the function also moved
      modules, so a bare rename would have been incomplete).

## Definition of green (round 2)

- [x] Full suite green: 3105 passed, 7 deselected (baseline 3060; +45,
      fully accounted for by new tests added -- none removed or weakened).
- [x] `ruff` clean on every file this round touched (one pre-existing,
      untouched, unrelated file -- `backend/tests/_audit_attack_
      fingerprint.py` -- has pre-existing lint debt out of this round's
      scope).
- [ ] Judgment Day + 4R over the round-2 diff reports no fix-caused defect
      (next round, if any).
