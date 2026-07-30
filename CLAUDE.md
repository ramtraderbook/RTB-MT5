# CLAUDE.md — RTB-MT5

Guidance for Claude Code sessions working in this repository.

## Project purpose

RTB-MT5 is a two-system architecture built on top of MetaTrader 5 (MT5)
as the single source of truth for account, history, and market data:

- **System A — automatic research factory.** Runs unattended. Takes a
  trading idea from `IDEA` through compile/backtest/optimize stages to
  `APPROVED_FOR_DEMO`. Operates against `research` terminals only.
- **System B — user-controlled demo/real trading.** A human reviews
  approved strategies and runs them on demo or real accounts, with
  on-demand audits (not continuous automated trading control by this
  codebase). Operates against `audit_readonly` terminals only.

Full system design: `docs/ARCHITECTURE.md`. Phase-by-phase plan and
current status: `docs/ROADMAP.md`.

## The safety invariant (read this before touching `backend/src/rtb/`)

**No trade/order-mutation tool is ever constructed for a `research` or
`audit_readonly` terminal, in this phase or any later one covered by the
current roadmap.**

This is enforced *structurally*, not by a runtime flag:

- The `mt5client` module never defines, imports, or exposes a method
  that places, modifies, or closes an order/position. The code for that
  simply does not exist in this codebase.
- The `Capability` enum (Phase 4, `permissions/capabilities.py`) has no
  trade/order-mutation member. It cannot be granted because it cannot be
  represented.
- The MCP server (Phase 5, `mcp/server.py`) registers tools exclusively
  through `permissions.factory.build_toolset(cfg)`, which derives the
  tool set from a terminal's declared `mode`. There is no code path that
  registers a tool outside that factory's output.
- A dedicated structural source-scan test (Phase 4) asserts that
  forbidden MT5 symbols (`order_send`, `order_check`, `order_calc_*`,
  `Buy(`, `Sell(`) never appear anywhere under `backend/src/rtb/`.

If you are ever asked to "just add a trade method for testing" or
similar: don't. That request contradicts this project's core safety
guarantee. Flag it back instead.

## Declared non-goals (read before reporting one as a defect)

`docs/NON-GOALS.md` is the register of things this codebase deliberately
does not do — currently: unpaginated list endpoints, no IPv6 `[::1]` in
the API `Host` allow-list, no terminal-id in 5xx log lines, no dedup on
MLflow re-log, and no live/large-N portfolio construction. Each entry
carries its evidence in the source and the condition that would reverse
it, so re-raising one is only useful when that condition now holds.

Note the difference from the section above: those entries are decision
records, **not** invariants, and no test pins them — on purpose. The
safety invariant is the opposite kind of statement. Do not "harden" a
non-goal with a guard test, and do not treat one as permanent.

## Stack

- Python 3.14 (see "Toolchain" below — the settled, cp314-validated pin).
- `pydantic>=2` for schema validation (fail-closed on unknown terminal
  `mode`).
- `PyYAML` for `config/terminals.yaml`.
- `MetaTrader5` (official PyPI package) for MT5 API access.
- `mcp` (official Python MCP SDK) for the tool server.
- `fastapi` + `uvicorn` (Phase 8a web API), `mlflow` (Phase 8c tracking),
  `skfolio` (Phase 8d portfolio) — all cp314-wheel-resolvable.
- Frontend: React + Vite + TypeScript under `frontend/` (Phase 8b), with
  its own Vitest test runner separate from `pytest`.
- `pytest` + `ruff` for backend testing and linting.

## Toolchain

- Pinned interpreter: `.python-version` = `3.14`. `pyproject.toml` sets
  `requires-python = ">=3.14,<3.15"` and `ruff` `target-version = "py314"`.
  This is the SETTLED decision (see `docs/ARCHITECTURE.md`): cp314 wheels
  were confirmed for every dependency — `MetaTrader5`, `pandas`/`numpy`,
  `fastapi`/`uvicorn`, `mlflow` (+ `scikit-learn`/`scipy`/`pyarrow`), and
  `skfolio` (+ `cvxpy`/`clarabel`) all resolve `--only-binary=:all:`.
- **Do not silently widen or change the pin.** It keeps the environment
  reproducible and aligned with the interpreter this project has been
  validated against. Do not create the venv with a 3.13/3.15 host just
  because it happens to be installed; use 3.14.
