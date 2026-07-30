# orchestrator-cli-entrypoint (delta)

## ADDED Requirements

### Requirement: Fold Geometry Is Preflighted Before the Campaign Config Is Pinned

`driver.verify_robustness_config_usable()` — the one predicate both
`run_candidate_pipeline()` and this launcher apply before the campaign's
write-once canonical robustness config is pinned — MUST refuse a drive
whose `walk_forward` config cannot build fold windows for the campaign's
own in-sample range, in addition to the `optimization` and `sensitivity`
grid sections it already checks.

The check MUST call `generate_fold_windows()` itself, with the same
arguments the walk-forward step uses (`campaign.train_start_utc`,
`campaign.oos_start_utc`, `configs.walk_forward`), rather than
re-implementing its conditions, so the preflight cannot drift out of
agreement with the step it guards.

Unlike the two grid sections, this check takes NO candidate-specific
input: fold geometry is a pure function of the campaign's own immutable
dates and the config. A campaign that passes it therefore passes it for
every candidate it will ever drive, and this section carries none of the
campaign-wide-vs-candidate-specific residual the grid sections disclose.

This section MUST be gated on entry states that still have to traverse
`OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED`, and MUST NOT be applied
to a candidate resuming AT `WALK_FORWARD_PASSED` or later: such a
candidate will never build fold windows again, so refusing its drive
over a geometry it will never consult would be an outage rather than a
guard.

#### Scenario: an unbuildable fold geometry is refused before any write

- GIVEN a campaign whose in-sample range is 90 days
- AND the shipped default `WalkForwardConfig` (`n_folds=5`, `min_fold_days=30`, which needs 150 days)
- AND a candidate at `BACKTESTED`
- WHEN the drive is attempted
- THEN it is refused with `UnusableRobustnessConfigError` naming the `walk_forward` section
- AND no backtest is dispatched
- AND no `campaign_robustness_configs` row is pinned
- AND the candidate's state is unchanged, so a corrected config can still drive this campaign

#### Scenario: a buildable fold geometry is not refused

- GIVEN the same campaign and candidate
- AND a `walk_forward` config whose folds fit the campaign's in-sample range
- WHEN the predicate is applied
- THEN it does not refuse

#### Scenario: a candidate already past the walk-forward edge is not refused

- GIVEN a candidate at `WALK_FORWARD_PASSED`
- AND a `walk_forward` config that cannot build fold windows for its campaign
- WHEN the predicate is applied
- THEN it does not refuse, because that candidate will never build fold windows again

## MODIFIED Requirements

### Requirement: Refusal Ordering — Every Detectable Refusal Precedes Any Database Write

A "side effect", for this launcher, MEANS any row inserted or updated in the SQLite database pointed to by `--db` (including the idempotent migrations `rtb.storage.db.connect()` runs via `apply_migrations()`), any filesystem mutation, or dispatch into `run_candidate_pipeline()`'s own loop. The launcher MUST order its startup so that every refusal detectable without such a side effect happens before one occurs, in this order: (1) argument-shape validation (argparse); (2) a read-only `--db` path preflight that never creates or migrates the file, mirroring `rtb.mcp.__main__._preflight_db_path`; (3) `--registry` load (read-only file parse); (4) `rtb.tester.guard.approve()`, which resolves `--terminal-id` and refuses both an unknown id and a non-`research` mode via `GuardRefusal`, entirely from the registry, before any database or filesystem mutation; only AFTER `approve()` succeeds does the launcher open the real `--db` connection (`rtb.storage.db.connect()`, the first step that may durably write, mirroring the MCP launcher's own placement of `db_connect()` strictly after `_approve_or_exit()`); (5) resolving the candidate (`CandidateRepository.get(candidate_id)`, read-only, converting its bare `KeyError` into an operator-facing exit) and its owning campaign (read-only); (6) validating the candidate's persisted entry state against the driver's own supported entry-state contract; (7) canonicalizing and verify-comparing the supplied `--config` file against the campaign's already-persisted canonical robustness config, if one exists, AND preflighting that config's buildable structures via `driver.verify_robustness_config_usable()` — the `optimization` and `sensitivity` grids against this candidate's own effective params, and the `walk_forward` fold geometry against the campaign's own immutable dates; (8) composing `CandidateArtifacts`, whose artifact-existence preflight is a pure `is_file()` check, and `CampaignUsage`, whose elapsed-runtime derivation is a pure clock comparison — both can REFUSE and both are knowable with no side effect. Only after all of the above MAY the launcher perform its first write (magic-number registration, see the dedicated requirement below), and only after that MAY it call `run_candidate_pipeline()`.

(Previously: step 7 named only the canonicalize-and-verify-compare against a persisted binding, leaving the grid preflight implicit and the fold-geometry preflight absent altogether. The `walk_forward` addition matters most to this ordering rule because its failure, left unchecked, lands AFTER the campaign's single write-once out-of-sample look is spent — the one wedge that cannot be escaped even by abandoning the candidate.)

#### Scenario: an unbuildable fold geometry is refused with no magic number allocated

- GIVEN a first drive whose `--config` declares a `walk_forward` section that cannot build fold windows for the campaign's in-sample range
- WHEN the launcher runs
- THEN it exits in the REFUSED class
- AND no magic number has been registered
- AND no `campaign_robustness_configs` row exists for that campaign
