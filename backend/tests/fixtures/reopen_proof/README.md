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

**The guard enforces the scope the INVOCATION selected, and that is the compat-round-01
correction.** "All seven ran and passed" is the property the full gate states, and it is not a
property a filtered run can hold: `npx vitest run report/backtest/page.test.js` deliberately
schedules ONE of the three gate suites, and requiring the labels of the other two there refused
an ordinary developer command. The guard therefore resolves one of four scopes, from vitest's own
record of the invocation (`vitest.filenamePattern` for the CLI positional file filters,
`config.testNamePattern` for `-t`) plus the one fact no field can express — whether the caller
asked for the full gate:

| Invocation | Scope | What must run and pass |
|---|---|---|
| whole applicable suite set, no `-t` (`npm test`) | `all-required` | all seven required labels |
| file-filtered, no `-t` | `scheduled-suites` | the required labels of the suites it SCHEDULED |
| `-t` pattern given | `witnessed` | the required labels that pattern SELECTED |
| `RTB_U4B_REOPEN_PROOF_GATE=1` asked for by the caller | `all-required` | all seven, whatever was selected |

A required label outside the scope is reported, not counted as an offender: the scope line
`RTB-GATE-INVOCATION-SCOPE=<json>` is printed before any suite runs, and every label carries
`enforced` in `RTB-GATE-LABEL-STATUS`, so a narrowed run reads as narrowed rather than as a
complete green proof. **A required label that RAN and skipped, failed or errored still refuses
the run in every scope** — the hole this gate exists to close does not reopen for a filtered run.
The `-t` selector is the resolved pattern and not the status the report prints, and that is a
measured fact rather than a preference: the JSON reporter emits a filtered-out test as
`skipped`, exactly as it emits a genuine `it.skip`, so a status-based rule could not tell the two
apart and would have to excuse both.

The residual, stated rather than papered over: a `-t` run over the whole suite set cannot be
required to carry every label, because the filter is exactly why the others did not run. A caller
who wants all seven regardless sets `RTB_U4B_REOPEN_PROOF_GATE=1`; a caller who wants no gate at
all names the complete capture with `RTB_U4B_REOPEN_PROOF`, or the committed core with
`RTB_U4B_REOPEN_PROOF_CORE`. The file-filter signal is marked `@internal` in vitest's shipped
types and no public API exposes it (the typed `ResolvedConfig.filters` is declared but never
written anywhere in the shipped `dist/`), so any value that is not a non-empty array of strings
is read as "no file filters" — the FULL gate. A future vitest that stops exposing it therefore
makes filtered runs refuse again, loudly, instead of silently enforcing nothing.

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
guard can only read the report THIS invocation produced — and a caller-declared report path that
already holds a file is **REFUSED at config evaluation, before that reporter exists**.

**Both of those destination rules are applied only to an invocation that enforces the gate, and
that scoping is round 4's correction.** A caller who left `RTB_U4B_GATE_REPORT` or
`RTB_U4B_GATE_DIR` in the environment for an earlier run used to break a later invocation that
was not the gate at all, because the destinations were resolved and validated before the mode was
ever asked, and the JSON reporter was configured on every path. The mode table is now resolved
first, and a run outside gate mode — the offline core, or an explicit capture without
`RTB_U4B_REOPEN_PROOF_GATE=1` — configures NO JSON reporter at all. Round 4 measured both halves
with one sentinel file: the three leftover-variable combinations that used to refuse at startup
now run `report/backtest/page.test.js` to `90 passed (90)`, exit 0, with the caller's file
byte-identical (5,032 B, SHA-256 `d63cd74846a8bb0663aca8308a335592de5d73b03090e03a4b0292820279bd05`,
mtime unchanged) and **zero** `JSON report written to` lines, while the gate-enforcing invocation
still refuses at config evaluation, still writes no report, and still leaves that file identical.
The second property is what keeps the narrowing safe: an `outputFile` that is never configured
cannot truncate the caller's evidence, so this is not a reopening of the truncate-then-refuse
defect the paragraph above closes.

The ordering is a measured finding, not a detail: refused only in the teardown that reads the
report, the declared 30,091 B file came back as 28,719 B and the refusal was printed afterwards;
refused only in the vitest global setup, it came back as 483 B of empty report (vitest ends the
run and the reporter rewrites `outputFile` on the way out) and the refusal was still printed.
With the config-evaluation refusal the same declared file came back byte-identical — SHA-256
`c41f79caa9c13891fbccb9199095f23fd4d5f218b7c826d7b13c460ed31b6da7`, mtime unchanged, exit 1, and
no `JSON report written to` line anywhere in the output. Nothing is ever deleted. The gate prints
its own record as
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

