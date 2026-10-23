"""Read-only opening counts must not alias closing rows or another execution."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from rtb.report_archive_binding import encode_binding, make_binding
from rtb.storage.final_results_artifacts import historical_report
from tests.test_final_results_artifacts import IDENTITY, write_report


def _report_with_openings(root: Path, completed: int = 2, incomplete: int = 1):
    path = write_report(root)
    data = json.loads(path.read_text().split('application/json">', 1)[1].split('</script>')[0])
    identity = {
        "candidate_id": IDENTITY["candidate_id"], "role": "initial_is", "stage": "in-sample",
        "run_identity": "b" * 64, "attempt_identity": None, "schema_version": 1,
        "calculation_version": "backtest-snapshot-v1",
        "rich_calculation_version": "backtest-rich-v1",
    }
    metrics = []
    for name, value, basis in (
        ("completed_trade_count", completed, "completed_round_trip"),
        ("incomplete_trade_count", incomplete, "incomplete_opening_lifecycle"),
    ):
        metrics.append({
            "identifier": name, "value": value, "status": "available", "unit": "count",
            "source": "rtb_derived", "basis": basis, "count_basis": basis,
            "formula_version": "pairer-volume-lifecycle-v1", "window_basis": "full_report_window",
        })
    entry = {
        "role": "initial_is", "stage": "in-sample", "scoped_candidate_id": IDENTITY["candidate_id"],
        "run_identity": identity["run_identity"], "attempt_identity": None,
        "snapshot": {"available": True, "identity": identity, "context": {
            "report_window_start": {"status": "available", "value": "2020-01-01"},
            "report_window_end": {"status": "available", "value": "2020-02-01"},
        }, "groups": [{"key": "trades", "metrics": metrics}]},
    }
    data["role_snapshot"] = {"available": True, "entry": entry}
    return path, data


def _save(root: Path, path: Path, data: dict, *, bind: bool = True) -> None:
    path.write_text('<script id="report-data" type="application/json">' + json.dumps(data)
                    + '</script>', encoding="utf-8")
    if bind:
        binding = make_binding(root / "reports", path, path.read_bytes(), data["identity"],
                               data["role_snapshot"]["entry"])
        path.with_suffix(".identity.json").write_text(encode_binding(binding), encoding="utf-8")


@pytest.mark.parametrize(("completed", "incomplete", "expected"), [(2, 1, 3), (1, 0, 1), (0, 0, 0)])
def test_historical_openings_include_unclosed_positions_not_closing_rows(
    tmp_path: Path, completed: int, incomplete: int, expected: int,
) -> None:
    path, data = _report_with_openings(tmp_path, completed, incomplete)
    _save(tmp_path, path, data)
    before = path.read_bytes()
    run = historical_report(tmp_path, IDENTITY)
    assert run["opened_operations"]["status"] == "available"
    assert run["opened_operations"]["value"] == expected
    assert run["metrics"]["total_trades"] == 130  # The original closing-row scalar is unchanged.
    assert run["authentication"]["status"] == "recorded_only"
    assert path.read_bytes() == before


@pytest.mark.parametrize("defect", [
    "missing_snapshot", "missing_binding", "foreign_candidate", "foreign_role", "foreign_stage",
    "foreign_run", "foreign_window", "future_version", "missing_incomplete", "partial_evidence",
    "negative", "boolean", "fractional", "duplicate", "foreign_basis",
    "missing_run", "boolean_version", "bad_metric_container",
])
def test_historical_opening_count_refuses_missing_ambiguous_or_foreign_evidence(
    tmp_path: Path, defect: str,
) -> None:
    path, data = _report_with_openings(tmp_path)
    entry = data["role_snapshot"]["entry"]
    snapshot = entry["snapshot"]
    metric = snapshot["groups"][0]["metrics"][1]
    if defect == "foreign_candidate":
        snapshot["identity"]["candidate_id"] = "another"
    elif defect == "foreign_role":
        snapshot["identity"]["role"] = "final_oos"
    elif defect == "foreign_stage":
        snapshot["identity"]["stage"] = "out-of-sample"
    elif defect == "foreign_run":
        snapshot["identity"]["run_identity"] = "c" * 64
    elif defect == "foreign_window":
        snapshot["context"]["report_window_start"]["value"] = "2019-01-01"
    elif defect == "future_version":
        snapshot["identity"]["schema_version"] = 99
    elif defect == "missing_incomplete":
        snapshot["groups"][0]["metrics"].pop()
    elif defect == "partial_evidence":
        metric["status"] = "unavailable"
    elif defect == "negative":
        metric["value"] = -1
    elif defect == "boolean":
        metric["value"] = True
    elif defect == "fractional":
        metric["value"] = 1.5
    elif defect == "duplicate":
        snapshot["groups"][0]["metrics"].append(deepcopy(metric))
    elif defect == "foreign_basis":
        metric["basis"] = "closing_deal_rows"
    elif defect == "missing_run":
        snapshot["identity"]["run_identity"] = entry["run_identity"] = None
    elif defect == "boolean_version":
        snapshot["identity"]["schema_version"] = True
    elif defect == "bad_metric_container":
        snapshot["groups"][0]["metrics"] = None
    elif defect == "missing_snapshot":
        data.pop("role_snapshot")
    _save(tmp_path, path, data, bind=defect not in {"missing_binding", "missing_snapshot"})
    run = historical_report(tmp_path, IDENTITY)
    assert run["available"] is True
    assert run["opened_operations"]["status"] == "unavailable"
    assert run["opened_operations"]["value"] is None
    assert run["metrics"]["total_trades"] == 130
