# orchestrator-cli-entrypoint Specification

## Purpose

Provide the production process entry point (`python -m rtb.orchestrator`)
that drives ONE already-minted candidate, identified by its public
`candidate_id`, from its current persisted state to a terminal outcome via
`rtb.orchestrator.driver.run_candidate_pipeline()`. This is a pure
composition root, mirroring `backend/src/rtb/mcp/__main__.py`'s own
launcher shape: it wires already-hardened seams together (registry
loader, `guard.approve()`, the storage repositories, the driver), adds no
new business logic to `run_candidate_pipeline()` itself, and introduces no
new `Capability` or schema. Unlike the MCP launcher, this entry point is
NOT a long-running server — it runs once per invocation and exits with a
JSON result document on stdout plus a class-distinguishing exit code,
because its operator is Claude Code driving a shell, not a human reading
interactive output.

This capability governs only the launcher itself
(`backend/src/rtb/orchestrator/__main__.py`). It does not modify
`research-orchestrator-driver` (`run_candidate_pipeline()`'s own gate
sequencing, retry classification, or entry-state contract), which remains
governed by its own existing spec.

## Requirements

### Requirement: One Candidate Per Invocation; Resume Is Re-Invocation

The launcher MUST accept exactly one candidate identifier per invocation
(`--candidate-id`, the public `candidates.candidate_id` text key) and
drive that candidate alone — no campaign sweeping, no multi-candidate
loop. `--terminal-id`, `--db`, and `--registry` MUST be required on every
invocation, mirroring `python -m rtb.mcp`'s own always-required trio.
Resuming a candidate after a restart or a prior `INCONCLUSIVE` outcome
MUST be accomplished by re-invoking the launcher with the SAME
`--candidate-id` — the launcher MUST NOT accept any "resume" flag or
"continue from" flag distinct from a fresh invocation; it re-reads the
candidate's persisted `state` from `--db` on every invocation and
dispatches accordingly, exactly as `run_candidate_pipeline()` itself
already does on its own fresh re-read.

#### Scenario: A single invocation targets exactly one candidate

- GIVEN a persisted candidate at `BACKTESTED` identified by `--candidate-id cand-42`
- WHEN the launcher is invoked with `--candidate-id cand-42` and every other required flag
- THEN it drives only `cand-42` through `run_candidate_pipeline()`, never any other candidate row

#### Scenario: Resume is a plain re-invocation with the same candidate id

- GIVEN a candidate left at `OUT_OF_SAMPLE_PASSED` by a prior invocation that exited `INCONCLUSIVE`
- WHEN the launcher is invoked again with the SAME `--candidate-id` and no additional "resume" flag
- THEN it re-reads the candidate's persisted state fresh from `--db` and dispatches from `OUT_OF_SAMPLE_PASSED` onward, never re-running the completed OOS step

### Requirement: Refusal Ordering — Every Detectable Refusal Precedes Any Database Write

A "side effect", for this launcher, MEANS any row inserted or updated in
the SQLite database pointed to by `--db` (including the idempotent
migrations `rtb.storage.db.connect()` runs via `apply_migrations()`), any
filesystem mutation, or dispatch into `run_candidate_pipeline()`'s own
loop. The launcher MUST order its startup so that every refusal
detectable without such a side effect happens before one occurs, in this
order: (1) argument-shape validation (argparse); (2) a read-only `--db`
path preflight that never creates or migrates the file, mirroring
`rtb.mcp.__main__._preflight_db_path`; (3) `--registry` load (read-only
file parse); (4) `rtb.tester.guard.approve()`, which resolves
`--terminal-id` and refuses both an unknown id and a non-`research` mode
via `GuardRefusal`, entirely from the registry, before any database or
filesystem mutation; only AFTER `approve()` succeeds does the launcher
open the real `--db` connection (`rtb.storage.db.connect()`, the first
step that may durably write, mirroring the MCP launcher's own placement
of `db_connect()` strictly after `_approve_or_exit()`); (5) resolving the
candidate (`CandidateRepository.get(candidate_id)`, read-only, converting
its bare `KeyError` into an operator-facing exit) and its owning campaign
(read-only); (6) validating the candidate's persisted entry state against
the driver's own supported entry-state contract; (7) canonicalizing and
verify-comparing the supplied `--config` file against the campaign's
already-persisted canonical robustness config, if one exists, AND
preflighting that config's buildable structures via
`driver.verify_robustness_config_usable()` — the `optimization` and
`sensitivity` grids against this candidate's own effective params, and
the `walk_forward` fold geometry against the campaign's own immutable
dates; (8)
composing `CandidateArtifacts`, whose artifact-existence preflight is a
pure `is_file()` check, and `CampaignUsage`, whose elapsed-runtime
derivation is a pure clock comparison — both can REFUSE and both are
knowable with no side effect. Only after all of the above MAY the
launcher perform its first write (magic-number registration, see the
dedicated requirement below), and only after that MAY it call
`run_candidate_pipeline()`.

