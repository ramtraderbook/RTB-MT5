# Delta for backtest-report-parsing

## ADDED Requirements

### Requirement: Report Format Is Lenient HTML, Not SpreadsheetML XML

The parser MUST read the real MT5 Strategy Tester report as UTF-16LE-with-BOM lenient HTML (unclosed tags tolerated, e.g. via stdlib `html.parser`), not as well-formed SpreadsheetML XML. It MUST NOT use an XML parser that rejects unclosed/mismatched tags.

#### Scenario: real fixture decodes and parses without an XML well-formedness error

- GIVEN `real_backtest_report.htm`, a UTF-16LE+BOM HTML file with unclosed `<tr>`/`<td>` tags
- WHEN the parser processes it
- THEN it decodes and parses successfully, producing a metrics record — no "mismatched tag" or XML well-formedness error is raised

### Requirement: Results Grid Extracted By Exact Label, Up To Three Pairs Per Row

The parser MUST extract Results-section metrics by exact label text (`Total Net Profit:`, `Gross Profit:`, `Gross Loss:`, `Profit Factor:`, `Expected Payoff:`, `Total Trades:`, `Total Deals:`), reading each `<tr>` as up to three label/value column pairs, respecting `colspan`.

#### Scenario: metrics extracted from the three-pairs-per-row Results grid

- GIVEN the real fixture's Results grid, where one row holds `Total Net Profit:`, `Balance Drawdown Absolute:`, and `Equity Drawdown Absolute:` as three separate label/value pairs
- WHEN the parser processes the Results section
- THEN all three values are extracted correctly and attributed to their own labels, not conflated

### Requirement: Balance Drawdown Maximal Parsed As Absolute-And-Percent Pair

The parser MUST parse `Balance Drawdown Maximal:` values in the form `"<abs> (<pct>%)"` into a numeric absolute value and a numeric percent value.

#### Scenario: drawdown maximal value split into absolute and percent

- GIVEN the fixture value `"5.06 (0.05%)"` for `Balance Drawdown Maximal:`
- WHEN the parser processes this field
- THEN it yields absolute `5.06` and percent `0.05` as distinct numeric fields

### Requirement: Deals Table Leading Balance Row And Extra Orders Table Are Handled

The parser MUST validate the Deals table's LEADING row (position 0) when it is a `balance`-type row (empty `Symbol`, `Order`, and `Volume` columns) and then SKIP it — the initial-deposit row is not a trade and MUST NOT appear in the returned deal records. A `balance`-type row that is NOT the leading row is a legitimate mid-run balance operation (e.g. an EA calling `TesterDeposit()`/`TesterWithdrawal()`) and MUST be INCLUDED in the returned deal records as an ordinary `TesterDeal` (with `type="balance"` and its `Symbol`/`Order`/`Volume` columns defaulted from their legitimately-empty cells) — it MUST NOT be refused or silently dropped. The parser MUST NOT treat the separate `Orders` table (present between Results and Deals) as deal records; its presence MUST NOT break Deals extraction.

