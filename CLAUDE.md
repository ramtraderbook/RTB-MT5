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

- Python 3.12 or 3.13 (see "Toolchain" below — **not** 3.14).
- `pydantic>=2` for schema validation (fail-closed on unknown terminal
  `mode`).
- `PyYAML` for `config/terminals.yaml`.
- `MetaTrader5` (official PyPI package) for MT5 API access.
- `mcp` (official Python MCP SDK) for the tool server.
- `pytest` + `ruff` for testing and linting.
- Frontend (React) is deferred to Phase 8 — see `frontend/README.md`.

## Toolchain

- Pinned interpreter: `.python-version` = `3.12` (fallback `3.13` if
  3.12 is unavailable). `pyproject.toml` sets
  `requires-python = ">=3.12,<3.14"`.
- **Do not** use a Python 3.14 host interpreter to create the project
  venv, even if it happens to be the only one installed on a given
  machine and even if a `cp314` wheel of `MetaTrader5` exists on PyPI.
  The pin exists to keep the environment reproducible and aligned with
  the interpreter versions this project has actually been validated
  against; don't silently widen it just because a build succeeds once.
- To set up: `py -3.12 -m venv .venv` (or `py -3.13 -m venv .venv` as
  fallback), activate it, then `pip install -e ".[dev]"`.

## How to run tests

```bash
pytest
```

`pyproject.toml` configures `testpaths = ["backend/tests"]` and
`pythonpath = ["backend/src"]`, so this works from the repository root
with no extra flags. Tests marked `@pytest.mark.mt5live` (introduced in
Phase 5) require a real running MT5 terminal and are excluded by default
via `addopts = "-m 'not mt5live'"`.

## Phase status

See `docs/ROADMAP.md` for the authoritative table. Snapshot: Phase 1
(Foundation & Safety Substrate) is in progress; PR1 (scaffolding,
toolchain, orientation docs) is done. PR2-PR5 (read-only MT5 client,
terminal registry, permissions model, MCP server + account-mode
detection) are pending.