**Step 8 was added after review.** The launcher originally composed
artifacts and usage AFTER magic-number registration, so a first drive
with a wrong `--workspace-root` or a missing `.mq5` exited `5` —
documented right here as "no side effect occurred" — with a magic number
already durably committed. The exit code lied about what the process left
behind. This is the same defect class the entry-state pre-check (step 6)
exists to prevent, and the ordering rule above is only meaningful if
EVERY refusal that can be detected without a write is actually placed
before one.

#### Scenario: A missing compiled artifact is refused before the identity write

- GIVEN a first drive whose `--workspace-root` does not contain the candidate's `.mq5`
- WHEN the launcher composes `CandidateArtifacts` and its existence preflight fails
- THEN it exits `5` with one stdout JSON document naming the missing artifact
- AND the `strategies` table contains no row for this candidate's identity, so a corrected re-invocation can still register its intended `(strategy_id, version)` without an `IdentityMismatchError` or a version bump

#### Scenario: An unknown --candidate-id is refused before any write

- GIVEN `--candidate-id` names a value absent from the `candidates` table
- WHEN the launcher resolves the candidate after `approve()` and `db.connect()` have already run
- THEN it exits with an operator-facing message naming `--candidate-id` and the failure
- AND no row is inserted into `strategies`, `candidates`, or any other table as a result of this invocation

#### Scenario: A non-research terminal is refused before the database is even opened

- GIVEN `--terminal-id` names a registered `audit_readonly` terminal
- WHEN the launcher calls `guard.approve()`
- THEN it exits with the guard's own refusal reason
- AND `rtb.storage.db.connect()` is never called, so no migration runs against `--db`

### Requirement: Entry-State Validation Precedes Magic-Number Allocation

`run_candidate_pipeline()` itself raises `UnsupportedEntryStateError`
before any read or write on its `conn` argument when the candidate's
persisted `state` lies outside `{GENERATED, COMPILED, SMOKE_TEST_PASSED,
BACKTESTED, OPTIMIZED, OUT_OF_SAMPLE_PASSED, WALK_FORWARD_PASSED,
SENSITIVITY_PASSED, MONTE_CARLO_PASSED}` — but by the time the launcher
would reach that call, it may already have performed the magic-number
registration write described below. The launcher MUST therefore perform
this same entry-state check itself, read-only, BEFORE magic-number
allocation or `StrategyRepository.register()`, so that an unsupported
entry state (including a terminal state such as
`APPROVED_FOR_DEMO`/`CANDIDATE_REJECTED`, or a not-yet-generated state
such as `IDEA`) is refused before any write this launcher itself
performs, not merely before the driver's own internal writes.

The launcher MUST perform that check by IMPORTING the driver's own
`_ENTRY_STATES` frozenset (`rtb.orchestrator.driver`), never by restating
the member list. The launcher lives in the same package as the driver, so
this is an intra-package import, not a boundary violation. Restating the
list would create two authorities that can silently drift — the same
"claims a protection it does not actually provide" defect class that
migration 018 had to close — while importing the single definition gives
the launcher's guarantee and the driver's guarantee exactly one source.
A test MUST pin that the launcher's check is driven by that imported
constant, so that adding a state to the driver cannot leave the launcher
refusing a state the driver now accepts.

Residual, disclosed rather than closed here: a candidate whose state
changes out-of-band (a concurrent process) between this pre-check and the
driver's own dispatch can still reach `UnsupportedEntryStateError` AFTER
the magic-number write has already committed — the same class of
first-arrives-wins residual this codebase already documents for
`CampaignRobustnessConfigRepository.put_once()`'s own canonical-config
binding.

#### Scenario: A terminal-state candidate is refused before any write

