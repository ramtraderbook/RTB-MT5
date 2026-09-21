"""Backtest report parsing — REAL MT5 Strategy Tester HTML reports
(change `phase-4c-real-terminal-compat`, PR1).

This module NEVER launches a terminal — it is a pure, side-effect-free
parser over an already-produced report file
(`rtb.tester.backtest.run_backtest()`'s own output). It imports no
`subprocess`/`os.system`/`os.startfile`/... and contains no
research-terminal or MetaEditor executable-name literal (standing
structural no-unguarded-spawn gate,
`backend/tests/test_tester_structural_guard.py`).

## Format

MT5's Strategy Tester "Save as Report" writes lenient **HTML 4.01**
(`DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN"`), NOT
the SpreadsheetML (Excel 2003) XML dialect an earlier version of this
module assumed — confirmed against a genuinely captured real-terminal
report (`backend/tests/fixtures/tester_reports/real_backtest_report.htm`,
build 5833). The document is two sibling `<table>` elements: the first
holds the "Settings"/"Results" summary grid plus embedded chart
`<img>` references; the second holds an "Orders" table followed by the
"Deals" table, both introduced by a literal single-cell marker row
(`"Orders"`/`"Deals"`). There is no `ss:Index`/colspan-driven column
map to read — every row is parsed as a flat, ordered list of cell
texts, and label/value pairing is colspan-proof left-to-right
adjacency (a label cell's value is simply the NEXT cell in that same
row), matching real MT5 rows that commonly pack up to three
label/value pairs side by side.

Because the real format tolerates unclosed/implicitly-closed markup
(and to avoid a hard dependency this project does not otherwise need,
e.g. `lxml`/`bs4`), this parser is a small `html.parser.HTMLParser`
subclass (`_TableHTMLParser`) rather than an XML parser — it MUST NOT
reject a report merely because a `<tr>`/`<td>` was never explicitly
closed; it implicitly closes the currently-open cell/row whenever a
new sibling row/cell tag begins (mirroring how browsers/MT5 itself
render this markup).

## Encoding

MT5-written files are UTF-16LE with a byte-order mark (confirmed
against the real captured fixture). This module does not assume a
fixed encoding: it first checks for a UTF-16LE / UTF-16BE / UTF-8 byte
-order mark, then falls back to a legacy XML-declaration-style
`encoding=` sniff (harmless no-op for genuine HTML input, kept only
because it is a cheap defensive fallback for a hand-edited or
mislabeled file), and only then defaults to UTF-8 with a UTF-16LE
retry — robust to a report written in either encoding rather than
hard-coding one (see `_decode_report_bytes()`, UNCHANGED from the
previous SpreadsheetML-era implementation).

## Failure contract

Every failure path raises `ReportParseError` — malformed/truncated/
unreadable input, a missing `"Deals"` section marker/header, a missing
required summary metric, an unparseable metric value, an unrecognized
Deals row shape, or an unparseable individual deal field. There is no
partial/default-filled `BacktestMetrics`/`TesterDeal` returned on any
of these paths (spec `backtest-report-parsing`, requirement "Malformed
or unrecognized reports fail explicitly" — this now also fails closed
on an unsupported locale/build layout, since an unrecognized label
vocabulary simply never satisfies the required-metric whitelist).

## Number format

The confirmed real-terminal number format uses a SPACE (and, as cheap
insurance against locale variance, no-break space / narrow no-break
space / thin space) as the thousands-grouping separator (e.g.
`"10 000.00"`, `"9 994.94"`) — never a comma. Comma-grouped values
(`"1,234"`, `"1,234.56"`) are therefore never a recognized grouping
convention here and fail closed via the ordinary `float()` parse
failure, wrapped as `ReportParseError` — this parser never silently
guesses between a US-comma-grouped and a EU-decimal-comma reading.

## Leading "balance" deal row

The Deals table's first row is always a `type="balance"` row recording
the initial deposit (empty `Symbol`/`Order`/`Volume`/`Price`/
`Direction` columns) — it is not a trade. Per this change's design
decision, this row is VALIDATED (its `Symbol`/`Order`/`Volume` columns
really are empty) and then SKIPPED — it never appears in the returned
`deals` tuple. A `type="balance"` row that fails that validation (e.g.
a non-empty `Symbol`) is refused with `ReportParseError` rather than
silently guessed at.

SKIPPED does NOT mean discarded, as of the operator-metric-table change.
The row's `Balance` and `Time` cells are additionally parsed and returned
on `BacktestReport.opening_balance` / `opening_balance_at` — the account's
starting level and the moment the test opened. It is still not a deal and
still never enters `deals`; what changed is that a consumer walking the
balance series can now seed its running peak where the account actually
began instead of at the first deal's POST-COMMISSION balance, which is
already below it. Note the consequence for the failure contract above:
those two cells are now parsed strictly, so a leading balance row with a
malformed or empty `Balance`/`Time` is refused with `ReportParseError`
where it previously parsed clean. That widening is deliberate and
fail-closed — `_parse_balance_deal_row()` already demands a parseable
`Balance` of every NON-leading balance row — but it is a widening, and it
is recorded here rather than left for the next reader to discover.

A `type="balance"` row that is NOT the leading row is a legitimate
mid-run `TesterDeposit()`/`TesterWithdrawal()` operation, not the
initial deposit — it is INCLUDED in the returned `deals` tuple as an
ordinary `TesterDeal` (never refused, never silently dropped).

The Deals table's terminal bold "totals" row (fewer than 13 cells,
empty first cell) ends deal-row extraction; the sibling "Orders" table
(same document, before the "Deals" marker) is never mistaken for it —
it simply never matches the `"Deals"` sole-non-empty-cell marker rule.
"""

