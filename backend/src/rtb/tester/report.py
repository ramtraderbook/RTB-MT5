"""Compatibility exports for the side-effect-free native report parser."""

from pathlib import Path

from rtb import native_report as _parser
from rtb.native_report import BacktestMetrics, BacktestReport, TesterDeal, TesterOrder
from rtb.native_report import _parse_float as _parse_float
from rtb.report_errors import ReportParseError

__all__ = ["BacktestMetrics", "BacktestReport", "TesterDeal", "TesterOrder", "parse_report"]
_MAX_REPORT_SIZE_BYTES = _parser._MAX_REPORT_SIZE_BYTES


def parse_report(path: str | Path) -> BacktestReport:
    # Retain the legacy adjustable cap used by callers and parser regression tests.
    try:
        if Path(path).stat().st_size > _MAX_REPORT_SIZE_BYTES:
            raise ReportParseError("report exceeds the size bound")
    except OSError:
        pass  # The core supplies the existing typed unreadable-file diagnostic.
    return _parser.parse_report(path)