(Note: an earlier draft of this requirement described the leading balance row as being RETURNED as a deal record; a later revision instead had the parser fail closed on any non-leading balance row. The shipped implementation VALIDATES-then-SKIPS only the leading row and INCLUDES every non-leading balance row as a normal deal record — over-strict fail-closed behavior on a non-leading balance row was itself a phase-4c review-backlog regression against a legitimate EA input, corrected in the softening pass; see `rtb.tester.report._maybe_parse_deal_row()`'s own docstring.)

#### Scenario: leading balance deal row is validated then skipped

- GIVEN the fixture Deals table's first row, type `balance`, with empty `Symbol`, `Order`, and `Volume` cells
- WHEN the parser extracts deals
- THEN this row is validated (its `Symbol`/`Order`/`Volume` columns are confirmed empty) and then SKIPPED — it does not appear in the returned `deals` tuple, and the first returned deal is the report's first genuine trade

#### Scenario: a non-leading balance-type row is included as a deal record

- GIVEN a Deals table where a `type="balance"` row appears AFTER the leading row (not at position 0), recording a mid-run `TesterDeposit()`/`TesterWithdrawal()` operation
- WHEN the parser extracts deals
- THEN this row is INCLUDED in the returned `deals` tuple as an ordinary `TesterDeal` with `type="balance"` — it is neither refused with `ReportParseError` nor silently dropped

#### Scenario: Orders table does not pollute Deals extraction

- GIVEN a fixture containing both an `Orders` table and a `Deals` table
- WHEN the parser extracts deals
- THEN only rows from the `Deals` table appear in the returned deal records; no `Orders` row is present

### Requirement: Total Trades Is Required; Total Deals Is Optional And Distinct

`Total Trades:` MUST be present and MUST be extracted as a required metric; its absence is a fail-closed error. `Total Deals:` MAY be captured when present but MUST NOT be required, and MUST be tracked as a field distinct from `Total Trades` (different MT5 concepts).

#### Scenario: report missing Total Trades fails closed

- GIVEN a report with every required metric except `Total Trades:`
- WHEN the parser processes it
- THEN it raises an explicit parse error and returns no metrics result

#### Scenario: Total Deals captured separately from Total Trades

- GIVEN the real fixture with `Total Trades: 1` and `Total Deals: 2`
- WHEN the parser processes the Results section
- THEN both values are present in the metrics record as distinct fields with their own values

### Requirement: Sibling PNG Artifacts Are Located And Copied By The Runner, Not The Parser

Sibling PNG chart images referenced by a report (e.g. balance graph, holding-time graph) MUST be located and copied out of the terminal's own data directory by the backtest RUNNER (`rtb.tester.backtest.run_backtest()`), as a filesystem side effect alongside the report copy — never by `rtb.tester.report.parse_report()`, which is a pure, side-effect-free parser over an already-produced report file and MUST NOT touch the filesystem beyond reading the one report path it is given, and MUST NOT record PNG file names as parser output.

(Note: an earlier draft of this requirement assigned PNG location/recording to the PARSER. The shipped implementation instead performs this in the RUNNER, via `terminal_dir.glob(f"{report_name}*.png")` in `backtest.py` — this wording is corrected to match shipped behavior. `run_backtest()` also deletes the originals out of the terminal directory once safely copied, per `tester-process-control`/`backtest-single-run`'s own artifact-cleanup behavior.)

#### Scenario: sibling PNG files are copied out by the runner, not recorded by the parser

- GIVEN a completed backtest run whose terminal data directory contains `report_<id>.htm` plus sibling `report_<id>-hst.png`/`report_<id>-mfemae.png` chart files
- WHEN `run_backtest()` completes
- THEN the report and every sibling PNG are copied into the job directory, and `parse_report()` — called separately, only against the copied `.htm` file — never inspects, locates, or records any PNG file name as part of its `BacktestReport`/`BacktestMetrics` result

### Requirement: Supported Format Is English-Locale MT5 Build 5833; Others Fail Closed

The parser MUST support only the English-locale MT5 Strategy Tester HTML report as emitted by build 5833. A report using different labels (non-English locale) or an unrecognized layout MUST fail closed with an explicit error rather than attempt best-effort extraction.

#### Scenario: non-English-label report fails closed

- GIVEN a report file whose Results labels are not the expected English strings (e.g. a different-locale build)
- WHEN the parser processes it
- THEN it raises an explicit parse error and returns no metrics result — it does not guess field mappings

## MODIFIED Requirements

### Requirement: Malformed or Unrecognized Reports Fail Explicitly

The parser MUST raise an explicit parse error (`ReportParseError` or equivalent) when the report is missing, empty, does not match the expected lenient-HTML structure, is missing any required metric label, or matches an unsupported locale/build layout. It MUST NEVER return partial or default-filled results — fail-closed applies to every required metric, not only to gross structural failure.
(Previously: covered only missing/empty/non-XML-structure failures; now explicitly covers missing individual required metrics and unsupported locale/build as fail-closed conditions, aligned with the lenient-HTML format.)

#### Scenario: malformed report raises

- GIVEN a truncated or unparseable report file
- WHEN the parser processes it
- THEN it raises an explicit parsing error and returns no metrics/deals result

#### Scenario: any single missing required metric raises

- GIVEN a report with every required metric present except one (e.g. `Profit Factor:` absent)
- WHEN the parser processes it
- THEN it raises an explicit parse error and returns no metrics result — it does not return a partial record with the missing field defaulted or omitted

### Requirement: Ambiguous Grouped-Separator Numbers Fail Closed

The confirmed real-terminal number format uses a SPACE as the thousands separator (e.g. `"10 000.00"`), which the parser MUST recognize and parse correctly. A numeric field value using a comma as a grouping separator (e.g. `"1,234"` or `"1,234.56"`) does not match the confirmed real format; the parser MUST reject such values with an explicit parsing error rather than silently accepting an unconfirmed convention.
(Previously: comma-grouped values without a decimal point were rejected as ambiguous, while comma-with-decimal values were accepted as US-style grouping, pending confirmation of the real separator; now the real separator is confirmed as space, and comma-grouped values of any form are rejected as unsupported.)

#### Scenario: space thousands-separator parses correctly

- GIVEN a report field value `"10 000.00"` (space-grouped, from the real fixture's Initial Deposit)
- WHEN the parser processes it
- THEN it is accepted and parsed as `10000.00`

#### Scenario: comma-grouped value is rejected

- GIVEN a report field value `"1,234.56"` or `"1,234"`
- WHEN the parser processes it
- THEN it raises an explicit parsing error — comma grouping is not the confirmed real-terminal format

#### Scenario: plain ungrouped number still parses

- GIVEN a report field value `"1234"` with no separator
- WHEN the parser processes it
- THEN it is accepted and parsed as `1234`

### Requirement: Parser Tests Are Fixture-Based

Parser behavior MUST be validated against the captured real-report fixture `backend/tests/fixtures/tester_reports/real_backtest_report.htm` (renamed from `.xml`, actual content is HTML) rather than synthetic assumptions about the report format. Tests MUST run without a live terminal.
(Previously: referenced a generically-named fixture directory without specifying the real fixture's file name or format; now pins the exact renamed `.htm` fixture as the primary regression source.)

#### Scenario: fixture regression coverage against the real report

- GIVEN `real_backtest_report.htm`
- WHEN the parser test suite runs
- THEN all required metrics and the Deals list (the leading balance row validated and skipped, per "Deals Table Leading Balance Row And Extra Orders Table Are Handled") are extracted and asserted against recorded expected values — with no live MT5 terminal involved