from __future__ import annotations

import codecs
import math
import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

from rtb.report_errors import ReportParseError

__all__ = ["BacktestMetrics", "BacktestReport", "TesterDeal", "TesterOrder", "parse_report"]

_DEAL_TIME_FORMAT = "%Y.%m.%d %H:%M:%S"

# Every required summary metric label, exactly as MT5 renders it
# (including the trailing colon). Missing ANY of these is a hard
# `ReportParseError` — never a partial `BacktestMetrics` (spec
# requirement "Malformed/unrecognized reports fail explicitly").
_REQUIRED_METRIC_LABELS = frozenset(
    {
        "Total Net Profit:",
        "Gross Profit:",
        "Gross Loss:",
        "Profit Factor:",
        "Expected Payoff:",
        "Total Trades:",
        "Balance Drawdown Maximal:",
    }
)

# `Total Deals:` — spec requirement "Total Trades Is Required; Total
# Deals Is Optional And Distinct": `Total Trades:` is required,
# `Total Deals:` (a different MT5 concept — trade count vs. individual
# buy/sell/balance deal count) is optional, captured on
# `BacktestMetrics.total_deals` (`None` when the report has no such
# label at all — phase-4c review backlog, WARNING fix reconciling this
# module with the OpenSpec delta's own "Total Deals captured
# separately" scenario).
_OPTIONAL_METRIC_LABELS = frozenset({"Total Deals:"})

# Every metric label `_extract_metric_pairs()` recognizes as a
# label/value pair — required ones are enforced present by
# `_parse_metrics()`; optional ones simply default to `None` if absent.
_METRIC_LABELS = _REQUIRED_METRIC_LABELS | _OPTIONAL_METRIC_LABELS

# Cap on the report file's size in bytes, checked BEFORE the whole file
# is ever loaded into memory (phase-4c review backlog, WARNING fix: no
# size bound previously — a hostile or corrupted multi-gigabyte file at
# this path would be read into memory in full by `_read_report_text()`
# before any parsing even begins). A genuine MT5 tester report is at
# most a few hundred KB, but a legitimate multi-year/high-frequency
# backtest report can run considerably larger — 256 MiB (bumped from an
# initial 64 MiB, phase-4c softening-pass fix) is generous headroom for
# that case while still ruling out an unbounded read.
_MAX_REPORT_SIZE_BYTES = 256 * 1024 * 1024

# Required deal columns, matched case-insensitively and POSITIONALLY
# against the header row that immediately follows the "Deals" marker
# row — the real Deals header is always exactly these 13 columns,
# dense (no merged/skipped cells), in this exact order.
_DEAL_COLUMNS = (
    "time",
    "deal",
    "symbol",
    "type",
    "direction",
    "volume",
    "price",
    "order",
    "commission",
    "swap",
    "profit",
    "balance",
    "comment",
)

_DRAWDOWN_PATTERN = re.compile(r"^\s*(-?[\d\s.,]+)\s*\(\s*(-?[\d.,]+)\s*%\s*\)\s*$")
_ENCODING_DECLARATION_PATTERN = re.compile(rb'encoding=["\']([\w-]+)["\']')

# Real MT5 thousands-grouping separators confirmed against the
# captured fixture (space, e.g. "10 000.00") plus close Unicode
# relatives (no-break space, narrow no-break space, thin space) kept
# as cheap defensive coverage for locale/font variance — NOT the
# comma. Comma-grouped values are deliberately NOT stripped here: they
# fall straight through to `float()` below and fail closed (spec
# requirement "Ambiguous grouped-separator numbers fail closed" —
# comma grouping is not the confirmed real-terminal format).
_THOUSANDS_SEPARATOR_CHARS = (
    "\u0020",  # SPACE -- the confirmed real-terminal separator
    "\u00a0",  # NO-BREAK SPACE
    "\u202f",  # NARROW NO-BREAK SPACE
    "\u2009",  # THIN SPACE
)

_CELL_TAGS = frozenset({"td", "th"})
_ROW_TAG = "tr"
_TABLE_TAG = "table"


@dataclass(frozen=True, slots=True)
class BacktestMetrics:
    """Summary metrics extracted from a tester report's Results grid
    (spec `backtest-report-parsing`, requirement "Parser produces
    structured metrics"). Read-only, same style as Phase 1's models —
    never partially filled: `parse_report()` either returns a
    complete instance or raises `ReportParseError`.

    `total_deals` (phase-4c review backlog, WARNING fix) is `Total
    Deals:` — a DIFFERENT MT5 concept from `total_trades` (individual
    buy/sell/balance deal count vs. round-trip trade count) — captured
    when the report has that label, `None` when it does not (spec
    requirement "Total Trades Is Required; Total Deals Is Optional And
    Distinct")."""

    total_net_profit: float
    gross_profit: float
    gross_loss: float
    profit_factor: float
    expected_payoff: float
    total_trades: int
    max_drawdown: float
    max_drawdown_percent: float
    total_deals: int | None = None


