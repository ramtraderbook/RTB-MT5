# Tasks: Phase 2 — Strategy Tester Runner

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~1600-1800 (7 prod modules + 6 test files + fixtures) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 Guard -> PR2 Process Control -> PR3 EA Compilation -> PR4 Backtest -> PR5 Report Parsing -> PR6 Integration/E2E |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Foundation + fail-closed guard (`errors.py`, `guard.py`) | PR1 | `pytest backend/tests/test_tester_guard.py` | N/A — in-memory registry fixtures only | delete `rtb/tester/{__init__,errors,guard}.py` + test file | **DONE**
| 2 | Choke-point process control (`process.py`, DI, structural scan) | PR2 | `pytest backend/tests/test_tester_process.py` | `pytest backend/tests/test_tester_process.py::TestSubprocessRunner` (real trivial Python subprocess, never a terminal) | delete `rtb/tester/process.py` + test file; revert structural-guard-scan additions | **DONE**
| 3 | EA compilation (`compile.py`) | PR3 | `pytest backend/tests/test_tester_compile.py` | N/A — FakeRunner fixtures | delete `rtb/tester/compile.py` + test file |
| 4 | Backtest single run (`config_gen.py`, `backtest.py`) | PR4 | `pytest backend/tests/test_tester_backtest.py` | N/A — FakeRunner fixtures | delete `rtb/tester/{config_gen,backtest}.py` + test file |
| 5 | Report parsing (`report.py`, fixtures) | PR5 | `pytest backend/tests/test_tester_report.py` | N/A — pure fixture parsing | delete `rtb/tester/report.py` + fixtures |
| 6 | Integration, real-terminal E2E gate, structural re-check | PR6 | `pytest -m "not real_terminal"` | `pytest -m real_terminal` (manual, requires installed research terminal) | revert `__init__.py` API wiring + e2e test |

Units 3, 4, 5 may proceed in parallel once Unit 2 (choke point) merges — none of them launch a terminal before the guard exists.

## Phase 1: Foundation (sequential — blocks all else)

- [x] 1.1 Create `backend/src/rtb/tester/__init__.py` (empty public API stub) and `errors.py`: `TesterError` base + `GuardRefusal`, `CompileError`, `BacktestError`, `ReportParseError`.
- [x] 1.2 Create `backend/tests/test_tester_guard.py` using in-memory `rtb.registry.TerminalRegistry` fixtures (Phase 1 code untouched, read-only).

## Phase 2: Guard — Fail-Closed Choke Point (sequential, safety-critical, gates Phases 3-5)

- [x] 2.1 [RED] Guard refuses `audit_readonly` demo and real terminals, and any non-research mode — fail closed, no exception path.
- [x] 2.2 [RED] Guard refuses unknown/unregistered terminal id and registry-lookup errors — never defaults to authorized (ambiguous target).
- [x] 2.3 [RED] Guard refuses research-mode entry whose resolved path is outside configured research-prefix (defense-in-depth).
- [x] 2.4 [GREEN] Implement `backend/src/rtb/tester/guard.py`: `approve(registry, terminal_id, *, research_prefix) -> ApprovedTarget` (frozen dataclass), raising `GuardRefusal` per 2.1-2.3.
- [x] 2.5 [RED] Structural-scan test asserting `subprocess` import and `terminal64`/`metaeditor64` literals appear only in `rtb/tester/process.py` — implemented as `backend/tests/test_tester_structural_guard.py` (name deviation, PR1 note). PR2 extends it with a positive proof (`test_process_py_is_the_single_subprocess_importer`) that `process.py` is exactly the one legitimate importer, not merely excluded from the scan.
- [x] 2.6 [GREEN] Implement `backend/src/rtb/tester/process.py`: `ProcessRunner` Protocol, `ProcessResult`, `SubprocessRunner`; `launch(approved: ApprovedTarget, *, runner, args, cwd, timeout, research_prefix, jobs_root, check_exit_code)` — single choke point, no bypass. **DEVIATION** from the original wording above (`launch(registry, terminal_id, tool, args, ...)`): `launch()` instead takes a pre-minted `ApprovedTarget` directly — type-enforced (`TypeError` on a raw `str`/`None`) — per the explicit PR2 forward constraint recorded in Engram `rtb-mt5/phase2-guard-hardening`. Callers obtain the token via `guard.approve()` first, then pass it to `launch()`, which independently re-verifies `os.path.realpath(approved.path)` against the research prefix at spawn time.
- [x] 2.7 [RED->GREEN] `FakeRunner`-injected test: `launch()` completes via fake only — zero real subprocess calls (ProcessRunner DI). Covered across `TestValidLaunchInvokesRunner`, `TestIsolatedJobDirectories`, `TestTimeoutSurfacedAsError`, `TestNonZeroExitSurfacedAsError`.
- [x] 2.8 [RED->GREEN] Timeout test: `FakeRunner` simulating non-exit — `launch()` raises `ProcessLaunchError`, reports `timed_out=True` upstream; `check_exit_code=False` does not suppress a timeout (unambiguous failure for every tool).
- [x] 2.9 [RED->GREEN] Isolation test: two jobs on same terminal get distinct working dirs under `backend/var/tester_jobs/{uuid}/` when `cwd` is omitted; an explicit `cwd` is honored verbatim (also tested).
- [x] 2.10 [RED->GREEN] Non-zero exit test: `FakeRunner` exit code 1 — failure surfaced via `ProcessLaunchError` with exit code, stdout/stderr captured, not swallowed. Added `check_exit_code=False` escape hatch (tested) for PR3, since MetaEditor's exit code is a compiled-file count, not a success/failure flag.
- [x] 2.11 [GREEN] Complete `process.py` to satisfy 2.7-2.10 — also adds the spawn-time realpath re-verification (FORWARD CONSTRAINT) and `read_utf16le_log()` utility for later PRs.

