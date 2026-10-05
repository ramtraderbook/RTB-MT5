# The after-reopen proof: two tiers, one observation

Four test surfaces are pinned to ONE real after-reopen capture: a real three-role funnel
drive (fake external MT5 only) whose temporary database is closed and **reopened** before
the real HTTP surface answers. Nothing here is invented, hand-built or re-measured.

| | Tier 1 — committed core | Tier 2 — committed runner |
|---|---|---|
| Artifact | `u4b-reopen-proof-core.json` in this directory | a complete capture the runner writes in its own directory |
| Producer | extracted from a real capture by `scripts/reopen_proof_fixture.py` | `scripts/reopen_proof_run.py` runs the producer itself |
| Coverage | 162 of 169 labels pass, **7 skip**, on the **offline path only** (they read a section the core does not carry) | all 169 proof labels run, **0 skips** — and `npm test` now executes them |
| Command | `RTB_U4B_REOPEN_PROOF_CORE=<this file> npx vitest run <suites>` | `npm test` (vitest global setup), or `./.venv/Scripts/python.exe scripts/reopen_proof_run.py` directly |
| Reproducible from the repo | yes | yes — one command, one owned directory |
| Committed size | 1,223,467 B | nothing is committed (14,422,001 B capture stays in the run directory) |

**Tier 1 is not equivalent to tier 2, and nothing here claims it is.** The committed core
is a strict subset: three multi-megabyte sections and every machine-local absolute path are
not carried, so seven labels cannot run from it. **Those seven are required checks, and the
normal gate no longer lets them pass quietly:** `npm test` provisions a complete capture
through the committed producer step and runs all of them, and a missing section in gate mode
is a REFUSAL, never a skip. Tier 1 survives only as the explicit offline path — you ask for
it by naming the core fixture — and there the skips carry their own reason.

The one cost of a fail-closed guard is worth stating: a **filtered** vitest invocation
(one file, or `-t`) in gate mode exits non-zero, because a subset cannot prove that all
seven required labels ran. Its message names the labels that were not scheduled and tells
you to run the subset with `RTB_U4B_REOPEN_PROOF` or `RTB_U4B_REOPEN_PROOF_CORE` set.

## Tier 1 — the committed core

`u4b-reopen-proof-core.json` is a strict **subset** of one real after-reopen capture, at the
two levels the consumers read (the artifact root and `capture`), and it is generated — never
hand-edited. Nothing in it was produced by this repository: every byte came back from that
one drive.

### What it pins

| Pinned | Not pinned (only tier 2 covers these) |
|---|---|
| The three roles' retained entries: identities, contract versions, declared context, digests, groups, 19-field summaries and metric rows | The per-role saved report artifacts (`capture.pages`) |
| The published `role_snapshots`, `storage_projections` and `narrative_snapshots` of one real drive, and their agreement with each other | The published narrative BLOCKS (`capture.narrative_blocks`) |
| The real measured zero and the real unavailable value, with their own bases | The other AC21 populations (`capture.lifecycle_cases`: `partial_exit`, `open_at_end`, `ambiguous`, `zero_completed`) |
| The absence shape of a legacy candidate (`absent_case`) | Every machine-local `evidence_locator`, and anything the capture never measured: no approval, no OOS spend, no gate verdict |

### The seven required labels tier 1 cannot run

Derived by the extractor from the consumers' own reads (`--from` prints this list), not kept
beside it — the gate's guard derives the same list, so a label added to a consumer is
required by the guard without editing a second place:

| Section | Labels refused in gate mode, skipped on the offline path |
|---|---|
| `capture.pages` | backtest `renders the genuinely captured chain's own entries`; backtest `never reads an absence as a zero, and keeps a measured zero a zero` |
| `capture.narrative_blocks` | final-results `renders each captured role's real narrative block from its own payload`; final-results `keeps every captured role's narrative block free of a sibling's evidence` |
| `capture.lifecycle_cases` | backtest `renders each captured AC21 population with its own visible counts`; final-results `renders each captured AC21 population from its own endpoint output`; React `renders each captured AC21 population with its visible counts` |

On the offline path each skip carries the reason `the committed core fixture omits
capture.<section>; that section is only in the complete capture. Run it with:
./.venv/Scripts/python.exe scripts/reopen_proof_run.py`. In **gate mode the same absence
refuses** — `the gate's capture omits capture.<section>, which this label requires … A skip
on this path is never the answer.` Being new does not make a required check optional, and a
skip is never an acceptable substitute for running it: the gate runs all seven, and the
teardown re-reads the machine-readable report and fails the invocation unless every one of
them was present and passed.

Note which labels this leaves: on the two report pages, EVERY captured-entry label reads
one of the excluded sections, so the dropped evidence locator is never observed by a tier-1
assertion. Tier 2 renders those cells and asserts against them.

### How the core is generated

