"""OOS outcome is carried into report payloads without reclassifying legacy data."""
from datetime import datetime
from types import SimpleNamespace

from rtb.reporting import RunIdentity, analyze_backtest_report
from rtb.reporting.html import build_payload
from rtb.reporting.html_approval import build_approval_payload
from tests.test_reporting_comparison import build_report


def test_backtest_payload_carries_supplied_outcome_and_preserves_legacy():
    analysis = analyze_backtest_report(build_report([10, -5]), RunIdentity(stage="out-of-sample"))
    outcome = {"positive_inconclusive": True, "reason_es": "Razón exacta"}
    payload = build_payload(analysis, datetime(2020, 1, 1), oos_outcome=outcome)
    assert payload["oos_outcome"] == outcome
    assert "oos_outcome" not in build_payload(analysis, datetime(2020, 1, 1))


def test_approval_payload_carries_supplied_outcome_and_preserves_legacy():
    view = SimpleNamespace(identity=RunIdentity(), approved_at=None, code_sha256=None,
        in_sample=None, out_of_sample=None, in_sample_absent_reason=None,
        out_of_sample_measured=False, optimization=SimpleNamespace(available=False, point_count=0,
            profitable_count=0, best_score=None, median_score=None, selected_params={},
            unavailable_reason=None), gates=(), gates_passed=0, gates_available=0)
    outcome = {"positive_inconclusive": True, "reason_es": "Razón exacta"}
    payload = build_approval_payload(view, datetime(2020, 1, 1), oos_outcome=outcome)
    assert payload["oos_outcome"] == outcome
    assert "oos_outcome" not in build_approval_payload(view, datetime(2020, 1, 1))
