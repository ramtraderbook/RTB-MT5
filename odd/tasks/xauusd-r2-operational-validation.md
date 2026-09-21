# XAUUSD H1 R2 Operational Validation

## Objective

Implement the smallest reusable native support required for a fixed-parameter strategy, then execute exactly one fresh unattended XAUUSD H1 campaign through the supported funnel and expose its truthful terminal evidence in the isolated read-only results viewer.

## Problem and rationale

The requested strategy fixes its six-prior-close stop and 3R target and forbids invented optimization dimensions. The current canonical funnel rejects an empty optimization axis set, even though later revalidation already accepts a frozen shortlist of width one or two. The user authorized general fixed-plan support: one real Model1 point, a one-member shortlist, at most one Model4 revalidation, with every existing economic, robustness, fidelity, and OOS gate unchanged.

## Scope

- Add reusable fixed-plan funnel support without XAUUSD-specific production exceptions.
- Add deterministic strategy tests before any campaign runtime.
- Measure and freeze the actual broker symbol, professional profile, data coverage, windows, costs, sizing, and bounded dispatch budget.
- Create and drive one isolated unattended XAUUSD H1 campaign only.
- Expose the completed/terminal evidence through the supported isolated read-only viewer.
- Save one consolidated Engram report and return its ID and viewer URL.

## Constraints

- No other symbol, replacement campaign, full-history run, real-account trading, commit, or push.
- Preserve unrelated working-tree changes, historical databases, canonical services, and foreign processes.
- Canonical `funnel-v1`; Model1 exploration/robustness; at most one Model4 revalidation for the fixed plan; at most one final Model4 OOS.
- No fabricated axis, duplicate candidate, weakened threshold, gate bypass, or unexecuted PASS.
- Final OOS is never used for implementation debugging or selection.
- No executable-code edits after campaign execution begins.
- Technical defects preserve evidence and stop affected work safely.

## TDD and checks

- Mode: strict RED → GREEN → REFACTOR, established by repository/project convention for implementation work.
- Runner: `./.venv/Scripts/python.exe -m pytest -q <focused tests>`; final applicable backend/frontend gates are recorded below.
- RDD: disabled for this clone/session; ordinary delegated verification applies.

## Tasks

- [x] **T1 — Support a fixed native selection plan.** Added a general zero-axis/fixed-plan representation that produces exactly one measured Model1 point and one frozen shortlist member while preserving `funnel-v1` fidelity, promotion integrity, calibration, and every economic gate. Strict TDD and independent verification passed.
- [x] **T2 — Author and verify exact R2 strategy semantics.** Deterministic semantics and native authoring checks completed. The k16 workspace compiled and passed static checks; smoke passed with one trade and semantic verification was VERIFIED over 11,802 records with zero structural violations. No OOS data was used.
- [x] **T3 — Freeze admissible XAUUSD evidence and campaign inputs.** The captured XAUUSD/Darwinex-Demo professional profile, exact symbol specification, costs, real-tick coverage, 2023-01-01..2025-01-01 development window, and 2025-01-01..2025-04-01 pilot OOS were frozen. The later holdout beginning 2025-04-01 remains untouched.
- [x] **T4 — Execute one owned unattended campaign.** Safely terminal single-campaign attempt: the immutable `max_generations` limit rejected freeze/mint after the required audited kernel bump. No candidate was minted and no campaign drive began; no automatic replacement was created.
- [x] **T5 — Verify evidence and serve results read-only.** The supported GET-only isolated viewer is live at `http://127.0.0.1:54449/` for source `xauusd-r2-pilot-20260916`, using only the isolated `pilot.db` and reports root; source, campaign, and root GET checks passed.
- [x] **T6 — Consolidate delivery evidence.** The final handoff and independent non-live gate evidence (`43-final-non-live-verification.json`) are recorded; the final consolidated report is Engram observation #8431.
- [x] **T7 — Re-establish the exact current candidate.** Engram #8431, #8433, and #8436 were verified against current source and retained evidence. Successor readiness is byte-bound in `backend/var/pilots/20260916-xauusd-h1-daily-r2-002/evidence/00-successor-readiness.json`; stale kernel-1.5/1.6 evidence is historical only.
- [x] **T8 — Prove lifecycle compatibility and accounting before runtime.** The disposable production-path integration test now proves the supported registration → verification → mint → readiness path with `max_generations=2`, `max_candidates=1`, native `funnel-v1`, and an empty fixed-plan axis set: one authoritative generation is consumed, one GENERATED candidate is minted, one generation remains, and no tester/OOS/job side effect occurs.
- [x] **T9 — Close the actual-fill evidence gap.** Audited kernel 1.8.0 and the separate development-only native probe prove request/deal/owned-position correlation, preserved SL, tick-rounded actual-fill 3R, no redundant modification when already correct, checked readback, and fail-closed recovery. Final PASS evidence is SHA-256 `478a59de0d1fc15354d8e39274666d0f52aa3b006bf9737a81ee291b4e5e0311`.
- [x] **T10 — Run final readiness regressions.** Independent scoped verification passed: backend 1,424 passed / 3 deselected / 0 failed / 0 skipped; frontend 13 passed; Ruff PASS; scoped diff-check PASS. The read-only viewer now distinguishes preparation failure, pipeline technical failure, insufficient evidence, economic rejection, approval, and not-executed later stages.
- [x] **T11 — Execute one conditional successor campaign.** Created and drove exactly one isolated XAUUSD successor with one design, one candidate, and one drive admission. The driver stopped `INCONCLUSIVE` at the immutable walk-forward evidence floor: fold 1 produced 6 trades where at least 10 are required. The candidate remains `OPTIMIZED`; no Model4 revalidation, OOS, or Monte Carlo dispatched. This is insufficient evidence, not an economic rejection or software/infrastructure failure; the predecessor remains unchanged.
- [x] **T12 — Serve and consolidate successor evidence.** The supported read-only successor viewer remains at `http://127.0.0.1:62124/` alongside the predecessor viewer at `http://127.0.0.1:54449/`. The final independent verification and consolidated handoff are recorded as successor evidence 22 and 23, including exact authoring/pipeline counts, inventories, and remaining owned resources; `engram_observation_id` is deliberately `null` for the parent to fill after save.