```powershell
./.venv/Scripts/python.exe scripts/reopen_proof_run.py --backend-only   # produce a complete capture
./.venv/Scripts/python.exe scripts/reopen_proof_fixture.py `
  --from "<run-directory>/u4b-reopen-proof.json" `
  --to   backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json
```

Two rules drop anything, and both print what they dropped:

1. **Three referenced sections** — `lifecycle_cases`, `narrative_blocks`, `pages` — because
   together they are most of the capture. For the capture read here they measured 5,542,301 B,
   244,900 B and 1,777,082 B (7,564,283 B of a 14,422,001 B capture).
2. **Absolute-path values** — a string naming this machine, by the extractor's own detector:
   a Windows drive root (`C:\` or `C:/`), a UNC root (`\\server`) or a POSIX root. A value
   under a key a consumer reads is REFUSED rather than dropped, so a locator that becomes
   load-bearing is reported instead of silently removed; a bare list element has no key to
   check and is dropped unconditionally, reported as a list element. The committed
   extraction dropped **9**, all of them `evidence_locator`, listed by JSON path in the run
   output:

   ```
   capture.narrative_snapshots.{final_oos,initial_is,selected_is}.evidence.evidence_locator
   capture.role_snapshots.roles[0..2].snapshot.evidence.evidence_locator
   capture.storage_projections.{final_oos,initial_is,selected_is}.evidence.evidence_locator
   ```

   No consumer reads any of them: `derive_references()` is the authority, and a REFERENCED
   key holding an absolute path is a refusal, never a drop — so a locator that becomes
   load-bearing is reported instead of silently removed. Dropping an unreferenced field is a
   projection; editing the bytes by hand would be a fabricated observation.

The key set itself is derived by parsing the three consumers (their loader, their bindings to
the artifact, and every `<binding>.<key>` read), so a key added upstream enters the fixture
instead of being forgotten here. Serialisation is fixed (`sort_keys=True`, one-space indent,
LF, one trailing newline): re-running over one capture reproduces one byte-stable file.

## Tier 2 — the committed runner

```powershell
./.venv/Scripts/python.exe scripts/reopen_proof_run.py
./.venv/Scripts/python.exe scripts/reopen_proof_run.py --out <fresh-directory>
./.venv/Scripts/python.exe scripts/reopen_proof_run.py --backend-only
./.venv/Scripts/python.exe scripts/reopen_proof_run.py --dry-run
```

One invocation, in this order:

1. creates ONE owned directory (`--out`, else a fixed run directory under
   `RTB_REOPEN_PROOF_OUT`, else `.rtb-oos-visual-check/reopen-proof-run`),
2. runs the producer with `RTB_U4B_REOPEN_PROOF` pointed at that directory, so the complete
   capture is **written there**,
3. proves the artifact is COMPLETE — every key the consumers read, all three heavy sections
   present and non-empty — reusing the extractor's own derivation instead of restating it,
4. runs the three frontend suites against that artifact, and **fails** if any label reports
   skipped, printing each subprocess's real exit code and a per-suite summary.

The same step is what the normal gate calls: `npm test` runs
`scripts/reopen_proof_run.py --gate-capture`, which produces ONE complete capture per
vitest invocation into the owned gate directory, **reuses** an existing complete capture
whose input digest still matches (so one `npm test` never pays the producer twice), and
verifies completeness by the extractor's own derivation rather than a restated list. A
stale capture is moved aside under a `.stale-<stamp>` name, never deleted.

**What `--gate-capture` writes, and where.** ONE owned directory, and it runs no suite: the
capture, `gate-producer.log`, `gate-stamp.json`, `tmp/` — plus, during the suite run that
follows, the vitest JSON report the guard reads. That directory is `--out`, else
`RTB_U4B_GATE_DIR` (the same variable the vitest setup honours), else
`.rtb-oos-visual-check/delivery-commits-01/gate-capture-01/`, and every one of those is an
explicit absolute path inside the checkout, refused before anything is launched if it is not.
The **report is invocation-scoped**: the setup names `vitest-report-<uuid>.json` before the run
starts and the config's JSON reporter writes to that same value in the same process, so the
guard can only read the report THIS invocation produced — a caller-declared report path that
already holds a file is refused, and nothing is ever deleted. The gate prints its own record as
machine lines: `RTB-GATE-REPORT=<path>`, `RTB-GATE-PRODUCER-CALLS=<n>` (at most one producer
step per invocation, asserted) and `RTB-GATE-LABEL-STATUS=<json>` naming every required label
with the status the report observed.

**Gate mode is decided BEFORE the offline path, and the combination is a refusal.**
`RTB_U4B_REOPEN_PROOF_GATE=1` together with `RTB_U4B_REOPEN_PROOF_CORE` fails closed and names
the three sections the committed core cannot carry, instead of letting the consumers refuse
those labels while the completeness guard — which needs a report from a run that executed them —
never guards anything. The mode table itself is committed and checked on every invocation (six
fabricated environments, printed as `RTB-GATE-CONTROL-MODE-TABLE=`), so the ordering property is
exercised rather than trusted.

Measured in the gate run of the fix round (`npm test`, 57 test files, **1054 passed, 0 skipped**,
exit 0, 101s; one producer call, 7 required labels reported `passed`, a 14,422,117 B capture):
`backtest: 90 passed, 0 failed, 0 skipped`; `final-results: 60 passed, 0 failed, 0 skipped`;
`role-snapshot: 19 passed, 0 failed, 0 skipped` — 169 labels, 0 skips. The counts move when a
consumer gains a label; re-collect rather than quoting this row.

Properties, stated exactly:

* **Deterministic entry point.** Same invocation, same paths. In an ordinary RUN the artifact
  path is fixed, and because the producer creates it exclusively, the runner REFUSES (exit 2,
  naming the file) rather than overwriting an artifact that is already there — a second run wants
  `--out <fresh-directory>`. `--gate-capture` is the deliberate exception, because the gate runs
  on every `npm test`: it verifies and REUSES a capture whose stamp still matches, and moves a
  stale one aside (`.stale-<stamp>`, never deleted). Both modes clear an inherited
  `RTB_U4B_REOPEN_PROOF_CORE` for their children, so a run that means to use the complete capture
  cannot silently read another.
* **Isolated, with the gate report as the one named exception.** `TEMP`, `TMP` and `TMPDIR` point
  at `<owned-directory>/tmp` for every child, so the capture's temporary database, its report
  pages and both test runners' caches land inside the owned directory. The database is disposable.
  The only file this proof writes outside its own owned directory is the gate's machine-readable
  vitest report, and that lands in the SAME owned gate directory beside the capture it describes
  (redirectable with `RTB_U4B_GATE_DIR`, invocation-scoped by name) — never in the repository
  tree. Nothing is deleted, and no git command is ever run.
* **The machine-local locators live only here.** They are absolute paths into the run
  directory, which is exactly why they are not committed.
* **Not a second pipeline.** It drives the same real three-role funnel, reads the same two
  real HTTP endpoints, and runs the same four surfaces as the ODD run does. It is not an
  independent verification of the capture's content.

## Recorded identity

| | Value |
|---|---|
| Capture the committed core was extracted from | 14,419,825 B, SHA-256 `7ae9c04f648779f6609341607d227ebcfdb2342c5922bb62e5dd5b01383ad12d` |
| Committed core (tier 1) | 1,223,467 B, 38,527 lines, SHA-256 `e67e124e9f81330603f0e1d696a4bde096601b98f2f7b0a2dac61ccfdf636e30` |
| Core keys | 8 at the artifact root (`absent_case`, `agreements`, `candidate_db_id`, `candidate_id`, `narrative_snapshots`, `null_metric`, `role_snapshots`, `zero_metric`) + `capture` (12 keys) |
| Capture tier 2 produced in this dispatch | 14,422,001 B, SHA-256 `6c025665d1d19803…` (the first 16 hex characters; a fresh run is a new drive and will not hash the same) |
| Absolute-path values in the committed core | 0 |

These hashes identify the artifacts this note was written against. A regenerated capture is a
new run: its identities, digests and locators differ, and the extractor reports the hashes it
actually wrote. No test is pinned to one run's identities — the tier-2 suites run against a
capture produced minutes after the committed core was extracted, from the same sources.

## Residual limits

* **Tier 1 does not run seven labels** (above), so its verdict is not tier 2's verdict.
* **Tier 2's CAPTURE PROVISIONING is now part of the default gate; its per-suite runner is not.**
  `npm test` runs `scripts/reopen_proof_run.py --gate-capture` through the vitest global setup, so
  the default gate drives the real funnel once per invocation (about ten seconds cold) and runs
  all seven required labels. What remains a documented command is the runner's own path —
  `scripts/reopen_proof_run.py` with no flag — which runs the three suites SEPARATELY with their
  own machine-readable reports (a per-suite summary, or `--backend-only` for a capture alone).
  The run mode refuses an existing artifact path instead of overwriting it; gate mode verifies and
  reuses a stamped capture instead, and moves a stale one aside rather than deleting it.
* **The completeness refusal and the "a label skipped" failure are code-read, not
  independently exercised here.** A control that reaches either branch has to fabricate an
  incomplete capture or a skipping consumer, which would be evidence about the control rather
  than about the runner. The complete path, the `--backend-only` path, the `--dry-run` path
  and the refuse-an-existing-artifact path each have a measured run.
* **`RTB_U4B_REOPEN_PROOF` remains the explicit override**, and a missing file at that path
  FAILS (exit 1, naming the variable): an explicit override is never silently replaced by
  this core. `RTB_U4B_REOPEN_PROOF_CORE` is the narrower override that moves the core the
  fallback reads.
