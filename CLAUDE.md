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

The SQLite schema is at `PRAGMA user_version` **19** (001-014 hardening
ledger — see the ROADMAP's "Post-phase security-hardening rounds" — plus
migration 015 `strategy_designs`, migration 016 minting/schema-integrity
hardening, migration 017 the generation-memory fingerprint column,
migration 018 (change `rtb-flow-schema-minting-hardening`) a dedicated
write-once trigger for `strategy_designs.fingerprint`, closing a gap
where migration 017's own comment claimed a protection the column did
not actually have during the DRAFTED window, and migration 019 the
`schema_migrations` attestation ledger above).

Remaining across the whole program: the gated real-terminal E2E runs (a
hedging account for opposing-position classification, a real
`audit_readonly` demo terminal for System B, and RTB-Flow's own gated
MetaEditor/backtest E2E) and tick-data pinning.

**Open, escalated — decide before building on these.** Judgment Day (two
blind judges, the applying model excluded from the panel) ran on both
changes. R2-C7 came back APPROVED after two bounded fix rounds. R2-S2
came back **ESCALATED**, on two points that are documented, not fixed:

1. `_INDICATOR_SCALE_CEILING` is a flat `1.0` that never consults the
   reading (`semantics.py`, mirrored in `validator.py`). The judges split
   on severity — one CRITICAL, one WARNING — which is itself why it is
   escalated rather than decided. An HONEST `indicator` declaration on
   any oscillator outside the 0-100 family (a normalised 0-1 stochastic,
   a correlation in [-1,1]) buys a window wider than the reading's entire
   range. Bounding it by magnitude is the heuristic this change exists to
   reject, so the fix is a design decision.
2. The monotonicity claim in `TestNoNewRefutedMonotonicity` was
   incomplete and is now corrected in place: `* -> REFUTED` cannot happen
   (the safety-relevant half holds), but `REFUTED -> VERIFIED` CAN, via
   multi-bar evidence where the stricter clamp drops the contradicting
   bar. A stored design that could not mint before this change now can.
   Whether that is a defect or the honest consequence of a tighter
   ceiling is undecided.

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