@dataclass(frozen=True, slots=True)
class TesterDeal:
    """One row of the tester report's `Deals` table (spec
    `backtest-report-parsing`, requirement "Parser produces per-deal
    records"). Read-only, same style as `BacktestMetrics` above."""

    time: datetime
    deal: int
    symbol: str
    type: str
    direction: str
    volume: float
    price: float
    order: int
    commission: float
    swap: float
    profit: float
    balance: float
    comment: str


@dataclass(frozen=True, slots=True)
class TesterOrder:
    """One Orders-table record with optional MT5 position/deal linkage."""

    time: datetime
    ticket: int
    symbol: str
    type: str
    state: str
    price: float
    stop_loss: float | None
    take_profit: float | None
    position: int | None = None
    deal: int | None = None


@dataclass(frozen=True, slots=True)
class BacktestReport:
    """The complete parsed report: summary metrics plus every deal, in
    document order. The sole return type of `parse_report()`."""

    metrics: BacktestMetrics
    deals: tuple[TesterDeal, ...]
    opening_balance: float | None = None
    opening_balance_at: datetime | None = None
    orders: tuple[TesterOrder, ...] = ()
    orders_evidence_complete: bool = False
    """The Deals table's LEADING `type="balance"` deposit row -- the
    account's starting level and the moment the test opened.

    That row is deliberately absent from `deals` (it is not a trade, and
    that contract is unchanged), but a consumer walking the balance
    series for a drawdown or a stagnation span needs where the account
    STARTED: without it the running peak seeds at the first deal's
    post-commission balance, which is already below the opening level, so
    a decline from the real start is invisible. Both are `None` for a
    report whose Deals table has no leading balance row -- optional with
    a default so every existing `BacktestReport(...)` construction site
    keeps working unchanged.
    """


