# Archive Report — Storage Migration Attestation

- **status:** archived
- **change:** `rtb-storage-migration-attestation`
- **archived:** 2026-07-27
- **method:** delta specs merged into `openspec/specs/`, then the change folder
  moved to `openspec/changes/archive/`. The `specs/` delta folder is retained
  here as the historical record, per this repository's archive convention.

## Completion evidence

- `tasks.md`: **38 ticked, 0 open.**
- Implementation is on `main`: `f6bf904c` (migration 019 ledger), `974e09f5`
  (adversarial tests + the 019 race they found), `716d2f49`
  (`verify_migration_attestation`), `5791696a` (Judgment Day round 1 fix —
  blessed-genesis verdict scoped to the recorded deviation), `8ed052ae`
  (Judgment Day round 2 — typed errors on tampered-ledger paths, 019 pinned).
- Judgment Day returned **APPROVED** after two bounded fix rounds.
- Full backend suite re-run at archive time in a clean worktree at
  `origin/main`: **3390 passed, 7 deselected** (run with the
  `--ignore=backend/tests/test_mcp_server.py` documented in `CLAUDE.md`; the
  sibling MCP archive report cites 3415/8 from a run that included that file —
  same tree, different collection scope).

## Delta specs merged

| Delta | Destination | Kind |
|---|---|---|
| `specs/storage-migration-attestation/spec.md` | `openspec/specs/storage-migration-attestation/spec.md` | NEW capability |
| `specs/storage-transactions/spec.md` | `openspec/specs/storage-transactions/spec.md` | MODIFIED requirement "Migrations Apply Atomically" |

The `storage-transactions` modification is a strict superset of the requirement
it replaces: both prior scenarios are preserved word-for-word, the existing
DDL + `user_version` guarantee is preserved verbatim, and the change only adds
the migration-019+ ledger row to the same atomic unit plus two new scenarios.
The other five requirements in that file are untouched.

## Corrections applied during the merge — READ THIS

The merged text is **not byte-identical** to the delta. Three factual claims in
the delta did not match the code that actually shipped and were corrected before
becoming permanent requirements, plus one cosmetic heading normalization — four
items in all. The delta files in this folder are left verbatim as the historical
record; the divergence is recorded here.

1. **Column name `applied_at` -> `applied_at_utc`.** The shipped column is
   `applied_at_utc` (`backend/src/rtb/storage/schema.py:1963`; INSERT at
   `:2293`). The delta and `proposal.md:12` carried the stale name, while this
   change's own `design.md:18` and `tasks.md:39` already said `applied_at_utc`.
   Merging as written would have enshrined a column that does not exist.

2. **"Both MUST be computed in-process from an in-memory replay of
   `MIGRATIONS`."** False for `script_sha256`, which involves no replay at all —
   it is a direct hash of the constant script text (`schema.py:2406` -> `:2032`).
   Imprecise for `schema_sha256` on rows >= 19, which merges the LIVE
   `sqlite_master` rows with the migration's own new objects
   (`schema.py:2184-2238`), precisely so an adopted/blessed deviation is carried
   forward instead of being discarded by a clean replay. Only the backfilled
   rows 1..18 use a pure replay lineage (`schema.py:2241-2264`, `:2328`). The
   requirement now states each derivation separately. The "never from runtime
   golden constants" half was correct and is preserved.

3. **CHECK constraint mis-attribution.** The delta credited
   `CHECK ((source = 'executed') = (version >= 19))` with admitting "no fourth
   enum value". It does not — the enum domain is fixed by a separate constraint,
   `CHECK (source IN ('executed','backfilled','blessed'))`
   (`schema.py:1964`). The `(source='executed') = (version >= 19)` CHECK
   (`schema.py:1965`, verbatim as specified) pins WHICH version may claim
   `'executed'`. The requirement now names both constraints and what each one
   actually does.

4. **Heading case.** The delta's H1 was
   `# storage-migration-attestation Specification`; the merged file uses
   `# Storage Migration Attestation Specification`, matching the Title Case
   convention every other file in `openspec/specs/` follows. Cosmetic only — no
   requirement or scenario text is affected.

## Corrections applied after the 4R review (round 1)

The merged text was reviewed by the four 4R lenses under lineage
`review-91fda32f2d7d3ab4` (native risk classification: high; 0 CRITICAL). Three
lenses independently converged on the same defect, and two further fixes
followed. All three are fidelity corrections — the registry text now matches
behavior the change had already decided and shipped:

5. **The `'verified'` / `'verified-blessed-genesis'` verdict boundary was
   wrong.** The delta said the blessed verdict applies when the live hash equals
   the recorded expectation "even though it necessarily differs from a clean
   replay". It does not necessarily differ: the shipped predicate is
   `live_hash in (recorded_schema_sha256_v19, replay_hash)`
   (`backend/src/rtb/storage/attestation.py:297`), and the code is explicit that
   "a blessed database is never reported as plain `'verified'` even when it
   happens to match the clean replay" (`attestation.py:268-271`). As written,
   the `'verified'` definition textually covered a blessed database that matches
   the replay — the exact conflation the requirement's own scenario forbids. Both
   verdict definitions were rewritten to state the blessed-row precondition and
   the EITHER/OR hash rule.

6. **The adoption override was used but never defined.** `Verify-Then-Adopt`
   stated an unconditional fail-closed, while a later scenario in the same file
   presumed `apply_migrations(conn, adopt_mismatched_schema=True)` and a
   `source='blessed'` row that no merged requirement defined. The shipped
   behavior is at `schema.py:2343-2351` (raise by default) and `:2353-2373`
   (opt-in: rows 1..17 backfilled, row 18 carries the LIVE hash as
   `source='blessed'`). The requirement now names the opt-in as the sole escape,
   the fail-closed scenario is qualified accordingly, and a scenario for the
   adoption path was added.

