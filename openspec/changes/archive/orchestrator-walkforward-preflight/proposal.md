# Proposal: Preflight Fold Geometry Before the Campaign Config Is Pinned

## Intent

`verify_robustness_config_usable()` exists to refuse a drive whose
config provably cannot work, BEFORE that config is pinned to the
campaign write-once. It preflights two sections: `optimization` and
`sensitivity`. It never preflights `walk_forward`.

That omission is not symmetric with the two it does check. Fold geometry
is `generate_fold_windows(campaign.train_start_utc,
campaign.oos_start_utc, configs.walk_forward)` — a pure function of the
campaign's own immutable dates and the config, with **no
candidate-specific input at all**. It was always knowable before the
pin. It was simply never added.

## Why this is worse than the two wedges already guarded

`FoldWindowError` is in `NONRETRYABLE_INCONCLUSIVE`, so an unbuildable
geometry is deterministic — every re-drive returns the identical
INCONCLUSIVE. And it surfaces one edge LATER than either grid error, at
`OUT_OF_SAMPLE_PASSED`, which is **after** the campaign's single
write-once out-of-sample look has been spent and `oos_results` has
locked the campaign.

At that point the campaign is dead in every direction:

- the wedged candidate can never advance (`FoldWindowError`, forever),
- no replacement candidate can be created (`CampaignClosedError` — OOS
  is locked),
- the pinned config can never be amended
  (`RobustnessConfigMismatchError`), and the launcher refuses earlier
  still.

Only a brand-new campaign recovers. The two grid wedges are caught
before the OOS look, so abandoning the candidate still leaves a usable
campaign; this one does not.

This is the failure class `campaign-robustness-config-preflight` and
`docs/NON-GOALS.md` §6 exist to prevent. It is **not** the residual §6
discloses — that one is the candidate-specific int/float-params route.
This is a third section that was never added to the predicate.

## Reachability: no unusual input required

The shipped DEFAULT `WalkForwardConfig` is `n_folds=5`,
`min_fold_days=30`, so it needs at least 150 in-sample days. Reproduced
against the current tree with an ordinary campaign
(`train_start=2021-01-01`, `oos_start=2021-04-01`, 90 in-sample days)
and that default config:

```
in-sample   90d -> FoldWindowError: computed fold length (18 day(s), from a
                   90-day in-sample range split into 5 fold(s)) is below
                   WalkForwardConfig.min_fold_days (30)
in-sample  366d -> 5 folds OK
```

`verify_robustness_config_usable()` passes that campaign today.

## Change

Add a `walk_forward` section to the predicate, gated by a new
`_WALK_FORWARD_TRAVERSING_ENTRY_STATES` set, calling
`generate_fold_windows()` — the step's OWN function with the step's OWN
arguments, never a parallel re-implementation, matching the discipline
the two grid sections already follow so the preflight cannot drift out
of agreement with what it guards.

The new set deliberately EXCLUDES `WALK_FORWARD_PASSED`. A candidate
resuming at that state has already crossed the edge and will never build
folds again; refusing it would be a fresh outage, not caution — the
over-strict failure mode this codebase has already paid for once. This
is why the set is not a copy of `_SENSITIVITY_TRAVERSING_ENTRY_STATES`,
which does contain that state.

Both existing callers (`run_candidate_pipeline()` and the launcher's
`_verify_robustness_config()`) get the check for free — one predicate,
called from both. No signature change.

## Test fallout, and why it is not a weakening

Three existing tests drove campaigns with a one-day or zero-day
in-sample window in order to exercise `_in_sample_upper_bound()`'s
boundary through the full driver. They now hit the new refusal first.

That is correct, and the fixtures were the unrealistic part:
`WalkForwardConfig` caps `n_folds` at a **minimum of 2**, so an
in-sample range shorter than `2 * min_fold_days` can never build fold
windows under ANY config. Those campaigns could never have completed the
pipeline — they were guaranteed to wedge at walk-forward, after their
OOS look.

Handled without losing any protection:

- The **P3** fixture (legitimate single-day *training* window) keeps its
  exact property. `_in_sample_upper_bound()` is the earlier of
  `train_end` and `oos_start - 1 day`; with `train_end == train_start`
  it returns `train_start` either way, so moving `oos_start` out leaves
  `is_upper` sitting exactly ON the floor and the grid still dispatching
  `from_date == to_date == train_end`.
- The two **R1** tests (degenerate collapsed window) now assert the new,
  earlier refusal. Both still assert no dispatch and no state change.
  R1's own claim is pinned directly, as a unit assertion against
  `_in_sample_upper_bound()` itself, by
  `test_in_sample_upper_bound_refuses_a_collapsed_window` — added
  precisely so that pinning it only through the driver would not have
  quietly stopped testing it.

## Verification

- Full backend suite: 3813 passed (from 3808), `ruff check .` clean.
- New tests: the wedge refused before any dispatch and before any
  durable write (no canonical config pinned, candidate state unchanged);
  a BUILDABLE geometry on the same campaign shape NOT refused (the
  discrimination half — a guard that fired on everything would pass the
  first test while being an outage); and a candidate already past the
  walk-forward edge NOT refused even with an unbuildable config.

## Deliberately out of scope

The launcher does not preflight campaign STATE — a drive against an
already-closed campaign still burns its real dispatches before
`CampaignClosedError` surfaces from inside the gate. Raised in the same
audit round, different defect, recorded as a follow-up in `tasks.md`.
