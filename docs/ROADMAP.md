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
| 6 | Research factory (tester runner, campaign state machine) | Tester runner **Done** (SDD change `phase-2-strategy-tester`, PR1-PR6) — campaign state machine not yet designed |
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
slice — the repository owner controls commits.

## Phase 6 — Research Factory: Strategy Tester Runner

Tracked as SDD change `phase-2-strategy-tester` (its own change-local
numbering; corresponds to this roadmap's Phase 6). Stacked-to-main
chain of 6 PRs (see `openspec/changes/phase-2-strategy-tester/tasks.md`
for the full task breakdown and review workload forecast):

| PR | Scope | Status |
|---|---|---|
| PR1 | Foundation + fail-closed launch guard (`errors.py`, `guard.py`) | **Done** |
| PR2 | Choke-point process control (`process.py`) | **Done** |
| PR3 | EA compilation (`compile.py`) | **Done** |
| PR4 | Backtest single run (`config_gen.py`, `backtest.py`) | **Done** |
| PR5 | Report parsing (`report.py` + fixture) | **Done** |
| PR6 | Integration, public API wiring, real-terminal E2E gate, final structural re-check | **Done** |

New package `rtb.tester` (`backend/src/rtb/tester/`) ports
psyb0t/mt5-httpapi tester logic (ini/set builders, launch, report parse)
to native Windows. Every `terminal64.exe`/`metaeditor64.exe` spawn
funnels through ONE guarded choke point (`process.launch()`), reachable
only via a `guard.approve()`-minted `ApprovedTarget` for a
`research`-mode terminal — `audit_readonly` (demo/real) terminals are
refused unconditionally, fail closed, no override path (risk-review
finding `rtb-mt5/phase2-tester-safety-constraint`). A standing
structural source-scan test proves `process.py` is the single
`subprocess` importer in the whole package. Public API
(`rtb.tester.__init__`): `approve`, `ApprovedTarget`, `launch`,
`ProcessRunner`, `ProcessResult`, `compile_ea`, `run_backtest`,
`parse_report` + report dataclasses (`BacktestReport`,
`BacktestMetrics`, `TesterDeal`), `run_research_pipeline` (thin
approve -> compile -> backtest -> parse composition), and the full
`TesterError` hierarchy. A genuine real-terminal end-to-end test
(`test_tester_e2e.py`, `@pytest.mark.real_terminal`) is skipped by
default — no research terminal is installed in the CI/dev environment
this phase was built in.

`pytest backend/tests/` (root `pyproject.toml`): 191 passed, 2
deselected (`mt5live`, `real_terminal`) as of PR6 close-out.
`ruff check backend/`: clean. No Phase 1 file was modified across the
whole Phase 6/`phase-2-strategy-tester` effort. No git commit was
created for any PR1-PR6 slice — the repository owner controls commits.

**Known open follow-up (not a PR6 blocker):** `config/terminals.yaml`
(Phase 1) declares research terminals as `research_01`/`research_02`
with lowercase-underscore paths (`C:/MT5/research_01/terminal64.exe`);
`guard.py`'s `DEFAULT_RESEARCH_PREFIX` is `C:/MT5/Research-`
(capitalized, hyphenated). These do not match — `approve()` against the
REAL project registry with the guard's default prefix is refused by the
path-prefix defense-in-depth check even though the terminal's mode is
`research`. Confirmed during PR6's apply pass. Needs an explicit
decision (rename the registry's research-terminal folders to match the
guard's convention, or change the guard's default prefix) before a real
research terminal can be launched against the shipped
`config/terminals.yaml` as-is; tracked here rather than silently patched
in this PR6 slice (`guard.py` and `config/terminals.yaml` were both
out of scope for this apply pass).

**Also deferred:** the report parser's fixture
(`backend/tests/fixtures/tester_reports/sample_backtest_report.xml`,
PR5) is a donor-format-based approximation, not a report captured from
a real terminal run — flagged for re-validation once a research
terminal is installed (see `report.py`'s own module docstring). Phase 6's
campaign state machine (multi-run orchestration, optimization sweeps,
walk-forward) is not yet designed.
