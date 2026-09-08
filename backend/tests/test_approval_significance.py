"""The native approval writer preserves the OOS net evidence, not gross proxies."""

import json
import re
from dataclasses import fields, replace

import pytest

from rtb.reporting import ReportWriter, RunIdentity
from rtb.reporting.approval import ApprovalView, OptimizationSection, StageWindow
from rtb.reporting.payloads import significance_payload
from rtb.reporting.significance import assess_net_results, significance_of
from rtb.reporting.sink import _APPROVAL_OOS_IDENTITY_FIELDS
from rtb.reports_root import metrics_path_for
from tests.test_report_search_cost_index import CLOCK, _report


def _payload(path):
    return json.loads(
        re.search(
            r'<script id="report-data" type="application/json">(.*?)</script>',
            path.read_text(encoding="utf-8"),
            re.S,
        )[1]
    )


def _setup(tmp_path):
    writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
    identity = RunIdentity(
        candidate_id="candidate",
        campaign_id="campaign",
        code_sha256="a" * 64,
        symbol="EURUSD",
        period="D1",
        stage="out-of-sample",
        driven=True,
        window_from="2024-01-01",
        window_to="2025-01-01",
        out_of_sample_from="2024-01-01T00:00:00Z",
        out_of_sample_to="2025-01-01T00:00:00Z",
    )
    report = _report()
    # Entry costs turn a gross winner into a NET loser: summary is no substitute.
    report = replace(
        report,
        deals=tuple(
            replace(deal, commission=-0.75) if deal.direction == "in" else deal
            for deal in report.deals
        ),
    )
    measured = writer.emit_backtest(report, identity, trial_count=5)
    view = ApprovalView(
        identity=replace(identity, stage="approved-for-demo", window_from=None, window_to=None),
        approved_at=CLOCK.isoformat(),
        code_sha256=identity.code_sha256,
        windows=(StageWindow("out-of-sample", 1, (), measured.analysis.summary),),
        optimization=OptimizationSection(available=False),
        gates=(),
    )
    return writer, measured, view


def test_native_approval_includes_existing_net_significance_and_search_pair(tmp_path):
    writer, measured, view = _setup(tmp_path)
    out = writer.emit_approval(view)
    payload = _payload(out.page_path)
    expected = significance_payload(significance_of(measured.analysis))
    assert payload["significance"] == expected
    assert expected["observed_win_rate_percent"] != view.out_of_sample.summary.win_rate_percent
    assert payload["search_cost"] == _payload(measured.page_path)["search_cost"]
    assert 'id="panel-significance"' in out.page_path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "damage",
    [
        "missing",
        "json",
        *_APPROVAL_OOS_IDENTITY_FIELDS,
        "stage",
        "significance",
        "nonfinite",
        "net_trades",
        "provenance",
    ],
)
def test_native_approval_declares_missing_or_unbound_significance(tmp_path, damage):
    writer, measured, view = _setup(tmp_path)
    path = measured.page_path
    if damage == "missing":
        path.unlink()
    elif damage == "provenance":
        metrics_path_for(path).unlink()
    else:
        original = path.read_text(encoding="utf-8")
        data = _payload(path)
        if damage in data["identity"]:
            data["identity"][damage] = "different"
        elif damage == "significance":
            data["significance"].pop("confidence_low_percent")
        elif damage == "nonfinite":
            data["significance"]["margin_percentage_points"] = float("nan")
        elif damage == "net_trades":
            data["trades"][0]["net"] = "invalid"
        replacement = "{" if damage == "json" else json.dumps(data)
        path.write_text(
            re.sub(
                r'(?<=<script id="report-data" type="application/json">).*?(?=</script>)',
                lambda _: replacement,
                original,
                flags=re.S,
            ),
            encoding="utf-8",
        )
    payload = _payload(writer.emit_approval(view).page_path)
    assert payload["significance"] is None


@pytest.mark.parametrize("field", significance_payload(assess_net_results([])))
def test_approval_rejects_every_incomplete_significance_shape(tmp_path, field):
    writer, measured, view = _setup(tmp_path)
    original = measured.page_path.read_text(encoding="utf-8")
    data = _payload(measured.page_path)
    data["significance"].pop(field)
    measured.page_path.write_text(
        re.sub(
            r'(?<=<script id="report-data" type="application/json">).*?(?=</script>)',
            lambda _: json.dumps(data),
            original,
            flags=re.S,
        ),
        encoding="utf-8",
    )
    assert _payload(writer.emit_approval(view).page_path)["significance"] is None


def test_approval_does_not_borrow_search_cost_from_a_mismatched_sidecar(tmp_path):
    writer, measured, view = _setup(tmp_path)
    sidecar = metrics_path_for(measured.page_path)
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    from rtb.reports_root import SEARCH_COST_KEY

    data[SEARCH_COST_KEY]["trial_count"] = 99
    sidecar.write_text(json.dumps(data), encoding="utf-8")
    payload = _payload(writer.emit_approval(view).page_path)
    assert payload["search_cost"] is None
    assert payload["significance"] is not None


@pytest.mark.parametrize(
    "field", [f.name for f in fields(RunIdentity) if f.name.startswith("window_")]
)
@pytest.mark.parametrize("value", [None, "2024-06-01"])
def test_approval_rejects_missing_or_wrong_actual_oos_window(tmp_path, field, value):
    writer, measured, view = _setup(tmp_path)
    original = measured.page_path.read_text(encoding="utf-8")
    data = _payload(measured.page_path)
    data["identity"][field] = value
    measured.page_path.write_text(
        re.sub(
            r'(?<=<script id="report-data" type="application/json">).*?(?=</script>)',
            lambda _: json.dumps(data),
            original,
            flags=re.S,
        ),
        encoding="utf-8",
    )
    payload = _payload(writer.emit_approval(view).page_path)
    assert payload["significance"] is None
    assert payload["search_cost"] is None