## Acceptance criteria

- Fixed-plan support is general, tested, and does not weaken or mislabel any native gate.
- Strategy implementation exactly matches the authorized contract and deterministic tests pass before runtime.
- Exactly one XAUUSD H1 campaign is created; no other symbol is executed.
- Every executed stage and model is evidenced; every unexecuted stage remains explicitly unexecuted.
- OOS consumption and any untouched later holdout are recorded truthfully.
- Viewer is read-only, uses non-canonical owned resources, and displays the actual terminal result distinctly from technical failure or insufficient evidence.
- No commit or push occurs.

## Progress and verification evidence

- Exploration verified the blocker in `backend/src/rtb/optimization/config.py` (`axes` non-empty) and the closed two-slot capacity in `backend/src/rtb/fidelity.py`.
- User explicitly authorized reusable fixed-plan support with a one-member shortlist and at most one Model4 revalidation while retaining all gates.
- T1 RED: four focused tests failed because empty axes and empty normalization bounds were refused.
- T1 GREEN: fixed plans now emit one unchanged base-parameter point and one integrity-bound shortlist member; known search breadth is one per pass while unknown/unreached optimization remains null.
- T1 verification: delegated writer observed 310 focused tests passing; independent verifier repeated 310 passing and ruff clean; parent spot-check repeated the full authorized ruff command successfully.
- T2 deterministic source/reference candidate was added with 679 related tests passing, but independent verification rejected it: the current kernel cannot guarantee TP from the actual market fill, the test oracle disagreed with source normalization/reason semantics, one history exit lacked diagnostic telemetry, and the candidate was not passed through the real static checker.
- Exact fill-relative TP required an explicit product decision. The operator corrected the accidental decline and authorized general audited one-time post-fill bracket finalization for Strategy Tester implementation/tests only.
- Authorized failure contract: preserve the original SL and pre-order safe sizing; open with initial protection; confirm actual fill; normalize and record one TP adjustment to exact 3R; then freeze SL/TP. Confirmation or adjustment failure blocks new entries and attempts verified close of that owned position only. Unconfirmed closure is escalated and never reported as closed/correct.
- Required correction tests include slippage, partial fills, modification/close errors, duplicate-operation prevention, oracle/source agreement, explicit diagnostics, and candidate-specific static checking.
- Kernel v1.5.0 post-fill support now uses request-bound deal/price/volume evidence, resolves `DEAL_POSITION_ID` to an owned open position, modifies TP once, preserves SL, blocks on unsafe outcomes, and verifies exact-ticket closure before reporting recovery. Parenthesized aliases and forwarding helpers are refused.
- The corrected R2 source uses raw next-tick ask for pre-order sizing, previous completed broker D1 pivots, strict Close>R2, shifts 2..7 closes, direct consumed bracket outcome, and explicit failure telemetry. Deterministic source/oracle verification passed 751 tests plus ruff independently; parent ruff spot-check passed.
- T2 terminal resolution: the fresh k16 workspace completed MetaEditor compile, native static checks, smoke, and semantic verification without OOS exposure.
- T3 found that `SensitivityConfig.perturbations` is mandatory. The operator corrected the restriction and authorized only diagnostic Model1 neighbors: lookback 5/7 with TP=3R and TP 2.5R/3.5R with lookback=6, one dimension at a time. Baseline remains immutable at 6 and 3R; neighbors cannot select, promote, reach Model4/OOS, or justify post-result tuning. Native sensitivity thresholds remain unchanged.
- Runtime concluded safely at the immutable generation limit before candidate mint or campaign dispatch; no further stage compatibility decision was needed or inferred.
- No demo/real trading, other symbol, wider history, extra campaign, or additional OOS is authorized.
- Existing unrelated modified/untracked files are present and must remain untouched except for already-untracked viewer files that T5 may execute but not overwrite without a scoped implementation need.
- Final terminal database read: exactly one campaign row in `CAMPAIGN_REJECTED`; two DRAFTED design rows; zero candidates, backtests, OOS results, approved packages, and operator jobs; `PRAGMA integrity_check` returned `ok`; schema version 69.
- Actual authoring Model1 tester dispatches: 7 (four smoke HTML reports and three diagnostic HTML reports). Candidate-pipeline Model1, Model4 revalidation, Model4 OOS, and Monte Carlo dispatches: 0. The pilot OOS window and later holdout were not consumed.
- Final k16 outcome: compile PASS, static PASS, smoke PASS with one trade, semantic VERIFIED over 11,802 records with zero structural violations; `bracket-finalized` and `position-exists` were NOT_OBSERVED with 0 matches, and `no-signal` was VERIFIED with 11,297 matches. Freeze/mint failed with `CampaignLimitExceededError` at immutable `max_generations`.
- Independent final non-live gate evidence: `backend/var/pilots/20260916-xauusd-h1-daily-r2-001/evidence/43-final-non-live-verification.json` records the combined 18-module non-live pytest scope (845 passed, 3 deselected, 0 skipped, 0 failed, one `StarletteDeprecationWarning`, 160.98s), Ruff PASS for all requested changed Python paths, and scoped `git diff --check` PASS for the enumerated tracked Python and two kernel paths. It makes no full-global-suite claim and no claim about unrelated or untracked artifacts.
- Evidence sequence gap: files 23 and 24 were never executed because the after-default-fix continuation stopped at evidence 22's failed smoke before semantic verification or freeze/mint. Later attempts use new append-only sequence numbers; this is preserved stop evidence, not missing executed stages.

## Successor authorization

The operator has now authorized exactly one fresh successor campaign, conditional on closing T7–T10 first. The rejected predecessor remains immutable and must not be reset, amended, erased, or reinterpreted. A two-generation ceiling is authorized only for the verified lifecycle—not for strategy search or another repair cycle.

## Successor readiness closure

- Successor identity: `20260916-xauusd-h1-daily-r2-002` for campaign, design, and candidate.
- Current audited kernel: 1.8.0; exact config, fixture, kernel, live-probe, and lifecycle-test hashes are frozen in evidence `00-successor-readiness.json`.
- Authorized runtime ceilings: two design generations as contingency, one candidate, one optimization pass, one Model4 revalidation maximum for the singleton shortlist, and one final Model4 OOS maximum.
- No successor database, campaign, generation workspace, report tree, active binding, or runtime process existed at readiness closure.

## Next step

No retry or repair is authorized. New work requires explicit user instruction and must not reuse pilot OOS as debugging data.