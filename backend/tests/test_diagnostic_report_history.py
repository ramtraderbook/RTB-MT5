import pytest

from rtb.tester.diagnostic_runner import authenticate_diagnostic_report


def test_native_real_tick_history_quality_is_not_a_model_setting():
    metrics = "".join(f"<tr><td>{key}:</td><td>{value}</td></tr>" for key, value in (
        ("Total Net Profit", "0"), ("Gross Profit", "0"), ("Gross Loss", "0"),
        ("Profit Factor", "0"), ("Expected Payoff", "0"), ("Total Trades", "0"),
        ("Balance Drawdown Maximal", "0 (0%)")))
    header = "".join(f"<td>{name}</td>" for name in (
        "Time", "Deal", "Symbol", "Type", "Direction", "Volume", "Price", "Order",
        "Commission", "Swap", "Profit", "Balance", "Comment"))
    report = ("<table><tr><td>Broker (Build 6182)</td></tr><tr><td>Settings</td></tr>"
              "<tr><td>History Quality:</td><td>100% real ticks</td></tr>"
              "<tr><td>Results</td></tr>" + metrics + "</table><table>"
              "<tr><td>Orders</td></tr><tr>" + "".join(f"<td>{name}</td>" for name in (
                  "Open Time", "Order", "Symbol", "Type", "Price", "S / L", "T / P", "State"))
              + "</tr><tr><td>Deals</td></tr><tr>" + header + "</tr></table>").encode("utf-16")
    authenticate_diagnostic_report(report, terminal_build=6182)
    with pytest.raises(ValueError, match="build"):
        authenticate_diagnostic_report(report, terminal_build=6180)
    for value in ("100%", "101% real ticks", "-1% real ticks", "real ticks"):
        with pytest.raises(ValueError, match="cannot prove real-tick"):
            authenticate_diagnostic_report(
                report.decode("utf-16").replace("100% real ticks", value).encode("utf-16"),
                terminal_build=6182,
            )
    duplicated = report.decode("utf-16").replace(
        "<td>History Quality:</td><td>100% real ticks</td>",
        "<td>History Quality:</td><td>100% real ticks</td>"
        "<td>History Quality:</td><td>100% real ticks</td>",
    ).encode("utf-16")
    with pytest.raises(ValueError, match="cannot prove real-tick"):
        authenticate_diagnostic_report(duplicated, terminal_build=6182)
