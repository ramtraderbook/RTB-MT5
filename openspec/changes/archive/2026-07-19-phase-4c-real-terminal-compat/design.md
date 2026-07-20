# Design: Phase 4c — Real MT5 Terminal Compatibility

## Technical Approach

Rewrite `rtb.tester.report` as a tolerant HTML table-model parser (stdlib `html.parser.HTMLParser` subclass) keeping the existing `BacktestReport`/`BacktestMetrics`/`TesterDeal` dataclasses and `parse_report()` signature unchanged. Fix the six runner/connection bugs found in incident #2882 at the `backtest.py`/`process.py`/`connection.py` boundaries. Add a detect-and-refuse already-running preflight inside `process.launch()` that never kills anything. Everything is unit-testable against the captured real fixture plus fakes; live re-validation happens after landing.

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| HTML parsing | `HTMLParser` subclass building tables→rows→cells (ordered cell-text lists) | `xml.etree` (real report is not well-formed XML: unclosed `<br>/<img>/<meta>`, unquoted attrs); lxml/bs4 (new dependency) | Stdlib, deterministic, tolerant of MT5's HTML 4.01; implicit-close `td`/`tr` on next start tag; `convert_charrefs=True` handles `&nbsp;` |
| Metric extraction | Scan rows BEFORE the `Deals` marker; exact-label cell (`_METRIC_LABELS`, unchanged) → value = next cell's text, left-to-right, up to 3 pairs/row | Column-index mapping | Colspan makes indices unstable; adjacency pairing matches real grid (`<td colspan="3">Label:</td><td><b>value</b></td>`); exact labels distinguish `Total Trades:`/`Total Deals:`, `Balance Drawdown Maximal:`/`Absolute:`/`Relative:` |
| Number normalization | Strip U+0020/U+00A0/U+202F/U+2009 in `_parse_float`; keep US comma-grouping rule and drawdown regex `<abs> (<pct>%)` (already space-tolerant) | Locale guessing | Real fixture uses SPACE grouping (`10 000.00`, `9 994.94`); fail-closed on anything else |
| Deals table | Marker = row whose sole non-empty cell is `Deals`; next row = header (case-insensitive, must contain all 13 `_DEAL_COLUMNS`, positional/dense). 13-cell data rows parsed; `type=="balance"` with empty symbol/order/volume → validated then SKIPPED; row with <13 cells and empty first cell (bold totals / spacer) terminates; anything else → `ReportParseError` | Emitting balance rows as `TesterDeal` | `TesterDeal.order/deal` are `int`; balance row has empty order — skipping keeps dataclass shapes unchanged; totals row has `colspan="8"` filler, never 13 cells |
| Orders table | Rows before the `Deals` marker are ignored by deal parsing (metric scan also stops at marker) | Parsing orders | Not needed by any consumer; tolerate, don't model |
| Encoding | Reuse existing `_decode_report_bytes` (BOM-first; real file is UTF-16LE+BOM); drop XML-declaration sniff branch | New decoder | Already correct and tested |
| Report location | `Report=` gets a bare unique name (`report_<uuid8>`, no path); MT5 writes `<name>.htm` into the data dir = install dir under `/portable` = `Path(os.path.realpath(approved.path)).parent`. After exit: verify `<terminal_dir>/<name>.htm` exists, copy it + sibling `<name>*.png` into `job_dir`, return `job_dir/report.htm` | Absolute `Report=` path | Real terminal ignores the directory component and writes relative to data dir (incident #2882); copy-out preserves per-job isolation and determinism |
| `Expert=` | `backtest.py` computes `ex5.resolve().relative_to(terminal_dir/"MQL5"/"Experts")`; `ValueError` → `BacktestError` (fail-closed) | Absolute path | Terminal resolves `Expert=` relative to `MQL5\Experts` |
| `/portable` | New keyword `portable: bool = True` on `launch()`; appends `/portable` after `args` | Callers append it | Keeps the single choke point authoritative for launch shape (metaeditor accepts it too) |
| Absolute paths | `launch()`/`run_backtest()` resolve `jobs_root`, `job_dir`, ini path (`/config:<abs>`) via `.resolve()` | cwd-relative | Terminal's cwd differs from ours; relative `DEFAULT_JOBS_ROOT` broke real runs |
| Already-running guard | Preflight inside `launch()` before spawn: `ProcessLister` protocol (`list_processes(image_name) -> (pid, exe_path), ...`); production lister uses PowerShell `Get-CimInstance Win32_Process` (read-only, lives in `process.py` — sole subprocess module). Match by realpath-casefold exe path == our target. Own tracked PID (module registry `_SPAWNED_PIDS` maintained by `SubprocessRunner`) → bounded poll-wait for exit, then refuse if still alive. Foreign PID → raise `ForeignTerminalRunningError(ProcessLaunchError)` immediately. Preflight contains NO kill path | Kill-and-relaunch; image-name anything | Incident #2882 invariant: enumeration is read-only and feeds only refusal; `kill_tree` stays timeout-path-only, gated by `_refuse_if_not_own_spawn`. Non-matching exe paths (other installs) are ignored entirely — never touched |
| Cold start | `TerminalConnectionConfig` gains `portable: bool = False`, `timeout_ms: int = 120_000`; `connect()` passes `portable=`/`timeout=` to `initialize()` | Hardcode | Fixes `-10005` IPC timeout; config-driven, backward compatible (Protocol already `**kwargs`) |

## Data Flow

    run_backtest(approved, ex5)
      → expert_rel (vs terminal MQL5\Experts) + unique report name
      → write_tester_ini (abs Report name-only, abs job paths)
      → process.launch(): preflight(lister) → refuse | wait → spawn [exe /config:<abs.ini> /portable]
      → verify <terminal_dir>/<name>.htm → copy .htm+PNGs → job_dir
      → parse_report(job_dir/report.htm): decode UTF-16LE → HTML table model
        → metrics (rows before Deals marker) + deals (skip balance row) | ReportParseError

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/tester/report.py` | Rewrite | HTML parser per decisions above; dataclasses/API unchanged |
| `backend/src/rtb/tester/backtest.py` | Modify | Relative `Expert=`, report-name contract, copy-out, `_REPORT_FILENAME='report.htm'`, absolute paths |
| `backend/src/rtb/tester/process.py` | Modify | `/portable`, absolute `jobs_root`, `_SPAWNED_PIDS`, `ProcessLister` + preflight + `ForeignTerminalRunningError`; docstring invariant updated (read-only enumeration, refusal-only) |
| `backend/src/rtb/tester/config_gen.py` | Modify | Doc/contract only: `Report=` is a bare name; keys/allowlist unchanged |
| `backend/src/rtb/mt5client/connection.py`, `types.py` | Modify | `portable`/`timeout_ms` on config, passed to `initialize()` |
| `backend/tests/fixtures/tester_reports/real_backtest_report.xml` | Rename | → `real_backtest_report.htm` (primary fixture) |
| `backend/tests/fixtures/tester_reports/sample_backtest_report.xml` | Keep | Negative fixture: SpreadsheetML now raises `ReportParseError` |
| `backend/tests/test_tester_report.py`, `test_tester_pipeline.py`, `test_tester_e2e.py`, `test_campaign_integration.py` | Modify | Retarget to real `.htm` fixture / HTML-format doubles |

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit (parser) | All required metrics + 2 deals from real `.htm`; balance row skipped; totals row terminates; drawdown split; space separators; fail-closed: missing label, garbage value, no Deals marker, truncated file, SpreadsheetML input, empty file | Real fixture + small synthetic HTML fixtures |
| Unit (runner) | ini contains relative `Expert=`, name-only `Report=`; command ends `/portable`; abs `/config:`; report copy-out; missing `.htm` → `BacktestError` | `FakeRunner` capturing command/cwd; tmp terminal-dir tree with fake `.htm`/PNGs |
| Unit (guard) | Fake lister: foreign PID → `ForeignTerminalRunningError`, spy kill NEVER called; own tracked PID → wait then proceed/refuse; other install path → ignored | Fake `ProcessLister` + kill spy; structural guard tests extended (no image-name kill, preflight has no kill call site) |
| Unit (connection) | `initialize()` receives `portable=True`, `timeout=` | `FakeMT5` kwargs capture |
| Live | End-to-end real terminal | Deferred to post-landing re-validation |

## Threat Matrix

| Boundary | Applicability | Design response / RED tests |
|---|---|---|
| Documentation-like paths | N/A — no executable-file classification change | — |
| Git/commit/push/PR rows | N/A — no VCS automation | — |
| Process integration (spawn/kill/enumerate) | Applicable | Preflight enumeration is read-only; foreign PID → refusal, never kill (RED: spy-kill test); kill remains PID-scoped timeout-only (existing guards); `/portable` appended only at choke point (RED: command-shape test); `Report=`/`Expert=` values still control-char rejected (existing `config_gen` tests hold) |

## Migration / Rollout

No migration. Out of scope (deferred tail): job-dir cleanup, analytics coverage. Full Judgment Day + 4R + iterate-to-green after apply.

## Open Questions

- [ ] None blocking. Assumption to validate live: portable data dir == install dir for build 5833 (fail-closed copy-out step surfaces any drift as `BacktestError`).
