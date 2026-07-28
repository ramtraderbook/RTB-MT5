# Tasks: MCP Server Stdio Launcher

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | 500-700 authored lines at house test density |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR 1: entrypoint core + audit_readonly path -> PR 2: research contexts + adapter wiring + usage refusal |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Launcher core: parse/validate/resolve/connect/stdio, `audit_readonly` fully served | PR 1 | `pytest backend/tests/test_mcp_launcher.py -q` | N/A: fakes only, no real terminal in this change | Delete `rtb/mcp/__main__.py` + its tests; restores today's state |
| 2 | Research contexts, adapter wiring behind flags, `CampaignUsageUnavailableError` refusal | PR 2 | `pytest backend/tests/test_mcp_launcher.py -q` | N/A: `make_real_*` adapters exercised via fakes; gated real-terminal E2E is a disclosed follow-up | Revert PR 2's diff on top of PR 1; audit path untouched |

**As delivered:** this table records the pre-apply forecast, not the
actual delivery — `git status` shows the whole change staged as ONE
unit, no separate PR1 commit. The "Revert PR 2's diff on top of PR 1"
rollback boundary above is therefore not a real operation on this
branch; rollback is the single whole-unit revert in the proposal's
Rollback Plan.

Spec requirement legend (7 requirements / 18 scenarios, `specs/mcp-stdio-entrypoint/spec.md`): R1 Registered Tools Match Toolset (3 scenarios) - R2 Contexts Per Mode (2) - R3 Portable Derived From Mode (2) - R4 Stdout Carries Only JSON-RPC (2) - R5 Operator Errors Exit Actionably (4) - R6 Usage Seam Refuses (2) - R7 Connection Released on Every Exit (3).

All new tests live in `backend/tests/test_mcp_launcher.py`, use fakes only (no real terminal, no live MT5), and MUST run in the default suite — none carry `@pytest.mark.mt5live` or `@pytest.mark.real_terminal`. The only gated item touching this change is the pre-existing, disclosed follow-up of validating `make_real_diagnostic_fn`'s guessed log path against a real terminal — it is out of scope for both PRs.

## Phase 1: PR1 — Launcher Core & audit_readonly Path

- [x] 1.1 Create `backend/src/rtb/mcp/__main__.py`: argparse with `prog="python -m rtb.mcp"`, required `--terminal-id`/`--db`/`--registry`, sentinel-default `--workspace-root`/`--kernel-root`, research-only flags declared but not yet enforced; mirror `api/__main__.py` conventions (`str()` paths, `parser.error()`).
- [x] 1.2 Implement read-only `--db` preflight (`file:...?mode=ro`): refuse missing/empty/foreign database before constructing anything; refusal creates no file.
- [x] 1.3 Implement `--registry` preflight + `load_registry()`, mapping loader/YAML errors to `SystemExit`.
- [x] 1.4 Resolve `--terminal-id` via `TerminalRegistry.get()`; catch its bare `KeyError`, exit listing sorted known ids.
- [x] 1.5 Add the mode -> `portable` derivation (`research` True, `audit_readonly` False) as a standalone pure function.
- [x] 1.6 Configure stderr-only logging (`logging.basicConfig(stream=sys.stderr)`) before any other action.
- [x] 1.7 Build the `audit_readonly` server: `build_toolset(cfg)` via `RtbMcpServer`, no contexts supplied.
- [x] 1.8 Connect MT5 (`MetaTrader5`, mode-derived `portable`) at startup for both modes; re-derive `_disconnect_quietly` (catch `Exception`, log to stderr, never `BaseException`) inside `finally`.
- [x] 1.9 Serve via `stdio_server()` + `create_initialization_options()` + `server.mcp_server.run()` under `anyio.run`, inside `try/finally`.
- [x] 1.10 Cross-flag validation: an audit invocation passing any research-only flag is refused via `parser.error()`, never silently ignored.

## Phase 2: PR1 Tests (`backend/tests/test_mcp_launcher.py`)

- [x] 2.1 Unknown `--terminal-id` -> `SystemExit` listing known ids, no `KeyError` traceback (R5 scenario "unknown terminal id").
- [x] 2.2 Invalid `--db` (missing/empty/foreign) -> `SystemExit` naming `--db`/path, no DB file created (R5 scenario "invalid --db path").
- [x] 2.3 Unloadable `--registry` -> `SystemExit` naming `--registry`/failure (R5 scenario "unloadable --registry").
- [x] 2.4 `audit_readonly` serves exactly the 3 read tools, no authoring/verify/mint tool registered (R1 scenario "audit_readonly terminal serves only the read surface").
- [x] 2.5 `Capability`/`MODE_CAPABILITIES` byte-identical before and after import/use (R1 scenario "No capability or mode mapping is altered").
- [x] 2.6 `audit_readonly` construction supplies no context and succeeds (R2 scenario "audit_readonly terminal receives no generation context").
- [x] 2.7 Portable mapping pinned in both directions via the pure function (R3, both scenarios).
- [x] 2.8 Logging handler targets stderr before serving starts (R4 scenario "logging is configured stderr-only before serving starts").
- [x] 2.9 Full audit-mode stdio session with stdout captured and asserted byte-empty except the JSON-RPC stream (R4 scenario "a full session emits no stray stdout bytes").
- [x] 2.10 Teardown: disconnect called on normal shutdown, on a raised exception (original exception still reported, teardown failure never masks it), and on simulated interrupt propagation (R7, all 3 scenarios).
- [x] 2.11 Audit invocation passing a research-only flag is refused, exit 2 naming it (Decision 4 cross-flag rule, supports R1/R5 correctness).