- GIVEN a candidate persisted at `CANDIDATE_REJECTED`
- WHEN the launcher runs its own entry-state pre-check
- THEN it exits `5` with one stdout JSON document naming the unsupported state in `failure`
- AND no `strategies` row is registered and `run_candidate_pipeline()` is never called

#### Scenario: The pre-check is driven by the driver's own constant, not a copy

- GIVEN the driver's `_ENTRY_STATES` frozenset is monkeypatched to additionally admit a state it does not normally accept
- WHEN the launcher runs its entry-state pre-check against a candidate in that state
- THEN the pre-check admits it, proving the launcher reads the driver's definition rather than a restated copy that would have drifted

### Requirement: Magic-Number Allocation Is CLI-Owned and Unique by Construction

`strategy.magic_number` is never persisted at candidate mint time
(`rtb.flow.minting.mint_generated_candidate()` creates only the
`candidates` row, with `lineage_strategy_id=None`; a `strategies` row is
registered separately, via `StrategyRepository.register()`). The launcher
MUST therefore own allocation.

**Corrected during apply.** This requirement previously stated that
`--strategy-id` MUST be a required flag alongside `--strategy-version`.
That was wrong and the implementation deliberately diverges: `strategy_id`
MUST instead be DERIVED from the resolved candidate's own bound
`strategy_designs.design_json` (`StrategyDesign.strategy_id`). The
candidate→design binding already exists in the database, so requiring the
operator to restate it would reintroduce exactly the mismatch channel the
database already answers — the same reasoning that governs the
`get_by_candidate()` lookup rather than a `--design-id` flag. Only
`--strategy-version` remains a flag (defaulting to `1`), because a
version is a genuine operator choice the database cannot infer.
`--magic-number` MUST be optional.

When no `strategies` row exists yet for `(strategy_id, version)`: if
`--magic-number` is omitted, the launcher MUST derive a value that does
not currently exist
anywhere in `strategies.magic_number` and register it; if
`--magic-number` is supplied, the launcher MUST use it, refusing before
any write if it already exists. When a `strategies` row already exists
for `(strategy_id, version)` (a resume, or a later drive of a different
candidate sharing the same already-registered strategy identity): the
launcher MUST reuse the persisted `magic_number` — reading it, never
re-registering — and, if `--magic-number` was also supplied, MUST verify
it equals the persisted value or refuse, never silently overriding a
persisted identity.

Because `StrategyRepository.register()` pre-checks uniqueness and then
translates any concurrent-writer race into the SAME typed
`DuplicateMagicNumberError` (never a raw `sqlite3.IntegrityError`), a
derived value that a concurrent process claims first is detected exactly
as a supplied colliding value would be. On `DuplicateMagicNumberError`
for a LAUNCHER-DERIVED (not operator-supplied) value, the launcher MUST
re-derive and retry a bounded number of times before exiting; on
`DuplicateMagicNumberError` for an OPERATOR-SUPPLIED value, the launcher
MUST NOT retry — it exits immediately naming the collision. In both
cases, because `register()` raises rather than partially committing, no
`strategies` row is left behind by a failed attempt.

#### Scenario: First drive with no --magic-number derives and persists one

- GIVEN no `strategies` row exists for `(strategy-id "s1", version 3)`
- WHEN the launcher is invoked without `--magic-number`
- THEN it derives a `magic_number` not present in `strategies.magic_number`, registers it via `StrategyRepository.register()`, and proceeds using that registered `Strategy`

#### Scenario: Resume reuses the persisted magic_number, never re-registering

- GIVEN a `strategies` row already exists for `(strategy-id "s1", version 3)` with `magic_number=100042`
- WHEN the launcher is re-invoked for a candidate bound to that same `(strategy_id, version)`
- THEN it reads the existing `Strategy` row and does not call `StrategyRepository.register()` again

#### Scenario: An operator-supplied colliding magic_number is refused, not retried

- GIVEN a `strategies` row already exists with `magic_number=100042` for a DIFFERENT strategy identity
- WHEN the launcher is invoked on a first drive with `--magic-number 100042`
- THEN `StrategyRepository.register()` raises `DuplicateMagicNumberError`, the launcher exits naming the collision, and it does not silently pick a different value

### Requirement: Pipeline Config Is File-Sourced Every Drive; Canonical Fields Are Verified Against the Campaign's Persisted Binding

