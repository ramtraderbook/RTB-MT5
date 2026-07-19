# Roadmap

Phase-by-phase plan for RTB-MT5. Phases 1-8 as scoped at proposal time;
this file is updated as each phase's PRs land.

| Phase | Name | Status |
|---|---|---|
| 1 | Foundation & Safety Substrate | **Done** — PR1-PR5 (+ PR4.5 safety-hardening slice) complete |
| 2 | Read-only MT5 client | Done (Phase 1, PR2) |
| 3 | Terminal registry | Done (Phase 1, PR3) |
| 4 | Permissions / capability model | Done (Phase 1, PR4 + PR4.5 hardening) |
| 5 | MCP server skeleton + account-mode detection | Done (Phase 1, PR5) |
| 6 | Research factory (tester runner, campaign state machine) | Not yet designed |
| 7 | Demo/real audit tooling (System B) | Not yet designed |
| 8 | React frontend, FastAPI, MLflow | Not yet designed |

## Phase 1 — Foundation & Safety Substrate

Stacked-to-main chain of 5 PRs plus one inserted safety-hardening slice
(see `openspec/changes/phase-1-foundation/tasks.md` for full task
breakdown and review workload forecast):

| PR | Scope | Status |
|---|---|---|
| PR1 | Scaffolding, toolchain, orientation docs | **Done** |
| PR2 | Read-only MT5 client (`mt5client/`: connection, account, history, market) | **Done** |
| PR3 | Terminal registry (`registry/`: models, loader, `config/terminals.yaml`) | **Done** |
| PR4 | Permissions/safety proofs (`permissions/`: capabilities, factory, structural source-scan test) | **Done** |
| PR4.5 | Safety hardening (`ReadOnlyMT5Proxy` runtime allowlist, scan-gate soundness, `ToolSet`/`MODE_CAPABILITIES` integrity) — inserted post-hoc per adversarial risk review before PR5 | **Done** |
| PR5 | MCP server (`mcp/server.py`) + account-mode detection (`detect_account_mode()`) | **Done** |

### PR2-PR5 deliverables (done)

- **PR2**: `mt5client/` read-only client (`connection.py` DI + fail-closed
  connect, `account.py`, `history.py`, `market.py`, `types.py`); `FakeMT5`
  test double (`backend/tests/conftest.py`).
- **PR3**: `registry/` (`models.py` — `Mode`, `TerminalConfig` with
  credential-field rejection; `loader.py`); `config/terminals.yaml`
  (`research_01`, `research_02`, `darwinex_demo`, `darwinex_real`).
- **PR4**: `permissions/` (`capabilities.py` — `Capability` enum with no
  trade member, `MODE_CAPABILITIES`; `factory.py` — `build_toolset()`,
  `ConfigError`); mandatory structural source-scan test
  (`TestNoTradeCapabilityExists`, a standing acceptance gate).
- **PR4.5** (safety-hardening slice, inserted between PR4 and PR5 per an
  adversarial risk review, `rtb-mt5/safety-readonly-runtime-enforcement`):
  `ReadOnlyMT5Proxy` — a runtime attribute allowlist wrapping the
  injected MT5 API object, so trade/order-mutation methods are
  unreachable through `MT5Connection.api` even if a future caller tried
  a generic name-based forwarding call; `MODE_CAPABILITIES` made
  immutable (`MappingProxyType`); `ToolSet.__init__` re-validates its
  capabilities against the mode it claims.
- **PR5**: `mcp/server.py` — `RtbMcpServer` registers exactly one MCP
  tool per `Capability` granted by `build_toolset(cfg)`, each wired to a
  specific, explicitly-written handler (closed dict dispatch — no
  generic forwarding to the read-only client's API object); research
  analysis capabilities (`compile`/`backtest`/`optimize`) register as
  declared "not implemented in Phase 1 / Phase 2" placeholders, never
  wired to execution. `mt5client/account.py` — `detect_account_mode()` /
  `AccountMode` (`HEDGING`/`NETTING`, from `account_info().margin_mode`)
  / `get_recorded_account_mode()`; record-only, no deployment-gating
  side effect in this phase.

### PR1 deliverables (done)

- Git repository initialized (no commit — repository owner controls commits).
- Top-level layout: `backend/` (src-layout `rtb` package + `tests/`),
  `frontend/` (placeholder), `docs/`, `config/`.
- Python toolchain: root `pyproject.toml` (hatchling build backend,
  package `rtb` under `backend/src/`), ruff + pytest configuration,
  `.gitignore`. `.python-version` was initially pinned to `3.12`, then
  revised to `3.14` during PR2 (see PR2 apply-progress notes) once the
  `MetaTrader5`/`mcp` wheels were confirmed available for cp314 on this
  host; `.venv` is created via `py -3.14 -m venv .venv`.
- Wheel/SDK verification: `MetaTrader5` PyPI wheel availability checked
  for cp312/cp313 (see `docs/ARCHITECTURE.md#toolchain-verification`);
  `mcp` SDK version pin resolved.
- Orientation docs: `CLAUDE.md`, `docs/ROADMAP.md` (this file),
  `docs/ARCHITECTURE.md`.
- Smoke test (`backend/tests/test_smoke.py`) proving the `rtb` package
  imports and pytest is wired up.

### Phase 1 close-out

Phase 1 is complete: `pytest backend/tests/` passes fully (91 passed, 1
deselected `mt5live` test) and `ruff check backend/` is clean in the
pinned `.venv` (Python 3.14). No git commit was created for any Phase 1
slice — the repository owner controls commits. Phase 2 (research
factory: tester runner, campaign state machine) is not yet designed.
