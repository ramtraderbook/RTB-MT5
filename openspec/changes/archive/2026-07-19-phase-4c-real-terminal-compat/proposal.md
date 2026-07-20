# Proposal: Phase 4c — Real MT5 Terminal Compatibility

## Intent

Real-terminal validation (C:\MT5\Research-01, Darwinex demo, build 5833) proved the tester pipeline does not work against a real MT5: the report parser targets SpreadsheetML XML but MT5 emits lenient HTML `.htm` (UTF-16LE+BOM, unclosed tags), and the runner has six concrete launch/path/connection bugs (incident/findings #2882). Fix all of them so the pipeline runs end-to-end against a real terminal — without ever violating the terminal-isolation invariant.

## Scope

### In Scope
- Rewrite `rtb.tester.report` on a lenient HTML parser (stdlib `html.parser`, not `xml.etree`): UTF-16LE+BOM; Results grid with up to 3 label/value pairs per `<tr>` + colspan; exact labels (`Total Net Profit:`, `Gross Profit:`, `Gross Loss:`, `Profit Factor:`, `Expected Payoff:`, `Total Trades:`, distinct `Total Deals:`); `Balance Drawdown Maximal:` = `5.06 (0.05%)` form; space thousands-separator (`10 000.00`); Deals table with leading `balance` deal (empty symbol/order); skip the extra `Orders` table. Fail-closed on genuinely malformed input.
- Runner fixes: `Expert=` relative to `MQL5\Experts`; `/portable` on terminal launch; absolute job/log/report paths for MetaEditor/terminal; locate the real `.htm` produced relative to the terminal data dir (+ sibling PNGs); `connection.connect()` with `portable=True` + longer IPC timeout (fixes `-10005`).
- Already-running-terminal guard: detect-and-refuse (or wait for our own PID); NEVER kill by image name or touch foreign terminals (invariant from incident #2882).
- Adopt `backend/tests/fixtures/tester_reports/real_backtest_report.xml` (real HTML content) as the primary parser fixture; test suite runs against the real format.

### Out of Scope
- Job-dir cleanup + analytics test-coverage tail (later pass).
- Live re-validation against the real terminal (after this lands, isolation enforced).

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `backtest-report-parsing`: parse real MT5 HTML `.htm` reports instead of SpreadsheetML XML; fail-closed unchanged.
- `backtest-single-run`: relative `Expert=`, `/portable`, absolute paths, resolve actual `.htm` in data dir.
- `tester-process-control`: already-running detection refuses/waits; PID-only, never image-name kill.
- `mt5-readonly-client`: cold-start connect with `portable=True` + extended IPC timeout.

## Approach

Parser: stream-decode UTF-16LE, feed `html.parser` subclass building table models, then extract Results/Deals by exact labels; strict on missing required metrics. Runner: path normalization at the config_gen/process boundary; report resolution searches the terminal data dir. Guard: preflight PID check, fail-closed refusal.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/tester/report.py` | Rewritten | HTML parser |
| `backend/src/rtb/tester/{config_gen,process,backtest,pipeline}.py` | Modified | Path/launch/report-location fixes |
| `backend/src/rtb/mt5 connection module` | Modified | portable + IPC timeout |
| `backend/tests/fixtures/tester_reports/` | Modified | Real fixture primary |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Guard change violates isolation | Low | Detect-and-refuse only; explicit test; JD+4R review |
| Lenient parser accepts garbage | Med | Required-metric whitelist, fail-closed tests |
| Report layout varies by build/locale | Med | Exact-label anchors; fail-closed on miss |

## Rollback Plan

Revert the change commits; old XML parser and runner behavior restore cleanly (no schema/data migration involved).

## Dependencies

- Real fixture already captured; incident #2882 safeguards are binding constraints.

## Success Criteria

- [ ] Parser extracts all required metrics from the real fixture; fail-closed tests pass.
- [ ] Runner emits relative `Expert=`, `/portable`, absolute paths; resolves produced `.htm`.
- [ ] Already-running guard never kills foreign processes (test-enforced).
- [ ] Full JD + 4R iterate-to-green clean; no-trade, guard fail-closed, OOS lock intact.
