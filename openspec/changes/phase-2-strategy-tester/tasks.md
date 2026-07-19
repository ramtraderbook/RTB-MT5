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
| 1 | Foundation + fail-closed guard (`errors.py`, `guard.py`) | PR1 | `pytest backend/tests/test_tester_guard.py` | N/A — in-memory registry fixtures only | delete `rtb/tester/{__init__,errors,guard}.py` + test file |
| 2 | Choke-point process control (`process.py`, DI, structural scan) | PR2 | `pytest backend/tests/test_tester_process.py` | N/A — FakeRunner only, no real terminal | delete `rtb/tester/process.py` + test file |
| 3 | EA compilation (`compile.py`) | PR3 | `pytest backend/tests/test_tester_compile.py` | N/A — FakeRunner fixtures | delete `rtb/tester/compile.py` + test file |
| 4 | Backtest single run (`config_gen.py`, `backtest.py`) | PR4 | `pytest backend/tests/test_tester_backtest.py` | N/A — FakeRunner fixtures | delete `rtb/tester/{config_gen,backtest}.py` + test file |
| 5 | Report parsing (`report.py`, fixtures) | PR5 | `pytest backend/tests/test_tester_report.py` | N/A — pure fixture parsing | delete `rtb/tester/report.py` + fixtures |
| 6 | Integration, real-terminal E2E gate, structural re-check | PR6 | `pytest -m "not real_terminal"` | `pytest -m real_terminal` (manual, requires installed research terminal) | revert `__init__.py` API wiring + e2e test |

Units 3, 4, 5 may proceed in parallel once Unit 2 (choke point) merges — none of them launch a terminal before the guard exists.

## Phase 1: Foundation (sequential — blocks all else)

- [ ] 1.1 Create `backend/src/rtb/tester/__init__.py` (empty public API stub) and `errors.py`: `TesterError` base + `GuardRefusal`, `CompileError`, `BacktestError`, `ReportParseError`.
- [ ] 1.2 Create `backend/tests/test_tester_guard.py` using in-memory `rtb.registry.TerminalRegistry` fixtures (Phase 1 code untouched, read-only).

## Phase 2: Guard — Fail-Closed Choke Point (sequential, safety-critical, gates Phases 3-5)

- [ ] 2.1 [RED] Guard refuses `audit_readonly` demo and real terminals, and any non-research mode — fail closed, no exception path.
- [ ] 2.2 [RED] Guard refuses unknown/unregistered terminal id and registry-lookup errors — never defaults to authorized (ambiguous target).
- [ ] 2.3 [RED] Guard refuses research-mode entry whose resolved path is outside configured research-prefix (defense-in-depth).
- [ ] 2.4 [GREEN] Implement `backend/src/rtb/tester/guard.py`: `approve(registry, terminal_id, *, research_prefix) -> ApprovedTarget` (frozen dataclass), raising `GuardRefusal` per 2.1-2.3.
- [ ] 2.5 [RED] Create `backend/tests/test_tester_process.py`: structural-scan test asserting `subprocess` import and `terminal64`/`metaeditor64` literals appear only in `rtb/tester/process.py`.
- [ ] 2.6 [GREEN] Implement `backend/src/rtb/tester/process.py`: `ProcessRunner` Protocol, `ProcessResult`, `SubprocessRunner`; `launch(registry, terminal_id, tool, args, *, cwd, timeout_s)` calls `guard.approve()` then re-validates mode+prefix before spawning (single choke point, no bypass).
- [ ] 2.7 [RED] `FakeRunner`-injected test: `launch()` completes via fake only — zero real subprocess calls (ProcessRunner DI).
- [ ] 2.8 [RED] Timeout test: `FakeRunner` simulating non-exit — `launch()` terminates process, reports `timed_out=True`.
- [ ] 2.9 [RED] Isolation test: two jobs on same terminal get distinct working dirs under `backend/var/tester_jobs/{uuid}/`.
- [ ] 2.10 [RED] Non-zero exit test: `FakeRunner` exit code 1 — failure surfaced with exit code, stdout/stderr/log captured, not swallowed.
- [ ] 2.11 [GREEN] Complete `process.py` to satisfy 2.7-2.10.

## Phase 3: EA Compilation (depends on Phase 2)

- [ ] 3.1 [RED] Compile request targeting `audit_readonly` terminal — guard refuses, `FakeRunner` receives zero calls.
- [ ] 3.2 [RED] `FakeRunner` writes valid `.ex5` + log `0 errors`, exit 0 — success reported only after `.ex5` existence check.
- [ ] 3.3 [RED] `FakeRunner` exit 0 but no `.ex5` produced — failure ("output verification failed"), exit code not trusted alone.
- [ ] 3.4 [RED] `FakeRunner` log contains MetaEditor error line — `CompileError` includes extracted message(s).
- [ ] 3.5 [GREEN] Implement `backend/src/rtb/tester/compile.py`: `compile_ea()` via `process.launch(metaeditor64, /compile, /log)` + UTF-16LE log parse + `.ex5` verification.

## Phase 4: Backtest Single Run (depends on Phase 2; parallel with Phase 3)

- [ ] 4.1 [RED] `.ini` generator produces `[Tester]`-only section — no login/password/auto-trading keys.
- [ ] 4.2 [RED] `.set` generator output contains exactly the requested EA input keys/values.
- [ ] 4.3 [RED] Backtest targeting non-research terminal — guard refuses, `terminal64.exe` never launched.
- [ ] 4.4 [RED] `FakeRunner` exit 0 + report written — success only after report-file existence check.
- [ ] 4.5 [RED] `FakeRunner` exit 0, no report written — failure reported.
- [ ] 4.6 [GREEN] Implement `backend/src/rtb/tester/config_gen.py` (UTF-16LE `.ini`/`.set` writers) and `backtest.py` (`run_backtest()` via `process.launch`).

## Phase 5: Report Parsing (independent of guard/process — parallel-capable after Phase 1)

- [ ] 5.1 Commit fixture directory `backend/tests/fixtures/tester_reports/` with donor-format sample XML report(s), UTF-16LE encoded.
- [ ] 5.2 [RED] Parser returns frozen `BacktestMetrics` matching fixture values.
- [ ] 5.3 [RED] Parser returns exactly N frozen `TesterDeal` records matching fixture data.
- [ ] 5.4 [RED] Truncated/non-XML report raises `ReportParseError` — no partial or default-filled result.
- [ ] 5.5 [GREEN] Implement `backend/src/rtb/tester/report.py`: `xml.etree` SpreadsheetML parser, UTF-16LE read, frozen slotted `BacktestMetrics`/`TesterDeal`.

## Phase 6: Integration, E2E Gate, Cleanup (depends on Phases 2-5)

- [ ] 6.1 Wire `backend/src/rtb/tester/__init__.py` public API: `compile_ea`, `run_backtest`, error types, report types.
- [ ] 6.2 [RED->GREEN] Add `backend/tests/test_tester_e2e.py` marked `@pytest.mark.real_terminal`; confirm `pytest -m "not real_terminal"` passes with zero real terminal and the e2e test is skipped by default.
- [ ] 6.3 Re-run structural scan (2.5) after Phases 3-5 land — confirm zero unguarded spawn sites introduced by `compile.py`/`backtest.py`.
- [ ] 6.4 Verify no Phase 1 file was modified (diff check against `rtb.registry`/`rtb.permissions`).
