import pytest

from rtb.tester.diagnostic_runner import authenticate_diagnostic_report


def test_absent_orders_section_cannot_prove_no_order_activity():
    metrics = "".join(f"<tr><td>{k}:</td><td>{v}</td></tr>" for k, v in (
        ("Total Net Profit", "0"), ("Gross Profit", "0"), ("Gross Loss", "0"),
        ("Profit Factor", "0"), ("Expected Payoff", "0"), ("Total Trades", "0"),
        ("Balance Drawdown Maximal", "0 (0%)")))
    header = "".join(f"<td>{name}</td>" for name in (
        "Time", "Deal", "Symbol", "Type", "Direction", "Volume", "Price", "Order",
        "Commission", "Swap", "Profit", "Balance", "Comment"))
    raw = ("<table><tr><td>Broker (Build 6182)</td></tr><tr><td>Settings</td></tr>"
           "<tr><td>History Quality:</td><td>100% real ticks</td></tr>"
           "<tr><td>Results</td></tr>" + metrics + "</table><table>"
           "<tr><td>Deals</td></tr><tr>" + header + "</tr></table>").encode("utf-16")
    with pytest.raises(ValueError, match="order activity"):
        authenticate_diagnostic_report(raw, terminal_build=6182)