7. **Residual over-claim in correction 2.** The rewritten hash paragraph still
   opened with "Both hashes MUST be derived in-process from this codebase's own
   `MIGRATIONS` constants", which remains over-broad for `schema_sha256` on rows
   >= 19 (its input includes live `sqlite_master` state). Reworded to "computed
   in-process at migration time".

## Corrections applied after the 4R review (round 2)

Round 2 re-ran all four lenses against the round-1 result under lineage
`review-3336c9ae7b240269` (native risk classification: high). `review-risk`
returned zero findings; the round-1 fixes were confirmed correct against the
shipped code. One further defect was found, and it had survived BOTH the delta
and round 1:

8. **`(source='executed') = (version >= 19)` is a biconditional, not a pin on
   19.** The requirement claimed the CHECK "structurally PINS version 19 as the
   one and only version ever permitted to claim `'executed'`". It does not: for
   any version N >= 19 the left side must be TRUE, so migration 020 and every
   later one are REQUIRED to record `'executed'`. As written the sentence also
   contradicted this same file's requirement that "every migration from 019
   onward MUST insert exactly one ledger row". What the constraint actually does
   is draw a FLOOR — nothing below 19 may ever claim `'executed'`, and
   everything from 19 up must. Rewritten accordingly. The requirement's own
   scenario ("refuses `source='executed'` for any row with `version < 19`") was
   already correct and is unchanged.

## Escalated — a code comment carries the same error, and was NOT touched

The false "one and only version" phrasing did not originate in the delta. It is
copied from the source comment above the DDL at
`backend/src/rtb/storage/schema.py:1952-1954`, which says the CHECK "PINS version
19, structurally, as the one and only version ever permitted to claim
`'executed'`". That comment is wrong for exactly the reason above — though its
very next sentence ("No version below 19 can ever carry that claim") is right.

It was deliberately left alone, for a reason that matters more than the wording:
those `--` comment lines sit INSIDE the
`_MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER` script constant, which opens at
`schema.py:1929` and closes at `:1981`. Editing them changes the script text,
therefore `script_sha256`, therefore migration 019's golden pin AND the ledger
row of every database that has already adopted it. Correcting that comment is a
migration-integrity operation, not a docs edit. It needs its own change.

### RESOLVED, 2026-07-27, same day — change `rtb-storage-migration-comment-accuracy`

This escalation is closed. The deciding evidence was something this report did
not check when it was written: **as far as this repository can attest, no
durable database carrying a version-19 ledger row exists.** `db.connect()`
defaults to `":memory:"`, and no `.db`/`.sqlite` file is tracked in the
repository or present on this machine's working tree.

State that as the scoped inference it is, not as a flat fact. The repository
CANNOT prove the negative: `rtb.api.__main__._init_db()` exists precisely to
create and migrate a real file-backed database at an operator-supplied `--db`
path (`backend/src/rtb/api/__main__.py:197-271`), and such a file would live
outside version control. The judgement made here is that no such database is
believed to exist yet, given that the program's real-terminal E2E paths remain
gated and unexecuted per `docs/ROADMAP.md`. If one DOES exist somewhere, it will
fail `verify_migration_attestation()` after this change, with no repair path —
and that failure is the ledger working correctly, not a bug.

On that scoped basis the rotation was free at this moment, and deferring it was
strictly more expensive than doing it.

The comment was corrected and the golden pin rotated from
`b7410971…` to `741096a8…`. The pin behaved exactly as its own docstring
promised: it caught the comment-only edit rather than letting it pass silently.
The rotation is documented at the pin itself, including the previous value, so
it is auditable rather than merely asserted.

The window is now closed. Once real research databases exist, an edit to any
migration constant — comment or not — becomes unrepairable for them: ledger rows
are write-once by trigger, and a script-hash mismatch has no
`adopt_mismatched_schema` equivalent. `verify_migration_attestation()` would
raise for those databases permanently.

## Known gaps — NOT fixed here, deliberately

These were found during archive verification. They are out of this archival's
scope because closing them means adding requirements the change never decided,
and they are recorded rather than silently dropped.

1. **A structural guarantee is described but not required.** After round-1
   fix 6 the registry now states that the blessed row is the version-18 row, but
   it still does not require the DDL constraint that ENFORCES that —
   `CHECK (source <> 'blessed' OR version = 18)` (`schema.py:1968`), real and
   tested at `test_storage_schema_migration_019.py:586-595`. The distinction
   matters to this project: elsewhere the same spec deliberately treats a CHECK
   as the honest, structural form of a claim rather than a documented intention.
   Requiring it is a spec decision the change never made, so it is recorded here
   rather than added.

2. **One requirement is code-supported but untested.** "Script hash detects a
   revision mismatch" is implemented (`attestation.py:237-247`) but no test
   induces that mismatch — every `script_sha256` assertion in the suite is a
   golden pin or a read-back equality. Worth a follow-up test.

3. **One scenario understates the shipped evidence.** "Golden-hash tests
   pinning migrations 001-006 and the structural checks covering 007-018" is
   incomplete: 007-018 and 019 are all golden-hash pinned too
   (`test_storage_schema_migration_019.py:1100-1118`, `:1148-1156`). Left as
   written because strengthening it changes what the requirement demands.

## Related open item

This change is unrelated to the two ESCALATED points recorded in `CLAUDE.md`
under `rtb-flow-condition-scale-declaration`; that change remains active and
unarchived by design, pending a maintainer decision on the flat indicator
ceiling and the `REFUTED -> VERIFIED` monotonicity question.
