"""Append-only SQLite migrations for `rtb.storage`, applied via
`PRAGMA user_version`.

`MIGRATIONS` is an append-only tuple of `(version, sql_script)` pairs:
an applied entry's bytes are immutable and later versions never rewrite
history. Most entries only add tables, columns, indexes, or triggers.
Migration 028 is the deliberate superseding exception: its attested
recipe derives vulnerable triggers from the live schema, then drops and
recreates only those triggers while the attestation engine hashes both
the recipe and exact resulting schema. `apply_migrations()`
reads the database's current `PRAGMA user_version`, compares it against
the requested `target_version` (defaulting to `latest_version()`), and
either applies every pending migration script in order or raises
`SchemaDowngradeError`/`UnknownSchemaVersionError` BEFORE touching the
database at all (spec `strategy-persistence`, requirement "Migrations
Are Additive and Forward-Only").

Migration 001 creates the four Phase 3 tables as STRICT tables
(CPython 3.14 bundles SQLite >= 3.45, which supports `STRICT`):
`strategies`, `backtests`, `deals`, `baselines` — plus the partial
unique index enforcing exactly one active (`approved = 1`) baseline per
`strategy_id` (design decision "One active baseline per strategy via
partial unique index").

Strategy identity model (corrected — see design decision "strategy_id
is the STABLE lineage key..."): `strategy_id` is the stable lineage key
shared across every version of one strategy; `(strategy_id, version)`
is UNIQUE (exactly one row per version); `magic_number` is UNIQUE
per version, globally unique across the table — it is the
per-running-EA account-isolation key, never a shared lineage key.

Migration 002 (`user_version` 1->2, change `phase-4-campaign-state-machine`,
PR1) is additive on top of migration 001 — it does not modify
`_MIGRATION_001_INITIAL_SCHEMA` in any way. It adds four new STRICT
tables: `campaigns`, `candidates`, `oos_results` (write-once — the
locked out-of-sample evaluation result, at most one row per campaign,
ever), and `transition_log` (append-only audit trail), plus the RAISE
triggers that enforce the OOS write-once lock and the log's
append-only-ness structurally, at the database layer, independent of
and in addition to the `rtb.campaign` state machine and repository
guards (design decision "Enforcement depth: 4 layers"; spec
`oos-write-once-lock`, requirement "OOS Result Rows Are Write-Once at
the Database Layer").

Reserved table names for later phases (Phase 6-7) — intentionally NOT
created by any migration through PR1 of Phase 4: `deployments`,
`accounts`, `demo_reviews`, `live_reviews`, `audit_decisions`.

Migration 003 (`user_version` 2->3, change `phase-4b-resilience-hardening`,
WU-4) is additive on top of migration 002 — it does not modify
`_MIGRATION_001_INITIAL_SCHEMA` or `_MIGRATION_002_CAMPAIGNS` in any
way. It adds ONE new trigger,
`oos_results_insert_requires_owned_optimized_candidate`, closing a
folded-in Phase 4 Judgment Day residual (Engram
`rtb-mt5/phase4-judgment-day`, residual #1): migration 002's triggers
bind candidate/campaign STATE against an `oos_results` row once one
exists, but nothing on the `oos_results` INSERT itself checked that the
referenced candidate genuinely belongs to the referenced campaign and is
still `OPTIMIZED` — a raw 2-statement sequence (INSERT a `passed=1`
evidence row for a foreign or non-`OPTIMIZED` candidate, then UPDATE its
state) could still fabricate a pass. This migration closes that
fabrication at its origin.

Migration 004 (`user_version` 3->4, change `phase-5-monte-carlo-robustness`,
PR2) is additive on top of migration 003 — it does not modify any prior
migration script in any way. It adds ONE new STRICT table,
`monte_carlo_results`, persisting the JSON-serialized
`rtb.robustness.models.MonteCarloResult` (PR1's pure-statistical engine
output) linked to the candidate it was computed for, plus the real
observed max-drawdown and the gate's pass/fail outcome that
`rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()` records
alongside its (unchanged) call to `rtb.campaign.machine.transition()`.
`candidate_id` is `UNIQUE` — at most one persisted Monte-Carlo result
per candidate, matching the fact that the sanctioned gate path can only
ever reach `SENSITIVITY_PASSED`'s `MONTE_CARLO_PASSED`/
`CANDIDATE_REJECTED` edge once per candidate (the table has no
additional write-once RAISE triggers beyond that `UNIQUE` column — this
migration does not touch, and is not required to touch, the OOS
write-once invariant, which lives entirely in `oos_results` and remains
untouched by this migration).

Migration 005 (`user_version` 4->5, change `campaign-walk-forward`) is
additive on top of migration 004 — it does not modify any prior
migration script in any way. It adds ONE new STRICT table,
`walk_forward_results`, persisting the JSON-serialized fold windows and
per-fold metrics of `rtb.walkforward.models.WalkForwardResult` (the
walk-forward runner's output) linked to the candidate it was computed
for, plus the aggregate stability metrics and the gate's pass/fail
outcome that `rtb.campaign.walk_forward_gate.
evaluate_walk_forward_gate()` records alongside its own guarded
candidate/campaign state write. `candidate_id` is `UNIQUE`, mirroring
migration 004's reasoning exactly — no new RAISE triggers beyond that
`UNIQUE` column, and no changes to the OOS write-once invariant.

Migration 006 (`user_version` 5->6, change `campaign-sensitivity`, the
FINAL Phase 5 slice) is additive on top of migration 005 — it does not
modify any prior migration script in any way. It adds ONE new STRICT
table, `sensitivity_results`, persisting the JSON-serialized OAT
perturbation grid and per-point metrics of `rtb.sensitivity.models.
SensitivityResult` (the sensitivity runner's output) linked to the
candidate it was computed for, plus the aggregate stability metrics, the
`evaluation_from_utc`/`evaluation_to_utc` in-sample window every grid
point in the row was backtested over (unlike `walk_forward_results`'s
per-fold windows, sensitivity shares ONE window across the whole grid --
mirrors `oos_results`, `montecarlo_gate`'s own audit-window reasoning),
and the gate's pass/fail outcome that `rtb.campaign.sensitivity_gate.
evaluate_sensitivity_gate()` records alongside its own guarded
candidate/campaign state write. `candidate_id` is `UNIQUE`, mirroring
migrations 004/005's reasoning exactly — no new RAISE triggers beyond
that `UNIQUE` column, and no changes to the OOS write-once invariant.

Migration 007 (`user_version` 6->7, change
`phase-6-approved-package-freezing`, Phase 6) is additive on top of
migration 006 — it does not modify any prior migration script in any
way. It adds ONE new write-once STRICT table, `approved_packages`
(mirrors `oos_results`'s write-once shape: `candidate_id UNIQUE
REFERENCES candidates(id)`, `no_update`/`no_delete`/`one_per_candidate`
RAISE triggers), persisting the canonical manifest
(`rtb.campaign.manifest.build_manifest()`'s `manifest_json`),
`code_sha256`, and `package_sha256` for one frozen candidate. It also
adds `no_update`/`no_delete` write-once-hardening triggers on the three
Phase-5 evidence tables (`monte_carlo_results`, `walk_forward_results`,
`sensitivity_results`) — those tables previously relied only on
`UNIQUE(candidate_id)` plus repository-layer immutable-by-omission; the
freeze gate reads them fresh, OUTSIDE its own transaction, and TRUSTS
presence + `passed=1` (spec `approved-package-freezing`, requirement
"Freeze Trusts Guarded Evidence Rows"), so making them structurally
write-once closes the TOCTOU window between that read and the gate's
later atomic write, exactly as `oos_results`'s own triggers already do.

THE LOAD-BEARING STRUCTURAL LOCK: `candidates_approved_for_demo_
requires_package`, a `BEFORE UPDATE ON candidates` trigger mirroring
migration 002's `candidates_oos_passed_requires_passed_result`
(`schema.py`) EXACTLY in style — `RAISE(ABORT)`s when `NEW.state =
'APPROVED_FOR_DEMO'` and no `approved_packages` row exists for
`NEW.id`. A raw `UPDATE candidates SET state = 'APPROVED_FOR_DEMO'`
with no prior `approved_packages` row is refused here, independent of
and in addition to `rtb.campaign.machine.transition()`'s own
unconditional refusal to write this state at all (guard 2.5, mirroring
the OOS lock). The freeze gate (`rtb.campaign.approval_gate.
freeze_approved_package()`) satisfies this lock by inserting the
`approved_packages` row FIRST, in the same transaction, before ever
UPDATEing candidate state — mirroring `record_oos_result()`'s own
insert-before-update discipline for `oos_results` exactly.

Judgment Day headline fix (folded into this same change before ship):
the candidates-side lock above only checks that an `approved_packages`
row EXISTS — it says nothing about how that row got there. Without a
matching guard on the `approved_packages` INSERT itself, a raw
2-statement sequence (INSERT a bogus `approved_packages` row for a
candidate — any `manifest_json`/hashes the caller likes — then UPDATE
that candidate's state to `APPROVED_FOR_DEMO`) would still satisfy the
lock above and reach `APPROVED_FOR_DEMO` while skipping walk-forward/
sensitivity/Monte-Carlo evidence entirely: `MONTE_CARLO_PASSED` itself
is not structurally bound to that evidence chain — only
`OUT_OF_SAMPLE_PASSED` is, via `candidates_oos_passed_requires_passed_
result`. `approved_packages_insert_requires_full_evidence` (a `BEFORE
INSERT ON approved_packages` trigger, modeled on migration 003's
`oos_results_insert_requires_owned_optimized_candidate` insert-origin
guard) closes this: it `RAISE(ABORT)`s unless a passed=1 `oos_results`
row bound to BOTH `NEW.candidate_id` and that candidate's own
`campaign_id`, a passed=1 `walk_forward_results` row, a passed=1
`sensitivity_results` row, and a passed=1 `monte_carlo_results` row all
already exist for `NEW.candidate_id` — the same four-row binding
`rtb.campaign.approval_gate._validate_approval_evidence()` already
requires before it ever calls `ApprovedPackageRepository.insert()`, so
the legitimate freeze gate is unaffected; only a raw/bogus insert
lacking the evidence is refused. This is the CORRECT insert-side guard
for `approved_packages` — see the trigger's own comment below for why
an EARLIER insert-side design (requiring the candidate to already be
`APPROVED_FOR_DEMO` at insert time) was dropped instead of this one.

Migration 008 (`user_version` 7->8, change
`state-machine-structural-hardening`) is additive on top of migration
007 -- it does not modify any prior migration script in any way (001-007
remain byte-identical, 007 golden-pinned). It adds six new triggers, NO
new tables or columns, closing the last structural gap in the
robustness chain: three `BEFORE INSERT` insert-origin triggers on
`walk_forward_results`/`sensitivity_results`/`monte_carlo_results`
(mirroring migration 003's `oos_results_insert_requires_owned_
optimized_candidate`, `candidate_id` only -- these tables have no
`campaign_id` column), each requiring the referenced candidate to be in
its exact prior state (`OUT_OF_SAMPLE_PASSED`/`WALK_FORWARD_PASSED`/
`SENSITIVITY_PASSED` respectively) at insert time; and three `BEFORE
UPDATE ON candidates` evidence-required triggers (mirroring migration
002's `candidates_oos_passed_requires_passed_result` and migration
007's `candidates_approved_for_demo_requires_package`), each requiring
a same-candidate `passed=1` evidence row before `WALK_FORWARD_PASSED`/
`SENSITIVITY_PASSED`/`MONTE_CARLO_PASSED` may be entered. Together with
migration 002's OOS lock and migration 007's approval lock, the chain
is now bidirectionally airtight by induction at every edge up to
`APPROVED_FOR_DEMO` -- the database itself enforces gate ordering, not
merely `rtb.campaign.machine.transition()`'s own unconditional refusals
(machine.py guards 2.6-2.8) or gate call order. See the migration's own
comment block below for the exact reasoning and the gate-reorder half
that keeps every legitimate gate call deadlock-free against these new
triggers. Every `RAISE(...)` message in this migration, like every
prior one, is a single string literal -- never a `||`-concatenated
expression (see the migration-007 note above; a standing structural
test in `test_storage_schema.py` scans the whole module source for
violations).

Migration 009 (`user_version` 8->9, change `phase-7-audit-tooling`,
Phase 7) is additive on top of migration 008 -- it does not modify any
prior migration script in any way (001-008 remain byte-identical,
008 golden-pinned). It adds ONE new write-once STRICT table,
`audit_results`, persisting the outcome of `rtb.audit.runner.
run_audit()`'s on-demand demo/real audit: an FK to the frozen
`approved_packages` row the audit ran against, terminal/account
provenance, the audited window bounds, the JSON-serialized
`AuditThresholdConfig` used, the serialized `BaselineComparison`
payload (`comparison_json`, required for PASS/FAIL, nullable for
BLOCKED), and the verdict. Unlike `approved_packages`, MULTIPLE audits
per package are allowed -- there is no one-per-package trigger;
`audit_hash` (UNIQUE) is the idempotency key
`rtb.storage.audits.AuditResultRepository.record()` looks up first, so
a byte-identical re-audit is a no-op rather than a duplicate row. The
table gains the same `no_update`/`no_delete` write-once triggers as
every prior write-once evidence table, PLUS a `one_per_hash` BEFORE
INSERT guard applying the migration-008 `INSERT OR REPLACE` lesson from
the start (see the migration's own comment block below).

Migration 010 (`user_version` 9->10, change
`phase-9b-candidate-optimization`, Phase 9b) is additive on top of
migration 009 -- it does not modify any prior migration script in any
way (001-009 remain byte-identical, 009 golden-pinned). It adds ONE new
STRICT table, `optimization_results`, persisting the JSON-serialized
`rtb.optimization.models.OptimizationResult` (the in-sample optimization
engine's output) linked to the candidate it was computed for, plus the
in-sample `evaluation_from_utc`/`evaluation_to_utc` window every grid
point in the row was backtested over, the selected best point, and the
gate's pass outcome that `rtb.campaign.optimization_gate.
evaluate_optimization_gate()` records alongside its own guarded
candidate state write. UNLIKE `sensitivity_results`/`walk_forward_
results`/`monte_carlo_results` (each `UNIQUE(candidate_id)`, at most one
row ever), `optimization_results` is deliberately MULTI-PASS:
`candidate_id` is NOT unique alone -- `UNIQUE(candidate_id, pass_number)`
is the constraint instead, because `OPTIMIZED -> OPTIMIZED` is a
legitimate self-loop edge (`rtb.campaign.states.CANDIDATE_TRANSITIONS`),
bounded by `CampaignLimits.max_optimization_passes`, not a one-shot
gate. The table gains the same `no_update`/`no_delete` write-once
triggers as every prior evidence table (a RECORDED pass's row is never
mutated or deleted, even though a candidate may accumulate several
passes), an insert-origin trigger requiring the referenced candidate to
be `BACKTESTED` (first pass) or `OPTIMIZED` (a later self-loop pass) at
insert time, and a `one_per_pass` BEFORE INSERT guard applying the
migration-008/009 `INSERT OR REPLACE` lesson to the `(candidate_id,
pass_number)` pair from the start. THE LOAD-BEARING STRUCTURAL LOCK,
`candidates_optimized_requires_passed_result`, mirrors migration-008's
`candidates_walk_forward_passed_requires_passed_result` exactly in
style: a candidate may only enter `OPTIMIZED` if a passed=1
`optimization_results` row already exists for it. The optimization gate
satisfies this by inserting its own evidence row FIRST, in the same
transaction, before ever UPDATEing candidate state -- mirroring every
other gate's insert-before-update discipline exactly.

Migration 011 (`user_version` 10->11, Phase 4 multi-agent Judgment Day
hardening, findings F3/F4/F5/F5b) is additive on top of migration 010 --
it does not modify any prior migration script in any way (001-010 remain
byte-identical, 003's own goldens still pinned). It adds seven new
triggers, NO new tables or columns: an `oos_results` INSERT-origin guard
requiring the referenced campaign to be `ACTIVE` at insert time (F3,
closing a stale-campaign-state gap migration 003 did not cover); a
`candidates` `campaign_id` immutability guard, unconditional rather than
only-after-OOS, PLUS (scoped re-judgment completion) a pair of
append-only guards making `candidates` itself DELETE-proof and
identity-reinsert-proof -- mirroring the `campaigns`/`oos_results`/
`transition_log` append-only shape exactly -- so a DELETE+INSERT or
`INSERT OR REPLACE` reusing a candidate's rowid can no longer inherit its
surviving `optimization_results` evidence row and re-parent it into
another campaign under a raw connection (`foreign_keys`/
`recursive_triggers` OFF) (F4, closing both the UPDATE-side and the raw
DELETE+INSERT/REPLACE-side re-parenting gaps migration 002 did not
cover); a `campaigns` no-reinsert-existing-identity guard on INSERT,
independent of `recursive_triggers` (F5, closing the same
`INSERT OR REPLACE` DELETE-bypass class migration 002's round-2 fixes
closed for `oos_results`/`transition_log`, but this time on the INSERT
half directly rather than the DELETE half); and the `COMPLETED`-state
mirrors of migration 002's existing `CAMPAIGN_REJECTED` no-reopen/
no-delete guards (F5b, closing the asymmetry where only
`CAMPAIGN_REJECTED` was terminal at the DB layer).

Migration 012 (`user_version` 11->12, Phase 4 JD R2 hardening, findings
G1/G4) is additive on top of migration 011 -- it does not modify any prior
migration script in any way (001-011 remain byte-identical). It adds six
new triggers, NO new tables or columns, completing the append-only
guarantee migration 011 started: `candidates.id`/`candidates.candidate_id`
and `campaigns.id`/`campaigns.campaign_id` are now immutable on UPDATE
(G1) -- migration 011 only blocked DELETE and re-INSERT of an existing
identity, leaving the identity COLUMNS themselves mutable via a raw
UPDATE (a `foreign_keys = OFF` path could otherwise recycle an identity:
move a rowid's identity away, orphan its evidence, then re-adopt it);
`campaigns_no_delete` makes EVERY campaign row (not only `CAMPAIGN_
REJECTED`/`COMPLETED`) undeletable, subsuming migration 002's/011's
conditional delete guards (left in place, now redundant but harmless);
and `candidates_state_change_requires_active_campaign` adds the DB-level
precondition that a candidate's `state` may only advance while its
campaign is `ACTIVE` -- mirroring migration 011's `oos_results`
INSERT-side campaign-ACTIVE guard (F3), but this time for ordinary
candidate transitions themselves, which F3 did not cover (G4).
`CANDIDATE_REJECTED` remains reachable unconditionally, by design.

Migration 014 (`user_version` 13->14, change
`phase-6-backtests-immutability`, findings F-A/F-B) is additive on top of
migration 013 -- it does not modify any prior migration script in any way
(001-013 remain byte-identical). It adds five new triggers, NO new tables
or columns. F-A makes `backtests` and `strategies` structurally write-once
(`backtests_no_update`/`backtests_no_delete`/`strategies_no_update`/
`strategies_no_delete`, mirroring the UPDATE/DELETE half of `oos_results`'s
own write-once triggers -- migration 014's inline comment says "exactly
mirroring", which overstated it: `oos_results` also carries the BEFORE
INSERT `oos_results_one_per_campaign`, and that is the only half that
stops `INSERT OR REPLACE` under the default `recursive_triggers` OFF.
Migration 021 supplies the missing half; 014's own text is frozen because
the attestation ledger hashes it byte-for-byte):
the freeze gate's F1 identity pin (`rtb.campaign.approval_gate.
_validate_approval_evidence()`) reads a `backtests` row OUTSIDE the freeze
transaction as the authoritative source of the strategy version the OOS
evidence was produced under, but `backtests`/`strategies` previously had NO
write-once triggers (unlike `oos_results` + the Phase-5 robustness evidence
tables migration 007 hardened), so a raw-connection UPDATE could
retro-launder that identity; this closes the DB-layer asymmetry. F-B binds
`oos_results.backtest_id` provenance (`oos_results_backtest_matches_
candidate_lineage`, a BEFORE INSERT guard): `record_oos_result()` takes a
caller-supplied `backtest_id` with no provenance check, so this refuses an
oos_results row whose backtest's `strategy_id` does not match the
candidate's `lineage_strategy_id` -- NULL-safe (enforced only when both are
non-null, mirroring F1's documented residual, since a candidate's lineage
may be NULL early). Every `RAISE(...)` message here, like every prior
migration, is a single string literal, never `||`-concatenated.

Migration 015 (`user_version` 14->15, change `rtb-flow-generation-front`,
Slice 4a) is additive on top of migration 014 -- it does not modify any
prior migration script in any way (001-014 remain byte-identical, 014
golden-pinned). It adds ONE new STRICT table, `strategy_designs`, the
upstream registration point for a generation job: a row is registered at
DRAFTED, carrying its target `campaign_id` and the frozen `StrategyDesign`
JSON, BEFORE generation ever runs; the sanctioned minting writer
(`rtb.flow.minting.mint_generated_candidate()`/`record_generation_
failure()`) finalizes it to `GENERATED` (candidate_id/code_sha256 bound)
or `GENERATION_FAILED` (failure_stage set), never re-opened afterward.
`strategy_designs.candidate_id` is a nullable FK to `candidates(id)`, set
only on mint -- the reverse direction would require ALTERing the
golden-pinned `candidates` table, forbidden. THE LOAD-BEARING STRUCTURAL
LOCK is the mint-on-success CHECK, `(status = 'GENERATED') = (candidate_id
IS NOT NULL)`, mirroring migration 009's `audit_results`
`(verdict='BLOCKED') = (blocked_reason IS NOT NULL)` CHECK shape; two
companion CHECKs bind `code_sha256`/`failure_stage` to their respective
terminal status the same way. Seven new triggers, modeled cell-for-cell on
migrations 002/007/008/011/012's own write-once/append-only/immutability
triggers, close the identical INSERT/UPDATE/DELETE bypass classes those
migrations already closed for `candidates`/`campaigns`/`approved_
packages`. See `test_storage_schema_migration_015.py` and design-
slice4a.md for the full trigger-to-mirror table.

Migration 016 (`user_version` 15->16, minting-integrity hardening) is
additive on top of migration 015 -- it does not modify any prior
migration script in any way (001-015 remain byte-identical, 015
golden-pinned). It closes a Judgment Day round-2 schema/minting audit:
`strategy_designs.design_json`/`created_at_utc` become write-once (not
merely terminal-immutable), `strategy_designs.candidate_id` gains a
partial `UNIQUE` index (one candidate binds at most one design), a bound
candidate must actually be in state `GENERATED` at bind time (INSERT and
UPDATE), a `candidates` row may only be INSERTed while its campaign is
`ACTIVE`, the `max_candidates` cap is enforced by counting in the same
INSERT statement (fail-closed on a missing/malformed cap), and a
campaign's `limits_json` becomes immutable once the campaign exists. See
`test_storage_schema_migration_016.py` for the full behavioral coverage.

Migration 017 (`user_version` 16->17, change `rtb-flow-generation-front`,
Slice 5, design-slice5.md) is additive on top of migration 016 -- it does
not modify any prior migration script in any way (001-016 remain
byte-identical, 016 golden-pinned). It adds ONE nullable `TEXT` column,
`strategy_designs.fingerprint`, carrying the design's advisory STRUCTURAL
fingerprint (`rtb.flow.fingerprint.strategy_fingerprint()` computes it;
`StrategyDesignRepository.draft()` merely persists the caller-supplied
value), plus ONE partial index (`WHERE fingerprint IS NOT NULL`) for the
prior-attempt lookup (`rtb.storage.strategy_designs.prior_attempts_for()`).
No trigger, no CHECK, no FK -- `fingerprint` inherits `design_json`'s
exact write-once/terminal-immutable protection profile rather than a
column-specific guard of its own (design-slice5.md § 4.2). Purely
advisory: nothing in this slice ever blocks a registration or a lookup
on the basis of a fingerprint match. See
`test_storage_schema_migration_017.py` and design-slice5.md for the
full reasoning.

CORRECTION (change `rtb-flow-schema-minting-hardening`, a schema/minting
hardening round, confirmed independently by four auditors and by
executed SQL): the claim two sentences above -- that `fingerprint`
"inherits `design_json`'s exact write-once/terminal-immutable protection
profile" -- was FALSE. `design_json` has carried its own dedicated
write-once trigger since migration 016
(`strategy_designs_design_json_immutable`), which fires on ANY status,
including DRAFTED; migration 017 added no analogous trigger for
`fingerprint` at all, only the terminal-wide
`strategy_designs_terminal_immutable` (migration 015) applied, and that
one fires ONLY once a row is already terminal. So, against a DRAFTED
row, `UPDATE strategy_designs SET fingerprint = 'deadbeef'` committed
cleanly while the identical statement naming `design_json` was refused
-- verified by execution, not merely read from the comment. Impact was
bounded (fingerprint is purely advisory; no gate anywhere consumes it),
but a raw-SQL actor could still rewrite or NULL a DRAFTED design's
fingerprint so `prior_attempts_for()` never matched it, silently
defeating anti-repetition. Migration 018 (below) adds the missing
dedicated trigger, `strategy_designs_fingerprint_immutable`, symmetric
with `strategy_designs_design_json_immutable` in every respect, making
the sentence above true rather than editing migration 017's own text
(001-017 remain byte-identical, 017 golden-pinned) -- see migration
018's own comment for the full finding.

Migration 019 (`user_version` 18->19, change
`rtb-storage-migration-attestation`, audit finding R2-C7, PR1a) is
additive on top of migration 018 -- it does not modify any prior
migration script in any way (001-018 remain byte-identical, 018
golden-pinned). It adds ONE new STRICT, write-once table,
`schema_migrations` -- a per-database, tamper-EVIDENT (not
tamper-proof) ledger of which migration bytes actually executed and
whether the live schema still matches that record. `PRAGMA
user_version` alone cannot answer either question: it is a single
integer that says nothing about which exact `MIGRATIONS` revision
produced it, or whether the schema has been hand-edited since.

TWO HASHES, two distinct threats (see `_script_sha256`/
`_canonical_schema_sha256` below): `script_sha256` is the SHA-256 of
the exact `_MIGRATION_0NN` constant text applied for that version --
byte-identical to the existing golden-hash convention
(`test_storage_schema_migration_006.py::_sha256`), so ledger rows 1-6+
cross-check directly against this codebase's own golden constants; it
proves the executed bytes match THIS codebase's `MIGRATIONS` revision.
`schema_sha256` is a canonical hash over the ordered `sqlite_master`
rows immediately after that version's migration completes; it proves
the live schema matches the recorded result. Both are computed
in-process, from an in-memory replay of `MIGRATIONS` -- never from a
runtime-only golden constant.

VERIFY-THEN-ADOPT. Since this ledger did not exist before migration
019, a database already at v18 has no history to fall back on.
Migration 019 therefore replays migrations 1..18 in memory, compares
the replay's canonical schema hash against the LIVE database's
canonical schema hash, and only THEN decides what to write --
`SchemaAttestationMismatchError` is raised BEFORE any adoption SQL is
even constructed if the two disagree and the caller did not opt in via
`apply_migrations(conn, adopt_mismatched_schema=True)`. A fresh
(brand-new) database takes the IDENTICAL code path: the replay
trivially matches what this same call just applied, so there is no
separate "fresh" case to special-case.

BOOTSTRAP HONESTY, stated plainly and structurally, not merely by
comment: rows 1..18 are backfilled from SCHEMA EQUIVALENCE at adoption
time -- they attest NOTHING about execution history, even on a fresh
database where THIS process executed 1..18 moments earlier. The CHECK
`(source = 'executed') = (version >= 19)` refuses the stronger claim
for any version below 19, structurally -- no amount of application-
layer discipline could accidentally mark row 1 as `'executed'`, because
the schema itself rejects that row. Migration 019's OWN row is,
necessarily, `source = 'executed'` too (the CHECK admits no fourth
value -- there is no `'self'` enum member): the SAME equality CHECK is
precisely what makes this honest rather than a lie. Read that CHECK
exactly, though -- it is a BICONDITIONAL, and it does NOT pin version
19 alone. Every version >= 19 is REQUIRED to carry `'executed'`,
migration 020 and every later one included; no version below 19 may
carry it at all. What the CHECK establishes is the FLOOR of the
executed range, and it establishes that floor on the very transaction
that creates the table doing the claiming -- which is what makes row
19 the ledger's genesis. A ledger cannot independently attest its own
genesis; row 19 is self-reported by construction, and this reasoning
-- not a distinct enum value -- is what says so. (The three-value enum
domain is fixed separately, by the `source IN (...)` CHECK; that is
the constraint admitting no fourth value, not the equality one.)
`source = 'blessed'` exists only for
the adoption override's row 18 (see `_migration_019_backfill_sql`
below) -- an operator-acknowledged, permanently visible record of
observed schema drift, never a claim of correctness.

The ledger INSERT for version 19 (and any future version >= 19) rides
inside the SAME `BEGIN IMMEDIATE...COMMIT` script as that version's own
DDL and the `PRAGMA user_version` bump -- never a separate transaction
(spec `storage-transactions`, requirement "Migrations Apply
Atomically") -- so `recorded == executed` by construction, and the
existing R1 cold-start concurrency handling (see the loop body's own
comment below) is unchanged by the ledger's addition. Verification
beyond migration time is a SEPARATE, explicit audit entry point,
`attestation.verify_migration_attestation()` (PR2) -- never run on a
plain `db.connect()`. See `test_storage_schema_migration_019.py` and
`design.md` (change `rtb-storage-migration-attestation`) for the full
adoption/bless/race reasoning.

Migration 021 (`user_version` 20->21, change
`storage-write-once-replace-guard`) is additive on top of migrations
001-020 (which remain byte-identical -- they must, because the ledger
hashes each migration's own text). It adds four BEFORE INSERT triggers
and NOTHING else: no new table, column, or index.

It closes a gap this codebase had already diagnosed and only partly
repaired. A `*_no_update` + `*_no_delete` PAIR does not make a table
write-once: `INSERT OR REPLACE` is DELETE+INSERT, and with
`recursive_triggers` OFF -- SQLite's DEFAULT, hence what every
connection this codebase did not open uses -- REPLACE's internal
conflict-resolution DELETE never fires `BEFORE DELETE` triggers.
`rtb.storage.db.connect()` sets that PRAGMA ON -- and the comment above
that statement already spelled this bypass out, which is why the
mitigation chosen then was the PRAGMA; it binds only connections this
codebase opens. (Cited by symbol rather than by line, for the same
reason migration 021's own text is: line numbers in this file shift
every time a migration is appended, and three such citations in this
very change were already stale when it was written.) So the pair holds for
this codebase's own connections and silently does not for a raw
`sqlite3.connect()`. Migration 012's F4/F5 reached exactly this
conclusion and added `candidates_no_reinsert_existing` /
`campaigns_no_reinsert_existing`, whose comments state the mechanism
verbatim. Four self-declared write-once tables had NO BEFORE INSERT
guard at all -- `schema_migrations` (the attestation ledger itself),
`backtests`, `strategies` and `transition_log` -- and migration 021
supplies each one's missing half, covering that table's rowid AND every
UNIQUE constraint.

Read that scope precisely: after 021 no table declares itself
write-once while lacking a BEFORE INSERT guard entirely. It does NOT
mean every such guard in this schema is complete. `INSERT OR REPLACE`
overwrites on ANY uniqueness conflict, so a guard that tests only its
domain key -- `oos_results_one_per_campaign` and several siblings added
by migrations 002-020 do exactly that -- still admits a REPLACE that
reuses an existing rowid under a fresh domain key, conflicts on the
primary key, and destroys the existing row. That residual was
PRE-EXISTING and out of 021's scope, and was recorded as a follow-up on
change `storage-write-once-replace-guard`.

Migration 022 (`user_version` 21->22, change
`storage-rowid-reinsert-guards`) CLOSES that follow-up, so read the
paragraph above as history rather than as current state. It adds eight
`*_no_reinsert_rowid` guards -- `approved_packages`,
`campaign_robustness_configs`, `campaign_tick_datasets`,
`monte_carlo_results`, `oos_results`, `optimization_results`,
`sensitivity_results`, `walk_forward_results` -- supplying only the
missing rowid arm and leaving each table's existing domain-key rule to
the trigger that already owns it.

Migration 025 adds write-once `candidate_backtests` provenance keyed by
`(candidate_id, stage)`, so in-sample and out-of-sample execution can be
attributed and reused after a crash. Migration 026 adds
`backtest_openings`, preserving the report's opening balance and time.
Migration 027 extends candidate-stage provenance with canonical inputs
and evaluation bounds; sensitivity stages require the complete context.

Migration 028 closes the planted non-positive-rowid denial condition
that the read-only audit originally detected. It is a derived recipe,
not a frozen hand-maintained trigger list: application discovers every
live guard whose real `INTEGER PRIMARY KEY` arm lacks `NEW.<pk> > 0`,
recreates only those triggers with the qualifier, and attests the exact
post-migration schema. Migration history stays append-only, while a new
version may supersede an existing schema object only through this
explicit, verified recipe path.

Migration 029 completes the same live-schema contract across identities:
every guarded table's single-column `INTEGER PRIMARY KEY` and every UNIQUE
index must have a guard arm. Missing arms are added as separate attested
triggers; expression identities that cannot be reconstructed safely are
refused before schema, version, or ledger mutation.

The mirrored wording INSIDE `_MIGRATION_021`'s own text still describes
the residual as open, and that is not an oversight: from 019 onward the
ledger hashes each migration's raw text, so 021's text is frozen and
this docstring is the only place the correction can live.

`oos_results` was the reason not to defer it further. Reproduced with
two campaigns driven normally through the real state machine: one
statement supplying the victim's rowid with the attacker's ids replaced
the victim's write-once out-of-sample row outright -- releasing the OOS
lock the whole campaign contract rests on and handing the attacker a
passing row.

Scope note worth keeping: the set was first derived by grepping for
`id = NEW.id`, which wrongly flagged `schema_migrations` (its rowid
alias is `version`, already covered by 021) and missed
`campaign_robustness_configs`. The right question is whether a guard
covers the table's REAL `INTEGER PRIMARY KEY` column, and
`test_storage_schema_migration_022.py` now asserts that structurally so
the set cannot drift.

Deliberately NOT in scope FOR 021 AND 022: `deals` and `baselines`
carried no triggers at all and had never declared themselves write-once,
so constraining them is a new mutability policy rather than the repair
of a stated guarantee. See `test_storage_schema_migration_021.py`.

Migration 023 (change `storage-deals-append-only`) settles the `deals`
half of that in the affirmative, so the paragraph above now describes
021/022's scope at the time, not the current schema. `deals` carries
`deals_no_update`, `deals_no_delete` and `deals_no_reinsert_existing`
from 023 onward.

Migration 024 (change `storage-baselines-column-scoped-guard`) settles
the other half. 023's own text said `baselines` was excluded because
the SHAPE of an append-only rule did not fit it -- `approve()`
legitimately runs `UPDATE baselines SET approved = 0` -- and NOT because
the table was safe. That reasoning held; what resolved it was measuring
the legitimate surface. Across production AND tests there is exactly
ONE `UPDATE baselines` statement and ZERO deletes, and promotion is
always a fresh INSERT rather than an UPDATE, so the entire sanctioned
mutation surface is a single transition: `approved` 1 -> 0 with every
other column unchanged. 024 permits exactly that and refuses everything
else. Both deferred tables are therefore now decided, and 023's
statement that `baselines` "is deliberately still NOT constrained"
describes 023's scope at the time, not the current schema.

A correction that belongs HERE rather than in 023's own text, because
this docstring is the only editable surface once a migration is
attested: an EARLIER DRAFT of 023 justified itself by claiming `deals`
rows are hashed into `audit_results.deals_sha256`. They are not — that
column hashes the live MT5 audit window and never reads this table. The
real exposure is that `analytics.baseline.
compare_run_to_active_baseline()` RECOMPUTES baseline analytics from
`DealRepository.list_for_backtest()` on every audit. The draft was
corrected before 023 was ever applied to a database, so no attested
ledger row carries the false claim; it is recorded here because the
same mistaken belief would make a reader expect tampering to be
detectable against a stored hash, and it is not.
"""

# ruff: noqa: E501
from __future__ import annotations

import contextlib
import hashlib
import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, datetime

from rtb.storage.errors import (
    MigrationLedgerMismatchError,
    SchemaAttestationMismatchError,
    SchemaDowngradeError,
    UnknownSchemaVersionError,
    UnsupportedMigrationShapeError,
)

__all__ = [
    "MIGRATIONS",
    "apply_migrations",
    "current_version",
    "latest_version",
    "mission_write_authority",
    "register_sqlite_functions",
]


def _utc_to_microseconds(value: object) -> int | None:
    """Return canonical UTC as integer microseconds, or ``None`` on invalid input."""
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    if parsed.tzinfo != UTC or parsed.isoformat().replace("+00:00", "Z") != value:
        return None
    delta = parsed - datetime(1970, 1, 1, tzinfo=UTC)
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


class _MissionWriteAuthority:
    """Connection-local state consulted by mission write-origin triggers."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.depth = 0
        self.owner_thread: int | None = None

    def authorized(self) -> int:
        return int(self.depth > 0 and self.owner_thread == threading.get_ident())


_mission_write_authorities: dict[int, tuple[sqlite3.Connection, _MissionWriteAuthority]] = {}


def _mission_write_authority_for(conn: sqlite3.Connection) -> _MissionWriteAuthority:
    key = id(conn)
    registered = _mission_write_authorities.get(key)
    if registered is None or registered[0] is not conn:
        authority = _MissionWriteAuthority()
        _mission_write_authorities[key] = (conn, authority)
        return authority
    return registered[1]


@contextlib.contextmanager
def mission_write_authority(conn: sqlite3.Connection) -> Iterator[None]:
    """Temporarily authorize sanctioned mission writes on this connection."""
    authority = _mission_write_authority_for(conn)
    with authority.lock:
        if authority.depth == 0:
            authority.owner_thread = threading.get_ident()
        authority.depth += 1
        try:
            yield
        finally:
            authority.depth -= 1
            if authority.depth == 0:
                authority.owner_thread = None


def register_sqlite_functions(conn: sqlite3.Connection) -> None:
    """Register deterministic functions required by schema constraints.

    Registration is connection-local. ``apply_migrations()`` calls this for
    every sanctioned connection, and the attestation scratch/replay
    connections do the same. Read-only verifiers must call this before
    running SQLite checks that can evaluate schema constraints. An
    unregistered external SQLite connection therefore fails closed when a
    trigger needs this function.
    """
    conn.create_function(
        "rtb_sha256",
        1,
        lambda value: hashlib.sha256(
            value.encode() if isinstance(value, str) else bytes(value)
        ).hexdigest(),
        deterministic=True,
    )
    conn.create_function(
        "rtb_utc_to_microseconds", 1, _utc_to_microseconds, deterministic=True,
    )
    authority = _mission_write_authority_for(conn)
    with authority.lock:
        authority.depth = 0
        authority.owner_thread = None
    conn.create_function(
        "rtb_mission_write_authorized", 0, authority.authorized, deterministic=False,
    )


_MIGRATION_001_INITIAL_SCHEMA = """
CREATE TABLE strategies (
    id INTEGER PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    magic_number INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    UNIQUE (strategy_id, version),
    UNIQUE (magic_number)
) STRICT;

CREATE TABLE backtests (
    id INTEGER PRIMARY KEY,
    run_hash TEXT NOT NULL UNIQUE,
    strategy_id TEXT NOT NULL,
    strategy_version INTEGER NOT NULL,
    magic_number INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    ingested_at_utc TEXT NOT NULL,
    total_net_profit REAL NOT NULL,
    gross_profit REAL NOT NULL,
    gross_loss REAL NOT NULL,
    profit_factor REAL,
    expected_payoff REAL,
    total_trades INTEGER NOT NULL,
    max_drawdown REAL,
    max_drawdown_percent REAL,
    FOREIGN KEY (strategy_id, strategy_version)
        REFERENCES strategies (strategy_id, version)
) STRICT;

CREATE TABLE deals (
    id INTEGER PRIMARY KEY,
    backtest_id INTEGER NOT NULL REFERENCES backtests (id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    time_utc TEXT NOT NULL,
    deal_ticket INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    type TEXT NOT NULL,
    direction TEXT,
    volume REAL NOT NULL,
    price REAL NOT NULL,
    order_ticket INTEGER,
    commission REAL NOT NULL,
    swap REAL NOT NULL,
    profit REAL NOT NULL,
    balance REAL,
    comment TEXT,
    UNIQUE (backtest_id, seq)
) STRICT;

CREATE TABLE baselines (
    id INTEGER PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    backtest_id INTEGER NOT NULL REFERENCES backtests (id),
    analytics_json TEXT NOT NULL,
    approved INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1)),
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE UNIQUE INDEX idx_baselines_one_active_per_strategy
    ON baselines (strategy_id) WHERE approved = 1;
"""

_MIGRATION_002_CAMPAIGNS = """
CREATE TABLE campaigns (
    id INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL UNIQUE,
    spec_json TEXT NOT NULL,
    limits_json TEXT NOT NULL,          -- all 6 limits required; repo validates presence
    train_start_utc TEXT NOT NULL, train_end_utc TEXT NOT NULL,
    validation_start_utc TEXT NOT NULL, validation_end_utc TEXT NOT NULL,
    oos_start_utc TEXT NOT NULL, oos_end_utc TEXT NOT NULL,   -- fixed at creation, shared
    state TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (state IN ('ACTIVE','CAMPAIGN_REJECTED','COMPLETED')),
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE candidates (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),
    candidate_id TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL DEFAULT 'IDEA'
        CHECK (state IN ('IDEA','GENERATED','COMPILED','SMOKE_TEST_PASSED','BACKTESTED',
                         'OPTIMIZED','OUT_OF_SAMPLE_PASSED','WALK_FORWARD_PASSED',
                         'SENSITIVITY_PASSED','MONTE_CARLO_PASSED','APPROVED_FOR_DEMO',
                         'CANDIDATE_REJECTED')),
    params_json TEXT NOT NULL,
    lineage_strategy_id TEXT,           -- joins strategies.strategy_id once registered
    generation INTEGER NOT NULL,
    optimization_passes INTEGER NOT NULL DEFAULT 0,
    parameter_count INTEGER NOT NULL,
    complexity_score REAL NOT NULL,
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE oos_results (              -- THE write-once table: one per campaign, ever
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL UNIQUE REFERENCES campaigns (id),
    candidate_id INTEGER NOT NULL REFERENCES candidates (id),
    backtest_id INTEGER REFERENCES backtests (id),
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    metrics_json TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE transition_log (           -- append-only audit
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),
    candidate_id INTEGER REFERENCES candidates (id),   -- NULL for campaign-level events
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    reason TEXT NOT NULL,               -- e.g. 'limit:max_candidates', 'oos:failed'
    occurred_at_utc TEXT NOT NULL
) STRICT;

-- Structural bind: CAMPAIGN_REJECTED is terminal at the DB layer, not
-- just in rtb.campaign.states -- blocks a raw UPDATE from reopening a
-- rejected campaign.
CREATE TRIGGER campaigns_no_reopen_after_rejected BEFORE UPDATE ON campaigns
WHEN OLD.state = 'CAMPAIGN_REJECTED' AND NEW.state <> 'CAMPAIGN_REJECTED'
BEGIN SELECT RAISE(ABORT, 'campaign is CAMPAIGN_REJECTED: cannot transition out of it'); END;

-- Judgment Day ROUND-2 FIX 3 (both judges CONFIRMED): the UPDATE guard
-- above does not stop `INSERT OR REPLACE INTO campaigns (...)` against
-- an existing campaign_id/id, which is DELETE+INSERT under the hood --
-- deleting the CAMPAIGN_REJECTED row first, then re-inserting it at any
-- state the caller likes. Repositories never delete a campaign row
-- (immutable by omission, append-only); this trigger blocks the DELETE
-- half specifically for CAMPAIGN_REJECTED rows, so REPLACE's own
-- statement-level RAISE(ABORT) backs out the whole statement (its
-- DELETE half included) and the rejected row survives untouched.
CREATE TRIGGER campaigns_no_delete_when_rejected BEFORE DELETE ON campaigns
WHEN OLD.state = 'CAMPAIGN_REJECTED'
BEGIN SELECT RAISE(ABORT, 'campaign is CAMPAIGN_REJECTED: cannot be deleted'); END;

CREATE TRIGGER oos_results_no_update BEFORE UPDATE ON oos_results
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER oos_results_no_delete BEFORE DELETE ON oos_results
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: DELETE forbidden'); END;

-- second insert already blocked by UNIQUE(campaign_id); explicit trigger adds a clear message
CREATE TRIGGER oos_results_one_per_campaign BEFORE INSERT ON oos_results
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: campaign OOS already recorded'); END;

CREATE TRIGGER candidates_no_insert_after_campaign_oos BEFORE INSERT ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT, 'campaign OOS closed: no new candidates'); END;

-- Judgment Day ROUND-2 FIX 1 (both judges CONFIRMED): the round-1
-- state-binding triggers below are BEFORE UPDATE only, so a raw
-- `INSERT INTO candidates (... state='OUT_OF_SAMPLE_PASSED' ...)` --
-- and `INSERT OR REPLACE`, which is DELETE+INSERT, so the re-insert
-- hits this same trigger -- could still fabricate a candidate that
-- starts life already passed/approved. `IDEA` is the only legitimate
-- initial candidate state (`CandidateRepository.create()`'s default);
-- every other state is reached only via `rtb.campaign.machine.transition()`
-- or `rtb.campaign.service.record_oos_result()`, both of which only
-- ever UPDATE an existing row, never INSERT one.
CREATE TRIGGER candidates_insert_must_be_initial_state BEFORE INSERT ON candidates
WHEN NEW.state <> 'IDEA'
BEGIN SELECT RAISE(ABORT, 'candidates must be created in IDEA state'); END;

-- Structural bind: NEW.state may only become a post-OOS state
-- (OUT_OF_SAMPLE_PASSED and every state after it in the chain) if a
-- passed=1 oos_results row already exists for THIS candidate AND THIS
-- candidate's own campaign (blocks a raw UPDATE from fabricating a pass
-- with no/failed OOS evaluation, from skipping straight to a LATER
-- post-OOS state to dodge the check entirely, and from being satisfied
-- by a passed=1 row recorded against a DIFFERENT campaign -- Judgment
-- Day ROUND-2 FIX 4, both judges CONFIRMED: the round-1 version of this
-- trigger only checked NEW.state = 'OUT_OF_SAMPLE_PASSED' and only
-- matched on candidate_id). The legitimate
-- rtb.campaign.service.record_oos_result() path inserts the passed=1
-- oos_results row FIRST, in the same transaction, before ever UPDATEing
-- candidate state -- so it (and every later machine.transition() call
-- advancing the SAME candidate through WALK_FORWARD_PASSED ->
-- SENSITIVITY_PASSED -> MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO,
-- validated against that SAME row) is unaffected.
CREATE TRIGGER candidates_oos_passed_requires_passed_result BEFORE UPDATE ON candidates
WHEN NEW.state IN ('OUT_OF_SAMPLE_PASSED', 'WALK_FORWARD_PASSED', 'SENSITIVITY_PASSED',
                    'MONTE_CARLO_PASSED', 'APPROVED_FOR_DEMO')
 AND NOT EXISTS (
     SELECT 1 FROM oos_results
     WHERE candidate_id = NEW.id AND campaign_id = NEW.campaign_id AND passed = 1
 )
BEGIN SELECT RAISE(ABORT,
    'candidate needs a same-campaign passed=1 oos_results row to enter a post-OOS state');
END;

CREATE TRIGGER candidates_freeze_after_campaign_oos BEFORE UPDATE ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = OLD.campaign_id)
 AND (NEW.params_json IS NOT OLD.params_json
      OR NEW.campaign_id IS NOT OLD.campaign_id
      OR NEW.candidate_id IS NOT OLD.candidate_id
      OR NEW.generation IS NOT OLD.generation
      OR NEW.optimization_passes IS NOT OLD.optimization_passes
      OR NEW.parameter_count IS NOT OLD.parameter_count
      OR NEW.complexity_score IS NOT OLD.complexity_score
      OR NEW.lineage_strategy_id IS NOT OLD.lineage_strategy_id
      OR NEW.created_at_utc IS NOT OLD.created_at_utc)
BEGIN SELECT RAISE(ABORT, 'campaign OOS closed: candidate logic is immutable'); END;

CREATE TRIGGER candidates_no_regression_after_own_oos BEFORE UPDATE OF state ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE candidate_id = OLD.id)
 AND NEW.state IN ('IDEA','GENERATED','COMPILED','SMOKE_TEST_PASSED','BACKTESTED','OPTIMIZED')
BEGIN SELECT RAISE(ABORT, 'candidate has recorded OOS result: pre-OOS states unreachable'); END;

CREATE TRIGGER transition_log_no_update BEFORE UPDATE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition_log is append-only'); END;

CREATE TRIGGER transition_log_no_delete BEFORE DELETE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition_log is append-only'); END;
"""

_MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD = """
-- Judgment Day residual hardening (change `phase-4b-resilience-hardening`,
-- WU-4, folded-in Phase 4 Judgment Day residual #1, Engram
-- `rtb-mt5/phase4-judgment-day`): migration 002's round-2 triggers close
-- every UPDATE/INSERT/INSERT-OR-REPLACE path that could fabricate a
-- candidate/campaign STATE once an `oos_results` row exists, but
-- `oos_results` itself had no INSERT-side check that the referenced
-- candidate actually belongs to the referenced campaign and is still
-- OPTIMIZED at insert time. Without this trigger, a raw 2-statement
-- sequence -- INSERT a passed=1 oos_results row for a candidate
-- belonging to a DIFFERENT campaign (or one that is not OPTIMIZED), then
-- UPDATE that candidate's state -- could still fabricate a pass, because
-- `candidates_oos_passed_requires_passed_result` only checks that SOME
-- passed=1 row exists for (candidate_id, campaign_id); it does not
-- constrain how that row got there. This trigger closes the fabrication
-- at its origin: the oos_results INSERT itself.
--
-- The legitimate path (`rtb.campaign.service.record_oos_result()`)
-- inserts the oos_results row FIRST, in the same transaction, BEFORE it
-- ever updates the candidate's state to a post-OOS value -- so at INSERT
-- time the candidate is still OPTIMIZED and this check passes exactly as
-- today. Ordering is unaffected; this only rejects the raw-SQL bypass.
CREATE TRIGGER oos_results_insert_requires_owned_optimized_candidate
BEFORE INSERT ON oos_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id
      AND campaign_id = NEW.campaign_id
      AND state = 'OPTIMIZED'
)
BEGIN
    SELECT RAISE(ABORT,
        'oos_results insert requires candidate owned by campaign, in OPTIMIZED state');
END;
"""

_MIGRATION_004_MONTE_CARLO_RESULTS = """
-- Phase 5 PR2 (change `phase-5-monte-carlo-robustness`): additive
-- persistence for `rtb.robustness.models.MonteCarloResult`, linked to
-- the candidate the Monte-Carlo gate evaluated. `candidate_id` is
-- UNIQUE -- the sanctioned write path
-- (`rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()`) inserts
-- at most one row per candidate, since it only runs once the candidate
-- leaves SENSITIVITY_PASSED. No new triggers on `candidates`,
-- `campaigns`, `oos_results`, or `transition_log` -- this migration
-- does not touch the OOS write-once invariant or any prior migration.
CREATE TABLE monte_carlo_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    backtest_id INTEGER REFERENCES backtests (id),
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    real_max_drawdown REAL NOT NULL,
    result_json TEXT NOT NULL,      -- rtb.robustness.models.MonteCarloResult.to_json()
    recorded_at_utc TEXT NOT NULL
) STRICT;
"""

_MIGRATION_005_WALK_FORWARD_RESULTS = """
-- change `campaign-walk-forward`: additive persistence for
-- `rtb.walkforward.models.WalkForwardResult`, linked to the candidate
-- the walk-forward gate evaluated. `candidate_id` is UNIQUE -- the
-- sanctioned write path
-- (`rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate()`)
-- inserts at most one row per candidate, since it only runs once the
-- candidate leaves OUT_OF_SAMPLE_PASSED. Fold windows and per-fold
-- metrics are stored as separate JSON columns (not one nested blob)
-- so each can be queried/inspected independently. No `backtest_id` FK
-- -- N fold backtests exist per row; the evidence is self-contained in
-- the JSON columns (design decision, "No backtest_id FK"). No new
-- triggers on `candidates`, `campaigns`, `oos_results`, or
-- `transition_log` -- this migration does not touch the OOS
-- write-once invariant or any prior migration, mirroring migration
-- 004's reasoning exactly.
CREATE TABLE walk_forward_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    fold_windows_json TEXT NOT NULL,    -- list of rtb.walkforward.models.FoldWindow.to_dict()
    fold_metrics_json TEXT NOT NULL,    -- list of rtb.walkforward.models.FoldResult.to_dict()
    profitable_fold_fraction REAL NOT NULL,
    max_fold_profit_share REAL NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL
) STRICT;
"""

_MIGRATION_006_SENSITIVITY_RESULTS = """
-- change `campaign-sensitivity` (Phase 5, FINAL slice): additive
-- persistence for `rtb.sensitivity.models.SensitivityResult`, linked to
-- the candidate the sensitivity gate evaluated. `candidate_id` is
-- UNIQUE -- the sanctioned write path
-- (`rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`) inserts
-- at most one row per candidate, since it only runs once the candidate
-- leaves WALK_FORWARD_PASSED. The base params this grid was bound to,
-- the grid points, and per-point metrics are stored as separate JSON
-- columns (not one nested blob) so each can be queried/inspected
-- independently, mirroring migration 005's shape. No `backtest_id` FK
-- -- N grid-point backtests exist per row; the evidence is
-- self-contained in the JSON columns. No new triggers on `candidates`,
-- `campaigns`, `oos_results`, or `transition_log` -- this migration does
-- not touch the OOS write-once invariant or any prior migration,
-- mirroring migrations 004/005's reasoning exactly.
CREATE TABLE sensitivity_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    base_params_json TEXT NOT NULL,     -- rtb.sensitivity.models.SensitivityResult.base_params
    grid_points_json TEXT NOT NULL,     -- list of rtb.sensitivity.models.GridPoint.to_dict()
    grid_metrics_json TEXT NOT NULL,    -- list of rtb.sensitivity.models.GridPointResult.to_dict()
    robust_point_fraction REAL NOT NULL,
    baseline_net_profit REAL NOT NULL,
    evaluation_from_utc TEXT NOT NULL,  -- the shared in-sample window every grid point ran over
    evaluation_to_utc TEXT NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL
) STRICT;
"""

_MIGRATION_007_APPROVED_PACKAGES = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression: SQLite
-- only accepts an arbitrary expression as RAISE()'s second argument since
-- 3.47.0, and this project's supported floor is >= 3.45 (see module
-- docstring above); a concatenated message makes CREATE TRIGGER a parse
-- error on the supported floor and migration 007 never applies.
CREATE TABLE approved_packages (        -- THE write-once table: one per candidate, ever
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    manifest_json TEXT NOT NULL,
    code_sha256 TEXT NOT NULL,
    package_sha256 TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER approved_packages_no_update BEFORE UPDATE ON approved_packages
BEGIN SELECT RAISE(ABORT, 'approved_packages is write-once: UPDATE forbidden'); END;

CREATE TRIGGER approved_packages_no_delete BEFORE DELETE ON approved_packages
BEGIN SELECT RAISE(ABORT, 'approved_packages is write-once: DELETE forbidden'); END;

-- second insert already blocked by UNIQUE(candidate_id); explicit trigger adds a clear message
CREATE TRIGGER approved_packages_one_per_candidate BEFORE INSERT ON approved_packages
WHEN EXISTS (SELECT 1 FROM approved_packages WHERE candidate_id = NEW.candidate_id)
BEGIN SELECT RAISE(ABORT,
    'approved_packages is write-once: candidate package already recorded'); END;

-- Judgment Day headline fix (change phase-6-approved-package-freezing):
-- the candidates-side lock (candidates_approved_for_demo_requires_package,
-- below) only checks that an approved_packages row EXISTS -- nothing on
-- the INSERT itself checked that the row is backed by the full upstream
-- evidence chain. Without this trigger a raw 2-statement sequence --
-- INSERT a bogus approved_packages row for a candidate, then UPDATE that
-- candidate's state to APPROVED_FOR_DEMO -- would still satisfy the
-- candidates-side lock and reach APPROVED_FOR_DEMO while skipping
-- walk-forward/sensitivity/Monte-Carlo evidence entirely (MONTE_CARLO_
-- PASSED is not itself structurally bound to that evidence -- only
-- OUT_OF_SAMPLE_PASSED is, via candidates_oos_passed_requires_passed_
-- result). This trigger closes that INSERT-side bypass at its origin,
-- modeled on migration 003's
-- oos_results_insert_requires_owned_optimized_candidate: it requires a
-- passed=1 oos_results row bound to BOTH NEW.candidate_id AND that
-- candidate's own campaign_id (matching
-- rtb.campaign.approval_gate._validate_approval_evidence()'s own
-- binding), a passed=1 walk_forward_results row, a passed=1
-- sensitivity_results row, and a passed=1 monte_carlo_results row, all
-- for NEW.candidate_id.
--
-- DEVIATION NOTE (task 6.3): an EARLIER insert-side design considered
-- here, approved_packages_insert_requires_approved_candidate (requiring
-- the candidate to already be APPROVED_FOR_DEMO at INSERT time), was
-- DROPPED -- it would deadlock the freeze gate's own insert-before-update
-- ordering below (the package row must exist BEFORE the candidate
-- reaches APPROVED_FOR_DEMO, so a guard demanding APPROVED_FOR_DEMO at
-- insert time could never be satisfied by the legitimate gate at all).
-- approved_packages_insert_requires_full_evidence is the correct
-- insert-side guard: it requires the EVIDENCE the legitimate gate's own
-- missing-evidence guard already requires to exist before insert(), not
-- a target state the gate cannot have reached yet. Do not re-introduce
-- the deadlocking APPROVED_FOR_DEMO-at-insert shape.
CREATE TRIGGER approved_packages_insert_requires_full_evidence
BEFORE INSERT ON approved_packages
WHEN NOT EXISTS (
    SELECT 1 FROM oos_results
    WHERE candidate_id = NEW.candidate_id
      AND campaign_id = (SELECT campaign_id FROM candidates WHERE id = NEW.candidate_id)
      AND passed = 1
) OR NOT EXISTS (
    SELECT 1 FROM walk_forward_results WHERE candidate_id = NEW.candidate_id AND passed = 1
) OR NOT EXISTS (
    SELECT 1 FROM sensitivity_results WHERE candidate_id = NEW.candidate_id AND passed = 1
) OR NOT EXISTS (
    SELECT 1 FROM monte_carlo_results WHERE candidate_id = NEW.candidate_id AND passed = 1
)
BEGIN SELECT RAISE(ABORT,
    'approved_packages insert requires passed oos/walk_forward/sensitivity/monte_carlo evidence');
END;

-- Write-once hardening (change phase-6-approved-package-freezing): the
-- three Phase-5 robustness-evidence tables had no UPDATE/DELETE-blocking
-- triggers of their own -- only UNIQUE(candidate_id) plus repository-
-- layer immutable-by-omission. The freeze gate reads all four evidence
-- rows fresh, OUTSIDE its own transaction, and TRUSTS presence + passed=1
-- (spec "Freeze Trusts Guarded Evidence Rows"); without these triggers a
-- racing raw UPDATE/DELETE against the SAME rows between that read and
-- the gate's later atomic write could still slip through a stale pass.
-- Making the three tables structurally write-once, exactly like
-- oos_results, closes that TOCTOU window at the database layer.
CREATE TRIGGER monte_carlo_results_no_update BEFORE UPDATE ON monte_carlo_results
BEGIN SELECT RAISE(ABORT, 'monte_carlo_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER monte_carlo_results_no_delete BEFORE DELETE ON monte_carlo_results
BEGIN SELECT RAISE(ABORT, 'monte_carlo_results is write-once: DELETE forbidden'); END;

CREATE TRIGGER walk_forward_results_no_update BEFORE UPDATE ON walk_forward_results
BEGIN SELECT RAISE(ABORT, 'walk_forward_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER walk_forward_results_no_delete BEFORE DELETE ON walk_forward_results
BEGIN SELECT RAISE(ABORT, 'walk_forward_results is write-once: DELETE forbidden'); END;

CREATE TRIGGER sensitivity_results_no_update BEFORE UPDATE ON sensitivity_results
BEGIN SELECT RAISE(ABORT, 'sensitivity_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER sensitivity_results_no_delete BEFORE DELETE ON sensitivity_results
BEGIN SELECT RAISE(ABORT, 'sensitivity_results is write-once: DELETE forbidden'); END;

-- THE LOAD-BEARING STRUCTURAL LOCK: mirrors migration-002's
-- candidates_oos_passed_requires_passed_result exactly in style. A
-- candidate may only enter APPROVED_FOR_DEMO if an approved_packages row
-- already exists for it -- the freeze gate (rtb.campaign.approval_gate)
-- satisfies this by inserting the approved_packages row FIRST, in the
-- same transaction, before ever UPDATEing candidate state (mirrors
-- record_oos_result()'s insert-before-update discipline for oos_results
-- exactly). A raw UPDATE candidates SET state='APPROVED_FOR_DEMO' with no
-- prior approved_packages row is refused here, independent of and in
-- addition to rtb.campaign.machine.transition()'s own unconditional
-- refusal to write this state at all.
CREATE TRIGGER candidates_approved_for_demo_requires_package BEFORE UPDATE ON candidates
WHEN NEW.state = 'APPROVED_FOR_DEMO'
 AND NOT EXISTS (SELECT 1 FROM approved_packages WHERE candidate_id = NEW.id)
BEGIN SELECT RAISE(ABORT,
    'candidate needs an approved_packages row to enter APPROVED_FOR_DEMO'); END;
"""

_MIGRATION_008_ROBUSTNESS_CHAIN_LOCK = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression: SQLite
-- only accepts an arbitrary expression as RAISE()'s second argument since
-- 3.47.0, and this project's supported floor is >= 3.45 (see module
-- docstring above); a concatenated message makes CREATE TRIGGER a parse
-- error on the supported floor.
--
-- Change `state-machine-structural-hardening`: closes the LAST structural
-- gap in the robustness chain -- migration 002's
-- candidates_oos_passed_requires_passed_result already binds
-- WALK_FORWARD_PASSED/SENSITIVITY_PASSED/MONTE_CARLO_PASSED/
-- APPROVED_FOR_DEMO to a same-campaign passed=1 oos_results row, and
-- migration 007's candidates_approved_for_demo_requires_package binds
-- APPROVED_FOR_DEMO to an approved_packages row -- but nothing before this
-- migration bound WALK_FORWARD_PASSED to a passed=1 walk_forward_results
-- row, SENSITIVITY_PASSED to a passed=1 sensitivity_results row, or
-- MONTE_CARLO_PASSED to a passed=1 monte_carlo_results row (a raw UPDATE
-- straight to any of the three PASSED states, with no evidence row at
-- all, previously only tripped the OOS-lock trigger, which only requires
-- the FAR-upstream oos_results row). Nor did anything before this
-- migration check, on the evidence-table INSERT side, that the candidate
-- was actually AT its evidence's own required prior state (mirroring
-- migration 003's oos_results_insert_requires_owned_optimized_candidate)
-- -- a raw INSERT of a walk_forward_results/sensitivity_results/
-- monte_carlo_results row for a wrongly-staged candidate could otherwise
-- backfill fabricated evidence ahead of a later raw UPDATE. The six
-- triggers below close both directions for all three robustness targets,
-- exactly mirroring the OOS lock's own INSERT-origin (migration 003) and
-- UPDATE-evidence (migration 002/007) shape. `CANDIDATE_REJECTED` is
-- deliberately left unguarded by the UPDATE-side triggers -- it is
-- reachable with zero evidence, by design, from any of these gates' own
-- fail paths.
--
-- The legitimate gate path
-- (`rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate()`,
-- `rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`,
-- `rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()`) inserts its
-- own evidence row FIRST, in the same transaction, while the candidate is
-- still at its exact prior state -- BEFORE ever UPDATEing candidate state
-- (change `state-machine-structural-hardening`'s gate-reorder half,
-- mirroring `record_oos_result()`'s and the freeze gate's own
-- insert-before-update discipline) -- so both the INSERT-origin trigger
-- and the UPDATE-evidence trigger below are satisfied by every legitimate
-- call, with no deadlock: the evidence row already exists (same-
-- transaction visibility) by the time the candidate UPDATE runs.

CREATE TRIGGER walk_forward_results_insert_requires_oos_passed_candidate
BEFORE INSERT ON walk_forward_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates WHERE id = NEW.candidate_id AND state = 'OUT_OF_SAMPLE_PASSED'
)
BEGIN SELECT RAISE(ABORT,
    'walk_forward_results insert requires candidate in OUT_OF_SAMPLE_PASSED state'); END;

CREATE TRIGGER sensitivity_results_insert_requires_walk_forward_passed_candidate
BEFORE INSERT ON sensitivity_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates WHERE id = NEW.candidate_id AND state = 'WALK_FORWARD_PASSED'
)
BEGIN SELECT RAISE(ABORT,
    'sensitivity_results insert requires candidate in WALK_FORWARD_PASSED state'); END;

CREATE TRIGGER monte_carlo_results_insert_requires_sensitivity_passed_candidate
BEFORE INSERT ON monte_carlo_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates WHERE id = NEW.candidate_id AND state = 'SENSITIVITY_PASSED'
)
BEGIN SELECT RAISE(ABORT,
    'monte_carlo_results insert requires candidate in SENSITIVITY_PASSED state'); END;

CREATE TRIGGER candidates_walk_forward_passed_requires_passed_result BEFORE UPDATE ON candidates
WHEN NEW.state = 'WALK_FORWARD_PASSED'
 AND NOT EXISTS (SELECT 1 FROM walk_forward_results WHERE candidate_id = NEW.id AND passed = 1)
BEGIN SELECT RAISE(ABORT,
    'candidate needs a passed=1 walk_forward_results row to enter WALK_FORWARD_PASSED'); END;

CREATE TRIGGER candidates_sensitivity_passed_requires_passed_result BEFORE UPDATE ON candidates
WHEN NEW.state = 'SENSITIVITY_PASSED'
 AND NOT EXISTS (SELECT 1 FROM sensitivity_results WHERE candidate_id = NEW.id AND passed = 1)
BEGIN SELECT RAISE(ABORT,
    'candidate needs a passed=1 sensitivity_results row to enter SENSITIVITY_PASSED'); END;

CREATE TRIGGER candidates_monte_carlo_passed_requires_passed_result BEFORE UPDATE ON candidates
WHEN NEW.state = 'MONTE_CARLO_PASSED'
 AND NOT EXISTS (SELECT 1 FROM monte_carlo_results WHERE candidate_id = NEW.id AND passed = 1)
BEGIN SELECT RAISE(ABORT,
    'candidate needs a passed=1 monte_carlo_results row to enter MONTE_CARLO_PASSED'); END;

-- Full-review residual (all three reviewers CONFIRMED, WARNING): the six
-- triggers above make the chain airtight against every SINGLE-statement raw
-- UPDATE/INSERT, but two pre-existing gaps let an attacker-controlled
-- connection with `PRAGMA recursive_triggers = OFF` still launder evidence:
--   (i)  the three evidence tables had no `*_one_per_candidate` BEFORE
--        INSERT trigger (only UNIQUE(candidate_id) + migration-007's
--        BEFORE DELETE `*_no_delete`). Under a foreign connection with
--        recursive_triggers OFF, `INSERT OR REPLACE` deletes the existing
--        passed=0 row WITHOUT firing that BEFORE DELETE trigger, then
--        re-inserts it as passed=1. A BEFORE INSERT one-per-candidate
--        trigger fires on REPLACE's insert half regardless of the
--        recursive_triggers setting, so its RAISE(ABORT) backs out the
--        whole statement -- exactly the `oos_results_one_per_campaign` /
--        `campaigns_no_reopen_after_rejected` fix pattern.
--   (ii) `CANDIDATE_REJECTED` was terminal only in rtb.campaign.states,
--        not at the DB layer (no analogue of
--        `campaigns_no_reopen_after_rejected`), so a raw UPDATE could move
--        a rejected candidate back to an earlier PASSED state its own
--        genuine passed=1 evidence still satisfies. Combined with (i) that
--        completed a forge. The trigger below makes CANDIDATE_REJECTED
--        structurally terminal for candidates too.
-- No legitimate path re-inserts an evidence row (each gate inserts exactly
-- once, per its fresh prior-state guard + UNIQUE(candidate_id)) or reopens
-- a rejected candidate (the gates only ever transition INTO
-- CANDIDATE_REJECTED), so both are pure no-ops on the sanctioned path.
CREATE TRIGGER walk_forward_results_one_per_candidate BEFORE INSERT ON walk_forward_results
WHEN EXISTS (SELECT 1 FROM walk_forward_results WHERE candidate_id = NEW.candidate_id)
BEGIN SELECT RAISE(ABORT, 'walk_forward_results is write-once: candidate already has a row'); END;

CREATE TRIGGER sensitivity_results_one_per_candidate BEFORE INSERT ON sensitivity_results
WHEN EXISTS (SELECT 1 FROM sensitivity_results WHERE candidate_id = NEW.candidate_id)
BEGIN SELECT RAISE(ABORT, 'sensitivity_results is write-once: candidate already has a row'); END;

CREATE TRIGGER monte_carlo_results_one_per_candidate BEFORE INSERT ON monte_carlo_results
WHEN EXISTS (SELECT 1 FROM monte_carlo_results WHERE candidate_id = NEW.candidate_id)
BEGIN SELECT RAISE(ABORT, 'monte_carlo_results is write-once: candidate already has a row'); END;

CREATE TRIGGER candidates_no_reopen_after_rejected BEFORE UPDATE ON candidates
WHEN OLD.state = 'CANDIDATE_REJECTED' AND NEW.state <> 'CANDIDATE_REJECTED'
BEGIN SELECT RAISE(ABORT, 'candidate is CANDIDATE_REJECTED: cannot transition out of it'); END;
"""

# MAINTENANCE NOTE (C9, `jd-fix-round-8`): a Python-level comment, kept
# OUTSIDE the golden-hash-pinned SQL string below on purpose (the string
# itself is byte-identical to `_MIGRATION_009_GOLDEN_SHA256` in
# `test_storage_schema_migration_009.py`; editing it would be an
# unrelated golden-hash break, not a comment-only change). `rtb.audit.
# identity.AUDIT_HASH_SCHEMA_VERSION` is a separate Python constant
# (currently 9) bound to this exact `audit_results` table shape,
# deliberately decoupled from this module's own `latest_version()` --
# see that constant's own docstring. Any FUTURE migration that ALTERS
# `audit_results` (adds/removes/renames a column that changes what
# `compute_audit_hash()`'s payload logically represents) MUST bump
# `AUDIT_HASH_SCHEMA_VERSION` in identity.py too -- flagged here, at the
# edit site, since this schema module has no way to enforce that itself.
_MIGRATION_009_AUDIT_RESULTS = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression: SQLite
-- only accepts an arbitrary expression as RAISE()'s second argument since
-- 3.47.0, and this project's supported floor is >= 3.45 (see module
-- docstring above); a concatenated message makes CREATE TRIGGER a parse
-- error on the supported floor.
--
-- Change `phase-7-audit-tooling` (Phase 7): additive persistence for
-- on-demand demo/real audit results, linked to the frozen
-- `approved_packages` row the audit was run against. Multiple audits per
-- package are allowed (no one-per-package trigger, unlike
-- `approved_packages` itself) -- a user may re-audit the same approved
-- package as many times as they like; `audit_hash` (UNIQUE) is the
-- idempotency key `rtb.storage.audits.AuditResultRepository.record()`
-- looks up FIRST, so an identical re-audit (same package/terminal/
-- account/window/threshold-config/deal-history) returns the existing
-- row instead of inserting a duplicate.
--
-- `blocked_reason`/`comparison_json` encode the verdict taxonomy (design
-- decision "Verdict taxonomy", spec `audit-verdict`): `blocked_reason`
-- is set if and only if `verdict = 'BLOCKED'`; `comparison_json` is
-- REQUIRED for PASS/FAIL (the comparison ran and produced a payload) but
-- MAY be NULL for BLOCKED (some BLOCKED paths -- e.g. no active
-- baseline, adapter failure, approved package not found -- never reach a
-- computed comparison at all).
CREATE TABLE audit_results (
    id INTEGER PRIMARY KEY,
    approved_package_id INTEGER NOT NULL REFERENCES approved_packages (id),
    audit_hash TEXT NOT NULL UNIQUE,
    deals_sha256 TEXT NOT NULL,
    terminal_id TEXT NOT NULL,
    account_login INTEGER NOT NULL,
    account_kind TEXT NOT NULL CHECK (account_kind IN ('demo', 'real')),
    window_start_utc TEXT NOT NULL,
    window_end_utc TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('PASS', 'FAIL', 'BLOCKED')),
    blocked_reason TEXT CHECK ((verdict = 'BLOCKED') = (blocked_reason IS NOT NULL)),
    comparison_json TEXT CHECK (verdict = 'BLOCKED' OR comparison_json IS NOT NULL),
    threshold_config_json TEXT NOT NULL,
    deal_count INTEGER NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER audit_results_no_update BEFORE UPDATE ON audit_results
BEGIN SELECT RAISE(ABORT, 'audit_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER audit_results_no_delete BEFORE DELETE ON audit_results
BEGIN SELECT RAISE(ABORT, 'audit_results is write-once: DELETE forbidden'); END;

-- Migration-008 lesson applied from the start (mirrors
-- `walk_forward_results_one_per_candidate`/`sensitivity_results_
-- one_per_candidate`/`monte_carlo_results_one_per_candidate`): a bare
-- `UNIQUE(audit_hash)` column constraint does NOT stop `INSERT OR
-- REPLACE` from overwriting an existing row that collides on
-- `audit_hash` -- REPLACE resolves the conflict with its own internal
-- DELETE, which does NOT fire the `BEFORE DELETE` trigger above under a
-- foreign connection with `PRAGMA recursive_triggers = OFF`. A BEFORE
-- INSERT one-per-hash guard fires on REPLACE's insert half regardless
-- of that pragma, so its RAISE(ABORT) backs out the whole statement,
-- keeping the original row untouched. The legitimate write path
-- (`AuditResultRepository.record()`) never re-inserts a hash it already
-- looked up via `get_by_hash()` first, so this is a pure no-op there.
CREATE TRIGGER audit_results_one_per_hash BEFORE INSERT ON audit_results
WHEN EXISTS (SELECT 1 FROM audit_results WHERE audit_hash = NEW.audit_hash)
BEGIN SELECT RAISE(ABORT, 'audit_results is write-once: audit_hash already recorded'); END;

-- Full-review residual (bugfix, `jd-fix-round-1`, FIX-2): the guard
-- above only matches `NEW.audit_hash` -- it does NOT stop an `INSERT OR
-- REPLACE` that supplies a FRESH `audit_hash` together with an
-- EXISTING `id`. That statement resolves its PRIMARY KEY conflict via
-- REPLACE's own internal DELETE, which, exactly like the `audit_hash`
-- case above, does NOT fire the `BEFORE DELETE` `audit_results_no_delete`
-- trigger under a foreign connection with `PRAGMA recursive_triggers =
-- OFF` -- destroying and replacing a committed row (e.g. silently
-- rewriting a recorded FAIL into a PASS) while leaving `audit_hash`
-- uniqueness untouched. A BEFORE INSERT guard keyed on `NEW.id` instead
-- fires on REPLACE's insert half regardless of that pragma, closing
-- this second rowid-keyed bypass the same way. No legitimate insert
-- ever supplies an existing `id` (every column is `INTEGER PRIMARY KEY`
-- -- SQLite always assigns a fresh rowid when the column is omitted),
-- so this is a pure no-op on the sanctioned write path.
CREATE TRIGGER audit_results_one_per_id BEFORE INSERT ON audit_results
WHEN NEW.id IS NOT NULL AND EXISTS (SELECT 1 FROM audit_results WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'audit_results is write-once: id already recorded'); END;
"""

_MIGRATION_010_OPTIMIZATION_RESULTS = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression: SQLite
-- only accepts an arbitrary expression as RAISE()'s second argument since
-- 3.47.0, and this project's supported floor is >= 3.45 (see module
-- docstring above); a concatenated message makes CREATE TRIGGER a parse
-- error on the supported floor.
--
-- Change `phase-9b-candidate-optimization` (Phase 9b): additive
-- persistence for `rtb.optimization.models.OptimizationResult` (the
-- in-sample cross-product optimization engine's output), linked to the
-- candidate `rtb.campaign.optimization_gate.evaluate_optimization_gate()`
-- evaluated. UNLIKE every prior Phase-5 robustness-evidence table
-- (`monte_carlo_results`/`walk_forward_results`/`sensitivity_results`,
-- each `UNIQUE(candidate_id)`), this table is deliberately MULTI-PASS:
-- `OPTIMIZED -> OPTIMIZED` is a legitimate self-loop edge
-- (`rtb.campaign.states.CANDIDATE_TRANSITIONS`), bounded by
-- `CampaignLimits.max_optimization_passes`, not a one-shot gate --
-- `UNIQUE(candidate_id, pass_number)` is the constraint instead of a
-- bare `UNIQUE(candidate_id)`.
CREATE TABLE optimization_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates (id),
    pass_number INTEGER NOT NULL CHECK (pass_number >= 1),
    base_params_json TEXT NOT NULL,     -- rtb.optimization.models.OptimizationResult.base_params
    grid_points_json TEXT NOT NULL,     -- list of OptimizationGridPoint.to_dict()
    grid_metrics_json TEXT NOT NULL,    -- list of OptimizationPointResult.to_dict()
    scores_json TEXT NOT NULL,          -- list of float|null, parallel to grid_metrics_json
    objective_name TEXT NOT NULL,
    best_index INTEGER NOT NULL,
    best_params_json TEXT NOT NULL,
    best_score REAL NOT NULL,
    evaluation_from_utc TEXT NOT NULL,  -- the in-sample window every grid point ran over
    evaluation_to_utc TEXT NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE (candidate_id, pass_number)
) STRICT;

CREATE TRIGGER optimization_results_no_update BEFORE UPDATE ON optimization_results
BEGIN SELECT RAISE(ABORT, 'optimization_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER optimization_results_no_delete BEFORE DELETE ON optimization_results
BEGIN SELECT RAISE(ABORT, 'optimization_results is write-once: DELETE forbidden'); END;

-- Insert-origin guard (mirrors migration-008's own insert-origin
-- triggers): the referenced candidate must be BACKTESTED (the first
-- pass) or OPTIMIZED (a later self-loop pass) at insert time -- a raw
-- INSERT for a wrongly-staged candidate is refused here, independent of
-- and in addition to the gate's own fresh-state guard.
CREATE TRIGGER optimization_results_insert_requires_backtested_or_optimized_candidate
BEFORE INSERT ON optimization_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id AND state IN ('BACKTESTED', 'OPTIMIZED')
)
BEGIN SELECT RAISE(ABORT,
    'optimization_results insert requires candidate in BACKTESTED or OPTIMIZED state'); END;

-- Migration-008/009 REPLACE-guard lesson applied from the start: a bare
-- UNIQUE(candidate_id, pass_number) column constraint does NOT stop
-- `INSERT OR REPLACE` from overwriting an existing row for the SAME
-- (candidate_id, pass_number) pair -- REPLACE resolves the conflict with
-- its own internal DELETE, which does NOT fire the BEFORE DELETE trigger
-- above under a foreign connection with `PRAGMA recursive_triggers =
-- OFF`. A BEFORE INSERT one-per-pass guard fires on REPLACE's insert
-- half regardless of that pragma, closing the bypass. A genuinely NEW
-- pass_number for the same candidate is unaffected -- multi-pass stays
-- possible, only re-recording an EXISTING pass is refused.
CREATE TRIGGER optimization_results_one_per_pass BEFORE INSERT ON optimization_results
WHEN EXISTS (
    SELECT 1 FROM optimization_results
    WHERE candidate_id = NEW.candidate_id AND pass_number = NEW.pass_number
)
BEGIN SELECT RAISE(ABORT,
    'optimization_results is write-once per pass: candidate pass already recorded'); END;

-- THE LOAD-BEARING STRUCTURAL LOCK: mirrors migration-008's
-- candidates_walk_forward_passed_requires_passed_result exactly in
-- style. A candidate may only enter OPTIMIZED if a passed=1
-- optimization_results row already exists for it -- the optimization
-- gate (rtb.campaign.optimization_gate.evaluate_optimization_gate())
-- satisfies this by inserting the optimization_results row FIRST, in the
-- same transaction, before ever UPDATEing candidate state (mirrors every
-- other gate's insert-before-update discipline exactly). A raw UPDATE
-- candidates SET state='OPTIMIZED' with no prior passed=1
-- optimization_results row is refused here, independent of and in
-- addition to rtb.campaign.machine.transition()'s own unconditional
-- refusal to write this state at all (guard 2.9).
CREATE TRIGGER candidates_optimized_requires_passed_result BEFORE UPDATE ON candidates
WHEN NEW.state = 'OPTIMIZED'
 AND NOT EXISTS (SELECT 1 FROM optimization_results WHERE candidate_id = NEW.id AND passed = 1)
BEGIN SELECT RAISE(ABORT,
    'candidate needs a passed=1 optimization_results row to enter OPTIMIZED'); END;
"""

_MIGRATION_011_STATE_INTEGRITY_HARDENING = """
-- Phase 4 multi-agent Judgment Day hardening (folds findings F3, F4, F5,
-- F5b). Additive on top of migrations 001-010; modifies no prior migration
-- script. Closes DB-layer defense-in-depth gaps around campaign/candidate
-- state integrity that the row-existence OOS write-once lock did not itself
-- cover. The four OOS write-once layers are unchanged and remain intact.

-- F3: an oos_results row may only be inserted while its campaign is ACTIVE.
-- Migration 003 already binds the candidate to the campaign and to OPTIMIZED
-- at insert time, but never checked campaigns.state -- so a raw INSERT (or a
-- record_oos_result() call racing a concurrent campaign rejection working
-- from a stale in-memory snapshot) could record a passed OOS against an
-- already-CAMPAIGN_REJECTED campaign. The legitimate record_oos_result()
-- path inserts the row FIRST, while the campaign is still ACTIVE (guard 1),
-- before it ever rejects the campaign -- so this check passes exactly as
-- before for the sanctioned path; it only rejects the stale/raw case.
CREATE TRIGGER oos_results_insert_requires_active_campaign
BEFORE INSERT ON oos_results
WHEN NOT EXISTS (
    SELECT 1 FROM campaigns WHERE id = NEW.campaign_id AND state = 'ACTIVE'
)
BEGIN
    SELECT RAISE(ABORT, 'oos_results insert requires the referenced campaign to be ACTIVE');
END;

-- F4: a candidate's campaign ownership is immutable. No sanctioned path ever
-- re-parents a candidate (the repositories expose no campaign_id UPDATE;
-- machine.transition()/record_oos_result() only ever write `state`). Migration
-- 002's candidates_freeze_after_campaign_oos blocks campaign_id changes only
-- AFTER an oos_results row exists for the OLD campaign; before any OOS row
-- exists, a raw UPDATE could re-parent an OPTIMIZED candidate into another
-- campaign and seed a fabricated first-look. This makes campaign_id immutable
-- unconditionally. Ordinary state UPDATEs keep campaign_id unchanged, so this
-- never fires for them.
CREATE TRIGGER candidates_campaign_id_immutable
BEFORE UPDATE ON candidates
WHEN NEW.campaign_id IS NOT OLD.campaign_id
BEGIN
    SELECT RAISE(ABORT, 'candidate campaign ownership is immutable');
END;

-- F4 (completion, scoped re-judgment): campaign_id immutability on UPDATE is
-- not enough under a raw sqlite3.connect() (foreign_keys OFF): a DELETE+INSERT
-- or INSERT OR REPLACE that REUSES a candidate's rowid would inherit the
-- surviving optimization_results evidence row and re-parent the candidate into
-- another campaign. Make `candidates` append-only, mirroring oos_results /
-- transition_log: block DELETE outright, and block re-inserting an existing
-- identity (fires BEFORE INSERT while the old row is still present, so it also
-- stops the INSERT-half of INSERT OR REPLACE independently of recursive_triggers).
-- No sanctioned path ever deletes or re-inserts a candidate (verified: zero
-- `DELETE FROM candidates` in src/tests; the repository is create-only).
CREATE TRIGGER candidates_no_delete
BEFORE DELETE ON candidates
BEGIN
    SELECT RAISE(ABORT, 'candidates are append-only: DELETE forbidden');
END;

CREATE TRIGGER candidates_no_reinsert_existing
BEFORE INSERT ON candidates
WHEN EXISTS (SELECT 1 FROM candidates WHERE id = NEW.id OR candidate_id = NEW.candidate_id)
BEGIN
    SELECT RAISE(ABORT, 'candidates are append-only: a row with this identity already exists');
END;

-- F5: campaigns are append-only; a row identity may never be re-inserted.
-- Migration 002's campaigns_no_delete_when_rejected blocks the DELETE half of
-- INSERT OR REPLACE only when recursive_triggers is ON (db.connect() sets it,
-- but a raw sqlite3.connect() defaults it OFF, letting REPLACE silently
-- reopen a CAMPAIGN_REJECTED row). This BEFORE INSERT guard fires while the
-- old row still exists, before REPLACE's conflict-resolution DELETE, so it is
-- independent of recursive_triggers. Legitimate creates use a fresh
-- id/campaign_id and never match.
CREATE TRIGGER campaigns_no_reinsert_existing
BEFORE INSERT ON campaigns
WHEN EXISTS (SELECT 1 FROM campaigns WHERE campaign_id = NEW.campaign_id OR id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'campaigns are append-only: a row with this identity already exists');
END;

-- F5b: COMPLETED is terminal at the DB layer, mirroring the existing
-- CAMPAIGN_REJECTED no-reopen/no-delete guards (migration 002). Previously
-- only CAMPAIGN_REJECTED was protected; a COMPLETED campaign could be reopened
-- or deleted by raw SQL with no DB-layer resistance.
CREATE TRIGGER campaigns_no_reopen_after_completed
BEFORE UPDATE ON campaigns
WHEN OLD.state = 'COMPLETED' AND NEW.state <> 'COMPLETED'
BEGIN
    SELECT RAISE(ABORT, 'campaign is COMPLETED: cannot transition out of it');
END;

CREATE TRIGGER campaigns_no_delete_when_completed
BEFORE DELETE ON campaigns
WHEN OLD.state = 'COMPLETED'
BEGIN
    SELECT RAISE(ABORT, 'campaign is COMPLETED: cannot be deleted');
END;
"""

_MIGRATION_012_IDENTITY_IMMUTABILITY_HARDENING = """
-- Phase 4 JD R2 hardening (findings G1, G4). Additive on top of migrations
-- 001-011; modifies no prior migration. Completes the append-only guarantee:
-- migration 011 blocked DELETE and re-INSERT of an existing identity, but the
-- identity COLUMNS themselves (candidates.id/candidate_id, campaigns.id/
-- campaign_id) remained mutable via raw UPDATE, and an ACTIVE campaign was
-- still deletable -- leaving raw-SQL/foreign_keys=OFF paths to recycle an
-- identity (move a rowid away, orphan its evidence, re-adopt it). These make
-- the identity columns immutable and campaigns fully no-delete, and add the
-- DB-level campaign-ACTIVE precondition for advancing a candidate's state
-- (G4) that migration 011 added for oos_results inserts (F3) but not for
-- ordinary candidate transitions. No sanctioned path ever mutates an identity
-- column, deletes a campaign, or advances a candidate while its campaign is
-- not ACTIVE (verified). CANDIDATE_REJECTED stays reachable at any time by
-- design.
CREATE TRIGGER candidates_id_immutable
BEFORE UPDATE ON candidates
WHEN NEW.id IS NOT OLD.id
BEGIN SELECT RAISE(ABORT, 'candidate id is immutable'); END;

CREATE TRIGGER candidates_candidate_id_immutable
BEFORE UPDATE ON candidates
WHEN NEW.candidate_id IS NOT OLD.candidate_id
BEGIN SELECT RAISE(ABORT, 'candidate candidate_id is immutable'); END;

CREATE TRIGGER campaigns_id_immutable
BEFORE UPDATE ON campaigns
WHEN NEW.id IS NOT OLD.id
BEGIN SELECT RAISE(ABORT, 'campaign id is immutable'); END;

CREATE TRIGGER campaigns_campaign_id_immutable
BEFORE UPDATE ON campaigns
WHEN NEW.campaign_id IS NOT OLD.campaign_id
BEGIN SELECT RAISE(ABORT, 'campaign campaign_id is immutable'); END;

CREATE TRIGGER campaigns_no_delete
BEFORE DELETE ON campaigns
BEGIN SELECT RAISE(ABORT, 'campaigns are append-only: DELETE forbidden'); END;

CREATE TRIGGER candidates_state_change_requires_active_campaign
BEFORE UPDATE OF state ON candidates
WHEN NEW.state <> OLD.state
  AND NEW.state <> 'CANDIDATE_REJECTED'
  AND NOT EXISTS (SELECT 1 FROM campaigns WHERE id = NEW.campaign_id AND state = 'ACTIVE')
BEGIN SELECT RAISE(ABORT, 'candidate state may advance only while its campaign is ACTIVE'); END;
"""

_MIGRATION_013_CAMPAIGN_ROBUSTNESS_CONFIGS = """
-- Judgment Day round-1 "Residual A" closure (`fix/phase-5-jd-r1`, package
-- `rtb.campaign.robustness_config_store`): additive on top of migrations
-- 001-012; modifies no prior migration. Before this migration, a robustness
-- gate's caller-supplied `config` (a `WalkForwardConfig`/`SensitivityConfig`/
-- `MonteCarloConfig`) had no persisted campaign-level canonical value to bind
-- to -- `rtb.orchestrator.models.PipelineConfigs` was purely in-memory, so a
-- caller could pass an inflated `MonteCarloConfig.per_trade_cost`/
-- `slippage_max` (deepening every simulated path, inflating `dd_p90`) and
-- still satisfy `real_max_drawdown <= dd_p90` for a candidate whose real
-- drawdown was genuinely too deep. This table persists exactly ONE write-once
-- row per campaign, holding all four robustness configs' canonical JSON
-- (`walk_forward_json`/`sensitivity_json`/`monte_carlo_json`/
-- `optimization_json`) -- `rtb.orchestrator.driver.run_candidate_pipeline()`
-- persists it once, idempotently, BEFORE its dispatch loop (the same row is
-- re-verified, never re-inserted, for every later candidate the same
-- campaign drives); `rtb.campaign.montecarlo_gate`/`sensitivity_gate`/
-- `walk_forward_gate` each read this row and bind their own caller-supplied
-- config's canonical JSON against it, refusing to evaluate on a mismatch.
CREATE TABLE campaign_robustness_configs (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL UNIQUE REFERENCES campaigns (id),
    walk_forward_json TEXT NOT NULL,
    sensitivity_json TEXT NOT NULL,
    monte_carlo_json TEXT NOT NULL,
    optimization_json TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

-- Write-once, mirroring migration 004/005/006's evidence tables (change
-- `phase-6-approved-package-freezing`'s write-once hardening pattern):
-- `rtb.storage.campaigns.CampaignRobustnessConfigRepository.put_once()` is
-- the sole sanctioned writer -- it INSERTs the first row for a campaign and
-- thereafter only ever READS the existing row to verify-compare, never
-- UPDATEs it -- so a campaign's canonical robustness config, once recorded,
-- can never be silently altered underneath an already-evaluated gate.
CREATE TRIGGER campaign_robustness_configs_no_update
BEFORE UPDATE ON campaign_robustness_configs
BEGIN SELECT RAISE(ABORT, 'campaign_robustness_configs is write-once: UPDATE forbidden'); END;

CREATE TRIGGER campaign_robustness_configs_no_delete
BEFORE DELETE ON campaign_robustness_configs
BEGIN SELECT RAISE(ABORT, 'campaign_robustness_configs is write-once: DELETE forbidden'); END;

-- second insert already blocked by UNIQUE(campaign_id); explicit trigger adds a clear message
CREATE TRIGGER campaign_robustness_configs_one_per_campaign
BEFORE INSERT ON campaign_robustness_configs
WHEN EXISTS (SELECT 1 FROM campaign_robustness_configs WHERE campaign_id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT,
    'campaign_robustness_configs is write-once: campaign config already recorded'); END;
"""

_MIGRATION_014_EVIDENCE_SOURCE_IMMUTABILITY = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression: SQLite
-- only accepts an arbitrary expression as RAISE()'s second argument since
-- 3.47.0, and this project's supported floor is >= 3.45 (see module
-- docstring above); a concatenated message makes CREATE TRIGGER a parse
-- error on the supported floor.
--
-- Change `phase-6-backtests-immutability` (F-A/F-B): make `backtests` and
-- `strategies` structurally write-once, and bind `oos_results.backtest_id`
-- provenance. The freeze gate's F1 identity pin
-- (`rtb.campaign.approval_gate._validate_approval_evidence()`) reads a
-- `backtests` row OUTSIDE the freeze transaction as the authoritative
-- source of the strategy version the candidate's OOS evidence was produced
-- under; `backtests` and `strategies` previously had NO write-once triggers
-- (unlike `oos_results` and the Phase-5 robustness evidence tables that
-- migration 007 hardened), so a raw-connection UPDATE could retro-launder
-- that identity between the gate's read and its later atomic write. These
-- four triggers close that DB-layer asymmetry, exactly mirroring
-- `oos_results`'s own write-once triggers. NOTHING in `backend/src/rtb`
-- ever UPDATEs or DELETEs a `backtests` or `strategies` row (append-only by
-- omission), so these break no sanctioned path.
CREATE TRIGGER backtests_no_update BEFORE UPDATE ON backtests
BEGIN SELECT RAISE(ABORT, 'backtests is write-once: UPDATE forbidden'); END;

CREATE TRIGGER backtests_no_delete BEFORE DELETE ON backtests
BEGIN SELECT RAISE(ABORT, 'backtests is write-once: DELETE forbidden'); END;

CREATE TRIGGER strategies_no_update BEFORE UPDATE ON strategies
BEGIN SELECT RAISE(ABORT, 'strategies is write-once: UPDATE forbidden'); END;

CREATE TRIGGER strategies_no_delete BEFORE DELETE ON strategies
BEGIN SELECT RAISE(ABORT, 'strategies is write-once: DELETE forbidden'); END;

-- F-B: bind oos_results.backtest_id provenance. `rtb.campaign.service.
-- record_oos_result()` takes a caller-supplied `backtest_id` with no check
-- that the referenced backtest was actually produced under the candidate's
-- own lineage strategy. This INSERT-origin guard refuses an oos_results row
-- whose backtest's `strategy_id` does not match the candidate's
-- `lineage_strategy_id`. NULL-safe, mirroring F1's own documented residual:
-- it enforces ONLY when BOTH NEW.backtest_id IS NOT NULL and the
-- candidate's lineage_strategy_id IS NOT NULL (a candidate's lineage may be
-- NULL early, before its strategy is registered; the freeze gate requires
-- it non-null by freeze time).
CREATE TRIGGER oos_results_backtest_matches_candidate_lineage BEFORE INSERT ON oos_results
WHEN NEW.backtest_id IS NOT NULL
 AND (SELECT lineage_strategy_id FROM candidates WHERE id = NEW.candidate_id) IS NOT NULL
 AND (SELECT strategy_id FROM backtests WHERE id = NEW.backtest_id)
     <> (SELECT lineage_strategy_id FROM candidates WHERE id = NEW.candidate_id)
BEGIN SELECT RAISE(ABORT,
    'oos_results backtest_id must reference a backtest of the candidate lineage strategy'); END;
"""

_MIGRATION_015_STRATEGY_DESIGNS = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression: SQLite
-- only accepts an arbitrary expression as RAISE()'s second argument since
-- 3.47.0, and this project's supported floor is >= 3.45 (see module
-- docstring above); a concatenated message makes CREATE TRIGGER a parse
-- error on the supported floor.
--
-- Change `rtb-flow-generation-front`, Slice 4a (design-slice4a.md):
-- additive on top of migrations 001-014 -- it does not modify any prior
-- migration script in any way. It adds ONE new STRICT table,
-- `strategy_designs`, the upstream registration point for a generation
-- job: a row is registered at DRAFTED, carrying the target campaign_id
-- and the frozen StrategyDesign JSON, BEFORE generation ever runs; the
-- row is finalized to GENERATED (with candidate_id/code_sha256 bound) or
-- GENERATION_FAILED (with failure_stage set) by the sanctioned minting
-- writer (`rtb.flow.minting`), never re-opened afterward.
--
-- FK direction: strategy_designs.candidate_id -> candidates(id),
-- nullable, set only on mint (design § "strategy_designs <-> candidates
-- <-> campaigns relationship + FK direction"). The reverse
-- (candidates.strategy_design_id) would require ALTERing the
-- golden-pinned `candidates` table (migration 002) -- forbidden; the FK
-- must live on this new table instead. One design mints at most one
-- candidate; NULL cleanly models "not yet minted / never minted
-- (failed)".
--
-- THE LOAD-BEARING STRUCTURAL LOCK, mint-on-success:
-- `(status = 'GENERATED') = (candidate_id IS NOT NULL)` -- a GENERATED
-- row must carry a candidate; a DRAFTED/GENERATION_FAILED row must not.
-- Mirrors migration 009's `audit_results` `(verdict='BLOCKED') =
-- (blocked_reason IS NOT NULL)` CHECK shape exactly. The companion
-- `(status = 'GENERATED') = (code_sha256 IS NOT NULL)` CHECK ties the
-- frozen artifact hash to the same mint event, and
-- `(status = 'GENERATION_FAILED') = (failure_stage IS NOT NULL)` ties
-- the failure reason to the failure path -- both structural, not merely
-- writer-layer discipline.
CREATE TABLE strategy_designs (
    id INTEGER PRIMARY KEY,
    design_id TEXT NOT NULL UNIQUE,                 -- public slug, caller-supplied
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),  -- target job binding
    design_json TEXT NOT NULL,                      -- canonical StrategyDesign JSON, verbatim
    status TEXT NOT NULL DEFAULT 'DRAFTED'
        CHECK (status IN ('DRAFTED','GENERATED','GENERATION_FAILED')),
    candidate_id INTEGER REFERENCES candidates (id),-- nullable; set only on GENERATED mint
    code_sha256 TEXT,                               -- nullable; ex5 hash on success
    failure_stage TEXT,                             -- nullable; failed_stage on failure
    created_at_utc TEXT NOT NULL,                   -- DRAFTED time, caller-supplied
    finalized_at_utc TEXT,                          -- nullable; set on terminal finalize
    CHECK ((status = 'GENERATED') = (candidate_id IS NOT NULL)),  -- mint-on-success
    CHECK ((status = 'GENERATED') = (code_sha256 IS NOT NULL)),   -- GENERATED has a frozen artifact
    CHECK ((status = 'GENERATION_FAILED') = (failure_stage IS NOT NULL))
) STRICT;

-- Append-only, mirrors `candidates_no_delete` (migration 011).
CREATE TRIGGER strategy_designs_no_delete BEFORE DELETE ON strategy_designs
BEGIN SELECT RAISE(ABORT, 'strategy_designs are append-only: DELETE forbidden'); END;

-- Blocks `INSERT OR REPLACE` identity reuse, independent of
-- recursive_triggers -- mirrors `candidates_no_reinsert_existing`
-- (migration 011): fires on the INSERT-half of REPLACE while the old
-- row is still present.
CREATE TRIGGER strategy_designs_no_reinsert_existing BEFORE INSERT ON strategy_designs
WHEN EXISTS (SELECT 1 FROM strategy_designs WHERE id = NEW.id OR design_id = NEW.design_id)
BEGIN SELECT RAISE(ABORT,
    'strategy_designs are append-only: a row with this identity already exists'); END;

-- A design may only be CREATED at DRAFTED -- mirrors
-- `candidates_insert_must_be_initial_state` (migration 002): terminal
-- statuses (GENERATED/GENERATION_FAILED) are reached only by the
-- sanctioned finalize UPDATE, never by INSERT.
CREATE TRIGGER strategy_designs_insert_must_be_drafted BEFORE INSERT ON strategy_designs
WHEN NEW.status <> 'DRAFTED'
BEGIN SELECT RAISE(ABORT, 'strategy_designs must be created in DRAFTED state'); END;

-- A design may only be registered against an ACTIVE campaign -- mirrors
-- `oos_results_insert_requires_active_campaign` (migration 011).
CREATE TRIGGER strategy_designs_insert_requires_active_campaign BEFORE INSERT ON strategy_designs
WHEN NOT EXISTS (SELECT 1 FROM campaigns WHERE id = NEW.campaign_id AND state = 'ACTIVE')
BEGIN SELECT RAISE(ABORT,
    'strategy_designs insert requires the referenced campaign to be ACTIVE'); END;

-- Once finalized (GENERATED or GENERATION_FAILED), a design row accepts
-- NO further UPDATE at all -- mirrors `candidates_no_reopen_after_
-- rejected` (migration 008) / `campaigns_no_reopen_after_rejected`
-- (migration 002), but stronger: those only block REOPENING; this
-- blocks EVERY update, since the only legitimate UPDATE against a
-- strategy_designs row is the ONE finalize call that moves it out of
-- DRAFTED. The sanctioned finalize writers (`StrategyDesignRepository.
-- finalize_generated()`/`finalize_failed()`) only ever UPDATE a row
-- still at DRAFTED, so this never fires against them.
CREATE TRIGGER strategy_designs_terminal_immutable BEFORE UPDATE ON strategy_designs
WHEN OLD.status IN ('GENERATED', 'GENERATION_FAILED')
BEGIN SELECT RAISE(ABORT, 'strategy_designs is terminal: no further UPDATE accepted'); END;

-- Identity + job-binding columns immutable on UPDATE -- mirrors
-- migration 012's `candidates_id_immutable`/`candidates_candidate_id_
-- immutable`/`campaigns_campaign_id_immutable`.
CREATE TRIGGER strategy_designs_id_immutable BEFORE UPDATE ON strategy_designs
WHEN NEW.id IS NOT OLD.id
BEGIN SELECT RAISE(ABORT, 'strategy_designs id is immutable'); END;

CREATE TRIGGER strategy_designs_design_id_immutable BEFORE UPDATE ON strategy_designs
WHEN NEW.design_id IS NOT OLD.design_id
BEGIN SELECT RAISE(ABORT, 'strategy_designs design_id is immutable'); END;

CREATE TRIGGER strategy_designs_campaign_id_immutable BEFORE UPDATE ON strategy_designs
WHEN NEW.campaign_id IS NOT OLD.campaign_id
BEGIN SELECT RAISE(ABORT, 'strategy_designs campaign_id is immutable'); END;

-- A mint, once bound, is permanent -- mirrors `candidates_campaign_id_
-- immutable` (migration 011)'s "once set, unconditional" shape, here
-- scoped to `candidate_id` specifically: once `finalize_generated()`
-- has bound a candidate to this design, no further UPDATE may change
-- it. (The `strategy_designs_terminal_immutable` trigger above already
-- blocks every OTHER later UPDATE against a GENERATED row too -- this
-- trigger is defense-in-depth against a hypothetical future write path
-- that UPDATEs a still-DRAFTED row's candidate_id directly, bypassing
-- the finalize-to-GENERATED transition.)
CREATE TRIGGER strategy_designs_candidate_id_immutable_once_set BEFORE UPDATE ON strategy_designs
WHEN OLD.candidate_id IS NOT NULL AND NEW.candidate_id IS NOT OLD.candidate_id
BEGIN SELECT RAISE(ABORT, 'strategy_designs candidate_id is immutable once set'); END;

-- Cross-campaign binding forge-resistance: a bound candidate_id must
-- belong to the SAME campaign as the design, at the raw-connection
-- level -- mirrors migrations 011/012's forge-resistance discipline.
-- Without this, raw SQL could bind a design in campaign A to a
-- candidate that lives in campaign B, since the mint-on-success CHECK
-- only requires SOME candidate row to exist, not one owned by the
-- same campaign as the design.
CREATE TRIGGER strategy_designs_candidate_campaign_match
BEFORE UPDATE OF candidate_id ON strategy_designs
WHEN NEW.candidate_id IS NOT NULL
  AND (SELECT campaign_id FROM candidates WHERE id = NEW.candidate_id) IS NOT NEW.campaign_id
BEGIN SELECT RAISE(ABORT,
    'strategy_designs candidate_id must belong to the same campaign as the design'); END;
"""

_MIGRATION_016_MINTING_INTEGRITY_HARDENING = """
-- Judgment Day round-2 closure for the schema/minting audit. Additive on
-- top of migrations 001-015; modifies no prior migration.
--
-- Every trigger below closes a gap where the DB layer was trusting the
-- application layer for an invariant the schema itself claims to hold
-- "even against raw SQL". Each one has a sibling in an earlier migration
-- protecting an analogous column or table; the gaps were asymmetries,
-- not deliberate omissions.

-- (1) A DRAFTED design's CONTENT is write-once, exactly like its
-- identity columns (migration 015's id/design_id/campaign_id triggers).
-- Previously only `strategy_designs_terminal_immutable` guarded these,
-- and it fires only once status has ALREADY left DRAFTED -- so the
-- entire window in which a design is actually used (authored, compiled,
-- statically checked, semantically verified, minted) was unguarded.
-- `mint_generated_candidate()` re-reads and byte-compares design_json
-- inside its own transaction, but that only catches a mutation landing
-- BETWEEN freeze_and_mint's read and the mint; a mutation applied
-- BEFORE freeze_and_mint reads the row is verified against, and minted
-- from, the mutated design. Weakening `acceptance_examples` to
-- prose-only that way turns the semantic verdict into NOT_APPLICABLE --
-- audit finding F8 (Judgment Day round 2) closed the gate that used to
-- accept that: `freeze_and_mint` (audit finding G2.3) and
-- `run_generation_loop`'s own SEMANTIC stage both now refuse
-- NOT_APPLICABLE outright, so this mutation path can no longer silently
-- disarm semantic verification via either gate; this trigger remains
-- the defense against the mutation itself (a raw-SQL bypass of both
-- gates), which is a distinct concern from what either gate accepts.
-- The column is caller-supplied at INSERT and never legitimately
-- rewritten afterwards, so UPDATE is refused outright.
CREATE TRIGGER strategy_designs_design_json_immutable BEFORE UPDATE ON strategy_designs
WHEN NEW.design_json IS NOT OLD.design_json
BEGIN SELECT RAISE(ABORT, 'strategy_designs design_json is write-once'); END;

CREATE TRIGGER strategy_designs_created_at_immutable BEFORE UPDATE ON strategy_designs
WHEN NEW.created_at_utc IS NOT OLD.created_at_utc
BEGIN SELECT RAISE(ABORT, 'strategy_designs created_at_utc is write-once'); END;

-- (2) One candidate belongs to at most ONE design. `candidates.
-- candidate_id` has been UNIQUE since migration 011, but the FK on
-- `strategy_designs.candidate_id` had no uniqueness of its own, so raw
-- SQL could point two GENERATED designs at the same minted candidate --
-- two different sources of truth for one artifact's provenance. Partial
-- index (WHERE NOT NULL) because the column is legitimately NULL for
-- every DRAFTED and GENERATION_FAILED row.
CREATE UNIQUE INDEX strategy_designs_candidate_id_unique
ON strategy_designs (candidate_id) WHERE candidate_id IS NOT NULL;

-- (3) A bound candidate must actually be a GENERATED one. Migration
-- 015's `strategy_designs_candidate_campaign_match` already refuses a
-- candidate owned by a DIFFERENT campaign, but said nothing about its
-- STATE, so a still-IDEA candidate of the same campaign could be
-- presented as the frozen artifact of a GENERATED design.
-- `state = 'GENERATED'`, not `state <> 'IDEA'`. The weaker form admits
-- every one of the ten other lifecycle states, so a design could be
-- bound to a candidate that is already CANDIDATE_REJECTED or
-- APPROVED_FOR_DEMO -- unrelated work presented as this design's
-- output. The binding is only ever written by the mint, at the instant
-- the candidate reaches GENERATED, so the exact state is what the
-- sanctioned path produces and anything else is a forgery.
CREATE TRIGGER strategy_designs_candidate_must_be_generated_insert
BEFORE INSERT ON strategy_designs
WHEN NEW.candidate_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id AND state = 'GENERATED'
  )
BEGIN SELECT RAISE(ABORT,
  'strategy_designs candidate_id must reference a GENERATED candidate'); END;

CREATE TRIGGER strategy_designs_candidate_must_be_generated_update
BEFORE UPDATE OF candidate_id ON strategy_designs
WHEN NEW.candidate_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id AND state = 'GENERATED'
  )
BEGIN SELECT RAISE(ABORT,
  'strategy_designs candidate_id must reference a GENERATED candidate'); END;

-- (4) A candidate may only be created while its campaign is ACTIVE.
-- Migration 011 added `candidates_no_insert_after_campaign_oos` (which
-- covers only the post-OOS case) and migration 012 added
-- `candidates_state_change_requires_active_campaign` (UPDATE only), so
-- a raw INSERT against a COMPLETED or CAMPAIGN_REJECTED campaign was
-- still accepted -- new work attached to a job that is already closed.
CREATE TRIGGER candidates_insert_requires_active_campaign BEFORE INSERT ON candidates
WHEN NOT EXISTS (SELECT 1 FROM campaigns WHERE id = NEW.campaign_id AND state = 'ACTIVE')
BEGIN SELECT RAISE(ABORT, 'candidates may be created only while their campaign is ACTIVE'); END;

-- (5) The candidate cap is enforced by COUNTING, in the same statement
-- that inserts. `enforce_campaign_limits()` runs as a standalone step
-- BEFORE the minting transaction opens, against a CampaignUsage the
-- caller supplies and that this module never verifies against the
-- database -- so two writers that both read the same pre-write count
-- both pass, and both insert. Counting here is the only place the
-- check and the write are guaranteed to be the same atomic unit. The
-- application-layer check stays: it produces the typed, explanatory
-- CampaignLimitExceededError and rejects the campaign, which a bare
-- RAISE(ABORT) cannot.
-- FAIL-CLOSED ON A MISSING CAP. `json_extract` returns NULL for an
-- absent key, `COUNT(*) >= NULL` is NULL, and SQLite treats a NULL WHEN
-- clause as false -- so the obvious spelling of this trigger silently
-- does NOT fire for a campaign whose `limits_json` omits
-- `max_candidates`, leaving that campaign with NO cap at all. Since
-- `limits_json` carries no DB-level shape guard (its 6 required keys are
-- an application-layer promise), a raw-SQL-authored campaign row could
-- opt itself out of the cap entirely -- through exactly the hole this
-- trigger exists to close. `IS NULL OR` makes the missing-cap case
-- abort instead.
CREATE TRIGGER candidates_respect_max_candidates BEFORE INSERT ON candidates
WHEN (SELECT json_extract(limits_json, '$.max_candidates') FROM campaigns
      WHERE id = NEW.campaign_id) IS NULL
  OR (SELECT COUNT(*) FROM candidates WHERE campaign_id = NEW.campaign_id)
     >= (SELECT json_extract(limits_json, '$.max_candidates') FROM campaigns
         WHERE id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT,
  'campaign max_candidates reached or undeclared: no further candidates'); END;

-- (5b) The cap itself is immutable. Counting at insert is worthless if
-- the number being counted against can be rewritten: `UPDATE campaigns
-- SET limits_json = '{"max_candidates": 999999}'` would lift every
-- ceiling at once, and nothing guarded that column.
CREATE TRIGGER campaigns_limits_json_immutable BEFORE UPDATE ON campaigns
WHEN NEW.limits_json IS NOT OLD.limits_json
BEGIN SELECT RAISE(ABORT, 'campaigns limits_json is immutable once the campaign exists'); END;

-- (6) NOT CLOSED -- accepted residual, recorded here so the next audit
-- does not re-derive it as new.
--
-- A raw `UPDATE candidates SET state = ...` can still walk a candidate
-- through states while leaving `transition_log` empty, so an audit that
-- reads only the log would report a clean history. The obvious guard --
-- a BEFORE UPDATE trigger requiring a matching log row -- was built and
-- rejected for two reasons:
--
--   * A BEFORE UPDATE trigger cannot see a row a LATER statement writes,
--     so every sanctioned writer would have to invert its order to
--     log-then-advance. There are EIGHT of them: `machine.transition()`,
--     `rtb.campaign.service.record_oos_result()`, and the hand-rolled
--     CAS in `rtb.flow.minting` plus all five campaign gates
--     (`approval_gate`, `optimization_gate`, `walk_forward_gate`,
--     `sensitivity_gate`, `montecarlo_gate`). Inverting the write order
--     changes the failure semantics of each one independently. (An
--     earlier revision of this note said "four"; the undercount was
--     wrong and, if anything, understated the cost.)
--   * It buys little. The attacker this trigger contemplates already
--     holds raw write access to the database, and `transition_log` has
--     no INSERT guard -- forging the log row alongside the state jump
--     costs one extra statement.
--
-- The invariant that actually matters -- that a candidate cannot ENTER
-- an advanced state at creation time -- is already enforced by
-- migration 011's `candidates_insert_must_be_initial_state`.
"""

_MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT = """
-- Change `rtb-flow-generation-front`, Slice 5 (design-slice5.md):
-- additive on top of migrations 001-016 -- does NOT modify any prior
-- migration script (001-016 remain byte-identical; 016 golden-pinned).
-- Adds ONE nullable column carrying the design's advisory STRUCTURAL
-- fingerprint (computed once at draft/register time from the design's
-- structural identity via `rtb.flow.fingerprint.strategy_fingerprint()`),
-- plus ONE partial index for O(1)-ish prior-attempt lookup. Purely
-- advisory anti-repetition -- no CHECK, no trigger, no FK.
--
-- STRICT-table legality: `ADD COLUMN` on a STRICT table is permitted
-- when the new column's type is a STRICT type (`TEXT`) and the column
-- is nullable with no non-constant default -- satisfied here. Existing
-- (pre-017) rows get `fingerprint = NULL`.
--
-- Immutability decision (no new trigger, design-slice5.md § 4.2):
-- `fingerprint` is written exactly once, by `StrategyDesignRepository.
-- draft()`'s INSERT. The only legitimate UPDATE against a
-- `strategy_designs` row (`finalize_generated()`/`finalize_failed()`,
-- which fire only while `OLD.status = 'DRAFTED'`) never names this
-- column, so it carries over untouched, and `strategy_designs_terminal_
-- immutable` (migration 015) already refuses every further UPDATE once
-- the row is terminal -- `fingerprint` inherits `design_json`'s exact
-- protection profile rather than gaining a stricter, asymmetric guard
-- of its own.
--
-- Partial index (`WHERE fingerprint IS NOT NULL`): every lookup
-- (`rtb.storage.strategy_designs.prior_attempts_for()`) queries `WHERE
-- fingerprint = ?` with a concrete non-null argument, so the partial
-- index fully covers every real lookup while excluding every NULL
-- (every pre-017 row, and every row drafted without a fingerprint) --
-- smaller, and semantically aligned with "a NULL fingerprint never
-- matches" (SQL `NULL = ?` is never true).
ALTER TABLE strategy_designs ADD COLUMN fingerprint TEXT;

CREATE INDEX idx_strategy_designs_fingerprint
    ON strategy_designs (fingerprint)
    WHERE fingerprint IS NOT NULL;
"""

_MIGRATION_018_STRATEGY_DESIGNS_FINGERPRINT_WRITE_ONCE = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression: SQLite
-- only accepts an arbitrary expression as RAISE()'s second argument since
-- 3.47.0, and this project's supported floor is >= 3.45 (see module
-- docstring above); a concatenated message makes CREATE TRIGGER a parse
-- error on the supported floor.
--
-- Change `rtb-flow-schema-minting-hardening`: additive on top of
-- migrations 001-017 -- does NOT modify any prior migration script in
-- any way (001-017 remain byte-identical; 017 golden-pinned).
--
-- Closes a schema/minting hardening-round finding, confirmed
-- independently by four auditors and by executed SQL: migration 017's
-- own comment claims `fingerprint` "inherits design_json's exact
-- write-once/terminal-immutable protection profile rather than a
-- column-specific guard of its own" -- that claim was FALSE for the
-- DRAFTED window, the entire window in which a design is actually
-- authored, compiled, statically checked, semantically verified, and
-- minted. `design_json` has carried its own dedicated write-once
-- trigger since migration 016 (`strategy_designs_design_json_
-- immutable`), which fires on ANY status, including DRAFTED;
-- `fingerprint` had no column-specific trigger of its own at all --
-- only `strategy_designs_terminal_immutable` (migration 015) applied,
-- and that one fires ONLY once a row is ALREADY terminal. Executed
-- reproduction, against a DRAFTED row:
--   UPDATE strategy_designs SET fingerprint='deadbeef'
--     WHERE design_id = ?        -- COMMITS; fingerprint becomes 'deadbeef'
--   UPDATE strategy_designs SET design_json='{}'
--     WHERE design_id = ?        -- refused: "strategy_designs design_json is write-once"
--   UPDATE strategy_designs SET fingerprint='deadbeef'
--     WHERE design_id = ? AND <that same row is now terminal>
--                                -- refused: "strategy_designs is terminal:
--                                --           no further UPDATE accepted"
-- So the protection this column was documented to have existed only
-- from the moment a row became terminal onward -- exactly the moment
-- `fingerprint` stops mattering for `prior_attempts_for()`'s purposes,
-- since every legitimate lookup is a comparison against a DRAFTED (or
-- later) row's value, not a post-hoc audit of a frozen one. A raw-SQL
-- actor with DRAFTED-window access could rewrite or NULL a design's
-- fingerprint so `rtb.storage.strategy_designs.prior_attempts_for()`
-- never matched it again, silently defeating anti-repetition. Impact is
-- bounded -- `fingerprint` is purely advisory; no gate anywhere in this
-- codebase blocks or conditions on it -- but this codebase holds every
-- other write-once-claimed column to a database-layer guarantee, not
-- merely a comment's word, and a false claim in an integrity comment is
-- exactly what a later reader or auditor relies on.
--
-- This trigger is the missing column-specific guard, modeled
-- cell-for-cell on `strategy_designs_design_json_immutable` (migration
-- 016): it fires on ANY UPDATE that changes `fingerprint`, at ANY
-- status, not only once a row is already terminal -- symmetric with
-- `design_json`'s own protection in every respect. The sole sanctioned
-- writer, `StrategyDesignRepository.draft()`, sets `fingerprint`
-- exactly once, at INSERT; neither `finalize_generated()` nor
-- `finalize_failed()` ever names this column in their own UPDATE
-- statements, so its value carries over untouched on every legitimate
-- finalize call -- this trigger never fires against the sanctioned
-- path. `strategy_designs_terminal_immutable` (migration 015) continues
-- to refuse every OTHER column change once a row is terminal; this
-- trigger only closes the DRAFTED-window gap that trigger structurally
-- cannot cover.
CREATE TRIGGER strategy_designs_fingerprint_immutable BEFORE UPDATE ON strategy_designs
WHEN NEW.fingerprint IS NOT OLD.fingerprint
BEGIN SELECT RAISE(ABORT, 'strategy_designs fingerprint is write-once'); END;
"""

_MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression -- see
-- migration 018's own comment for the exact reasoning (this project's
-- supported floor is SQLite >= 3.45).
--
-- Change `rtb-storage-migration-attestation`, audit finding R2-C7:
-- additive on top of migrations 001-018 -- does NOT modify any prior
-- migration script in any way (001-018 remain byte-identical, 018
-- golden-pinned).
--
-- This DDL is the STATIC, golden-pinnable half of the ledger. It holds
-- NO INSERT literals: every row this migration itself writes (the
-- backfill for 1..18, plus this version's own row) is Python-computed
-- and wrapper-injected by `apply_migrations()` at run time -- hashes
-- and timestamps cannot be baked into a static constant. See the top
-- module docstring's "Migration 019" paragraph for the full two-hash /
-- verify-then-adopt / bootstrap-honesty reasoning this DDL encodes.
--
-- THE LOAD-BEARING STRUCTURAL LOCK, bootstrap honesty:
-- `(source = 'executed') = (version >= 19)`. This is what makes row
-- 19's own `source = 'executed'` value HONEST rather than a false
-- claim of independently-witnessed execution. Read it precisely: it
-- is a BICONDITIONAL, not a pin on 19 alone. Every version >= 19 is
-- REQUIRED to carry `'executed'` -- migration 020 and every later one
-- included -- and no version below 19 may EVER carry it. What the
-- constraint draws is the FLOOR of the executed range, and it draws
-- that floor on the very transaction that creates the table, which is
-- exactly what "this ledger's own genesis row, self-reported by the
-- transaction that creates the table" means. No version below 19 can
-- carry the claim, no matter how the row gets there (backfill, a
-- future bulk-load, or raw SQL) -- the schema itself refuses it, not
-- merely this migration's own discipline.
--
-- The three-value enum domain is fixed SEPARATELY, by the
-- `source IN ('executed','backfilled','blessed')` CHECK below. That
-- is the constraint admitting no fourth value (no `'self'`) -- not
-- this one. Two constraints, two distinct jobs; conflating them is
-- the error this comment previously made.
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,        -- one row per applied/attested migration
    script_sha256 TEXT NOT NULL,        -- sha256 of the raw _MIGRATION_0NN constant text
    schema_sha256 TEXT NOT NULL,        -- canonical sqlite_master hash (see helpers below)
    applied_at_utc TEXT NOT NULL,       -- Python-supplied; backfilled rows carry ADOPTION time
    source TEXT NOT NULL CHECK (source IN ('executed','backfilled','blessed')),
    CHECK ((source = 'executed') = (version >= 19)),
    -- 'blessed' exists only for the adoption override's terminal row --
    -- see `_migration_019_backfill_sql` below.
    CHECK (source <> 'blessed' OR version = 18)
) STRICT;

-- Write-once: no ledger row, once committed, may ever be changed or
-- removed -- mirrors this codebase's existing write-once trigger
-- convention (`oos_results_no_update`/`_no_delete`, migration 002;
-- `approved_packages_no_update`/`_no_delete`, migration 007;
-- `strategy_designs_design_json_immutable`, migration 016).
CREATE TRIGGER schema_migrations_no_update BEFORE UPDATE ON schema_migrations
BEGIN SELECT RAISE(ABORT, 'schema_migrations rows are write-once: UPDATE forbidden'); END;

CREATE TRIGGER schema_migrations_no_delete BEFORE DELETE ON schema_migrations
BEGIN SELECT RAISE(ABORT, 'schema_migrations rows are write-once: DELETE forbidden'); END;
"""

_MIGRATION_020_CAMPAIGN_TICK_DATASETS = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression -- see
-- migration 018's own comment for the exact reasoning (this project's
-- supported floor is SQLite >= 3.45).
--
-- Change `campaign-tick-data-pinning`: additive on top of migrations
-- 001-019 -- does NOT modify any prior migration script in any way.
-- CREATE-only, deliberately: from version 19 onward `schema._canonical_
-- schema_sha256_after()` raises `UnsupportedMigrationShapeError` for a
-- migration whose DDL supersedes an existing `sqlite_master` row (see
-- migration 019's own comment and
-- `TestCanonicalSchemaShaAfterRefusesNonAdditiveDDL`), so an `ALTER
-- TABLE campaigns ADD COLUMN ...` shape is not available for this
-- change -- a brand-new table is the only shape this ledger accepts.
--
-- This table persists ONE write-once row per `(campaign_id, symbol)`
-- pair: the canonical JSON snapshot (`rtb.tester.tickdata.
-- canonical_tick_dataset_json()`) of the price-cache files a declared
-- terminal data directory holds for that symbol, its sha256, and the
-- recording timestamp. Keyed on the PAIR, not `campaign_id` alone,
-- because `artifacts.symbol` is a per-CANDIDATE value and nothing else
-- in this schema asserts a campaign is single-symbol -- a campaign that
-- drives candidates against more than one symbol pins each symbol it
-- ever touches independently (design.md section 3.1).
--
-- `rtb.storage.campaigns.CampaignTickDatasetRepository.put_once()` is
-- the sole sanctioned writer: the FIRST drive for a `(campaign_id,
-- symbol)` pair inserts the row (`rtb.orchestrator.driver.
-- run_candidate_pipeline()`'s own opt-in `tick_pin_terminal_dir` seam,
-- placed immediately after the existing `campaign_robustness_configs`
-- write-once binding and before the dispatch loop); every LATER drive
-- for the SAME pair re-reads the terminal, re-hashes, and must match --
-- a divergence raises `rtb.campaign.errors.TickDatasetMismatchError`
-- and performs no mutation. This is an ATTESTATION, not a lock: it
-- proves the bytes a campaign replays against are the bytes it started
-- with, or it refuses; it cannot stop the terminal from re-downloading
-- or revising its own price caches (design.md, "What this change
-- deliberately does NOT claim").
CREATE TABLE campaign_tick_datasets (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),
    symbol TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    snapshot_sha256 TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL,
    UNIQUE (campaign_id, symbol)
) STRICT;

-- Write-once, mirroring migration 013's `campaign_robustness_configs`
-- triggers exactly (same shape, same reasoning):
-- `CampaignTickDatasetRepository.put_once()` INSERTs the first row for
-- a pair and thereafter only ever READS the existing row to
-- verify-compare, never UPDATEs it -- so a campaign's pinned tick
-- dataset, once recorded, can never be silently altered underneath an
-- already-evaluated backtest.
CREATE TRIGGER campaign_tick_datasets_no_update
BEFORE UPDATE ON campaign_tick_datasets
BEGIN SELECT RAISE(ABORT, 'campaign_tick_datasets is write-once: UPDATE forbidden'); END;

CREATE TRIGGER campaign_tick_datasets_no_delete
BEFORE DELETE ON campaign_tick_datasets
BEGIN SELECT RAISE(ABORT, 'campaign_tick_datasets is write-once: DELETE forbidden'); END;

-- second insert for the SAME (campaign_id, symbol) pair is already
-- blocked by UNIQUE(campaign_id, symbol); explicit trigger names the
-- invariant rather than leaving only the index's own generic message.
CREATE TRIGGER campaign_tick_datasets_one_per_campaign_symbol
BEFORE INSERT ON campaign_tick_datasets
WHEN EXISTS (
    SELECT 1 FROM campaign_tick_datasets
    WHERE campaign_id = NEW.campaign_id AND symbol = NEW.symbol
)
BEGIN SELECT RAISE(ABORT,
    'campaign_tick_datasets is write-once: campaign/symbol dataset already recorded'); END;
"""

_MIGRATION_021_WRITE_ONCE_REINSERT_GUARDS = """
-- RAISE() messages in this migration (and every other migration) must be
-- a single string literal, never a `||`-concatenated expression -- see
-- migration 018's own comment for the exact reasoning (this project's
-- supported floor is SQLite >= 3.45).
--
-- Change `storage-write-once-replace-guard`: additive on top of
-- migrations 001-020 -- CREATE TRIGGER only, with names that appear in
-- no earlier migration, so it supersedes no existing `sqlite_master`
-- row and `_canonical_schema_sha256_after()` accepts its shape (see
-- migration 020's own comment for why that constrains a migration's
-- available DDL from version 19 onward).
--
-- WHAT THIS CLOSES. A `*_no_update` + `*_no_delete` trigger PAIR does
-- NOT make a table write-once. `INSERT OR REPLACE` is DELETE+INSERT,
-- and with `recursive_triggers` OFF -- SQLite's DEFAULT, and therefore
-- what every connection this codebase did not open uses -- REPLACE's
-- internal conflict-resolution DELETE does not fire `BEFORE DELETE`
-- triggers at all. `rtb.storage.db.connect()` sets the PRAGMA ON --
-- and its own comment there already documents this exact bypass, which
-- is why the mitigation chosen then was the PRAGMA; that mitigation
-- binds only connections this codebase opens. So the pair holds for
-- THIS codebase's connections and silently does not
-- for a raw `sqlite3.connect()` from the sqlite3 CLI, a DB browser, or
-- any external tool. Tamper-resistance that only binds the party it is
-- protecting against is not tamper-resistance.
--
-- This is not a newly discovered mechanism. Migration 012's F4/F5
-- identified this exact class and closed it for `candidates` and
-- `campaigns` with the `candidates_no_reinsert_existing` and
-- `campaigns_no_reinsert_existing` guards, whose own comments state
-- the reasoning verbatim: a `BEFORE INSERT ... WHEN EXISTS` guard
-- fires while the old row is still present, BEFORE REPLACE's
-- conflict-resolution DELETE, and is therefore independent of
-- `recursive_triggers`. (Cited by trigger name, never by line number:
-- this constant's text is sha256-attested in the write-once
-- `schema_migrations` ledger, so a citation frozen here can never be
-- corrected in place -- and line numbers in this very file shift as
-- later migrations are appended.)
--
-- Four tables that declare themselves write-once were left out of that
-- closure:
--
--   * `schema_migrations` (migration 019) -- the attestation ledger.
--     Its comment claims it "mirrors this codebase's existing
--     write-once trigger convention (`oos_results_no_update`/
--     `_no_delete` ...)", but mirrored only the UPDATE/DELETE half.
--     `oos_results` additionally carries `oos_results_one_per_campaign`,
--     a BEFORE INSERT guard, and a BEFORE INSERT guard is the only
--     shape that can block REPLACE at all. So a single statement could
--     rewrite a committed `script_sha256` and defeat the ledger's
--     entire reason for existing -- detecting that the migration bytes
--     executed were not the ones this codebase defines.
--   * `backtests` and `strategies` (migration 014) -- whose comment
--     says the pair "exactly mirror[s] `oos_results`'s own write-once
--     triggers" for the stated purpose of stopping a retro-laundering
--     of evidence identity between the approval gate's out-of-
--     transaction read and its later atomic write. REPLACE reopened
--     precisely that window.
--   * `transition_log` (created by migration 002 alongside `campaigns`,
--     not by 001) -- the append-only campaign state-machine audit
--     trail.
--
-- A GUARD IS ONLY AS COMPLETE AS ITS CONFLICT TARGETS, AND THE
-- PRE-EXISTING ONES ARE NOT ALL COMPLETE. `INSERT OR REPLACE`
-- overwrites on ANY uniqueness conflict, so a BEFORE INSERT guard must
-- test the rowid AND every UNIQUE constraint. Each of 021's own four
-- triggers below does. Several guards added by earlier migrations test
-- only their domain key and omit the `id = NEW.id` arm --
-- `oos_results_one_per_campaign` among them -- which leaves a NARROWER
-- but real bypass: a REPLACE reusing an existing rowid under a fresh
-- domain key passes the guard, conflicts on the primary key, and
-- destroys the existing row. That is PRE-EXISTING and out of scope
-- here; widening it is recorded as a follow-up in this change's
-- proposal, and deliberately not folded in, because each of those
-- tables has its own insert paths and preconditions and deserves its
-- own reproduction and tests. Nothing in this comment should be read
-- as claiming those tables are fully covered -- they are not.
--
-- WHY THIS BREAKS NO SANCTIONED PATH. No source file under
-- `backend/src/rtb` contains `INSERT OR REPLACE`, `REPLACE INTO`,
-- `INSERT OR IGNORE`, or `ON CONFLICT` in executable SQL -- every
-- occurrence of those strings is prose in a comment. Each table is
-- safe for a DIFFERENT reason, and the two must not be conflated:
--
--   * `backtests`, `strategies`, `transition_log` are written by plain
--     `INSERT INTO` that OMITS the `id` column
--     (`BacktestRepository.create`,
--     `StrategyRepository.register`, and the `transition_log` writers
--     in `rtb.storage.campaigns` and `rtb.campaign.service`), so
--     `NEW.id` is NULL in a BEFORE INSERT trigger and the `id = NEW.id`
--     arm is never true for a legitimate write.
--   * `schema_migrations` is the EXCEPTION and is safe for another
--     reason entirely. `version INTEGER PRIMARY KEY` on a rowid table
--     IS the rowid alias, and `_ledger_insert_sql` in this module
--     explicitly SUPPLIES it -- so `NEW.version` is never NULL here.
--     The guard holds because `apply_migrations` only ever inserts a
--     version it has just executed for the first time, which by
--     definition has no prior row. Stating this separately matters:
--     this text is sha256-attested and cannot be corrected later, and
--     a blanket "every writer omits the rowid" would be simply false.
--
-- (All symbols above are cited by name, not line, for the reason given
-- earlier.) In a BEFORE INSERT trigger
-- `NEW.id` is NULL for every legitimate insert and `id = NEW.id` is
-- never true. The non-rowid arms below are the tables' own existing
-- UNIQUE constraints, which already refuse a duplicate plain INSERT --
-- these guards change WHICH error a duplicate raises, never WHETHER
-- one is raised. `StrategyRepository.register`'s race-recovery branch
-- re-reads to classify rather than matching on the message text, so a
-- trigger-raised `sqlite3.IntegrityError` is
-- translated into the same typed `DuplicateStrategyVersionError` /
-- `DuplicateMagicNumberError` it produced before.
--
-- DELIBERATELY OUT OF SCOPE: `deals` and `baselines` carry no triggers
-- at all and never declared themselves write-once. Making them so is a
-- new policy decision about mutability, not the repair of a guarantee
-- the schema already states -- see this change's proposal for the
-- follow-up.

CREATE TRIGGER schema_migrations_no_reinsert_existing
BEFORE INSERT ON schema_migrations
WHEN EXISTS (SELECT 1 FROM schema_migrations WHERE version = NEW.version)
BEGIN
    SELECT RAISE(ABORT,
        'schema_migrations rows are write-once: a row for this version already exists');
END;

CREATE TRIGGER backtests_no_reinsert_existing
BEFORE INSERT ON backtests
WHEN EXISTS (SELECT 1 FROM backtests WHERE id = NEW.id OR run_hash = NEW.run_hash)
BEGIN
    SELECT RAISE(ABORT,
        'backtests is write-once: a row with this identity already exists');
END;

CREATE TRIGGER strategies_no_reinsert_existing
BEFORE INSERT ON strategies
WHEN EXISTS (
    SELECT 1 FROM strategies
    WHERE id = NEW.id
       OR (strategy_id = NEW.strategy_id AND version = NEW.version)
       OR magic_number = NEW.magic_number
)
BEGIN
    SELECT RAISE(ABORT,
        'strategies is write-once: a row with this identity already exists');
END;

CREATE TRIGGER transition_log_no_reinsert_existing
BEFORE INSERT ON transition_log
WHEN EXISTS (SELECT 1 FROM transition_log WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'transition_log is append-only: a row with this id already exists');
END;
"""

_MIGRATION_022_ROWID_REINSERT_GUARDS = """
-- RAISE() messages in this migration must be a single string literal,
-- never a `||`-concatenated expression -- see migration 018's comment.
--
-- Change `storage-rowid-reinsert-guards`: additive on top of 001-021.
-- CREATE TRIGGER only, names unused by any earlier migration, so no
-- `sqlite_master` row is superseded.
--
-- WHAT THIS CLOSES, and why migration 021 did not already close it.
-- 021 gave a BEFORE INSERT guard to the four self-declared write-once
-- tables that had NONE. It did not, and could not, fix the guards
-- earlier migrations had already installed. Those test only their
-- DOMAIN key -- `oos_results_one_per_campaign` checks
-- `campaign_id = NEW.campaign_id`, and its siblings likewise -- and
-- omit the rowid.
--
-- `INSERT OR REPLACE` overwrites on ANY uniqueness conflict, so a
-- statement that supplies an EXISTING rowid under a FRESH domain key
-- passes the domain-key guard (no row exists for that key), conflicts
-- on the PRIMARY KEY instead, and REPLACE's conflict-resolution DELETE
-- silently removes the occupying row. With `recursive_triggers` OFF --
-- SQLite's default, hence every connection this codebase did not open
-- -- that DELETE fires no BEFORE DELETE trigger either.
--
-- REPRODUCED on `oos_results`, which is the worst case and the reason
-- this migration exists rather than waiting: two campaigns each driven
-- normally, the first to `OUT_OF_SAMPLE_PASSED` so its single
-- write-once out-of-sample look is spent. One statement supplying the
-- victim's rowid with the attacker's `campaign_id`/`candidate_id`
-- turned `(id=1, campaign=1, candidate=1)` into `(id=1, campaign=2,
-- candidate=2)`. The victim campaign's OOS row was GONE -- its lock
-- silently released, its one look restorable -- and the attacker
-- campaign gained a passing OOS row. That single row is what the whole
-- campaign contract rests on.
--
-- The guards below add ONLY the missing rowid arm. They deliberately do
-- not restate each table's domain-key rule, which its existing trigger
-- already enforces with its own message; duplicating it here would mean
-- two places to keep in step.
--
-- WHY THIS BREAKS NO SANCTIONED PATH. Every production insert into
-- these eight tables is a plain `INSERT INTO` that OMITS the `id`
-- column (verified: zero call sites under `backend/src/rtb` supply it),
-- so `NEW.id` is NULL in a BEFORE INSERT trigger and `id = NEW.id` is
-- never true. No source file contains `INSERT OR REPLACE`,
-- `REPLACE INTO`, `INSERT OR IGNORE` or `ON CONFLICT` in executable
-- SQL.
--
-- NOT IN SCOPE, because they already carry the arm: `audit_results`,
-- `backtests`, `campaigns`, `candidates`, `strategies`,
-- `strategy_designs`, `transition_log`, and `schema_migrations` --
-- whose rowid alias is `version`, not `id`, and whose migration-021
-- guard covers it under that name. A structural test enumerates every
-- table's real INTEGER PRIMARY KEY column and asserts the arm is
-- present, so this list cannot silently drift.

CREATE TRIGGER oos_results_no_reinsert_rowid
BEFORE INSERT ON oos_results
WHEN EXISTS (SELECT 1 FROM oos_results WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'oos_results is write-once: a row with this id already exists');
END;

CREATE TRIGGER approved_packages_no_reinsert_rowid
BEFORE INSERT ON approved_packages
WHEN EXISTS (SELECT 1 FROM approved_packages WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'approved_packages is write-once: a row with this id already exists');
END;

CREATE TRIGGER campaign_robustness_configs_no_reinsert_rowid
BEFORE INSERT ON campaign_robustness_configs
WHEN EXISTS (SELECT 1 FROM campaign_robustness_configs WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'campaign_robustness_configs is write-once: a row with this id already exists');
END;

CREATE TRIGGER campaign_tick_datasets_no_reinsert_rowid
BEFORE INSERT ON campaign_tick_datasets
WHEN EXISTS (SELECT 1 FROM campaign_tick_datasets WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'campaign_tick_datasets is write-once: a row with this id already exists');
END;

CREATE TRIGGER monte_carlo_results_no_reinsert_rowid
BEFORE INSERT ON monte_carlo_results
WHEN EXISTS (SELECT 1 FROM monte_carlo_results WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'monte_carlo_results is write-once: a row with this id already exists');
END;

CREATE TRIGGER optimization_results_no_reinsert_rowid
BEFORE INSERT ON optimization_results
WHEN EXISTS (SELECT 1 FROM optimization_results WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'optimization_results is write-once: a row with this id already exists');
END;

CREATE TRIGGER sensitivity_results_no_reinsert_rowid
BEFORE INSERT ON sensitivity_results
WHEN EXISTS (SELECT 1 FROM sensitivity_results WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'sensitivity_results is write-once: a row with this id already exists');
END;

CREATE TRIGGER walk_forward_results_no_reinsert_rowid
BEFORE INSERT ON walk_forward_results
WHEN EXISTS (SELECT 1 FROM walk_forward_results WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'walk_forward_results is write-once: a row with this id already exists');
END;
"""

_MIGRATION_023_DEALS_APPEND_ONLY = """
-- RAISE() messages in this migration must be a single string literal,
-- never a `||`-concatenated expression -- see migration 018's comment.
--
-- Change `storage-deals-append-only`: additive on top of 001-022.
-- CREATE TRIGGER only, names unused by any earlier migration.
--
-- WHY NOW, AFTER 021 AND 022 DELIBERATELY LEFT IT OUT. Both of those
-- changes recorded `deals` as out of scope on the same honest ground:
-- it carries no triggers and has never DECLARED itself write-once, so
-- constraining it is a new mutability policy rather than the repair of
-- a stated guarantee. That reasoning was right, and the policy has now
-- been decided.
--
-- The evidence that decided it: these rows are never read as a stored
-- RESULT, they are RECOMPUTED into decision evidence, on both systems,
-- every time. Three call sites, all through
-- `DealRepository.list_for_backtest()`:
--
--   * System B, `analytics.baseline.compare_run_to_active_baseline()`
--     runs `compute_deal_analytics()` over the active baseline's deals
--     on each audit, deliberately NOT trusting a persisted snapshot so
--     comparisons always reflect current analytics logic.
--   * System A, `campaign.montecarlo_gate` and the Monte Carlo binding
--     in `orchestrator.driver`, both feed the OOS run's deals through
--     `extract_pnl_series()` into the robustness verdict.
--
-- Nothing stopped those rows from changing: `UPDATE deals SET
-- profit = 0` and `DELETE FROM deals` were both accepted, even through
-- a connection this codebase opened. So a single altered deal silently
-- moves a reference that FUTURE verdicts are measured against, on
-- either system, and the deviation it produces is indistinguishable
-- from a real one.
--
-- WHAT THIS IS NOT. `audit_results.deals_sha256` does NOT cover this
-- table. It hashes the LIVE MT5 window (`mt5client.history.get_deals()`
-- -> `audit.adapter.adapt_live_deals()` -> `_exclude_cash_flow_deals()`
-- -> `audit.identity.compute_deals_sha256()`), which never reads
-- `deals`. Stated explicitly because an earlier draft of this very
-- migration claimed the opposite, and a reader who believes it would
-- expect tampering here to be detectable against a stored hash. It is
-- not: the recompute paths above are the exposure, and none of them
-- compares against a stored digest.
--
-- WHY THIS BREAKS NOTHING. `deals` has exactly ONE writer anywhere
-- under `backend/src/rtb`: the single `INSERT INTO deals` inside
-- `DealRepository.create_many()`, which is the class's only insert
-- method. There is no `UPDATE deals` or `DELETE FROM deals` in the
-- source at all, not even on a re-ingest path -- `ingest_report()`
-- short-circuits on `run_hash` before reaching any deal write. Every
-- insert omits the `id` column, so `NEW.id` is NULL in a BEFORE INSERT
-- trigger and the rowid arm can never fire on a sanctioned write. This
-- is the same append-only shape `candidates` and `transition_log`
-- already carry.
--
-- ON DELETE CASCADE, and why the DELETE guard does not fight it.
-- `deals.backtest_id` REFERENCES `backtests (id) ON DELETE CASCADE`, so
-- deleting a backtest would cascade here. It cannot: `backtests` has
-- carried `backtests_no_delete` since migration 014, so no sanctioned
-- or unsanctioned DELETE of a parent row completes in the first place.
-- The cascade is therefore unreachable, and this trigger never
-- contends with it.
--
-- `baselines` is deliberately still NOT constrained, and the reason is
-- NOT that it is safe. It carries the same class of exposure one hop
-- up: `compare_run_to_active_baseline()` picks WHICH backtest to
-- recompute from by reading the active `baselines` row, and
-- `audit.identity.compute_audit_hash()` takes
-- `active_baseline_identity = str(Baseline.backtest_id)` from it. So
-- repointing a baseline moves the same reference this migration
-- protects the deals of.
--
-- It is excluded because the SHAPE here does not fit, not because the
-- risk is absent. `BaselineRepository.approve()` legitimately issues
-- `UPDATE baselines SET approved = 0` to retire the previous baseline,
-- so an append-only rule of the kind above would refuse a sanctioned
-- write. Constraining `baselines` needs a COLUMN-SCOPED guard that
-- permits the `approved` flip and freezes the rest -- a different
-- design, and its own change. Recorded here so the gap reads as a
-- deferral with a known shape rather than as a table nobody looked at.
-- (At the time of this migration the table is also still empty, which
-- is why it was not urgent; that is a statement about deployment
-- state, not about the design.)

CREATE TRIGGER deals_no_update BEFORE UPDATE ON deals
BEGIN SELECT RAISE(ABORT, 'deals are append-only: UPDATE forbidden'); END;

CREATE TRIGGER deals_no_delete BEFORE DELETE ON deals
BEGIN SELECT RAISE(ABORT, 'deals are append-only: DELETE forbidden'); END;

CREATE TRIGGER deals_no_reinsert_existing
BEFORE INSERT ON deals
WHEN EXISTS (
    SELECT 1 FROM deals
    WHERE id = NEW.id OR (backtest_id = NEW.backtest_id AND seq = NEW.seq)
)
BEGIN
    SELECT RAISE(ABORT,
        'deals are append-only: a row with this identity already exists');
END;
"""

_MIGRATION_024_BASELINES_COLUMN_SCOPED = """
-- RAISE() messages in this migration must be a single string literal,
-- never a `||`-concatenated expression -- see migration 018's comment.
--
-- Change `storage-baselines-column-scoped-guard`: additive on top of
-- 001-023. CREATE TRIGGER only, names unused by any earlier migration.
--
-- WHY 021, 022 AND 023 ALL LEFT THIS TABLE ALONE, AND WHY THAT ENDS
-- HERE. Each of those changes recorded `baselines` as out of scope, and
-- 023 stated the reason precisely: NOT that the table is safe, but that
-- the SHAPE of an append-only rule does not fit it. That was correct.
-- `BaselineRepository.approve()` legitimately issues
-- `UPDATE baselines SET approved = 0` to retire the previous baseline,
-- so a blanket `*_no_update` trigger would refuse a sanctioned write.
--
-- What changed is not the risk, it is the measurement of the legitimate
-- surface. Across the whole repository there is exactly ONE SANCTIONED
-- `UPDATE baselines` statement and ZERO sanctioned
-- `DELETE FROM baselines`. The qualifier is load-bearing: this
-- migration's own test file adds six UPDATEs and one DELETE as forgery
-- probes, so a reader who re-runs the census unqualified will find
-- more than one and think this sentence false.
-- Promotion is never an UPDATE: `approve()`
-- demotes the incumbent and then INSERTs the new row as `approved = 1`,
-- both inside one transaction. So the entire legitimate mutation
-- surface of this table is a single transition, `approved` 1 -> 0, with
-- every other column untouched. A rule that permits exactly that and
-- nothing else is therefore expressible, which is what "the shape does
-- not fit" was waiting on.
--
-- WHAT IS AT STAKE. The active `baselines` row decides WHICH backtest
-- an audit recomputes from -- `analytics.baseline.
-- compare_run_to_active_baseline()` resolves the active row, then runs
-- `compute_deal_analytics()` over that backtest's deals. And
-- `audit.identity.compute_audit_hash()` takes
-- `active_baseline_identity = str(Baseline.backtest_id)` from the same
-- row. That value is NOT a persisted `audit_results` column: it exists
-- only inside the opaque hash, so a repointed baseline leaves no
-- readable trace in the audit record it changed. Migration 023 froze
-- the deals an audit recomputes; this freezes WHICH deals it recomputes.
--
-- WHY `analytics_json` IS FROZEN TOO, THOUGH NOTHING READS IT FOR THE
-- VERDICT. The comparison recomputes from `deals` rather than trusting
-- this column, so freezing it closes no verdict path today. It is
-- frozen because a mutable column that LOOKS like the stored evidence
-- invites exactly the mistaken belief that cost this program a
-- Judgment Day round on migration 023 -- there, a reader would have
-- concluded tampering was detectable against a stored hash when it was
-- not. The sanctioned writer never updates this column, so freezing it
-- costs nothing and removes the ambiguity.

CREATE TRIGGER baselines_no_delete BEFORE DELETE ON baselines
BEGIN SELECT RAISE(ABORT, 'baselines are write-once: DELETE forbidden'); END;

-- The ONLY sanctioned UPDATE.
--
-- A NULL CAN reach this WHEN clause, and the clause does NOT catch it.
-- `NOT NULL` constrains what may be STORED; it says nothing about what
-- `NEW.*` holds inside a BEFORE trigger, which runs before constraint
-- enforcement. So `UPDATE baselines SET approved = 0,
-- analytics_json = NULL` presents a NULL, `NEW.analytics_json =
-- OLD.analytics_json` evaluates to NULL, the conjunction is NULL,
-- `NOT (NULL)` is NULL, and this trigger stays silent. Measured, not
-- reasoned: the statement is refused, but by
-- `NOT NULL constraint failed: baselines.analytics_json`.
--
-- That division of labour is the actual guarantee, and it is worth
-- stating exactly because an earlier draft of this comment claimed the
-- opposite -- that no NULL could let an edit through this clause. The
-- column constraints reject a MALFORMED row; this trigger rejects a
-- WELL-FORMED row whose shape is not the demote. Neither covers the
-- other, and together they leave no accepted write outside the demote.
-- `test_a_null_is_refused_by_the_column_not_the_trigger` pins which one
-- speaks, so a future relaxation of a NOT NULL surfaces as a failure
-- rather than as a silently widened trigger.
CREATE TRIGGER baselines_update_only_demotes
BEFORE UPDATE ON baselines
WHEN NOT (
    OLD.approved = 1
    AND NEW.approved = 0
    AND NEW.id = OLD.id
    AND NEW.strategy_id = OLD.strategy_id
    AND NEW.backtest_id = OLD.backtest_id
    AND NEW.analytics_json = OLD.analytics_json
    AND NEW.created_at_utc = OLD.created_at_utc
)
BEGIN
    SELECT RAISE(ABORT,
        'baselines accept only the demote: approved 1 -> 0, all else unchanged');
END;

-- Both conflict targets an INSERT OR REPLACE can hit: the rowid alias
-- `id`, and the PARTIAL unique index
-- `idx_baselines_one_active_per_strategy ON baselines (strategy_id)
-- WHERE approved = 1` -- which is why the second arm tests BOTH sides'
-- `approved`, not just the strategy. `approve()` demotes the incumbent
-- BEFORE inserting, so no active row exists for that lineage at insert
-- time and this arm never fires on the sanctioned path.
--
-- `NEW.id > 0` IS LOad-BEARING, NOT DEFENSIVE PADDING. When an insert
-- OMITS the rowid alias -- which both writers do -- `NEW.id` inside a
-- BEFORE INSERT trigger is neither NULL nor the rowid the row will
-- eventually get: SQLite 3.50.4 reports -1, a placeholder for
-- "unassigned". Measured, not assumed. A bare `id = NEW.id` arm
-- therefore compares every sanctioned insert against the literal -1,
-- so ONE planted row at that rowid -- `INSERT INTO baselines (id, ...)
-- VALUES (-1, ...)`, which SQLite permits since rowids may be negative
-- -- makes the guard refuse EVERY subsequent legitimate insert. That is
-- a denial of service on baseline approval, reachable by exactly the
-- raw connection this guard exists to resist, and it is the failure
-- mode where a guard becomes the outage.
--
-- Requiring `NEW.id > 0` restricts the arm to an insert that actually
-- SUPPLIED a plausible rowid. It is correct under both readings of the
-- placeholder question: if a future SQLite passed the real
-- about-to-be-assigned rowid instead of -1, that value is by
-- construction unused, so the arm still matches no existing row. No
-- legitimate row here ever carries a non-positive rowid, because
-- production never supplies one at all.
CREATE TRIGGER baselines_no_reinsert_existing
BEFORE INSERT ON baselines
WHEN EXISTS (
    SELECT 1 FROM baselines
    WHERE (NEW.id > 0 AND id = NEW.id)
       OR (strategy_id = NEW.strategy_id AND approved = 1 AND NEW.approved = 1)
)
BEGIN
    SELECT RAISE(ABORT,
        'baselines are write-once: a row with this identity already exists');
END;
"""

_MIGRATION_025_CANDIDATE_BACKTESTS = """
-- RAISE() messages in this migration must be a single string literal,
-- never a `||`-concatenated expression -- see migration 018's comment.
--
-- Change `candidate-backtest-provenance`: additive on top of 001-024.
-- CREATE TABLE + CREATE TRIGGER only, on a name no earlier migration
-- uses, so `_canonical_schema_sha256_after()`'s append-only shape holds.
--
-- WHAT THIS CLOSES. `oos_results.backtest_id` records WHICH backtest a
-- campaign's one out-of-sample look was, and it exists because that
-- backtest is evidence. The in-sample run is evidence in exactly the
-- same sense -- it is the measurement the whole campaign is judged
-- against -- and nothing recorded it. `backtests` carries no candidate
-- and no stage, so a candidate's own in-sample run was UNATTRIBUTABLE:
-- the rows were there, ingested with their deals, and nothing could say
-- which belonged to whom.
--
-- The gap was found by trying to build the approved-for-demo summary
-- page, whose equity curve is meant to span in-sample AND out-of-sample.
-- The OOS half was reachable, the in-sample half was not, and the
-- asymmetry turned out to be an omission rather than a design.
--
-- WHY A NEW TABLE AND NOT A COLUMN ON `candidates`. Migration 002's
-- immutability triggers freeze that row, and `CLAUDE.md` records what
-- that cost the last time someone needed a value there:
-- `lineage_strategy_id` was NULL for every minted candidate and could
-- never be backfilled, which made `APPROVED_FOR_DEMO` structurally
-- unreachable until the write moved to the INSERT itself. A separate
-- table is written when the fact becomes known and is frozen from then
-- on, which is the shape that actually fits.
--
-- KEYED BY (candidate, stage) RATHER THAN A DEDICATED COLUMN, so the
-- smoke run and any later stage can be recorded the same way without a
-- migration each. `UNIQUE` makes one stage of one candidate a single
-- fact, which is what it is: the pipeline runs each exactly once.

CREATE TABLE candidate_backtests (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates (id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    backtest_id INTEGER NOT NULL REFERENCES backtests (id),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE (candidate_id, stage)
) STRICT;

-- WRITE-ONCE, by the same three-part rule migrations 021/022 established
-- and for the same reason: `*_no_update`/`*_no_delete` alone are NOT
-- enough, because `INSERT OR REPLACE` is DELETE + INSERT and with
-- `recursive_triggers` OFF -- SQLite's default -- the internal
-- conflict-resolution DELETE fires no BEFORE DELETE trigger. A
-- `BEFORE INSERT ... WHEN EXISTS` guard runs while the old row is still
-- present and is therefore independent of that PRAGMA.

CREATE TRIGGER candidate_backtests_no_update BEFORE UPDATE ON candidate_backtests
BEGIN SELECT RAISE(ABORT, 'candidate_backtests is write-once: UPDATE forbidden'); END;

CREATE TRIGGER candidate_backtests_no_delete BEFORE DELETE ON candidate_backtests
BEGIN SELECT RAISE(ABORT, 'candidate_backtests is write-once: DELETE forbidden'); END;

CREATE TRIGGER candidate_backtests_one_per_stage
BEFORE INSERT ON candidate_backtests
WHEN EXISTS (
    SELECT 1 FROM candidate_backtests
    WHERE candidate_id = NEW.candidate_id AND stage = NEW.stage
)
BEGIN
    SELECT RAISE(ABORT,
        'candidate_backtests is write-once: this stage is already recorded');
END;

-- THE ROWID ARM, and `NEW.id > 0` in it is load-bearing rather than
-- defensive. `rtb.storage.rowid_audit` records the measurement: SQLite
-- hands a BEFORE INSERT trigger the placeholder rowid -1 when the writer
-- omits the column, and negative rowids are legal, so one planted row at
-- -1 would make an arm written as `WHERE id = NEW.id` refuse every
-- subsequent legitimate insert into this table, permanently.

CREATE TRIGGER candidate_backtests_no_reinsert_rowid
BEFORE INSERT ON candidate_backtests
WHEN NEW.id > 0 AND EXISTS (SELECT 1 FROM candidate_backtests WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'candidate_backtests is write-once: a row with this id already exists');
END;
"""

_MIGRATION_026_BACKTEST_OPENINGS = """
-- Migration 026 -- `backtest_openings`: the account's opening level AND
-- the time it was recorded at.
--
-- RAISE() messages in this migration must be a single string literal,
-- never a `||`-concatenated expression -- see migration 018's comment.
--
-- Change `storage-persist-opening-balance`: additive on top of 001-025.
-- CREATE TABLE + CREATE TRIGGER only, on a name no earlier migration
-- uses, so `_canonical_schema_sha256_after()`'s append-only shape holds.
--
-- WHAT THIS CLOSES. `parse_report()` reads the tester's leading
-- `type='balance'` deposit row into `BacktestReport.opening_balance` and
-- `opening_balance_at`, and its own comment states exactly why both:
-- "the level is derivable from the first deal but the TIME is not -- and
-- the elapsed span is half of what a stagnation figure means".
-- `ingest_report()` then persisted NEITHER. So every consumer reading a
-- balance series back out of `deals` -- the approved-for-demo summary is
-- the one that found this -- had to derive the level arithmetically and
-- could not derive the time at all, and stamped its seed at the FIRST
-- DEAL's timestamp instead. For a report whose deposit predates its
-- first trade, that page and the backtest page then measured the opening
-- stretch from two different instants and reported two different
-- stagnation figures for one run.
--
-- WHY A NEW TABLE AND NOT TWO COLUMNS ON `backtests`. Three reasons, and
-- the third is the one that decides it:
--
--   * `backtests` is write-once (migration 014's `backtests_no_update`),
--     so an ADD COLUMN would leave every already-ingested row NULL
--     forever with no backfill path -- the `lineage_strategy_id` trap
--     `CLAUDE.md` records, which made `APPROVED_FOR_DEMO` structurally
--     unreachable for every minted candidate.
--   * The two values are meaningless apart. `summarize_backtest_report`
--     REFUSES a report carrying one half of the pair rather than
--     dropping it, because a level with no time cannot seed a series and
--     a time with no level cannot either. A row that exists or does not
--     enforces "both or neither" structurally; two nullable columns
--     would restate it as a check somebody has to remember to write.
--   * `ALTER TABLE ... ADD COLUMN` makes SQLite REWRITE the owning
--     table's `sqlite_master.sql`, and `_canonical_schema_sha256_after()`
--     REFUSES that shape as `extra_ddl` -- it would merge the same table
--     twice and write a permanently wrong hash into a write-once ledger
--     row. Its docstring says to extend it before adding a migration of
--     that shape; a new table needs no such extension, and extending the
--     attestation hasher to buy two columns would put the trust root at
--     risk to save a join.
--
-- ONE ROW PER BACKTEST, and both columns NOT NULL: absence is the
-- report having had no leading balance row, which is a real case
-- (`parse_report` leaves both `None`) and is represented by no row.

CREATE TABLE backtest_openings (
    id INTEGER PRIMARY KEY,
    backtest_id INTEGER NOT NULL UNIQUE REFERENCES backtests (id),
    opening_balance REAL NOT NULL,
    opening_balance_at_utc TEXT NOT NULL
) STRICT;

-- WRITE-ONCE, by the same three-part rule migrations 021/022 established
-- and for the same reason: `*_no_update`/`*_no_delete` alone are NOT
-- enough, because `INSERT OR REPLACE` is DELETE + INSERT and with
-- `recursive_triggers` OFF -- SQLite's default -- the internal
-- conflict-resolution DELETE fires no BEFORE DELETE trigger. A
-- `BEFORE INSERT ... WHEN EXISTS` guard runs while the old row is still
-- present and is therefore independent of that PRAGMA.
--
-- It is write-once for the same reason `backtests` is: this pair is the
-- START of the balance series every drawdown and stagnation figure is
-- measured over, so moving it retroactively moves numbers a gate already
-- recorded a verdict against.

CREATE TRIGGER backtest_openings_no_update BEFORE UPDATE ON backtest_openings
BEGIN SELECT RAISE(ABORT, 'backtest_openings is write-once: UPDATE forbidden'); END;

CREATE TRIGGER backtest_openings_no_delete BEFORE DELETE ON backtest_openings
BEGIN SELECT RAISE(ABORT, 'backtest_openings is write-once: DELETE forbidden'); END;

CREATE TRIGGER backtest_openings_one_per_backtest
BEFORE INSERT ON backtest_openings
WHEN EXISTS (
    SELECT 1 FROM backtest_openings WHERE backtest_id = NEW.backtest_id
)
BEGIN
    SELECT RAISE(ABORT,
        'backtest_openings is write-once: this backtest already has an opening');
END;

-- THE ROWID ARM, and `NEW.id > 0` in it is load-bearing rather than
-- defensive. `rtb.storage.rowid_audit` records the measurement: SQLite
-- hands a BEFORE INSERT trigger the placeholder rowid -1 when the writer
-- omits the column, and negative rowids are legal, so one planted row at
-- -1 would make an arm written as `WHERE id = NEW.id` refuse every
-- subsequent legitimate insert into this table, permanently.

CREATE TRIGGER backtest_openings_no_reinsert_rowid
BEFORE INSERT ON backtest_openings
WHEN NEW.id > 0 AND EXISTS (SELECT 1 FROM backtest_openings WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT,
        'backtest_openings is write-once: a row with this id already exists');
END;
"""

_MIGRATION_027_CANDIDATE_BACKTEST_CONTEXT = """
-- Persist the exact input payload and evaluation window behind a
-- candidate-stage association. Existing pre-027 provenance remains
-- readable with NULL context; new sensitivity points must be complete.
ALTER TABLE candidate_backtests
ADD COLUMN inputs_json TEXT CHECK (inputs_json IS NULL OR json_valid(inputs_json));

ALTER TABLE candidate_backtests ADD COLUMN evaluation_from_utc TEXT;

ALTER TABLE candidate_backtests
ADD COLUMN evaluation_to_utc TEXT CHECK (
    (inputs_json IS NULL AND evaluation_from_utc IS NULL AND evaluation_to_utc IS NULL)
    OR
    (inputs_json IS NOT NULL AND evaluation_from_utc IS NOT NULL AND evaluation_to_utc IS NOT NULL)
);

CREATE TRIGGER candidate_backtests_sensitivity_requires_context
BEFORE INSERT ON candidate_backtests
WHEN NEW.stage LIKE 'sensitivity:%' AND (
    NEW.inputs_json IS NULL
    OR NEW.evaluation_from_utc IS NULL
    OR NEW.evaluation_to_utc IS NULL
)
BEGIN
    SELECT RAISE(ABORT,
        'sensitivity candidate_backtests require inputs and evaluation window');
END;
"""

_MIGRATION_028_REPAIR_NON_POSITIVE_ROWID_GUARDS = """
-- Migration 028 is a derived migration recipe rather than a static
-- trigger list. At application/replay time `_migration_sql_for_connection`
-- reads the live schema through `rowid_audit.inspect_rowid_guards`, drops
-- every trigger whose real INTEGER PRIMARY KEY arm lacks `NEW.<pk> > 0`,
-- and recreates it with only that arm qualified. The recipe bytes are
-- script-attested here; the exact SQLite result is schema-attested.
--
-- Keeping discovery in the audit contract prevents a hand-maintained
-- seven-table repair list from drifting when a blessed schema contains
-- another vulnerable guard or a future guard uses a PK not named `id`.
SELECT 1;
"""

_MIGRATION_029_COMPLETE_GUARDED_IDENTITIES = """
-- Migration 029 is a derived migration recipe. At application/replay time it
-- derives every INTEGER PRIMARY KEY and UNIQUE identity for tables that carry
-- self-table write-once guards, then creates a missing guard arm as a separate
-- trigger. The declared recipe bytes and the exact resulting schema are both
-- attested. Ambiguous expression identities are refused before DDL or ledger
-- mutation rather than falsely attested.
SELECT 1;
"""

_MIGRATION_030_MONTE_CARLO_VISUALIZATION_ARTIFACTS = """
-- Additive, optional one-to-one evidence for Monte Carlo results. Existing
-- results intentionally have no row here and remain valid legacy evidence.
CREATE TABLE monte_carlo_visualization_artifacts (
    candidate_id INTEGER PRIMARY KEY
        REFERENCES monte_carlo_results (candidate_id),
    schema_version INTEGER NOT NULL CHECK (schema_version > 0),
    artifact_json TEXT NOT NULL CHECK (length(CAST(artifact_json AS BLOB)) <= 2097152),
    artifact_sha256 TEXT NOT NULL CHECK (
        length(artifact_sha256) = 64 AND artifact_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER monte_carlo_visualization_artifacts_no_update
BEFORE UPDATE ON monte_carlo_visualization_artifacts
BEGIN
    SELECT RAISE(ABORT,
        'monte_carlo_visualization_artifacts is write-once: UPDATE forbidden');
END;

CREATE TRIGGER monte_carlo_visualization_artifacts_no_delete
BEFORE DELETE ON monte_carlo_visualization_artifacts
BEGIN
    SELECT RAISE(ABORT,
        'monte_carlo_visualization_artifacts is write-once: DELETE forbidden');
END;

CREATE TRIGGER monte_carlo_visualization_artifacts_no_reinsert
BEFORE INSERT ON monte_carlo_visualization_artifacts
WHEN NEW.candidate_id > 0 AND EXISTS (
    SELECT 1 FROM monte_carlo_visualization_artifacts
    WHERE candidate_id = NEW.candidate_id
)
BEGIN
    SELECT RAISE(ABORT,
        'monte_carlo_visualization_artifacts is write-once: candidate already exists');
END;
"""

_MIGRATION_031_OPERATOR_JOBS = """
CREATE TABLE operator_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('drive', 'export')),
    state TEXT NOT NULL CHECK (
        state IN ('queued', 'running', 'succeeded', 'refused', 'failed', 'lost')
    ),
    candidate_public_id TEXT NOT NULL,
    campaign_public_id TEXT,
    terminal_id TEXT,
    arguments_json TEXT NOT NULL,
    pid INTEGER,
    process_started_at_utc TEXT,
    executable_path TEXT,
    command_fingerprint TEXT,
    created_at_utc TEXT NOT NULL,
    started_at_utc TEXT,
    finished_at_utc TEXT,
    exit_code INTEGER,
    stdout TEXT,
    stderr TEXT,
    error TEXT,
    result_path TEXT
) STRICT;

CREATE UNIQUE INDEX operator_jobs_one_active_drive_per_terminal
ON operator_jobs (terminal_id)
WHERE kind = 'drive' AND state IN ('queued', 'running');

CREATE UNIQUE INDEX operator_jobs_one_active_export_per_candidate
ON operator_jobs (candidate_public_id)
WHERE kind = 'export' AND state IN ('queued', 'running');
"""

_MIGRATION_032_OPERATOR_DRIVE_SCOPE = """
ALTER TABLE operator_jobs ADD COLUMN owner_kind TEXT;
ALTER TABLE operator_jobs ADD COLUMN owner_name TEXT;

UPDATE operator_jobs
SET owner_kind = 'legacy-unowned'
WHERE state IN ('queued', 'running');

CREATE TRIGGER operator_jobs_no_reinsert_rowid
BEFORE INSERT ON operator_jobs
WHEN NEW.rowid >= 0
 AND EXISTS (SELECT 1 FROM operator_jobs WHERE rowid = NEW.rowid)
BEGIN
    SELECT RAISE(ABORT, 'operator_jobs rowid is write-once');
END;

CREATE TRIGGER operator_jobs_active_owner_required_insert
BEFORE INSERT ON operator_jobs
WHEN NEW.state IN ('queued', 'running')
 AND (NEW.owner_kind IS NULL OR NEW.owner_name IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'active operator job requires persisted ownership');
END;

CREATE TRIGGER operator_jobs_active_owner_required_update
BEFORE UPDATE OF state, owner_kind, owner_name ON operator_jobs
WHEN NEW.state IN ('queued', 'running')
 AND (NEW.owner_kind IS NULL
      OR (NEW.owner_kind != 'legacy-unowned' AND NEW.owner_name IS NULL))
BEGIN
    SELECT RAISE(ABORT, 'active operator job requires persisted ownership');
END;

CREATE TRIGGER operator_jobs_drive_scope_insert
BEFORE INSERT ON operator_jobs
WHEN NEW.kind = 'drive' AND NEW.state IN ('queued', 'running')
 AND EXISTS (
    SELECT 1 FROM operator_jobs AS active
    WHERE active.kind = 'drive' AND active.state IN ('queued', 'running')
      AND (active.terminal_id = NEW.terminal_id
        OR active.campaign_public_id = NEW.campaign_public_id
        OR active.candidate_public_id = NEW.candidate_public_id)
 )
BEGIN
    SELECT RAISE(ABORT, 'active drive scope conflict');
END;

CREATE TRIGGER operator_jobs_drive_scope_update
BEFORE UPDATE OF kind, state, terminal_id, campaign_public_id, candidate_public_id
ON operator_jobs
WHEN NEW.kind = 'drive' AND NEW.state IN ('queued', 'running')
 AND (
    OLD.state NOT IN ('queued', 'running')
    OR OLD.kind != NEW.kind
    OR OLD.terminal_id IS NOT NEW.terminal_id
    OR OLD.campaign_public_id IS NOT NEW.campaign_public_id
    OR OLD.candidate_public_id IS NOT NEW.candidate_public_id
 )
 AND EXISTS (
    SELECT 1 FROM operator_jobs AS active
    WHERE active.id != OLD.id AND active.kind = 'drive'
      AND active.state IN ('queued', 'running')
      AND (active.terminal_id = NEW.terminal_id
        OR active.campaign_public_id = NEW.campaign_public_id
        OR active.candidate_public_id = NEW.candidate_public_id)
 )
BEGIN
    SELECT RAISE(ABORT, 'active drive scope conflict');
END;
"""

_MIGRATION_033_TESTER_EXECUTION_PROFILES = """
CREATE TABLE tester_execution_profiles (
    id INTEGER PRIMARY KEY,
    schema_version INTEGER NOT NULL CHECK (schema_version > 0),
    model INTEGER NOT NULL CHECK (model IN (0, 1, 2, 4)),
    profile_json TEXT NOT NULL,
    profile_sha256 TEXT NOT NULL UNIQUE CHECK (length(profile_sha256) = 64),
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE campaign_execution_profiles (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL UNIQUE REFERENCES campaigns(id),
    profile_id INTEGER NOT NULL REFERENCES tester_execution_profiles(id),
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER tester_execution_profiles_no_update
BEFORE UPDATE ON tester_execution_profiles
BEGIN
    SELECT RAISE(ABORT, 'tester execution profile rows are write-once');
END;
CREATE TRIGGER tester_execution_profiles_no_delete
BEFORE DELETE ON tester_execution_profiles
BEGIN
    SELECT RAISE(ABORT, 'tester execution profile rows are write-once');
END;
CREATE TRIGGER tester_execution_profiles_no_reinsert_existing
BEFORE INSERT ON tester_execution_profiles
WHEN EXISTS (
    SELECT 1 FROM tester_execution_profiles
    WHERE profile_sha256 = NEW.profile_sha256
)
BEGIN
    SELECT RAISE(ABORT, 'tester execution profile identity is write-once');
END;
CREATE TRIGGER tester_execution_profiles_no_reinsert_rowid
BEFORE INSERT ON tester_execution_profiles
WHEN NEW.id > 0
 AND EXISTS (SELECT 1 FROM tester_execution_profiles WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'tester execution profile rowid is write-once');
END;

CREATE TRIGGER campaign_execution_profiles_no_update
BEFORE UPDATE ON campaign_execution_profiles
BEGIN
    SELECT RAISE(ABORT, 'campaign execution profile bindings are write-once');
END;
CREATE TRIGGER campaign_execution_profiles_no_delete
BEFORE DELETE ON campaign_execution_profiles
BEGIN
    SELECT RAISE(ABORT, 'campaign execution profile bindings are write-once');
END;
CREATE TRIGGER campaign_execution_profiles_no_reinsert_existing
BEFORE INSERT ON campaign_execution_profiles
WHEN EXISTS (
    SELECT 1 FROM campaign_execution_profiles
    WHERE campaign_id = NEW.campaign_id
)
BEGIN
    SELECT RAISE(ABORT, 'campaign execution profile binding is write-once');
END;
CREATE TRIGGER campaign_execution_profiles_no_reinsert_rowid
BEFORE INSERT ON campaign_execution_profiles
WHEN NEW.id > 0
 AND EXISTS (SELECT 1 FROM campaign_execution_profiles WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'campaign execution profile binding rowid is write-once');
END;
"""

_MIGRATION_034_PROFESSIONAL_EVIDENCE = """
CREATE TABLE tester_execution_receipts (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    stage TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK (attempt > 0),
    profile_sha256 TEXT NOT NULL CHECK (length(profile_sha256) = 64),
    receipt_json TEXT NOT NULL,
    receipt_sha256 TEXT NOT NULL UNIQUE CHECK (length(receipt_sha256) = 64),
    verdict TEXT NOT NULL CHECK (verdict IN ('PASS','FAIL','INCONCLUSIVE')),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE(candidate_id, stage, attempt)
) STRICT;

CREATE TABLE optimization_trials (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    pass_number INTEGER NOT NULL CHECK (pass_number > 0),
    ordinal INTEGER NOT NULL CHECK (ordinal > 0),
    parameters_json TEXT NOT NULL,
    window_from_utc TEXT NOT NULL,
    window_to_utc TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    tester_receipt_json TEXT NOT NULL,
    tester_receipt_sha256 TEXT NOT NULL CHECK (length(tester_receipt_sha256) = 64),
    verdict TEXT NOT NULL CHECK (verdict IN ('PASS','FAIL','INCONCLUSIVE','SELECTED')),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE(candidate_id, pass_number, ordinal)
) STRICT;

CREATE TABLE professional_approval_evidence (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates(id),
    policy_json TEXT NOT NULL,
    lineage_json TEXT NOT NULL,
    lineage_sha256 TEXT NOT NULL UNIQUE CHECK (length(lineage_sha256) = 64),
    tester_profile_status TEXT NOT NULL,
    statistical_status TEXT NOT NULL,
    causality_status TEXT NOT NULL,
    walk_forward_status TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER tester_execution_receipts_no_update BEFORE UPDATE ON tester_execution_receipts
BEGIN SELECT RAISE(ABORT, 'tester execution receipts are write-once'); END;
CREATE TRIGGER tester_execution_receipts_no_delete BEFORE DELETE ON tester_execution_receipts
BEGIN SELECT RAISE(ABORT, 'tester execution receipts are write-once'); END;
CREATE TRIGGER optimization_trials_no_update BEFORE UPDATE ON optimization_trials
BEGIN SELECT RAISE(ABORT, 'optimization trials are write-once'); END;
CREATE TRIGGER optimization_trials_no_delete BEFORE DELETE ON optimization_trials
BEGIN SELECT RAISE(ABORT, 'optimization trials are write-once'); END;
CREATE TRIGGER professional_approval_evidence_no_update
BEFORE UPDATE ON professional_approval_evidence
BEGIN SELECT RAISE(ABORT, 'professional approval evidence is write-once'); END;
CREATE TRIGGER professional_approval_evidence_no_delete
BEFORE DELETE ON professional_approval_evidence
BEGIN SELECT RAISE(ABORT, 'professional approval evidence is write-once'); END;
"""

_MIGRATION_035_CAUSALITY_AND_TRUE_WALK_FORWARD = """
CREATE TABLE causal_validation_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates(id),
    verdict TEXT NOT NULL CHECK (verdict IN ('PASS','REJECT','INCONCLUSIVE')),
    evidence_json TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL UNIQUE CHECK (length(evidence_sha256) = 64),
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE true_walk_forward_results (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates(id),
    mode TEXT NOT NULL CHECK (mode IN ('ROLLING','ANCHORED')),
    config_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    result_sha256 TEXT NOT NULL UNIQUE CHECK (length(result_sha256) = 64),
    verdict TEXT NOT NULL CHECK (verdict IN ('PASS','FAIL','INCONCLUSIVE')),
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER causal_validation_results_no_update BEFORE UPDATE ON causal_validation_results
BEGIN SELECT RAISE(ABORT, 'causal validation evidence is write-once'); END;
CREATE TRIGGER causal_validation_results_no_delete BEFORE DELETE ON causal_validation_results
BEGIN SELECT RAISE(ABORT, 'causal validation evidence is write-once'); END;
CREATE TRIGGER true_walk_forward_results_no_update BEFORE UPDATE ON true_walk_forward_results
BEGIN SELECT RAISE(ABORT, 'true walk-forward evidence is write-once'); END;
CREATE TRIGGER true_walk_forward_results_no_delete BEFORE DELETE ON true_walk_forward_results
BEGIN SELECT RAISE(ABORT, 'true walk-forward evidence is write-once'); END;
CREATE TRIGGER true_walk_forward_config_pinned_per_campaign
BEFORE INSERT ON true_walk_forward_results
WHEN EXISTS (
    SELECT 1 FROM true_walk_forward_results
    WHERE campaign_id=NEW.campaign_id AND config_json <> NEW.config_json
)
BEGIN SELECT RAISE(ABORT, 'true walk-forward config is pinned per campaign'); END;
"""

_MIGRATION_036_RESEARCH_REQUESTS = """
ALTER TABLE operator_jobs ADD COLUMN action TEXT;
ALTER TABLE operator_jobs ADD COLUMN request_public_id TEXT;
ALTER TABLE operator_jobs ADD COLUMN intent_sha256 TEXT;
ALTER TABLE operator_jobs ADD COLUMN idempotency_key TEXT;
UPDATE operator_jobs SET action=kind WHERE action IS NULL;
CREATE UNIQUE INDEX operator_jobs_idempotency_key_unique
ON operator_jobs(idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE TRIGGER operator_jobs_idempotency_identity_insert
BEFORE INSERT ON operator_jobs
WHEN NEW.idempotency_key IS NOT NULL AND EXISTS (
    SELECT 1 FROM operator_jobs WHERE idempotency_key=NEW.idempotency_key
)
BEGIN SELECT RAISE(ABORT, 'operator job idempotency identity is write-once'); END;

CREATE TRIGGER true_walk_forward_results_no_reinsert_identity
BEFORE INSERT ON true_walk_forward_results
WHEN (NEW.id > 0 AND EXISTS (
        SELECT 1 FROM true_walk_forward_results WHERE id=NEW.id
    ))
 OR EXISTS (SELECT 1 FROM true_walk_forward_results WHERE candidate_id=NEW.candidate_id)
 OR EXISTS (SELECT 1 FROM true_walk_forward_results WHERE result_sha256=NEW.result_sha256)
BEGIN SELECT RAISE(ABORT, 'true walk-forward identities are write-once'); END;

CREATE TABLE research_requests (
    id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    original_instruction TEXT NOT NULL,
    instruction_sha256 TEXT NOT NULL CHECK (length(instruction_sha256) = 64),
    normalized_request_json TEXT NOT NULL,
    design_json TEXT,
    assumptions_json TEXT NOT NULL,
    ambiguities_json TEXT NOT NULL,
    provider_metadata_json TEXT NOT NULL,
    execution_mode TEXT NOT NULL CHECK (execution_mode IN ('AUTOMATIC','STAGED')),
    stage TEXT NOT NULL CHECK (
        stage IN ('CLARIFICATION_REQUIRED','REQUEST_VALIDATED','READY_FOR_AUTHORING')
    ),
    design_id TEXT,
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE research_request_checkpoints (
    id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES research_requests(id),
    ordinal INTEGER NOT NULL CHECK (ordinal > 0),
    stage TEXT NOT NULL CHECK (
        stage IN ('CLARIFICATION_REQUIRED','REQUEST_VALIDATED','READY_FOR_AUTHORING')
    ),
    artifact_json TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL CHECK (length(artifact_sha256) = 64),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE(request_id, ordinal),
    UNIQUE(request_id, stage)
) STRICT;

CREATE TABLE research_request_actions (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE,
    idempotency_key TEXT NOT NULL UNIQUE,
    action TEXT NOT NULL CHECK (action IN ('CREATE','ADVANCE')),
    request_id INTEGER NOT NULL REFERENCES research_requests(id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    intent_sha256 TEXT NOT NULL CHECK (length(intent_sha256) = 64),
    outcome_stage TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER research_requests_identity_write_once
BEFORE UPDATE OF request_id, campaign_id, original_instruction, instruction_sha256,
 normalized_request_json, design_json, assumptions_json, ambiguities_json,
 provider_metadata_json, execution_mode, created_at_utc
ON research_requests
BEGIN SELECT RAISE(ABORT, 'research request identity is write-once'); END;
CREATE TRIGGER research_requests_no_reinsert_identity
BEFORE INSERT ON research_requests
WHEN (NEW.id > 0 AND EXISTS (SELECT 1 FROM research_requests WHERE id=NEW.id))
 OR EXISTS (SELECT 1 FROM research_requests WHERE request_id=NEW.request_id)
BEGIN SELECT RAISE(ABORT, 'research request identities are write-once'); END;
CREATE TRIGGER research_requests_no_delete BEFORE DELETE ON research_requests
BEGIN SELECT RAISE(ABORT, 'research requests are append-only'); END;
CREATE TRIGGER research_request_checkpoints_no_reinsert_identity
BEFORE INSERT ON research_request_checkpoints
WHEN (NEW.id > 0 AND EXISTS (
        SELECT 1 FROM research_request_checkpoints WHERE id=NEW.id
    ))
 OR EXISTS (
        SELECT 1 FROM research_request_checkpoints
        WHERE request_id=NEW.request_id AND ordinal=NEW.ordinal
    )
 OR EXISTS (
        SELECT 1 FROM research_request_checkpoints
        WHERE request_id=NEW.request_id AND stage=NEW.stage
    )
BEGIN SELECT RAISE(ABORT, 'research request checkpoint identities are write-once'); END;
CREATE TRIGGER research_request_checkpoints_no_update
BEFORE UPDATE ON research_request_checkpoints
BEGIN SELECT RAISE(ABORT, 'research request checkpoints are write-once'); END;
CREATE TRIGGER research_request_checkpoints_no_delete
BEFORE DELETE ON research_request_checkpoints
BEGIN SELECT RAISE(ABORT, 'research request checkpoints are write-once'); END;
CREATE TRIGGER research_request_actions_no_reinsert_identity
BEFORE INSERT ON research_request_actions
WHEN (NEW.id > 0 AND EXISTS (SELECT 1 FROM research_request_actions WHERE id=NEW.id))
 OR EXISTS (SELECT 1 FROM research_request_actions WHERE job_id=NEW.job_id)
 OR EXISTS (
        SELECT 1 FROM research_request_actions WHERE idempotency_key=NEW.idempotency_key
    )
BEGIN SELECT RAISE(ABORT, 'research request action identities are write-once'); END;
CREATE TRIGGER research_request_actions_no_update BEFORE UPDATE ON research_request_actions
BEGIN SELECT RAISE(ABORT, 'research request actions are write-once'); END;
CREATE TRIGGER research_request_actions_no_delete BEFORE DELETE ON research_request_actions
BEGIN SELECT RAISE(ABORT, 'research request actions are write-once'); END;
"""

_MIGRATION_037_PROFILE_CAPTURE = """
CREATE TABLE execution_profile_fields (profile_id INTEGER NOT NULL REFERENCES tester_execution_profiles(id), field_name TEXT NOT NULL, value_json TEXT NOT NULL, source_kind TEXT NOT NULL CHECK (source_kind IN ('observed','declared')), source_identity TEXT NOT NULL, captured_at_utc TEXT NOT NULL, verification TEXT NOT NULL, PRIMARY KEY (profile_id, field_name)) STRICT; CREATE TABLE execution_profile_supersessions (old_profile_id INTEGER NOT NULL REFERENCES tester_execution_profiles(id), new_profile_id INTEGER NOT NULL REFERENCES tester_execution_profiles(id), reason TEXT NOT NULL, actor_declaration TEXT NOT NULL, recorded_at_utc TEXT NOT NULL, PRIMARY KEY (old_profile_id, new_profile_id), CHECK (old_profile_id != new_profile_id)) STRICT; CREATE TABLE terminal_profile_operations (id TEXT PRIMARY KEY, terminal_id TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('active','succeeded','blocked','failed')), owner_name TEXT NOT NULL, created_at_utc TEXT NOT NULL, finished_at_utc TEXT, error TEXT) STRICT;
CREATE UNIQUE INDEX terminal_profile_operations_one_active ON terminal_profile_operations(terminal_id) WHERE state = 'active';
CREATE TRIGGER terminal_profile_operations_drive_guard BEFORE INSERT ON terminal_profile_operations WHEN NEW.state = 'active' AND EXISTS (SELECT 1 FROM operator_jobs WHERE kind = 'drive' AND state IN ('queued','running') AND terminal_id = NEW.terminal_id) BEGIN SELECT RAISE(ABORT, 'terminal has an active drive'); END;
CREATE TRIGGER operator_jobs_capture_guard BEFORE INSERT ON operator_jobs WHEN NEW.kind = 'drive' AND NEW.state IN ('queued','running') AND EXISTS (SELECT 1 FROM terminal_profile_operations WHERE state = 'active' AND terminal_id = NEW.terminal_id) BEGIN SELECT RAISE(ABORT, 'terminal has an active profile capture'); END;
CREATE TRIGGER operator_jobs_capture_update_guard BEFORE UPDATE OF kind,state,terminal_id ON operator_jobs WHEN NEW.kind = 'drive' AND NEW.state IN ('queued','running') AND EXISTS (SELECT 1 FROM terminal_profile_operations WHERE state = 'active' AND terminal_id = NEW.terminal_id) BEGIN SELECT RAISE(ABORT, 'terminal has an active profile capture'); END;
CREATE TRIGGER execution_profile_fields_no_update BEFORE UPDATE ON execution_profile_fields BEGIN SELECT RAISE(ABORT, 'execution profile provenance is write-once'); END; CREATE TRIGGER execution_profile_fields_no_delete BEFORE DELETE ON execution_profile_fields BEGIN SELECT RAISE(ABORT, 'execution profile provenance is write-once'); END; CREATE TRIGGER execution_profile_fields_no_reinsert BEFORE INSERT ON execution_profile_fields WHEN EXISTS (SELECT 1 FROM execution_profile_fields WHERE (profile_id=NEW.profile_id AND field_name=NEW.field_name) OR rowid=NEW.rowid) BEGIN SELECT RAISE(ABORT, 'execution profile provenance is write-once'); END;
CREATE TRIGGER execution_profile_supersessions_no_update BEFORE UPDATE ON execution_profile_supersessions BEGIN SELECT RAISE(ABORT, 'execution profile supersession is write-once'); END; CREATE TRIGGER execution_profile_supersessions_no_delete BEFORE DELETE ON execution_profile_supersessions BEGIN SELECT RAISE(ABORT, 'execution profile supersession is write-once'); END; CREATE TRIGGER execution_profile_supersessions_no_reinsert BEFORE INSERT ON execution_profile_supersessions WHEN EXISTS (SELECT 1 FROM execution_profile_supersessions WHERE (old_profile_id=NEW.old_profile_id AND new_profile_id=NEW.new_profile_id) OR rowid=NEW.rowid) BEGIN SELECT RAISE(ABORT, 'execution profile supersession is write-once'); END;
CREATE TRIGGER terminal_profile_operations_no_reinsert BEFORE INSERT ON terminal_profile_operations WHEN EXISTS (SELECT 1 FROM terminal_profile_operations WHERE id=NEW.id OR rowid=NEW.rowid OR (terminal_id=NEW.terminal_id AND state='active' AND NEW.state='active')) BEGIN SELECT RAISE(ABORT, 'terminal profile operation identities are write-once'); END;
"""  # noqa: E501

_MIGRATION_038_PROFESSIONAL_ATTEMPTS = """
CREATE TABLE professional_stage_attempts (attempt_id TEXT PRIMARY KEY CHECK(length(attempt_id)=64), candidate_id INTEGER NOT NULL REFERENCES candidates(id), stage TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>0), state TEXT NOT NULL CHECK(state IN ('DISPATCHED','COMMITTED')), identity_json TEXT NOT NULL, outcome_json TEXT, receipt_json TEXT, receipt_sha256 TEXT UNIQUE CHECK(receipt_sha256 IS NULL OR length(receipt_sha256)=64), verdict TEXT CHECK(verdict IN ('PASS','FAIL','INCONCLUSIVE')), dispatched_at_utc TEXT NOT NULL, committed_at_utc TEXT, execution_claim_token TEXT UNIQUE CHECK(execution_claim_token IS NULL OR length(execution_claim_token)=64), execution_claimed_at_utc TEXT, UNIQUE(candidate_id,stage,ordinal)) STRICT;
CREATE TRIGGER professional_stage_attempts_dispatch_only BEFORE INSERT ON professional_stage_attempts WHEN NEW.state!='DISPATCHED' OR NEW.outcome_json IS NOT NULL OR NEW.verdict IS NOT NULL OR NEW.receipt_json IS NOT NULL OR NEW.receipt_sha256 IS NOT NULL OR NEW.committed_at_utc IS NOT NULL OR NEW.execution_claim_token IS NOT NULL OR NEW.execution_claimed_at_utc IS NOT NULL BEGIN SELECT RAISE(ABORT,'professional attempt initial state must be an empty DISPATCHED reservation'); END;
CREATE TRIGGER professional_stage_attempts_no_delete BEFORE DELETE ON professional_stage_attempts BEGIN SELECT RAISE(ABORT,'professional attempts are append-only'); END;
CREATE TRIGGER professional_stage_attempts_commit_once BEFORE UPDATE ON professional_stage_attempts WHEN NOT ((OLD.state='DISPATCHED' AND NEW.state='DISPATCHED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.outcome_json IS NULL AND NEW.outcome_json IS NULL AND OLD.receipt_json IS NULL AND NEW.receipt_json IS NULL AND OLD.receipt_sha256 IS NULL AND NEW.receipt_sha256 IS NULL AND OLD.verdict IS NULL AND NEW.verdict IS NULL AND OLD.committed_at_utc IS NULL AND NEW.committed_at_utc IS NULL AND OLD.execution_claim_token IS NULL AND NEW.execution_claim_token IS NOT NULL AND length(NEW.execution_claim_token)=64 AND OLD.execution_claimed_at_utc IS NULL AND NEW.execution_claimed_at_utc IS NOT NULL) OR (OLD.state='DISPATCHED' AND NEW.state='COMMITTED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.execution_claim_token IS NOT NULL AND NEW.execution_claim_token=OLD.execution_claim_token AND OLD.execution_claimed_at_utc IS NOT NULL AND NEW.execution_claimed_at_utc=OLD.execution_claimed_at_utc AND NEW.outcome_json IS NOT NULL AND NEW.verdict IS NOT NULL AND NEW.committed_at_utc IS NOT NULL AND (NEW.verdict!='PASS' OR (NEW.receipt_json IS NOT NULL AND NEW.receipt_sha256 IS NOT NULL)))) BEGIN SELECT RAISE(ABORT,'professional attempt transition is write-once'); END;
CREATE TRIGGER professional_stage_attempts_no_reinsert BEFORE INSERT ON professional_stage_attempts WHEN EXISTS(SELECT 1 FROM professional_stage_attempts WHERE attempt_id=NEW.attempt_id OR (candidate_id=NEW.candidate_id AND stage=NEW.stage AND ordinal=NEW.ordinal) OR receipt_sha256=NEW.receipt_sha256 OR execution_claim_token=NEW.execution_claim_token OR (NEW.rowid>0 AND rowid=NEW.rowid)) BEGIN SELECT RAISE(ABORT,'professional attempt identity is write-once'); END;
"""  # noqa: E501
_MIGRATION_039_CAUSAL_AUTHORITY = """
CREATE TABLE candidate_causal_authorities (candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id), campaign_id INTEGER NOT NULL REFERENCES campaigns(id), candidate_key TEXT NOT NULL, design_sha256 TEXT NOT NULL CHECK(length(design_sha256)=64), code_sha256 TEXT NOT NULL CHECK(length(code_sha256)=64), campaign_profile_sha256 TEXT NOT NULL CHECK(length(campaign_profile_sha256)=64), runtime_profile_sha256 TEXT NOT NULL CHECK(length(runtime_profile_sha256)=64), server_timezone TEXT NOT NULL, manifest_json TEXT NOT NULL, authority_sha256 TEXT UNIQUE NOT NULL CHECK(length(authority_sha256)=64), recorded_at_utc TEXT NOT NULL) STRICT;
CREATE TRIGGER candidate_causal_authorities_no_update BEFORE UPDATE ON candidate_causal_authorities BEGIN SELECT RAISE(ABORT,'causal authority is write-once'); END; CREATE TRIGGER candidate_causal_authorities_no_delete BEFORE DELETE ON candidate_causal_authorities BEGIN SELECT RAISE(ABORT,'causal authority is write-once'); END; CREATE TRIGGER candidate_causal_authorities_no_reinsert BEFORE INSERT ON candidate_causal_authorities WHEN EXISTS(SELECT 1 FROM candidate_causal_authorities WHERE (NEW.candidate_id>0 AND candidate_id=NEW.candidate_id) OR authority_sha256=NEW.authority_sha256) BEGIN SELECT RAISE(ABORT,'causal authority is write-once'); END;
"""  # noqa: E501
_MIGRATION_040_TRUE_WALK_FORWARD_CHECKPOINTS = """
CREATE TABLE true_walk_forward_checkpoints (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    kind TEXT NOT NULL CHECK(kind IN ('PLAN','CLAIM','RECOVERY','TRIAL','SELECTION','VALIDATION')),
    fold_index INTEGER NOT NULL CHECK(fold_index >= -1),
    ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL UNIQUE CHECK(length(payload_sha256)=64),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE(candidate_id,kind,fold_index,ordinal)
) STRICT;
CREATE TRIGGER true_walk_forward_checkpoints_no_update BEFORE UPDATE ON true_walk_forward_checkpoints BEGIN SELECT RAISE(ABORT,'true walk-forward checkpoints are write-once'); END;
CREATE TRIGGER true_walk_forward_checkpoints_no_delete BEFORE DELETE ON true_walk_forward_checkpoints BEGIN SELECT RAISE(ABORT,'true walk-forward checkpoints are write-once'); END;
CREATE TRIGGER true_walk_forward_checkpoints_no_reinsert BEFORE INSERT ON true_walk_forward_checkpoints WHEN (NEW.id>0 AND EXISTS(SELECT 1 FROM true_walk_forward_checkpoints WHERE id=NEW.id)) OR EXISTS(SELECT 1 FROM true_walk_forward_checkpoints WHERE candidate_id=NEW.candidate_id AND kind=NEW.kind AND fold_index=NEW.fold_index AND ordinal=NEW.ordinal) OR EXISTS(SELECT 1 FROM true_walk_forward_checkpoints WHERE payload_sha256=NEW.payload_sha256) BEGIN SELECT RAISE(ABORT,'true walk-forward checkpoint identity is write-once'); END;
CREATE TRIGGER true_walk_forward_plan_pinned_per_campaign BEFORE INSERT ON true_walk_forward_checkpoints WHEN NEW.kind='PLAN' AND EXISTS(SELECT 1 FROM true_walk_forward_checkpoints AS prior JOIN candidates AS old_candidate ON old_candidate.id=prior.candidate_id JOIN candidates AS new_candidate ON new_candidate.id=NEW.candidate_id WHERE prior.kind='PLAN' AND old_candidate.campaign_id=new_candidate.campaign_id AND json_extract(prior.payload_json,'$.config')<>json_extract(NEW.payload_json,'$.config')) BEGIN SELECT RAISE(ABORT,'true walk-forward plan is pinned per campaign'); END;
"""  # noqa: E501
_MIGRATION_041_GENERATION_ATTEMPT_AUTHORITY = """
CREATE TABLE generation_attempts (attempt_id TEXT PRIMARY KEY CHECK(length(attempt_id)=64), design_id TEXT NOT NULL REFERENCES strategy_designs(design_id), candidate_key TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>0), generation_input_sha256 TEXT NOT NULL CHECK(length(generation_input_sha256)=64), state TEXT NOT NULL CHECK(state IN ('ALLOCATED','SEEDED','SUCCEEDED','FAILED','ABORTED')), recorded_at_utc TEXT NOT NULL, terminal_at_utc TEXT, UNIQUE(design_id,ordinal), UNIQUE(candidate_key,ordinal)) STRICT;
CREATE TABLE generation_seeds (attempt_id TEXT PRIMARY KEY REFERENCES generation_attempts(attempt_id), source_text TEXT NOT NULL, source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64), plan_json TEXT NOT NULL, plan_sha256 TEXT NOT NULL CHECK(length(plan_sha256)=64), seed_sha256 TEXT UNIQUE NOT NULL CHECK(length(seed_sha256)=64), recorded_at_utc TEXT NOT NULL) STRICT;
CREATE TABLE generation_code_authorities (attempt_id TEXT PRIMARY KEY REFERENCES generation_attempts(attempt_id), seed_sha256 TEXT UNIQUE NOT NULL CHECK(length(seed_sha256)=64), ex5_sha256 TEXT UNIQUE NOT NULL CHECK(length(ex5_sha256)=64), recorded_at_utc TEXT NOT NULL) STRICT;
CREATE TABLE successful_generations (candidate_key TEXT PRIMARY KEY, attempt_id TEXT UNIQUE NOT NULL REFERENCES generation_attempts(attempt_id), recorded_at_utc TEXT NOT NULL) STRICT;
CREATE TRIGGER generation_attempts_no_delete BEFORE DELETE ON generation_attempts BEGIN SELECT RAISE(ABORT,'generation attempts are append-only'); END;
CREATE TRIGGER generation_attempts_transition_only BEFORE UPDATE ON generation_attempts WHEN NOT (OLD.state IN ('ALLOCATED','SEEDED') AND NEW.state IN ('SEEDED','SUCCEEDED','FAILED','ABORTED') AND OLD.attempt_id=NEW.attempt_id AND OLD.design_id=NEW.design_id AND OLD.candidate_key=NEW.candidate_key AND OLD.ordinal=NEW.ordinal AND OLD.generation_input_sha256=NEW.generation_input_sha256 AND OLD.recorded_at_utc=NEW.recorded_at_utc AND ((NEW.state='SEEDED' AND NEW.terminal_at_utc IS NULL) OR (NEW.state!='SEEDED' AND NEW.terminal_at_utc IS NOT NULL))) BEGIN SELECT RAISE(ABORT,'generation attempt transition is invalid'); END;
CREATE TRIGGER generation_seeds_no_update BEFORE UPDATE ON generation_seeds BEGIN SELECT RAISE(ABORT,'generation seed is write-once'); END; CREATE TRIGGER generation_seeds_no_delete BEFORE DELETE ON generation_seeds BEGIN SELECT RAISE(ABORT,'generation seed is write-once'); END;
CREATE TRIGGER generation_code_authorities_no_update BEFORE UPDATE ON generation_code_authorities BEGIN SELECT RAISE(ABORT,'generation code authority is write-once'); END; CREATE TRIGGER generation_code_authorities_no_delete BEFORE DELETE ON generation_code_authorities BEGIN SELECT RAISE(ABORT,'generation code authority is write-once'); END;
CREATE TRIGGER successful_generations_no_update BEFORE UPDATE ON successful_generations BEGIN SELECT RAISE(ABORT,'successful generation selection is write-once'); END; CREATE TRIGGER successful_generations_no_delete BEFORE DELETE ON successful_generations BEGIN SELECT RAISE(ABORT,'successful generation selection is write-once'); END;
"""  # noqa: E501

_MIGRATION_042_FINAL_OOS_AUTHORITY = """
CREATE TABLE final_oos_owners (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaigns(id),
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    root_attempt_id TEXT UNIQUE NOT NULL REFERENCES professional_stage_attempts(attempt_id),
    recorded_at_utc TEXT NOT NULL
) STRICT;
CREATE TRIGGER final_oos_owners_no_update BEFORE UPDATE ON final_oos_owners
BEGIN SELECT RAISE(ABORT,'final OOS ownership is append-only'); END;
CREATE TRIGGER final_oos_owners_no_delete BEFORE DELETE ON final_oos_owners
BEGIN SELECT RAISE(ABORT,'final OOS ownership is append-only'); END;

CREATE TABLE final_oos_recoveries (
    attempt_id TEXT PRIMARY KEY REFERENCES professional_stage_attempts(attempt_id),
    kind TEXT NOT NULL CHECK(kind IN ('SEALED','ABANDONED')),
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT UNIQUE NOT NULL CHECK(length(payload_sha256)=64),
    authority_sha256 TEXT UNIQUE NOT NULL CHECK(length(authority_sha256)=64),
    replacement_attempt_id TEXT UNIQUE,
    recorded_at_utc TEXT NOT NULL,
    CHECK((kind='SEALED' AND replacement_attempt_id IS NULL) OR
          (kind='ABANDONED' AND replacement_attempt_id IS NOT NULL))
) STRICT;
CREATE TRIGGER final_oos_recoveries_no_update BEFORE UPDATE ON final_oos_recoveries
BEGIN SELECT RAISE(ABORT,'final OOS recovery is append-only'); END;
CREATE TRIGGER final_oos_recoveries_no_delete BEFORE DELETE ON final_oos_recoveries
BEGIN SELECT RAISE(ABORT,'final OOS recovery is append-only'); END;

CREATE TABLE final_oos_bindings (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaigns(id),
    candidate_id INTEGER UNIQUE NOT NULL REFERENCES candidates(id),
    attempt_id TEXT UNIQUE NOT NULL REFERENCES professional_stage_attempts(attempt_id),
    receipt_sha256 TEXT UNIQUE NOT NULL CHECK(length(receipt_sha256)=64),
    report_sha256 TEXT NOT NULL CHECK(length(report_sha256)=64),
    outcome_sha256 TEXT NOT NULL CHECK(length(outcome_sha256)=64),
    backtest_id INTEGER UNIQUE NOT NULL REFERENCES backtests(id),
    run_hash TEXT UNIQUE NOT NULL CHECK(length(run_hash)=64),
    oos_result_id INTEGER UNIQUE NOT NULL REFERENCES oos_results(id),
    metrics_sha256 TEXT NOT NULL CHECK(length(metrics_sha256)=64),
    authority_sha256 TEXT UNIQUE NOT NULL CHECK(length(authority_sha256)=64),
    recorded_at_utc TEXT NOT NULL
) STRICT;
CREATE TRIGGER final_oos_bindings_no_update BEFORE UPDATE ON final_oos_bindings
BEGIN SELECT RAISE(ABORT,'final OOS binding is append-only'); END;
CREATE TRIGGER final_oos_bindings_no_delete BEFORE DELETE ON final_oos_bindings
BEGIN SELECT RAISE(ABORT,'final OOS binding is append-only'); END;
"""  # noqa: E501

_MIGRATION_043_STAGED_OPTIMIZATION_AUTHORITY = """
CREATE TABLE staged_optimization_plans (candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id), plan_json TEXT NOT NULL, plan_sha256 TEXT UNIQUE NOT NULL CHECK(length(plan_sha256)=64), recorded_at_utc TEXT NOT NULL) STRICT;
CREATE TRIGGER staged_plans_profile_bound BEFORE INSERT ON staged_optimization_plans WHEN NOT EXISTS(SELECT 1 FROM candidates c JOIN campaign_execution_profiles p ON p.campaign_id=c.campaign_id WHERE c.id=NEW.candidate_id) BEGIN SELECT RAISE(ABORT,'staged optimization requires a profile-bound candidate'); END;
CREATE TRIGGER staged_plans_no_reinsert BEFORE INSERT ON staged_optimization_plans WHEN EXISTS(SELECT 1 FROM staged_optimization_plans WHERE (NEW.candidate_id>0 AND candidate_id=NEW.candidate_id) OR plan_sha256=NEW.plan_sha256) BEGIN SELECT RAISE(ABORT,'staged optimization plan is append-only'); END;

CREATE TABLE staged_attempt_dispatches (dispatch_id TEXT PRIMARY KEY CHECK(length(dispatch_id)=64), candidate_id INTEGER NOT NULL REFERENCES candidates(id), plan_sha256 TEXT NOT NULL REFERENCES staged_optimization_plans(plan_sha256), stage TEXT NOT NULL CHECK(stage IN ('SCREENING_MODEL1_M1_OHLC','DECISIVE_MODEL4','WFO_SELECTION_MODEL4')), point_ordinal INTEGER NOT NULL CHECK(point_ordinal>=0), attempt_ordinal INTEGER NOT NULL CHECK(attempt_ordinal>0), identity_json TEXT NOT NULL, identity_sha256 TEXT UNIQUE NOT NULL CHECK(length(identity_sha256)=64), search_cost_charge INTEGER NOT NULL CHECK(search_cost_charge=1), dispatched_at_utc TEXT NOT NULL, UNIQUE(candidate_id,stage,point_ordinal,attempt_ordinal)) STRICT;
CREATE TABLE staged_attempt_claims (dispatch_id TEXT PRIMARY KEY REFERENCES staged_attempt_dispatches(dispatch_id), claim_token TEXT UNIQUE NOT NULL CHECK(length(claim_token)=64), owner_json TEXT NOT NULL, claimed_at_utc TEXT NOT NULL) STRICT;
CREATE TABLE staged_attempt_outcomes (dispatch_id TEXT PRIMARY KEY REFERENCES staged_attempt_dispatches(dispatch_id), status TEXT NOT NULL CHECK(status IN ('PASS','FAIL','INCONCLUSIVE')), outcome_json TEXT NOT NULL, outcome_sha256 TEXT UNIQUE NOT NULL CHECK(length(outcome_sha256)=64), receipt_json TEXT, receipt_sha256 TEXT UNIQUE CHECK(receipt_sha256 IS NULL OR length(receipt_sha256)=64), recorded_at_utc TEXT NOT NULL, CHECK((status='PASS')=(receipt_json IS NOT NULL AND receipt_sha256 IS NOT NULL))) STRICT;
CREATE TRIGGER staged_outcomes_require_claim BEFORE INSERT ON staged_attempt_outcomes WHEN NOT EXISTS(SELECT 1 FROM staged_attempt_claims WHERE dispatch_id=NEW.dispatch_id) BEGIN SELECT RAISE(ABORT,'staged outcome requires a durable claim'); END;
CREATE TRIGGER staged_outcomes_no_reinsert BEFORE INSERT ON staged_attempt_outcomes WHEN EXISTS(SELECT 1 FROM staged_attempt_outcomes WHERE dispatch_id=NEW.dispatch_id OR outcome_sha256=NEW.outcome_sha256 OR (NEW.receipt_sha256 IS NOT NULL AND receipt_sha256=NEW.receipt_sha256) OR (NEW.rowid>0 AND rowid=NEW.rowid)) BEGIN SELECT RAISE(ABORT,'staged outcome is append-only'); END;
CREATE TABLE staged_attempt_recoveries (dispatch_id TEXT NOT NULL REFERENCES staged_attempt_dispatches(dispatch_id), ordinal INTEGER NOT NULL CHECK(ordinal>0), kind TEXT NOT NULL CHECK(kind IN ('SEALED','ABANDONED')), payload_json TEXT NOT NULL, payload_sha256 TEXT UNIQUE NOT NULL CHECK(length(payload_sha256)=64), replacement_dispatch_id TEXT UNIQUE REFERENCES staged_attempt_dispatches(dispatch_id), recorded_at_utc TEXT NOT NULL, PRIMARY KEY(dispatch_id,ordinal), CONSTRAINT staged_recovery_replacement CHECK((kind='SEALED' AND replacement_dispatch_id IS NULL) OR (kind='ABANDONED' AND replacement_dispatch_id IS NOT NULL AND replacement_dispatch_id<>dispatch_id))) STRICT;

CREATE TABLE staged_promotions (candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id), plan_sha256 TEXT UNIQUE NOT NULL REFERENCES staged_optimization_plans(plan_sha256), screening_root_sha256 TEXT UNIQUE NOT NULL CHECK(length(screening_root_sha256)=64), policy_json TEXT NOT NULL, shortlist_json TEXT NOT NULL, promotion_sha256 TEXT UNIQUE NOT NULL CHECK(length(promotion_sha256)=64), recorded_at_utc TEXT NOT NULL) STRICT;
CREATE TABLE staged_decisive_results (candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id), promotion_sha256 TEXT UNIQUE NOT NULL REFERENCES staged_promotions(promotion_sha256), decisive_root_sha256 TEXT UNIQUE NOT NULL CHECK(length(decisive_root_sha256)=64), result_json TEXT NOT NULL, result_sha256 TEXT UNIQUE NOT NULL CHECK(length(result_sha256)=64), recorded_at_utc TEXT NOT NULL) STRICT;

CREATE TRIGGER staged_plans_no_update BEFORE UPDATE ON staged_optimization_plans BEGIN SELECT RAISE(ABORT,'staged plans are append-only'); END; CREATE TRIGGER staged_plans_no_delete BEFORE DELETE ON staged_optimization_plans BEGIN SELECT RAISE(ABORT,'staged plans are append-only'); END;
CREATE TRIGGER staged_dispatches_no_update BEFORE UPDATE ON staged_attempt_dispatches BEGIN SELECT RAISE(ABORT,'staged dispatches are append-only'); END; CREATE TRIGGER staged_dispatches_no_delete BEFORE DELETE ON staged_attempt_dispatches BEGIN SELECT RAISE(ABORT,'staged dispatches are append-only'); END;
CREATE TRIGGER staged_claims_no_update BEFORE UPDATE ON staged_attempt_claims BEGIN SELECT RAISE(ABORT,'staged claims are append-only'); END; CREATE TRIGGER staged_claims_no_delete BEFORE DELETE ON staged_attempt_claims BEGIN SELECT RAISE(ABORT,'staged claims are append-only'); END;
CREATE TRIGGER staged_outcomes_no_update BEFORE UPDATE ON staged_attempt_outcomes BEGIN SELECT RAISE(ABORT,'staged outcomes are append-only'); END; CREATE TRIGGER staged_outcomes_no_delete BEFORE DELETE ON staged_attempt_outcomes BEGIN SELECT RAISE(ABORT,'staged outcomes are append-only'); END;
CREATE TRIGGER staged_recoveries_no_update BEFORE UPDATE ON staged_attempt_recoveries BEGIN SELECT RAISE(ABORT,'staged recoveries are append-only'); END; CREATE TRIGGER staged_recoveries_no_delete BEFORE DELETE ON staged_attempt_recoveries BEGIN SELECT RAISE(ABORT,'staged recoveries are append-only'); END;
CREATE TRIGGER staged_promotions_no_update BEFORE UPDATE ON staged_promotions BEGIN SELECT RAISE(ABORT,'staged promotions are append-only'); END; CREATE TRIGGER staged_promotions_no_delete BEFORE DELETE ON staged_promotions BEGIN SELECT RAISE(ABORT,'staged promotions are append-only'); END;
CREATE TRIGGER staged_decisive_no_update BEFORE UPDATE ON staged_decisive_results BEGIN SELECT RAISE(ABORT,'staged decisive results are append-only'); END; CREATE TRIGGER staged_decisive_no_delete BEFORE DELETE ON staged_decisive_results BEGIN SELECT RAISE(ABORT,'staged decisive results are append-only'); END;
"""  # noqa: E501

_MIGRATION_044_CAMPAIGN_TRUE_WALK_FORWARD_CONFIG = """
CREATE TABLE campaign_true_walk_forward_configs (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaigns(id),
    config_json TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;
CREATE TRIGGER campaign_true_walk_forward_configs_no_update
BEFORE UPDATE ON campaign_true_walk_forward_configs
BEGIN SELECT RAISE(ABORT,'campaign true walk-forward config is write-once'); END;
CREATE TRIGGER campaign_true_walk_forward_configs_no_delete
BEFORE DELETE ON campaign_true_walk_forward_configs
BEGIN SELECT RAISE(ABORT,'campaign true walk-forward config is write-once'); END;
CREATE TRIGGER campaign_true_walk_forward_configs_no_reinsert
BEFORE INSERT ON campaign_true_walk_forward_configs
WHEN NEW.campaign_id > 0 AND EXISTS (
    SELECT 1 FROM campaign_true_walk_forward_configs
    WHERE campaign_id = NEW.campaign_id
)
BEGIN SELECT RAISE(ABORT,'campaign true walk-forward config is write-once'); END;
"""

_MIGRATION_045_SENSITIVITY_PRE_OOS_PERSISTENCE = """
-- Replace only the sensitivity state-binding trigger. The table's UNIQUE/FK
-- constraints and write-once triggers remain the already-attested v44 definitions.
DROP TRIGGER sensitivity_results_insert_requires_walk_forward_passed_candidate;

CREATE TRIGGER sensitivity_results_insert_requires_optimized_or_walk_forward_passed_candidate
BEFORE INSERT ON sensitivity_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id
      AND state IN ('OPTIMIZED', 'WALK_FORWARD_PASSED')
)
BEGIN SELECT RAISE(ABORT,
    'sensitivity_results insert requires candidate in OPTIMIZED or WALK_FORWARD_PASSED state'); END;
"""

_MIGRATION_046_OOS_DISPATCH_OWNERS = """
CREATE TABLE oos_dispatch_owners (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaigns(id),
    candidate_id INTEGER UNIQUE NOT NULL REFERENCES candidates(id),
    recorded_at_utc TEXT NOT NULL
) STRICT;
INSERT INTO oos_dispatch_owners (campaign_id,candidate_id,recorded_at_utc)
SELECT campaign_id,candidate_id,recorded_at_utc
FROM (
    SELECT campaign_id,candidate_id,recorded_at_utc,
           ROW_NUMBER() OVER (PARTITION BY campaign_id
               ORDER BY authority,recorded_at_utc,candidate_id) AS owner_rank
    FROM (
    SELECT campaign_id,candidate_id,recorded_at_utc,1 AS authority FROM oos_results
    UNION ALL
    SELECT campaign_id,candidate_id,recorded_at_utc,2 FROM final_oos_owners
    UNION ALL
    SELECT c.campaign_id,c.id,cb.recorded_at_utc,3 FROM candidate_backtests AS cb
    JOIN candidates AS c ON c.id=cb.candidate_id WHERE cb.stage='out-of-sample'
    )
)
WHERE owner_rank=1;
CREATE TRIGGER oos_dispatch_owners_candidate_scope BEFORE INSERT ON oos_dispatch_owners
WHEN NOT EXISTS(SELECT 1 FROM candidates WHERE id=NEW.candidate_id
    AND campaign_id=NEW.campaign_id)
BEGIN SELECT RAISE(ABORT,'OOS dispatch owner requires its campaign candidate'); END;
CREATE TRIGGER oos_dispatch_owners_no_update BEFORE UPDATE ON oos_dispatch_owners
BEGIN SELECT RAISE(ABORT,'OOS dispatch ownership is append-only'); END;
CREATE TRIGGER oos_dispatch_owners_no_delete BEFORE DELETE ON oos_dispatch_owners
BEGIN SELECT RAISE(ABORT,'OOS dispatch ownership is append-only'); END;
CREATE TRIGGER oos_results_claim_dispatch_owner BEFORE INSERT ON oos_results BEGIN
    INSERT INTO oos_dispatch_owners SELECT NEW.campaign_id,NEW.candidate_id,NEW.recorded_at_utc
    WHERE NOT EXISTS(SELECT 1 FROM oos_dispatch_owners WHERE campaign_id=NEW.campaign_id);
    SELECT RAISE(ABORT,'OOS result differs from dispatch owner') WHERE NOT EXISTS(
        SELECT 1 FROM oos_dispatch_owners
        WHERE campaign_id=NEW.campaign_id AND candidate_id=NEW.candidate_id);
END;
CREATE TRIGGER final_oos_owner_claims_dispatch BEFORE INSERT ON final_oos_owners BEGIN
    INSERT INTO oos_dispatch_owners SELECT NEW.campaign_id,NEW.candidate_id,NEW.recorded_at_utc
    WHERE NOT EXISTS(SELECT 1 FROM oos_dispatch_owners WHERE campaign_id=NEW.campaign_id);
    SELECT RAISE(ABORT,'final OOS owner differs from dispatch owner') WHERE NOT EXISTS(
        SELECT 1 FROM oos_dispatch_owners
        WHERE campaign_id=NEW.campaign_id AND candidate_id=NEW.candidate_id);
END;
"""

_MIGRATION_047_PRE_OOS_ROBUSTNESS_RESULTS = """
-- Admit independently frozen robustness evidence before the final OOS look.
-- Existing write-once, ownership, and UPDATE-side evidence guards are unchanged.
DROP TRIGGER walk_forward_results_insert_requires_oos_passed_candidate;
CREATE TRIGGER walk_forward_results_insert_requires_optimized_or_oos_passed_candidate
BEFORE INSERT ON walk_forward_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates WHERE id=NEW.candidate_id
    AND state IN ('OPTIMIZED','OUT_OF_SAMPLE_PASSED')
)
BEGIN SELECT RAISE(ABORT,
    'walk_forward_results insert requires candidate in OPTIMIZED or OUT_OF_SAMPLE_PASSED state');
END;

DROP TRIGGER monte_carlo_results_insert_requires_sensitivity_passed_candidate;
CREATE TRIGGER monte_carlo_results_insert_requires_optimized_or_sensitivity_passed_candidate
BEFORE INSERT ON monte_carlo_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates WHERE id=NEW.candidate_id
    AND state IN ('OPTIMIZED','SENSITIVITY_PASSED')
)
BEGIN SELECT RAISE(ABORT,
    'monte_carlo_results insert requires candidate in OPTIMIZED or SENSITIVITY_PASSED state');
END;
"""

_MIGRATION_048_DURABLE_STAGED_EXECUTION_JOBS = """
DROP TRIGGER terminal_profile_operations_drive_guard;
DROP TRIGGER operator_jobs_capture_guard;
DROP TRIGGER operator_jobs_capture_update_guard;
DROP TRIGGER operator_jobs_active_owner_required_insert;
DROP TRIGGER operator_jobs_active_owner_required_update;
DROP TRIGGER operator_jobs_drive_scope_insert;
DROP TRIGGER operator_jobs_drive_scope_update;
DROP TRIGGER operator_jobs_idempotency_identity_insert;
DROP TRIGGER operator_jobs_no_reinsert_rowid;
DROP INDEX operator_jobs_one_active_drive_per_terminal;
DROP INDEX operator_jobs_one_active_export_per_candidate;
DROP INDEX operator_jobs_idempotency_key_unique;

CREATE TABLE operator_jobs_v48 (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('drive', 'export', 'staged_execution')),
    state TEXT NOT NULL CHECK (
        state IN ('queued', 'running', 'succeeded', 'refused', 'failed', 'lost')
    ),
    candidate_public_id TEXT NOT NULL, campaign_public_id TEXT, terminal_id TEXT,
    arguments_json TEXT NOT NULL, pid INTEGER, process_started_at_utc TEXT,
    executable_path TEXT, command_fingerprint TEXT, created_at_utc TEXT NOT NULL,
    started_at_utc TEXT, finished_at_utc TEXT, exit_code INTEGER, stdout TEXT,
    stderr TEXT, error TEXT, result_path TEXT, owner_kind TEXT, owner_name TEXT,
    action TEXT, request_public_id TEXT, intent_sha256 TEXT, idempotency_key TEXT,
    deadline_at_utc TEXT, heartbeat_at_utc TEXT,
    CHECK (kind != 'staged_execution' OR deadline_at_utc IS NOT NULL),
    CHECK (state != 'running' OR heartbeat_at_utc IS NOT NULL)
) STRICT;
INSERT INTO operator_jobs_v48 (
    id,kind,state,candidate_public_id,campaign_public_id,terminal_id,arguments_json,pid,
    process_started_at_utc,executable_path,command_fingerprint,created_at_utc,started_at_utc,
    finished_at_utc,exit_code,stdout,stderr,error,result_path,owner_kind,owner_name,action,
    request_public_id,intent_sha256,idempotency_key,deadline_at_utc,heartbeat_at_utc
)
SELECT id,kind,state,candidate_public_id,campaign_public_id,terminal_id,arguments_json,pid,
    process_started_at_utc,executable_path,command_fingerprint,created_at_utc,started_at_utc,
    finished_at_utc,exit_code,stdout,stderr,error,result_path,owner_kind,owner_name,action,
    request_public_id,intent_sha256,idempotency_key,NULL,
    CASE WHEN state='running' THEN COALESCE(started_at_utc,created_at_utc) ELSE NULL END
FROM operator_jobs;
DROP TABLE operator_jobs;
ALTER TABLE operator_jobs_v48 RENAME TO operator_jobs;

CREATE UNIQUE INDEX operator_jobs_one_active_execution_per_terminal ON operator_jobs(terminal_id)
WHERE kind IN ('drive','staged_execution') AND state IN ('queued','running');
CREATE UNIQUE INDEX operator_jobs_one_active_export_per_candidate
ON operator_jobs(candidate_public_id)
WHERE kind='export' AND state IN ('queued','running');
CREATE UNIQUE INDEX operator_jobs_idempotency_key_unique ON operator_jobs(idempotency_key)
WHERE idempotency_key IS NOT NULL;
CREATE TRIGGER operator_jobs_no_reinsert_rowid BEFORE INSERT ON operator_jobs
WHEN NEW.rowid>=0 AND EXISTS(SELECT 1 FROM operator_jobs WHERE rowid=NEW.rowid)
BEGIN SELECT RAISE(ABORT,'operator_jobs rowid is write-once'); END;
CREATE TRIGGER operator_jobs_active_owner_required_insert BEFORE INSERT ON operator_jobs
WHEN NEW.state IN ('queued','running') AND (NEW.owner_kind IS NULL OR NEW.owner_name IS NULL)
BEGIN SELECT RAISE(ABORT,'active operator job requires persisted ownership'); END;
CREATE TRIGGER operator_jobs_active_owner_required_update
BEFORE UPDATE OF state,owner_kind,owner_name ON operator_jobs
WHEN NEW.state IN ('queued','running') AND (NEW.owner_kind IS NULL OR
 (NEW.owner_kind!='legacy-unowned' AND NEW.owner_name IS NULL))
BEGIN SELECT RAISE(ABORT,'active operator job requires persisted ownership'); END;
CREATE TRIGGER operator_jobs_execution_scope_insert BEFORE INSERT ON operator_jobs
WHEN NEW.kind IN ('drive','staged_execution') AND NEW.state IN ('queued','running') AND EXISTS(
 SELECT 1 FROM operator_jobs a WHERE a.kind IN ('drive','staged_execution')
 AND a.state IN ('queued','running') AND (a.terminal_id=NEW.terminal_id OR
 a.campaign_public_id=NEW.campaign_public_id OR a.candidate_public_id=NEW.candidate_public_id))
BEGIN SELECT RAISE(ABORT,'active execution scope conflict'); END;
CREATE TRIGGER operator_jobs_execution_scope_update
BEFORE UPDATE OF kind,state,terminal_id,campaign_public_id,candidate_public_id ON operator_jobs
WHEN NEW.kind IN ('drive','staged_execution') AND NEW.state IN ('queued','running') AND EXISTS(
 SELECT 1 FROM operator_jobs a WHERE a.id!=OLD.id AND a.kind IN ('drive','staged_execution')
 AND a.state IN ('queued','running') AND (a.terminal_id=NEW.terminal_id OR
 a.campaign_public_id=NEW.campaign_public_id OR a.candidate_public_id=NEW.candidate_public_id))
BEGIN SELECT RAISE(ABORT,'active execution scope conflict'); END;
CREATE TRIGGER operator_jobs_idempotency_identity_insert BEFORE INSERT ON operator_jobs
WHEN NEW.idempotency_key IS NOT NULL AND EXISTS(
 SELECT 1 FROM operator_jobs WHERE idempotency_key=NEW.idempotency_key)
BEGIN SELECT RAISE(ABORT,'operator job idempotency identity is write-once'); END;
CREATE TRIGGER operator_jobs_deadline_immutable BEFORE UPDATE OF deadline_at_utc ON operator_jobs
WHEN OLD.deadline_at_utc IS NOT NEW.deadline_at_utc
BEGIN SELECT RAISE(ABORT,'operator job deadline is immutable'); END;
CREATE TRIGGER operator_jobs_heartbeat_monotonic BEFORE UPDATE OF heartbeat_at_utc ON operator_jobs
WHEN OLD.heartbeat_at_utc IS NOT NULL AND NEW.heartbeat_at_utc<=OLD.heartbeat_at_utc
BEGIN SELECT RAISE(ABORT,'operator job heartbeat must advance'); END;
CREATE TRIGGER operator_jobs_capture_guard BEFORE INSERT ON operator_jobs
WHEN NEW.kind IN ('drive','staged_execution') AND NEW.state IN ('queued','running') AND EXISTS(
 SELECT 1 FROM terminal_profile_operations WHERE state='active' AND terminal_id=NEW.terminal_id)
BEGIN SELECT RAISE(ABORT,'terminal has an active profile capture'); END;
CREATE TRIGGER operator_jobs_capture_update_guard
BEFORE UPDATE OF kind,state,terminal_id ON operator_jobs
WHEN NEW.kind IN ('drive','staged_execution') AND NEW.state IN ('queued','running') AND EXISTS(
 SELECT 1 FROM terminal_profile_operations WHERE state='active' AND terminal_id=NEW.terminal_id)
BEGIN SELECT RAISE(ABORT,'terminal has an active profile capture'); END;
CREATE TRIGGER terminal_profile_operations_drive_guard BEFORE INSERT ON terminal_profile_operations
WHEN NEW.state='active' AND EXISTS(SELECT 1 FROM operator_jobs WHERE
 kind IN ('drive','staged_execution') AND state IN ('queued','running')
 AND terminal_id=NEW.terminal_id)
BEGIN SELECT RAISE(ABORT,'terminal has an active execution'); END;
"""

_MIGRATION_049_DURABLE_DRIVE_DEADLINES = """
CREATE TRIGGER operator_jobs_drive_deadline_required_insert BEFORE INSERT ON operator_jobs
WHEN NEW.kind='drive' AND NEW.deadline_at_utc IS NULL
BEGIN SELECT RAISE(ABORT,'drive execution requires a durable deadline'); END;
"""

_MIGRATION_050_STAGED_PROMOTION_LINEAGE_IDENTITY = """
CREATE TABLE staged_promotions_v50 (
    candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id),
    plan_sha256 TEXT UNIQUE NOT NULL REFERENCES staged_optimization_plans(plan_sha256),
    screening_root_sha256 TEXT NOT NULL CHECK(length(screening_root_sha256)=64),
    policy_json TEXT NOT NULL,
    shortlist_json TEXT NOT NULL,
    promotion_sha256 TEXT NOT NULL CHECK(length(promotion_sha256)=64),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE(candidate_id,promotion_sha256)
) STRICT;
INSERT INTO staged_promotions_v50
SELECT candidate_id,plan_sha256,screening_root_sha256,policy_json,shortlist_json,
       promotion_sha256,recorded_at_utc
FROM staged_promotions;

CREATE TABLE staged_decisive_results_v50 (
    candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id),
    promotion_sha256 TEXT NOT NULL,
    decisive_root_sha256 TEXT NOT NULL CHECK(length(decisive_root_sha256)=64),
    result_json TEXT NOT NULL,
    result_sha256 TEXT NOT NULL CHECK(length(result_sha256)=64),
    recorded_at_utc TEXT NOT NULL,
    FOREIGN KEY(candidate_id,promotion_sha256)
        REFERENCES staged_promotions_v50(candidate_id,promotion_sha256)
) STRICT;
INSERT INTO staged_decisive_results_v50
SELECT candidate_id,promotion_sha256,decisive_root_sha256,result_json,result_sha256,
       recorded_at_utc
FROM staged_decisive_results;

DROP TABLE staged_decisive_results;
DROP TABLE staged_promotions;
ALTER TABLE staged_promotions_v50 RENAME TO staged_promotions;
ALTER TABLE staged_decisive_results_v50 RENAME TO staged_decisive_results;
CREATE TRIGGER staged_promotions_no_update BEFORE UPDATE ON staged_promotions
BEGIN SELECT RAISE(ABORT,'staged promotions are append-only'); END;
CREATE TRIGGER staged_promotions_no_delete BEFORE DELETE ON staged_promotions
BEGIN SELECT RAISE(ABORT,'staged promotions are append-only'); END;
CREATE TRIGGER staged_decisive_no_update BEFORE UPDATE ON staged_decisive_results
BEGIN SELECT RAISE(ABORT,'staged decisive results are append-only'); END;
CREATE TRIGGER staged_decisive_no_delete BEFORE DELETE ON staged_decisive_results
BEGIN SELECT RAISE(ABORT,'staged decisive results are append-only'); END;
"""

_MIGRATION_051_FAILED_DRIVE_RECOVERY = """
CREATE TABLE drive_recoveries (
    root_job_id TEXT NOT NULL REFERENCES operator_jobs(id),
    predecessor_job_id TEXT PRIMARY KEY REFERENCES operator_jobs(id),
    successor_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>0),
    replacement_idempotency_key TEXT NOT NULL UNIQUE,
    created_at_utc TEXT NOT NULL,
    UNIQUE(root_job_id,ordinal)
) STRICT;
CREATE TRIGGER drive_recoveries_no_update BEFORE UPDATE ON drive_recoveries
BEGIN SELECT RAISE(ABORT,'drive recoveries are append-only'); END;
CREATE TRIGGER drive_recoveries_no_delete BEFORE DELETE ON drive_recoveries
BEGIN SELECT RAISE(ABORT,'drive recoveries are append-only'); END;
CREATE TRIGGER drive_recoveries_no_reinsert BEFORE INSERT ON drive_recoveries
WHEN EXISTS(SELECT 1 FROM drive_recoveries WHERE
 (root_job_id=NEW.root_job_id AND ordinal=NEW.ordinal) OR successor_job_id=NEW.successor_job_id
 OR replacement_idempotency_key=NEW.replacement_idempotency_key)
BEGIN SELECT RAISE(ABORT,'drive recovery identity is write-once'); END;
CREATE TRIGGER drive_recoveries_valid_predecessor BEFORE INSERT ON drive_recoveries
WHEN NOT EXISTS(SELECT 1 FROM operator_jobs WHERE id=NEW.predecessor_job_id
 AND kind='drive' AND state='failed' AND owner_kind='windows-job' AND owner_name IS NOT NULL)
BEGIN SELECT RAISE(ABORT,'drive recovery requires a failed owned predecessor'); END;
CREATE TRIGGER drive_recoveries_valid_chain BEFORE INSERT ON drive_recoveries
WHEN NOT ((NEW.ordinal=1 AND NEW.root_job_id=NEW.predecessor_job_id) OR EXISTS(
 SELECT 1 FROM drive_recoveries WHERE root_job_id=NEW.root_job_id
 AND successor_job_id=NEW.predecessor_job_id AND ordinal=NEW.ordinal-1))
BEGIN SELECT RAISE(ABORT,'drive recovery lineage is not contiguous'); END;
CREATE TRIGGER drive_recoveries_valid_successor BEFORE INSERT ON drive_recoveries
WHEN NOT EXISTS(SELECT 1 FROM operator_jobs p JOIN operator_jobs s
 ON s.id=NEW.successor_job_id WHERE p.id=NEW.predecessor_job_id AND s.kind='drive'
 AND s.state='queued' AND s.action='drive_recovery' AND s.candidate_public_id=p.candidate_public_id
 AND s.campaign_public_id IS p.campaign_public_id AND s.terminal_id IS p.terminal_id
 AND s.arguments_json=p.arguments_json AND s.intent_sha256 IS p.intent_sha256
 AND s.deadline_at_utc IS p.deadline_at_utc AND s.idempotency_key=NEW.replacement_idempotency_key)
BEGIN SELECT RAISE(ABORT,'drive recovery successor does not inherit predecessor authority'); END;
"""

_MIGRATION_052_REAL_TICK_ADMISSION_POLICY = """
ALTER TABLE campaign_robustness_configs ADD COLUMN real_tick_admission_policy TEXT NOT NULL
DEFAULT 'legacy-unspecified'
CHECK(real_tick_admission_policy IN ('legacy-unspecified','real-ticks-only'));
"""

_MIGRATION_053_PROFILE_CAPTURE_DEADLINES = """
CREATE TABLE terminal_profile_capture_authorities (
 operation_id TEXT PRIMARY KEY REFERENCES terminal_profile_operations(id),
 budget_microseconds INTEGER NOT NULL
 CHECK(budget_microseconds>0 AND budget_microseconds<=604800000000),
 deadline_at_utc TEXT NOT NULL
) STRICT;
CREATE TRIGGER terminal_profile_capture_authorities_no_update BEFORE UPDATE
ON terminal_profile_capture_authorities
BEGIN SELECT RAISE(ABORT,'profile capture deadline authority is write-once'); END;
CREATE TRIGGER terminal_profile_capture_authorities_no_delete BEFORE DELETE
ON terminal_profile_capture_authorities
BEGIN SELECT RAISE(ABORT,'profile capture deadline authority is append-only'); END;
CREATE TABLE terminal_profile_capture_progress (
 operation_id TEXT NOT NULL REFERENCES terminal_profile_operations(id),
 ordinal INTEGER NOT NULL CHECK(ordinal>=0),
 window_start_utc TEXT NOT NULL,
 window_end_utc TEXT NOT NULL,
 chunk_index INTEGER NOT NULL CHECK(chunk_index>=0),
 observed_count INTEGER NOT NULL CHECK(observed_count>=0),
 recorded_at_utc TEXT NOT NULL,
 PRIMARY KEY(operation_id,ordinal)
) STRICT;
CREATE TRIGGER terminal_profile_capture_progress_no_update BEFORE UPDATE
ON terminal_profile_capture_progress
BEGIN SELECT RAISE(ABORT,'profile capture progress is append-only'); END;
CREATE TRIGGER terminal_profile_capture_progress_no_delete BEFORE DELETE
ON terminal_profile_capture_progress
BEGIN SELECT RAISE(ABORT,'profile capture progress is append-only'); END;
"""

_MIGRATION_054_DRIVE_RECOVERY_ROWID_GUARD = """
DROP TRIGGER drive_recoveries_no_reinsert;
CREATE TRIGGER drive_recoveries_no_reinsert BEFORE INSERT ON drive_recoveries
WHEN EXISTS(SELECT 1 FROM drive_recoveries WHERE
 (NEW.rowid > 0 AND rowid=NEW.rowid)
 OR (root_job_id=NEW.root_job_id AND ordinal=NEW.ordinal)
 OR successor_job_id=NEW.successor_job_id
 OR replacement_idempotency_key=NEW.replacement_idempotency_key)
BEGIN SELECT RAISE(ABORT,'drive recovery identity is write-once'); END;
"""

_MIGRATION_055_OPERATOR_JOB_PROGRESS = """
CREATE TABLE operator_job_progress (
    job_id TEXT NOT NULL REFERENCES operator_jobs(id),
    sequence INTEGER NOT NULL CHECK(sequence > 0),
    activity_id TEXT NOT NULL CHECK(length(activity_id) > 0),
    phase TEXT NOT NULL CHECK(phase IN (
        'MT5_EXECUTION', 'INDEPENDENT_TICK_EVIDENCE', 'COMPLETE'
    )),
    completed_units INTEGER NOT NULL CHECK(completed_units >= 0),
    total_units INTEGER CHECK(
        total_units IS NULL OR (
            total_units >= 0 AND completed_units <= total_units
        )
    ),
    unit TEXT NOT NULL CHECK(length(unit) > 0),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z'),
    PRIMARY KEY(job_id, sequence)
) STRICT;

CREATE TRIGGER operator_job_progress_valid_append
BEFORE INSERT ON operator_job_progress
BEGIN
    SELECT CASE WHEN NOT EXISTS(
        SELECT 1 FROM operator_jobs WHERE id=NEW.job_id AND state='running'
    ) THEN RAISE(ABORT,'operator job progress requires a running job') END;
    SELECT CASE WHEN NEW.sequence != COALESCE((
        SELECT MAX(sequence)+1 FROM operator_job_progress WHERE job_id=NEW.job_id
    ),1) THEN RAISE(ABORT,'operator job progress sequence is not contiguous') END;
    SELECT CASE WHEN NEW.sequence=1 AND NEW.completed_units != 0
    THEN RAISE(ABORT,'operator job progress activity must start at zero') END;
    SELECT CASE WHEN EXISTS(
        SELECT 1 FROM operator_job_progress previous
        WHERE previous.job_id=NEW.job_id AND previous.sequence=NEW.sequence-1
        AND (
            (NEW.activity_id=previous.activity_id AND (
                NEW.phase != previous.phase
                OR NEW.unit != previous.unit
                OR NEW.completed_units < previous.completed_units
                OR (previous.total_units IS NOT NULL
                    AND NEW.total_units IS NOT previous.total_units)
            ))
            OR (NEW.activity_id!=previous.activity_id AND (
                previous.total_units IS NULL
                OR previous.completed_units != previous.total_units
                OR NEW.completed_units != 0
                OR EXISTS(SELECT 1 FROM operator_job_progress reused
                    WHERE reused.job_id=NEW.job_id
                    AND reused.activity_id=NEW.activity_id)
            ))
        )
    ) THEN RAISE(ABORT,'operator job progress is not monotonic') END;
END;

CREATE TRIGGER operator_job_progress_no_update
BEFORE UPDATE ON operator_job_progress
BEGIN SELECT RAISE(ABORT,'operator job progress is append-only'); END;

CREATE TRIGGER operator_job_progress_no_delete
BEFORE DELETE ON operator_job_progress
BEGIN SELECT RAISE(ABORT,'operator job progress is append-only'); END;

CREATE TRIGGER operator_job_progress_no_reinsert
BEFORE INSERT ON operator_job_progress
WHEN EXISTS(SELECT 1 FROM operator_job_progress WHERE
    (NEW.rowid > 0 AND rowid=NEW.rowid)
    OR (job_id=NEW.job_id AND sequence=NEW.sequence))
BEGIN SELECT RAISE(ABORT,'operator job progress identity is write-once'); END;
"""

_MIGRATION_056_OPERATOR_JOB_WATCHDOG = """
CREATE TABLE operator_job_watchdog_policies (
    job_id TEXT PRIMARY KEY REFERENCES operator_jobs(id),
    mt5_stall_seconds REAL NOT NULL CHECK(mt5_stall_seconds > 0),
    tick_stall_seconds REAL NOT NULL CHECK(tick_stall_seconds > 0),
    sample_seconds REAL NOT NULL CHECK(sample_seconds > 0),
    source TEXT NOT NULL CHECK(source='environment'),
    configured_at_utc TEXT NOT NULL CHECK(configured_at_utc GLOB '*Z')
) STRICT;

CREATE TABLE operator_job_watchdog_events (
    job_id TEXT NOT NULL REFERENCES operator_jobs(id),
    sequence INTEGER NOT NULL CHECK(sequence > 0),
    decision TEXT NOT NULL CHECK(decision IN (
        'TERMINATE_REQUESTED', 'DISARMED_PROGRESS_RESUMED'
    )),
    progress_sequence INTEGER NOT NULL CHECK(progress_sequence > 0),
    evidence_json TEXT NOT NULL CHECK(json_valid(evidence_json)),
    evidence_sha256 TEXT NOT NULL CHECK(
        length(evidence_sha256)=64 AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z'),
    PRIMARY KEY(job_id, sequence)
) STRICT;

CREATE TRIGGER operator_job_watchdog_events_valid_append
BEFORE INSERT ON operator_job_watchdog_events
BEGIN
    SELECT CASE WHEN NOT EXISTS(
        SELECT 1 FROM operator_jobs WHERE id=NEW.job_id AND state='running'
    ) THEN RAISE(ABORT,'watchdog evidence requires a running job') END;
    SELECT CASE WHEN NEW.sequence != COALESCE((
        SELECT MAX(sequence)+1 FROM operator_job_watchdog_events WHERE job_id=NEW.job_id
    ),1) THEN RAISE(ABORT,'watchdog evidence sequence is not contiguous') END;
    SELECT CASE WHEN NOT EXISTS(
        SELECT 1 FROM operator_job_progress
        WHERE job_id=NEW.job_id AND sequence=NEW.progress_sequence
    ) THEN RAISE(ABORT,'watchdog evidence lacks progress authority') END;
END;

CREATE TRIGGER operator_job_watchdog_policies_no_update
BEFORE UPDATE ON operator_job_watchdog_policies
BEGIN SELECT RAISE(ABORT,'watchdog policy is write-once'); END;
CREATE TRIGGER operator_job_watchdog_policies_no_delete
BEFORE DELETE ON operator_job_watchdog_policies
BEGIN SELECT RAISE(ABORT,'watchdog policy is write-once'); END;
CREATE TRIGGER operator_job_watchdog_events_no_update
BEFORE UPDATE ON operator_job_watchdog_events
BEGIN SELECT RAISE(ABORT,'watchdog evidence is append-only'); END;
CREATE TRIGGER operator_job_watchdog_events_no_delete
BEFORE DELETE ON operator_job_watchdog_events
BEGIN SELECT RAISE(ABORT,'watchdog evidence is append-only'); END;
"""

_MIGRATION_057_OPERATOR_WATCHDOG_IDENTITY_GUARDS = """
CREATE TRIGGER operator_job_watchdog_policies_no_reinsert
BEFORE INSERT ON operator_job_watchdog_policies
WHEN EXISTS(SELECT 1 FROM operator_job_watchdog_policies WHERE
    (NEW.rowid > 0 AND rowid=NEW.rowid) OR job_id=NEW.job_id)
BEGIN SELECT RAISE(ABORT,'watchdog policy identity is write-once'); END;

CREATE TRIGGER operator_job_watchdog_events_no_reinsert
BEFORE INSERT ON operator_job_watchdog_events
WHEN EXISTS(SELECT 1 FROM operator_job_watchdog_events WHERE
    (NEW.rowid > 0 AND rowid=NEW.rowid)
    OR (job_id=NEW.job_id AND sequence=NEW.sequence))
BEGIN SELECT RAISE(ABORT,'watchdog evidence identity is write-once'); END;
"""

_MIGRATION_058_EXECUTION_FIDELITY_FUNNEL = """
CREATE TABLE campaign_execution_fidelity_policies (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaigns(id),
    policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
    policy_sha256 TEXT NOT NULL CHECK(
        length(policy_sha256)=64 AND policy_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z')
) STRICT;

CREATE TABLE staged_selection_results (
    candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id),
    promotion_sha256 TEXT NOT NULL,
    selection_root_sha256 TEXT NOT NULL CHECK(
        length(selection_root_sha256)=64
        AND selection_root_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    result_json TEXT NOT NULL CHECK(json_valid(result_json)),
    result_sha256 TEXT NOT NULL UNIQUE CHECK(
        length(result_sha256)=64 AND result_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z'),
    FOREIGN KEY(candidate_id,promotion_sha256)
        REFERENCES staged_promotions(candidate_id,promotion_sha256)
) STRICT;

CREATE TABLE decisive_revalidation_attempts (
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    shortlist_position INTEGER NOT NULL CHECK(shortlist_position IN (1,2)),
    model1_ordinal INTEGER NOT NULL CHECK(model1_ordinal>=0),
    parameters_json TEXT NOT NULL CHECK(json_valid(parameters_json)),
    model1_objective REAL NOT NULL,
    professional_attempt_id TEXT NOT NULL UNIQUE
        REFERENCES professional_stage_attempts(attempt_id),
    model4_objective REAL,
    verdict TEXT NOT NULL CHECK(verdict IN ('PASS','FAIL')),
    receipt_sha256 TEXT NOT NULL UNIQUE CHECK(
        length(receipt_sha256)=64 AND receipt_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z'),
    PRIMARY KEY(candidate_id,shortlist_position)
) STRICT;

CREATE TABLE funnel_calibration_results (
    candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    outcome TEXT NOT NULL CHECK(outcome IN ('FIRST_PASS','SECOND_PASS','NONE_PASS')),
    selected_shortlist_position INTEGER CHECK(
        (outcome='FIRST_PASS' AND selected_shortlist_position=1)
        OR (outcome='SECOND_PASS' AND selected_shortlist_position=2)
        OR (outcome='NONE_PASS' AND selected_shortlist_position IS NULL)
    ),
    selected_parameters_json TEXT CHECK(
        (outcome='NONE_PASS' AND selected_parameters_json IS NULL)
        OR (outcome IN ('FIRST_PASS','SECOND_PASS') AND json_valid(selected_parameters_json))
    ),
    model1_winner_model4_rank INTEGER CHECK(
        model1_winner_model4_rank IS NULL OR model1_winner_model4_rank IN (1,2)
    ),
    first_choice_relative_loss REAL CHECK(
        first_choice_relative_loss IS NULL OR first_choice_relative_loss>=0
    ),
    policy_sha256 TEXT NOT NULL CHECK(
        length(policy_sha256)=64 AND policy_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z')
) STRICT;

CREATE TRIGGER campaign_execution_fidelity_no_update BEFORE UPDATE
ON campaign_execution_fidelity_policies
BEGIN SELECT RAISE(ABORT,'execution fidelity policy is write-once'); END;
CREATE TRIGGER campaign_execution_fidelity_no_delete BEFORE DELETE
ON campaign_execution_fidelity_policies
BEGIN SELECT RAISE(ABORT,'execution fidelity policy is write-once'); END;
CREATE TRIGGER staged_selection_results_no_update BEFORE UPDATE ON staged_selection_results
BEGIN SELECT RAISE(ABORT,'staged selection results are append-only'); END;
CREATE TRIGGER staged_selection_results_no_delete BEFORE DELETE ON staged_selection_results
BEGIN SELECT RAISE(ABORT,'staged selection results are append-only'); END;
CREATE TRIGGER decisive_revalidation_attempts_no_update BEFORE UPDATE
ON decisive_revalidation_attempts
BEGIN SELECT RAISE(ABORT,'decisive revalidation attempts are append-only'); END;
CREATE TRIGGER decisive_revalidation_attempts_no_delete BEFORE DELETE
ON decisive_revalidation_attempts
BEGIN SELECT RAISE(ABORT,'decisive revalidation attempts are append-only'); END;
CREATE TRIGGER funnel_calibration_results_no_update BEFORE UPDATE
ON funnel_calibration_results
BEGIN SELECT RAISE(ABORT,'funnel calibration results are append-only'); END;
CREATE TRIGGER funnel_calibration_results_no_delete BEFORE DELETE
ON funnel_calibration_results
BEGIN SELECT RAISE(ABORT,'funnel calibration results are append-only'); END;

CREATE TRIGGER campaign_execution_fidelity_no_reinsert BEFORE INSERT
ON campaign_execution_fidelity_policies
WHEN EXISTS(SELECT 1 FROM campaign_execution_fidelity_policies
    WHERE NEW.campaign_id>0 AND campaign_id=NEW.campaign_id)
BEGIN SELECT RAISE(ABORT,'execution fidelity policy identity is write-once'); END;
CREATE TRIGGER staged_selection_results_no_reinsert BEFORE INSERT
ON staged_selection_results
WHEN EXISTS(SELECT 1 FROM staged_selection_results WHERE
    (NEW.candidate_id>0 AND candidate_id=NEW.candidate_id)
    OR result_sha256=NEW.result_sha256)
BEGIN SELECT RAISE(ABORT,'staged selection result identity is write-once'); END;
CREATE TRIGGER decisive_revalidation_attempts_no_reinsert BEFORE INSERT
ON decisive_revalidation_attempts
WHEN EXISTS(SELECT 1 FROM decisive_revalidation_attempts WHERE
    (NEW.rowid>0 AND rowid=NEW.rowid)
    OR (candidate_id=NEW.candidate_id AND shortlist_position=NEW.shortlist_position)
    OR professional_attempt_id=NEW.professional_attempt_id
    OR receipt_sha256=NEW.receipt_sha256)
BEGIN SELECT RAISE(ABORT,'decisive revalidation identity is write-once'); END;
CREATE TRIGGER funnel_calibration_results_no_reinsert BEFORE INSERT
ON funnel_calibration_results
WHEN EXISTS(SELECT 1 FROM funnel_calibration_results
    WHERE NEW.candidate_id>0 AND candidate_id=NEW.candidate_id)
BEGIN SELECT RAISE(ABORT,'funnel calibration identity is write-once'); END;

CREATE TRIGGER decisive_revalidation_requires_model4 BEFORE INSERT
ON decisive_revalidation_attempts
WHEN NOT EXISTS(
    SELECT 1 FROM professional_stage_attempts p
    WHERE p.attempt_id=NEW.professional_attempt_id
      AND p.candidate_id=NEW.candidate_id
      AND p.stage='winner-revalidation'
      AND p.state='COMMITTED'
      AND p.verdict='PASS'
      AND p.receipt_sha256=NEW.receipt_sha256
      AND json_extract(p.receipt_json,'$.reservation_identity.model')=4
      AND json_extract(p.receipt_json,'$.post_run_evidence.model')=4
)
BEGIN SELECT RAISE(ABORT,'revalidation requires committed decisive evidence'); END;

CREATE TRIGGER funnel_calibration_requires_complete_attempts BEFORE INSERT
ON funnel_calibration_results
WHEN (
    NOT EXISTS(SELECT 1 FROM decisive_revalidation_attempts a
        WHERE NEW.candidate_id>0 AND a.candidate_id=NEW.candidate_id
          AND a.shortlist_position=1)
    OR (NEW.outcome IN ('SECOND_PASS','NONE_PASS') AND NOT EXISTS(
        SELECT 1 FROM decisive_revalidation_attempts a
        WHERE NEW.candidate_id>0 AND a.candidate_id=NEW.candidate_id
          AND a.shortlist_position=2
    ))
)
BEGIN SELECT RAISE(ABORT,'calibration result lacks required revalidation attempts'); END;

CREATE TRIGGER funnel_calibration_requires_policy BEFORE INSERT
ON funnel_calibration_results
WHEN NOT EXISTS(
    SELECT 1 FROM campaign_execution_fidelity_policies p
    JOIN candidates c ON c.id=NEW.candidate_id
    WHERE p.campaign_id=NEW.campaign_id
      AND NEW.candidate_id>0 AND c.campaign_id=NEW.campaign_id
      AND p.policy_sha256=NEW.policy_sha256
)
BEGIN SELECT RAISE(ABORT,'calibration result differs from campaign fidelity policy'); END;
"""

_MIGRATION_059_DIVERGENCE_DECISIONS = """
CREATE TABLE divergence_incidents (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    professional_attempt_id TEXT NOT NULL UNIQUE REFERENCES professional_stage_attempts(attempt_id),
    stage TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal > 0),
    source_evidence_json TEXT NOT NULL CHECK(json_valid(source_evidence_json)),
    receipt_sha256 TEXT NOT NULL CHECK(length(receipt_sha256)=64),
    divergence_json TEXT NOT NULL CHECK(json_valid(divergence_json)),
    exposure_json TEXT NOT NULL CHECK(json_valid(exposure_json)),
    is_oos INTEGER NOT NULL CHECK(is_oos IN (0,1)),
    status TEXT NOT NULL CHECK(status IN ('pending','auto_continued','continued','rejected')),
    payload_sha256 TEXT NOT NULL UNIQUE
        CHECK(length(payload_sha256)=64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z'),
    UNIQUE(candidate_id, stage, ordinal)
) STRICT;
CREATE TABLE divergence_decisions (
    id INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL UNIQUE REFERENCES divergence_incidents(id),
    decision TEXT NOT NULL CHECK(decision IN ('continue','reject')),
    actor TEXT NOT NULL CHECK(length(trim(actor)) > 0),
    justification TEXT NOT NULL CHECK(length(trim(justification)) > 0),
    request_identity TEXT NOT NULL UNIQUE CHECK(length(trim(request_identity)) > 0),
    decision_sha256 TEXT NOT NULL UNIQUE
        CHECK(length(decision_sha256)=64 AND decision_sha256 NOT GLOB '*[^0-9a-f]*'),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z')
) STRICT;
CREATE TRIGGER divergence_incidents_no_update BEFORE UPDATE ON divergence_incidents BEGIN SELECT RAISE(ABORT,'divergence incidents are immutable'); END;
CREATE TRIGGER divergence_incidents_no_delete BEFORE DELETE ON divergence_incidents BEGIN SELECT RAISE(ABORT,'divergence incidents are immutable'); END;
CREATE TRIGGER divergence_incidents_no_reinsert BEFORE INSERT ON divergence_incidents WHEN EXISTS(SELECT 1 FROM divergence_incidents WHERE (NEW.id > 0 AND id=NEW.id) OR professional_attempt_id=NEW.professional_attempt_id OR (candidate_id=NEW.candidate_id AND stage=NEW.stage AND ordinal=NEW.ordinal) OR payload_sha256=NEW.payload_sha256) BEGIN SELECT RAISE(ABORT,'divergence incident identity is write-once'); END;
CREATE TRIGGER divergence_decisions_no_update BEFORE UPDATE ON divergence_decisions BEGIN SELECT RAISE(ABORT,'divergence decisions are immutable'); END;
CREATE TRIGGER divergence_decisions_no_delete BEFORE DELETE ON divergence_decisions BEGIN SELECT RAISE(ABORT,'divergence decisions are immutable'); END;
CREATE TRIGGER divergence_decisions_no_reinsert BEFORE INSERT ON divergence_decisions WHEN EXISTS(SELECT 1 FROM divergence_decisions WHERE (NEW.id > 0 AND id=NEW.id) OR incident_id=NEW.incident_id OR request_identity=NEW.request_identity OR decision_sha256=NEW.decision_sha256) BEGIN SELECT RAISE(ABORT,'divergence decision identity is write-once'); END;
"""

_MIGRATION_060_SCREENING_CHECKPOINT = """
ALTER TABLE walk_forward_results ADD COLUMN provenance_json TEXT;
ALTER TABLE walk_forward_results ADD COLUMN provenance_sha256 TEXT
    CHECK(provenance_sha256 IS NULL OR (length(provenance_sha256)=64 AND provenance_sha256 NOT GLOB '*[^0-9a-f]*'));
ALTER TABLE campaigns ADD COLUMN screening_opt_in INTEGER NOT NULL DEFAULT 0
    CHECK(screening_opt_in IN (0,1));
CREATE TRIGGER walk_forward_results_require_provenance BEFORE INSERT ON walk_forward_results
WHEN NEW.provenance_json IS NULL
  OR NEW.provenance_sha256 IS NULL
  OR json_valid(NEW.provenance_json) = 0
  OR NEW.provenance_sha256 != rtb_sha256(NEW.provenance_json)
BEGIN SELECT RAISE(ABORT,'walk-forward provenance must be JSON-valid and hash-bound'); END;
CREATE TABLE screening_decisions (
    id INTEGER PRIMARY KEY CHECK(id > 0),
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates(id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    decision TEXT NOT NULL CHECK(decision IN ('continue','reject')),
    actor TEXT NOT NULL CHECK(length(trim(actor)) > 0),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z')
) STRICT;
CREATE TRIGGER screening_decisions_no_update BEFORE UPDATE ON screening_decisions BEGIN SELECT RAISE(ABORT,'screening decisions are immutable'); END;
CREATE TRIGGER screening_decisions_no_delete BEFORE DELETE ON screening_decisions BEGIN SELECT RAISE(ABORT,'screening decisions are immutable'); END;
CREATE TRIGGER screening_decisions_no_reinsert BEFORE INSERT ON screening_decisions WHEN EXISTS(SELECT 1 FROM screening_decisions WHERE (NEW.id > 0 AND id=NEW.id) OR candidate_id=NEW.candidate_id) BEGIN SELECT RAISE(ABORT,'screening decision identity is write-once'); END;
CREATE TRIGGER screening_decisions_owned_candidate BEFORE INSERT ON screening_decisions
WHEN NOT EXISTS(
    SELECT 1 FROM campaigns WHERE id=NEW.campaign_id AND screening_opt_in=1
) OR NOT EXISTS(
    SELECT 1 FROM candidates WHERE id=NEW.candidate_id AND campaign_id=NEW.campaign_id AND state='OPTIMIZED'
) OR NOT EXISTS(SELECT 1 FROM sensitivity_results WHERE candidate_id=NEW.candidate_id AND passed=1)
  OR NOT EXISTS(SELECT 1 FROM walk_forward_results WHERE candidate_id=NEW.candidate_id AND passed=1)
  OR NOT EXISTS(SELECT 1 FROM monte_carlo_results WHERE candidate_id=NEW.candidate_id AND passed=1)
BEGIN SELECT RAISE(ABORT,'screening decision requires owned pending robustness checkpoint'); END;
CREATE TRIGGER campaigns_screening_opt_in_immutable BEFORE UPDATE OF screening_opt_in ON campaigns
BEGIN SELECT RAISE(ABORT,'campaign screening opt-in is immutable'); END;

"""

_MIGRATION_061_PROFESSIONAL_CLAIM_RELEASE = """
CREATE TABLE professional_execution_claim_epochs (
    epoch_id TEXT PRIMARY KEY CHECK(length(epoch_id)=64 AND epoch_id NOT GLOB '*[^0-9a-f]*'),
    attempt_id TEXT NOT NULL REFERENCES professional_stage_attempts(attempt_id),
    claim_sha256 TEXT NOT NULL CHECK(length(claim_sha256)=64 AND claim_sha256 NOT GLOB '*[^0-9a-f]*'),
    claimed_at_utc TEXT NOT NULL CHECK(claimed_at_utc GLOB '????-??-??T??:??:??*Z'),
    attribution_kind TEXT NOT NULL CHECK(attribution_kind IN ('operator_job','direct_cli')),
    UNIQUE(attempt_id, claim_sha256)
) STRICT;
CREATE TRIGGER professional_execution_claim_epochs_no_reinsert BEFORE INSERT ON professional_execution_claim_epochs
WHEN EXISTS(SELECT 1 FROM professional_execution_claim_epochs WHERE epoch_id=NEW.epoch_id OR (attempt_id=NEW.attempt_id AND claim_sha256=NEW.claim_sha256)) OR (NEW.rowid>0 AND EXISTS(SELECT 1 FROM professional_execution_claim_epochs WHERE rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'professional claim epochs are write-once'); END;
CREATE TRIGGER professional_execution_claim_epochs_no_update BEFORE UPDATE ON professional_execution_claim_epochs BEGIN SELECT RAISE(ABORT,'professional claim epochs are immutable'); END;
CREATE TRIGGER professional_execution_claim_epochs_no_delete BEFORE DELETE ON professional_execution_claim_epochs BEGIN SELECT RAISE(ABORT,'professional claim epochs are immutable'); END;
CREATE TRIGGER professional_execution_claim_epochs_require_exact_claim BEFORE INSERT ON professional_execution_claim_epochs
WHEN NOT EXISTS(SELECT 1 FROM professional_stage_attempts a WHERE a.attempt_id=NEW.attempt_id AND a.execution_claim_token IS NOT NULL AND rtb_sha256(a.execution_claim_token)=NEW.claim_sha256 AND a.execution_claimed_at_utc=NEW.claimed_at_utc)
BEGIN SELECT RAISE(ABORT,'professional claim epoch requires the exact claim'); END;
CREATE TABLE professional_execution_claim_bindings (
    binding_id TEXT PRIMARY KEY CHECK(length(binding_id)=64 AND binding_id NOT GLOB '*[^0-9a-f]*'),
    attempt_id TEXT NOT NULL REFERENCES professional_stage_attempts(attempt_id),
    operator_job_id TEXT NOT NULL REFERENCES operator_jobs(id),
    owner_name TEXT NOT NULL CHECK(length(trim(owner_name))>0),
    claim_sha256 TEXT NOT NULL CHECK(length(claim_sha256)=64 AND claim_sha256 NOT GLOB '*[^0-9a-f]*'),
    claimed_at_utc TEXT NOT NULL CHECK(claimed_at_utc GLOB '????-??-??T??:??:??*Z'),
    UNIQUE(attempt_id, claim_sha256)
) STRICT;
CREATE TRIGGER professional_execution_claim_bindings_no_reinsert BEFORE INSERT ON professional_execution_claim_bindings
WHEN EXISTS(SELECT 1 FROM professional_execution_claim_bindings WHERE binding_id=NEW.binding_id OR (attempt_id=NEW.attempt_id AND claim_sha256=NEW.claim_sha256)) OR (NEW.rowid>0 AND EXISTS(SELECT 1 FROM professional_execution_claim_bindings WHERE rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'professional claim bindings are write-once'); END;
CREATE TRIGGER professional_execution_claim_bindings_no_update BEFORE UPDATE ON professional_execution_claim_bindings BEGIN SELECT RAISE(ABORT,'professional claim bindings are immutable'); END;
CREATE TRIGGER professional_execution_claim_bindings_no_delete BEFORE DELETE ON professional_execution_claim_bindings BEGIN SELECT RAISE(ABORT,'professional claim bindings are immutable'); END;
CREATE TRIGGER professional_execution_claim_bindings_require_running_job BEFORE INSERT ON professional_execution_claim_bindings
WHEN NOT EXISTS(SELECT 1 FROM operator_jobs j JOIN professional_stage_attempts a ON a.attempt_id=NEW.attempt_id JOIN candidates c ON c.id=a.candidate_id WHERE j.id=NEW.operator_job_id AND j.state='running' AND j.kind='drive' AND j.owner_kind='windows-job' AND j.owner_name=NEW.owner_name AND j.candidate_public_id=c.candidate_id AND a.execution_claim_token IS NOT NULL AND rtb_sha256(a.execution_claim_token)=NEW.claim_sha256 AND a.execution_claimed_at_utc=NEW.claimed_at_utc)
OR NOT EXISTS(SELECT 1 FROM professional_execution_claim_epochs e WHERE e.attempt_id=NEW.attempt_id AND e.claim_sha256=NEW.claim_sha256 AND e.claimed_at_utc=NEW.claimed_at_utc AND e.attribution_kind='operator_job')
BEGIN SELECT RAISE(ABORT,'professional claim binding requires the running attributed owner job'); END;
CREATE TABLE professional_claim_releases (
    release_id TEXT PRIMARY KEY CHECK(length(release_id)=64 AND release_id NOT GLOB '*[^0-9a-f]*'),
    attempt_id TEXT NOT NULL REFERENCES professional_stage_attempts(attempt_id), operator_job_id TEXT NOT NULL REFERENCES operator_jobs(id),
    authority_id TEXT NOT NULL REFERENCES operator_job_tree_end_authorities(authority_id),
    actor TEXT NOT NULL CHECK(length(trim(actor))>0), idempotency_key TEXT NOT NULL UNIQUE CHECK(length(trim(idempotency_key))>0),
    claim_token TEXT NOT NULL CHECK(length(claim_token)=64 AND claim_token NOT GLOB '*[^0-9a-f]*'),
    claim_sha256 TEXT NOT NULL CHECK(length(claim_sha256)=64 AND claim_sha256 NOT GLOB '*[^0-9a-f]*' AND claim_sha256=rtb_sha256(claim_token)),
    proof_kind TEXT NOT NULL CHECK(proof_kind IN ('bound_windows_job_owner_absent_kill_on_close','legacy_windows_job_owner_absent_kill_on_close')),
    proof_json TEXT NOT NULL CHECK(json_valid(proof_json)), proof_sha256 TEXT NOT NULL CHECK(length(proof_sha256)=64 AND proof_sha256 NOT GLOB '*[^0-9a-f]*' AND proof_sha256=rtb_sha256(proof_json)),
    owner_name TEXT NOT NULL, claimed_at_utc TEXT NOT NULL CHECK(claimed_at_utc GLOB '????-??-??T??:??:??*Z'), released_at_utc TEXT NOT NULL CHECK(released_at_utc GLOB '????-??-??T??:??:??*Z'), UNIQUE(attempt_id, claim_token)
) STRICT;
CREATE TRIGGER professional_claim_releases_no_reinsert BEFORE INSERT ON professional_claim_releases
WHEN EXISTS(SELECT 1 FROM professional_claim_releases WHERE release_id=NEW.release_id OR idempotency_key=NEW.idempotency_key OR (attempt_id=NEW.attempt_id AND claim_token=NEW.claim_token)) OR (NEW.rowid>0 AND EXISTS(SELECT 1 FROM professional_claim_releases WHERE rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'professional claim releases are write-once'); END;
CREATE TRIGGER professional_claim_releases_no_update BEFORE UPDATE ON professional_claim_releases BEGIN SELECT RAISE(ABORT,'professional claim releases are immutable'); END;
CREATE TRIGGER professional_claim_releases_no_delete BEFORE DELETE ON professional_claim_releases BEGIN SELECT RAISE(ABORT,'professional claim releases are immutable'); END;
    CREATE TABLE operator_job_owner_handoffs (
        operator_job_id TEXT PRIMARY KEY REFERENCES operator_jobs(id),
        token_sha256 TEXT NOT NULL CHECK(length(token_sha256)=64 AND token_sha256 NOT GLOB '*[^0-9a-f]*'),
        acknowledged_at_utc TEXT NOT NULL CHECK(acknowledged_at_utc GLOB '????-??-??T??:??:??*Z')
    ) STRICT;
    CREATE TRIGGER operator_job_owner_handoffs_no_reinsert BEFORE INSERT ON operator_job_owner_handoffs
    WHEN EXISTS(SELECT 1 FROM operator_job_owner_handoffs WHERE operator_job_id=NEW.operator_job_id OR token_sha256=NEW.token_sha256) OR (NEW.rowid>0 AND EXISTS(SELECT 1 FROM operator_job_owner_handoffs WHERE rowid=NEW.rowid))
    BEGIN SELECT RAISE(ABORT,'operator job owner handoffs are write-once'); END;
    CREATE TRIGGER operator_job_owner_handoffs_no_update BEFORE UPDATE ON operator_job_owner_handoffs BEGIN SELECT RAISE(ABORT,'operator job owner handoffs are immutable'); END;
    CREATE TRIGGER operator_job_owner_handoffs_no_delete BEFORE DELETE ON operator_job_owner_handoffs BEGIN SELECT RAISE(ABORT,'operator job owner handoffs are immutable'); END;
    CREATE TABLE operator_job_tree_end_authorities (
        authority_id TEXT PRIMARY KEY CHECK(length(authority_id)=64 AND authority_id NOT GLOB '*[^0-9a-f]*'),
        operator_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
        owner_name TEXT NOT NULL CHECK(length(trim(owner_name))>0),
        proof_kind TEXT NOT NULL CHECK(proof_kind IN ('windows_job_owner_absent_kill_on_close')),
        source TEXT NOT NULL CHECK(source IN ('reconcile','restart_reconcile','legacy_release')),
        proof_json TEXT NOT NULL CHECK(json_valid(proof_json)),
        proof_sha256 TEXT NOT NULL UNIQUE CHECK(length(proof_sha256)=64 AND proof_sha256 NOT GLOB '*[^0-9a-f]*' AND proof_sha256=rtb_sha256(proof_json)),
        observed_at_utc TEXT NOT NULL CHECK(observed_at_utc GLOB '????-??-??T??:??:??*Z')
    ) STRICT;
    CREATE TRIGGER operator_job_tree_end_authorities_no_reinsert BEFORE INSERT ON operator_job_tree_end_authorities
    WHEN EXISTS(SELECT 1 FROM operator_job_tree_end_authorities WHERE authority_id=NEW.authority_id OR operator_job_id=NEW.operator_job_id OR proof_sha256=NEW.proof_sha256) OR (NEW.rowid>0 AND EXISTS(SELECT 1 FROM operator_job_tree_end_authorities WHERE rowid=NEW.rowid))
    BEGIN SELECT RAISE(ABORT,'operator job tree-end authorities are write-once'); END;
    CREATE TRIGGER operator_job_tree_end_authorities_no_update BEFORE UPDATE ON operator_job_tree_end_authorities BEGIN SELECT RAISE(ABORT,'operator job tree-end authorities are immutable'); END;
    CREATE TRIGGER operator_job_tree_end_authorities_no_delete BEFORE DELETE ON operator_job_tree_end_authorities BEGIN SELECT RAISE(ABORT,'operator job tree-end authorities are immutable'); END;
DROP TRIGGER professional_stage_attempts_commit_once;
CREATE TRIGGER professional_stage_attempts_commit_once BEFORE UPDATE ON professional_stage_attempts WHEN NOT (
(OLD.state='DISPATCHED' AND NEW.state='DISPATCHED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.outcome_json IS NULL AND NEW.outcome_json IS NULL AND OLD.receipt_json IS NULL AND NEW.receipt_json IS NULL AND OLD.receipt_sha256 IS NULL AND NEW.receipt_sha256 IS NULL AND OLD.verdict IS NULL AND NEW.verdict IS NULL AND OLD.committed_at_utc IS NULL AND NEW.committed_at_utc IS NULL AND OLD.execution_claim_token IS NULL AND NEW.execution_claim_token IS NOT NULL AND length(NEW.execution_claim_token)=64 AND NEW.execution_claim_token NOT GLOB '*[^0-9a-f]*' AND OLD.execution_claimed_at_utc IS NULL AND NEW.execution_claimed_at_utc IS NOT NULL)
OR (OLD.state='DISPATCHED' AND NEW.state='DISPATCHED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.outcome_json IS NULL AND NEW.outcome_json IS NULL AND OLD.receipt_json IS NULL AND NEW.receipt_json IS NULL AND OLD.receipt_sha256 IS NULL AND NEW.receipt_sha256 IS NULL AND OLD.verdict IS NULL AND NEW.verdict IS NULL AND OLD.committed_at_utc IS NULL AND NEW.committed_at_utc IS NULL AND OLD.execution_claim_token IS NOT NULL AND NEW.execution_claim_token IS NULL AND OLD.execution_claimed_at_utc IS NOT NULL AND NEW.execution_claimed_at_utc IS NULL AND EXISTS(SELECT 1 FROM professional_claim_releases r WHERE r.attempt_id=OLD.attempt_id AND r.claim_token=OLD.execution_claim_token))
OR (OLD.state='DISPATCHED' AND NEW.state='COMMITTED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.execution_claim_token IS NOT NULL AND NEW.execution_claim_token=OLD.execution_claim_token AND OLD.execution_claimed_at_utc IS NOT NULL AND NEW.execution_claimed_at_utc=OLD.execution_claimed_at_utc AND NEW.outcome_json IS NOT NULL AND NEW.verdict IS NOT NULL AND NEW.committed_at_utc IS NOT NULL AND (NEW.verdict!='PASS' OR (NEW.receipt_json IS NOT NULL AND NEW.receipt_sha256 IS NOT NULL)))
) BEGIN SELECT RAISE(ABORT,'professional attempt transition is write-once'); END;
"""

_MIGRATION_062_PROFESSIONAL_RETRY_LINEAGE = """
DROP TRIGGER professional_stage_attempts_commit_once;
DROP TRIGGER professional_stage_attempts_no_reinsert;
ALTER TABLE professional_stage_attempts ADD COLUMN shortlist_position INTEGER NOT NULL DEFAULT 0;
ALTER TABLE professional_stage_attempts ADD COLUMN retry_ordinal INTEGER NOT NULL DEFAULT 0;
UPDATE professional_stage_attempts SET shortlist_position=ordinal, retry_ordinal=1;
CREATE UNIQUE INDEX professional_stage_attempts_revalidation_retry ON professional_stage_attempts(candidate_id,stage,shortlist_position,retry_ordinal) WHERE stage='winner-revalidation';
CREATE TRIGGER professional_stage_attempts_require_retry_lineage BEFORE INSERT ON professional_stage_attempts WHEN NEW.shortlist_position IS NULL OR NEW.shortlist_position<=0 OR NEW.retry_ordinal IS NULL OR NEW.retry_ordinal<=0 BEGIN SELECT RAISE(ABORT,'professional attempt retry lineage must be positive'); END;
CREATE TRIGGER professional_stage_attempts_no_reinsert BEFORE INSERT ON professional_stage_attempts WHEN EXISTS(SELECT 1 FROM professional_stage_attempts WHERE attempt_id=NEW.attempt_id OR (candidate_id=NEW.candidate_id AND stage=NEW.stage AND ordinal=NEW.ordinal) OR (NEW.stage='winner-revalidation' AND candidate_id=NEW.candidate_id AND stage=NEW.stage AND shortlist_position=NEW.shortlist_position AND retry_ordinal=NEW.retry_ordinal) OR receipt_sha256=NEW.receipt_sha256 OR execution_claim_token=NEW.execution_claim_token OR (NEW.rowid>0 AND rowid=NEW.rowid)) BEGIN SELECT RAISE(ABORT,'professional attempt identity is write-once'); END;
CREATE TRIGGER professional_stage_attempts_commit_once BEFORE UPDATE ON professional_stage_attempts WHEN NOT (
(OLD.state='DISPATCHED' AND NEW.state='DISPATCHED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.shortlist_position=NEW.shortlist_position AND OLD.retry_ordinal=NEW.retry_ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.outcome_json IS NULL AND NEW.outcome_json IS NULL AND OLD.receipt_json IS NULL AND NEW.receipt_json IS NULL AND OLD.receipt_sha256 IS NULL AND NEW.receipt_sha256 IS NULL AND OLD.verdict IS NULL AND NEW.verdict IS NULL AND OLD.committed_at_utc IS NULL AND NEW.committed_at_utc IS NULL AND OLD.execution_claim_token IS NULL AND NEW.execution_claim_token IS NOT NULL AND length(NEW.execution_claim_token)=64 AND NEW.execution_claim_token NOT GLOB '*[^0-9a-f]*' AND OLD.execution_claimed_at_utc IS NULL AND NEW.execution_claimed_at_utc IS NOT NULL)
OR (OLD.state='DISPATCHED' AND NEW.state='DISPATCHED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.shortlist_position=NEW.shortlist_position AND OLD.retry_ordinal=NEW.retry_ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.outcome_json IS NULL AND NEW.outcome_json IS NULL AND OLD.receipt_json IS NULL AND NEW.receipt_json IS NULL AND OLD.receipt_sha256 IS NULL AND NEW.receipt_sha256 IS NULL AND OLD.verdict IS NULL AND NEW.verdict IS NULL AND OLD.committed_at_utc IS NULL AND NEW.committed_at_utc IS NULL AND OLD.execution_claim_token IS NOT NULL AND NEW.execution_claim_token IS NULL AND OLD.execution_claimed_at_utc IS NOT NULL AND NEW.execution_claimed_at_utc IS NULL AND EXISTS(SELECT 1 FROM professional_claim_releases r WHERE r.attempt_id=OLD.attempt_id AND r.claim_token=OLD.execution_claim_token))
OR (OLD.state='DISPATCHED' AND NEW.state='COMMITTED' AND OLD.attempt_id=NEW.attempt_id AND OLD.candidate_id=NEW.candidate_id AND OLD.stage=NEW.stage AND OLD.ordinal=NEW.ordinal AND OLD.shortlist_position=NEW.shortlist_position AND OLD.retry_ordinal=NEW.retry_ordinal AND OLD.identity_json=NEW.identity_json AND OLD.dispatched_at_utc=NEW.dispatched_at_utc AND OLD.execution_claim_token IS NOT NULL AND NEW.execution_claim_token=OLD.execution_claim_token AND OLD.execution_claimed_at_utc IS NOT NULL AND NEW.execution_claimed_at_utc=OLD.execution_claimed_at_utc AND NEW.outcome_json IS NOT NULL AND NEW.verdict IS NOT NULL AND NEW.committed_at_utc IS NOT NULL AND (NEW.verdict!='PASS' OR (NEW.receipt_json IS NOT NULL AND NEW.receipt_sha256 IS NOT NULL)))
) BEGIN SELECT RAISE(ABORT,'professional attempt transition is write-once'); END;
"""

_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS = """
DROP TRIGGER funnel_calibration_requires_complete_attempts;
CREATE TRIGGER funnel_calibration_requires_complete_attempts BEFORE INSERT
ON funnel_calibration_results
WHEN NOT EXISTS(
    SELECT 1 FROM staged_promotions p
    JOIN candidates c ON c.id=p.candidate_id
    JOIN campaign_execution_fidelity_policies f ON f.campaign_id=c.campaign_id
    WHERE NEW.candidate_id>0 AND p.candidate_id=NEW.candidate_id
      AND c.campaign_id=NEW.campaign_id
      AND f.policy_sha256=NEW.policy_sha256
      AND json_type(p.shortlist_json,'$.shortlist')='array'
      AND json_type(p.policy_json,'$.minimum_k')='integer'
      AND json_extract(p.policy_json,'$.minimum_k')>=1
      AND json_extract(p.policy_json,'$.shortlist_k')=
          json_extract(f.policy_json,'$.decisive.shortlist_size')
      AND json_array_length(p.shortlist_json,'$.shortlist') BETWEEN
          json_extract(p.policy_json,'$.minimum_k') AND
          json_extract(f.policy_json,'$.decisive.shortlist_size')
      AND json_array_length(p.shortlist_json,'$.shortlist')>=
          CASE NEW.outcome WHEN 'FIRST_PASS' THEN 1 WHEN 'SECOND_PASS' THEN 2
          ELSE json_array_length(p.shortlist_json,'$.shortlist') END
      AND (SELECT count(*) FROM decisive_revalidation_attempts a
           WHERE a.candidate_id=NEW.candidate_id)=
          CASE NEW.outcome WHEN 'FIRST_PASS' THEN 1 WHEN 'SECOND_PASS' THEN 2
          ELSE json_array_length(p.shortlist_json,'$.shortlist') END
      AND NOT EXISTS(
          SELECT 1 FROM json_each(p.shortlist_json,'$.shortlist') member
          WHERE member.key < CASE NEW.outcome WHEN 'FIRST_PASS' THEN 1
                WHEN 'SECOND_PASS' THEN 2
                ELSE json_array_length(p.shortlist_json,'$.shortlist') END
            AND NOT EXISTS(
                SELECT 1 FROM decisive_revalidation_attempts a
                WHERE a.candidate_id=NEW.candidate_id
                  AND a.shortlist_position=member.key+1
                  AND a.verdict=CASE
                      WHEN NEW.outcome='FIRST_PASS' THEN 'PASS'
                      WHEN NEW.outcome='SECOND_PASS' AND member.key=1 THEN 'PASS'
                      ELSE 'FAIL' END
            )
      )
)
BEGIN SELECT RAISE(ABORT,'calibration result lacks required revalidation attempts'); END;
"""

# This script was shipped before the canonical migration-063 predicate was fixed.
# It is compatibility evidence only: it never belongs in MIGRATIONS.
HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS = _MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS.replace(
    "WHERE NEW.candidate_id>0 AND p.candidate_id=NEW.candidate_id\n"
    "      AND c.campaign_id=NEW.campaign_id",
    "WHERE p.candidate_id=NEW.candidate_id AND c.campaign_id=NEW.campaign_id",
)


_MIGRATION_064_CAMPAIGN_OOS_PROMOTION_POLICIES = """
CREATE TABLE campaign_oos_promotion_policies (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaigns(id),
    policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
    policy_sha256 TEXT NOT NULL CHECK(
        length(policy_sha256)=64 AND policy_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z')
) STRICT;
CREATE TRIGGER campaign_oos_promotion_policy_no_update BEFORE UPDATE
ON campaign_oos_promotion_policies
BEGIN SELECT RAISE(ABORT,'OOS promotion policy is write-once'); END;
CREATE TRIGGER campaign_oos_promotion_policy_no_delete BEFORE DELETE
ON campaign_oos_promotion_policies
BEGIN SELECT RAISE(ABORT,'OOS promotion policy is write-once'); END;
CREATE TRIGGER campaign_oos_promotion_policy_no_reinsert BEFORE INSERT
ON campaign_oos_promotion_policies
WHEN EXISTS(SELECT 1 FROM campaign_oos_promotion_policies
    WHERE NEW.campaign_id>0 AND campaign_id=NEW.campaign_id)
BEGIN SELECT RAISE(ABORT,'OOS promotion policy identity is write-once'); END;
"""


_MIGRATION_066_OPERATOR_JOB_OOS_BINDINGS = """
CREATE TABLE operator_job_oos_bindings (
    operator_job_id TEXT PRIMARY KEY REFERENCES operator_jobs(id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    oos_result_id INTEGER NOT NULL UNIQUE REFERENCES oos_results(id),
    bound_at_utc TEXT NOT NULL CHECK(bound_at_utc GLOB '*Z')
) STRICT;
CREATE TRIGGER operator_job_oos_bindings_no_update BEFORE UPDATE ON operator_job_oos_bindings
BEGIN SELECT RAISE(ABORT,'operator job OOS binding is write-once'); END;
CREATE TRIGGER operator_job_oos_bindings_no_delete BEFORE DELETE ON operator_job_oos_bindings
BEGIN SELECT RAISE(ABORT,'operator job OOS binding is write-once'); END;
CREATE TRIGGER operator_job_oos_bindings_no_reinsert BEFORE INSERT ON operator_job_oos_bindings
WHEN EXISTS(SELECT 1 FROM operator_job_oos_bindings WHERE operator_job_id=NEW.operator_job_id
    OR oos_result_id=NEW.oos_result_id OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'operator job OOS binding identity is write-once'); END;
CREATE TRIGGER operator_job_oos_bindings_subjects BEFORE INSERT ON operator_job_oos_bindings
WHEN NOT EXISTS(SELECT 1 FROM operator_jobs j JOIN campaigns p ON p.id=NEW.campaign_id
    JOIN candidates c ON c.id=NEW.candidate_id JOIN oos_results o ON o.id=NEW.oos_result_id
    WHERE j.id=NEW.operator_job_id AND j.kind='drive' AND j.state='running'
      AND j.campaign_public_id=p.campaign_id AND j.candidate_public_id=c.candidate_id
      AND c.campaign_id=p.id AND o.campaign_id=p.id AND o.candidate_id=c.id)
BEGIN SELECT RAISE(ABORT,'operator job OOS binding subjects are invalid'); END;
"""


_MIGRATION_068_OPERATOR_TERMINATION_RECORDS = """
DROP TRIGGER operator_job_watchdog_policies_no_reinsert;
DROP TRIGGER operator_job_watchdog_policies_no_update;
DROP TRIGGER operator_job_watchdog_policies_no_delete;
ALTER TABLE operator_job_watchdog_policies RENAME TO operator_job_watchdog_policies_067;
CREATE TABLE operator_job_watchdog_policies (
    job_id TEXT PRIMARY KEY REFERENCES operator_jobs(id),
    mt5_stall_seconds REAL NOT NULL CHECK(mt5_stall_seconds > 0),
    tick_stall_seconds REAL NOT NULL CHECK(tick_stall_seconds > 0),
    sample_seconds REAL NOT NULL CHECK(sample_seconds > 0),
    source TEXT NOT NULL CHECK(source IN ('admission','legacy_environment')),
    capability TEXT NOT NULL CHECK(capability IN ('coarse_only','segmented_independent_ticks')),
    applicable_deadline_at_utc TEXT CHECK(applicable_deadline_at_utc GLOB '*Z'),
    configured_at_utc TEXT NOT NULL CHECK(configured_at_utc GLOB '*Z')
) STRICT;
INSERT INTO operator_job_watchdog_policies
SELECT job_id, mt5_stall_seconds, tick_stall_seconds, sample_seconds,
       'legacy_environment', 'segmented_independent_ticks', NULL, configured_at_utc
FROM operator_job_watchdog_policies_067;
DROP TABLE operator_job_watchdog_policies_067;
CREATE TRIGGER operator_job_watchdog_policies_no_update
BEFORE UPDATE ON operator_job_watchdog_policies
BEGIN SELECT RAISE(ABORT,'watchdog policy is write-once'); END;
CREATE TRIGGER operator_job_watchdog_policies_no_delete
BEFORE DELETE ON operator_job_watchdog_policies
BEGIN SELECT RAISE(ABORT,'watchdog policy is write-once'); END;
CREATE TRIGGER operator_job_watchdog_policies_no_reinsert
BEFORE INSERT ON operator_job_watchdog_policies
WHEN EXISTS(SELECT 1 FROM operator_job_watchdog_policies WHERE
    (NEW.rowid > 0 AND rowid=NEW.rowid) OR job_id=NEW.job_id)
BEGIN SELECT RAISE(ABORT,'watchdog policy identity is write-once'); END;

CREATE TABLE operator_job_termination_records (
    job_id TEXT PRIMARY KEY REFERENCES operator_jobs(id),
    cause TEXT NOT NULL CHECK(cause IN ('watchdog','absolute_deadline','owner_failure')),
    watchdog_event_sequence INTEGER,
    watchdog_event_sha256 TEXT CHECK(length(watchdog_event_sha256)=64
        AND watchdog_event_sha256 NOT GLOB '*[^0-9a-f]*'),
    owner_name TEXT NOT NULL,
    root_pid INTEGER NOT NULL CHECK(root_pid > 0),
    progress_sequence INTEGER,
    activity_id TEXT,
    phase TEXT,
    termination_evidence TEXT NOT NULL CHECK(termination_evidence IN (
        'invoked_affected','invoked_no_effect','indeterminate'
    )),
    total_processes INTEGER NOT NULL CHECK(total_processes >= 0),
    active_processes INTEGER NOT NULL CHECK(active_processes >= 0),
    observation_diagnostic TEXT,
    initiated_at_utc TEXT NOT NULL CHECK(initiated_at_utc GLOB '*Z'),
    completed_at_utc TEXT NOT NULL CHECK(completed_at_utc GLOB '*Z'),
    uncertainty TEXT NOT NULL,
    CHECK((watchdog_event_sequence IS NULL) = (watchdog_event_sha256 IS NULL))
) STRICT;
CREATE TRIGGER operator_job_termination_records_valid_append
BEFORE INSERT ON operator_job_termination_records
BEGIN
    SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM operator_jobs WHERE id=NEW.job_id
        AND state='running' AND owner_name=NEW.owner_name AND pid=NEW.root_pid
    ) THEN RAISE(ABORT,'termination record identity differs from the running job') END;
    SELECT CASE WHEN NEW.cause='absolute_deadline' AND NOT EXISTS(
        SELECT 1 FROM operator_jobs j WHERE j.id=NEW.job_id
        AND rtb_utc_to_microseconds(j.deadline_at_utc) IS NOT NULL
        AND rtb_utc_to_microseconds(NEW.initiated_at_utc) IS NOT NULL
        AND rtb_utc_to_microseconds(j.deadline_at_utc)<=rtb_utc_to_microseconds(NEW.initiated_at_utc)
    ) THEN RAISE(ABORT,'absolute deadline termination lacks a reached persisted deadline') END;
    SELECT CASE WHEN NEW.cause='absolute_deadline' AND (
        rtb_utc_to_microseconds(NEW.initiated_at_utc) IS NULL
        OR rtb_utc_to_microseconds(NEW.completed_at_utc) IS NULL
        OR rtb_utc_to_microseconds(NEW.initiated_at_utc)>rtb_utc_to_microseconds(NEW.completed_at_utc)
    ) THEN RAISE(ABORT,'absolute deadline termination completion precedes initiation') END;
    SELECT CASE WHEN NEW.cause='watchdog' AND NOT EXISTS(
        SELECT 1 FROM operator_job_watchdog_events e WHERE e.job_id=NEW.job_id
        AND e.sequence=NEW.watchdog_event_sequence AND e.evidence_sha256=NEW.watchdog_event_sha256
        AND e.decision='TERMINATE_REQUESTED' AND e.progress_sequence IS NEW.progress_sequence
        AND rtb_utc_to_microseconds(e.recorded_at_utc) IS NOT NULL
        AND rtb_utc_to_microseconds(NEW.initiated_at_utc) IS NOT NULL
        AND rtb_utc_to_microseconds(e.recorded_at_utc)<=rtb_utc_to_microseconds(NEW.initiated_at_utc)
    ) THEN RAISE(ABORT,'watchdog termination record lacks exact event authority') END;
END;
CREATE TRIGGER operator_job_termination_records_no_update
BEFORE UPDATE ON operator_job_termination_records
BEGIN SELECT RAISE(ABORT,'termination record is immutable'); END;
CREATE TRIGGER operator_job_termination_records_no_delete
BEFORE DELETE ON operator_job_termination_records
BEGIN SELECT RAISE(ABORT,'termination record is immutable'); END;

DROP TRIGGER drive_recoveries_valid_predecessor;
CREATE TRIGGER drive_recoveries_valid_predecessor BEFORE INSERT ON drive_recoveries
WHEN NOT EXISTS(
    SELECT 1 FROM operator_jobs p WHERE p.id=NEW.predecessor_job_id
    AND p.kind='drive' AND p.owner_kind='windows-job' AND p.owner_name IS NOT NULL
    AND (
        p.state='failed' OR (
            p.state='lost' AND EXISTS(
                SELECT 1 FROM operator_job_termination_records t
                JOIN operator_job_tree_end_authorities a ON a.operator_job_id=t.job_id
                JOIN professional_claim_releases r ON r.operator_job_id=t.job_id
                    AND t.activity_id=r.attempt_id || ':mt5'
                WHERE t.job_id=p.id AND t.cause IN ('watchdog','absolute_deadline')
                AND t.termination_evidence='invoked_affected' AND t.uncertainty='none'
                AND t.active_processes=0
            )
        )
    )
)
BEGIN SELECT RAISE(ABORT,'drive recovery requires a failed or conclusively released controlled predecessor'); END;
"""

_MIGRATION_069_TERMINATION_RECORD_REINSERT_GUARD = """
CREATE TRIGGER operator_job_termination_records_no_reinsert
BEFORE INSERT ON operator_job_termination_records
WHEN EXISTS(SELECT 1 FROM operator_job_termination_records WHERE
    (NEW.rowid > 0 AND rowid=NEW.rowid) OR job_id=NEW.job_id)
BEGIN SELECT RAISE(ABORT,'termination record identity is immutable'); END;
"""

_MIGRATION_070_UNATTENDED_MISSIONS = """
CREATE TABLE unattended_missions(
    mission_id TEXT PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK(state IN ('AUTHORIZED','ACTIVE','NEEDS_DECISION','REJECTED','INSUFFICIENT_EVIDENCE','APPROVED','EXPIRED','REVOKED')),
    readiness TEXT NOT NULL CHECK(readiness IN ('ready_to_author','authoring_verified','ready_for_pipeline_admission')),
    measured_outcome TEXT,
    pending_action TEXT,
    authorization_json TEXT NOT NULL,
    expires_at_utc TEXT NOT NULL
) STRICT;
CREATE TABLE unattended_mission_effects(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    effect_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    PRIMARY KEY(mission_id, effect_id)
) STRICT;
CREATE TRIGGER unattended_missions_no_delete BEFORE DELETE ON unattended_missions
BEGIN SELECT RAISE(ABORT,'unattended mission is immutable'); END;
"""


_MIGRATION_071_UNATTENDED_MISSION_INTEGRITY = """
/* Migration 070 is retained byte-for-byte.  This follow-up makes the
   authority/content identity immutable while retaining the mission's explicit
   state projection as the only mutable surface. */
CREATE TRIGGER unattended_missions_identity_no_update BEFORE UPDATE OF
    mission_id, digest, authorization_json, expires_at_utc ON unattended_missions
BEGIN SELECT RAISE(ABORT,'unattended mission is immutable'); END;
CREATE TRIGGER unattended_missions_no_reinsert BEFORE INSERT ON unattended_missions
WHEN EXISTS(SELECT 1 FROM unattended_missions WHERE mission_id=NEW.mission_id
    OR digest=NEW.digest OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission identity is immutable'); END;
CREATE TABLE unattended_mission_transitions(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    ordinal INTEGER NOT NULL CHECK(ordinal > 0),
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    readiness TEXT NOT NULL,
    measured_outcome TEXT,
    effect_id TEXT,
    recorded_at_utc TEXT NOT NULL,
    PRIMARY KEY(mission_id, ordinal)
) STRICT;
CREATE TRIGGER unattended_mission_transitions_no_update BEFORE UPDATE ON unattended_mission_transitions
BEGIN SELECT RAISE(ABORT,'unattended mission transition is append-only'); END;
CREATE TRIGGER unattended_mission_transitions_no_delete BEFORE DELETE ON unattended_mission_transitions
BEGIN SELECT RAISE(ABORT,'unattended mission transition is append-only'); END;
CREATE TRIGGER unattended_mission_transitions_no_reinsert BEFORE INSERT ON unattended_mission_transitions
WHEN EXISTS(SELECT 1 FROM unattended_mission_transitions WHERE
    mission_id=NEW.mission_id AND (ordinal=NEW.ordinal OR (NEW.rowid > 0 AND rowid=NEW.rowid)))
BEGIN SELECT RAISE(ABORT,'unattended mission transition is append-only'); END;
ALTER TABLE unattended_mission_effects ADD COLUMN intent_sha256 TEXT;
ALTER TABLE unattended_mission_effects ADD COLUMN result_sha256 TEXT;
ALTER TABLE unattended_mission_effects ADD COLUMN state TEXT NOT NULL DEFAULT 'PENDING'
    CHECK(state IN ('PENDING','DISPATCHED','ACKNOWLEDGED','UNCERTAIN','COMMITTED'));
CREATE UNIQUE INDEX unattended_mission_effects_one_oos_per_mission
    ON unattended_mission_effects(mission_id, kind) WHERE kind='final_oos';
CREATE TRIGGER unattended_mission_effects_no_delete BEFORE DELETE ON unattended_mission_effects
BEGIN SELECT RAISE(ABORT,'unattended mission effect is immutable'); END;
CREATE TRIGGER unattended_mission_effects_final_oos_no_reinsert BEFORE INSERT ON unattended_mission_effects
WHEN NEW.kind='final_oos' AND EXISTS(SELECT 1 FROM unattended_mission_effects
    WHERE mission_id=NEW.mission_id AND kind=NEW.kind)
BEGIN SELECT RAISE(ABORT,'final OOS was already consumed'); END;
CREATE TRIGGER unattended_mission_effects_no_reinsert BEFORE INSERT ON unattended_mission_effects
WHEN EXISTS(SELECT 1 FROM unattended_mission_effects WHERE effect_id=NEW.effect_id
    OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission effect identity is immutable'); END;
"""

_MIGRATION_072_UNATTENDED_MISSION_AUTOMATIC_CONTINUATION = """
/* The adapter result class is immutable evidence.  It lets restart logic
   distinguish a completed rejection from retryable infrastructure failure
   without ever redispatching an ambiguous effect. */
ALTER TABLE unattended_mission_effects ADD COLUMN result_kind TEXT;
"""


_MIGRATION_073_UNATTENDED_MISSION_EFFECT_TRANSITIONS = """
/* Preserve 070--072 verbatim. Effects are immutable identities: only their
   one-way dispatch result may be recorded. Mission projection updates are
   restricted to the state-machine edges the repository uses. */
CREATE TRIGGER unattended_mission_effects_identity_no_update BEFORE UPDATE OF
    mission_id,effect_id,kind,intent_sha256 ON unattended_mission_effects
BEGIN SELECT RAISE(ABORT,'unattended mission effect identity is immutable'); END;
CREATE TRIGGER unattended_mission_effects_transition_guard BEFORE UPDATE ON unattended_mission_effects
WHEN NOT (
    (OLD.state='DISPATCHED' AND NEW.state='ACKNOWLEDGED'
     AND NEW.result_sha256 IS NOT NULL AND NEW.result_kind IS NOT NULL
     AND NEW.mission_id=OLD.mission_id AND NEW.effect_id=OLD.effect_id
     AND NEW.kind=OLD.kind AND NEW.intent_sha256=OLD.intent_sha256)
    OR (OLD.state='DISPATCHED' AND NEW.state='UNCERTAIN'
     AND NEW.result_sha256 IS NULL AND NEW.result_kind IS NULL
     AND NEW.mission_id=OLD.mission_id AND NEW.effect_id=OLD.effect_id
     AND NEW.kind=OLD.kind AND NEW.intent_sha256=OLD.intent_sha256)
    OR (OLD.state='ACKNOWLEDGED' AND NEW.state='ACKNOWLEDGED'
        AND NEW.result_sha256=OLD.result_sha256 AND NEW.result_kind=OLD.result_kind
        AND NEW.mission_id=OLD.mission_id AND NEW.effect_id=OLD.effect_id
        AND NEW.kind=OLD.kind AND NEW.intent_sha256=OLD.intent_sha256)
)
BEGIN SELECT RAISE(ABORT,'unattended mission effect transition is immutable'); END;
CREATE TRIGGER unattended_missions_projection_transition_guard BEFORE UPDATE ON unattended_missions
WHEN NOT (
    (OLD.state='AUTHORIZED' AND NEW.state IN ('ACTIVE','EXPIRED','REVOKED'))
    OR (OLD.state='ACTIVE' AND NEW.state IN ('ACTIVE','NEEDS_DECISION','REJECTED','INSUFFICIENT_EVIDENCE','APPROVED','EXPIRED','REVOKED'))
    OR (OLD.state='NEEDS_DECISION' AND NEW.state IN ('ACTIVE','NEEDS_DECISION','EXPIRED','REVOKED'))
)
BEGIN SELECT RAISE(ABORT,'unattended mission transition is invalid'); END;
"""


_MIGRATION_079_UNATTENDED_MISSION_EXECUTION_BUDGET_RESERVATIONS = """
/* Reservations are durable pre-dispatch consumption.  They are never released:
   an uncertain external effect remains charged to the frozen mission authority. */
CREATE TABLE unattended_mission_budget_reservations(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    reservation_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK(kind IN (
        'MODEL1','MODEL4_REVALIDATION','FINAL_OOS','DRIVE_ADMISSION','TRANSIENT_RETRY'
    )),
    logical_subject TEXT NOT NULL,
    intent_sha256 TEXT NOT NULL CHECK(
        length(intent_sha256)=64 AND intent_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    reserved_at_utc TEXT NOT NULL CHECK(reserved_at_utc GLOB '????-??-??T??:??:??Z'),
    PRIMARY KEY(mission_id,reservation_id)
) STRICT;
CREATE TRIGGER unattended_mission_budget_reservations_no_update BEFORE UPDATE ON unattended_mission_budget_reservations
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_budget_reservations_no_delete BEFORE DELETE ON unattended_mission_budget_reservations
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_budget_reservations_no_reinsert BEFORE INSERT ON unattended_mission_budget_reservations
WHEN EXISTS(SELECT 1 FROM unattended_mission_budget_reservations WHERE reservation_id=NEW.reservation_id
    OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_budget_reservations_requires_write_authority BEFORE INSERT ON unattended_mission_budget_reservations
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_budget_reservations_domain BEFORE INSERT ON unattended_mission_budget_reservations
WHEN length(NEW.reservation_id)=0 OR length(NEW.logical_subject)=0
 OR NEW.reserved_at_utc NOT GLOB '????-??-??T??:??:??Z'
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation domain is invalid'); END;
"""


_MIGRATION_080_UNATTENDED_MISSION_BUDGET_RESERVATION_MICROSECONDS = """
/* Migration 079 stored canonical UTC seconds. Rebuild under the same name so
   historical whole-second facts stay valid while new facts retain microseconds. */
DROP TRIGGER unattended_mission_budget_reservations_no_update;
DROP TRIGGER unattended_mission_budget_reservations_no_delete;
DROP TRIGGER unattended_mission_budget_reservations_no_reinsert;
DROP TRIGGER unattended_mission_budget_reservations_requires_write_authority;
DROP TRIGGER unattended_mission_budget_reservations_domain;
ALTER TABLE unattended_mission_budget_reservations RENAME TO unattended_mission_budget_reservations_079;
CREATE TABLE unattended_mission_budget_reservations(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    reservation_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK(kind IN (
        'MODEL1','MODEL4_REVALIDATION','FINAL_OOS','DRIVE_ADMISSION','TRANSIENT_RETRY'
    )),
    logical_subject TEXT NOT NULL,
    intent_sha256 TEXT NOT NULL CHECK(
        length(intent_sha256)=64 AND intent_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    reserved_at_utc TEXT NOT NULL CHECK(
        reserved_at_utc GLOB '????-??-??T??:??:??Z'
        OR reserved_at_utc GLOB '????-??-??T??:??:??.??????Z'
    ),
    PRIMARY KEY(mission_id,reservation_id)
) STRICT;
INSERT INTO unattended_mission_budget_reservations(
    rowid,mission_id,reservation_id,kind,logical_subject,intent_sha256,reserved_at_utc
) SELECT rowid,mission_id,reservation_id,kind,logical_subject,intent_sha256,reserved_at_utc
FROM unattended_mission_budget_reservations_079;
DROP TABLE unattended_mission_budget_reservations_079;
CREATE TRIGGER unattended_mission_budget_reservations_no_update BEFORE UPDATE ON unattended_mission_budget_reservations
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_budget_reservations_no_delete BEFORE DELETE ON unattended_mission_budget_reservations
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_budget_reservations_no_reinsert BEFORE INSERT ON unattended_mission_budget_reservations
WHEN EXISTS(SELECT 1 FROM unattended_mission_budget_reservations WHERE reservation_id=NEW.reservation_id
    OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_budget_reservations_requires_write_authority BEFORE INSERT ON unattended_mission_budget_reservations
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_budget_reservations_domain BEFORE INSERT ON unattended_mission_budget_reservations
WHEN length(NEW.reservation_id)=0 OR length(NEW.logical_subject)=0
 OR NOT (
    NEW.reserved_at_utc GLOB '????-??-??T??:??:??Z'
    OR NEW.reserved_at_utc GLOB '????-??-??T??:??:??.??????Z'
 )
BEGIN SELECT RAISE(ABORT,'unattended mission budget reservation domain is invalid'); END;
"""


_MIGRATION_082_UNATTENDED_MISSION_SCREENING_CONTINUATIONS = """
CREATE TABLE unattended_mission_drive_continuations(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    predecessor_operator_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
    continuation_operator_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
    final_oos_effect_id TEXT UNIQUE REFERENCES unattended_mission_effects(effect_id),
    screening_decision_recorded_at_utc TEXT NOT NULL,
    PRIMARY KEY(mission_id, continuation_operator_job_id),
    UNIQUE(mission_id, candidate_id, screening_decision_recorded_at_utc)
) STRICT;
CREATE TRIGGER unattended_mission_drive_continuations_no_update BEFORE UPDATE ON unattended_mission_drive_continuations
BEGIN SELECT RAISE(ABORT,'unattended mission continuation is immutable'); END;
CREATE TRIGGER unattended_mission_drive_continuations_no_delete BEFORE DELETE ON unattended_mission_drive_continuations
BEGIN SELECT RAISE(ABORT,'unattended mission continuation is immutable'); END;
CREATE TRIGGER unattended_mission_drive_continuations_no_reinsert BEFORE INSERT ON unattended_mission_drive_continuations
WHEN EXISTS(SELECT 1 FROM unattended_mission_drive_continuations WHERE
    predecessor_operator_job_id=NEW.predecessor_operator_job_id
    OR continuation_operator_job_id=NEW.continuation_operator_job_id
    OR (NEW.final_oos_effect_id IS NOT NULL AND final_oos_effect_id=NEW.final_oos_effect_id)
    OR (mission_id=NEW.mission_id AND candidate_id=NEW.candidate_id
        AND screening_decision_recorded_at_utc=NEW.screening_decision_recorded_at_utc)
    OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission continuation is immutable'); END;
CREATE TRIGGER unattended_mission_drive_continuations_requires_write_authority BEFORE INSERT ON unattended_mission_drive_continuations
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_drive_continuations_subjects BEFORE INSERT ON unattended_mission_drive_continuations
WHEN NOT EXISTS(SELECT 1 FROM unattended_mission_campaign_bindings b
    JOIN candidates c ON c.id=NEW.candidate_id AND c.campaign_id=b.campaign_id
    JOIN operator_jobs p ON p.id=NEW.predecessor_operator_job_id AND p.kind='drive'
    JOIN operator_jobs n ON n.id=NEW.continuation_operator_job_id AND n.kind='drive'
    JOIN screening_decisions s ON s.candidate_id=NEW.candidate_id AND s.campaign_id=NEW.campaign_id
        AND s.decision='continue' AND s.recorded_at_utc=NEW.screening_decision_recorded_at_utc
    WHERE b.mission_id=NEW.mission_id AND b.campaign_id=NEW.campaign_id
      AND p.candidate_public_id=c.candidate_id AND n.candidate_public_id=c.candidate_id
      AND (NEW.final_oos_effect_id IS NULL OR EXISTS(SELECT 1 FROM unattended_mission_effects e
          WHERE e.effect_id=NEW.final_oos_effect_id AND e.mission_id=NEW.mission_id
          AND e.kind='FINAL_OOS' AND e.state='DISPATCHED')))
BEGIN SELECT RAISE(ABORT,'unattended mission continuation subjects are invalid'); END;
"""


_MIGRATION_083_UNATTENDED_MISSION_POST_SCREENING_FINAL_OOS_GRANTS = """
/* The original mission authorization is immutable. A human may append one
   actor-attributed final-OOS grant only after the durable screening continue. */
CREATE TABLE unattended_mission_post_screening_final_oos_grants(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    predecessor_operator_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
    grant_id TEXT NOT NULL UNIQUE,
    actor TEXT NOT NULL,
    screening_decision_recorded_at_utc TEXT NOT NULL,
    granted_at_utc TEXT NOT NULL,
    PRIMARY KEY(mission_id,candidate_id)
) STRICT;
CREATE TRIGGER unattended_mission_post_screening_final_oos_grants_no_update BEFORE UPDATE ON unattended_mission_post_screening_final_oos_grants
BEGIN SELECT RAISE(ABORT,'unattended mission post-screening final-OOS grant is immutable'); END;
CREATE TRIGGER unattended_mission_post_screening_final_oos_grants_no_delete BEFORE DELETE ON unattended_mission_post_screening_final_oos_grants
BEGIN SELECT RAISE(ABORT,'unattended mission post-screening final-OOS grant is immutable'); END;
CREATE TRIGGER unattended_mission_post_screening_final_oos_grants_no_reinsert BEFORE INSERT ON unattended_mission_post_screening_final_oos_grants
WHEN EXISTS(SELECT 1 FROM unattended_mission_post_screening_final_oos_grants WHERE
    grant_id=NEW.grant_id
    OR predecessor_operator_job_id=NEW.predecessor_operator_job_id
    OR (mission_id=NEW.mission_id AND candidate_id=NEW.candidate_id)
    OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission post-screening final-OOS grant is immutable'); END;
CREATE TRIGGER unattended_mission_post_screening_final_oos_grants_requires_write_authority BEFORE INSERT ON unattended_mission_post_screening_final_oos_grants
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_post_screening_final_oos_grants_subjects BEFORE INSERT ON unattended_mission_post_screening_final_oos_grants
WHEN length(NEW.grant_id)=0 OR length(trim(NEW.actor))=0
 OR NOT EXISTS(SELECT 1 FROM unattended_mission_campaign_bindings b
    JOIN candidates c ON c.id=NEW.candidate_id AND c.campaign_id=b.campaign_id
    JOIN screening_decisions s ON s.candidate_id=NEW.candidate_id AND s.campaign_id=NEW.campaign_id
        AND s.decision='continue' AND s.recorded_at_utc=NEW.screening_decision_recorded_at_utc
    JOIN unattended_mission_drive_bindings d ON d.mission_id=NEW.mission_id
        AND d.candidate_id=NEW.candidate_id AND d.operator_job_id=NEW.predecessor_operator_job_id
    JOIN operator_jobs j ON j.id=d.operator_job_id AND j.kind='drive'
        AND j.state='succeeded' AND j.exit_code=0 AND json_valid(j.stdout)
    WHERE b.mission_id=NEW.mission_id AND b.campaign_id=NEW.campaign_id
      AND j.candidate_public_id=c.candidate_id
      AND j.campaign_public_id=(SELECT campaign_id FROM campaigns WHERE id=NEW.campaign_id)
      AND json_extract(j.stdout,'$.kind')='OPERATOR_DECISION_REQUIRED'
      AND json_extract(j.stdout,'$.exit_code')=0
      AND json_extract(j.stdout,'$.candidate_id')=c.candidate_id
      AND json_extract(j.stdout,'$.campaign_id')=(SELECT campaign_id FROM campaigns WHERE id=NEW.campaign_id)
      AND json_extract(j.stdout,'$.retry_hint')='screening-continue'
      AND json_extract(j.stdout,'$.divergence_incident_id') IS NULL
      AND json_extract(j.stdout,'$.final_state')='OPTIMIZED'
      AND json_extract(j.stdout,'$.stopped_at')='OPTIMIZED')
BEGIN SELECT RAISE(ABORT,'unattended mission post-screening final-OOS grant subjects are invalid'); END;
"""


_MIGRATION_084_REFUSED_MISSION_CONTINUATION_RECOVERY = """
/* Permit only the historic, pre-dispatch continuation-authentication refusal.
   All other refused drives remain deliberately unrecoverable. */
DROP TRIGGER drive_recoveries_valid_predecessor;
CREATE TRIGGER drive_recoveries_valid_predecessor BEFORE INSERT ON drive_recoveries
WHEN NOT EXISTS(
    SELECT 1 FROM operator_jobs p WHERE p.id=NEW.predecessor_job_id
    AND p.kind='drive' AND p.owner_kind='windows-job' AND p.owner_name IS NOT NULL
    AND (
        p.state='failed' OR (
            p.state='lost' AND EXISTS(
                SELECT 1 FROM operator_job_termination_records t
                JOIN operator_job_tree_end_authorities a ON a.operator_job_id=t.job_id
                JOIN professional_claim_releases r ON r.operator_job_id=t.job_id
                    AND t.activity_id=r.attempt_id || ':mt5'
                WHERE t.job_id=p.id AND t.cause IN ('watchdog','absolute_deadline')
                AND t.termination_evidence='invoked_affected' AND t.uncertainty='none'
                AND t.active_processes=0
            )
        ) OR (
            p.state='refused' AND p.exit_code=5 AND json_valid(p.stdout)
            AND json_extract(p.stdout,'$.kind')='REFUSED'
            AND json_extract(p.stdout,'$.exit_code')=5
            AND json_extract(p.stdout,'$.failure')='mission/job/candidate/campaign binding is not authenticated'
            AND json_type(p.stdout,'$.attempts')='null'
            AND json_type(p.stdout,'$.oos_backtest_id')='null'
            AND json_type(p.stdout,'$.final_state')='null'
            AND json_type(p.stdout,'$.stopped_at')='null'
            AND EXISTS(
                SELECT 1 FROM unattended_mission_drive_continuations n
                JOIN unattended_mission_drive_bindings d ON d.mission_id=n.mission_id
                    AND d.candidate_id=n.candidate_id
                    AND d.operator_job_id=n.predecessor_operator_job_id
                JOIN unattended_mission_campaign_bindings b ON b.mission_id=n.mission_id
                WHERE n.continuation_operator_job_id=p.id
                  AND n.campaign_id=b.campaign_id AND n.candidate_id=d.candidate_id
                  AND p.candidate_public_id=(SELECT candidate_id FROM candidates WHERE id=n.candidate_id)
                  AND p.campaign_public_id=(SELECT campaign_id FROM campaigns WHERE id=n.campaign_id)
                  AND json_extract(p.stdout,'$.candidate_id')=(SELECT candidate_id FROM candidates WHERE id=n.candidate_id)
                  AND json_extract(p.stdout,'$.campaign_id')=(SELECT campaign_id FROM campaigns WHERE id=n.campaign_id)
            )
            AND NOT EXISTS(SELECT 1 FROM professional_stage_attempts a WHERE a.candidate_id=(
                SELECT n.candidate_id FROM unattended_mission_drive_continuations n
                WHERE n.continuation_operator_job_id=p.id
            ))
            AND NOT EXISTS(SELECT 1 FROM professional_execution_claim_bindings e WHERE e.operator_job_id=p.id)
            AND NOT EXISTS(SELECT 1 FROM operator_job_oos_bindings o WHERE o.operator_job_id=p.id)
        )
    )
)
BEGIN SELECT RAISE(ABORT,'drive recovery requires a failed, conclusively released controlled, or exact pre-dispatch mission-authentication predecessor'); END;
"""


_MIGRATION_085_MISSION_TECHNICAL_RECOVERY_AUTHORITY = """
/* An authorized technical retry is append-only authority, distinct from the
   original mission authorization and from the generic recovery lineage. */
CREATE TABLE unattended_mission_technical_recovery_authorities(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    technical_failure_effect_id TEXT NOT NULL UNIQUE REFERENCES unattended_mission_effects(effect_id),
    recovery_effect_id TEXT NOT NULL UNIQUE REFERENCES unattended_mission_effects(effect_id),
    predecessor_operator_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
    successor_operator_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
    actor TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    drive_admission_extension INTEGER NOT NULL CHECK(drive_admission_extension=1),
    transient_retry_extension INTEGER NOT NULL CHECK(transient_retry_extension=1),
    expires_at_utc TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    PRIMARY KEY(mission_id, predecessor_operator_job_id)
) STRICT;
CREATE TRIGGER unattended_mission_technical_recovery_authorities_no_update BEFORE UPDATE ON unattended_mission_technical_recovery_authorities
BEGIN SELECT RAISE(ABORT,'mission technical recovery authority is immutable'); END;
CREATE TRIGGER unattended_mission_technical_recovery_authorities_no_delete BEFORE DELETE ON unattended_mission_technical_recovery_authorities
BEGIN SELECT RAISE(ABORT,'mission technical recovery authority is immutable'); END;
CREATE TRIGGER unattended_mission_technical_recovery_authorities_no_reinsert BEFORE INSERT ON unattended_mission_technical_recovery_authorities
WHEN EXISTS(SELECT 1 FROM unattended_mission_technical_recovery_authorities WHERE
    technical_failure_effect_id=NEW.technical_failure_effect_id
    OR recovery_effect_id=NEW.recovery_effect_id
    OR predecessor_operator_job_id=NEW.predecessor_operator_job_id
    OR successor_operator_job_id=NEW.successor_operator_job_id
    OR idempotency_key=NEW.idempotency_key
    OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'mission technical recovery authority is immutable'); END;
CREATE TRIGGER unattended_mission_technical_recovery_authorities_requires_write_authority BEFORE INSERT ON unattended_mission_technical_recovery_authorities
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_technical_recovery_authorities_subjects BEFORE INSERT ON unattended_mission_technical_recovery_authorities
WHEN length(trim(NEW.actor))=0 OR length(NEW.idempotency_key)=0
 OR NOT EXISTS(SELECT 1 FROM unattended_mission_campaign_bindings b
    JOIN candidates c ON c.id=NEW.candidate_id AND c.campaign_id=NEW.campaign_id
    JOIN campaigns campaign ON campaign.id=NEW.campaign_id
    JOIN operator_jobs p ON p.id=NEW.predecessor_operator_job_id AND p.kind='drive'
        AND p.candidate_public_id=c.candidate_id AND p.campaign_public_id=campaign.campaign_id
    JOIN operator_jobs s ON s.id=NEW.successor_operator_job_id AND s.kind='drive'
        AND s.action='drive_recovery' AND s.candidate_public_id=p.candidate_public_id
        AND s.campaign_public_id IS p.campaign_public_id AND s.terminal_id IS p.terminal_id
        AND s.arguments_json=p.arguments_json AND s.intent_sha256 IS p.intent_sha256
        AND s.deadline_at_utc IS p.deadline_at_utc
    JOIN drive_recoveries r ON r.predecessor_job_id=p.id AND r.successor_job_id=s.id
    JOIN unattended_mission_drive_continuations n ON n.mission_id=NEW.mission_id
        AND n.campaign_id=NEW.campaign_id AND n.candidate_id=NEW.candidate_id
        AND n.continuation_operator_job_id=r.root_job_id
    JOIN unattended_mission_effects failure ON failure.effect_id=NEW.technical_failure_effect_id
        AND failure.mission_id=NEW.mission_id
    JOIN unattended_mission_transitions failed ON failed.mission_id=NEW.mission_id
        AND failed.effect_id=failure.effect_id AND failed.to_state='NEEDS_DECISION'
        AND failed.measured_outcome='technical_execution_failure'
    JOIN unattended_mission_effects recovery ON recovery.effect_id=NEW.recovery_effect_id
        AND recovery.mission_id=NEW.mission_id AND recovery.kind='recovery' AND recovery.state='DISPATCHED'
    JOIN unattended_mission_transitions resumed ON resumed.mission_id=NEW.mission_id
        AND resumed.effect_id=recovery.effect_id AND resumed.from_state='NEEDS_DECISION'
        AND resumed.to_state='ACTIVE'
    WHERE b.mission_id=NEW.mission_id)
 OR NOT EXISTS(SELECT 1 FROM unattended_mission_budget_reservations d
    JOIN operator_jobs s ON s.id=NEW.successor_operator_job_id
    WHERE d.mission_id=NEW.mission_id AND d.kind='DRIVE_ADMISSION'
      AND d.logical_subject=s.id AND d.intent_sha256=s.intent_sha256)
 OR NOT EXISTS(SELECT 1 FROM unattended_mission_budget_reservations t
    JOIN operator_jobs s ON s.id=NEW.successor_operator_job_id
    WHERE t.mission_id=NEW.mission_id AND t.kind='TRANSIENT_RETRY'
      AND t.logical_subject=s.id AND t.intent_sha256=s.intent_sha256)
BEGIN SELECT RAISE(ABORT,'mission technical recovery authority subjects are invalid'); END;
CREATE TABLE unattended_mission_technical_recovery_transient_uses(
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    successor_operator_job_id TEXT NOT NULL UNIQUE REFERENCES operator_jobs(id),
    reservation_id TEXT NOT NULL UNIQUE REFERENCES unattended_mission_budget_reservations(reservation_id),
    retry_subject TEXT NOT NULL,
    intent_sha256 TEXT NOT NULL CHECK(length(intent_sha256)=64 AND intent_sha256 NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY(mission_id, successor_operator_job_id)
) STRICT;
CREATE TRIGGER unattended_mission_technical_recovery_transient_uses_no_update BEFORE UPDATE ON unattended_mission_technical_recovery_transient_uses
BEGIN SELECT RAISE(ABORT,'mission technical recovery transient use is immutable'); END;
CREATE TRIGGER unattended_mission_technical_recovery_transient_uses_no_delete BEFORE DELETE ON unattended_mission_technical_recovery_transient_uses
BEGIN SELECT RAISE(ABORT,'mission technical recovery transient use is immutable'); END;
CREATE TRIGGER unattended_mission_technical_recovery_transient_uses_no_reinsert BEFORE INSERT ON unattended_mission_technical_recovery_transient_uses
WHEN EXISTS(SELECT 1 FROM unattended_mission_technical_recovery_transient_uses WHERE
    successor_operator_job_id=NEW.successor_operator_job_id OR reservation_id=NEW.reservation_id
    OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'mission technical recovery transient use is immutable'); END;
CREATE TRIGGER unattended_mission_technical_recovery_transient_uses_requires_write_authority BEFORE INSERT ON unattended_mission_technical_recovery_transient_uses
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_technical_recovery_transient_uses_subjects BEFORE INSERT ON unattended_mission_technical_recovery_transient_uses
WHEN length(NEW.retry_subject)=0 OR NOT EXISTS(
    SELECT 1 FROM unattended_mission_technical_recovery_authorities a
    JOIN operator_jobs j ON j.id=a.successor_operator_job_id
    JOIN unattended_mission_budget_reservations r ON r.reservation_id=NEW.reservation_id
    WHERE a.mission_id=NEW.mission_id AND a.successor_operator_job_id=NEW.successor_operator_job_id
      AND r.mission_id=a.mission_id AND r.kind='TRANSIENT_RETRY'
      AND r.logical_subject=j.id AND r.intent_sha256=j.intent_sha256)
BEGIN SELECT RAISE(ABORT,'mission technical recovery transient use is invalid'); END;
"""


_MIGRATION_086_STRATEGY_LIBRARY = """
-- Feature `reusable-strategy-library`, T1. Additive on top of migrations
-- 001-085: it modifies no prior migration script in any way.
--
-- THREE append-only identity layers, deliberately kept SEPARATE from the
-- native campaign/design/strategy/candidate identities (which this
-- migration only REFERENCES, never alters):
--   1. `strategy_library_strategies` -- the stable, human-named grouping;
--   2. `strategy_library_versions`  -- one immutable authored source
--      version, pinned by canonical digests, with the registration request
--      identity that makes a retry idempotent;
--   3. `strategy_library_evaluation_links` -- one reuse of one version in
--      one market evaluation, bound to that version's exact manifest
--      digest and to the native identities of that evaluation. A native
--      identity is never PARTIAL: naming a design or a candidate without
--      the campaign they belong to is refused, each must belong to that
--      campaign, and a named candidate must be the exact candidate the
--      named design minted (`strategy_designs.candidate_id` -- the linkage
--      authority migration 015 established; there is deliberately no
--      reverse column on `candidates`).
--
-- NO PATH IS EVER STORED. A version row records the SHA-256 of its source
-- bytes; the managed artifact root that holds those bytes is selected by
-- the application, never by a caller and never by a record.
--
-- Every digest column is structurally bound to the JSON column it
-- describes (`<x>_sha256 = rtb_sha256(<x>_json)`, the same rule migration
-- 065 uses), and the manifest is additionally bound to the columns it
-- pins via `json_type(...) IS ...` / `json_extract(...) IS ...`. The `IS`
-- operator is load-bearing: a plain `=` would evaluate to NULL for a
-- MISSING JSON key, and a CHECK constraint passes on NULL -- `IS` is
-- null-safe, so an absent key fails closed instead.
--
-- WHAT IS DELIBERATELY NOT A CHECK: whether the manifest's EMBEDDED
-- `$.dependencies` / `$.supported_inputs` / `$.description` still agree
-- with the `dependencies_json` / `supported_inputs_json` / `description`
-- columns beside them. That tie is enforced on READ, in Python, by
-- `rtb.storage.strategy_library._version_record()` -- because a CHECK
-- comparing them would have to rest on SQLite's JSON re-rendering being
-- byte-identical to this codebase's canonical Python encoding, which is
-- NOT true in general (both writers happen to emit the same unicode escape
-- form for non-ASCII text, but that is a shared implementation detail of
-- two independent renderers, not a contract).
-- A CHECK that wrongly refused a legitimate free-text description would be
-- an outage; a read that re-derives every digest and refuses a disagreeing
-- row fails closed instead, and the sanctioned writer derives all of these
-- columns from ONE payload, so it can never produce the disagreement.
CREATE TABLE strategy_library_strategies (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    library_strategy_id TEXT NOT NULL UNIQUE
        CHECK (length(trim(library_strategy_id)) > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    created_at_utc TEXT NOT NULL CHECK (created_at_utc GLOB '????-??-??T??:??:??*Z')
) STRICT;
CREATE TRIGGER strategy_library_strategies_no_update BEFORE UPDATE ON strategy_library_strategies
BEGIN SELECT RAISE(ABORT,'strategy library strategy is write-once'); END;
CREATE TRIGGER strategy_library_strategies_no_delete BEFORE DELETE ON strategy_library_strategies
BEGIN SELECT RAISE(ABORT,'strategy library strategy is write-once'); END;
CREATE TRIGGER strategy_library_strategies_no_reinsert BEFORE INSERT ON strategy_library_strategies
WHEN EXISTS(SELECT 1 FROM strategy_library_strategies
    WHERE library_strategy_id=NEW.library_strategy_id OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library strategy identity is write-once'); END;
CREATE TABLE strategy_library_versions (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    version_id TEXT NOT NULL UNIQUE CHECK (length(trim(version_id)) > 0),
    library_strategy_id TEXT NOT NULL
        REFERENCES strategy_library_strategies(library_strategy_id),
    registration_request_id TEXT NOT NULL UNIQUE
        CHECK (length(trim(registration_request_id)) > 0),
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    source_sha256 TEXT NOT NULL
        CHECK (length(source_sha256)=64 AND source_sha256 NOT GLOB '*[^0-9a-f]*'),
    dependencies_json TEXT NOT NULL CHECK (json_valid(dependencies_json)),
    dependencies_sha256 TEXT NOT NULL CHECK (
        length(dependencies_sha256)=64
        AND dependencies_sha256 NOT GLOB '*[^0-9a-f]*'
        AND dependencies_sha256=rtb_sha256(dependencies_json)),
    supported_inputs_json TEXT NOT NULL CHECK (json_valid(supported_inputs_json)),
    supported_inputs_sha256 TEXT NOT NULL CHECK (
        length(supported_inputs_sha256)=64
        AND supported_inputs_sha256 NOT GLOB '*[^0-9a-f]*'
        AND supported_inputs_sha256=rtb_sha256(supported_inputs_json)),
    provenance_sha256 TEXT CHECK (
        provenance_sha256 IS NULL OR (
            length(provenance_sha256)=64
            AND provenance_sha256 NOT GLOB '*[^0-9a-f]*')),
    manifest_json TEXT NOT NULL CHECK (json_valid(manifest_json)),
    manifest_sha256 TEXT NOT NULL CHECK (
        length(manifest_sha256)=64
        AND manifest_sha256 NOT GLOB '*[^0-9a-f]*'
        AND manifest_sha256=rtb_sha256(manifest_json)),
    created_at_utc TEXT NOT NULL CHECK (created_at_utc GLOB '????-??-??T??:??:??*Z'),
    CHECK (json_type(manifest_json) IS 'object'),
    CHECK (json_type(manifest_json,'$.version_id') IS 'text'
        AND json_extract(manifest_json,'$.version_id') IS version_id),
    CHECK (json_type(manifest_json,'$.library_strategy_id') IS 'text'
        AND json_extract(manifest_json,'$.library_strategy_id') IS library_strategy_id),
    CHECK (json_type(manifest_json,'$.source_sha256') IS 'text'
        AND json_extract(manifest_json,'$.source_sha256') IS source_sha256),
    CHECK (json_type(manifest_json,'$.dependencies_sha256') IS 'text'
        AND json_extract(manifest_json,'$.dependencies_sha256') IS dependencies_sha256),
    CHECK (json_type(manifest_json,'$.supported_inputs_sha256') IS 'text'
        AND json_extract(manifest_json,'$.supported_inputs_sha256') IS supported_inputs_sha256),
    CHECK ((json_type(manifest_json,'$.provenance_sha256') IS 'null'
            AND provenance_sha256 IS NULL)
        OR (json_type(manifest_json,'$.provenance_sha256') IS 'text'
            AND json_extract(manifest_json,'$.provenance_sha256') IS provenance_sha256))
) STRICT;
CREATE TRIGGER strategy_library_versions_no_update BEFORE UPDATE ON strategy_library_versions
BEGIN SELECT RAISE(ABORT,'strategy library version is write-once'); END;
CREATE TRIGGER strategy_library_versions_no_delete BEFORE DELETE ON strategy_library_versions
BEGIN SELECT RAISE(ABORT,'strategy library version is write-once'); END;
CREATE TRIGGER strategy_library_versions_no_reinsert BEFORE INSERT ON strategy_library_versions
WHEN EXISTS(SELECT 1 FROM strategy_library_versions
    WHERE version_id=NEW.version_id
       OR registration_request_id=NEW.registration_request_id
       OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library version identity is write-once'); END;
CREATE TABLE strategy_library_evaluation_links (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    evaluation_link_id TEXT NOT NULL UNIQUE
        CHECK (length(trim(evaluation_link_id)) > 0),
    version_id TEXT NOT NULL REFERENCES strategy_library_versions(version_id),
    manifest_sha256 TEXT NOT NULL
        CHECK (length(manifest_sha256)=64 AND manifest_sha256 NOT GLOB '*[^0-9a-f]*'),
    campaign_id INTEGER REFERENCES campaigns(id),
    design_id TEXT REFERENCES strategy_designs(design_id),
    candidate_id INTEGER REFERENCES candidates(id),
    symbol TEXT CHECK (symbol IS NULL OR length(trim(symbol)) > 0),
    timeframe TEXT CHECK (timeframe IS NULL OR length(trim(timeframe)) > 0),
    effective_inputs_json TEXT NOT NULL CHECK (json_valid(effective_inputs_json)),
    effective_inputs_sha256 TEXT NOT NULL CHECK (
        length(effective_inputs_sha256)=64
        AND effective_inputs_sha256 NOT GLOB '*[^0-9a-f]*'
        AND effective_inputs_sha256=rtb_sha256(effective_inputs_json)),
    native_result_reference TEXT CHECK (
        native_result_reference IS NULL OR length(trim(native_result_reference)) > 0),
    created_at_utc TEXT NOT NULL CHECK (created_at_utc GLOB '????-??-??T??:??:??*Z'),
    CHECK (json_type(effective_inputs_json) IS 'object')
) STRICT;
CREATE TRIGGER strategy_library_evaluation_links_no_update BEFORE UPDATE ON strategy_library_evaluation_links
BEGIN SELECT RAISE(ABORT,'strategy library evaluation link is write-once'); END;
CREATE TRIGGER strategy_library_evaluation_links_no_delete BEFORE DELETE ON strategy_library_evaluation_links
BEGIN SELECT RAISE(ABORT,'strategy library evaluation link is write-once'); END;
CREATE TRIGGER strategy_library_evaluation_links_no_reinsert BEFORE INSERT ON strategy_library_evaluation_links
WHEN EXISTS(SELECT 1 FROM strategy_library_evaluation_links
    WHERE evaluation_link_id=NEW.evaluation_link_id OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library evaluation link identity is write-once'); END;
CREATE TRIGGER strategy_library_evaluation_links_manifest_pin BEFORE INSERT ON strategy_library_evaluation_links
WHEN NOT EXISTS(SELECT 1 FROM strategy_library_versions v
    WHERE v.version_id=NEW.version_id AND v.manifest_sha256=NEW.manifest_sha256)
BEGIN SELECT RAISE(ABORT,'strategy library evaluation link must pin its version manifest'); END;
CREATE TRIGGER strategy_library_evaluation_links_native_identity BEFORE INSERT ON strategy_library_evaluation_links
WHEN ((NEW.design_id IS NOT NULL OR NEW.candidate_id IS NOT NULL) AND NEW.campaign_id IS NULL)
 OR (NEW.design_id IS NOT NULL AND
      (SELECT campaign_id FROM strategy_designs WHERE design_id=NEW.design_id)
        IS NOT NEW.campaign_id)
 OR (NEW.candidate_id IS NOT NULL AND
      (SELECT campaign_id FROM candidates WHERE id=NEW.candidate_id)
        IS NOT NEW.campaign_id)
 OR (NEW.design_id IS NOT NULL AND NEW.candidate_id IS NOT NULL AND
      (SELECT candidate_id FROM strategy_designs WHERE design_id=NEW.design_id)
        IS NOT NEW.candidate_id)
BEGIN SELECT RAISE(ABORT,'strategy library evaluation link native identities must agree'); END;
"""


_MIGRATION_087_STRATEGY_LIBRARY_PUBLICATION = """
-- Feature `reusable-strategy-library`, T2. Additive on top of migrations
-- 001-086: it modifies no prior migration script in any way, and it
-- changes nothing about migration 086's three identity tables (which
-- this feature's T1 landed).
--
-- TWO append-only records, and each exists because the fact it carries
-- cannot be re-derived from anything already persisted:
--
--   1. `strategy_library_registration_pending` -- a native authorship
--      whose publication metadata (name, descriptions, supported-input
--      contract) is not user-confirmed yet. Durable, because the
--      operator completes it in a LATER session: a returned-but-unstored
--      outcome would be lost at process end. RESOLUTION IS DERIVED, NEVER
--      WRITTEN -- a pending item is complete when a
--      `strategy_library_versions` row exists carrying the same
--      `provenance_sha256` -- so this table needs no mutable status
--      column and stays strictly write-once.
--
--   2. `strategy_library_technical_evidence` -- one OBSERVED result per
--      native check (compile/static/smoke/semantic), bound to the exact
--      provenance chain digest it was observed against. Durable because
--      no native check result is persisted: `run_smoke`/`run_semantic`
--      return their verdict as data, and `freeze_and_mint` deliberately
--      does NOT gate on smoke. Without this table a later session could
--      not tell "smoke was never observed" from "smoke passed", and
--      minting would silently become technical qualification -- the one
--      inference this feature forbids.
--
-- APPEND-ONLY, NOT ONE-ROW-PER-CHECK. Evidence for a check kind is a
-- HISTORY: the CURRENT state is the highest-rowid row for
-- (version, kind), and a later matching observation is a NEW row. A
-- write-once one-row-per-kind table could therefore never complete a
-- version whose smoke PASS arrived after publication.
--
-- WHAT IS DELIBERATELY NOT A CHECK: whether an evidence row's
-- `subject_source_sha256`/`subject_ex5_sha256` agree with the subject the
-- version's provenance document names. The version stores that document
-- only as a DIGEST (`provenance_sha256`), so SQL has nothing to compare
-- them against. The service that writes both derives them from ONE
-- resolution, and the read path re-derives the projection. The one
-- structural tie that IS available -- an evidence row must name a version
-- whose recorded provenance digest equals its own -- is enforced by the
-- trigger below, and it is the tie that makes "matching evidence"
-- checkable at all.
--
-- Every digest column is bound to the JSON column it describes
-- (`<x>_sha256 = rtb_sha256(<x>_json)`, the rule migrations 065 and 086
-- already use), and each table carries the full three-part write-once
-- rule (no UPDATE, no DELETE, and a REPLACE-proof reinsert guard whose
-- `NEW.<rowid alias> > 0` arm keeps a planted non-positive rowid from
-- blocking sanctioned inserts -- migrations 022/028).
CREATE TABLE strategy_library_registration_pending (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    pending_id TEXT NOT NULL UNIQUE CHECK (length(trim(pending_id)) > 0),
    library_strategy_id TEXT NOT NULL CHECK (length(trim(library_strategy_id)) > 0),
    design_id TEXT NOT NULL REFERENCES strategy_designs(design_id),
    campaign_id TEXT NOT NULL CHECK (length(trim(campaign_id)) > 0),
    candidate_id TEXT NOT NULL CHECK (length(trim(candidate_id)) > 0),
    provenance_sha256 TEXT NOT NULL
        CHECK (length(provenance_sha256)=64 AND provenance_sha256 NOT GLOB '*[^0-9a-f]*'),
    authored_source_sha256 TEXT NOT NULL
        CHECK (length(authored_source_sha256)=64
               AND authored_source_sha256 NOT GLOB '*[^0-9a-f]*'),
    missing_metadata_json TEXT NOT NULL CHECK (json_valid(missing_metadata_json)),
    missing_metadata_sha256 TEXT NOT NULL CHECK (
        length(missing_metadata_sha256)=64
        AND missing_metadata_sha256 NOT GLOB '*[^0-9a-f]*'
        AND missing_metadata_sha256=rtb_sha256(missing_metadata_json)),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    created_at_utc TEXT NOT NULL CHECK (created_at_utc GLOB '????-??-??T??:??:??*Z'),
    CHECK (json_type(missing_metadata_json) IS 'array')
) STRICT;
CREATE TRIGGER strategy_library_registration_pending_no_update
BEFORE UPDATE ON strategy_library_registration_pending
BEGIN SELECT RAISE(ABORT,'strategy library registration pending item is write-once'); END;
CREATE TRIGGER strategy_library_registration_pending_no_delete
BEFORE DELETE ON strategy_library_registration_pending
BEGIN SELECT RAISE(ABORT,'strategy library registration pending item is write-once'); END;
CREATE TRIGGER strategy_library_registration_pending_no_reinsert
BEFORE INSERT ON strategy_library_registration_pending
WHEN EXISTS(SELECT 1 FROM strategy_library_registration_pending
    WHERE pending_id=NEW.pending_id OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library registration pending identity is write-once'); END;
CREATE TABLE strategy_library_technical_evidence (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    evidence_id TEXT NOT NULL UNIQUE CHECK (length(trim(evidence_id)) > 0),
    version_id TEXT NOT NULL REFERENCES strategy_library_versions(version_id),
    provenance_sha256 TEXT NOT NULL
        CHECK (length(provenance_sha256)=64 AND provenance_sha256 NOT GLOB '*[^0-9a-f]*'),
    check_kind TEXT NOT NULL CHECK (check_kind IN ('compile','static','smoke','semantic')),
    state TEXT NOT NULL
        CHECK (state IN ('passed','failed','stale','missing','unavailable')),
    subject_source_sha256 TEXT CHECK (
        subject_source_sha256 IS NULL OR (
            length(subject_source_sha256)=64
            AND subject_source_sha256 NOT GLOB '*[^0-9a-f]*')),
    subject_ex5_sha256 TEXT CHECK (
        subject_ex5_sha256 IS NULL OR (
            length(subject_ex5_sha256)=64
            AND subject_ex5_sha256 NOT GLOB '*[^0-9a-f]*')),
    design_id TEXT NOT NULL REFERENCES strategy_designs(design_id),
    campaign_id TEXT NOT NULL CHECK (length(trim(campaign_id)) > 0),
    candidate_id TEXT NOT NULL CHECK (length(trim(candidate_id)) > 0),
    context_json TEXT NOT NULL CHECK (json_valid(context_json)),
    context_sha256 TEXT NOT NULL CHECK (
        length(context_sha256)=64
        AND context_sha256 NOT GLOB '*[^0-9a-f]*'
        AND context_sha256=rtb_sha256(context_json)),
    detail_json TEXT NOT NULL CHECK (json_valid(detail_json)),
    detail_sha256 TEXT NOT NULL CHECK (
        length(detail_sha256)=64
        AND detail_sha256 NOT GLOB '*[^0-9a-f]*'
        AND detail_sha256=rtb_sha256(detail_json)),
    observed_at_utc TEXT NOT NULL CHECK (observed_at_utc GLOB '????-??-??T??:??:??*Z'),
    recorded_at_utc TEXT NOT NULL CHECK (recorded_at_utc GLOB '????-??-??T??:??:??*Z'),
    CHECK (json_type(context_json) IS 'object'),
    CHECK (json_type(detail_json) IS 'object'),
    CHECK (state IN ('missing','unavailable')
        OR (subject_source_sha256 IS NOT NULL AND subject_ex5_sha256 IS NOT NULL))
) STRICT;
CREATE TRIGGER strategy_library_technical_evidence_no_update
BEFORE UPDATE ON strategy_library_technical_evidence
BEGIN SELECT RAISE(ABORT,'strategy library technical evidence is append-only'); END;
CREATE TRIGGER strategy_library_technical_evidence_no_delete
BEFORE DELETE ON strategy_library_technical_evidence
BEGIN SELECT RAISE(ABORT,'strategy library technical evidence is append-only'); END;
CREATE TRIGGER strategy_library_technical_evidence_no_reinsert
BEFORE INSERT ON strategy_library_technical_evidence
WHEN EXISTS(SELECT 1 FROM strategy_library_technical_evidence
    WHERE evidence_id=NEW.evidence_id OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library technical evidence identity is write-once'); END;
CREATE TRIGGER strategy_library_technical_evidence_binds_version
BEFORE INSERT ON strategy_library_technical_evidence
WHEN NOT EXISTS(SELECT 1 FROM strategy_library_versions v
    WHERE v.version_id=NEW.version_id
      AND v.provenance_sha256 IS NEW.provenance_sha256)
BEGIN SELECT RAISE(ABORT,'strategy library technical evidence must bind its version provenance'); END;
"""


_MIGRATION_088_STRATEGY_LIBRARY_NATIVE_SEMANTIC_ATTESTATION = """
-- Feature `reusable-strategy-library`, T2 correction. Additive on top of
-- migrations 001-087: it modifies no prior migration script in any way,
-- and it changes nothing about migration 086's three identity tables or
-- migration 087's two publication records.
--
-- ONE append-only record, and it exists because the fact it carries
-- cannot be re-derived from anything already persisted:
--
--   `strategy_library_native_semantic_attestations` -- the semantic
--   verdict the NATIVE mint observed, keyed by the provenance chain it
--   was observed for. `freeze_and_mint()` runs the semantic evaluation
--   itself and its verdict exists only in memory; `run_semantic` returns
--   its verdict as data and persists nothing. So a later session cannot
--   re-obtain it without spending another diagnostic backtest, and
--   without this row the ordinary post-mint `registration_pending` path
--   would DISCARD it: the operator completes the registration in a later
--   call and the verdict the mint proved is gone.
--
-- WHY A TABLE OF ITS OWN RATHER THAN A COLUMN ON
-- `strategy_library_registration_pending`. Both are append-only and both
-- are keyed by the same chain, so the choice is about WHICH failures the
-- record must survive. The attestation is written by the post-mint
-- projection BEFORE any publication metadata is validated and before any
-- pending item is drafted -- that is the whole point: a projection that
-- fails on malformed metadata must still leave the native verdict
-- durable, because the retry path is "publish/link again", never "mint
-- again". A pending row does not exist at that moment, so a column on it
-- could not be written in the exact case this record exists for.
--
-- WHAT IS DELIBERATELY NOT STORED, AND NOT CHECKED:
--   * no source or binary digest, because the attestation belongs to the
--     CHAIN and the chain document is already pinned by
--     `strategy_library_versions.provenance_sha256`; a second copy could
--     only disagree with it;
--   * no verdict STATE vocabulary, because the document is the exact
--     observation the native mint reported (outcome, records observed,
--     evidence-floor flag, example verdicts, observed-at timestamp) and
--     the service -- not SQL -- maps it to a check state. A CHECK here
--     would be a second, divergent copy of that mapping.
--
-- The digest column is bound to the JSON column it describes
-- (`attestation_sha256 = rtb_sha256(attestation_json)`, the rule
-- migrations 065, 086 and 087 already use), the observed-at COLUMN is
-- bound to the document it must agree with (`json_extract(...) IS
-- observed_at_utc`, the null-safe pattern migration 086 uses), and the
-- table carries the full three-part write-once rule: no UPDATE, no
-- DELETE, and a REPLACE-proof reinsert guard whose `NEW.id > 0` arm keeps
-- a planted non-positive rowid from blocking sanctioned inserts
-- (migrations 022/028).
CREATE TABLE strategy_library_native_semantic_attestations (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    provenance_sha256 TEXT NOT NULL UNIQUE
        CHECK (length(provenance_sha256)=64
               AND provenance_sha256 NOT GLOB '*[^0-9a-f]*'),
    design_id TEXT NOT NULL REFERENCES strategy_designs(design_id),
    campaign_id TEXT NOT NULL CHECK (length(trim(campaign_id)) > 0),
    candidate_id TEXT NOT NULL CHECK (length(trim(candidate_id)) > 0),
    attestation_json TEXT NOT NULL CHECK (json_valid(attestation_json)),
    attestation_sha256 TEXT NOT NULL CHECK (
        length(attestation_sha256)=64
        AND attestation_sha256 NOT GLOB '*[^0-9a-f]*'
        AND attestation_sha256=rtb_sha256(attestation_json)),
    observed_at_utc TEXT NOT NULL CHECK (observed_at_utc GLOB '????-??-??T??:??:??*Z'),
    recorded_at_utc TEXT NOT NULL CHECK (recorded_at_utc GLOB '????-??-??T??:??:??*Z'),
    CHECK (json_type(attestation_json) IS 'object'),
    CHECK (json_type(attestation_json,'$.observed_at_utc') IS 'text'
        AND json_extract(attestation_json,'$.observed_at_utc') IS observed_at_utc)
) STRICT;
CREATE TRIGGER strategy_library_native_semantic_attestations_no_update
BEFORE UPDATE ON strategy_library_native_semantic_attestations
BEGIN SELECT RAISE(ABORT,'strategy library native semantic attestation is write-once'); END;
CREATE TRIGGER strategy_library_native_semantic_attestations_no_delete
BEFORE DELETE ON strategy_library_native_semantic_attestations
BEGIN SELECT RAISE(ABORT,'strategy library native semantic attestation is write-once'); END;
CREATE TRIGGER strategy_library_native_semantic_attestations_no_reinsert
BEFORE INSERT ON strategy_library_native_semantic_attestations
WHEN EXISTS(SELECT 1 FROM strategy_library_native_semantic_attestations
    WHERE provenance_sha256=NEW.provenance_sha256 OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library native semantic attestation identity is write-once'); END;
"""


_MIGRATION_081_UNATTENDED_MISSION_BINDING_REINSERT_GUARDS = """
/* Migration 076 made mission bindings immutable but did not guard REPLACE's
   implicit delete with SQLite's default recursive_triggers=OFF. */
CREATE TRIGGER unattended_mission_campaign_bindings_no_reinsert BEFORE INSERT ON unattended_mission_campaign_bindings
WHEN EXISTS(SELECT 1 FROM unattended_mission_campaign_bindings
    WHERE mission_id=NEW.mission_id
       OR (campaign_id=NEW.campaign_id AND request_id=NEW.request_id)
       OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission binding is immutable'); END;
CREATE TRIGGER unattended_mission_drive_bindings_no_reinsert BEFORE INSERT ON unattended_mission_drive_bindings
WHEN EXISTS(SELECT 1 FROM unattended_mission_drive_bindings
    WHERE mission_id=NEW.mission_id
       OR candidate_id=NEW.candidate_id
       OR operator_job_id=NEW.operator_job_id
       OR (NEW.final_oos_effect_id IS NOT NULL AND final_oos_effect_id=NEW.final_oos_effect_id)
       OR (NEW.rowid > 0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'unattended mission binding is immutable'); END;
"""


_MIGRATION_078_UNATTENDED_MISSION_FINAL_OOS_EFFECT_SUBJECT = """
CREATE TRIGGER unattended_mission_drive_bindings_final_oos_subject BEFORE INSERT ON unattended_mission_drive_bindings
WHEN NEW.final_oos_effect_id IS NOT NULL AND NOT EXISTS(
    SELECT 1 FROM unattended_mission_effects e WHERE e.effect_id=NEW.final_oos_effect_id
    AND e.mission_id=NEW.mission_id AND e.kind='FINAL_OOS' AND e.state='DISPATCHED'
)
BEGIN SELECT RAISE(ABORT,'unattended mission final OOS effect subject is invalid'); END;
"""


_MIGRATION_077_UNATTENDED_MISSION_BINDING_SUBJECTS = """
CREATE TRIGGER unattended_mission_campaign_bindings_subjects BEFORE INSERT ON unattended_mission_campaign_bindings
WHEN NOT EXISTS(SELECT 1 FROM research_requests r WHERE r.id=NEW.request_id AND r.campaign_id=NEW.campaign_id)
BEGIN SELECT RAISE(ABORT,'unattended mission campaign binding subjects are invalid'); END;
CREATE TRIGGER unattended_mission_drive_bindings_subjects BEFORE INSERT ON unattended_mission_drive_bindings
WHEN NOT EXISTS(SELECT 1 FROM unattended_mission_campaign_bindings b JOIN candidates c ON c.id=NEW.candidate_id
JOIN operator_jobs j ON j.id=NEW.operator_job_id WHERE b.mission_id=NEW.mission_id
AND c.campaign_id=b.campaign_id AND j.kind='drive'
AND j.campaign_public_id=(SELECT campaign_id FROM campaigns WHERE id=b.campaign_id)
AND j.candidate_public_id=c.candidate_id)
BEGIN SELECT RAISE(ABORT,'unattended mission drive binding subjects are invalid'); END;
"""


_MIGRATION_076_UNATTENDED_MISSION_NATIVE_BINDINGS = """
/* A mission first binds exactly the campaign/request committed by authorization.
   A separate append-only row records at most one mission-bound driver and the
   FINAL_OOS intent reserved before that job can launch. */
CREATE TABLE unattended_mission_campaign_bindings(
    mission_id TEXT PRIMARY KEY REFERENCES unattended_missions(mission_id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    request_id INTEGER NOT NULL REFERENCES research_requests(id),
    UNIQUE(campaign_id, request_id)
) STRICT;
CREATE TABLE unattended_mission_drive_bindings(
    mission_id TEXT PRIMARY KEY REFERENCES unattended_missions(mission_id),
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    operator_job_id TEXT NOT NULL REFERENCES operator_jobs(id),
    final_oos_effect_id TEXT UNIQUE REFERENCES unattended_mission_effects(effect_id),
    UNIQUE(candidate_id),
    UNIQUE(operator_job_id)
) STRICT;
CREATE TRIGGER unattended_mission_campaign_bindings_no_update BEFORE UPDATE ON unattended_mission_campaign_bindings
BEGIN SELECT RAISE(ABORT,'unattended mission binding is immutable'); END;
CREATE TRIGGER unattended_mission_campaign_bindings_no_delete BEFORE DELETE ON unattended_mission_campaign_bindings
BEGIN SELECT RAISE(ABORT,'unattended mission binding is immutable'); END;
CREATE TRIGGER unattended_mission_drive_bindings_no_update BEFORE UPDATE ON unattended_mission_drive_bindings
BEGIN SELECT RAISE(ABORT,'unattended mission binding is immutable'); END;
CREATE TRIGGER unattended_mission_drive_bindings_no_delete BEFORE DELETE ON unattended_mission_drive_bindings
BEGIN SELECT RAISE(ABORT,'unattended mission binding is immutable'); END;
CREATE TRIGGER unattended_mission_campaign_bindings_requires_write_authority BEFORE INSERT ON unattended_mission_campaign_bindings
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_drive_bindings_requires_write_authority BEFORE INSERT ON unattended_mission_drive_bindings
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
"""


_MIGRATION_075_UNATTENDED_MISSION_WRITE_AUTHORITY = """
/* Mission receipt writes must originate from MissionRepository on this exact
   connection.  An absent function on an external raw connection fails closed. */
CREATE TRIGGER unattended_missions_insert_requires_write_authority BEFORE INSERT ON unattended_missions
WHEN rtb_mission_write_authorized() != 1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_transitions_insert_requires_write_authority BEFORE INSERT ON unattended_mission_transitions
WHEN rtb_mission_write_authorized() != 1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_effects_insert_requires_write_authority BEFORE INSERT ON unattended_mission_effects
WHEN rtb_mission_write_authorized() != 1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER unattended_mission_effects_update_requires_write_authority BEFORE UPDATE ON unattended_mission_effects
WHEN rtb_mission_write_authorized() != 1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
"""


_MIGRATION_074_UNATTENDED_MISSION_APPEND_ONLY_PROJECTION = """
/* Preserve migrations 070--073 verbatim. Mission state is derived from the
   append-only receipt log; the original row is immutable identity only. */
CREATE TRIGGER unattended_missions_projection_no_update BEFORE UPDATE ON unattended_missions
BEGIN SELECT RAISE(ABORT,'unattended mission is immutable'); END;
CREATE TRIGGER unattended_mission_transitions_insert_guard BEFORE INSERT ON unattended_mission_transitions
WHEN NEW.ordinal != COALESCE((SELECT MAX(ordinal)+1 FROM unattended_mission_transitions
    WHERE mission_id=NEW.mission_id), 1)
 OR NEW.from_state != COALESCE((SELECT to_state FROM unattended_mission_transitions
    WHERE mission_id=NEW.mission_id ORDER BY ordinal DESC LIMIT 1), 'AUTHORIZED')
BEGIN SELECT RAISE(ABORT,'unattended mission transition is invalid'); END;
CREATE TRIGGER unattended_mission_effects_acknowledged_result_guard BEFORE UPDATE ON unattended_mission_effects
WHEN NEW.state='ACKNOWLEDGED' AND (
    length(NEW.result_sha256) != 64 OR NEW.result_sha256 GLOB '*[^0-9a-f]*'
    OR NEW.result_kind NOT IN ('accepted','retryable_infrastructure_failure','needs_decision','uncertain')
)
BEGIN SELECT RAISE(ABORT,'unattended mission effect transition is invalid'); END;
"""


_MIGRATION_067_CANONICALIZE_FUNNEL_CALIBRATION_TRIGGER = """
DROP TRIGGER funnel_calibration_requires_complete_attempts;
CREATE TRIGGER funnel_calibration_requires_complete_attempts BEFORE INSERT
ON funnel_calibration_results
WHEN NOT EXISTS(
    SELECT 1 FROM staged_promotions p
    JOIN candidates c ON c.id=p.candidate_id
    JOIN campaign_execution_fidelity_policies f ON f.campaign_id=c.campaign_id
    WHERE NEW.candidate_id>0 AND p.candidate_id=NEW.candidate_id
      AND c.campaign_id=NEW.campaign_id
      AND f.policy_sha256=NEW.policy_sha256
      AND json_type(p.shortlist_json,'$.shortlist')='array'
      AND json_type(p.policy_json,'$.minimum_k')='integer'
      AND json_extract(p.policy_json,'$.minimum_k')>=1
      AND json_extract(p.policy_json,'$.shortlist_k')=
          json_extract(f.policy_json,'$.decisive.shortlist_size')
      AND json_array_length(p.shortlist_json,'$.shortlist') BETWEEN
          json_extract(p.policy_json,'$.minimum_k') AND
          json_extract(f.policy_json,'$.decisive.shortlist_size')
      AND json_array_length(p.shortlist_json,'$.shortlist')>=
          CASE NEW.outcome WHEN 'FIRST_PASS' THEN 1 WHEN 'SECOND_PASS' THEN 2
          ELSE json_array_length(p.shortlist_json,'$.shortlist') END
      AND (SELECT count(*) FROM decisive_revalidation_attempts a
           WHERE a.candidate_id=NEW.candidate_id)=
          CASE NEW.outcome WHEN 'FIRST_PASS' THEN 1 WHEN 'SECOND_PASS' THEN 2
          ELSE json_array_length(p.shortlist_json,'$.shortlist') END
      AND NOT EXISTS(
          SELECT 1 FROM json_each(p.shortlist_json,'$.shortlist') member
          WHERE member.key < CASE NEW.outcome WHEN 'FIRST_PASS' THEN 1
                WHEN 'SECOND_PASS' THEN 2
                ELSE json_array_length(p.shortlist_json,'$.shortlist') END
            AND NOT EXISTS(
                SELECT 1 FROM decisive_revalidation_attempts a
                WHERE a.candidate_id=NEW.candidate_id
                  AND a.shortlist_position=member.key+1
                  AND a.verdict=CASE
                      WHEN NEW.outcome='FIRST_PASS' THEN 'PASS'
                      WHEN NEW.outcome='SECOND_PASS' AND member.key=1 THEN 'PASS'
                      ELSE 'FAIL' END
            )
      )
)
BEGIN SELECT RAISE(ABORT,'calibration result lacks required revalidation attempts'); END;
"""


_MIGRATION_065_PROFESSIONAL_ATTEMPT_CAUSAL_EVIDENCE = """
CREATE TABLE professional_attempt_causal_evidence (
    id INTEGER PRIMARY KEY CHECK(id > 0),
    attempt_id TEXT NOT NULL UNIQUE REFERENCES professional_stage_attempts(attempt_id),
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    verdict TEXT NOT NULL CHECK(verdict IN ('PASS','REJECT','INCONCLUSIVE')),
    evidence_json TEXT NOT NULL CHECK(json_valid(evidence_json)),
    receipt_json TEXT NOT NULL CHECK(json_valid(receipt_json)),
    outcome_json TEXT NOT NULL CHECK(json_valid(outcome_json)),
    evidence_sha256 TEXT NOT NULL UNIQUE CHECK(
        length(evidence_sha256)=64
        AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'
        AND evidence_sha256=rtb_sha256(evidence_json)
    ),
    recorded_at_utc TEXT NOT NULL CHECK(recorded_at_utc GLOB '*Z')
) STRICT;
CREATE TRIGGER professional_attempt_causal_evidence_no_update BEFORE UPDATE
ON professional_attempt_causal_evidence
BEGIN SELECT RAISE(ABORT,'professional attempt causal evidence is write-once'); END;
CREATE TRIGGER professional_attempt_causal_evidence_no_delete BEFORE DELETE
ON professional_attempt_causal_evidence
BEGIN SELECT RAISE(ABORT,'professional attempt causal evidence is write-once'); END;
CREATE TRIGGER professional_attempt_causal_evidence_no_reinsert BEFORE INSERT
ON professional_attempt_causal_evidence
WHEN EXISTS(SELECT 1 FROM professional_attempt_causal_evidence
    WHERE attempt_id=NEW.attempt_id
       OR evidence_sha256=NEW.evidence_sha256
       OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'professional attempt causal evidence identity is write-once'); END;
CREATE TRIGGER professional_attempt_causal_evidence_authenticates_attempt BEFORE INSERT
ON professional_attempt_causal_evidence
WHEN NOT EXISTS(
    SELECT 1 FROM professional_stage_attempts a
    WHERE a.attempt_id=NEW.attempt_id
      AND a.candidate_id=NEW.candidate_id
      AND a.state='COMMITTED'
      AND a.receipt_json=NEW.receipt_json
      AND a.outcome_json=NEW.outcome_json
      AND json_extract(NEW.evidence_json,'$.payload.identity.attempt_id')=a.attempt_id
      AND json_extract(NEW.evidence_json,'$.payload.identity.candidate_id')=(
          SELECT candidate_id FROM candidates WHERE id=a.candidate_id
      )
      AND json_extract(NEW.evidence_json,'$.payload.identity.receipt_sha256')=a.receipt_sha256
      AND json_extract(NEW.evidence_json,'$.payload.identity.attempt_outcome_sha256')=rtb_sha256(
          json_remove(a.outcome_json,'$.causal_envelope','$._pass_authority')
      )
      AND json_extract(NEW.evidence_json,'$.payload.result.verdict')=NEW.verdict
      AND json_extract(a.outcome_json,'$.causal_verdict')=NEW.verdict
)
BEGIN SELECT RAISE(ABORT,'professional attempt causal evidence must match committed authenticated attempt'); END;
"""

_MIGRATION_089_STRATEGY_LIBRARY_NATIVE_SMOKE_RECEIPT = """
-- Feature `reusable-strategy-library`, work unit T3.1 (corrected). Additive
-- on top of migrations 001-088: it modifies no prior migration script in any
-- way, and it changes nothing about migration 086's identity tables,
-- migration 087's publication records or migration 088's semantic
-- attestation.
--
-- ONE append-only record, in TWO PHASES OF THE SAME NATIVE RUN, and it exists
-- because neither fact can be re-derived from anything already persisted:
--
--   `strategy_library_native_smoke_receipts` -- the CLAIMED start and the
--   ACTUAL result of one native smoke run, bound to the exact source and
--   binary the run was about, to the fresh compile receipt that described
--   them, and to the native identity (design/campaign/strategy) that owns
--   them. The decision that produced this table: the candidate's own
--   `transition_log` row is NOT smoke evidence. It carries no source digest,
--   no binary digest and no receipt, and `SMOKE_TEST_PASSED` is reachable
--   through the public state machine without any smoke run behind it, so a
--   lifecycle state can never be bound to a version's artifacts. Only the run
--   itself can say what it observed, and nothing persisted it.
--
-- WHY THE CLAIMED PHASE EXISTS, AND IT IS A CAUSALITY FIX RATHER THAN
-- BOOKKEEPING. A run whose result never reaches this table used to leave NO
-- durable trace at all, so a later reader would find the PREVIOUS reading
-- still sitting at the head of the history and present it as the current one:
-- a smoke FAIL whose persistence failed would be read as the older PASS,
-- silently qualifying a version on a superseded measurement. Recording the
-- run's claim BEFORE it executes is what makes that state visible: the newest
-- row for an artifact pair is then a claim with no observation, and the
-- reader reports the check as unqualified instead of falling back to an
-- earlier verdict. The claim states NO verdict -- `passed` and `trades` are
-- NULL for exactly that reason, and the CHECKs below forbid a claim carrying
-- either -- because an unpersisted result is not a failed run.
--
-- WHY `phase` AND `run_identity` ARE COLUMNS. `run_identity` is the identity
-- of the ACTUAL EXECUTION, minted by the run itself (never chosen by a caller
-- and never accepted from a tool argument), so two runs that happen to share
-- a timestamp AND a result are still two measurements that take two rows --
-- conflating them would make repeated measurement unrecoverable. `phase` says
-- which of the run's two durable facts a row is. `(run_identity, phase)` is
-- UNIQUE, so one run contributes at most one claim and at most one
-- observation, and the append-only history orders them by rowid: for a given
-- artifact pair the NEWEST row is the run's claim while its result is still
-- outstanding and its observation once that result is persisted.
--
-- AN OBSERVATION IS ONLY AN OBSERVATION OF A CLAIMED RUN, AND THE CLAIM MUST
-- BE ABOUT THE SAME SUBJECT. This is the T3.1 correction and it is a FOREIGN
-- KEY the table cannot express as one: the referenced row is in the SAME
-- table, keyed by `(run_identity, phase)`, and the binding is not just the run
-- but the nine subject columns. Without the trigger, a writer holding SQL
-- access could file an `observed` row for a run that never declared a claim,
-- or could pair a claim taken against ONE pair of artifacts with an
-- observation of ANOTHER -- and the second row would then look, to every
-- reader, like the result of the run the claim described. The comparison is
-- NULL-safe (`IS`) on all nine columns, so a NULL `generation_attempt_id`
-- matches a NULL and never matches a value. The sanctioned writer checks the
-- same rule first, inside its own transaction, so the failure a caller sees is
-- a typed conflict naming the mismatch rather than a raw SQLite abort; this
-- trigger is what makes the rule structural for any other writer.
--
-- WHY IT IS NOT KEYED BY A CANDIDATE, AND WHY THAT IS THE DESIGN. The
-- qualifying smoke run happens BEFORE the mint, because `run_smoke` is an
-- authoring tool and a minted candidate does not exist yet. So this row
-- deliberately records `design_id`/`campaign_row_id`/`campaign_id`/
-- `strategy_id` and NO candidate: writing one would require inventing the
-- candidate the run predates. The link to a library version is made LATER,
-- on the publication path, when the post-mint provenance chain exists -- and
-- it is made by matching the subject digests, never by trusting this row's
-- mere presence.
--
-- WHY `passed` IS STORED EVEN WHEN IT IS FALSE. A failed smoke run is a real
-- observation about real artifacts, and discarding it would leave the next
-- reader unable to tell "smoke was never run" from "smoke ran and failed".
-- The state vocabulary the service maps (migration 087's `state` column) is
-- defined in Python, not here: this table stores the OBSERVED fact (passed /
-- trades) and the service -- not SQL -- decides that a failed observation is
-- never a qualification.
--
-- WHAT IS DELIBERATELY NOT STORED: no message text from the smoke seam. The
-- advisory message is produced by an injected callable, so it is not this
-- codebase's text, and an immutable row is the worst place to discover that
-- a third-party string contains a path. The verdict and the trade count are
-- the observed RESULT; the prose stays in the process that produced it.
--
-- Every digest column is bound to the JSON column it describes
-- (`receipt_sha256 = rtb_sha256(receipt_json)`, the rule migrations 065, 086,
-- 087 and 088 already use), the observed-at, run-identity and identity
-- COLUMNS are bound to the document they must agree with
-- (`json_extract(...) IS <column>`, the null-safe pattern migration 086
-- uses), and the table carries the full three-part write-once rule: no
-- UPDATE, no DELETE, and a REPLACE-proof reinsert guard whose `NEW.id > 0`
-- arm keeps a planted non-positive rowid from blocking sanctioned inserts
-- (migrations 022/028). That guard covers BOTH uniqueness axes -- the
-- `smoke_receipt_id` primary identity and the `(run_identity, phase)` run
-- identity -- because `REPLACE` resolves a conflict on EITHER one.
--
-- The ROW IDENTITY is `smoke_receipt_id`, and it is UNIQUE. Nothing in SQL
-- derives it; the sanctioned writer derives it from the run's whole stored
-- document, so re-submitting the same observation of the same run converges
-- on ONE row (idempotent retry) while a genuinely different run, result,
-- binary or source is a different identity and takes its own row rather than
-- overwriting the first (append-only history).
CREATE TABLE strategy_library_native_smoke_receipts (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    smoke_receipt_id TEXT NOT NULL UNIQUE CHECK (length(trim(smoke_receipt_id)) > 0),
    run_identity TEXT NOT NULL CHECK (length(trim(run_identity)) > 0),
    phase TEXT NOT NULL CHECK (phase IN ('claimed','observed')),
    design_id TEXT NOT NULL REFERENCES strategy_designs(design_id),
    campaign_row_id INTEGER NOT NULL REFERENCES campaigns(id),
    campaign_id TEXT NOT NULL CHECK (length(trim(campaign_id)) > 0),
    strategy_id TEXT NOT NULL CHECK (length(trim(strategy_id)) > 0),
    generation_attempt_id TEXT CHECK (
        generation_attempt_id IS NULL OR length(trim(generation_attempt_id)) > 0),
    subject_source_sha256 TEXT NOT NULL CHECK (
        length(subject_source_sha256)=64
        AND subject_source_sha256 NOT GLOB '*[^0-9a-f]*'),
    subject_ex5_sha256 TEXT NOT NULL CHECK (
        length(subject_ex5_sha256)=64
        AND subject_ex5_sha256 NOT GLOB '*[^0-9a-f]*'),
    receipt_source_sha256 TEXT NOT NULL CHECK (
        length(receipt_source_sha256)=64
        AND receipt_source_sha256 NOT GLOB '*[^0-9a-f]*'),
    receipt_ex5_sha256 TEXT NOT NULL CHECK (
        length(receipt_ex5_sha256)=64
        AND receipt_ex5_sha256 NOT GLOB '*[^0-9a-f]*'),
    passed INTEGER CHECK (passed IS NULL OR passed IN (0, 1)),
    trades INTEGER CHECK (trades IS NULL OR trades >= 0),
    receipt_json TEXT NOT NULL CHECK (json_valid(receipt_json)),
    receipt_sha256 TEXT NOT NULL CHECK (
        length(receipt_sha256)=64
        AND receipt_sha256 NOT GLOB '*[^0-9a-f]*'
        AND receipt_sha256=rtb_sha256(receipt_json)),
    observed_at_utc TEXT NOT NULL CHECK (observed_at_utc GLOB '????-??-??T??:??:??*Z'),
    recorded_at_utc TEXT NOT NULL CHECK (recorded_at_utc GLOB '????-??-??T??:??:??*Z'),
    UNIQUE (run_identity, phase),
    CHECK (json_type(receipt_json) IS 'object'),
    -- An OBSERVATION carries a verdict and a trade count; a CLAIM carries
    -- neither. The two arms are stated separately so neither phase can be
    -- stored half-formed.
    CHECK ((phase='observed') = (passed IS NOT NULL)),
    CHECK ((phase='observed') = (trades IS NOT NULL)),
    CHECK (json_type(receipt_json,'$.run_identity') IS 'text'
        AND json_extract(receipt_json,'$.run_identity') IS run_identity),
    CHECK (json_type(receipt_json,'$.design_id') IS 'text'
        AND json_extract(receipt_json,'$.design_id') IS design_id),
    CHECK (json_type(receipt_json,'$.campaign_id') IS 'text'
        AND json_extract(receipt_json,'$.campaign_id') IS campaign_id),
    CHECK (json_type(receipt_json,'$.strategy_id') IS 'text'
        AND json_extract(receipt_json,'$.strategy_id') IS strategy_id),
    CHECK (json_type(receipt_json,'$.subject_source_sha256') IS 'text'
        AND json_extract(receipt_json,'$.subject_source_sha256') IS subject_source_sha256),
    CHECK (json_type(receipt_json,'$.subject_ex5_sha256') IS 'text'
        AND json_extract(receipt_json,'$.subject_ex5_sha256') IS subject_ex5_sha256),
    CHECK (phase='claimed' OR (json_type(receipt_json,'$.passed') IN ('true','false')
        AND json_extract(receipt_json,'$.passed') IS passed)),
    CHECK (phase='claimed' OR (json_type(receipt_json,'$.trades') IS 'integer'
        AND json_extract(receipt_json,'$.trades') IS trades)),
    CHECK (phase='observed' OR (json_type(receipt_json,'$.passed') IS NULL
        AND json_type(receipt_json,'$.trades') IS NULL)),
    CHECK (json_type(receipt_json,'$.observed_at_utc') IS 'text'
        AND json_extract(receipt_json,'$.observed_at_utc') IS observed_at_utc)
) STRICT;
CREATE TRIGGER strategy_library_native_smoke_receipts_no_update
BEFORE UPDATE ON strategy_library_native_smoke_receipts
BEGIN SELECT RAISE(ABORT,'strategy library native smoke receipt is write-once'); END;
CREATE TRIGGER strategy_library_native_smoke_receipts_no_delete
BEFORE DELETE ON strategy_library_native_smoke_receipts
BEGIN SELECT RAISE(ABORT,'strategy library native smoke receipt is append-only'); END;
CREATE TRIGGER strategy_library_native_smoke_receipts_no_reinsert
BEFORE INSERT ON strategy_library_native_smoke_receipts
WHEN EXISTS(SELECT 1 FROM strategy_library_native_smoke_receipts
    WHERE smoke_receipt_id=NEW.smoke_receipt_id
       OR (run_identity=NEW.run_identity AND phase=NEW.phase)
       OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library native smoke receipt identity is write-once'); END;
CREATE TRIGGER strategy_library_native_smoke_receipts_subject
BEFORE INSERT ON strategy_library_native_smoke_receipts
WHEN (SELECT campaign_id FROM strategy_designs WHERE design_id=NEW.design_id)
        IS NOT NEW.campaign_row_id
 OR (SELECT campaign_id FROM campaigns WHERE id=NEW.campaign_row_id)
        IS NOT NEW.campaign_id
 OR (SELECT json_extract(design_json,'$.strategy_id') FROM strategy_designs
        WHERE design_id=NEW.design_id) IS NOT NEW.strategy_id
BEGIN SELECT RAISE(ABORT,'strategy library native smoke receipt subjects are invalid'); END;
-- An `observed` row must be the result of a run that DID claim FIRST, and of a
-- claim about the SAME subject. Both halves are one condition because a reader
-- cannot tell them apart afterwards: an observation whose claim is missing and
-- one whose claim describes other artifacts both present a verdict with no
-- verified predecessor, which is exactly the state the claim exists to rule
-- out. The comparison is NULL-safe on every column, so a NULL generation
-- attempt matches a NULL and never a value.
CREATE TRIGGER strategy_library_native_smoke_receipts_observation_requires_claim
BEFORE INSERT ON strategy_library_native_smoke_receipts
WHEN NEW.phase='observed'
 AND NOT EXISTS(SELECT 1 FROM strategy_library_native_smoke_receipts AS claimed
    WHERE claimed.run_identity IS NEW.run_identity
      AND claimed.phase='claimed'
      AND claimed.design_id IS NEW.design_id
      AND claimed.campaign_row_id IS NEW.campaign_row_id
      AND claimed.campaign_id IS NEW.campaign_id
      AND claimed.strategy_id IS NEW.strategy_id
      AND claimed.generation_attempt_id IS NEW.generation_attempt_id
      AND claimed.subject_source_sha256 IS NEW.subject_source_sha256
      AND claimed.subject_ex5_sha256 IS NEW.subject_ex5_sha256
      AND claimed.receipt_source_sha256 IS NEW.receipt_source_sha256
      AND claimed.receipt_ex5_sha256 IS NEW.receipt_ex5_sha256)
BEGIN SELECT RAISE(ABORT,'strategy library native smoke observation requires a matching claim'); END;
"""

_MIGRATION_090_STRATEGY_LIBRARY_PENDING_REUSE = """
-- A durable, append-only write-ahead marker closes the gap between a reuse
-- source entering a DRAFTED workspace and its preliminary evaluation link.
-- The exact link is the only completion evidence; the marker is never updated.
CREATE TABLE strategy_library_pending_reuses (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    marker_id TEXT NOT NULL UNIQUE CHECK (length(trim(marker_id)) > 0),
    design_id TEXT NOT NULL UNIQUE REFERENCES strategy_designs(design_id),
    version_id TEXT NOT NULL REFERENCES strategy_library_versions(version_id),
    manifest_sha256 TEXT NOT NULL CHECK (
        length(manifest_sha256)=64 AND manifest_sha256 NOT GLOB '*[^0-9a-f]*'),
    source_sha256 TEXT NOT NULL CHECK (
        length(source_sha256)=64 AND source_sha256 NOT GLOB '*[^0-9a-f]*'),
    created_at_utc TEXT NOT NULL CHECK (created_at_utc GLOB '????-??-??T??:??:??*Z')
) STRICT;
CREATE TRIGGER strategy_library_pending_reuses_no_update BEFORE UPDATE
ON strategy_library_pending_reuses
BEGIN SELECT RAISE(ABORT,'strategy library pending reuse is write-once'); END;
CREATE TRIGGER strategy_library_pending_reuses_no_delete BEFORE DELETE
ON strategy_library_pending_reuses
BEGIN SELECT RAISE(ABORT,'strategy library pending reuse is append-only'); END;
CREATE TRIGGER strategy_library_pending_reuses_no_reinsert BEFORE INSERT
ON strategy_library_pending_reuses
WHEN EXISTS(SELECT 1 FROM strategy_library_pending_reuses
    WHERE marker_id=NEW.marker_id OR design_id=NEW.design_id
       OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT,'strategy library pending reuse identity is write-once'); END;
CREATE TRIGGER strategy_library_pending_reuses_subject BEFORE INSERT
ON strategy_library_pending_reuses
WHEN NOT EXISTS(
    SELECT 1 FROM strategy_designs d
    JOIN strategy_library_versions v ON v.version_id=NEW.version_id
    WHERE d.design_id=NEW.design_id AND d.status='DRAFTED'
      AND v.manifest_sha256=NEW.manifest_sha256
      AND v.source_sha256=NEW.source_sha256)
BEGIN SELECT RAISE(ABORT,'strategy library pending reuse subject is invalid'); END;
"""


_MIGRATION_091_BACKTEST_SNAPSHOTS = """
-- Additive durable extension for retained backtest evidence. One row per
-- (original run, stage, attempt, role, schema/calculation version), carrying
-- the retained raw native report AND both typed payloads, so the evidence and
-- its derivations commit together with the run they describe or not at all.
--
-- Nothing historical changes: this is CREATE-only on names no earlier migration
-- uses, and no existing row is migrated, repinned or backfilled. A run persisted
-- before this migration simply has no extension row, which the read path reports
-- as an explicit absence rather than inventing one.
CREATE TABLE backtest_snapshots (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    backtest_id INTEGER NOT NULL REFERENCES backtests (id),
    candidate_id TEXT NOT NULL CHECK (length(trim(candidate_id)) > 0),
    run_identity TEXT NOT NULL CHECK (length(trim(run_identity)) > 0),
    stage TEXT NOT NULL CHECK (length(trim(stage)) > 0),
    -- '' means "no attempt": the identity column is NOT NULL so SQLite's own
    -- UNIQUE can treat an absent attempt as ONE identity. A NULL column would be
    -- distinct from itself in a UNIQUE index, letting the initial role -- whose
    -- attempt is genuinely absent -- be inserted twice; an expression index over
    -- COALESCE would fix that and is refused by the rowid/identity audit, which
    -- cannot recreate an expression identity from column metadata.
    attempt_identity TEXT NOT NULL CHECK (
        attempt_identity = '' OR length(trim(attempt_identity)) > 0),
    role TEXT NOT NULL CHECK (role IN ('initial_is','selected_is','final_oos')),
    schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
    calculation_version TEXT NOT NULL CHECK (length(trim(calculation_version)) > 0),
    rich_calculation_version TEXT NOT NULL CHECK (length(trim(rich_calculation_version)) > 0),
    report_sha256 TEXT NOT NULL CHECK (
        length(report_sha256) = 64 AND report_sha256 NOT GLOB '*[^0-9a-f]*'),
    snapshot_content_sha256 TEXT NOT NULL CHECK (
        length(snapshot_content_sha256) = 64
        AND snapshot_content_sha256 NOT GLOB '*[^0-9a-f]*'),
    rich_content_sha256 TEXT NOT NULL CHECK (
        length(rich_content_sha256) = 64 AND rich_content_sha256 NOT GLOB '*[^0-9a-f]*'),
    raw_report BLOB NOT NULL CHECK (length(raw_report) > 0),
    evidence_locator TEXT NOT NULL CHECK (length(trim(evidence_locator)) > 0),
    snapshot_json TEXT NOT NULL CHECK (length(snapshot_json) > 0),
    rich_json TEXT NOT NULL CHECK (length(rich_json) > 0),
    snapshot_created_at_utc TEXT NOT NULL CHECK (
        snapshot_created_at_utc GLOB '????-??-??T??:??:??*Z'),
    recorded_at_utc TEXT NOT NULL CHECK (recorded_at_utc GLOB '????-??-??T??:??:??*Z'),
    -- The identity scope is the ORIGINAL RUN plus stage/attempt/role/version, never
    -- the candidate alone: the same candidate legitimately carries an initial-IS, a
    -- selected-IS and a final-OOS extension at once.
    UNIQUE (backtest_id, stage, attempt_identity, role, schema_version,
            calculation_version, rich_calculation_version)
) STRICT;

CREATE TRIGGER backtest_snapshots_no_update BEFORE UPDATE ON backtest_snapshots
BEGIN SELECT RAISE(ABORT,'backtest snapshots are write-once'); END;
CREATE TRIGGER backtest_snapshots_no_delete BEFORE DELETE ON backtest_snapshots
BEGIN SELECT RAISE(ABORT,'backtest snapshots are append-only'); END;
-- The rowid arm carries NEW.id > 0 for the reason migration 028 repaired five
-- tables over: an INSERT that omits the rowid gives a BEFORE INSERT trigger the
-- placeholder -1, so an unqualified `id = NEW.id` arm would match a planted
-- non-positive rowid and refuse every later legitimate insert. Every column of
-- the UNIQUE identity gets its own equality arm, because the explicit identity
-- audit derives the guarded set from the live schema and refuses a guard that
-- does not cover it.
CREATE TRIGGER backtest_snapshots_no_reinsert BEFORE INSERT ON backtest_snapshots
WHEN EXISTS (
    SELECT 1 FROM backtest_snapshots
    WHERE (NEW.id > 0 AND id = NEW.id)
       OR (backtest_id = NEW.backtest_id AND stage = NEW.stage
           AND attempt_identity = NEW.attempt_identity AND role = NEW.role
           AND schema_version = NEW.schema_version
           AND calculation_version = NEW.calculation_version
           AND rich_calculation_version = NEW.rich_calculation_version))
BEGIN SELECT RAISE(ABORT,'backtest snapshot identity is write-once'); END;
"""


_MIGRATION_092_SNAPSHOT_CANDIDATE_IDENTITY = """
-- Change `model1-is-results`: the retained-extension identity is CANDIDATE-scoped.
--
-- Why this is required, in the codebase's own terms: `rtb.storage.ingest.run_hash()`
-- covers the strategy binding, the metrics and the full ordered deal list -- and NOT
-- the candidate -- so two candidates can legitimately be bound to ONE canonical
-- `backtests` row (`ingest_report()` is idempotent per run identity and adds the
-- second candidate's stage association to the existing run). Migration 091's
-- identity omitted the candidate, so that shared run could carry at most ONE
-- extension: the second candidate's own, legitimately evidenced initial extension
-- collided with the first one's identity, the writer refused it as a conflicting
-- payload, and the refusal propagated out of the deduped ingest transaction and
-- blocked the driver. The identity gains the candidate; nothing else about the
-- table changes.
--
-- A table-level UNIQUE lives in SQLite's implicit autoindex, which cannot be
-- dropped, so the table is REBUILT: the new shape is created beside it, every row
-- is copied VERBATIM (id, every payload byte, all three digests and both
-- timestamps unchanged), the old table is dropped, the new one takes its name, and
-- the write-once guards are recreated around the candidate-scoped identity. The
-- canonical retained evidence is therefore untouched by this migration; only the
-- identity scope it is unique under changes.
CREATE TABLE backtest_snapshots_v92 (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    backtest_id INTEGER NOT NULL REFERENCES backtests (id),
    candidate_id TEXT NOT NULL CHECK (length(trim(candidate_id)) > 0),
    run_identity TEXT NOT NULL CHECK (length(trim(run_identity)) > 0),
    stage TEXT NOT NULL CHECK (length(trim(stage)) > 0),
    -- '' means "no attempt": the identity column is NOT NULL so SQLite's own
    -- UNIQUE can treat an absent attempt as ONE identity. A NULL column would be
    -- distinct from itself in a UNIQUE index, letting the initial role -- whose
    -- attempt is genuinely absent -- be inserted twice; an expression index over
    -- COALESCE would fix that and is refused by the rowid/identity audit, which
    -- cannot recreate an expression identity from column metadata.
    attempt_identity TEXT NOT NULL CHECK (
        attempt_identity = '' OR length(trim(attempt_identity)) > 0),
    role TEXT NOT NULL CHECK (role IN ('initial_is','selected_is','final_oos')),
    schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
    calculation_version TEXT NOT NULL CHECK (length(trim(calculation_version)) > 0),
    rich_calculation_version TEXT NOT NULL CHECK (length(trim(rich_calculation_version)) > 0),
    report_sha256 TEXT NOT NULL CHECK (
        length(report_sha256) = 64 AND report_sha256 NOT GLOB '*[^0-9a-f]*'),
    snapshot_content_sha256 TEXT NOT NULL CHECK (
        length(snapshot_content_sha256) = 64
        AND snapshot_content_sha256 NOT GLOB '*[^0-9a-f]*'),
    rich_content_sha256 TEXT NOT NULL CHECK (
        length(rich_content_sha256) = 64 AND rich_content_sha256 NOT GLOB '*[^0-9a-f]*'),
    raw_report BLOB NOT NULL CHECK (length(raw_report) > 0),
    evidence_locator TEXT NOT NULL CHECK (length(trim(evidence_locator)) > 0),
    snapshot_json TEXT NOT NULL CHECK (length(snapshot_json) > 0),
    rich_json TEXT NOT NULL CHECK (length(rich_json) > 0),
    snapshot_created_at_utc TEXT NOT NULL CHECK (
        snapshot_created_at_utc GLOB '????-??-??T??:??:??*Z'),
    recorded_at_utc TEXT NOT NULL CHECK (recorded_at_utc GLOB '????-??-??T??:??:??*Z'),
    -- The identity scope is the CANDIDATE that retained the extension plus the
    -- original run, stage, attempt, role and versions. The candidate is part of it
    -- because the run identity deliberately is not candidate-specific: one run may
    -- be shared by two candidates, and each may retain its own extension. The same
    -- candidate still legitimately carries an initial-IS, a selected-IS and a
    -- final-OOS extension at once, because those differ by stage/role.
    UNIQUE (candidate_id, backtest_id, stage, attempt_identity, role, schema_version,
            calculation_version, rich_calculation_version)
) STRICT;

INSERT INTO backtest_snapshots_v92 (
    id, backtest_id, candidate_id, run_identity, stage, attempt_identity, role,
    schema_version, calculation_version, rich_calculation_version, report_sha256,
    snapshot_content_sha256, rich_content_sha256, raw_report, evidence_locator,
    snapshot_json, rich_json, snapshot_created_at_utc, recorded_at_utc)
SELECT
    id, backtest_id, candidate_id, run_identity, stage, attempt_identity, role,
    schema_version, calculation_version, rich_calculation_version, report_sha256,
    snapshot_content_sha256, rich_content_sha256, raw_report, evidence_locator,
    snapshot_json, rich_json, snapshot_created_at_utc, recorded_at_utc
FROM backtest_snapshots;

DROP TABLE backtest_snapshots;
ALTER TABLE backtest_snapshots_v92 RENAME TO backtest_snapshots;

CREATE TRIGGER backtest_snapshots_no_update BEFORE UPDATE ON backtest_snapshots
BEGIN SELECT RAISE(ABORT,'backtest snapshots are write-once'); END;
CREATE TRIGGER backtest_snapshots_no_delete BEFORE DELETE ON backtest_snapshots
BEGIN SELECT RAISE(ABORT,'backtest snapshots are append-only'); END;
-- The rowid arm carries NEW.id > 0 for the reason migration 028 repaired five
-- tables over: an INSERT that omits the rowid gives a BEFORE INSERT trigger the
-- placeholder -1, so an unqualified `id = NEW.id` arm would match a planted
-- non-positive rowid and refuse every later legitimate insert. Every column of the
-- UNIQUE identity -- now including the candidate -- gets its own equality arm,
-- because the explicit identity audit derives the guarded set from the live schema
-- and refuses a guard that does not cover it.
CREATE TRIGGER backtest_snapshots_no_reinsert BEFORE INSERT ON backtest_snapshots
WHEN EXISTS (
    SELECT 1 FROM backtest_snapshots
    WHERE (NEW.id > 0 AND id = NEW.id)
       OR (candidate_id = NEW.candidate_id
           AND backtest_id = NEW.backtest_id AND stage = NEW.stage
           AND attempt_identity = NEW.attempt_identity AND role = NEW.role
           AND schema_version = NEW.schema_version
           AND calculation_version = NEW.calculation_version
           AND rich_calculation_version = NEW.rich_calculation_version))
BEGIN SELECT RAISE(ABORT,'backtest snapshot identity is write-once'); END;
"""


_MIGRATION_093_MISSION_OAT_SUBJECT_STORAGE = """
-- Explicit layout preserves all historical opaque subjects, including marker text.
ALTER TABLE unattended_mission_budget_reservations ADD COLUMN
    subject_layout_version INTEGER NOT NULL DEFAULT 0 CHECK(subject_layout_version IN (0,1));
CREATE TRIGGER unattended_mission_budget_reservations_layout_domain
BEFORE INSERT ON unattended_mission_budget_reservations
WHEN NEW.subject_layout_version=1 AND (
    NEW.kind!='MODEL1' OR length(NEW.logical_subject)!=75
    OR substr(NEW.logical_subject,1,11)!='oat-ref-v1:'
    OR substr(NEW.logical_subject,12) GLOB '*[^0-9a-f]*')
BEGIN SELECT RAISE(ABORT,'mission OAT reservation layout is invalid'); END;

CREATE TABLE mission_oat_subject_envelopes (
    envelope_sha256 TEXT NOT NULL PRIMARY KEY CHECK(
        length(envelope_sha256)=64 AND envelope_sha256 NOT GLOB '*[^0-9a-f]*'
        AND envelope_sha256=rtb_sha256(envelope_json)),
    envelope_json TEXT NOT NULL CHECK(json_valid(envelope_json)
        AND json_type(envelope_json)='object')
) STRICT;
CREATE TRIGGER mission_oat_subject_envelopes_requires_write_authority
BEFORE INSERT ON mission_oat_subject_envelopes
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER mission_oat_subject_envelopes_no_update
BEFORE UPDATE ON mission_oat_subject_envelopes
BEGIN SELECT RAISE(ABORT,'mission OAT envelope is immutable'); END;
CREATE TRIGGER mission_oat_subject_envelopes_no_delete
BEFORE DELETE ON mission_oat_subject_envelopes
BEGIN SELECT RAISE(ABORT,'mission OAT envelope is immutable'); END;
CREATE TRIGGER mission_oat_subject_envelopes_no_reinsert
BEFORE INSERT ON mission_oat_subject_envelopes
WHEN EXISTS(SELECT 1 FROM mission_oat_subject_envelopes
    WHERE envelope_sha256=NEW.envelope_sha256 OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'mission OAT envelope identity is immutable'); END;

CREATE TABLE mission_oat_subject_fragments (
    reservation_id TEXT NOT NULL PRIMARY KEY,
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    prefix TEXT NOT NULL,
    suffix TEXT NOT NULL,
    subject_layout_version INTEGER NOT NULL CHECK(subject_layout_version=1),
    envelope_sha256 TEXT NOT NULL REFERENCES mission_oat_subject_envelopes(envelope_sha256),
    subject_sha256 TEXT NOT NULL CHECK(length(subject_sha256)=64
        AND subject_sha256 NOT GLOB '*[^0-9a-f]*'),
    FOREIGN KEY(mission_id,reservation_id)
        REFERENCES unattended_mission_budget_reservations(mission_id,reservation_id)
) STRICT;
CREATE TRIGGER mission_oat_subject_fragments_requires_write_authority
BEFORE INSERT ON mission_oat_subject_fragments
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
CREATE TRIGGER mission_oat_subject_fragments_no_update
BEFORE UPDATE ON mission_oat_subject_fragments
BEGIN SELECT RAISE(ABORT,'mission OAT fragment is immutable'); END;
CREATE TRIGGER mission_oat_subject_fragments_no_delete
BEFORE DELETE ON mission_oat_subject_fragments
BEGIN SELECT RAISE(ABORT,'mission OAT fragment is immutable'); END;
CREATE TRIGGER mission_oat_subject_fragments_no_reinsert
BEFORE INSERT ON mission_oat_subject_fragments
WHEN EXISTS(SELECT 1 FROM mission_oat_subject_fragments
    WHERE reservation_id=NEW.reservation_id OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'mission OAT fragment identity is immutable'); END;
CREATE TRIGGER mission_oat_subject_fragments_domain
BEFORE INSERT ON mission_oat_subject_fragments
WHEN NOT EXISTS(
    SELECT 1 FROM unattended_mission_budget_reservations r
    JOIN mission_oat_subject_envelopes e ON e.envelope_sha256=NEW.envelope_sha256
    WHERE r.mission_id=NEW.mission_id AND r.reservation_id=NEW.reservation_id
      AND r.kind='MODEL1' AND r.subject_layout_version=NEW.subject_layout_version
      AND r.logical_subject='oat-ref-v1:' || NEW.subject_sha256
      AND rtb_sha256(NEW.prefix || e.envelope_json || NEW.suffix)=NEW.subject_sha256)
BEGIN SELECT RAISE(ABORT,'mission OAT fragment subject is invalid'); END;
"""


_MIGRATION_094_POST_MINT_VALIDATION = """
-- Independent finite permission; the authoring mission is historical only.
CREATE TABLE post_mint_validation_grants (
    grant_id TEXT PRIMARY KEY CHECK(length(grant_id)>0),
    actor TEXT NOT NULL CHECK(length(trim(actor))>0),
    idempotency_key TEXT NOT NULL UNIQUE CHECK(length(idempotency_key)>0),
    subject_json TEXT NOT NULL CHECK(json_valid(subject_json) AND json_type(subject_json)='object'),
    subject_sha256 TEXT NOT NULL CHECK(length(subject_sha256)=64
        AND subject_sha256=rtb_sha256(subject_json)),
    version_id TEXT GENERATED ALWAYS AS (json_extract(subject_json,'$.version_id')) STORED
        NOT NULL REFERENCES strategy_library_versions(version_id),
    mission_id TEXT GENERATED ALWAYS AS (json_extract(subject_json,'$.mission_id')) STORED
        NOT NULL REFERENCES unattended_missions(mission_id),
    campaign_row_id INTEGER GENERATED ALWAYS AS (json_extract(subject_json,'$.campaign_row_id')) STORED
        NOT NULL REFERENCES campaigns(id),
    candidate_row_id INTEGER GENERATED ALWAYS AS (json_extract(subject_json,'$.candidate_row_id')) STORED
        NOT NULL REFERENCES candidates(id),
    design_id TEXT GENERATED ALWAYS AS (json_extract(subject_json,'$.design_id')) STORED
        NOT NULL REFERENCES strategy_designs(design_id),
    profile_id INTEGER GENERATED ALWAYS AS (json_extract(subject_json,'$.profile_id')) STORED
        NOT NULL REFERENCES tester_execution_profiles(id),
    generation_attempt_id TEXT GENERATED ALWAYS AS
        (json_extract(subject_json,'$.generation_attempt_id')) STORED REFERENCES generation_attempts(attempt_id),
    issued_at_utc TEXT NOT NULL,
    expires_at_utc TEXT NOT NULL,
    deadline_utc TEXT NOT NULL,
    total_wall_seconds REAL NOT NULL CHECK(total_wall_seconds>0 AND total_wall_seconds<1e999),
    runtime_seconds REAL NOT NULL CHECK(runtime_seconds>0 AND runtime_seconds<=3600
        AND runtime_seconds<=total_wall_seconds),
    capture_bytes INTEGER NOT NULL CHECK(capture_bytes BETWEEN 1 AND 134217728),
    model TEXT NOT NULL DEFAULT 'MODEL1' CHECK(model='MODEL1'),
    stage TEXT NOT NULL DEFAULT 'SMOKE' CHECK(stage='SMOKE'),
    max_dispatches INTEGER NOT NULL DEFAULT 1 CHECK(max_dispatches=1),
    CHECK(rtb_utc_to_microseconds(issued_at_utc) IS NOT NULL
        AND rtb_utc_to_microseconds(expires_at_utc) IS NOT NULL
        AND rtb_utc_to_microseconds(deadline_utc) IS NOT NULL
        AND rtb_utc_to_microseconds(expires_at_utc)>rtb_utc_to_microseconds(issued_at_utc)
        AND rtb_utc_to_microseconds(deadline_utc)>rtb_utc_to_microseconds(issued_at_utc)
        AND rtb_utc_to_microseconds(deadline_utc)<=rtb_utc_to_microseconds(expires_at_utc)
        AND rtb_utc_to_microseconds(deadline_utc)-rtb_utc_to_microseconds(issued_at_utc)
            <=total_wall_seconds*1000000)
) STRICT;
CREATE TRIGGER post_mint_validation_grants_authority BEFORE INSERT ON post_mint_validation_grants
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'post-mint write authority required'); END;
CREATE TRIGGER post_mint_validation_grants_subject BEFORE INSERT ON post_mint_validation_grants
WHEN NOT EXISTS(
    SELECT 1 FROM strategy_library_versions v
    JOIN strategy_library_native_semantic_attestations a ON a.provenance_sha256=v.provenance_sha256
    JOIN campaigns c ON c.id=NEW.campaign_row_id AND c.campaign_id=a.campaign_id
    JOIN candidates n ON n.id=NEW.candidate_row_id AND n.campaign_id=c.id AND n.candidate_id=a.candidate_id
    JOIN strategy_designs d ON d.design_id=NEW.design_id AND d.design_id=a.design_id
        AND d.campaign_id=c.id AND d.candidate_id=n.id
    JOIN unattended_mission_campaign_bindings b ON b.mission_id=NEW.mission_id AND b.campaign_id=c.id
    JOIN campaign_execution_profiles p ON p.campaign_id=c.id AND p.profile_id=NEW.profile_id
    JOIN tester_execution_profiles t ON t.id=p.profile_id
    WHERE v.version_id=NEW.version_id
        AND v.provenance_sha256=json_extract(NEW.subject_json,'$.provenance_sha256')
        AND v.source_sha256=json_extract(NEW.subject_json,'$.authored_source_sha256')
        AND t.profile_sha256=json_extract(NEW.subject_json,'$.profile_sha256')
        AND c.campaign_id=json_extract(NEW.subject_json,'$.campaign_id')
        AND n.candidate_id=json_extract(NEW.subject_json,'$.candidate_id')
) OR (NEW.generation_attempt_id IS NOT NULL AND NOT EXISTS(
    SELECT 1 FROM generation_attempts g WHERE g.attempt_id=NEW.generation_attempt_id
        AND g.design_id=NEW.design_id AND g.candidate_key=json_extract(NEW.subject_json,'$.candidate_id')
))
BEGIN SELECT RAISE(ABORT,'post-mint subject chain mismatch'); END;
CREATE TRIGGER post_mint_validation_grants_no_update BEFORE UPDATE ON post_mint_validation_grants
BEGIN SELECT RAISE(ABORT,'post-mint grant is immutable'); END;
CREATE TRIGGER post_mint_validation_grants_no_delete BEFORE DELETE ON post_mint_validation_grants
BEGIN SELECT RAISE(ABORT,'post-mint grant is immutable'); END;
CREATE TRIGGER post_mint_validation_grants_no_reinsert BEFORE INSERT ON post_mint_validation_grants
WHEN EXISTS(SELECT 1 FROM post_mint_validation_grants WHERE grant_id=NEW.grant_id
    OR idempotency_key=NEW.idempotency_key OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'post-mint grant is immutable'); END;
CREATE TABLE post_mint_validation_reservations (
    reservation_id TEXT PRIMARY KEY CHECK(length(reservation_id)>0),
    grant_id TEXT NOT NULL UNIQUE REFERENCES post_mint_validation_grants(grant_id),
    execution_intent_json TEXT NOT NULL CHECK(json_valid(execution_intent_json)
        AND json_type(execution_intent_json)='object'),
    reserved_at_utc TEXT NOT NULL,
    runtime_seconds REAL NOT NULL CHECK(runtime_seconds>0 AND runtime_seconds<=3600),
    capture_bytes INTEGER NOT NULL CHECK(capture_bytes BETWEEN 1 AND 134217728)
) STRICT;
CREATE TRIGGER post_mint_validation_reservations_authority BEFORE INSERT ON post_mint_validation_reservations
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'post-mint write authority required'); END;
CREATE TRIGGER post_mint_validation_reservations_admission BEFORE INSERT ON post_mint_validation_reservations
WHEN NOT EXISTS(SELECT 1 FROM post_mint_validation_grants g WHERE g.grant_id=NEW.grant_id
    AND NEW.runtime_seconds=g.runtime_seconds AND NEW.capture_bytes=g.capture_bytes
    AND rtb_utc_to_microseconds(NEW.reserved_at_utc)>=rtb_utc_to_microseconds(g.issued_at_utc)
    AND rtb_utc_to_microseconds(g.deadline_utc)-rtb_utc_to_microseconds(NEW.reserved_at_utc)
        >=NEW.runtime_seconds*1000000)
BEGIN SELECT RAISE(ABORT,'post-mint reservation admission refused'); END;
CREATE TRIGGER post_mint_validation_reservations_no_update BEFORE UPDATE ON post_mint_validation_reservations
BEGIN SELECT RAISE(ABORT,'post-mint reservation is immutable'); END;
CREATE TRIGGER post_mint_validation_reservations_no_delete BEFORE DELETE ON post_mint_validation_reservations
BEGIN SELECT RAISE(ABORT,'post-mint reservation is immutable'); END;
CREATE TRIGGER post_mint_validation_reservations_no_reinsert BEFORE INSERT ON post_mint_validation_reservations
WHEN EXISTS(SELECT 1 FROM post_mint_validation_reservations WHERE reservation_id=NEW.reservation_id
    OR grant_id=NEW.grant_id OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'post-mint reservation is immutable'); END;
"""


_MIGRATION_095_POST_MINT_VALIDATION_CLAIM_LINKS = """
-- Correlation only, never another dispatch permission. The consumer must
-- re-resolve ALL grant pins before reservation and again before native claim.
-- The unchanged native claim has artifact-pair digests and kernel VERSION,
-- not the full receipt-byte or kernel-manifest hashes frozen by the grant.
CREATE TABLE post_mint_validation_claim_links (
    reservation_id TEXT PRIMARY KEY NOT NULL
        REFERENCES post_mint_validation_reservations(reservation_id),
    smoke_receipt_id TEXT NOT NULL UNIQUE
        REFERENCES strategy_library_native_smoke_receipts(smoke_receipt_id),
    run_identity TEXT NOT NULL UNIQUE CHECK(length(run_identity)=32
        AND run_identity NOT GLOB '*[^0-9a-f]*')
) STRICT;
CREATE TRIGGER post_mint_validation_claim_links_authority
BEFORE INSERT ON post_mint_validation_claim_links
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'post-mint write authority required'); END;
CREATE TRIGGER post_mint_validation_claim_links_subject
BEFORE INSERT ON post_mint_validation_claim_links
WHEN NOT EXISTS(
    SELECT 1 FROM post_mint_validation_reservations r
    JOIN post_mint_validation_grants g ON g.grant_id=r.grant_id
    JOIN strategy_library_versions v ON v.version_id=g.version_id
        AND v.provenance_sha256=json_extract(g.subject_json,'$.provenance_sha256')
        AND v.source_sha256=json_extract(g.subject_json,'$.authored_source_sha256')
        AND v.dependencies_sha256=json_extract(g.subject_json,'$.kernel_sha256')
    JOIN strategy_library_native_semantic_attestations a
        ON a.provenance_sha256=v.provenance_sha256
    JOIN campaigns c ON c.id=g.campaign_row_id AND c.campaign_id=a.campaign_id
    JOIN candidates n ON n.id=g.candidate_row_id AND n.campaign_id=c.id
        AND n.candidate_id=a.candidate_id
    JOIN strategy_designs d ON d.design_id=g.design_id AND d.design_id=a.design_id
        AND d.campaign_id=c.id AND d.candidate_id=n.id
    JOIN strategy_library_native_smoke_receipts s
        ON s.smoke_receipt_id=NEW.smoke_receipt_id
    WHERE r.reservation_id=NEW.reservation_id
        AND s.phase='claimed' AND s.id>0 AND s.run_identity=NEW.run_identity
        AND s.design_id=g.design_id AND s.campaign_row_id=g.campaign_row_id
        AND s.campaign_id=json_extract(g.subject_json,'$.campaign_id')
        AND s.campaign_id=c.campaign_id
        AND n.candidate_id=json_extract(g.subject_json,'$.candidate_id')
        AND s.strategy_id=json_extract(d.design_json,'$.strategy_id')
        AND s.subject_source_sha256=json_extract(g.subject_json,'$.instrumented_source_sha256')
        AND s.subject_ex5_sha256=json_extract(g.subject_json,'$.ex5_sha256')
        AND s.receipt_source_sha256=s.subject_source_sha256
        AND s.receipt_ex5_sha256=s.subject_ex5_sha256
        -- Canonical qualifier is one-directional: a pre-mint claim may lack
        -- generation identity; a present identity must match the grant exactly.
        AND (s.generation_attempt_id IS NULL OR
            s.generation_attempt_id=g.generation_attempt_id)
        AND json_type(s.receipt_json,'$.generation_attempt_id') IN ('null','text')
        AND json_extract(s.receipt_json,'$.generation_attempt_id') IS s.generation_attempt_id
        AND json_extract(s.receipt_json,'$.receipt_source_sha256') IS s.receipt_source_sha256
        AND json_extract(s.receipt_json,'$.receipt_ex5_sha256') IS s.receipt_ex5_sha256
        AND json_type(s.receipt_json,'$.symbol') IS 'text'
        AND json_extract(s.receipt_json,'$.symbol')=json_extract(d.design_json,'$.market.symbol')
        AND json_type(s.receipt_json,'$.timeframe') IS 'text'
        AND json_extract(s.receipt_json,'$.timeframe')=json_extract(d.design_json,'$.market.timeframe')
        AND json_type(s.receipt_json,'$.kernel_version') IS 'text'
        AND json_extract(s.receipt_json,'$.kernel_version')=
            json_extract(v.dependencies_json,'$.kernel_version')
        AND (SELECT count(*) FROM json_each(s.receipt_json))=13
        AND NOT EXISTS(SELECT 1 FROM json_each(s.receipt_json) WHERE key NOT IN (
            'design_id','campaign_id','strategy_id','run_identity','observed_at_utc',
            'subject_source_sha256','subject_ex5_sha256','receipt_source_sha256',
            'receipt_ex5_sha256','symbol','timeframe','kernel_version','generation_attempt_id'))
)
BEGIN SELECT RAISE(ABORT,'post-mint native claim subject mismatch'); END;
-- BEFORE INSERT sees the -1 placeholder for automatic rowids. Check the
-- stored value AFTER allocation instead, so raw nonpositive rowids cannot
-- create a second conflict axis outside the positive reinsert guard below.
CREATE TRIGGER post_mint_validation_claim_links_positive_rowid
AFTER INSERT ON post_mint_validation_claim_links WHEN NEW.rowid<=0
BEGIN SELECT RAISE(ABORT,'post-mint claim link rowid must be positive'); END;
CREATE TRIGGER post_mint_validation_claim_links_no_update
BEFORE UPDATE ON post_mint_validation_claim_links
BEGIN SELECT RAISE(ABORT,'post-mint claim link is immutable'); END;
CREATE TRIGGER post_mint_validation_claim_links_no_delete
BEFORE DELETE ON post_mint_validation_claim_links
BEGIN SELECT RAISE(ABORT,'post-mint claim link is immutable'); END;
CREATE TRIGGER post_mint_validation_claim_links_no_reinsert
BEFORE INSERT ON post_mint_validation_claim_links
WHEN EXISTS(SELECT 1 FROM post_mint_validation_claim_links
    WHERE reservation_id=NEW.reservation_id OR smoke_receipt_id=NEW.smoke_receipt_id
        OR run_identity=NEW.run_identity OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'post-mint claim link is immutable'); END;
"""


_MIGRATION_096_COST_CONVERSION_EVIDENCE = """
-- T2 / FX2: append-only historical FX evidence for the Monte Carlo cost stress.
-- One digest-identified batch holds only the quotes selected for the closes of
-- one evaluated input (rtb.robustness.conversion); a binding attaches it to the
-- exact candidate and the backtest whose deals were resampled. Closes become known
-- only after each run, so nothing is frozen per campaign and no raw tick window is
-- kept. CREATE-only on new names: no existing row is migrated or backfilled, and a
-- same-currency campaign never writes or reads these tables.
--
-- The digest proves integrity only; `authority_signature` (the program evidence
-- authority) proves this program recorded the row. Neither proves genuine broker
-- data: only the capture that read the terminal may sign a batch.
CREATE TABLE cost_conversion_evidence (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    evidence_sha256 TEXT NOT NULL UNIQUE CHECK (
        length(evidence_sha256) = 64 AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    profile_id INTEGER NOT NULL REFERENCES tester_execution_profiles (id),
    profile_sha256 TEXT NOT NULL CHECK (
        length(profile_sha256) = 64 AND profile_sha256 NOT GLOB '*[^0-9a-f]*'),
    account_currency TEXT NOT NULL CHECK (length(trim(account_currency)) > 0),
    profit_currency TEXT NOT NULL CHECK (length(trim(profit_currency)) > 0),
    profile_symbol TEXT NOT NULL CHECK (length(trim(profile_symbol)) > 0),
    window_from_utc TEXT NOT NULL CHECK (window_from_utc GLOB '????-??-??T??:??:??*Z'),
    window_to_utc TEXT NOT NULL CHECK (window_to_utc GLOB '????-??-??T??:??:??*Z'),
    document_json TEXT NOT NULL CHECK (
        json_valid(document_json) AND json_type(document_json) IS 'object'),
    provenance_json TEXT NOT NULL CHECK (
        json_valid(provenance_json) AND json_type(provenance_json) IS 'object'),
    authority_signature TEXT NOT NULL CHECK (
        length(authority_signature) = 64 AND authority_signature NOT GLOB '*[^0-9a-f]*'),
    recorded_at_utc TEXT NOT NULL CHECK (recorded_at_utc GLOB '????-??-??T??:??:??*Z'),
    CHECK (evidence_sha256 = rtb_sha256(document_json)),
    CHECK (profit_currency <> account_currency),
    CHECK (json_extract(document_json, '$.profile_sha256') IS profile_sha256),
    CHECK (json_extract(document_json, '$.account_currency') IS account_currency),
    CHECK (json_extract(document_json, '$.profit_currency') IS profit_currency),
    CHECK (json_extract(document_json, '$.profile_symbol') IS profile_symbol),
    CHECK (json_extract(document_json, '$.window_from_utc') IS window_from_utc),
    CHECK (json_extract(document_json, '$.window_to_utc') IS window_to_utc)
) STRICT;

CREATE TRIGGER cost_conversion_evidence_no_update
BEFORE UPDATE ON cost_conversion_evidence
BEGIN SELECT RAISE(ABORT,'cost conversion evidence is write-once'); END;
CREATE TRIGGER cost_conversion_evidence_no_delete
BEFORE DELETE ON cost_conversion_evidence
BEGIN SELECT RAISE(ABORT,'cost conversion evidence is append-only'); END;
CREATE TRIGGER cost_conversion_evidence_no_reinsert
BEFORE INSERT ON cost_conversion_evidence
WHEN EXISTS (
    SELECT 1 FROM cost_conversion_evidence
    WHERE (NEW.id > 0 AND id = NEW.id) OR evidence_sha256 = NEW.evidence_sha256)
BEGIN SELECT RAISE(ABORT,'cost conversion evidence identity is write-once'); END;

CREATE TABLE cost_conversion_evidence_bindings (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    candidate_id INTEGER NOT NULL REFERENCES candidates (id),
    backtest_id INTEGER NOT NULL REFERENCES backtests (id),
    evidence_id INTEGER NOT NULL REFERENCES cost_conversion_evidence (id),
    closes_json TEXT NOT NULL CHECK (
        json_valid(closes_json) AND json_type(closes_json) IS 'array'
        AND json_array_length(closes_json) > 0),
    closes_sha256 TEXT NOT NULL CHECK (closes_sha256 = rtb_sha256(closes_json)),
    authority_signature TEXT NOT NULL CHECK (
        length(authority_signature) = 64 AND authority_signature NOT GLOB '*[^0-9a-f]*'),
    recorded_at_utc TEXT NOT NULL CHECK (recorded_at_utc GLOB '????-??-??T??:??:??*Z'),
    UNIQUE (candidate_id, backtest_id)
) STRICT;

-- Native ownership and the campaign/profile relation are enforced here too, so a
-- raw INSERT cannot attach evidence to an input the candidate never evaluated or
-- to a profile its campaign is not bound to.
CREATE TRIGGER cost_conversion_evidence_bindings_native_owner
BEFORE INSERT ON cost_conversion_evidence_bindings
WHEN NOT EXISTS (
    SELECT 1 FROM candidate_backtests
    WHERE candidate_id = NEW.candidate_id AND backtest_id = NEW.backtest_id)
BEGIN SELECT RAISE(ABORT,'the candidate does not own this backtest'); END;
CREATE TRIGGER cost_conversion_evidence_bindings_campaign_profile
BEFORE INSERT ON cost_conversion_evidence_bindings
WHEN NOT EXISTS (
    SELECT 1 FROM candidates AS c
    JOIN campaign_execution_profiles AS b ON b.campaign_id = c.campaign_id
    JOIN cost_conversion_evidence AS e ON e.profile_id = b.profile_id
    WHERE c.id = NEW.candidate_id AND e.id = NEW.evidence_id)
BEGIN SELECT RAISE(ABORT,'the evidence profile is not the candidate campaign profile'); END;
CREATE TRIGGER cost_conversion_evidence_bindings_no_update
BEFORE UPDATE ON cost_conversion_evidence_bindings
BEGIN SELECT RAISE(ABORT,'cost conversion evidence bindings are write-once'); END;
CREATE TRIGGER cost_conversion_evidence_bindings_no_delete
BEFORE DELETE ON cost_conversion_evidence_bindings
BEGIN SELECT RAISE(ABORT,'cost conversion evidence bindings are append-only'); END;
CREATE TRIGGER cost_conversion_evidence_bindings_no_reinsert
BEFORE INSERT ON cost_conversion_evidence_bindings
WHEN EXISTS (
    SELECT 1 FROM cost_conversion_evidence_bindings
    WHERE (NEW.id > 0 AND id = NEW.id)
       OR (candidate_id = NEW.candidate_id AND backtest_id = NEW.backtest_id))
BEGIN SELECT RAISE(ABORT,'cost conversion evidence binding identity is write-once'); END;
"""

_MIGRATION_097_CANDIDATE_POSITIVE_INCONCLUSIVE = """
-- A third terminal candidate outcome: the final OOS made money and met every
-- professional promotion condition except significance (verdict 'crosses').
-- It is not an approval and admits no package, export or further state.
--
-- WIDENED IN PLACE, NOT REBUILT. candidates has 38 inbound foreign keys (one
-- ON DELETE CASCADE child guarded by a no-delete trigger) and migrations run in
-- BEGIN IMMEDIATE with foreign_keys=ON, which cannot be switched off inside a
-- transaction. A rebuild would either cascade or, with legacy_alter_table,
-- leave every child FK pointing at the renamed table (measured). Adding one
-- allowed value to a CHECK changes no stored byte, so this follows SQLite's
-- documented writable_schema procedure for such definition-only changes: one
-- exact textual replacement, then RESET to reparse the schema on this
-- connection. Every existing row, rowid, index, trigger and foreign key is
-- untouched. If the expected migration-002 CHECK text is absent the json()
-- call below fails and the whole migration rolls back.
PRAGMA writable_schema=ON;
UPDATE sqlite_master
SET sql = replace(sql, "'CANDIDATE_REJECTED')),",
                  "'CANDIDATE_REJECTED','CANDIDATE_POSITIVE_INCONCLUSIVE')),")
WHERE type = 'table' AND name = 'candidates'
  AND instr(sql, "'CANDIDATE_REJECTED')),") > 0;
PRAGMA writable_schema=RESET;
SELECT json('candidates state CHECK was not widened') WHERE NOT EXISTS (
    SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'candidates'
      AND instr(sql, "'CANDIDATE_POSITIVE_INCONCLUSIVE'") > 0);

CREATE TRIGGER candidates_positive_inconclusive_requires_result
BEFORE UPDATE OF state ON candidates
WHEN NEW.state = 'CANDIDATE_POSITIVE_INCONCLUSIVE' AND NEW.state IS NOT OLD.state
 AND NOT EXISTS (
     SELECT 1 FROM oos_results
     WHERE candidate_id = NEW.id AND campaign_id = NEW.campaign_id AND passed = 0
       AND json_valid(metrics_json)
       AND json_extract(metrics_json, '$.oos_promotion.verdict') = 'POSITIVE_INCONCLUSIVE'
 )
BEGIN SELECT RAISE(ABORT,
    'candidate needs a same-campaign POSITIVE_INCONCLUSIVE oos_results row to enter CANDIDATE_POSITIVE_INCONCLUSIVE');
END;

CREATE TRIGGER candidates_positive_inconclusive_requires_v4_pin
BEFORE UPDATE OF state ON candidates
WHEN NEW.state = 'CANDIDATE_POSITIVE_INCONCLUSIVE' AND NEW.state IS NOT OLD.state
 AND NOT EXISTS (
     SELECT 1 FROM campaign_oos_promotion_policies
     WHERE campaign_id = NEW.campaign_id AND json_valid(policy_json)
       AND json_extract(policy_json, '$.version') = 4
       AND json_extract(policy_json, '$.name') IS NULL
 )
BEGIN SELECT RAISE(ABORT,
    'CANDIDATE_POSITIVE_INCONCLUSIVE requires a campaign pinned to professional OOS promotion v4');
END;

CREATE TRIGGER candidates_no_reopen_after_positive_inconclusive
BEFORE UPDATE OF state ON candidates
WHEN OLD.state = 'CANDIDATE_POSITIVE_INCONCLUSIVE'
 AND NEW.state IS NOT 'CANDIDATE_POSITIVE_INCONCLUSIVE'
BEGIN SELECT RAISE(ABORT,
    'candidate is CANDIDATE_POSITIVE_INCONCLUSIVE: cannot transition out of it');
END;
"""


_MIGRATION_098_AUTHORED_REVISION_BINDINGS = """
CREATE TABLE authored_revision_bindings (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    design_id TEXT NOT NULL UNIQUE REFERENCES strategy_designs(design_id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    parent_version_id TEXT NOT NULL CHECK (length(trim(parent_version_id)) > 0),
    expected_manifest_sha256 TEXT NOT NULL CHECK (
        length(expected_manifest_sha256)=64 AND expected_manifest_sha256 NOT GLOB '*[^0-9a-f]*'),
    parent_provenance_sha256 TEXT NOT NULL CHECK (
        length(parent_provenance_sha256)=64 AND parent_provenance_sha256 NOT GLOB '*[^0-9a-f]*'),
    library_strategy_id TEXT NOT NULL CHECK (length(trim(library_strategy_id)) > 0),
    group_name TEXT NOT NULL CHECK (length(trim(group_name)) > 0),
    group_description TEXT NOT NULL CHECK (length(trim(group_description)) > 0),
    group_created_at_utc TEXT NOT NULL CHECK (group_created_at_utc GLOB '????-??-??T??:??:??*Z')
) STRICT;
CREATE TRIGGER authored_revision_bindings_subject BEFORE INSERT ON authored_revision_bindings
WHEN NOT EXISTS (SELECT 1 FROM strategy_designs
                 WHERE design_id=NEW.design_id AND campaign_id=NEW.campaign_id)
BEGIN SELECT RAISE(ABORT, 'authored revision design/campaign mismatch'); END;
CREATE TRIGGER authored_revision_bindings_no_update BEFORE UPDATE ON authored_revision_bindings
BEGIN SELECT RAISE(ABORT, 'authored revision binding is write-once'); END;
CREATE TRIGGER authored_revision_bindings_no_delete BEFORE DELETE ON authored_revision_bindings
BEGIN SELECT RAISE(ABORT, 'authored revision binding is write-once'); END;
CREATE TRIGGER authored_revision_bindings_no_reinsert BEFORE INSERT ON authored_revision_bindings
WHEN EXISTS (SELECT 1 FROM authored_revision_bindings
             WHERE design_id=NEW.design_id OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT, 'authored revision binding identity is write-once'); END;
"""


_MIGRATION_099_BACKTEST_TRADE_METRICS = """
CREATE TABLE backtest_trade_metrics (
    id INTEGER PRIMARY KEY,
    backtest_id INTEGER NOT NULL REFERENCES backtests(id),
    formula_version TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    computed_at_utc TEXT NOT NULL,
    UNIQUE (backtest_id, formula_version)
);
CREATE TRIGGER backtest_trade_metrics_no_update BEFORE UPDATE ON backtest_trade_metrics
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics are write-once'); END;
CREATE TRIGGER backtest_trade_metrics_no_delete BEFORE DELETE ON backtest_trade_metrics
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics are write-once'); END;
CREATE TRIGGER backtest_trade_metrics_no_reinsert BEFORE INSERT ON backtest_trade_metrics
WHEN EXISTS (SELECT 1 FROM backtest_trade_metrics
             WHERE (backtest_id=NEW.backtest_id AND formula_version=NEW.formula_version)
                OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics identity is write-once'); END;
"""


_MIGRATION_100_TRADE_METRICS_ROWID_GUARD = """
DROP TRIGGER backtest_trade_metrics_no_reinsert;
CREATE TRIGGER backtest_trade_metrics_no_reinsert BEFORE INSERT ON backtest_trade_metrics
WHEN EXISTS (SELECT 1 FROM backtest_trade_metrics
             WHERE (backtest_id=NEW.backtest_id AND formula_version=NEW.formula_version)
                OR id=NEW.id)
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics identity is write-once'); END;
CREATE TRIGGER backtest_trade_metrics_positive_id AFTER INSERT ON backtest_trade_metrics
WHEN NEW.id <= 0
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics id must be positive'); END;
"""


_MIGRATION_101_TRADE_METRICS_REBUILD = """
CREATE TABLE backtest_trade_metrics_rebuilt (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    backtest_id INTEGER NOT NULL REFERENCES backtests(id),
    formula_version TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    computed_at_utc TEXT NOT NULL,
    UNIQUE (backtest_id, formula_version)
);
INSERT INTO backtest_trade_metrics_rebuilt
    SELECT * FROM backtest_trade_metrics WHERE id > 0 ORDER BY id;
INSERT INTO backtest_trade_metrics_rebuilt
    (backtest_id, formula_version, input_fingerprint, metrics_json, computed_at_utc)
    SELECT backtest_id, formula_version, input_fingerprint, metrics_json, computed_at_utc
    FROM backtest_trade_metrics WHERE id <= 0 ORDER BY id;
DROP TABLE backtest_trade_metrics;
ALTER TABLE backtest_trade_metrics_rebuilt RENAME TO backtest_trade_metrics;
CREATE TRIGGER backtest_trade_metrics_no_update BEFORE UPDATE ON backtest_trade_metrics
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics are write-once'); END;
CREATE TRIGGER backtest_trade_metrics_no_delete BEFORE DELETE ON backtest_trade_metrics
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics are write-once'); END;
CREATE TRIGGER backtest_trade_metrics_no_reinsert BEFORE INSERT ON backtest_trade_metrics
WHEN EXISTS (SELECT 1 FROM backtest_trade_metrics
             WHERE (backtest_id=NEW.backtest_id AND formula_version=NEW.formula_version)
                OR (NEW.id > 0 AND id=NEW.id))
BEGIN SELECT RAISE(ABORT, 'backtest trade metrics identity is write-once'); END;
"""


_MIGRATION_102_TRUE_WFO_MISSION_BUDGET = """
-- Separate append-only ledger keeps existing reservation identities and foreign keys intact.
CREATE TABLE unattended_mission_true_wfo_budget_reservations (
    mission_id TEXT NOT NULL REFERENCES unattended_missions(mission_id),
    reservation_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK(kind='TRUE_WALK_FORWARD_MODEL4'),
    logical_subject TEXT NOT NULL CHECK(length(logical_subject)>0),
    intent_sha256 TEXT NOT NULL CHECK(length(intent_sha256)=64
        AND intent_sha256 NOT GLOB '*[^0-9a-f]*'),
    reserved_at_utc TEXT NOT NULL CHECK(
        reserved_at_utc GLOB '????-??-??T??:??:??Z'
        OR reserved_at_utc GLOB '????-??-??T??:??:??.??????Z'),
    PRIMARY KEY(mission_id,reservation_id)
) STRICT;
CREATE TRIGGER unattended_mission_true_wfo_budget_no_update
BEFORE UPDATE ON unattended_mission_true_wfo_budget_reservations
BEGIN SELECT RAISE(ABORT,'true walk-forward budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_true_wfo_budget_no_delete
BEFORE DELETE ON unattended_mission_true_wfo_budget_reservations
BEGIN SELECT RAISE(ABORT,'true walk-forward budget reservation is immutable'); END;
CREATE TRIGGER unattended_mission_true_wfo_budget_no_reinsert
BEFORE INSERT ON unattended_mission_true_wfo_budget_reservations
WHEN EXISTS(SELECT 1 FROM unattended_mission_true_wfo_budget_reservations
    WHERE reservation_id=NEW.reservation_id OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'true walk-forward budget identity is immutable'); END;
CREATE TRIGGER unattended_mission_true_wfo_budget_requires_write_authority
BEFORE INSERT ON unattended_mission_true_wfo_budget_reservations
WHEN rtb_mission_write_authorized()!=1
BEGIN SELECT RAISE(ABORT,'unattended mission write authority is required'); END;
"""

_MIGRATION_103_TRUE_WFO_MISSION_BUDGET_IDENTITY = """
-- The two immutable ledgers share the public reservation identity namespace.
CREATE TRIGGER unattended_mission_true_wfo_budget_identity_domain
BEFORE INSERT ON unattended_mission_true_wfo_budget_reservations
WHEN length(NEW.reservation_id)=0 OR EXISTS(
    SELECT 1 FROM unattended_mission_budget_reservations
    WHERE reservation_id=NEW.reservation_id)
BEGIN SELECT RAISE(ABORT,'true walk-forward budget identity is invalid'); END;
CREATE TRIGGER unattended_mission_budget_cross_wfo_identity
BEFORE INSERT ON unattended_mission_budget_reservations
WHEN EXISTS(SELECT 1 FROM unattended_mission_true_wfo_budget_reservations
    WHERE reservation_id=NEW.reservation_id)
BEGIN SELECT RAISE(ABORT,'mission budget identity is already used'); END;
"""

_MIGRATION_104_PROFESSIONAL_DISPATCH_STATE = """
CREATE TABLE professional_claim_dispatch_state (
    epoch_id TEXT PRIMARY KEY REFERENCES professional_execution_claim_epochs(epoch_id),
    entered INTEGER NOT NULL DEFAULT 0 CHECK(entered IN (0,1))
) STRICT;
CREATE TRIGGER professional_claim_dispatch_state_no_reinsert BEFORE INSERT ON professional_claim_dispatch_state
WHEN EXISTS(SELECT 1 FROM professional_claim_dispatch_state WHERE epoch_id=NEW.epoch_id OR (NEW.rowid>0 AND rowid=NEW.rowid))
BEGIN SELECT RAISE(ABORT,'professional dispatch state is write-once'); END;
CREATE TRIGGER professional_claim_dispatch_state_no_delete BEFORE DELETE ON professional_claim_dispatch_state
BEGIN SELECT RAISE(ABORT,'professional dispatch state is immutable'); END;
CREATE TRIGGER professional_claim_dispatch_state_transition BEFORE UPDATE ON professional_claim_dispatch_state
WHEN NOT (OLD.epoch_id=NEW.epoch_id AND OLD.entered=0 AND NEW.entered=1)
BEGIN SELECT RAISE(ABORT,'invalid professional dispatch state transition'); END;
CREATE TRIGGER professional_claim_dispatch_state_initial BEFORE INSERT ON professional_claim_dispatch_state
WHEN NEW.entered != 0
BEGIN SELECT RAISE(ABORT,'professional dispatch state must start unentered'); END;
"""

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (1, _MIGRATION_001_INITIAL_SCHEMA),
    (2, _MIGRATION_002_CAMPAIGNS),
    (3, _MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD),
    (4, _MIGRATION_004_MONTE_CARLO_RESULTS),
    (5, _MIGRATION_005_WALK_FORWARD_RESULTS),
    (6, _MIGRATION_006_SENSITIVITY_RESULTS),
    (7, _MIGRATION_007_APPROVED_PACKAGES),
    (8, _MIGRATION_008_ROBUSTNESS_CHAIN_LOCK),
    (9, _MIGRATION_009_AUDIT_RESULTS),
    (10, _MIGRATION_010_OPTIMIZATION_RESULTS),
    (11, _MIGRATION_011_STATE_INTEGRITY_HARDENING),
    (12, _MIGRATION_012_IDENTITY_IMMUTABILITY_HARDENING),
    (13, _MIGRATION_013_CAMPAIGN_ROBUSTNESS_CONFIGS),
    (14, _MIGRATION_014_EVIDENCE_SOURCE_IMMUTABILITY),
    (15, _MIGRATION_015_STRATEGY_DESIGNS),
    (16, _MIGRATION_016_MINTING_INTEGRITY_HARDENING),
    (17, _MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT),
    (18, _MIGRATION_018_STRATEGY_DESIGNS_FINGERPRINT_WRITE_ONCE),
    (19, _MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER),
    (20, _MIGRATION_020_CAMPAIGN_TICK_DATASETS),
    (21, _MIGRATION_021_WRITE_ONCE_REINSERT_GUARDS),
    (22, _MIGRATION_022_ROWID_REINSERT_GUARDS),
    (23, _MIGRATION_023_DEALS_APPEND_ONLY),
    (24, _MIGRATION_024_BASELINES_COLUMN_SCOPED),
    (25, _MIGRATION_025_CANDIDATE_BACKTESTS),
    (26, _MIGRATION_026_BACKTEST_OPENINGS),
    (27, _MIGRATION_027_CANDIDATE_BACKTEST_CONTEXT),
    (28, _MIGRATION_028_REPAIR_NON_POSITIVE_ROWID_GUARDS),
    (29, _MIGRATION_029_COMPLETE_GUARDED_IDENTITIES),
    (30, _MIGRATION_030_MONTE_CARLO_VISUALIZATION_ARTIFACTS),
    (31, _MIGRATION_031_OPERATOR_JOBS),
    (32, _MIGRATION_032_OPERATOR_DRIVE_SCOPE),
    (33, _MIGRATION_033_TESTER_EXECUTION_PROFILES),
    (34, _MIGRATION_034_PROFESSIONAL_EVIDENCE),
    (35, _MIGRATION_035_CAUSALITY_AND_TRUE_WALK_FORWARD),
    (36, _MIGRATION_036_RESEARCH_REQUESTS),
    (37, _MIGRATION_037_PROFILE_CAPTURE),
    (38, _MIGRATION_038_PROFESSIONAL_ATTEMPTS),
    (39, _MIGRATION_039_CAUSAL_AUTHORITY),
    (40, _MIGRATION_040_TRUE_WALK_FORWARD_CHECKPOINTS),
    (41, _MIGRATION_041_GENERATION_ATTEMPT_AUTHORITY),
    (42, _MIGRATION_042_FINAL_OOS_AUTHORITY),
    (43, _MIGRATION_043_STAGED_OPTIMIZATION_AUTHORITY),
    (44, _MIGRATION_044_CAMPAIGN_TRUE_WALK_FORWARD_CONFIG),
    (45, _MIGRATION_045_SENSITIVITY_PRE_OOS_PERSISTENCE),
    (46, _MIGRATION_046_OOS_DISPATCH_OWNERS),
    (47, _MIGRATION_047_PRE_OOS_ROBUSTNESS_RESULTS),
    (48, _MIGRATION_048_DURABLE_STAGED_EXECUTION_JOBS),
    (49, _MIGRATION_049_DURABLE_DRIVE_DEADLINES),
    (50, _MIGRATION_050_STAGED_PROMOTION_LINEAGE_IDENTITY),
    (51, _MIGRATION_051_FAILED_DRIVE_RECOVERY),
    (52, _MIGRATION_052_REAL_TICK_ADMISSION_POLICY),
    (53, _MIGRATION_053_PROFILE_CAPTURE_DEADLINES),
    (54, _MIGRATION_054_DRIVE_RECOVERY_ROWID_GUARD),
    (55, _MIGRATION_055_OPERATOR_JOB_PROGRESS),
    (56, _MIGRATION_056_OPERATOR_JOB_WATCHDOG),
    (57, _MIGRATION_057_OPERATOR_WATCHDOG_IDENTITY_GUARDS),
    (58, _MIGRATION_058_EXECUTION_FIDELITY_FUNNEL),
    (59, _MIGRATION_059_DIVERGENCE_DECISIONS),
    (60, _MIGRATION_060_SCREENING_CHECKPOINT),
        (61, _MIGRATION_061_PROFESSIONAL_CLAIM_RELEASE),
        (62, _MIGRATION_062_PROFESSIONAL_RETRY_LINEAGE),
        (63, _MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS),
        (64, _MIGRATION_064_CAMPAIGN_OOS_PROMOTION_POLICIES),
            (65, _MIGRATION_065_PROFESSIONAL_ATTEMPT_CAUSAL_EVIDENCE),
                (66, _MIGRATION_066_OPERATOR_JOB_OOS_BINDINGS),
                (67, _MIGRATION_067_CANONICALIZE_FUNNEL_CALIBRATION_TRIGGER),
                (68, _MIGRATION_068_OPERATOR_TERMINATION_RECORDS),
                    (69, _MIGRATION_069_TERMINATION_RECORD_REINSERT_GUARD),
                    (70, _MIGRATION_070_UNATTENDED_MISSIONS),
                    (71, _MIGRATION_071_UNATTENDED_MISSION_INTEGRITY),
                    (72, _MIGRATION_072_UNATTENDED_MISSION_AUTOMATIC_CONTINUATION),
                    (73, _MIGRATION_073_UNATTENDED_MISSION_EFFECT_TRANSITIONS),
                    (74, _MIGRATION_074_UNATTENDED_MISSION_APPEND_ONLY_PROJECTION),
                    (75, _MIGRATION_075_UNATTENDED_MISSION_WRITE_AUTHORITY),
                    (76, _MIGRATION_076_UNATTENDED_MISSION_NATIVE_BINDINGS),
                    (77, _MIGRATION_077_UNATTENDED_MISSION_BINDING_SUBJECTS),
                    (78, _MIGRATION_078_UNATTENDED_MISSION_FINAL_OOS_EFFECT_SUBJECT),
                    (79, _MIGRATION_079_UNATTENDED_MISSION_EXECUTION_BUDGET_RESERVATIONS),
                    (80, _MIGRATION_080_UNATTENDED_MISSION_BUDGET_RESERVATION_MICROSECONDS),
                    (81, _MIGRATION_081_UNATTENDED_MISSION_BINDING_REINSERT_GUARDS),
                    (82, _MIGRATION_082_UNATTENDED_MISSION_SCREENING_CONTINUATIONS),
                    (83, _MIGRATION_083_UNATTENDED_MISSION_POST_SCREENING_FINAL_OOS_GRANTS),
                    (84, _MIGRATION_084_REFUSED_MISSION_CONTINUATION_RECOVERY),
                    (85, _MIGRATION_085_MISSION_TECHNICAL_RECOVERY_AUTHORITY),
                    (86, _MIGRATION_086_STRATEGY_LIBRARY),
                    (87, _MIGRATION_087_STRATEGY_LIBRARY_PUBLICATION),
                    (88, _MIGRATION_088_STRATEGY_LIBRARY_NATIVE_SEMANTIC_ATTESTATION),
                    (89, _MIGRATION_089_STRATEGY_LIBRARY_NATIVE_SMOKE_RECEIPT),
                    (90, _MIGRATION_090_STRATEGY_LIBRARY_PENDING_REUSE),
                    (91, _MIGRATION_091_BACKTEST_SNAPSHOTS),
                    (92, _MIGRATION_092_SNAPSHOT_CANDIDATE_IDENTITY),
                    (93, _MIGRATION_093_MISSION_OAT_SUBJECT_STORAGE),
                    (94, _MIGRATION_094_POST_MINT_VALIDATION),
                    (95, _MIGRATION_095_POST_MINT_VALIDATION_CLAIM_LINKS),
                    (96, _MIGRATION_096_COST_CONVERSION_EVIDENCE),
                    (97, _MIGRATION_097_CANDIDATE_POSITIVE_INCONCLUSIVE),
                    (98, _MIGRATION_098_AUTHORED_REVISION_BINDINGS),
                    (99, _MIGRATION_099_BACKTEST_TRADE_METRICS),
                    (100, _MIGRATION_100_TRADE_METRICS_ROWID_GUARD),
                    (101, _MIGRATION_101_TRADE_METRICS_REBUILD),
                    (102, _MIGRATION_102_TRUE_WFO_MISSION_BUDGET),
                    (103, _MIGRATION_103_TRUE_WFO_MISSION_BUDGET_IDENTITY),
                    (104, _MIGRATION_104_PROFESSIONAL_DISPATCH_STATE),
)


def latest_version() -> int:
    """The newest schema version this codebase's `MIGRATIONS` tuple
    knows how to reach. `0` if `MIGRATIONS` is empty."""
    return MIGRATIONS[-1][0] if MIGRATIONS else 0


def current_version(conn: sqlite3.Connection) -> int:
    """The database's current `PRAGMA user_version`."""
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0])


# --- Migration-attestation ledger helpers (change
# `rtb-storage-migration-attestation`, audit finding R2-C7). These are
# pure helpers with no side effects on `conn` other than read-only
# queries; the only functions below that ever mutate a caller-supplied
# connection are `apply_migrations()` itself (via `executescript()`) and
# the throwaway `:memory:` connections these helpers open and discard
# internally for replay purposes.


def _script_sha256(text: str) -> str:
    """SHA-256 of a migration constant's raw text -- byte-identical to
    the existing golden-hash convention
    (`test_storage_schema_migration_006.py::_sha256`), so ledger rows
    1-6+ cross-check directly against this codebase's own golden pins."""
    return hashlib.sha256(text.encode()).hexdigest()


def _hash_schema_rows(rows: list[tuple[str, str, str, str]]) -> str:
    """SHA-256 over an already-ordered list of `(type, name, tbl_name,
    sql)` rows, joined field-then-row exactly like
    `_canonical_schema_sha256()` — factored out so
    `_canonical_schema_sha256_after()` can hash a merged row set built
    from two different connections without a second SELECT."""
    payload = "\x1e".join("\x1f".join(row) for row in rows)
    return hashlib.sha256(payload.encode()).hexdigest()


def _canonical_schema_sha256(conn: sqlite3.Connection) -> str:
    """Canonical SHA-256 over `conn`'s live `sqlite_master` rows —
    proves the live schema matches (or diverges from) a recorded
    result. `sqlite_stat*` tables and autoindexes (which already start
    with `sqlite_autoindex_`) are excluded via `NOT LIKE 'sqlite_%'`,
    so a stray `ANALYZE` can never fail attestation. GATING comparisons
    are always same-process (live vs. an in-memory replay built from
    this exact SQLite build) — a stored value is point-in-time forensic
    evidence, never a cross-build gate (design decision 2)."""
    rows = conn.execute(
        "SELECT type, name, tbl_name, COALESCE(sql, '') FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    return _hash_schema_rows(rows)


def _unreplayable_ddl_message(version: int, cause: sqlite3.Error) -> str:
    """Explain a failure while executing DDL on the isolated live copy."""
    return (
        f"migration {version}'s DDL could not be executed against an isolated copy "
        "of the live database, so the canonical schema hash it would produce cannot "
        f"be determined: {cause}. Read the chained `__cause__` before assuming "
        "whether the DDL or the scratch connection itself caused the failure."
    )


def _canonical_schema_sha256_after(conn: sqlite3.Connection, version: int, extra_ddl: str) -> str:
    """Hash the exact live schema that would result from ``extra_ddl``.

    The live database is copied into an isolated in-memory connection,
    then the pending migration is executed on that copy. This supports
    both additive objects and migrations that supersede an existing
    ``sqlite_master`` row (for example ``ALTER TABLE ... ADD COLUMN``)
    without mutating ``conn`` or guessing how SQLite will rewrite the
    owning table SQL. It also preserves any explicitly blessed live
    deviation because the source is the live database, not a clean
    migration replay.
    """
    if conn.in_transaction:
        raise UnsupportedMigrationShapeError(
            f"migration {version}'s schema result cannot be copied while the live "
            "connection has an active transaction; commit or roll it back before "
            "applying migrations"
        )
    scratch = sqlite3.connect(":memory:")
    register_sqlite_functions(scratch)
    try:
        conn.backup(scratch)
        try:
            scratch.executescript(extra_ddl)
        except sqlite3.Error as exc:
            raise UnsupportedMigrationShapeError(_unreplayable_ddl_message(version, exc)) from exc
        return _canonical_schema_sha256(scratch)
    finally:
        scratch.close()


def _quote_identifier(identifier: str) -> str:
    """Quote one SQLite identifier derived from ``sqlite_master``."""
    return '"' + identifier.replace('"', '""') + '"'


def _migration_028_sql(conn: sqlite3.Connection) -> str:
    """Build migration 028 from the guarded identities in ``conn``."""
    from rtb.storage.rowid_audit import inspect_rowid_guards, qualify_rowid_guard_sql

    identities, uncheckable = inspect_rowid_guards(conn)
    if uncheckable:
        details = ", ".join(
            f"{item.trigger} on {item.table}: {item.reason}" for item in uncheckable
        )
        raise UnsupportedMigrationShapeError(
            "migration 28 cannot derive every guarded rowid identity from the live "
            f"schema: {details}"
        )

    parts: list[str] = []
    for identity in identities:
        if identity.qualified:
            continue
        parts.append(f"DROP TRIGGER {_quote_identifier(identity.trigger)};")
        parts.append(qualify_rowid_guard_sql(identity).rstrip("; ") + ";")
    return "\n".join(parts) if parts else "SELECT 1;"


def _migration_029_sql(conn: sqlite3.Connection) -> str:
    """Build guards for every derived PK/UNIQUE identity missing in ``conn``."""
    from rtb.storage.rowid_audit import inspect_missing_guard_identities

    missing, uncheckable = inspect_missing_guard_identities(conn)
    if uncheckable:
        details = ", ".join(
            f"{item.trigger} on {item.table}: {item.reason}" for item in uncheckable
        )
        raise UnsupportedMigrationShapeError(
            "migration 29 cannot derive every guarded PK/UNIQUE identity from "
            f"the live schema: {details}"
        )

    parts: list[str] = []
    for ordinal, identity in enumerate(missing, start=1):
        table = _quote_identifier(identity.table)
        trigger = _quote_identifier(f"{identity.table}_derived_identity_{ordinal:02d}_guard")
        comparisons = " AND ".join(
            f"{_quote_identifier(column)} = NEW.{_quote_identifier(column)}"
            for column in identity.columns
        )
        if identity.kind == "primary":
            column = _quote_identifier(identity.columns[0])
            comparisons = f"(NEW.{column} > 0 AND {comparisons})"
        new_predicate = ""
        if identity.predicate is not None:
            columns = tuple(str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})"))
            projected_new = ", ".join(
                f"NEW.{_quote_identifier(column)} AS {_quote_identifier(column)}"
                for column in columns
            )
            new_predicate = (
                f"EXISTS (SELECT 1 FROM (SELECT {projected_new}) WHERE ({identity.predicate})) AND "
            )
            comparisons = f"{comparisons} AND ({identity.predicate})"
        parts.append(
            f"CREATE TRIGGER {trigger}\n"
            f"BEFORE INSERT ON {table}\n"
            f"WHEN {new_predicate}EXISTS (SELECT 1 FROM {table} WHERE {comparisons})\n"
            "BEGIN\n"
            "    SELECT RAISE(ABORT, 'guarded identity already exists');\n"
            "END;"
        )
    return "\n".join(parts) if parts else "SELECT 1;"


def _migration_sql_for_connection(conn: sqlite3.Connection, version: int, declared_sql: str) -> str:
    """Resolve a declared migration recipe against its current prefix."""
    if version == 28:
        return _migration_028_sql(conn)
    if version == 29:
        return _migration_029_sql(conn)
    return declared_sql


def _replay_migrations_1_through(
    target_version: int, *, historical_migration_063: bool = False
) -> tuple[str, ...]:
    """Replay migrations 1..`target_version` against a fresh in-memory
    database, snapshotting the canonical schema hash after EACH step.
    Returns a `target_version`-element tuple where element `i` is the
    canonical hash immediately after migration `i + 1` completes.

    The single shared traversal both `_replay_migrations_1_through_18()`
    (fixed at 18, used by migration 019's own one-shot adoption
    backfill) and `attestation._replay_canonical_hash_through()`
    (arbitrary `target_version`, used by the explicit audit entry
    point) are built on top of -- factored out (JD5, Judgment Day round
    1, `rtb-storage-attestation-pr2`) so the replay-loop logic is
    written exactly once rather than reimplemented per caller."""
    replay_conn = sqlite3.connect(":memory:")
    register_sqlite_functions(replay_conn)
    try:
        lineage: list[str] = []
        for version, sql_script in MIGRATIONS:
            if version > target_version:
                break
            if historical_migration_063 and version == 63:
                sql_script = HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS
            replay_conn.executescript(
                _migration_sql_for_connection(replay_conn, version, sql_script)
            )
            lineage.append(_canonical_schema_sha256(replay_conn))
        return tuple(lineage)
    finally:
        replay_conn.close()


def _replay_migrations_1_through_18() -> tuple[str, ...]:
    """Replay migrations 1..18 against a fresh in-memory database,
    snapshotting the canonical schema hash after EACH step. Returns an
    18-element tuple where element `i` is the canonical hash
    immediately after migration `i + 1` completes — the "per-version
    replay lineage hashes" the migration-019 adoption backfill records
    as each backfilled row's own `schema_sha256` (design decision 3).
    The LAST element (index 17, after migration 18) is the value
    compared against the live database's own `_canonical_schema_sha256`
    to decide match vs. mismatch. Delegates to `_replay_migrations_1_
    through()`, the shared traversal (JD5)."""
    return _replay_migrations_1_through(18)


def _ledger_insert_sql(
    *, version: int, script_sha256: str, schema_sha256: str, applied_at_utc: str, source: str
) -> str:
    """One `schema_migrations` INSERT statement, as literal SQL text —
    `executescript()` has no parameter-binding, and every value here is
    internally computed (a hex digest, an internally-generated UTC
    timestamp, or one of the three fixed `source` literals this module
    itself passes), never caller-supplied, so inlining is safe -- the
    same reasoning already governs the existing `PRAGMA user_version =
    {version}` literal a few lines below."""
    return (
        "INSERT INTO schema_migrations "
        "(version, script_sha256, schema_sha256, applied_at_utc, source) "
        f"VALUES ({version}, '{script_sha256}', '{schema_sha256}', "
        f"'{applied_at_utc}', '{source}');"
    )


def _migration_019_backfill_sql(
    conn: sqlite3.Connection, *, applied_at_utc: str, adopt_mismatched_schema: bool
) -> str:
    """The backfill INSERT statements for versions 1..18, run as part
    of migration 019's own script (design decision 3, "verify-then-
    adopt"). Returns "" when there is nothing to backfill (not
    reachable in practice today, since versions 1..18 always precede
    19 in `MIGRATIONS`, but kept explicit rather than assumed).

    MATCH (the live database's canonical schema hash equals the
    in-memory replay of 1..18): every row 1..18 is backfilled
    `source='backfilled'`, using the current codebase's own
    `script_sha256` per version and the replay's own per-version
    lineage `schema_sha256` -- this proves schema EQUIVALENCE at
    adoption time, and nothing about execution history (bootstrap
    honesty; see the top module docstring's "Migration 019" paragraph).

    MISMATCH and `adopt_mismatched_schema=False`: raises
    `SchemaAttestationMismatchError` BEFORE building a single backfill
    INSERT string -- zero mutation, mirrors `SchemaDowngradeError`'s
    own no-mutation-before-raise discipline.

    MISMATCH and `adopt_mismatched_schema=True` (the bless override):
    rows 1..17 are backfilled exactly as in the match case; row 18 is
    recorded `source='blessed'` with the OBSERVED live canonical hash
    (not the replay hash that would have been used on the match path)
    -- an operator-acknowledged, permanently visible record of the
    actual drift, never a false claim of equivalence.
    """
    lineage_hashes = _replay_migrations_1_through_18()
    live_hash_v18 = _canonical_schema_sha256(conn)

    if live_hash_v18 == lineage_hashes[-1]:
        return "\n".join(
            _ledger_insert_sql(
                version=version,
                script_sha256=_script_sha256(sql_script),
                schema_sha256=lineage_hashes[i],
                applied_at_utc=applied_at_utc,
                source="backfilled",
            )
            for i, (version, sql_script) in enumerate(MIGRATIONS[:18])
        )

    if not adopt_mismatched_schema:
        raise SchemaAttestationMismatchError(
            f"live schema canonical hash ({live_hash_v18}) does not match the "
            f"in-memory replay of migrations 1..18 ({lineage_hashes[-1]}); refusing to "
            "adopt this pre-existing v18 database without explicit "
            "apply_migrations(conn, adopt_mismatched_schema=True) -- no ledger row, "
            "no DDL, and no PRAGMA user_version change have been issued "
            "(audit finding R2-C7)"
        )

    rows = [
        _ledger_insert_sql(
            version=version,
            script_sha256=_script_sha256(sql_script),
            schema_sha256=lineage_hashes[i],
            applied_at_utc=applied_at_utc,
            source="backfilled",
        )
        for i, (version, sql_script) in enumerate(MIGRATIONS[:17])
    ]
    version_18, script_18 = MIGRATIONS[17]
    rows.append(
        _ledger_insert_sql(
            version=version_18,
            script_sha256=_script_sha256(script_18),
            schema_sha256=live_hash_v18,
            applied_at_utc=applied_at_utc,
            source="blessed",
        )
    )
    return "\n".join(rows)


def _build_ledgered_migration_script(
    conn: sqlite3.Connection,
    version: int,
    sql_script: str,
    *,
    adopt_mismatched_schema: bool,
    resolved_sql: str | None = None,
) -> str:
    """Build the atomic script for a migration version >= 19: its own
    DDL, its own `schema_migrations` INSERT (`source='executed'`), and
    (version 19 ONLY) the one-shot 1..18 adoption backfill -- all
    inside a single `BEGIN IMMEDIATE...COMMIT` unit, so the ledger
    row(s) and the DDL commit or roll back together (spec
    `storage-transactions`, requirement "Migrations Apply Atomically").
    Versions above 19 do not exist in `MIGRATIONS` yet, but the ledger
    INSERT is appended generically for any version >= 19, not
    special-cased to 19, per that same requirement's forward scope."""
    applied_at_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    backfill_sql = ""
    if version == 19:
        # May raise SchemaAttestationMismatchError -- deliberately the
        # FIRST thing this function does after computing the timestamp,
        # before any other SQL text (including this version's own
        # ledger INSERT) is constructed.
        backfill_sql = _migration_019_backfill_sql(
            conn, applied_at_utc=applied_at_utc, adopt_mismatched_schema=adopt_mismatched_schema
        )

    migration_sql = sql_script if resolved_sql is None else resolved_sql
    own_insert = _ledger_insert_sql(
        version=version,
        script_sha256=_script_sha256(sql_script),
        schema_sha256=_canonical_schema_sha256_after(conn, version, migration_sql),
        applied_at_utc=applied_at_utc,
        source="executed",
    )

    parts = ["BEGIN IMMEDIATE;", migration_sql]
    if backfill_sql:
        parts.append(backfill_sql)
    parts.append(own_insert)
    parts.append(f"PRAGMA user_version = {version};")
    parts.append("COMMIT;")
    return "\n".join(parts)


def _prepared_migration_statements(conn: sqlite3.Connection, version: int) -> tuple[str, ...]:
    """Prepare one pending migration for an already-owned transaction.

    Offline legacy-job recovery must acquire an EXCLUSIVE transaction before
    it revalidates its evidence, then keep that same transaction through the
    v32 DDL and recovery writes.  ``executescript`` cannot do that because it
    commits any caller-owned transaction first.  This helper builds the exact
    ledgered migration and returns its statements without the normal outer
    BEGIN/COMMIT, allowing that narrow composition root to preserve one lock
    boundary.  It is intentionally private and accepts exactly the next
    migration.
    """
    current = current_version(conn)
    if version != current + 1:
        raise ValueError(f"migration {version} is not the next version after {current}")
    try:
        sql_script = dict(MIGRATIONS)[version]
    except KeyError as error:
        raise UnknownSchemaVersionError(f"unknown migration version {version}") from error
    resolved_sql = _migration_sql_for_connection(conn, version, sql_script)
    script = _build_ledgered_migration_script(
        conn,
        version,
        sql_script,
        adopt_mismatched_schema=False,
        resolved_sql=resolved_sql,
    )
    statements: list[str] = []
    pending = ""
    for line in script.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            statements.append(pending.strip())
            pending = ""
    if pending.strip() or not statements:
        raise RuntimeError(f"migration {version} did not parse into complete statements")
    if statements[0].upper() != "BEGIN IMMEDIATE;" or statements[-1].upper() != "COMMIT;":
        raise RuntimeError(f"migration {version} has an unexpected transaction envelope")
    return tuple(statements[1:-1])


def _validate_migration_067_preflight(conn: sqlite3.Connection) -> bool:
    """Validate the locked v66 predecessor; return its historical-063 status."""
    rows = conn.execute(
        "SELECT version,script_sha256,schema_sha256,source FROM schema_migrations ORDER BY version"
    ).fetchall()
    if [row[0] for row in rows] != list(range(1, 67)):
        raise MigrationLedgerMismatchError("migration 067 requires a complete v66 attestation ledger")
    blessed = any(row[3] == "blessed" for row in rows)
    canonical = _replay_migrations_1_through(66)
    historical = _replay_migrations_1_through(66, historical_migration_063=True)
    row63 = rows[62]
    historical_63 = row63[1] == _script_sha256(HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS) and row63[3] == "executed"
    canonical_63 = row63[1] == _script_sha256(_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS) and row63[3] == "executed"
    if not (historical_63 or canonical_63):
        raise MigrationLedgerMismatchError("migration 067 refuses a non-canonical migration-063 ledger tuple")
    lineage = historical if historical_63 else canonical
    for version, script_hash, schema_hash, source in rows:
        script = HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS if historical_63 and version == 63 else dict(MIGRATIONS)[version]
        expected_source = "backfilled" if version < 19 else "executed"
        if version == 18 and blessed:
            expected_source = "blessed"
        if script_hash != _script_sha256(script) or source != expected_source:
            raise MigrationLedgerMismatchError("migration 067 refuses a non-attested v66 ledger")
        if not blessed and schema_hash != lineage[version - 1]:
            raise MigrationLedgerMismatchError("migration 067 refuses a non-attested v66 ledger")
    live_hash = _canonical_schema_sha256(conn)
    expected_hash = rows[-1][2] if blessed else lineage[-1]
    if live_hash != expected_hash:
        raise MigrationLedgerMismatchError("migration 067 refuses a v66 schema outside its attested lineage")
    return historical_63


def _apply_migration_067(conn: sqlite3.Connection) -> int:
    """Lock, attest, and canonicalize v67 without executescript's implicit commit."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        version = current_version(conn)
        if version == 67:
            conn.execute("COMMIT")
            return version
        if version != 66:
            raise MigrationLedgerMismatchError("migration 067 requires a v66 predecessor")
        _validate_migration_067_preflight(conn)
        drop_sql, create_sql = _MIGRATION_067_CANONICALIZE_FUNNEL_CALIBRATION_TRIGGER.strip().split(";\n", 1)
        conn.execute(drop_sql)
        conn.execute(create_sql)
        conn.execute(
            "INSERT INTO schema_migrations (version,script_sha256,schema_sha256,applied_at_utc,source) VALUES (?,?,?,?,?)",
            (67, _script_sha256(_MIGRATION_067_CANONICALIZE_FUNNEL_CALIBRATION_TRIGGER), _canonical_schema_sha256(conn), datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "executed"),
        )
        conn.execute("PRAGMA user_version = 67")
        conn.execute("COMMIT")
        return 67
    except BaseException:
        conn.rollback()
        raise


def apply_migrations(
    conn: sqlite3.Connection,
    *,
    target_version: int | None = None,
    adopt_mismatched_schema: bool = False,
) -> int:
    """Apply every pending migration up to `target_version` (default:
    `latest_version()`), in increasing version order.

    Returns the resulting `PRAGMA user_version`. A no-op (returns the
    current version unchanged) when the database is already at
    `target_version`.

    Raises `SchemaDowngradeError` — WITHOUT executing any SQL that
    could mutate the database — when `target_version` is lower than
    the database's current `PRAGMA user_version` (spec
    `strategy-persistence`, scenario "downgrade attempt raises explicit
    error, no mutation"). Raises `UnknownSchemaVersionError` when
    `target_version` is higher than `latest_version()`.

    `adopt_mismatched_schema` (change `rtb-storage-migration-
    attestation`, audit finding R2-C7; keyword-only, default `False`)
    governs migration 019's one-shot verify-then-adopt of a
    pre-existing `PRAGMA user_version` 18 database (design decision 3).
    When 019 is pending, it replays migrations 1..18 in memory and
    compares the replay's canonical schema hash against the live
    database's own canonical schema hash BEFORE constructing any
    adoption SQL. On a match, rows 1..18 are backfilled
    `source='backfilled'` and 019 proceeds. On a mismatch: with
    `adopt_mismatched_schema=False` (the default), `Schema
    AttestationMismatchError` is raised with ZERO mutation — `PRAGMA
    user_version` stays at 18, the `schema_migrations` table is never
    created, no other table is touched. With
    `adopt_mismatched_schema=True`, the mismatch is recorded instead of
    refused: rows 1..17 are backfilled as above, and row 18 is recorded
    `source='blessed'` carrying the OBSERVED live schema hash — a
    permanent, visible record of the drift, never a false claim of
    equivalence. This is a DELIBERATE one-shot operator override, an
    API keyword argument rather than an environment variable (design
    decision 3: an env var is ambient, process-wide, and invisible to
    review) — `db.connect()` deliberately does NOT expose this
    parameter; the override runbook is a raw `sqlite3.connect(...)` +
    `apply_migrations(conn, adopt_mismatched_schema=True)` call, a
    deliberate, reviewable, one-time action. A fresh (brand-new)
    database takes the IDENTICAL adoption code path — the replay
    trivially matches what this same call just applied, so there is no
    separate "fresh" case (rows 1..18 are still recorded
    `source='backfilled'`, never `'executed'`, even though this same
    process executed them moments earlier — see the top module
    docstring's "Migration 019" paragraph on bootstrap honesty).

    Concurrent cold-start migration race (Judgment Day forensic R1 fix,
    change `phase-3-jd-r1-integrity`): if a single migration's own
    `executescript()` fails, the version is re-checked before deciding
    whether that failure is genuine — a CONCURRENT process that already
    committed this exact migration (or a later one) in the interim
    makes this call a no-op for the affected migration(s) rather than
    an error; see the loop body's own comment for the exact reasoning.
    """
    register_sqlite_functions(conn)
    current = current_version(conn)
    target = latest_version() if target_version is None else target_version

    if target > latest_version():
        raise UnknownSchemaVersionError(
            f"target_version {target} is newer than the latest known migration "
            f"({latest_version()}); this codebase cannot reach it"
        )
    if target < current:
        raise SchemaDowngradeError(
            f"refusing to downgrade schema from version {current} to {target}"
        )
    if target == current:
        return current

    for version, sql_script in MIGRATIONS:
        if current < version <= target:
            if version == 67:
                try:
                    _apply_migration_067(conn)
                except Exception:
                    conn.rollback()
                    if current_version(conn) < 67:
                        raise
                continue
            # `executescript()` bypasses the connection's own transaction
            # management entirely — it runs the raw SQL text as-is, so
            # under `isolation_level=None` (true autocommit,
            # `phase-4b-resilience-hardening` WU-1) each statement in the
            # script would otherwise commit individually, one at a time.
            # Transaction control MUST therefore live inside the script
            # text itself: `BEGIN IMMEDIATE` up front, the migration's own
            # DDL, the `PRAGMA user_version` bump (transactional along
            # with the DDL — both are part of the database header/schema
            # and are rolled back together on failure), then `COMMIT` —
            # spec `storage-transactions`, requirement "Migrations apply
            # atomically". A failure partway through leaves an explicit
            # open transaction on `conn`; `conn.rollback()` restores both
            # the schema AND `user_version` to their pre-migration state
            # before the exception propagates, so a partial migration
            # never leaves a half-applied schema or a stale-but-advanced
            # version number behind (`db.connect()` closes the connection
            # on top of this, per its own docstring).
            #
            # From version 19 onward (change
            # `rtb-storage-migration-attestation`, R2-C7), the script
            # additionally carries the migration's own `schema_migrations`
            # ledger INSERT -- and, for 019 specifically, the one-shot
            # 1..18 adoption backfill -- inside this SAME transaction; see
            # `_build_ledgered_migration_script()`.
            try:
                # Script CONSTRUCTION lives INSIDE this `try`, not above
                # it (R2-C7, PR1b task 5.1). From version 19 onward,
                # building the script is not a pure string operation: it
                # reads the LIVE schema to compute the adoption
                # comparison, and it can raise
                # `SchemaAttestationMismatchError` on its own. A
                # concurrent writer that commits 019 in the window
                # between this loop's `current_version()` read above and
                # this construction leaves the live schema already
                # containing `schema_migrations` -- which a clean 1..18
                # replay does not -- so the comparison mismatches
                # SPURIOUSLY and the loser used to raise an attestation
                # failure instead of no-oping, the exact race the R1 fix
                # below exists to absorb. Constructing inside the `try`
                # routes that spurious mismatch into the SAME re-check
                # rather than adding a second, parallel race guard. A
                # GENUINE mismatch is unaffected: with no concurrent
                # writer the re-check finds `user_version` still
                # unadvanced and re-raises, so the zero-mutation refusal
                # contract holds exactly as documented.
                resolved_sql = _migration_sql_for_connection(conn, version, sql_script)
                if version >= 19:
                    script = _build_ledgered_migration_script(
                        conn,
                        version,
                        sql_script,
                        adopt_mismatched_schema=adopt_mismatched_schema,
                        resolved_sql=resolved_sql,
                    )
                else:
                    script = (
                        f"BEGIN IMMEDIATE;\n{resolved_sql}\n"
                        f"PRAGMA user_version = {version};\nCOMMIT;"
                    )
                conn.executescript(script)
            except Exception:
                conn.rollback()
                # Judgment Day forensic R1 fix (change
                # `phase-3-jd-r1-integrity`): two fresh processes can
                # both read `user_version = 0` and both attempt this
                # SAME migration -- the loser's `executescript()` fails
                # (e.g. "table ... already exists") purely because a
                # CONCURRENT writer already committed it in the window
                # between our own `current_version()` read above and
                # this attempt, not because of a genuine failure.
                # Re-read the version now: if it has advanced to at
                # least THIS migration's own `version` (or further —
                # the concurrent writer may have kept going), a
                # concurrent writer already applied it; no-op this
                # migration instead of raising, and update the local
                # `current` so any LATER migration in this same loop
                # that the concurrent writer also already applied is
                # skipped too, rather than re-attempted. Only re-raise
                # when the version did NOT advance — a genuine failure,
                # not a race.
                #
                # From version 19 onward, `schema_migrations.version`
                # (an INTEGER PRIMARY KEY) is an ADDITIONAL structural
                # double-apply lock on top of this same re-check: even
                # if a race loser's DDL somehow raced past the table
                # check, its own ledger INSERT for an already-committed
                # version would abort on the PK, so a race loser can
                # never produce a duplicate or missing ledger row.
                current = current_version(conn)
                if current >= version:
                    continue
                raise
    # Return the ACTUAL on-disk `user_version` (Judgment Day forensic R2
    # fix): on the concurrent-writer no-op path above the database may have
    # advanced to (or beyond) `target`, so reporting the real version keeps
    # the documented "Returns the resulting PRAGMA user_version" contract
    # exact rather than understating it with a bare `target`.
    return current_version(conn)
