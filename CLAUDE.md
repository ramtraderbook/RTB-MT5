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

The SQLite schema is at `PRAGMA user_version` **18** (001-014 hardening
ledger — see the ROADMAP's "Post-phase security-hardening rounds" — plus
migration 015 `strategy_designs`, migration 016 minting/schema-integrity
hardening, migration 017 the generation-memory fingerprint column, and
migration 018 (change `rtb-flow-schema-minting-hardening`) a dedicated
write-once trigger for `strategy_designs.fingerprint`, closing a gap
where migration 017's own comment claimed a protection the column did
not actually have during the DRAFTED window). Remaining across the whole
program: the gated real-terminal E2E runs (a hedging account for
opposing-position classification, a real `audit_readonly` demo terminal
for System B, and RTB-Flow's own gated MetaEditor/backtest E2E) and
tick-data pinning.
