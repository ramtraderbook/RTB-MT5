# Tasks: Phase 1 — Foundation & Safety Substrate

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~1400-1800 (20+ new files) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1→PR2→PR3→PR4→PR5, stacked to main |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | PR | Focused test | Runtime harness | Rollback |
|---|---|---|---|---|---|
| 1 | Scaffold, toolchain, docs | PR1 | `ruff check backend/` | N/A, no code yet | delete files, git reset |
| 2 | MT5 read-only client | PR2 | `pytest backend/tests/test_client.py` | FakeMT5 fixture | revert `mt5client/` |
| 3 | Terminal registry | PR3 | `pytest backend/tests/test_registry.py` | `terminals.yaml` fixture | revert `registry/` |
| 4 | Permissions/safety proofs | PR4 | `pytest backend/tests/test_permissions.py` | source-scan of `rtb/` | revert `permissions/` |
| 5 | MCP server + account-mode | PR5 | `pytest backend/tests/test_account_mode.py test_mcp_server.py` | FakeMT5 MCP instance | revert `mcp/`, `account.py` mode fn |

## Phase 1: Scaffolding & Toolchain (PR1)
- [x] 1.1 `git init`, `.gitignore` (venv, __pycache__, .env, secrets)
- [x] 1.2 Verify `pip download MetaTrader5` for 3.12 (fallback 3.13); pin `.python-version`
- [x] 1.3 Resolve `mcp` SDK pin; `pyproject.toml` deps (MetaTrader5, mcp, pydantic>=2, PyYAML; dev pytest/ruff)
- [x] 1.4 `backend/src/rtb/` src-layout skeleton; ruff py312, pytest testpaths/pythonpath
- [x] 1.5 `CLAUDE.md` — two-system model, safety rules
- [x] 1.6 `docs/ROADMAP.md` — Phases 1-8 + status
- [x] 1.7 `docs/ARCHITECTURE.md` — System A/B, mode-derived permissions
- [x] 1.8 `frontend/README.md` placeholder, root `README.md`

## Phase 2: MT5 Read-Only Client (PR2) — DONE
- [x] 2.1 `mt5client/types.py` — read-only dataclasses/enums
- [x] 2.2 `mt5client/connection.py` — DI `MT5Connection(api,cfg)`, attach by path
- [x] 2.3 `mt5client/account.py` — account info read
- [x] 2.4 `mt5client/history.py` — deals/orders read
- [x] 2.5 `mt5client/market.py` — symbols/rates/ticks/positions read
- [x] 2.6 `backend/tests/conftest.py` — FakeMT5 fixture
- [x] 2.7 RED `test_client.py`: account+history, market+positions scenarios
- [x] 2.8 GREEN: implement 2.1-2.5 until 2.7 passes
- [x] 2.9 RED: connect on `installed=False` terminal raises `TerminalNotInstalledError`
- [x] 2.10 GREEN: fail-closed check in `connection.py`

## Phase 3: Terminal Registry (PR3) — DONE
- [x] 3.1 `registry/models.py` — `Mode` enum, `TerminalConfig` pydantic (path/mode/identifier only)
- [x] 3.2 `registry/loader.py` — `load_registry()`, tolerates missing filesystem path
- [x] 3.3 `config/terminals.yaml` — research_01/02, darwinex_demo, darwinex_real
- [x] 3.4 RED `test_registry.py`: 4 terminals load correctly; missing path still loads
- [x] 3.5 RED: credential field (password/login/secret) in config rejected
- [x] 3.6 RED: unknown mode / missing `identifier` rejected
- [x] 3.7 GREEN: implement 3.1-3.2 until 3.4-3.6 pass

## Phase 4: Permissions Model (PR4) — DONE
- [x] 4.1 `permissions/capabilities.py` — `Capability` enum (no trade member), `MODE_CAPABILITIES`
- [x] 4.2 RED: source-scan over `rtb/` — `order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(` absent
- [x] 4.3 `permissions/factory.py` — `build_toolset(cfg)`, `KeyError`→`ConfigError`
- [x] 4.4 GREEN: 4.2 passes (confirms Phase 2 client stays trade-free)
- [x] 4.5 RED `test_permissions.py`: research = compile/backtest/optimize only; audit_readonly = reads only
- [x] 4.6 RED: parametrized proof, all 4 terminals — zero trade tools registered
- [x] 4.7 RED: unmapped mode raises `ConfigError`, never defaults to read-only
- [x] 4.8 GREEN: implement 4.1/4.3 until 4.5-4.7 pass

