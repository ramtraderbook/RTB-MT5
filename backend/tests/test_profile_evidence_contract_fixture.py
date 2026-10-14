"""Shared source-derived EXPECTED candidate; real binder equality is required at runtime.

Synthetic native input/window provenance only, never attested MT5 completion.
The fixture is never rewritten by these tests.
"""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from rtb.optimization.profile_config import EligibleParameter, PercentAxis
from rtb.orchestrator.profile_evidence_binding import OatReportContext, bind_oat_profile_evidence
from rtb.reporting.models import profile_evidence_payload
from rtb.sensitivity.models import GridPointResult, build_sensitivity_result
from rtb.sensitivity.profile_config import PercentageOatConfig
from rtb.sensitivity.profile_plan import build_percentage_oat_plan

FIXTURE = Path(__file__).parent / "fixtures/profile-evidence/sensitivity-oat.json"


def real_oat_payload():
    config = PercentageOatConfig(
        (PercentAxis("x", requested_levels=3),),
        (EligibleParameter("x", "int", 0, -1, 1, "bars"),),
        "strategy", "revision-1", min_trades_per_point=1,
    )
    provenance = {"source": "synthetic-native-input-window;not-attested-MT5",
        "candidate_id": "candidate", "campaign_id": "campaign",
        "evaluation_from_utc": "2020-01-01T00:00:00Z",
        "evaluation_to_utc": "2021-05-31"}
    plan = build_percentage_oat_plan({"x": 0}, config, anchor_provenance=provenance)
    grid = plan.grid()
    rows = (GridPointResult(0, None, 0, 100, 2, 3, 10, 10, 1),)
    result = build_sensitivity_result({"x": 0}, grid, rows,
        max_neighbor_profit_degradation=0.5)
    context = OatReportContext(plan.envelope_json, "candidate", "campaign",
        (provenance["evaluation_from_utc"], provenance["evaluation_to_utc"]))
    before = result.to_json()
    payload = json.loads(bind_oat_profile_evidence(context, result))
    assert result.to_json() == before
    assert payload["source_plan"] == plan.envelope()
    material = {key: value for key, value in plan.envelope().items() if key != "plan_digest"}
    digest = hashlib.sha256(json.dumps(material, sort_keys=True, separators=(",", ":"),
        ensure_ascii=True, allow_nan=False).encode()).hexdigest()
    assert payload["source_plan"]["plan_digest"] == digest
    return payload


def assert_public_contract(actual, expected):
    # Whole-document equality detects field names, values and schema drift.
    assert json.dumps(actual, sort_keys=True, separators=(",", ":"), allow_nan=False) == (
        json.dumps(expected, sort_keys=True, separators=(",", ":"), allow_nan=False))
    assert profile_evidence_payload(json.dumps(actual)) == actual
    assert actual["state"] == "partial_provenance"
    assert actual["statistics"]["population"]["model"] is None
    assert actual["statistics"]["A"] is actual["statistics"]["C"] is None


def test_f3_real_binder_matches_shared_expected_candidate_without_golden_rewrite():
    before = FIXTURE.read_bytes()
    candidate = json.loads(before)
    assert candidate["preparation_status"] == "UNVERIFIED_SOURCE_DERIVED_EXPECTED"
    assert_public_contract(real_oat_payload(), candidate["payload"])
    assert FIXTURE.read_bytes() == before


@pytest.mark.parametrize("mutation", ["field_rename", "schema_drift"])
def test_f3_public_contract_detects_field_and_schema_drift(mutation):
    expected = json.loads(FIXTURE.read_bytes())["payload"]
    actual = copy.deepcopy(real_oat_payload())
    if mutation == "field_rename":
        actual["statistics"]["population"]["renamed_stage"] = (
            actual["statistics"]["population"].pop("stage"))
    else:
        actual["schema_version"] = 2
    with pytest.raises(AssertionError):
        assert_public_contract(actual, expected)
