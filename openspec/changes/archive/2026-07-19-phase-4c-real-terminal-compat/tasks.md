# Tasks: Phase 4c — Real MT5 Terminal Compatibility

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~450-600 (report.py 408-line rewrite + test retargets); PR2 ~150-250; PR3 ~40-60; PR4 ~150-220 |
| 400-line budget risk | High (PR1 alone exceeds budget) |
| Chained PRs recommended | Yes |
| Suggested split | PR1 → PR2 → PR3 → PR4 |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|------------------|--------------------|
| 1 | HTMLParser-based report parser, real fixture, fail-closed negative fixture | PR1 | `pytest backend/tests/test_tester_report.py backend/tests/test_tester_pipeline.py backend/tests/test_tester_e2e.py backend/tests/test_campaign_integration.py -v` | N/A — no live terminal available; validated via captured `real_backtest_report.htm` + synthetic doubles | Revert `report.py` + fixture rename independently; other modules untouched |
| 2 | Runner Expert/portable/path/report-location fixes | PR2 | `pytest backend/tests/test_tester_backtest.py backend/tests/test_tester_structural_guard.py -v` | N/A — FakeRunner only, no live terminal | Revert `backtest.py`/`process.py` launch-arg changes; parser (PR1) unaffected |
| 3 | Cold-start `portable=True` + extended IPC timeout | PR3 | `pytest backend/tests/test_mt5client_connection.py -v` | N/A — mocked `initialize()`, no live terminal | Revert `connection.py`/`types.py` config fields only |
| 4 | Isolation-safe preflight (refuse foreign, never kill) | PR4 | `pytest backend/tests/test_tester_structural_guard.py backend/tests/test_tester_process.py -v` | N/A — fake ProcessLister + kill spy, no live terminal | Revert preflight block in `process.py`; `launch()` core spawn path unaffected |

## Phase 1: Report Parser Rewrite (PR1) — backtest-report-parsing

- [x] 1.1 `git mv backend/tests/fixtures/tester_reports/real_backtest_report.xml real_backtest_report.htm` (no git repo here; done via copy+remove, byte-identical — sha256 confirmed)
- [x] 1.2 RED: rewrite happy-path assertions in `test_tester_report.py` against `.htm` fixture (all 6 required metrics + drawdown abs/pct + deals incl. leading balance row skip)
- [x] 1.3 RED: `sample_backtest_report.xml` (donor SpreadsheetML) now raises `ReportParseError` (negative fixture)
- [x] 1.4 RED: synthetic HTML missing one required label raises `ReportParseError`
- [x] 1.5 RED: truncated/malformed HTML raises `ReportParseError`
- [x] 1.6 RED: space-separator ("10 000.00") parses; comma-grouped value rejected
- [x] 1.7 GREEN: rewrite `report.py` as `HTMLParser` table-model (tables→rows→cells); reuse `_decode_report_bytes` unchanged (plus a decode-robustness fix — BOM-detected decode paths now wrap `UnicodeDecodeError` into `ReportParseError`, needed for the truncated-file RED test); keep dataclasses/`parse_report()` signature
- [x] 1.8 GREEN: exact-label metric extraction, left-to-right adjacency, up to 3 pairs/row, colspan-proof, Total Trades/Deals disambiguation (Total Deals: deliberately not in the required-label whitelist, so it never collides with Total Trades:)
- [x] 1.9 GREEN: number parsing strips U+0020/U+00A0/U+202F/U+2009; rejects comma-grouped (including WITH a decimal point — spec's tightened rule; updated pre-existing `test_tester_report_thousands_separator.py` accordingly, see Deviations)
- [x] 1.10 GREEN: Deals extraction — marker row, header row, 13-cell rows, balance-row skip (validate-then-skip, anomalous balance row raises), short-row terminator, Orders table ignored
- [ ] 1.11 GREEN: locate/record sibling PNG filenames (no metric parsing) — DEFERRED, see Deviations in apply-progress
- [x] 1.12 Retarget fixture path in `test_tester_pipeline.py`, `test_tester_e2e.py` (no fixture reference existed — no change needed), `test_campaign_integration.py`
- [x] 1.13 Run Unit-1 focused command; all green (49 passed, 1 deselected)

## Phase 2: Runner Fixes (PR2) — backtest-single-run + tester-process-control

- [x] 2.1 RED: `Expert=` relativized to `MQL5\Experts`; non-relativizable path raises `BacktestError`
- [x] 2.2 RED: `/portable` present on every launch command
- [x] 2.3 RED: job/log/`Report=`/`/config:` paths are absolute
- [x] 2.4 RED: produced `<name>.htm` resolved relative to data dir; sibling PNGs copied to `job_dir`
- [x] 2.5 GREEN: `backtest.py` relativizes `Expert=` via `.relative_to(terminal_dir/"MQL5"/"Experts")`, `ValueError` → `BacktestError`
- [x] 2.6 GREEN: `process.py` `launch(..., portable: bool = True)` appends `/portable` at choke point; job/log/config paths absolute
- [x] 2.7 GREEN: `backtest.py` bare unique `Report=` name; post-exit resolve `<name>.htm` under `realpath(approved.path).parent`; copy `.htm`+PNGs into `job_dir`; return `job_dir/report.htm`
- [x] 2.8 Run Unit-2 focused command; structural guard still passes

## Phase 3: Cold-Start Connection (PR3) — mt5-readonly-client

- [x] 3.1 RED: cold-start `connect()` passes `portable=True` + configured IPC timeout to `initialize()`
- [x] 3.2 RED: delayed-but-within-extended-timeout success (mocked)
- [x] 3.3 GREEN: `types.py` adds `timeout_ms: int = 120_000` to `TerminalConnectionConfig` (see Deviations in apply-progress — no `portable` field added; `connect()` hardcodes `portable=True` per this apply's explicit scope + spec's "MUST pass portable=True")
- [x] 3.4 GREEN: `connection.py` passes hardcoded `portable=True` + `timeout=cfg.timeout_ms` through to `initialize()`
- [x] 3.5 Run Unit-3 focused command

## Phase 4: Isolation-Safe Preflight (PR4) — tester-process-control

- [x] 4.1 RED: kill-spy — foreign running terminal → `ForeignTerminalRunningError`; kill never invoked
- [x] 4.2 RED: own tracked PID — bounded wait then refuse if still busy
- [x] 4.3 RED: extend the no-kill structural gate (`test_process_kill_isolation_guard.py`) to cover the new enumeration path (read-only, no kill) — see apply-progress Deviations for the file-naming correction (task text said `test_tester_structural_guard.py`; the actual no-kill gate lives in `test_process_kill_isolation_guard.py`)
- [x] 4.4 GREEN: `process.py` `ProcessLister` Protocol; production `PowerShellProcessLister` (`Get-CimInstance Win32_Process`, read-only)
- [x] 4.5 GREEN: `_SPAWNED_PIDS` own-process registry on `SubprocessRunner`
- [x] 4.6 GREEN: wire detect-and-refuse preflight into `launch()` pre-spawn; realpath-casefold match; foreign → refuse only, never kill/signal
- [x] 4.7 Run Unit-4 focused command; confirm no regression to Phase 1 safety code or WU-2/4b transaction-isolation code
