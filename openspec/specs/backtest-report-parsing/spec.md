# backtest-report-parsing Specification

## Purpose

Parses a completed Strategy Tester report into structured metrics and per-deal records. Targets the tester's structured (XML) output where feasible; parser tests are fixture-based against captured real reports.

## Requirements

### Requirement: Parser Produces Structured Metrics From a Report

The parser MUST convert a report file into a frozen metrics record (e.g., net profit, drawdown, profit factor, trade count) usable without further string parsing by callers.

#### Scenario: metrics extracted from fixture report

- GIVEN a fixture report file captured from a real Strategy Tester run
- WHEN the parser processes it
- THEN it returns a metrics record with the expected field values matching the fixture

### Requirement: Parser Produces Per-Deal Records

The parser MUST extract the report's deal list into a sequence of frozen per-deal records (e.g., time, symbol, type, volume, price, profit).

#### Scenario: deals extracted from fixture report

- GIVEN a fixture report with N recorded deals
- WHEN the parser processes it
- THEN it returns exactly N deal records with fields matching the fixture data

### Requirement: Ambiguous Grouped-Separator Numbers Fail Closed

A numeric field value matching the ambiguous grouped-comma pattern (digits, a comma, exactly three trailing digits, and NO decimal point — e.g. `"1,234"`) is ambiguous between a thousands-grouped integer and an alternate locale convention. The parser MUST reject such a value with an explicit parsing error rather than silently guessing either interpretation. The true real-terminal number format will be confirmed later against a captured report; until then, ambiguous values fail closed.

#### Scenario: ambiguous grouped number is rejected

- GIVEN a report field value `"1,234"` with no decimal point
- WHEN the parser processes it
- THEN it raises an explicit parsing error and returns no metrics/deals result for that field — it MUST NOT silently interpret it as `1234`

#### Scenario: unambiguous decimal-grouped value still parses

- GIVEN a report field value `"1,234.56"` (comma grouping WITH a decimal point)
- WHEN the parser processes it
- THEN it is accepted and parsed as `1234.56`, since the decimal point removes the ambiguity

#### Scenario: plain ungrouped number still parses

- GIVEN a report field value `"1234"` with no separator
- WHEN the parser processes it
- THEN it is accepted and parsed as `1234`

### Requirement: Malformed or Unrecognized Reports Fail Explicitly

The parser MUST raise an explicit parse error when the report is missing, empty, or does not match the expected structured format; it MUST NOT return partial or default-filled results silently.

#### Scenario: malformed report raises

- GIVEN a truncated or non-XML report file
- WHEN the parser processes it
- THEN it raises an explicit parsing error and returns no metrics/deals result

### Requirement: Parser Tests Are Fixture-Based

Parser behavior MUST be validated against captured real-report fixtures rather than synthetic assumptions about the report format.

#### Scenario: fixture regression coverage

- GIVEN the fixture directory containing one or more captured real reports
- WHEN the parser test suite runs
- THEN each fixture is parsed and asserted against its recorded expected metrics/deals
