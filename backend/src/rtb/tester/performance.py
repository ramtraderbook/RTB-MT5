"""Compatibility exports for the shared native-report performance adapter."""
from rtb.native_report_performance import (
    _BALANCE_DEAL_TYPE as _BALANCE_DEAL_TYPE,
)
from rtb.native_report_performance import (
    _CLOSING_DIRECTION_MARKER as _CLOSING_DIRECTION_MARKER,
)
from rtb.native_report_performance import (
    _is_closing as _is_closing,
)
from rtb.native_report_performance import (
    _is_trade as _is_trade,
)
from rtb.native_report_performance import (
    summarize_backtest_report as summarize_backtest_report,
)

__all__ = ["summarize_backtest_report"]