- The venv lives at the project ROOT: `./.venv`. To set up:
  `py -3.14 -m venv .venv`, activate it, then `pip install -e ".[dev]"`.
  Run backend tooling via `./.venv/Scripts/python.exe` (Windows).

## How to run tests

```bash
pytest
```

`pyproject.toml` configures `testpaths = ["backend/tests"]` and
`pythonpath = ["backend/src"]`, so this works from the repository root
with no extra flags. Tests marked `@pytest.mark.mt5live` or
`@pytest.mark.real_terminal` require a real running MT5 terminal and are
excluded by default via `addopts = "-m 'not mt5live and not real_terminal'"`.
Prefer the pinned interpreter explicitly:
`./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
(the `--ignore` avoids a collection error when the optional `mcp` package
is absent from a given environment). The frontend has its own suite:
`cd frontend && npm test` (Vitest), kept separate from `pytest`.

### Linting: `ruff check` is the gate, `ruff format` is NOT

The lint gate is `ruff check` (`select = ["E", "F", "I", "UP", "B"]` in
`pyproject.toml`). It passes clean on `main` and must stay that way.

**`ruff format` was never adopted by this project.** There is no
`[tool.ruff.format]` section and no CI workflow. Running
`ruff format --check` on `main` therefore reports **127 files would be
reformatted** — that number measures the codebase against a formatter it
does not use, so it is noise, not debt, and it is not a regression any
individual change introduced.

Do not "fix" it. Reformatting 127 files would rewrite safety-reviewed
engine/gate code, invalidate every content-bound review receipt, and
collide with in-flight work in other worktrees — all for zero enforced
benefit. Adopting a formatter is a deliberate project decision that needs
its own change (add `[tool.ruff.format]`, reformat once, land it alone),
not a cleanup folded into unrelated work.

## Phase status

See `docs/ROADMAP.md` for the authoritative table. Snapshot: **Phases 1-8
are complete and archived** (Foundation, Strategy Tester, Persistence &
Analytics, Campaign state machine + OOS lock, Robustness engines,
Approved-package freezing, System-B audit tooling, and Phase 8 —
web API + hardening + React shell + MLflow + skfolio). **Phase 9** is
likewise done and archived: **9a** (single-candidate System-A
orchestrator driver), **9b** (in-sample candidate-optimization engine +
`OPTIMIZED` gate, package `rtb.optimization` + migration 010), and
**9-front** (the `GENERATED -> COMPILED -> SMOKE_TEST_PASSED` compile +
smoke pipeline front). All Phase 9 work is coded and unit-tested but its
live-E2E path stays gated (unexecuted).

**RTB-Flow generation front — DONE (SDD change `rtb-flow-generation-front`,
package `rtb.flow`).** The previously-deferred `IDEA -> GENERATED` edge is
now built and on `main`, delivered as slices 1-4b-ii (contract + validator
+ audited MQL5 kernel; static validator + scaffolding + bounded loop;
semantic verification + traceability; `strategy_designs` table + minting
writer; and the research-mode MCP tool surface for authoring +
verify/`freeze_and_mint`). Codegen is **Model A** (Claude Code drives the
MCP tools; server side only, real MetaEditor/backtest gated). Added
migration **015** (`strategy_designs`) and three new NON-TRADE research-
only capabilities (`AUTHOR_STRATEGY`, `VERIFY_STRATEGY`, `MINT_CANDIDATE`);
the safety invariant holds (no trade capability, `AUDIT_READONLY`
unchanged, the write tool is sandboxed to the generation workspace).
**RTB-Flow is now COMPLETE (Slices 1-5).** Slice 5 adds an ADVISORY
structural `fingerprint` on `strategy_designs` (migration 017) for
anti-repetition — surfaced via `check_prior_attempts` + a `prior_attempts`
field on `register_strategy_design`; it never blocks. Two post-slice
**Judgment Day** forensic audits then hardened the whole front (round 1:
verification-pipeline bypasses; round 2: schema/minting integrity, adding
migration 016's `design_json`/`created_at` write-once triggers).

**Audit batch R2 — closed (2026-07-26/27).** Four findings from an
external review round were dated against `main` before any work started:
each was reproduced with a purpose-written control run against BOTH the
pre-fix commit and `main`, which separates a finding that was never real
from one that was real and is already closed. **R2-S1** (macro-indirected
`#include` invisible to the static scanner) and **R2-S3** (a negative lot
accepted when a `fixed_cash_risk` design declared no lot bounds) were
both real and both ALREADY closed by commit `ae23b82d`; the report simply
predated it. No code changed for either. The other two were live and are
now closed by two SDD changes:

