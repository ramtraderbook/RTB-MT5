"""Backtest report parsing — MT5 Strategy Tester XML (SpreadsheetML)
reports (PR5, Phase 2).

This module NEVER launches a terminal — it is a pure, side-effect-free
parser over an already-produced report file
(`rtb.tester.backtest.run_backtest()`'s own output,
`<job_dir>/report.xml`, design's Key Contracts "Report format":
SpreadsheetML parsed via `xml.etree`). It imports no `subprocess`/
`os.system`/`os.startfile`/... and contains no research-terminal or
MetaEditor executable-name literal (standing structural
no-unguarded-spawn gate, `backend/tests/test_tester_structural_guard.py`).

## Format

MT5's Strategy Tester "Save as Report" -> XML (Excel 2003) writes the
Microsoft "SpreadsheetML" dialect
(`xmlns="urn:schemas-microsoft-com:office:spreadsheet"`) — a single
`<Workbook>` -> `<Worksheet>` -> `<Table>` of `<Row>`/`<Cell>`/`<Data>`
elements. There is no separate "summary" vs "deals" XML element: both
live in the SAME table, distinguished only by a literal `"Deals"`
marker row, immediately followed by a header row naming each deal
column (`Time`, `Deal`, `Symbol`, ...). `Cell` elements carry an
`ss:Index` attribute to skip merged/empty columns — this parser reads
that attribute rather than assuming every `Row` has a dense,
gap-free `Cell` sequence, and reads summary metrics as arbitrarily
many label/value pairs per row (not one pair per row), since real MT5
summary rows commonly pack two metrics side by side.

## Fixture provenance — IMPORTANT, read before trusting this parser blindly

No research terminal is installed in this environment (Phase 2's
guard/process modules are exercised entirely via `FakeRunner`
doubles — see PR1-PR4). `backend/tests/fixtures/tester_reports/` is
therefore a DONOR-FORMAT-BASED approximation of a real MT5 XML
report, hand-built to match MT5's well-documented XML (Excel 2003)
export dialect — it was NOT captured from an actual terminal run.
Exact label wording, decimal/locale formatting, and column ordering
CAN drift across MT5 builds. This parser, and its fixture, MUST be
re-validated (and the fixture replaced/augmented with a genuinely
captured report) once a research terminal is installed — tracked as
an open follow-up, not resolved by this PR (design's "Open
Questions": "Real report fixtures pending first research-terminal
install").

## Encoding

MT5-written files are commonly UTF-16LE (design's "Encodings"
decision: MT5 hard-requires UTF-16LE for `.ini`/`.set`/logs; XML
report exports follow the same convention in the wild). This module
does not assume a fixed encoding: it first checks for a UTF-16LE /
UTF-16BE / UTF-8 byte-order mark, then falls back to the XML
declaration's own `encoding=` attribute, and only then defaults to
UTF-8 with a UTF-16LE retry — robust to a report written in either
encoding rather than hard-coding one (see `_decode_report_bytes()`).

## Failure contract

Every failure path raises `ReportParseError` — malformed/truncated
XML, a missing `"Deals"` marker/header, a missing required summary
metric, an unparseable metric value, a deals header missing a
required column, or a deal row with an unparseable value. There is no
partial/default-filled `BacktestMetrics`/`TesterDeal` returned on any
of these paths (spec `backtest-report-parsing`, requirement
"Malformed/unrecognized reports fail explicitly").
"""

from __future__ import annotations

import codecs
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from rtb.tester.errors import ReportParseError

__all__ = ["BacktestMetrics", "BacktestReport", "TesterDeal", "parse_report"]

_DEAL_TIME_FORMAT = "%Y.%m.%d %H:%M:%S"