class _TableHTMLParser(HTMLParser):
    """Tolerant table-model parser: `<table>` -> `<tr>` -> ordered
    cell-text list, FLATTENED across every `<table>` in the document
    (mirrors the previous XML implementation's `root.iter()` over
    every `Row` element regardless of nesting) — the real report's
    Results and Deals grids live in separate sibling `<table>`
    elements, and a single flattened, document-order row list keeps
    every downstream scan (metrics-before-marker, deals-after-header)
    simple and order-preserving.

    Implicitly closes the currently-open cell/row whenever a new
    sibling `<tr>`/`<td>`/`<th>` begins, so a report with an unclosed
    `<tr>` or `<td>` (real MT5 HTML is HTML 4.01, not XHTML — some
    exports omit closing tags) is still parsed correctly rather than
    losing or merging cell content.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._table_depth = 0
        self._current_row: list[str] | None = None
        self._current_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == _TABLE_TAG:
            self._close_row()
            self._table_depth += 1
        elif tag == _ROW_TAG:
            self._close_row()
            if self._table_depth > 0:
                self._current_row = []
        elif tag in _CELL_TAGS:
            self._close_cell()
            if self._current_row is not None:
                self._current_cell = []
        elif tag == "br" and self._current_cell is not None:
            # A line break inside a cell is rendered whitespace, not
            # nothing — insert a separator so two visually-distinct
            # lines never accidentally concatenate into one token.
            self._current_cell.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Tolerates XHTML-style self-closed tags (`<br/>`) exactly as
        # their non-self-closed HTML 4.01 equivalent.
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _CELL_TAGS:
            self._close_cell()
        elif tag == _ROW_TAG:
            self._close_row()
        elif tag == _TABLE_TAG:
            self._close_row()
            if self._table_depth > 0:
                self._table_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._current_cell is not None:
            self._current_cell.append(data)

    def close(self) -> None:
        self._close_row()
        super().close()

    def _close_cell(self) -> None:
        if self._current_cell is not None and self._current_row is not None:
            self._current_row.append("".join(self._current_cell).strip())
        self._current_cell = None

    def _close_row(self) -> None:
        self._close_cell()
        if self._current_row is not None:
            self.rows.append(self._current_row)
        self._current_row = None


def _decode_report_bytes(raw: bytes, *, path: object) -> str:
    if raw.startswith(codecs.BOM_UTF16_LE):
        try:
            return raw.decode("utf-16-le")
        except UnicodeDecodeError as exc:
            raise ReportParseError(
                f"report at {path!r} has a UTF-16LE byte-order mark but its "
                f"bytes cannot be decoded as UTF-16LE (truncated/corrupt "
                f"file?): {exc}"
            ) from exc
    if raw.startswith(codecs.BOM_UTF16_BE):
        try:
            return raw.decode("utf-16-be")
        except UnicodeDecodeError as exc:
            raise ReportParseError(
                f"report at {path!r} has a UTF-16BE byte-order mark but its "
                f"bytes cannot be decoded as UTF-16BE (truncated/corrupt "
                f"file?): {exc}"
            ) from exc
    if raw.startswith(codecs.BOM_UTF8):
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ReportParseError(
                f"report at {path!r} has a UTF-8 byte-order mark but its "
                f"bytes cannot be decoded as UTF-8 (truncated/corrupt "
                f"file?): {exc}"
            ) from exc

    declared_encoding = _sniff_xml_declared_encoding(raw)
    if declared_encoding is not None:
        try:
            return raw.decode(declared_encoding)
        except (LookupError, UnicodeDecodeError) as exc:
            raise ReportParseError(
                f"report at {path!r} declares XML encoding {declared_encoding!r} "
                f"but its bytes cannot be decoded as such: {exc}"
            ) from exc

    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("utf-16-le")
        except UnicodeDecodeError as exc:
            raise ReportParseError(
                f"report at {path!r} could not be decoded as UTF-8, UTF-16LE, "
                f"or UTF-16BE, and has no byte-order mark or usable XML "
                f"encoding declaration: {exc}"
            ) from exc


def _sniff_xml_declared_encoding(raw: bytes) -> str | None:
    match = _ENCODING_DECLARATION_PATTERN.search(raw[:200])
    if match is None:
        return None
    return match.group(1).decode("ascii", errors="ignore")


def _read_report_text(path: str | Path) -> str:
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ReportParseError(f"report at {path!r} could not be read: {exc}") from exc

    if size > _MAX_REPORT_SIZE_BYTES:
        raise ReportParseError(
            f"report at {path!r} is {size} bytes, exceeding the "
            f"{_MAX_REPORT_SIZE_BYTES}-byte size bound for a genuine MT5 "
            "tester report; refusing to load the whole file into memory "
            "(phase-4c review backlog, size-bound fail-closed fix)."
        )

    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ReportParseError(f"report at {path!r} could not be read: {exc}") from exc

    if not raw:
        raise ReportParseError(f"report at {path!r} is empty; nothing to parse.")

    return _decode_report_bytes(raw, path=path)


def _parse_html_rows(text: str, *, path: object) -> list[list[str]]:
    parser = _TableHTMLParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:  # noqa: BLE001 — html.parser is lenient by
        # design and rarely raises; this is a last-resort fail-closed
        # guard against a genuinely pathological input, not the normal
        # error path (spec requirement "Malformed/unrecognized reports
        # fail explicitly").
        raise ReportParseError(f"report at {path!r} could not be parsed as HTML: {exc}") from exc
    return parser.rows


def _find_deals_marker(rows: list[list[str]], *, path: object) -> int:
    for index, row in enumerate(rows):
        non_empty = [cell for cell in row if cell.strip()]
        if len(non_empty) == 1 and non_empty[0].strip() == "Deals":
            return index
    raise ReportParseError(
        f"report at {path!r} has no 'Deals' section marker row; not a "
        "recognized MT5 tester report structure."
    )


def _find_orders_marker(rows: list[list[str]]) -> int | None:
    for index, row in enumerate(rows):
        non_empty = [cell for cell in row if cell.strip()]
        if len(non_empty) == 1 and non_empty[0].strip() == "Orders":
            return index
    return None


def _parse_optional_ticket(value: str, *, field: str, path: object) -> int | None:
    if not value:
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise ReportParseError(f"report at {path!r} has an unparseable {field} {value!r}") from exc


def _parse_orders(
    rows: list[list[str]], *, deals_marker_index: int, path: object
) -> tuple[TesterOrder, ...]:
    marker = _find_orders_marker(rows[:deals_marker_index])
    if marker is None:
        return ()
    if marker + 1 >= deals_marker_index:
        raise ReportParseError(f"report at {path!r} has an Orders marker without a header")
    header = {cell.strip().casefold(): index for index, cell in enumerate(rows[marker + 1])}
    aliases = {"time": "open time", "ticket": "order", "stop_loss": "s / l", "take_profit": "t / p"}
    if any(name not in header for name in (*aliases.values(), "symbol", "type", "price", "state")):
        raise ReportParseError(f"report at {path!r} Orders header is incomplete")
    result: list[TesterOrder] = []
    for row in rows[marker + 2 : deals_marker_index]:
        if not row or not row[0].strip():
            continue
        if len(row) != len(header):
            raise ReportParseError(
                f"report at {path!r} has an unrecognized Orders table row: {row!r}"
            )
        def cell(name: str, row: list[str] = row) -> str:
            return row[header[aliases.get(name, name)]].strip()
        ticket = _parse_optional_ticket(cell("ticket"), field="order ticket", path=path)
        if ticket is None:
            raise ReportParseError(f"report at {path!r} has an Orders row without a ticket")
        result.append(TesterOrder(
            time=_parse_deal_time(cell("time"), path=path), ticket=ticket,
            symbol=cell("symbol"), type=cell("type"), state=cell("state"),
            price=_parse_float(cell("price"), field="order price", path=path),
            stop_loss=(None if not cell("stop_loss") else _parse_float(
                cell("stop_loss"), field="order stop loss", path=path)),
            take_profit=(None if not cell("take_profit") else _parse_float(
                cell("take_profit"), field="order take profit", path=path)),
            position=_parse_optional_ticket(cell("position"), field="order position", path=path)
            if "position" in header else None,
            deal=_parse_optional_ticket(cell("deal"), field="order deal", path=path)
            if "deal" in header else None,
        ))
    return tuple(result)


def _extract_metric_pairs(row: list[str]) -> dict[str, str]:
    """Scan `row` left to right for label/value pairs, where a label
    is one of `_METRIC_LABELS` and its value is the NEXT cell after it
    — colspan-proof left-to-right adjacency: real MT5 Results rows
    commonly pack up to three metrics side by side (e.g. "Gross
    Profit:" ... "Balance Drawdown Maximal:" ... "Equity Drawdown
    Maximal:" ...), not just one label per row."""
    pairs: dict[str, str] = {}
    i = 0
    n = len(row)
    while i < n:
        label = row[i].strip()
        if label in _METRIC_LABELS and i + 1 < n:
            pairs[label] = row[i + 1].strip()
            i += 2
            continue
        i += 1
    return pairs


# A plain decimal-number shape, broadened by R2-A4 to cover every
# legitimate numeric shape bare `float()` accepts: optional leading
# sign (`+`/`-`), an integer or fractional mantissa (including a bare
# fraction like ".5"), and an optional scientific-notation exponent
# (e.g. "1.5e-05"). Still deliberately NOT everything bare `float()`
# accepts (fix `phase-2-tester-hardening`, F2): "nan"/"inf"/"infinity"
# (case-insensitively, with or without a sign) and underscore-grouped
# literals ("1_000") are still rejected — none of which is a genuine
# MT5-rendered report value, and a non-finite metric silently
# propagating into `BacktestMetrics` would be a much more confusing
# failure downstream than a clear, immediate `ReportParseError` here.
_STRICT_DECIMAL_PATTERN = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")

# P1 (apply `phase-2-concurrency-hardening`): validates the INTEGER
# portion (before any decimal point) of the ORIGINAL, pre-strip value
# whenever it contains a thousands-separator character — mirrors
# `_INTEGER_METRIC_PATTERN`'s own grouping-shape discipline. Only an
# integer part that is EITHER fully ungrouped OR grouped in exact
# 3-digit runs is legitimate; anything else (e.g. "1 2 3", "1 23",
# "12 3") must fail closed rather than have its separators silently
# stripped into a plausible-looking-but-wrong value.
_GROUPED_INTEGER_PART_PATTERN = re.compile(
    r"^[+-]?\d{1,3}(?:["
    + "".join(re.escape(separator) for separator in _THOUSANDS_SEPARATOR_CHARS)
    + r"]\d{3})*$"
)


def _reject_mis_grouped_separators(value: str, *, field: str, path: object) -> None:
    """Fail-closed grouping-shape check on `value` BEFORE any
    thousands-separator character is stripped (fix for the bug where
    `_parse_float` stripped separators unconditionally, so a mis-grouped
    value like `"1 2 3.45"` silently became `"123.45"` instead of being
    rejected). A no-op when `value` contains no separator character at
    all -- an ungrouped value never needs this check.

    R2-3 (apply `phase-2-concurrency-hardening`, round 2): a thousands
    separator is only ever a legitimate MT5-rendered grouping character
    in the INTEGER part (before the decimal point) — e.g. `"10
    000.00"`. This check previously validated ONLY that integer part's
    shape, so a separator smuggled into the FRACTIONAL part instead
    (`"123.4 5"` -> stripped `"123.45"`, `"0.1 2 3"` -> stripped
    `"0.123"`) still slipped through silently mis-grouped/mis-parsed.
    ANY separator character appearing after the first `.` is now
    unconditionally invalid — MT5 never groups a fractional part — and
    fails closed here rather than being silently stripped."""
    if not any(separator in value for separator in _THOUSANDS_SEPARATOR_CHARS):
        return
    integer_part, _dot, fractional_part = value.partition(".")
    integer_part = integer_part.strip()
    if not _GROUPED_INTEGER_PART_PATTERN.match(integer_part):
        raise ReportParseError(
            f"report at {path!r} has an unparseable {field} value {value!r}: "
            "a thousands-separator character is present but does not form "
            "exact 3-digit grouping (e.g. '10 000.00') -- refusing to "
            "silently strip a mis-grouped run of digits into a "
            "plausible-looking-but-wrong value."
        )
    # `.strip()` here mirrors the integer part's own `.strip()` above:
    # every `_THOUSANDS_SEPARATOR_CHARS` entry is Unicode whitespace
    # (space, NBSP, narrow NBSP, thin space all satisfy `str.isspace()`
    # in Python), so ordinary leading/trailing padding on the raw cell
    # value (e.g. a genuine `"1.00 "` with a trailing space, common in
    # real HTML table cells) must not itself be misread as an injected
    # grouping separator — only a separator character INSIDE the
    # fractional digits (e.g. `"4 5"`, `"1 2 3"`) is ever invalid.
    if any(separator in fractional_part.strip() for separator in _THOUSANDS_SEPARATOR_CHARS):
        raise ReportParseError(
            f"report at {path!r} has an unparseable {field} value {value!r}: "
            "a thousands-separator character is present in the FRACTIONAL "
            "part (after the decimal point) -- MT5 never groups a "
            "fractional part, so this is never a legitimate grouping; "
            "refusing to silently strip it into a "
            "plausible-looking-but-wrong value."
        )


def _parse_float(value: str, *, field: str, path: object) -> float:
    _reject_mis_grouped_separators(value, field=field, path=path)
    normalized = value
    for separator in _THOUSANDS_SEPARATOR_CHARS:
        normalized = normalized.replace(separator, "")
    stripped = normalized.strip()
    if not _STRICT_DECIMAL_PATTERN.match(stripped):
        raise ReportParseError(
            f"report at {path!r} has an unparseable {field} value {value!r}: "
            "expected a plain decimal number (optional leading '+'/'-' "
            "sign, an integer, fractional, or bare-fraction mantissa e.g. "
            "'.5', with an optional scientific-notation exponent e.g. "
            "'1.5e-05') — 'nan'/'inf'/'infinity' and underscore-grouped "
            "numbers are never a recognized shape here, matching the "
            "sibling integer-metric parser's own shape-validation "
            "discipline."
        )
    try:
        parsed = float(stripped)
    except ValueError as exc:
        raise ReportParseError(
            f"report at {path!r} has an unparseable {field} value {value!r}: {exc}"
        ) from exc
    if not math.isfinite(parsed):
        # Defense in depth: the strict shape regex above should already
        # make this unreachable (no digit sequence float()-parses to a
        # non-finite value), but a non-finite metric must never slip
        # through silently if that assumption is ever wrong.
        raise ReportParseError(
            f"report at {path!r} has a non-finite {field} value {value!r}."
        )
    return parsed


# A plain integer, EITHER fully ungrouped (`"1234"`) OR
# thousands-grouped in exact 3-digit groups (`"1 234"`, `"10 000"`) —
# no decimal point, no `nan`/`inf`, no fractional value, and no
# mis-grouped run of digits (e.g. `"1 2 3.45"`/`"1 23"`, which would
# otherwise strip separators down to a plausible-looking value and
# silently truncate/misparse). Used for `Total Trades:`/`Total
# Deals:` ONLY — every other metric field is a genuine float and keeps
# using `_parse_float()` above.
#
# MT5 space-grouping is only CONFIRMED for MONETARY values (e.g.
# `"10 000.00"`); an integer COUNT metric (`Total Trades:`/`Total
# Deals:`) may legitimately render ungrouped even at 4+ digits (e.g.
# `"1234"`) — rejecting that shape was itself an over-strict phase-4c
# review-backlog regression against a legitimate report, corrected in
# this softening pass by accepting BOTH shapes (phase-4c review
# backlog, CONFIRMED-SEVERE fix: `total_trades` previously went
# through `_parse_float()` + `int()`, which truncates a fractional
# value instead of rejecting it, and never validated grouping shape at
# all).
_INTEGER_METRIC_PATTERN = re.compile(
    r"^-?(?:\d+|\d{1,3}(?:["
    + "".join(re.escape(separator) for separator in _THOUSANDS_SEPARATOR_CHARS)
    + r"]\d{3})+)$"
)


def _parse_integer_metric(value: str, *, field: str, path: object) -> int:
    """Parse a whole-count metric value (`Total Trades:`/`Total
    Deals:`) — fail-closed integer-SHAPE validation, not merely a
    float-then-truncate: a fractional value (`"1.5"`), `nan`/`inf`
    (neither of which is a digit sequence at all), and a mis-grouped
    run of digits (`"1 2 3.45"`/`"1 23"` — groups of the wrong size)
    are all REJECTED with `ReportParseError` rather than silently
    truncated or misparsed. Both an ungrouped (`"1234"`) and a
    correctly space-grouped (`"1 234"`) non-negative integer are
    accepted. A NEGATIVE value is also rejected — a count metric
    (`Total Trades`/`Total Deals`) can never be negative."""
    stripped = value.strip()
    if not _INTEGER_METRIC_PATTERN.match(stripped):
        raise ReportParseError(
            f"report at {path!r} has an unparseable {field} value {value!r}: "
            "expected a plain integer, either ungrouped (e.g. '1234') or "
            "thousands-grouped in exact 3-digit groups (e.g. '1 234', "
            "'10 000') — a fractional value, 'nan'/'inf', or a mis-grouped "
            "digit run is refused rather than silently truncated or "
            "misparsed."
        )
    normalized = stripped
    for separator in _THOUSANDS_SEPARATOR_CHARS:
        normalized = normalized.replace(separator, "")
    parsed = int(normalized)
    if parsed < 0:
        raise ReportParseError(
            f"report at {path!r} has a negative {field} value {value!r}: "
            "a count metric (Total Trades/Total Deals) can never be "
            "negative."
        )
    return parsed


def _parse_drawdown(value: str, *, path: object) -> tuple[float, float]:
    match = _DRAWDOWN_PATTERN.match(value)
    if match is None:
        raise ReportParseError(
            f"report at {path!r} has an unrecognized 'Balance Drawdown Maximal:' "
            f"value {value!r}; expected the form '<absolute> (<percent>%)'."
        )
    absolute_text, percent_text = match.groups()
    return (
        _parse_float(absolute_text, field="Balance Drawdown Maximal (absolute)", path=path),
        _parse_float(percent_text, field="Balance Drawdown Maximal (percent)", path=path),
    )


def _parse_metrics(summary_rows: list[list[str]], *, path: object) -> BacktestMetrics:
    found: dict[str, str] = {}
    for row in summary_rows:
        found.update(_extract_metric_pairs(row))

    missing = sorted(_REQUIRED_METRIC_LABELS - found.keys())
    if missing:
        raise ReportParseError(
            f"report at {path!r} is missing required summary metric(s): "
            f"{missing}; refusing to return a partial/default-filled result."
        )

    drawdown_absolute, drawdown_percent = _parse_drawdown(
        found["Balance Drawdown Maximal:"], path=path
    )

    total_deals_raw = found.get("Total Deals:")
    total_deals = (
        _parse_integer_metric(total_deals_raw, field="Total Deals", path=path)
        if total_deals_raw is not None
        else None
    )

    return BacktestMetrics(
        total_net_profit=_parse_float(
            found["Total Net Profit:"], field="Total Net Profit", path=path
        ),
        gross_profit=_parse_float(found["Gross Profit:"], field="Gross Profit", path=path),
        gross_loss=_parse_float(found["Gross Loss:"], field="Gross Loss", path=path),
        profit_factor=_parse_float(found["Profit Factor:"], field="Profit Factor", path=path),
        expected_payoff=_parse_float(
            found["Expected Payoff:"], field="Expected Payoff", path=path
        ),
        total_trades=_parse_integer_metric(
            found["Total Trades:"], field="Total Trades", path=path
        ),
        max_drawdown=drawdown_absolute,
        max_drawdown_percent=drawdown_percent,
        total_deals=total_deals,
    )


def _parse_deals_header(header_row: list[str], *, path: object) -> dict[str, int]:
    if len(header_row) != len(_DEAL_COLUMNS):
        raise ReportParseError(
            f"report at {path!r} deals header has {len(header_row)} column(s); "
            f"expected exactly {len(_DEAL_COLUMNS)}: {_DEAL_COLUMNS}."
        )
    column_by_name = {text.strip().lower(): index for index, text in enumerate(header_row)}
    missing = [name for name in _DEAL_COLUMNS if name not in column_by_name]
    if missing:
        raise ReportParseError(
            f"report at {path!r} deals header is missing required column(s): {missing}"
        )
    return column_by_name


def _parse_deal_time(value: str, *, path: object) -> datetime:
    try:
        return datetime.strptime(value, _DEAL_TIME_FORMAT)
    except ValueError as exc:
        raise ReportParseError(
            f"report at {path!r} has an unparseable deal time {value!r} "
            f"(expected format {_DEAL_TIME_FORMAT!r}): {exc}"
        ) from exc


def _parse_deal_row(
    row: list[str], column_by_name: dict[str, int], *, path: object
) -> TesterDeal:
    def cell(name: str) -> str:
        return row[column_by_name[name]].strip()

    try:
        deal_ticket = int(cell("deal"))
        order_ticket = int(cell("order"))
    except ValueError as exc:
        raise ReportParseError(
            f"report at {path!r} has an unparseable deal row: {exc}; row={row!r}"
        ) from exc

    return TesterDeal(
        time=_parse_deal_time(cell("time"), path=path),
        deal=deal_ticket,
        symbol=cell("symbol"),
        type=cell("type"),
        direction=cell("direction"),
        volume=_parse_float(cell("volume"), field="deal volume", path=path),
        price=_parse_float(cell("price"), field="deal price", path=path),
        order=order_ticket,
        commission=_parse_float(cell("commission"), field="deal commission", path=path),
        swap=_parse_float(cell("swap"), field="deal swap", path=path),
        profit=_parse_float(cell("profit"), field="deal profit", path=path),
        balance=_parse_float(cell("balance"), field="deal balance", path=path),
        comment=cell("comment"),
    )


def _parse_balance_deal_row(
    row: list[str], column_by_name: dict[str, int], *, path: object
) -> TesterDeal:
    """Parse a NON-LEADING `type="balance"` Deals row (a legitimate
    mid-run `TesterDeposit()`/`TesterWithdrawal()` operation, phase-4c
    softening-pass fix) into an ordinary `TesterDeal`.

    Unlike a normal trade row, a balance row's `Symbol`/`Direction`/
    `Volume`/`Price`/`Order` columns are legitimately EMPTY (no order,
    symbol, or volume is associated with a balance operation) — these
    default to `""`/`0.0`/`0` here instead of being required non-empty
    like `_parse_deal_row()` requires, matching real MT5 output rather
    than refusing a genuine mid-run balance deal."""

    def cell(name: str) -> str:
        return row[column_by_name[name]].strip()

    def optional_float(name: str) -> float:
        text = cell(name)
        return 0.0 if not text else _parse_float(text, field=f"deal {name}", path=path)

    def optional_int(name: str) -> int:
        text = cell(name)
        if not text:
            return 0
        try:
            return int(text)
        except ValueError as exc:
            raise ReportParseError(
                f"report at {path!r} has an unparseable balance deal row: "
                f"{exc}; row={row!r}"
            ) from exc

    try:
        deal_ticket = int(cell("deal"))
    except ValueError as exc:
        raise ReportParseError(
            f"report at {path!r} has an unparseable balance deal row: "
            f"{exc}; row={row!r}"
        ) from exc

    return TesterDeal(
        time=_parse_deal_time(cell("time"), path=path),
        deal=deal_ticket,
        symbol=cell("symbol"),
        type=cell("type"),
        direction=cell("direction"),
        volume=optional_float("volume"),
        price=optional_float("price"),
        order=optional_int("order"),
        commission=_parse_float(cell("commission"), field="deal commission", path=path),
        swap=_parse_float(cell("swap"), field="deal swap", path=path),
        profit=_parse_float(cell("profit"), field="deal profit", path=path),
        balance=_parse_float(cell("balance"), field="deal balance", path=path),
        comment=cell("comment"),
    )


def _maybe_parse_deal_row(
    row: list[str], column_by_name: dict[str, int], *, path: object, is_leading: bool
) -> TesterDeal | None:
    """Returns a parsed `TesterDeal`, or `None` when `row` is the
    Deals table's LEADING (`is_leading=True`, position 0) `type=
    "balance"` row (the initial deposit, not a trade) — VALIDATED (its
    `Symbol`/`Order`/`Volume` columns really are empty) then SKIPPED,
    per this change's design decision. A leading `balance`-shaped row
    that fails that validation is refused rather than silently guessed
    at (spec `backtest-report-parsing`, "Malformed/unrecognized reports
    fail explicitly").

    A `type="balance"` row that is NOT the leading row (phase-4c
    softening-pass fix) is a legitimate mid-run
    `TesterDeposit()`/`TesterWithdrawal()` operation, NOT the initial
    deposit — it is INCLUDED in the returned deals as an ordinary
    `TesterDeal` via `_parse_balance_deal_row()`, never refused or
    silently dropped. Hard-failing an entire report over a legitimate
    non-leading balance row was itself an over-strict regression; only
    the LEADING row is ever validated-then-skipped."""

    def cell(name: str) -> str:
        return row[column_by_name[name]].strip()

    if cell("type") == "balance":
        if is_leading:
            if cell("symbol") or cell("order") or cell("volume"):
                raise ReportParseError(
                    f"report at {path!r} has a 'balance'-type deal row with "
                    "an unexpected non-empty symbol/order/volume column; "
                    "refusing to guess whether it is a real trade or the "
                    f"initial deposit row: {row!r}"
                )
            return None
        return _parse_balance_deal_row(row, column_by_name, path=path)
    return _parse_deal_row(row, column_by_name, path=path)


def parse_report(path: str | Path) -> BacktestReport:
    """Parse a real MT5 Strategy Tester HTML report at `path` into a
    `BacktestReport` (summary `BacktestMetrics` + a `TesterDeal` tuple
    in document order, EXCLUDING the Deals table's leading
    `type="balance"` initial-deposit row — see this module's
    docstring).

    Raises `ReportParseError` — never a partial/default-filled result
    — when: the file cannot be read or is empty; its bytes cannot be
    decoded under any supported encoding; its content cannot be parsed
    as HTML; it has no `"Deals"` section marker or no header row
    following one; a required summary metric is missing or
    unparseable; the deals header does not have exactly the 13
    expected columns; a Deals row has an unrecognized shape; or any
    individual deal field is unparseable (spec `backtest-report-
    parsing`, requirements "Parser produces structured metrics",
    "Parser produces per-deal records", "Deals table leading balance
    row and extra Orders table are handled", and "Malformed or
    unrecognized reports fail explicitly")."""
    return _parse_report_text(_read_report_text(path), path=path)


def parse_report_bytes(raw: bytes, *, path: object = "verified report") -> BacktestReport:
    """Parse the exact already-hashed bytes without a second filesystem read."""
    if not raw or len(raw) > _MAX_REPORT_SIZE_BYTES:
        raise ReportParseError("report bytes are empty or exceed the size limit")
    return _parse_report_text(_decode_report_bytes(raw, path=path), path=path)


def _parse_report_text(text: str, *, path: object) -> BacktestReport:
    rows = _parse_html_rows(text, path=path)

    if not rows:
        raise ReportParseError(
            f"report at {path!r} contains no table rows; not a valid MT5 "
            "tester report."
        )

    deals_marker_index = _find_deals_marker(rows, path=path)
    metrics = _parse_metrics(rows[:deals_marker_index], path=path)
    orders = _parse_orders(rows, deals_marker_index=deals_marker_index, path=path)

    if deals_marker_index + 1 >= len(rows):
        raise ReportParseError(
            f"report at {path!r} has a 'Deals' marker row but no header row follows it."
        )
    column_by_name = _parse_deals_header(rows[deals_marker_index + 1], path=path)

    deals: list[TesterDeal] = []
    opening_balance: float | None = None
    opening_balance_at: datetime | None = None
    deal_row_position = 0
    for row in rows[deals_marker_index + 2 :]:
        if len(row) == len(_DEAL_COLUMNS):
            is_leading = deal_row_position == 0
            deal = _maybe_parse_deal_row(
                row, column_by_name, path=path, is_leading=is_leading
            )
            if deal is None and is_leading:
                # The leading `type="balance"` deposit row is still NOT a
                # deal and still does not enter `deals` -- that contract is
                # unchanged. But its LEVEL and TIME are the account's
                # starting point, and a consumer walking the balance series
                # for a drawdown or a stagnation span needs them: without
                # the opening level the running peak starts at the FIRST
                # DEAL's post-commission balance, which is already below
                # where the account began, so a decline from the real start
                # is invisible. Recorded here rather than reconstructed
                # downstream, because the level is derivable from the first
                # deal but the TIME is not -- and the elapsed span is half
                # of what a stagnation figure means.
                opening_balance = _parse_float(
                    row[column_by_name["balance"]].strip(), field="balance", path=path
                )
                opening_balance_at = _parse_deal_time(
                    row[column_by_name["time"]].strip(), path=path
                )
            deal_row_position += 1
            if deal is not None:
                deals.append(deal)
            continue
        if not row or row[0].strip() == "":
            # The bold totals row (or a trailing spacer row) — the
            # Deals table's terminator, not a malformed row.
            break
        raise ReportParseError(
            f"report at {path!r} has an unrecognized Deals table row shape "
            f"(expected exactly {len(_DEAL_COLUMNS)} cells, or a terminating "
            f"totals/spacer row with an empty first cell): {row!r}"
        )

    return BacktestReport(
        metrics=metrics,
        deals=tuple(deals),
        opening_balance=opening_balance,
        opening_balance_at=opening_balance_at,
        orders=orders,
        orders_evidence_complete=_find_orders_marker(rows[:deals_marker_index]) is not None,
    )