- **`rtb-flow-condition-scale-declaration`** (R2-S2). The explicit
  `condition_tolerances` ceiling was a single proportional factor, and
  its justifying comment was off by 10x — it claimed ~22 pips at EURUSD
  scale for a window that actually granted ~217, letting a registrable
  design VERIFY a bar 100 pips from its own acceptance example. A single
  factor cannot serve both regimes the field exists for (~0.2% for FX,
  ~3.7% for one RSI unit), and magnitude cannot pick between them —
  USDJPY at 150.25 and RSI at 70.0 are the same size. So the scale is now
  DECLARED, not inferred: optional `AcceptanceExample.condition_scales`
  maps each condition key to `price` (0.2% relative, unit-invariant) |
  `indicator` (flat 1.0) | `zero_centered` (flat 0.1); an UNDECLARED key
  fails closed to the strict price grade. `StrategyDesign.schema_version`
  widened to `Literal[1, 2]`; registration requires `2` when any example
  declares scales. Admission-only — no stored design becomes
  unconstructible or newly refuted on read-back.
- **`rtb-storage-migration-attestation`** (R2-C7). `apply_migrations()`
  gated on `PRAGMA user_version` alone, so a database reporting version N
  asserted it had traversed 1..N while nothing attested the bytes
  executed were the ones this codebase defines. **Migration 019** adds a
  write-once `schema_migrations` ledger recording per-migration
  `script_sha256` and `schema_sha256`, written INSIDE the same
  transaction as the migration it attests. Existing databases adopt via
  verify-then-adopt; a schema mismatch is refused with zero mutation
  unless the caller passes an explicit `adopt_mismatched_schema=True`,
  which records the genesis as `'blessed'` so degraded attestation stays
  visible. `rtb.storage.attestation.verify_migration_attestation()` is
  the explicit audit entry point — never called from `db.connect()`.

The ledger's trust root is EXTERNAL, not self-certifying: its script-hash
rule is byte-identical to the golden pins already maintained in
`test_storage_schema_migration_006.py`, so ledger rows 1-6 cross-check
against constants kept independently of it. Bootstrap honesty is
structural rather than documentary — the CHECK `(source='executed') =
(version>=19)` makes it impossible for any row below 19 to claim
execution. Rows 1..18 are backfilled from schema equivalence and attest
NOTHING about execution history; 019's own row is self-reported.

The SQLite schema is at `PRAGMA user_version` **23** (001-014 hardening
ledger — see the ROADMAP's "Post-phase security-hardening rounds" — plus
migration 015 `strategy_designs`, migration 016 minting/schema-integrity
hardening, migration 017 the generation-memory fingerprint column,
migration 018 (change `rtb-flow-schema-minting-hardening`) a dedicated
write-once trigger for `strategy_designs.fingerprint`, closing a gap
where migration 017's own comment claimed a protection the column did
not actually have during the DRAFTED window, migration 019 the
`schema_migrations` attestation ledger above, and migration 020 (change
`campaign-tick-data-pinning`) the write-once `campaign_tick_datasets`
table pinning a campaign's tick dataset per `(campaign, symbol)` pair —
see `docs/ROADMAP.md` "Migration 020" for the full snapshot-primitive
and driver-seam writeup — plus the three append-only rounds below).

**Migrations 021-023 — closing the `INSERT OR REPLACE` bypass, then
`deals`.** A write-once table protected only by `*_no_update` /
`*_no_delete` triggers was still overwritable: `REPLACE` is DELETE +
INSERT, and with `recursive_triggers` OFF — SQLite's DEFAULT, hence
every connection this codebase did not open — the internal
conflict-resolution DELETE fires no `BEFORE DELETE` trigger. A
`BEFORE INSERT ... WHEN EXISTS` guard fires while the old row is still
present and is therefore independent of the PRAGMA.

- **021** (`storage-write-once-replace-guard`) adds that guard to
  `schema_migrations`, `backtests`, `strategies` and `transition_log`.
