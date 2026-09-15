from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest

from rtb.fidelity import ExecutionFidelityPolicy
from tests.test_api_operator_workflow import _setup


def _configure_funnel_profile(settings: object) -> None:
    profile_path = Path(settings.pipeline_profile_root) / "config" / "pipeline.json"
    document = json.loads(profile_path.read_text(encoding="utf-8"))
    document["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
    document["optimization"]["promotion_shortlist_k"] = 2
    profile_path.write_text(json.dumps(document), encoding="utf-8")


@pytest.mark.parametrize(
    ("coverage", "expected_status"),
    [("complete", "covered"), ("incomplete", "missing"), ("legacy", "unknown")],
)
def test_readiness_previews_tick_coverage_without_dispatch_or_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, coverage: str, expected_status: str,
) -> None:
    client, database, settings = _setup(tmp_path, coverage=coverage)
    _configure_funnel_profile(settings)
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    launch = Mock()
    dispatch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    monkeypatch.setattr("rtb.api.routes.jobs.admit_candidate_drive", dispatch)
    before = database.read_bytes()

    response = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )

    assert response.status_code == 200
    preview = response.json()["preview"]
    assert preview["tick_coverage"]["status"] == expected_status
    assert preview["requested"]["status"] == "known"
    assert preview["requested"]["windows"]
    if coverage == "complete":
        assert preview["tick_coverage"]["windows"]
        assert [
            (row["start_utc"], row["end_exclusive_utc"])
            for row in preview["tick_coverage"]["windows"]
        ] == [
            (row["start_utc"], row["end_exclusive_utc"])
            for row in preview["requested"]["windows"]
        ]
        assert all(
            row["covered_minutes"] == row["tradable_minutes"] == 1
            for row in preview["tick_coverage"]["windows"]
        )
    assert preview["complexity"] == {
        "observed": 1.0,
        "limit": 100.0,
        "status": "below",
    }
    assert preview["predeclared"]["immutable_robustness_config_pin"] is True
    assert database.read_bytes() == before
    dispatch.assert_not_called()
    launch.assert_not_called()


def test_readiness_exposes_unattended_unknowns_without_inventing_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _database, settings = _setup(tmp_path)
    _configure_funnel_profile(settings)
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())

    response = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )

    assert response.status_code == 200
    unattended = response.json()["preview"]["predeclared"]["unattended"]
    assert unattended["status"] == "unknown"
    assert unattended["oos_spend_authorization"] == {
        "status": "unknown",
        "reason": (
            "campaign-scoped unattended OOS authorization is not persisted; "
            "oos_spend_confirmed is supplied to each drive"
        ),
    }
    assert unattended["required_operator_decisions"] == {
        "status": "unknown",
        "reason": (
            "creation-time unattended operator decisions and their applicability "
            "are not persisted as campaign facts"
        ),
    }
    assert unattended["execution_fidelity"] == {
        "status": "ready",
        "campaign_policy": {"status": "ready", "name": "funnel-v1"},
        "selected_profile": {"status": "ready", "name": "funnel-v1"},
        "reason": None,
    }


def test_readiness_projects_persisted_and_selected_funnel_fidelity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _database, settings = _setup(tmp_path, screening_opt_in=True)
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    profile_path = Path(settings.pipeline_profile_root) / "config" / "pipeline.json"
    profile_document = json.loads(profile_path.read_text(encoding="utf-8"))
    profile_document["execution_fidelity"] = json.loads(
        ExecutionFidelityPolicy().canonical_json()
    )
    profile_document["optimization"]["promotion_shortlist_k"] = 2
    profile_path.write_text(json.dumps(profile_document), encoding="utf-8")

    response = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )

    assert response.status_code == 200
    fidelity = response.json()["preview"]["predeclared"]["unattended"][
        "execution_fidelity"
    ]
    assert fidelity == {
        "status": "ready",
        "campaign_policy": {"status": "ready", "name": "funnel-v1"},
        "selected_profile": {"status": "ready", "name": "funnel-v1"},
        "reason": None,
    }


def test_durable_drive_refuses_profile_fidelity_drift_without_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, settings = _setup(tmp_path, screening_opt_in=True)
    profile_path = Path(settings.pipeline_profile_root) / "config" / "pipeline.json"
    profile_document = json.loads(profile_path.read_text(encoding="utf-8"))
    profile_document["optimization"]["promotion_shortlist_k"] = 2
    profile_path.write_text(json.dumps(profile_document), encoding="utf-8")
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    monkeypatch.setattr("rtb.operator_jobs.admission.profile_matches", lambda *_args: True)
    monkeypatch.setattr(
        "rtb.operator_jobs.admission.ExecutionFidelityRepository",
        lambda _conn: type("Fidelity", (), {"require": lambda _self, _campaign_id: object()})(),
    )

    response = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
            "idempotency_key": "fidelity-drift",
        },
    )

    assert response.status_code == 422
    assert "execution fidelity differs" in response.json()["detail"]
    assert launch.call_count == 0
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone() == (0,)


def test_unattended_fidelity_marks_missing_campaign_pin_incompatible() -> None:
    from rtb.operator_jobs.readiness import unattended_prerequisites_preview

    preview = unattended_prerequisites_preview(
        campaign_execution_fidelity=None,
        selected_profile_execution_fidelity="funnel-v1",
        selected_profile_evaluated=True,
    )

    assert preview["execution_fidelity"] == {
        "status": "missing",
        "campaign_policy": {"status": "missing", "name": None},
        "selected_profile": {"status": "ready", "name": "funnel-v1"},
        "reason": "campaign has no persisted execution fidelity policy; create a new campaign",
    }


def test_drive_rechecks_coverage_after_a_covered_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preview evidence is observational; dispatch re-evaluates authority."""
    client, database, settings = _setup(tmp_path, coverage="complete")
    _configure_funnel_profile(settings)
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    monkeypatch.setattr("rtb.operator_jobs.admission.profile_matches", lambda *_args: True)
    monkeypatch.setattr("rtb.operator_jobs.admission._validate", lambda _arguments: None)

    preview = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )
    assert preview.status_code == 200
    assert preview.json()["preview"]["tick_coverage"]["status"] == "covered"

    with sqlite3.connect(database) as conn:
        profile_json = '{"model":4,"schema_version":1}'
        replacement = conn.execute(
            "INSERT INTO tester_execution_profiles VALUES(NULL,1,4,?,?,?) RETURNING id",
            (profile_json, hashlib.sha256(profile_json.encode()).hexdigest(), "now"),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO execution_profile_supersessions VALUES(1,?,?,?,?)",
            (replacement, "fresh capture", "operator", "now"),
        )

    drive = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert drive.status_code == 422
    assert "bound profile authority is absent or stale" in drive.json()["detail"]
    launch.assert_not_called()


@pytest.mark.parametrize(
    ("observed", "limit", "expected_status"),
    [(49.0, 50.0, "below"), (50.0, 50.0, "equal"), (51.0, 50.0, "above")],
)
def test_complexity_preview_reports_the_limit_boundary(
    observed: float, limit: float, expected_status: str,
) -> None:
    from rtb.operator_jobs.readiness import complexity_preview

    assert complexity_preview(observed, {"max_strategy_complexity_score": limit}) == {
        "observed": observed,
        "limit": limit,
        "status": expected_status,
    }