**A mode that enforces the gate is not by itself enough to reserve a destination.** The second
half of the same decision requires that the config load is a vitest run, which is the marker
vitest's own CLI sets before it resolves a config file. `vite build` and the dev server read this
same config and produce no gate output, so for them the resolution validates no destination,
configures no reporter and leaves vite's cache alone. Round 4 measured that through vite's OWN
`resolveConfig` against the real config file: with an outside-owned `RTB_U4B_GATE_DIR` and a
pre-existing `RTB_U4B_GATE_REPORT` in the environment, the `build` and `serve` loads came back
`RESULT=loaded` with `reporters=["default"]` and vite's default `cacheDir`, and the same inputs
under `VITEST=true` came back `RESULT=refused` naming the outside-owned directory. What was NOT
executed is a real `vite build` or a real dev server: a build emits `frontend/dist/` and starts
no server, and this round's write confinement did not cover that directory, so the qualification
is proven at the config-resolution boundary rather than by running those two commands.

Measured in the round-4 verification (`npm test`, cwd `frontend`, `RTB_U4B_GATE_DIR` redirected
to a fresh owned directory; 58 test files, **1084 passed, 0 skipped**, exit 0, 102.83s; one
producer call, which PRODUCED the capture because that directory was fresh, 7 required labels
reported `passed`): `backtest: 90 passed, 0 failed, 0 skipped`; `final-results: 60 passed, 0
failed, 0 skipped`; `role-snapshot: 19 passed, 0 failed, 0 skipped` — 169 labels, 0 skips. The
1084 includes the 30 control cases of `frontend/test/u4b-proof-global-setup.test.ts` (21 from
round 3 plus nine that round 4 added for the destination narrowing), and it is a per-run
measurement: the counts move when a consumer gains a label, so re-collect rather than quoting
this row.

**Round 5 re-measured that row at the self-provisioning fix, and one case FAILED first.** After
`frontend/test/u4b-proof-global-setup.test.ts` stopped reading another round's scratch, a fresh
owned `RTB_U4B_GATE_DIR` gave 58 test files, **1087 passed, 0 skipped**, exit 0, 112.66s, one
producer call (PRODUCED, fresh directory) and 7 required labels reported `passed` — 1084 plus the
three guard cases that now pin this suite's own self-sufficiency (21 + 9 + 3 = 33 in this file).
`frontend/node_modules/.vite` was byte-identical across that run (16 files, same per-file sizes and
mtimes) and the run's capture, report, stamp and producer log all landed under the redirected
directory. Before that fix, the committed suite at `8c98d041` was extracted with `git archive` into
a clean candidate tree and run there: **1 failed, 29 passed**, the failure being
`expect(existsSync(EXISTING_OWNED_REPORT)).toBe(true)` — a committed assertion that another round's
sentinel file happened to exist.

Properties, stated exactly:

* **Deterministic entry point.** Same invocation, same paths. In an ordinary RUN the artifact
  path is fixed, and because the producer creates it exclusively, the runner REFUSES (exit 2,
  naming the file) rather than overwriting an artifact that is already there — a second run wants
  `--out <fresh-directory>`. `--gate-capture` is the deliberate exception, because the gate runs
  on every `npm test`: it verifies and REUSES a capture whose stamp still matches, and moves a
  stale one aside (`.stale-<stamp>`, never deleted). Both modes clear an inherited
  `RTB_U4B_REOPEN_PROOF_CORE` for their children, so a run that means to use the complete capture
  cannot silently read another.