## Phase 3: PR1 Structural Safety, Lint & Verification

- [x] 3.1 Confirm `backend/src/rtb/mcp/__main__.py` falls under `test_permissions.py::TestNoTradeCapabilityExists`'s scan target (`_REPO_RTB_SRC`, both regex and AST scans); run it and confirm zero offending matches, `Capability`/`MODE_CAPABILITIES` unchanged.
- [x] 3.2 Run `ruff check backend/src/rtb/mcp/__main__.py backend/tests/test_mcp_launcher.py`; confirm zero findings. `ruff format` is explicitly not adopted by this project — no formatting task.
- [x] 3.3 Run `pytest backend/tests/test_mcp_launcher.py -q`, then the full default suite (`pytest -q`), then `ruff check`; capture raw output as delivery evidence for the orchestrator.

## Phase 4: PR2 — Research Contexts & Adapter Wiring

- [x] 4.1 Enforce research-required/audit-refused flags (`--symbol`, `--period`, `--from-date`, `--to-date`, `--min-trades`, `--staging-root`) via two-phase validation after terminal resolution; missing/forbidden flags named in `parser.error()`.
- [x] 4.2 Resolve `--workspace-root`/`--kernel-root` sentinels to `DEFAULT_WORKSPACE_ROOT`/`DEFAULT_KERNEL_ROOT` for research.
- [x] 4.3 Call `rtb.tester.guard.approve()` before any filesystem side effect; `GuardRefusal` -> `SystemExit` before any mkdir, adapter build, or connect.
- [x] 4.4 Refuse if `kernel_root` is absent (never create it); create `workspace_root` (`mkdir(parents=True)`), announce the resolved path on stderr.
- [x] 4.5 Wire `make_real_compile_fn`/`make_real_smoke_fn`/`make_real_diagnostic_fn` from the approved target plus CLI params; factory refusals -> `SystemExit`.
- [x] 4.6 Define `CampaignUsageUnavailableError(CampaignError)` in `__main__.py`; supply a `usage_fn` that always raises it, naming the missing campaign-usage seam.
- [x] 4.7 Build the research server: supply both `AuthoringContext` and `VerificationContext` to `RtbMcpServer`.

## Phase 5: PR2 Tests (`backend/tests/test_mcp_launcher.py`)

- [x] 5.1 Research terminal serves 5 authoring + 4 verify tools + `freeze_and_mint`; declaration-only compile/backtest/optimize remain registered and inert (R1 scenario "research terminal serves the full generation surface").
- [x] 5.2 Research terminal receives both contexts; construction raises neither missing-context error (R2 scenario "research terminal receives both contexts").
- [x] 5.3 Research construction connects with `portable=True` end-to-end (R3, full research path, complementing 2.7's pure-function test).
- [x] 5.4 `approve()` refusal -> `SystemExit` naming the reason; no MT5 connection, server construction, or mkdir attempted (R5 scenario "research terminal refused by the launch guard").
- [x] 5.5 Missing research-required flags -> exit 2 naming exactly the missing flags (Decision 4 matrix).
- [x] 5.6 Dispatched `freeze_and_mint` returns the structured envelope (`{"status": "error", "error": "CampaignUsageUnavailableError", ...}`) naming the missing seam; no candidate row is written (R6 scenario "freeze_and_mint refuses honestly").
- [x] 5.7 The 5 authoring + 4 verify tools complete normally on the same server, independent of the `usage_fn` refusal (R6 scenario "authoring and verify tools are unaffected by the refusal").

## Phase 6: PR2 Structural Safety, Lint & Verification

- [x] 6.1 Re-run `TestNoTradeCapabilityExists` (regex + AST scans) against the PR2 diff; confirm zero offending matches and `Capability`/`MODE_CAPABILITIES` still byte-identical.
- [x] 6.2 Run `ruff check` over the full PR2 changed-file set; confirm zero findings.
- [x] 6.3 Run `pytest backend/tests/test_mcp_launcher.py -q`, then the full default suite (`pytest -q`), then `ruff check`; capture raw output as delivery evidence for the orchestrator.

## Out of scope (both PRs, see proposal)

- Real campaign usage computation from the DB (Decision 1's own follow-up change).
- The gated real-terminal E2E, including validating `make_real_diagnostic_fn`'s guessed log path.
- Fixing sync-in-async handlers in `mcp/server.py:490-496`.
- Any new `Capability` member or `MODE_CAPABILITIES` change.