## Phase 3: EA Compilation (depends on Phase 2)

- [x] 3.1 [RED] Compile request targeting `audit_readonly` terminal — guard refuses, `FakeRunner` receives zero calls.
- [x] 3.2 [RED] `FakeRunner` writes valid `.ex5` + log `0 errors`, exit 0 — success reported only after `.ex5` existence check.
- [x] 3.3 [RED] `FakeRunner` exit 0 but no `.ex5` produced — failure ("output verification failed"), exit code not trusted alone.
- [x] 3.4 [RED] `FakeRunner` log contains MetaEditor error line — `CompileError` includes extracted message(s).
- [x] 3.5 [GREEN] Implement `backend/src/rtb/tester/compile.py`: `compile_ea()` via `process.launch(metaeditor64, /compile, /log, check_exit_code=False)` + UTF-16LE log parse (`process.read_utf16le_log`) + `.ex5` verification. MUST pass `check_exit_code=False` — MetaEditor's exit code is a compiled-file count, not success/failure.

## Phase 4: Backtest Single Run (depends on Phase 2; parallel with Phase 3)

- [x] 4.1 [RED] `.ini` generator produces `[Tester]`-only section — no login/password/auto-trading keys.
- [x] 4.2 [RED] `.set` generator output contains exactly the requested EA input keys/values.
- [x] 4.3 [RED] Backtest targeting non-research terminal — guard refuses, `terminal64.exe` never launched.
- [x] 4.4 [RED] `FakeRunner` exit 0 + report written — success only after report-file existence check.
- [x] 4.5 [RED] `FakeRunner` exit 0, no report written — failure reported.
- [x] 4.6 [GREEN] Implement `backend/src/rtb/tester/config_gen.py` (UTF-16LE `.ini`/`.set` writers) and `backtest.py` (`run_backtest()` via `process.launch`, default `check_exit_code=True` is fine per donor convention).

## Phase 5: Report Parsing (independent of guard/process — parallel-capable after Phase 1)

- [x] 5.1 Commit fixture directory `backend/tests/fixtures/tester_reports/` with donor-format sample XML report(s), UTF-16LE encoded.
- [x] 5.2 [RED] Parser returns frozen `BacktestMetrics` matching fixture values.
- [x] 5.3 [RED] Parser returns exactly N frozen `TesterDeal` records matching fixture data.
- [x] 5.4 [RED] Truncated/non-XML report raises `ReportParseError` — no partial or default-filled result.
- [x] 5.5 [GREEN] Implement `backend/src/rtb/tester/report.py`: `xml.etree` SpreadsheetML parser, UTF-16LE read, frozen slotted `BacktestMetrics`/`TesterDeal`.

## Phase 6: Integration, E2E Gate, Cleanup (depends on Phases 2-5)

- [x] 6.1 Wire `backend/src/rtb/tester/__init__.py` public API: `compile_ea`, `run_backtest`, error types, report types. Decide whether `process.launch`/`ProcessRunner` should also be re-exported (current PR2 stance: internal-only building block).
- [x] 6.2 [RED->GREEN] Add `backend/tests/test_tester_e2e.py` marked `@pytest.mark.real_terminal`; confirm `pytest -m "not real_terminal"` passes with zero real terminal and the e2e test is skipped by default. Register the `real_terminal` marker in `pyproject.toml` (not yet present — only `mt5live` exists today).
- [x] 6.3 Re-run structural scan (2.5) after Phases 3-5 land — confirm zero unguarded spawn sites introduced by `compile.py`/`backtest.py`; re-run `test_process_py_is_the_single_subprocess_importer` too (must stay true).
- [x] 6.4 Verify no Phase 1 file was modified (diff check against `rtb.registry`/`rtb.permissions`).

## PR1 Completion Note (Work Unit 1)

PR1 (Foundation + fail-closed launch guard) is COMPLETE. Files created:
`backend/src/rtb/tester/{__init__.py,errors.py,guard.py}`,
`backend/tests/{test_tester_guard.py,test_tester_structural_guard.py}`.
No Phase 1 file (`rtb.mt5client`/`registry`/`permissions`/`mcp`) was modified.
Full suite: 110 passed, 1 deselected (`mt5live`). `ruff check backend/`: all checks passed.

A pre-PR2 safety-hardening pass then fixed 3 adversarial-review findings in `guard.py`
(path-traversal canonicalization, genuine `ApprovedTarget` immutability, broadened
structural-scan pattern) — see Engram `sdd/phase-2-strategy-tester/apply-progress` and
`rtb-mt5/phase2-guard-hardening` for full detail. 128 passed, 1 deselected after that pass.

## PR2 Completion Note (Work Unit 2)

PR2 (Choke-point process control) is COMPLETE. Files created/modified:
`backend/src/rtb/tester/process.py` (new), `backend/src/rtb/tester/errors.py` (added
`ProcessLaunchError`), `backend/src/rtb/tester/__init__.py` (re-export
`ProcessLaunchError`, docstring update), `backend/tests/test_tester_process.py` (new,
27 tests), `backend/tests/test_tester_structural_guard.py` (added the positive
"process.py is the single subprocess importer" test + docstring updates).
No Phase 1 file modified. `guard.py` not touched in this PR2 slice.
Full suite: 146 passed, 1 deselected (`mt5live`). `ruff check backend/`: all checks passed.
`launch()` honors the FORWARD CONSTRAINT from `rtb-mt5/phase2-guard-hardening`:
independently re-verifies `os.path.realpath(approved.path)` against the research
prefix at spawn time, never trusting the token blindly.