* **Isolated, with NAMED exceptions, and the list is exhaustive rather than reassuring.**
  `TEMP`, `TMP` and `TMPDIR` point at `<owned-directory>/tmp` for every child, so the capture's
  temporary database and its report pages land inside the owned directory. The database is
  disposable. What is NOT confined was measured in round 3 rather than assumed, and an earlier
  version of this bullet claimed both test runners' caches stayed inside the owned directory —
  which was false:
  * **the vitest cache** — `<frontend>/<vite cacheDir>/vitest/<hash>/`, i.e.
    `frontend/node_modules/.vite/vitest/da39a3ee5e6b4b0d3255bfef95601890afd80709/results.json` by
    default. It moves to `<gate dir>/vite-cache/vitest/<hash>/` WHEN — and only when — the
    invocation reserves the gate's destinations AND the caller set `RTB_U4B_GATE_DIR`; a bare
    `npm test` deliberately keeps the default, and so does a run outside gate mode, because a
    non-gate run must not write into a gate directory either. Measured on a redirected `npm test`:
    the 16-file `frontend/node_modules/.vite` tree came back with identical sizes and mtimes, and
    that run's `results.json` appeared under the gate directory.
  * **the TypeScript build info** — `frontend/node_modules/.tmp/tsconfig.app.tsbuildinfo` and
    `tsconfig.node.tsbuildinfo`, named by `tsBuildInfoFile` in the committed `tsconfig.app.json`
    and `tsconfig.node.json`. Only a `tsc -b` run writes them, and `RTB_U4B_GATE_DIR` does not
    govern them.
  * **vite's config bundle** — `frontend/node_modules/.vite-temp/`, created and removed by vite
    itself on every invocation.
  * **the gate's machine-readable report** — `vitest-report-<uuid>.json`, in the SAME owned gate
    directory beside the capture it describes (redirectable with `RTB_U4B_GATE_DIR`,
    invocation-scoped by name).

  Nothing is deleted, and no git command is ever run.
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
* **The control suite provisions its own evidence, and says so in a test.** A committed test that
  reads verification scratch is not a reproducible test: it passes in the tree that produced the
  scratch and fails everywhere else. The enforcing arm of the destination table needs a report file
  that really exists, so the suite now creates its own `gate-selftest-*` directory under the owned
  root with `mkdtempSync`, writes its own sentinel inside it, and removes that directory in
  `afterAll`. Three guard cases pin the property: the fixture is self-written, the fixture path is
  the suite's own, and **this file's entire source** contains no reference to `verify-round-`,
  `fix-round-`, `gate-capture-<n>`, `delivery-commits-<n>`, `candidate-<n>` or `round-<n>-`. The
  scan used to stop at a marker before the guard block, and a verifier measured that a case
  appended after that marker escaped it; it now covers the whole file, with the tokens assembled
  from fragments so the scan cannot match its own definitions, and comment lines excluded so the
  prose naming the rule does not trip it. Proven both ways on extracted copies of HEAD: the same
  injected after-guard case that passed cleanly (34 passed, exit 0) against the marker-slice scan
  is refused by the whole-file scan, which names `line 418` with the offending string. That scan is a class guard, not a general reproducibility proof — it cannot see a
  dependency expressed through an imported constant, and it does not certify that the whole
  repository runs on a fresh checkout, which needs `node_modules` and therefore a link to installed
  dependencies. That first limit was attacked and it held honestly: a verifier injected a smuggled
  sentinel path behind an imported constant into an extracted copy, the scan did not see it, and the
  suite still refused (31 passed, 2 failed, exit 1) because the provisioning and existence cases
  check the artifact itself - the scan is not the only thing standing between a committed test and
  missing evidence.
* **The destination narrowing is exercised at two levels, and its build-time half stops at config
  resolution.** Nine committed control cases pin the decision as a pure function (the three
  leftover-variable combinations x non-gate modes, plus the enforcing branch that must still
  refuse), and the measured runs above pin the end-to-end behaviour. Fourteen further committed
  cases (`the guard enforces the scope THIS invocation selected, not the whole gate`) pin the
  scope table: the whole applicable run against file-focused against name-focused against a
  caller-requested full gate, the `-t` selection rule (the resolved pattern, never the status the
  report printed), the fail-closed reading of an unreadable invocation context, and the two
  measured context fields the decision is read from. The build/dev-server half is
  proven through vite's own `resolveConfig` only: no `vite build` and no dev server was executed,
  so nothing here claims what those commands do past loading this config.
* **The derived label list is enforced literally, and the limits of that are named rather than
  left to a reader to find.** (1) An EMPTY required list makes `evaluateGateReport` return
  `ok: true` with `checked: 0` — but no reachable vacuous default gate was found, and the four
  reasons are measured: the Python `required_labels()` refuses a heavy section with no derived
  label, `parseGateLines()` refuses absent machine lines AND an empty label array, an exit-zero
  producer that created no artifact was refused with exit 2, and a report lacking required suites
  yields `not-scheduled` rather than a pass. (2) A NON-EMPTY but WRONG list is structurally
  accepted, because the pure evaluator trusts the list it is handed: it checks that every
  supplied label ran and passed, not that the supplied list is the right one. (3) The textual
  derivation cannot guarantee recognition of every future consumer syntax, and a consumer whose
  read it fails to parse contributes no label — which is why item 1 above is a refusal rather
  than a warning. (4) The report guard proves PRE-EXISTENCE, not authorship: a concurrent writer
  to the same path is outside what it can see.