`PipelineConfigs.smoke` (a required `SmokeConfig` with no default for
`window_days`) and `PipelineConfigs.oos_criterion` (a `Callable`) are
never persisted anywhere in the database — `campaign_robustness_configs`
(written by `CampaignRobustnessConfigRepository.put_once()`) stores only
`walk_forward_json`, `sensitivity_json`, `monte_carlo_json`, and
`optimization_json`. Consequently `--config`, a JSON file the launcher
parses into a `PipelineConfigs`, MUST be required on EVERY invocation,
first drive or resume alike — there is no invocation shape in which the
launcher can reconstruct a complete `PipelineConfigs` from `--db` alone.
This change does not add JSON-file support for `oos_criterion`; the
launcher MUST use `PipelineConfigs`'s own default (`default_oos_criterion`)
for that field.

What DOES differ between a campaign's first-ever driven candidate and any
later drive (of the same or a different candidate under that campaign) is
verification, not sourcing: `run_candidate_pipeline()` itself calls
`CampaignRobustnessConfigRepository.put_once()` at pipeline start for the
four canonical fields above, and `put_once()` raises
`rtb.campaign.errors.RobustnessConfigMismatchError` if a later call's
canonicalized JSON disagrees with the first-persisted row. The launcher
MUST perform this SAME canonicalize-and-compare check itself, read-only,
during its own preflight (before magic-number allocation and before
`run_candidate_pipeline()` is ever called) whenever
`CampaignRobustnessConfigRepository(conn).get(campaign.id)` already
returns a persisted row — so a mismatched `--config` file is refused as
part of this launcher's own refused-before-work ordering, not only
surfaced later as an uncaught exception from deep inside the driver.

#### Scenario: First drive for a campaign binds its config file as canonical

- GIVEN a campaign with no persisted `campaign_robustness_configs` row yet
- WHEN the launcher drives its first candidate with `--config config.json`
- THEN `run_candidate_pipeline()`'s own `put_once()` call persists that file's canonicalized walk-forward/sensitivity/monte-carlo/optimization JSON as the campaign's canonical config

#### Scenario: A later drive with a contradicting config file is refused before any write

- GIVEN a campaign whose `campaign_robustness_configs` row is already persisted from an earlier drive
- WHEN the launcher is invoked for another candidate under that campaign with a `--config` file whose canonicalized `MonteCarloConfig` disagrees with the persisted row
- THEN the launcher's own preflight comparison refuses the invocation before magic-number allocation or `run_candidate_pipeline()` is ever called
- AND no `strategies` row is registered as a result

#### Scenario: A matching config file on resume is a silent no-op

- GIVEN a campaign whose `campaign_robustness_configs` row is already persisted
- WHEN the launcher is invoked with a `--config` file that canonicalizes identically to the persisted row
- THEN the preflight comparison passes and the invocation proceeds normally

### Requirement: Machine-Legible Outcome Contract — Exactly One JSON Document on Stdout

Because the operator of this launcher is Claude Code, not a human, every
invocation that reaches a determinate outcome MUST write EXACTLY one JSON
document to stdout, and stdout MUST carry nothing else — every
diagnostic, progress, or startup message MUST go to stderr only,
mirroring `python -m rtb.mcp`'s own stdout-is-protocol / stderr-is-log
discipline.

**Corrected during verify.** This requirement previously said the fields
MUST be "exactly `PipelineOutcome`'s own fields", listing six. That
sentence predates the decision that refusals and failures also emit a
document, and it is not satisfiable alongside it: `REFUSED` and `FAILED`
are launcher-level outcome kinds that are not `OutcomeKind` members at
all, and a refusal that never reached the driver has no `PipelineOutcome`
to serialize. The document's fields are therefore a LAUNCHER-owned
superset, not a mirror of the driver's dataclass.

