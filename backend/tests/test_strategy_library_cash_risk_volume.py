"""Public preview regression checks; synthetic isolated data, never native execution."""

from pathlib import Path

import pytest

from rtb.flow.models import StrategyDesign
from rtb.storage.strategy_library import LIBRARY_CHECK_KINDS
from tests.test_strategy_library_preview import (
    _FAST_PERIOD_ONLY_CONTRACT,
    _build_env,
    _request,
)
from tests.test_strategy_library_publication import _design


def _cash_env(tmp_path, minimum=0.01, maximum=100.0, *, qualified=True):
    original = _design(declared_directions=None) if minimum is maximum is None else _design()
    data = original.model_dump(mode="json")
    data["risk"] = {
        "mode": "fixed_cash_risk", "risk_per_trade": 50.0,
        "min_lot": minimum, "max_lot": maximum,
    }
    return _build_env(
        tmp_path,
        design=StrategyDesign.model_validate(data),
        declared_directions=None if minimum is maximum is None else ("LONG",),
        supported_inputs=_FAST_PERIOD_ONLY_CONTRACT,
        checks=dict.fromkeys(LIBRARY_CHECK_KINDS, "passed") if qualified else {},
    )


def _files(root: Path):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_cash_risk_uses_original_bounds_not_an_unused_fixed_lot(tmp_path, capsys):
    env = _cash_env(tmp_path)
    service = env.service()
    before = service.get_version(env.version_id).to_document()
    files = _files(env.artifact_root)
    changes = env.conn.total_changes
    env.conn.execute("PRAGMA query_only=ON")
    capsys.readouterr()

    preview = service.preview_reuse(_request(env))

    criterion = preview.criterion("volume_prerequisites")
    assert criterion.status == "compatible"
    assert "cash-risk" in criterion.reason
    assert criterion.evidence["cash_risk_bounds"] == {"minimum": 0.01, "maximum": 100.0}
    assert "pinned_lot_inputs" not in criterion.evidence
    assert preview.qualified and preview.executable and not preview.blockers
    assert service.get_version(env.version_id).to_document() == before
    assert env.conn.total_changes == changes
    assert _files(env.artifact_root) == files
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


@pytest.mark.parametrize(
    "minimum,maximum,status",
    [
        (0.011, 0.019, "incompatible"),  # No broker grid point in the envelope.
        (0.015, 0.02, "compatible"),  # Inclusive boundary admits exactly one point.
        (101.0, 200.0, "incompatible"),
        (0.001, 0.009, "incompatible"),
        (0.005, 0.02, "compatible"),  # Runtime broker minimum remains a clamp.
        (None, 0.02, "compatible"),
        (0.02, None, "compatible"),
        (None, None, "unknown"),  # Historical unbounded cash-risk is not authority.
    ],
)
def test_cash_risk_requires_a_grid_point_inside_authoritative_clamps(
    tmp_path, minimum, maximum, status,
):
    env = _cash_env(tmp_path, minimum, maximum)
    before = env.conn.total_changes
    files = _files(env.artifact_root)
    env.conn.execute("PRAGMA query_only=ON")

    preview = env.service().preview_reuse(_request(env))

    assert preview.criterion("volume_prerequisites").status == status
    assert preview.executable is (status == "compatible")
    assert env.conn.total_changes == before
    assert _files(env.artifact_root) == files


def test_cash_risk_without_selected_profile_remains_unknown(tmp_path):
    env = _cash_env(tmp_path)
    preview = env.service().preview_reuse(_request(env, profile_id=999))
    assert preview.criterion("volume_prerequisites").status == "unknown"
    assert not preview.executable


def test_cash_risk_does_not_replace_native_qualification(tmp_path):
    env = _cash_env(tmp_path, qualified=False)
    preview = env.service().preview_reuse(_request(env))
    assert preview.criterion("volume_prerequisites").status == "compatible"
    assert not preview.qualified and not preview.executable


@pytest.mark.parametrize("lot,status", [(0.1, "compatible"), (0.015, "incompatible")])
def test_fixed_lot_still_uses_exact_pinned_value_without_rounding(tmp_path, lot, status):
    original = _design().model_dump(mode="json")
    original["risk"]["fixed_lot"] = lot
    env = _build_env(
        tmp_path, design=StrategyDesign.model_validate(original),
        supported_inputs=_FAST_PERIOD_ONLY_CONTRACT,
        checks=dict.fromkeys(LIBRARY_CHECK_KINDS, "passed"),
    )
    preview = env.service().preview_reuse(_request(env))
    criterion = preview.criterion("volume_prerequisites")
    assert criterion.status == status
    assert criterion.evidence["pinned_lot_inputs"] == {"InpFixedLot": lot}
    assert "cash_risk_bounds" not in criterion.evidence
    assert preview.executable is (status == "compatible")
