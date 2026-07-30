# Tasks: orchestrator-walkforward-preflight

## 1. The preflight

- [x] 1.1 Add `_WALK_FORWARD_TRAVERSING_ENTRY_STATES` to
  `backend/src/rtb/orchestrator/driver.py` — the entry states that still
  have to traverse `OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED`.
  Deliberately EXCLUDES `WALK_FORWARD_PASSED` (which
  `_SENSITIVITY_TRAVERSING_ENTRY_STATES` does contain), because a
  candidate resuming there will never build folds again.
- [x] 1.2 Add the `walk_forward` section to
  `verify_robustness_config_usable()`, calling `generate_fold_windows()`
  itself with the step's own arguments. Placed FIRST and outside the
  params-dependent block: it needs no effective params, no optimization
  result, and no candidate-specific reasoning.
- [x] 1.3 Import `FoldWindowError`; resolve the campaign via
  `CampaignRepository.get_by_row_id(candidate.campaign_id)` so no call
  site's signature changes and both callers inherit the check.
- [x] 1.4 Refusal message states WHY the timing matters: fold geometry is
  knowable now, and left unchecked it fails after the campaign's one
  write-once out-of-sample look is spent, past which nothing recovers
  but a new campaign.

## 2. Documentation that was overstating coverage

- [x] 2.1 `verify_robustness_config_usable()`'s docstring said "one of
  the two parameter grids". Widened, and the `walk_forward` section's
  asymmetry (no candidate input, therefore no residual) stated.
- [x] 2.2 `UnusableRobustnessConfigError`'s docstring scoped its
  campaign-wide-vs-candidate-specific residual to the two GRID checks
  and recorded that the new section carries none.
- [x] 2.3 `__main__._verify_robustness_config()`'s docstring named only
  the two grid sections.

## 3. Tests

- [x] 3.1 The wedge: an ordinary campaign (90 in-sample days) plus the
  SHIPPED DEFAULT `WalkForwardConfig` is refused before any dispatch,
  with no `campaign_robustness_configs` row pinned and the candidate's
  state unchanged.
- [x] 3.2 The discrimination half: the same campaign and candidate with a
  BUILDABLE `walk_forward` config is NOT refused. Without this, a guard
  that refused everything would pass 3.1 while being an outage.
- [x] 3.3 The over-strictness half: a candidate at `WALK_FORWARD_PASSED`
  is NOT refused even by a config proven unbuildable for its campaign.
- [x] 3.4 Repair the three fixtures that depended on the check's absence,
  WITHOUT weakening it — see proposal. `WalkForwardConfig` caps
  `n_folds` at a minimum of 2, so an in-sample range below
  `2 * min_fold_days` is unbuildable under every config; those campaigns
  could never have completed.
- [x] 3.5 Pin item R1 and item P3 directly against
  `_in_sample_upper_bound()` as unit assertions, so moving the
  driver-level tests to the new refusal does not silently stop testing
  what they were written for.
- [x] 3.6 Full suite + `ruff check .`.

## 4. Judgment Day corrections (applied)

Round 1: no CRITICAL, no BLOCKER from either judge; five SUGGESTIONs.

- [x] 4.1 `UnusableRobustnessConfigError`'s OPENING sentence still said
  "one of the two parameter-grid sections" — stale once a third,
  non-grid raiser existed. Only a later paragraph had been corrected.
- [x] 4.2 `verify_robustness_config_usable()`'s "each section is checked
  only if..." sentence named two entry-state sets, omitting the new one.
- [x] 4.3 The refusal message blamed the config unconditionally and said
  the drive is refused "before this config is bound" — wrong when the
  CAMPAIGN's dates are the fault, and counterfactual on a resume drive
  where the config is already pinned. Made conditional.
- [x] 4.4 Two test names still read `..._raises_input_binding_error`
  while their bodies asserted `UnusableRobustnessConfigError`.

Round 2: **both judges independently confirmed an off-by-one in 4.3's
own fix** — the only new logic in that round's delta.

- [x] 4.5 The discriminator was `in_sample_days <= 0`. A 1-day in-sample
  range is not "non-positive" yet is unbuildable under EVERY legal
  config (`n_folds >= 2`, `min_fold_days >= 1`, so `1 // 2 == 0`), so a
  legitimate, persistable campaign shape was told to go edit a config
  that could never help — reintroducing, at one value, the exact
  misattribution 4.3 existed to remove. Replaced the arithmetic
  threshold with a PROBE: `_fold_refusal_remedy()` asks
  `generate_fold_windows()` itself whether `_LOOSEST_FOLD_CONFIG`
  (`n_folds=2, min_fold_days=1`, the most permissive geometry the config
  class can even be constructed with) could serve this campaign. A
  boundary that has to be re-derived by hand is a boundary that will be
  re-derived wrong; asking the function cannot drift from it.
- [x] 4.6 The `parse_utc_date` re-derivation sat INSIDE the `except`
  block, where it could itself raise `FoldWindowError` uncaught and
  replace a typed refusal with a raw traceback. Moved into the `try`,
  with `None` meaning "the campaign's dates could not be read" — which
  is itself an attribution. `_fold_refusal_remedy()` never raises.
- [x] 4.7 "only the first two are always fixable by editing `--config`"
  overclaimed: a candidate with no numeric effective parameter can never
  build an optimization grid either. Restated as a difference of degree,
  naming what is actually specific to `walk_forward` — the blocking
  input is the CAMPAIGN's, not the candidate's.
- [x] 4.8 Test the 1-day boundary explicitly, asserting the message does
  NOT offer the config remedy there. The round-1 test covered only 0 and
  90 days, which is precisely why the defect survived it.

Deferred by both judges as defensible: a library caller passing a
`candidate`/`campaign` pair from different campaigns would preflight
against one and pin against the other. Classified `pre-existing` — the
shipped launcher resolves the campaign FROM the candidate, so only a
caller bypassing it can construct the mismatch.

## 5. Follow-up (NOT this change)

- [ ] 5.1 **Preflight campaign STATE in the launcher.** Nothing refuses a
  drive against a non-`ACTIVE` campaign at invocation time:
  `_resolve_campaign()` reads the row including `state` and never checks
  it, and `rtb/orchestrator/**` never references `CampaignState` at all.
  A drive against an already-`CAMPAIGN_REJECTED` campaign burns the full
  optimization grid (up to `OptimizationConfig.max_grid_points`, i.e.
  potentially hours of real MT5 time), durably pins
  `campaign_robustness_configs`, and only then raises
  `CampaignClosedError` from inside the gate — contradicting this
  module's own stated ordering principle. Note the boundary: the
  DRIVER-side late detection is deliberate and pinned by
  `test_orchestrator_driver.py::test_stale_campaign_snapshot_does_not_
  mask_rejection_before_optimized_step` (an out-of-band MID-pipeline
  closure genuinely cannot be pre-checked). The gap is the
  LAUNCHER-side preflight for a campaign already closed at invocation.
