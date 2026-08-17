import json
from pathlib import Path

import pytest

from rtb.doctor.service import _has_complete_profile, diagnose
from rtb.storage import db

_VALID_PIPELINE_CONFIG = {
    "walk_forward": {},
    "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
    "monte_carlo": {},
    "optimization": {"axes": [{"name": "period", "step": 1.0}]},
    "smoke": {"window_days": 5},
}


def test_doctor_reports_actionable_blockers_without_creating_database(tmp_path: Path) -> None:
    missing_db = tmp_path / "research.db"
    result = diagnose(registry_path=tmp_path / "terminals.yaml", database=missing_db,
                      pipeline=tmp_path / "pipeline.yaml")
    assert result["ready"] is False
    assert any("registry" in item for item in result["blockers"])
    assert "database does not exist" in result["blockers"]
    assert "pipeline configuration does not exist" in result["blockers"]
    assert not missing_db.exists()


def test_doctor_rejects_partial_or_malformed_profile() -> None:
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO tester_execution_profiles VALUES (1,1,4,'{\"model\":4}',?, 'now')",
                 ("0" * 64,))
    conn.execute("INSERT INTO execution_profile_fields VALUES (1,'model','4','observed',"
                 "'terminal','now','verified')")
    assert not _has_complete_profile(conn)


def test_doctor_accepts_pipeline_content_accepted_by_production_loader(tmp_path: Path) -> None:
    pipeline = tmp_path / "pipeline.json"
    pipeline.write_text(json.dumps(_VALID_PIPELINE_CONFIG), encoding="utf-8")

    result = diagnose(
        registry_path=tmp_path / "terminals.yaml",
        database=tmp_path / "research.db",
        pipeline=pipeline,
    )

    assert not any("pipeline configuration" in item for item in result["blockers"])


@pytest.mark.parametrize(
    "content",
    (
        "",
        "{not-json",
        "walk_forward: {}",
        "{}",
        json.dumps({**_VALID_PIPELINE_CONFIG, "walk_forward": {"n_folds": 0}}),
    ),
    ids=("empty", "malformed-json", "yaml", "schema-invalid", "value-invalid"),
)
def test_doctor_rejects_pipeline_content_refused_by_production_loader(
    tmp_path: Path, content: str
) -> None:
    pipeline = tmp_path / "pipeline.json"
    pipeline.write_text(content, encoding="utf-8")

    result = diagnose(
        registry_path=tmp_path / "terminals.yaml",
        database=tmp_path / "research.db",
        pipeline=pipeline,
    )

    assert result["ready"] is False
    assert any("pipeline configuration is unusable" in item for item in result["blockers"])