The document MUST carry: `kind` (one of `"APPROVED"`,
`"REJECTED_BY_GATE"`, `"INCONCLUSIVE"`, `"REFUSED"`, `"FAILED"`),
`exit_code` (integer, matching the process's own exit status),
`candidate_id`, `campaign_id`, `final_state`, `stopped_at`, `failure`,
`attempts`, `oos_backtest_id`, and `strategy` (an object of
`strategy_id`/`version`/`magic_number`, or `null`). Each is `null` where
inapplicable to the outcome class, so the document's shape is stable and
a consumer may index any of them unconditionally. `retry_hint` is the
sole CONDITIONAL key — present only when `kind` is `"INCONCLUSIVE"`,
omitted entirely otherwise.

EVERY reachable outcome class — including a
refusal before `run_candidate_pipeline()` is ever called and a genuine
unclassified failure — MUST emit exactly one JSON document on stdout,
carrying at minimum a `kind` discriminator and a human-readable `failure`
string. The single documented exception is an argument-shape error, which
exits through argparse's own `parser.error()` before any launcher code
runs and therefore cannot emit one.

This deliberately DIVERGES from the MCP launcher precedent, which writes
refusals to stderr only. The operator here is Claude Code parsing stdout,
not a human reading a terminal: an empty stdout on refusal would force the
operator to parse English prose out of stderr to learn what happened,
which is exactly what a machine-legible contract exists to prevent.
Diagnostic and human-facing logging still goes to stderr.

#### Scenario: An APPROVED outcome emits a single parseable JSON document

- GIVEN a candidate that reaches `APPROVED_FOR_DEMO` during this invocation
- WHEN the launcher exits
- THEN stdout contains exactly one JSON document with `"kind": "APPROVED"`, and stdout contains no other bytes

#### Scenario: A refused-before-work exit still emits one stdout JSON

- GIVEN an invocation refused by `guard.approve()` before `run_candidate_pipeline()` is ever called
- WHEN the launcher exits
- THEN stdout contains exactly one JSON document with `"kind": "REFUSED"` and a `failure` string naming the refusal, and the same reason is additionally written to stderr

#### Scenario: An argument-shape error is the one documented stdout exception

- GIVEN an invocation missing a required flag, rejected by argparse's own `parser.error()`
- WHEN the launcher exits
- THEN stdout is empty, argparse's usage message is on stderr, and this is the ONLY outcome class that emits no JSON

### Requirement: Exit-Code Taxonomy Distinguishes All Five Outcome Classes

The launcher MUST exit with one of exactly six distinct codes, newly
defined by this change (no exit-code convention for this process existed
before it): `0` for `OutcomeKind.APPROVED`; `1` for a genuine,
unclassified failure — any exception `run_candidate_pipeline()` itself
propagates unchanged per its own documented failure model (a
`CampaignError` guard refusal, `TypeError`, `ValueError`, or
`sqlite3.IntegrityError`), i.e. anything that is neither a clean
`PipelineOutcome` nor a preflight refusal. **This enumeration previously
also listed "a launcher-side allocation retry exhaustion", which
contradicted the exit-`5` enumeration below and the implementation.
Corrected: `MagicNumberAllocationExhaustedError` is a REFUSAL and exits
`5`.** An operator consulting this requirement must be able to determine
one code per condition; a self-contradicting taxonomy is worse than an
inconvenient one, because the machine operator branches on it. `2` for an
argument-shape error, reusing argparse's
own existing `parser.error()` convention (`SystemExit(2)`) rather than
inventing a new value for a case Python's own tooling already
standardizes; `3` for `OutcomeKind.REJECTED_BY_GATE` — explicitly a
NORMAL, non-error terminal outcome despite the nonzero code; `4` for
`OutcomeKind.INCONCLUSIVE`; `5` for every refused-before-work case (an
unknown `--terminal-id`, `GuardRefusal`, an invalid `--db`/`--registry`,
an unknown `--candidate-id`, an unsupported entry state, a config-file
mismatch, or a magic-number allocation refusal) — every case where no
side effect (as defined above) occurred.

`1` is reserved for genuine failure ON PURPOSE, and this ordering is
load-bearing rather than arbitrary. Exit `1` is the universal "something
went wrong" convention; assigning it to `REJECTED_BY_GATE` — a healthy,
expected outcome meaning the research factory did its job and the
candidate did not earn approval — would make every naive wrapper (`set -e`,
a CI step, a `&&` chain) report a working pipeline as broken. A gate
rejection therefore gets its own dedicated non-`1` value.

#### Scenario: APPROVED exits 0

- GIVEN a drive that reaches `APPROVED_FOR_DEMO`
- WHEN the launcher exits
- THEN the process exit code is `0`

#### Scenario: REJECTED_BY_GATE exits 3, never 1

- GIVEN a drive whose real walk-forward gate rejects the candidate
- WHEN the launcher exits
- THEN the process exit code is `3`, distinct from `1`/`2`/`4`/`5`, and this exit is documented as a normal outcome, not an error

#### Scenario: A refused-before-work case exits 5

- GIVEN an invocation refused because `--candidate-id` names an unknown candidate
- WHEN the launcher exits
- THEN the process exit code is `5`

#### Scenario: INCONCLUSIVE exits 4

- GIVEN a drive whose walk-forward step exhausts its retry policy on a `FoldExecutionError`
- WHEN the launcher exits
- THEN the process exit code is `4`

#### Scenario: A genuine unclassified failure exits 1

- GIVEN `run_candidate_pipeline()` propagates an exception outside its own `RETRYABLE`/`NONRETRYABLE_INCONCLUSIVE` classification (e.g. a bare `sqlite3.IntegrityError` from an invariant violation)
- WHEN the launcher exits
- THEN the process exit code is `1`, and stdout still carries exactly one JSON document with `"kind": "FAILED"` and the exception text in `failure`

### Requirement: INCONCLUSIVE Carries a Best-Effort Retryability Hint

`rtb.tester.errors` has no `BacktestLaunchError` transient subtype
mirroring `CompileLaunchError` — an environment fault (e.g. a terminal
hiccup) and a genuine no-report failure both collapse into the same
`BacktestError`/`RETRYABLE` classification inside the driver, so
`PipelineOutcome.failure` alone cannot distinguish "probably worth
retrying" from "probably a real defect" for a backtest-originated
`INCONCLUSIVE`. When the launcher's JSON result document has
`"kind": "INCONCLUSIVE"`, it MUST include one additional field beyond
`PipelineOutcome`'s own — a machine-readable retryability hint — and MUST
document, in this spec and in the launcher's own module docstring, that
this hint is BEST-EFFORT: derived from which retry-classified exception
type the driver's failure model attributes the exhaustion to, not from
any live diagnosis of the underlying cause. The hint MUST NOT be phrased
or documented as more certain than that classification supports, and the
raw `PipelineOutcome.failure` text MUST also always be present verbatim
in the JSON document, never replaced or summarized by the hint.

#### Scenario: A retry-exhausted BacktestError surfaces a best-effort hint alongside the raw failure text

- GIVEN a drive whose OOS step exhausts retries on `BacktestError`
- WHEN the launcher emits its JSON result document
- THEN `"kind"` is `"INCONCLUSIVE"`, the retryability-hint field is present, and `failure` still carries the driver's own raw exception text verbatim

#### Scenario: The hint is documented as best-effort, not authoritative

- GIVEN the launcher's own module docstring and this spec
- WHEN either is read for guidance on interpreting the retryability hint
- THEN both state explicitly that the hint reflects `rtb.tester.errors`' current lack of a transient/genuine `BacktestError` split, and MUST NOT be treated as a confirmed diagnosis

### Requirement: Safety — Research-Mode-Only Composition Root, No New Capability

The launcher MUST only ever construct research-mode wiring: every
adapter, connection, and dispatch it builds MUST be authorized through
`rtb.tester.guard.approve()` exactly as `run_candidate_pipeline()`'s own
docstring requires of its caller, and the launcher MUST refuse (never
silently degrade or proceed) if `--terminal-id` resolves to
`Mode.AUDIT_READONLY` or any mode other than `Mode.RESEARCH` — `approve()`
itself already enforces this unconditionally, with no override path. The
launcher MUST NOT add a `Capability` enum member, MUST NOT modify
`MODE_CAPABILITIES`, MUST NOT modify `permissions/factory.py` or the MCP
tool surface, and MUST NOT import or construct any trade/order-mutation
symbol. `backend/src/rtb/orchestrator/__main__.py` MUST be fully covered
by the existing whole-tree structural no-trade source scan
(`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`, which
`rglob`s the whole `backend/src/rtb` tree) without any change to that
test's scan-target list.

#### Scenario: An audit_readonly terminal is unconditionally refused

- GIVEN `--terminal-id` resolves to a registered `audit_readonly` terminal
- WHEN the launcher calls `guard.approve()`
- THEN it exits with the guard's refusal reason and constructs no adapter, connection, or `ApprovedTarget`

#### Scenario: Capability and MODE_CAPABILITIES are unchanged

- GIVEN `backend/src/rtb/orchestrator/__main__.py` is imported and used to drive a candidate
- WHEN `Capability` and `MODE_CAPABILITIES` are inspected afterward
- THEN both are byte-identical to their pre-import definitions

#### Scenario: The structural no-trade scan covers the new launcher without a scan-target-list change

- GIVEN `backend/tests/test_permissions.py::TestNoTradeCapabilityExists` runs its whole-tree `rglob` scan
- WHEN `backend/src/rtb/orchestrator/__main__.py` exists in the tree
- THEN the scan includes it automatically and asserts it contains no forbidden trade/order-mutation symbol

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

The `walk_forward` addition matters most to the refusal-ordering rule
above because its failure, left unchecked, lands AFTER the campaign's
single write-once out-of-sample look is spent — the one wedge that
cannot be escaped even by abandoning the candidate.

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

#### Scenario: an unbuildable fold geometry is refused with no magic number allocated

- GIVEN a first drive whose `--config` declares a `walk_forward` section that cannot build fold windows for the campaign's in-sample range
- WHEN the launcher runs
- THEN it exits in the REFUSED class
- AND no magic number has been registered
- AND no `campaign_robustness_configs` row exists for that campaign

### Requirement: Approval-Evidence Integrity Faults Are Named, Not Emitted as a Bare repr()

`rtb.campaign.errors.IncompleteApprovalEvidenceError` MUST be named
explicitly in the launcher's stdout `failure` string, identifying the
exception type and its message as an approval-evidence integrity fault,
rather than reaching stdout as the bare `repr(exc)` the broad
unclassified-failure handler emits.

It MUST remain in the `FAILED` outcome class at exit `1`, and MUST NOT be
reclassified as `REJECTED_BY_GATE` (exit `3`).

The reason is a property of the gate, not a style preference.
`rtb.campaign.approval_gate.freeze_approved_package()` computes NO
pass/fail criterion of its own — it is evidence-completeness-gated: it
either finds all four upstream evidence rows present and passing and
freezes, or it raises. There is therefore no "the candidate did not earn
approval" outcome available at that gate at all, and every failure there
is an evidence-integrity fault. Exit `3` is specified as a NORMAL,
non-error outcome meaning the research factory did its job; routing an
integrity fault to it would hide a real problem behind the one outcome
class an operator is told not to investigate.

The enumeration MUST hold exactly this ONE exception type. A Python
`except` clause matches by exception TYPE across the whole call tree,
never by which function raised it, so a type may be named here only when
type-matching and origin-matching coincide for it.
`IncompleteApprovalEvidenceError` is raised in
`rtb.campaign.approval_gate` and nowhere else, so it qualifies.
`rtb.campaign.errors.CandidateOwnershipError` MUST NOT be named here: it
is raised on the same `candidate.campaign_id != campaign.id` predicate by
the optimization, walk-forward, sensitivity and Monte Carlo gates and by
`rtb.campaign.machine`/`rtb.campaign.service`, all reachable from inside
`run_candidate_pipeline()`, so naming it would misattribute an ownership
fault raised at another gate to the approval gate. That it is currently
unreachable through this launcher — `_resolve_campaign()` derives the
campaign from `candidate.campaign_id`, and that column is never updated —
is NOT sufficient grounds to name it: an unreachability argument stops
being true the moment an independent campaign selector is added.

This requirement changes the `failure` TEXT of one fault inside the
`FAILED` bucket. It moves no outcome between classes and weakens no
guard.

#### Scenario: an incomplete-evidence fault names itself

- GIVEN `run_candidate_pipeline()` propagates an `IncompleteApprovalEvidenceError`
- WHEN the launcher exits
- THEN stdout carries exactly one JSON document with `"kind": "FAILED"`
- AND `failure` identifies it as an approval-evidence integrity fault, naming `IncompleteApprovalEvidenceError` and its message
- AND the process exit code is `1`

#### Scenario: a candidate-ownership fault is not given the approval gate's label

- GIVEN `run_candidate_pipeline()` propagates a `CandidateOwnershipError`
- WHEN the launcher exits
- THEN `failure` names `CandidateOwnershipError` through the unclassified-failure handler
- AND `failure` does NOT describe it as an approval-evidence integrity fault
- AND the outcome class is `FAILED` and the process exit code is `1`

#### Scenario: an evidence-integrity fault is never reported as a normal gate rejection

- GIVEN an `IncompleteApprovalEvidenceError` or a `CandidateOwnershipError` propagates
- WHEN the launcher exits
- THEN the outcome class is NOT `REJECTED_BY_GATE`
- AND the process exit code is `1`, never `3`
