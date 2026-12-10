"""Professional capture must reject impossible folds before opening storage."""

import json
import sys
from types import SimpleNamespace

import pytest

from rtb.doctor import __main__ as doctor
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import FoldWindowError


@pytest.mark.parametrize("mode", ["--capture-professional", "--prepare-professional-profile"])
@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD"])
def test_doctor_rejects_impossible_folds_before_open(tmp_path, monkeypatch, mode, symbol):
    campaign = tmp_path / "campaign.json"
    campaign.write_text(json.dumps({
        "campaign_id": "20260101-test-001", "spec": {}, "limits": {},
        "train_start_utc": "2020-01-01", "train_end_utc": "2021-01-01",
        "validation_start_utc": "2021-01-02", "validation_end_utc": "2024-11-25",
        "oos_start_utc": "2024-11-26", "oos_end_utc": "2025-01-01",
        "symbol": symbol, "period": "H1",
    }), encoding="utf-8")
    declarations = tmp_path / "declarations.json"
    declarations.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["doctor", mode, str(campaign), "--capture",
                                    str(declarations), "--terminal-id", "test"])
    monkeypatch.setattr(doctor, "load_registry", lambda _: SimpleNamespace(get=lambda _: object()))
    monkeypatch.setattr(doctor, "resolve_pipeline_jobs_root", lambda _: None)
    monkeypatch.setattr(doctor, "load_pipeline_config_file", lambda _: SimpleNamespace(
        walk_forward=WalkForwardConfig(n_folds=5, min_fold_days=365)))
    opened = []
    def open_db(path):
        opened.append(path)
        raise AssertionError("database opened before geometry validation")

    monkeypatch.setattr(doctor.db, "connect", open_db)

    with pytest.raises(FoldWindowError, match=r"358 day\(s\).*1791-day.*5 fold\(s\).*365"):
        doctor.main()
    assert opened == []