## Phase 4.5: Safety Hardening (PR4.5, inserted post-hoc before PR5) — DONE
Per adversarial risk review `rtb-mt5/safety-readonly-runtime-enforcement`:
`ReadOnlyMT5Proxy` runtime allowlist in `mt5client/connection.py`;
scan-gate soundness (`_scan_target_py_files` vacuous-pass guard +
attribute-reference forbidden patterns) in `test_permissions.py`;
`MODE_CAPABILITIES` immutability (`MappingProxyType`) and
`ToolSet.__init__` integrity validation (`CapabilityIntegrityError`) in
`permissions/`. New `backend/tests/test_connection_proxy.py` (13 tests)
+ 7 new tests in `test_permissions.py`. Full detail in Engram
`sdd/phase-1-foundation/apply-progress`.

## Phase 5: MCP Server & Account-Mode (PR5) — DONE
- [x] 5.1 `mcp/server.py` — registers tools via `build_toolset()` only
- [x] 5.2 RED `test_mcp_server.py`: registry enumerates read-only tools; `place_order`-style call fails "tool not found"
- [x] 5.3 GREEN: implement 5.1 until 5.2 passes
- [x] 5.4 `mt5client/account.py`: add `detect_account_mode()`, `AccountMode` enum (HEDGING/NETTING)
- [x] 5.5 RED `test_account_mode.py`: hedging/netting mapped; unknown raises; recorded mode retrievable; no gating side effect
- [x] 5.6 GREEN: implement 5.4 until 5.5 passes
- [x] 5.7 Mark live-connect test `@pytest.mark.mt5live`, skipped by default
- [x] 5.8 Full `pytest backend/tests/` green in the pinned .venv (3.14, superseding the original "3.12/3.13" wording — see PR2 apply-progress notes); `docs/ROADMAP.md` status updated

Phase 1 — Foundation & Safety Substrate is now COMPLETE (PR1-PR5 + PR4.5).

## Post-Close Safety Hardening (3 minor items, from the final integration risk review) — DONE
Per the final integration risk review (`rtb-mt5/phase2-tester-safety-constraint`,
"Also note (Phase 1 minor hardening, non-blocking)" section):
- [x] Item 1 — `ReadOnlyMT5Proxy._wrapped` name-mangled to `__wrapped`
  (`mt5client/connection.py`); `conn.api._wrapped` now raises
  `AttributeError` instead of returning the raw injected object.
  Discipline barrier only — not a hard boundary against a determined
  in-process caller.
- [x] Item 2 — placeholder MCP handler test
  (`test_mcp_server.py::test_placeholder_tools_return_not_implemented_and_do_not_execute`)
  extended with a `_CallCountingMT5Spy` to assert zero calls reach the
  injected fake, not just response text.
- [x] Item 3 — generic-dispatch source scan
  (`test_mcp_server.py::test_server_module_source_has_no_generic_attribute_passthrough`)
  broadened to flag `operator.attrgetter`, `.__getattribute__(`,
  `attrgetter(`, and any bare `getattr(`, scanning the whole `rtb.mcp`
  package. Documented as a secondary tripwire, not a soundness proof —
  `ReadOnlyMT5Proxy`'s allowlist remains the primary enforcement.

All 3 items genuinely RED→GREEN demonstrated via temporary-revert
methodology. `pytest backend/tests/` → 93 passed, 1 deselected (was 91
at PR5 close). `ruff check backend/` → All checks passed. Full detail
in Engram `sdd/phase-1-foundation/apply-progress`. The Phase 2 CRITICAL
constraint from the same risk review (terminal64.exe bypass) is
explicitly OUT of scope here — Phase 2 design/implementation work.
