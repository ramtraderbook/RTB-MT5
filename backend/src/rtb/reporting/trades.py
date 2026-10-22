"""Compatibility exports for the shared native-report trade adapter."""
from rtb.native_report_trades import (
    _BALANCE_DEAL_TYPE as _BALANCE_DEAL_TYPE,
)
from rtb.native_report_trades import (
    _CLOSING_DIRECTION_MARKER as _CLOSING_DIRECTION_MARKER,
)
from rtb.native_report_trades import (
    _VOLUME_TOLERANCE as _VOLUME_TOLERANCE,
)
from rtb.native_report_trades import (
    _as_analytics_deal as _as_analytics_deal,
)
from rtb.native_report_trades import (
    _balance_after_by_ticket as _balance_after_by_ticket,
)
from rtb.native_report_trades import (
    _is_balance_row as _is_balance_row,
)
from rtb.native_report_trades import (
    _is_closing as _is_closing,
)
from rtb.native_report_trades import (
    _net_of as _net_of,
)
from rtb.native_report_trades import (
    build_balance_curve as build_balance_curve,
)
from rtb.native_report_trades import (
    build_paired_trades as build_paired_trades,
)
from rtb.native_report_trades import (
    count_concurrent_same_side as count_concurrent_same_side,
)
from rtb.native_report_trades import (
    order_by_exit as order_by_exit,
)
from rtb.native_report_trades import (
    pair_report_deals as pair_report_deals,
)

__all__ = ["build_balance_curve", "build_paired_trades",
           "count_concurrent_same_side", "pair_report_deals"]