- **022** (`storage-rowid-reinsert-guards`) closes the other conflict
  target. `REPLACE` overwrites on ANY uniqueness conflict, so a guard
  keyed only on a domain key admits a rowid-collision REPLACE; 022 adds
  eight `*_no_reinsert_rowid` triggers. Note the rowid alias is not
  always named `id` (`schema_migrations`' is `version`).
- **023** (`storage-deals-append-only`) makes `deals` append-only.
  Motivation, stated precisely because an earlier draft got it wrong:
  `audit_results.deals_sha256` does **not** hash this table — it hashes
  the live MT5 audit window. Stored deals matter because they are
  RECOMPUTED into decision evidence on both systems, every time
  (`compare_run_to_active_baseline` for System B; `montecarlo_gate` and
  `orchestrator.driver` → `extract_pnl_series` for System A), so one
  altered row silently moves a reference future verdicts are measured
  against.

`baselines` is deliberately still unconstrained, and **not** because it
is safe: the active row decides which backtest gets recomputed, and
`compute_audit_hash()` reads `Baseline.backtest_id` from it. It is
excluded because the shape does not fit — `BaselineRepository.approve()`
legitimately runs `UPDATE baselines SET approved = 0`, so an append-only
rule would refuse a sanctioned write. A column-scoped guard is an open
follow-up (`openspec/changes/storage-deals-append-only/tasks.md`, 6.1).

Two facts worth carrying, both measured rather than inferred: an FK
`ON DELETE CASCADE` **does** fire the child's `BEFORE DELETE` trigger
with `recursive_triggers` OFF (SQLite 3.50.4) — the opposite of
`REPLACE`'s implicit delete above, so reasoning by analogy between the
two gives the wrong answer; and from 019 onward the ledger hashes each
migration's raw text, so **editing any `_MIGRATION_0NN` constant breaks
attestation on every existing database**. Corrections live in
`schema.py`'s module docstring, never in the migration text.

Remaining across the whole program: the gated real-terminal E2E runs (a
hedging account for opposing-position classification, a real
`audit_readonly` demo terminal for System B, and RTB-Flow's own gated
MetaEditor/backtest E2E).

**Escalated, now DECIDED (2026-07-27).** Judgment Day (two blind judges,
the applying model excluded from the panel) ran on both changes. R2-C7
came back APPROVED after two bounded fix rounds. R2-S2 came back
**ESCALATED** on two points, both of which are now resolved by change
`rtb-flow-indicator-domain-declaration` (its own Judgment Day: no
CRITICAL, two bounded fix rounds, both re-judgments CLEAN):

1. **`_INDICATOR_SCALE_CEILING` — RETIRED.** The flat `1.0` never
   consulted the reading, so an HONEST `indicator` declaration on any
   family outside 0-100 (a normalised 0-1 stochastic, a correlation in
   [-1,1]) bought a window wider than the reading's entire range. The
   judges split CRITICAL/WARNING, which is why it escalated. **Decided:
   the defect is an under-specified NAME on an over-specified CONSTANT** —
   "it is an indicator" says nothing about which bounded family. So the
   declared thing is now the DOMAIN, and the ceiling is DERIVED from it:
   `percent_0_100` [0,100] → 1.0, `unit_interval` [0,1] → 0.01,
   `correlation` [-1,1] → 0.02, each 1% of the domain's width, further
   clamped so the acceptance window stays INSIDE the domain. Domains are
   codebase-owned: an author picks a member, never a range, so the
   ceiling can never be widened by declaration. Magnitude is still never
   used to GUESS a scale — it enters only as the distance to a boundary
   the author explicitly declared. `indicator` is now LEGACY: still
   constructible forever (R2-B read-back safety), refused at
   REGISTRATION, and fail-closed at evaluation to the strict price-grade
   ceiling — never looser than the retired `1.0` (strictly stricter below
   `|expected| = 500`, exactly equal at and above, where the outer
   `_CONDITION_MAXIMUM_TOLERANCE` clamp meets it).
2. **`REFUTED -> VERIFIED` — INTENDED, and now pinned.** Decided: not a
   defect. A tolerance defines the SCOPE of an acceptance example's
   claim, so a bar outside the window is evidence for NEITHER side, and a
   bar dropped by a stricter clamp must leave BOTH roles. Using the
   retired wide window to refute while using the corrected narrow one to
   verify would make `tau` mean two different things depending on which
   way it cuts — the same incoherence R2-S2 exposed. The old `REFUTED`
   was a FALSE refutation. Safety is unaffected: `* -> REFUTED` remains
   impossible, and no verdict is persisted (`verification.py:787,917`
   each re-run a fresh diagnostic backtest, so the verdict is a pure
   function of design + observed records, never of ceiling history).
   `TestNoNewRefutedMonotonicity` now states the full reachability table
   and pins the two-bar counterexample it previously left UNPINNED.

**Both remainders CLOSED (2026-07-27)** by change
`rtb-flow-earned-ceiling-and-evidence-floor` (its own Judgment Day: no
CRITICAL, two bounded fix rounds).

1. **The misdeclaration residual — closed within the domain overlap.**
   The bounded-domain width term is now the narrowest codebase-owned
   domain the READING is consistent with, not the declared one. The
   domains are NESTED (`[0,1]` sits inside both `[0,100]` and `[-1,1]`),
   so a reading of 0.72 is consistent with three members at once and the
   declaration does not discriminate — a declaration therefore earns no
   more precision budget than the narrowest domain its own reading is
   compatible with. This is NOT the refuted magnitude heuristic:
   magnitude never chooses a family and never widens anything;
   `earned <= declared` is STRUCTURAL, since the declared domain always
   contains the reading. Measured: `0.99` misdeclared as `percent_0_100`
   went from buying `0.99` to buying `0.01`, identical to the honest
   `unit_interval` declaration. Honest readings outside the overlap are
   untouched (`70.0 -> 1.0`, `-0.5 -> 0.02`).
2. **Evidence quantity — closed.** `freeze_and_mint` now requires at
   least one VERIFIED example resting on **two or more DISTINCT bars**
   (`MINIMUM_VERIFIED_MATCHING_BARS`, `rtb.flow.semantics`). Two is the
   smallest count that requires the behaviour to REPEAT; the claim is
   exactly that and no more — it rules out minting on a single
   coincidental bar, it is NOT a claim of statistical power. Counting is
   by distinct `bar_time`, never by matched record: a `tick` design
   legitimately emits several records per bar. `rtb.flow.generation`'s
   bounded loop shares the SAME predicate so the loop gate agrees with
   the mint gate — audit finding **F8**'s own contract, which a
   mint-gate-only rule would have reopened. Lattice untouched (G2.3
   precedent).

Unbounded oscillators (CCI, MACD line) still get **no member**, and that
is the decision rather than an omission: a fabricated domain would be the
codebase making the same false declaration item 1 exists to neutralise,
and a hand-picked flat ceiling would reintroduce the retired
`_INDICATOR_SCALE_CEILING`. `price` (unbounded, away from zero) and
`zero_centered` (unbounded, crosses zero) already serve them; the enum
docs and both refusal messages now route there.

**Residual that REMAINS, disclosed (not a defect, do not "fix" by
inference).** "Misdeclaration buys nothing" holds only WITHIN the domain
overlap. A reading STATED as `1.01` and declared `percent_0_100` still
earns the full `1.0`, because no narrower domain contains `1.01`. The
stated reading is itself a declaration and nothing checks it against
reality; closing that needs the magnitude inference obs #3352 refuted.

**Follow-up, not started.** Requiring EVERY VERIFIED example to be
non-singleton (today only ONE must clear the floor). Deferred
deliberately — the per-example distinct-bar counts now ship in both
`verify_semantic`'s and `freeze_and_mint`'s payloads, so tightening later
is a data-informed decision rather than a guess.

**Closed (2026-07-27).** `_canonical_schema_sha256_after()` used to
merely DOCUMENT that migrations are additive with respect to the replayed
prior schema; a future `ALTER TABLE ... ADD COLUMN` would have recorded a
wrong `schema_sha256` into an immutable row. Reproduced first (precomputed
`c083bc1b…` vs live `38cf98e9…`; the merged row set carried
`strategy_designs` twice), then closed: the helper now RAISES
`UnsupportedMigrationShapeError` when the DDL supersedes an object the
replayed prefix created, or creates one the live database already carries.
Note the gap was real, not theoretical — this module's append-only
contract explicitly permits "new tables/columns/indexes", and migration
017 is already an `ALTER TABLE ... ADD COLUMN`; it is harmless only
because it lands in the replayed prefix rather than in `extra_ddl`. The
helper is still not a general "any DDL" hasher: extend it (superseding
rows rather than appending them) before adding a migration of that shape —
the guard now makes that a loud failure instead of a silent wrong hash.