# Every required summary metric label, exactly as MT5 renders it
# (including the trailing colon). Missing ANY of these is a hard
# `ReportParseError` — never a partial `BacktestMetrics` (spec
# requirement "Malformed/unrecognized reports fail explicitly").
_METRIC_LABELS = frozenset(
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

# Required deal columns, matched case-insensitively against the
# header row that immediately follows the "Deals" marker row.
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

# Matches an English/US-formatted number using comma as the
# thousands-GROUPING separator and a dot as the decimal separator
# (e.g. `1,234.56`, `-1,234,567.89`) — deliberately narrow:
# every comma-separated group after the first MUST be exactly three
# digits. A EU-style decimal-comma value (e.g. `1234,56`) never
# matches this (its lone group has only two digits), so it falls
# through unchanged to `float()` below and still fails closed with
# `ReportParseError`, exactly as before this fix — EU decimal-comma
# support is intentionally deferred until validated against a real
# captured MT5 report (see this module's docstring, "Fixture
# provenance": no research terminal is installed here yet).
#
# The decimal part (`\.\d+`) is MANDATORY (change
# `phase-4b-resilience-hardening`, WU-3; backlog #2877, gap 3(b)): a
# grouped value with NO decimal point (e.g. `1,234` or `10,000`) is
# genuinely AMBIGUOUS with an EU-style value using `,` as a decimal
# separator on a 3+-digit fraction — an earlier version of this pattern
# made the decimal part optional and silently parsed `1,234` as
# `1234.0`, which a re-judge pass flagged as a silent-wrong regression
# (a fail-closed parser must never guess between two plausible
# readings). A no-decimal-point grouped value now falls through
# unchanged to the bare `float()` call below, which raises `ValueError`
# on the un-stripped comma and is wrapped in `ReportParseError` —
# fail-closed restored, matching this pattern's ORIGINAL pre-thousands-
# separator-fix behavior for that specific ambiguous shape.
_US_THOUSANDS_GROUPED_PATTERN = re.compile(r"^-?\d{1,3}(,\d{3})+\.\d+$")


@dataclass(frozen=True, slots=True)
class BacktestMetrics:
    """Summary metrics extracted from a tester report's summary rows
    (spec `backtest-report-parsing`, requirement "Parser produces
    structured metrics"). Read-only, same style as Phase 1's models —
    never partially filled: `parse_report()` either returns a
    complete instance or raises `ReportParseError`."""

    total_net_profit: float
    gross_profit: float
    gross_loss: float
    profit_factor: float
    expected_payoff: float
    total_trades: int
    max_drawdown: float
    max_drawdown_percent: float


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
class BacktestReport:
    """The complete parsed report: summary metrics plus every deal, in
    document order. The sole return type of `parse_report()`."""

    metrics: BacktestMetrics
    deals: tuple[TesterDeal, ...]


def _local_name(tag: str) -> str:
    """Strip an XML namespace URI wrapper (`{uri}Tag` -> `Tag`) so this
    parser matches `Row`/`Cell`/`Data` regardless of the SpreadsheetML
    namespace prefix MT5 happens to emit."""
    return tag.rsplit("}", 1)[-1]


def _cell_text(cell: ET.Element) -> str:
    data = next((child for child in cell if _local_name(child.tag) == "Data"), None)
    if data is None or data.text is None:
        return ""
    return data.text


def _cell_index(cell: ET.Element) -> int | None:
    for key, value in cell.attrib.items():
        if _local_name(key) == "Index":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def _row_cells(row: ET.Element) -> dict[int, str]:
    """Map each `Cell` in `row` to its 1-based column index, honoring
    an explicit `ss:Index` attribute (used by MT5 to skip merged/empty
    columns) and otherwise continuing sequentially from the previous
    cell's index — never assuming a dense, gap-free `Cell` sequence."""
    cells: dict[int, str] = {}
    next_index = 1
    for cell in row:
        if _local_name(cell.tag) != "Cell":
            continue
        index = _cell_index(cell)
        if index is None:
            index = next_index
        cells[index] = _cell_text(cell)
        next_index = index + 1
    return cells


def _iter_rows(root: ET.Element) -> list[dict[int, str]]:
    return [
        _row_cells(element) for element in root.iter() if _local_name(element.tag) == "Row"
    ]


def _first_cell_text(row: dict[int, str]) -> str:
    if not row:
        return ""
    return row[min(row)].strip()


def _row_has_content(row: dict[int, str]) -> bool:
    return any(text.strip() for text in row.values())


def _decode_report_bytes(raw: bytes, *, path: object) -> str:
    if raw.startswith(codecs.BOM_UTF16_LE):
        return raw.decode("utf-16-le")
    if raw.startswith(codecs.BOM_UTF16_BE):
        return raw.decode("utf-16-be")
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig")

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
        raw = path.read_bytes()
    except OSError as exc:
        raise ReportParseError(f"report at {path!r} could not be read: {exc}") from exc

    if not raw:
        raise ReportParseError(f"report at {path!r} is empty; nothing to parse.")

    return _decode_report_bytes(raw, path=path)


def _parse_xml(text: str, *, path: object) -> ET.Element:
    try:
        return ET.fromstring(text)  # noqa: S314 — parsing our own tester job output, not untrusted input
    except ET.ParseError as exc:
        raise ReportParseError(f"report at {path!r} is not valid XML: {exc}") from exc


def _find_deals_marker(rows: list[dict[int, str]], *, path: object) -> int:
    for index, row in enumerate(rows):
        if _first_cell_text(row) == "Deals":
            return index
    raise ReportParseError(
        f"report at {path!r} has no 'Deals' section marker row; not a "
        "recognized MT5 tester report structure."
    )


def _extract_metric_pairs(row: dict[int, str]) -> dict[str, str]:
    """Scan `row` left to right for label/value pairs, where a label
    is one of `_METRIC_LABELS` and its value is the NEXT non-empty
    cell after it — real MT5 summary rows commonly pack two metrics
    side by side in the same row (e.g. "Gross Profit:" ... "Total
    Trades:" ...), not just one label per row."""
    ordered_cells = sorted(row.items())
    pairs: dict[str, str] = {}
    i = 0
    n = len(ordered_cells)
    while i < n:
        _, text = ordered_cells[i]
        label = text.strip()
        if label in _METRIC_LABELS and i + 1 < n:
            _, value_text = ordered_cells[i + 1]
            pairs[label] = value_text.strip()
            i += 2
            continue
        i += 1
    return pairs


def _parse_float(value: str, *, field: str, path: object) -> float:
    normalized = value.replace("\xa0", "").replace(" ", "")
    if _US_THOUSANDS_GROUPED_PATTERN.match(normalized):
        normalized = normalized.replace(",", "")
    try:
        return float(normalized)
    except ValueError as exc:
        raise ReportParseError(
            f"report at {path!r} has an unparseable {field} value {value!r}: {exc}"
        ) from exc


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


def _parse_metrics(summary_rows: list[dict[int, str]], *, path: object) -> BacktestMetrics:
    found: dict[str, str] = {}
    for row in summary_rows:
        found.update(_extract_metric_pairs(row))

    missing = sorted(_METRIC_LABELS - found.keys())
    if missing:
        raise ReportParseError(
            f"report at {path!r} is missing required summary metric(s): "
            f"{missing}; refusing to return a partial/default-filled result."
        )

    drawdown_absolute, drawdown_percent = _parse_drawdown(
        found["Balance Drawdown Maximal:"], path=path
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
        total_trades=int(_parse_float(found["Total Trades:"], field="Total Trades", path=path)),
        max_drawdown=drawdown_absolute,
        max_drawdown_percent=drawdown_percent,
    )


def _parse_deals_header(header_row: dict[int, str], *, path: object) -> dict[str, int]:
    column_by_name = {
        text.strip().lower(): index for index, text in header_row.items() if text.strip()
    }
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
    row: dict[int, str], column_by_name: dict[str, int], *, path: object
) -> TesterDeal:
    def cell(name: str) -> str:
        return row.get(column_by_name[name], "").strip()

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


