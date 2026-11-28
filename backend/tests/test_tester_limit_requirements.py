"""Offline checks for the temporary fail-closed LIMIT source boundary."""

from rtb.flow.staticcheck import StaticCheckCode, run_static_checks
from tests.test_flow_staticcheck import _ONE_PARAM_DESIGN


def test_limit_identifier_in_macro_is_refused_without_dispatch_authority():
    report = run_static_checks(
        "#define PLACE Trade_PlaceOwnLimit\nvoid OnTick() {}", _ONE_PARAM_DESIGN
    )
    assert any(
        finding.code == StaticCheckCode.TRADE_BYPASS
        and "LIMIT completion" in finding.message
        for finding in report.findings
    )