def parse_report(path: str | Path) -> BacktestReport:
    """Parse an MT5 Strategy Tester XML report at `path` into a
    `BacktestReport` (summary `BacktestMetrics` + a `TesterDeal` tuple
    in document order).

    Raises `ReportParseError` — never a partial/default-filled result
    — when: the file cannot be read or is empty; its bytes cannot be
    decoded under any supported encoding; its content is not valid
    XML; it has no `"Deals"` section marker or no header row
    following one; a required summary metric is missing or
    unparseable; the deals header is missing a required column; or
    any individual deal row has an unparseable value (spec
    `backtest-report-parsing`, requirements "Parser produces
    structured metrics", "Parser produces per-deal records", and
    "Malformed/unrecognized reports fail explicitly")."""
    text = _read_report_text(path)
    root = _parse_xml(text, path=path)
    rows = _iter_rows(root)

    if not rows:
        raise ReportParseError(
            f"report at {path!r} contains no rows; not a valid MT5 tester report."
        )

    deals_marker_index = _find_deals_marker(rows, path=path)
    metrics = _parse_metrics(rows[:deals_marker_index], path=path)

    if deals_marker_index + 1 >= len(rows):
        raise ReportParseError(
            f"report at {path!r} has a 'Deals' marker row but no header row follows it."
        )
    column_by_name = _parse_deals_header(rows[deals_marker_index + 1], path=path)

    deal_rows = [row for row in rows[deals_marker_index + 2 :] if _row_has_content(row)]
    deals = tuple(_parse_deal_row(row, column_by_name, path=path) for row in deal_rows)

    return BacktestReport(metrics=metrics, deals=deals)
