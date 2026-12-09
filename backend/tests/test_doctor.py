import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from rtb.doctor import __main__ as doctor_main
from rtb.doctor.professional_capture import (
    ProfessionalCaptureResult,
    ProfessionalProfilePreparationResult,
)
from rtb.doctor.service import _has_complete_profile, _has_driver_ready_campaign, diagnose
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.storage import db
from tests.test_api_campaign_create import (
    _LIMITS,
    _ROBUSTNESS_CONFIG,
    _body,
)

pytest_plugins = ("tests.test_api_campaign_create",)

_VALID_PIPELINE_CONFIG = {
    "walk_forward": {},
    "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
    "monte_carlo": {},
    "optimization": {
        "axes": [{"name": "period", "step": 1.0}],
        "promotion_shortlist_k": 2,
    },
    "smoke": {"window_days": 5},
}


def _professional_configs():
    return load_pipeline_configs({**_ROBUSTNESS_CONFIG, "smoke": {"window_days": 5}})


def _create_bound_campaign(client: TestClient) -> None:
    response = client.post(
        "/campaigns",
        json=_body(campaign_id="20260821-doctor", symbol="EURUSD", timeframe="H1"),
    )
    assert response.status_code == 201


def test_doctor_refuses_global_ready_profile_without_campaign_binding(db_path: Path) -> None:
    with db.connect(db_path) as conn:
        assert not _has_driver_ready_campaign(
            conn, terminal_ids={"research_01"}, configs=_professional_configs()
        )


@pytest.mark.parametrize(
    ("terminal_ids", "spec_patch"),
    (
        ({"research_02"}, {}),
        ({"research_01"}, {"symbol": "XAUUSD"}),
        ({"research_01"}, {"timeframe": "H4"}),
    ),
    ids=("terminal", "symbol", "period"),
)
def test_doctor_refuses_campaign_scope_the_driver_would_reject(
    client: TestClient,
    db_path: Path,
    terminal_ids: set[str],
    spec_patch: dict[str, str],
) -> None:
    _create_bound_campaign(client)
    with db.connect(db_path) as conn:
        if spec_patch:
            spec = json.loads(conn.execute("SELECT spec_json FROM campaigns").fetchone()[0])
            conn.execute(
                "UPDATE campaigns SET spec_json=?",
                (json.dumps({**spec, **spec_patch}, sort_keys=True),),
            )
        assert not _has_driver_ready_campaign(
            conn, terminal_ids=terminal_ids, configs=_professional_configs()
        )


def test_doctor_accepts_campaign_bound_profile_with_exact_driver_scope(
    client: TestClient, db_path: Path
) -> None:
    _create_bound_campaign(client)
    configs = load_pipeline_configs(
        {
            **_ROBUSTNESS_CONFIG,
            "optimization": {
                **_ROBUSTNESS_CONFIG["optimization"],
                "promotion_plateau_radius": 1,
            },
            "smoke": {"window_days": 5},
        }
    )
    with db.connect(db_path) as conn:
        assert _has_driver_ready_campaign(conn, terminal_ids={"research_01"}, configs=configs)


def test_doctor_refuses_campaign_with_different_required_windows(
    client: TestClient, db_path: Path
) -> None:
    _create_bound_campaign(client)
    with db.connect(db_path) as conn:
        conn.execute("UPDATE campaigns SET oos_end_utc='2022-02-01T00:00:00Z'")
        assert not _has_driver_ready_campaign(
            conn, terminal_ids={"research_01"}, configs=_professional_configs()
        )


def test_doctor_reports_actionable_blockers_without_creating_database(tmp_path: Path) -> None:
    missing_db = tmp_path / "research.db"
    result = diagnose(
        registry_path=tmp_path / "terminals.yaml",
        database=missing_db,
        pipeline=tmp_path / "pipeline.yaml",
    )
    assert result["ready"] is False
    assert any("registry" in item for item in result["blockers"])
    assert "database does not exist" in result["blockers"]
    assert "pipeline configuration does not exist" in result["blockers"]
    assert not missing_db.exists()


@pytest.mark.parametrize(
    ("payload_screening_opt_in", "screening_flag", "expected_opt_in"),
    (
        (False, False, False),
        (None, False, False),
        (None, True, True),
        (False, True, True),
        (True, False, True),
        (True, True, True),
    ),
    ids=(
        "payload-false-default",
        "payload-omitted-default",
        "payload-omitted-cli-opt-in",
        "payload-false-cli-opt-in",
        "payload-true-default",
        "payload-true-cli-opt-in",
    ),
)
def test_professional_capture_json_reports_the_created_campaign_and_screening_opt_in(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    payload_screening_opt_in: bool | None,
    screening_flag: bool,
    expected_opt_in: bool,
) -> None:
    """The CLI must hand the already-created campaign to the React operator."""
    declarations = tmp_path / "profile.json"
    declarations.write_text('{"model": 4}', encoding="utf-8")
    campaign = tmp_path / "campaign.json"
    campaign_payload = {
        "campaign_id": "20260821-doctor-handoff",
        "spec": {},
        "limits": {},
        "train_start_utc": "2020-01-01T00:00:00Z",
        "train_end_utc": "2021-01-01T00:00:00Z",
        "validation_start_utc": "2021-01-01T00:00:00Z",
        "validation_end_utc": "2021-06-01T00:00:00Z",
        "oos_start_utc": "2021-06-01T00:00:00Z",
        "oos_end_utc": "2022-01-01T00:00:00Z",
        "symbol": "EURUSD",
        "period": "H1",
        "real_tick_admission_policy": "real-ticks-only",
        "capture_wall_clock_seconds": 3600.5,
    }
    if payload_screening_opt_in is not None:
        campaign_payload["screening_opt_in"] = payload_screening_opt_in
    campaign.write_text(json.dumps(campaign_payload), encoding="utf-8")
    connection = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(doctor_main.db, "connect", lambda _path: connection)
    monkeypatch.setattr(
        doctor_main, "load_registry", lambda _path: SimpleNamespace(get=lambda _id: object())
    )
    monkeypatch.setattr(doctor_main, "resolve_pipeline_jobs_root", lambda _path: tmp_path)
    from rtb.walkforward.config import WalkForwardConfig

    monkeypatch.setattr(doctor_main, "load_pipeline_config_file", lambda _path: SimpleNamespace(
        walk_forward=WalkForwardConfig()))
    captured_requests: list[object] = []

    def capture(*args, **_kwargs):
        captured_requests.append(args[2])
        return ProfessionalCaptureResult(
            profile_id=7,
            campaign_id=41,
            public_campaign_id="20260821-doctor-handoff",
            real_tick_admission_policy="real-ticks-only",
            real_tick_coverage=(
                {
                    "start_utc": "2020-01-01T00:00:00Z",
                    "end_exclusive_utc": "2020-01-02T00:00:00Z",
                    "tradable_minutes": 1,
                    "covered_minutes": 1,
                    "missing_ranges": (),
                },
            ),
        )

    monkeypatch.setattr(doctor_main, "capture_professional_campaign", capture)
    monkeypatch.setattr(
        doctor_main,
        "diagnose",
        lambda **_kwargs: {"ready": True, "blockers": []},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "rtb.doctor",
            "--capture",
            str(declarations),
            "--capture-professional",
            str(campaign),
            "--terminal-id",
            "research_01",
            "--json",
        ]
        + (["--screening"] if screening_flag else []),
    )

    assert doctor_main.main() == 0
    assert captured_requests[0].capture_wall_clock_seconds == 3600.5
    assert captured_requests[0].screening_opt_in is expected_opt_in

    assert json.loads(capsys.readouterr().out) == {
        "blockers": [],
        "campaign_id": "20260821-doctor-handoff",
        "campaign_row_id": 41,
        "profile_id": 7,
        "real_tick_admission_policy": "real-ticks-only",
        "real_tick_coverage": [
            {
                "start_utc": "2020-01-01T00:00:00Z",
                "end_exclusive_utc": "2020-01-02T00:00:00Z",
                "tradable_minutes": 1,
                "covered_minutes": 1,
                "missing_ranges": [],
            }
        ],
        "ready": True,
    }


def test_doctor_malformed_professional_capture_does_not_open_database_or_capture_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    declarations = tmp_path / "profile.json"
    declarations.write_text('{"model": 4}', encoding="utf-8")
    campaign = tmp_path / "campaign.json"
    campaign.write_text("{", encoding="utf-8")
    monkeypatch.setattr(
        doctor_main.db,
        "connect",
        lambda _path: pytest.fail("malformed input must not open the database"),
    )
    monkeypatch.setattr(
        doctor_main,
        "capture_professional_campaign",
        lambda *_args, **_kwargs: pytest.fail("malformed input must not capture a profile"),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "rtb.doctor",
            "--capture",
            str(declarations),
            "--capture-professional",
            str(campaign),
            "--terminal-id",
            "research_01",
        ],
    )

    with pytest.raises(json.JSONDecodeError):
        doctor_main.main()


@pytest.mark.parametrize(
    ("screening_flag", "expected_opt_in"),
    ((True, True), (False, False)),
    ids=("screening", "default"),
)
def test_doctor_professional_capture_persists_the_canonical_funnel(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    screening_flag: bool,
    expected_opt_in: bool,
) -> None:
    """The doctor CLI must persist its flag, not merely forward a request."""
    from rtb.doctor import professional_capture as capture_service
    from rtb.fidelity import ExecutionFidelityPolicy
    from rtb.registry import Mode, TerminalConfig
    from rtb.storage.campaigns import CampaignRepository
    from rtb.storage.funnel import ExecutionFidelityRepository
    from tests.test_professional_capture_service import _seed_product_profile

    db_path = tmp_path / "doctor.db"
    conn = db.connect(db_path)
    profile_id = _seed_product_profile(conn)
    conn.close()
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(
        capture_service, "capture_profile", lambda *_args, **_kwargs: profile_id
    )
    terminal = TerminalConfig(
        id="research_01", path="C:/MT5/Research-01/terminal64.exe",
        mode=Mode.RESEARCH, installed=True,
    )
    monkeypatch.setattr(
        doctor_main, "load_registry", lambda _path: SimpleNamespace(get=lambda _id: terminal)
    )
    monkeypatch.setattr(doctor_main, "diagnose", lambda **_kwargs: {"ready": True, "blockers": []})

    declarations = tmp_path / "profile.json"
    declarations.write_text('{"model": 4, "symbol": "EURUSD"}', encoding="utf-8")
    campaign = tmp_path / "campaign.json"
    campaign.write_text(
        json.dumps(
            {
                "campaign_id": "20260821-doctor-screening",
                "spec": {},
                "limits": _LIMITS,
                "train_start_utc": "2020-01-01T00:00:00Z",
                "train_end_utc": "2021-01-01T00:00:00Z",
                "validation_start_utc": "2021-01-01T00:00:00Z",
                "validation_end_utc": "2021-06-01T00:00:00Z",
                "oos_start_utc": "2021-06-01T00:00:00Z",
                "oos_end_utc": "2022-01-01T00:00:00Z",
                "symbol": "EURUSD",
                "period": "H1",
                "real_tick_admission_policy": "real-ticks-only",
            }
        ),
        encoding="utf-8",
    )
    pipeline = tmp_path / "config" / "pipeline.json"
    pipeline.parent.mkdir()
    pipeline.write_text(
        json.dumps({**_ROBUSTNESS_CONFIG, "smoke": {"window_days": 5}}), encoding="utf-8"
    )
    argv = [
        "rtb.doctor", "--capture", str(declarations), "--capture-professional", str(campaign),
        "--terminal-id", "research_01", "--database", str(db_path), "--pipeline",
        str(pipeline), "--json",
    ]
    if screening_flag:
        argv.append("--screening")
    monkeypatch.setattr(sys, "argv", argv)

    assert doctor_main.main() == 0

    with db.connect(db_path) as verification_conn:
        stored = CampaignRepository(verification_conn).get("20260821-doctor-screening")
        assert bool(stored.screening_opt_in) is expected_opt_in
        # Both screening modes create a NEW campaign, so both atomically pin
        # the canonical funnel. The capture itself is mocked; no terminal or
        # Doctor process is invoked by this behavior test.
        assert (
            ExecutionFidelityRepository(verification_conn).require(stored.id).name
            == ExecutionFidelityPolicy().name
        )


def test_doctor_rejects_partial_or_malformed_profile() -> None:
    conn = db.connect(":memory:")
    conn.execute(
        "INSERT INTO tester_execution_profiles VALUES (1,1,4,'{\"model\":4}',?, 'now')", ("0" * 64,)
    )
    conn.execute(
        "INSERT INTO execution_profile_fields VALUES (1,'model','4','observed',"
        "'terminal','now','verified')"
    )
    assert not _has_complete_profile(conn)


def test_profile_only_professional_preparation_leaves_campaign_creation_to_mission_authorization(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regression: the supported Doctor boundary must not pre-create a campaign.

    The owned terminal/data capture is faked, but the real capture service and
    selectable-profile validation boundary are used.  Mission authorization is
    intentionally the first campaign writer.
    """
    from rtb.doctor import professional_capture as capture_service
    from rtb.registry import Mode, TerminalConfig
    from rtb.storage.campaigns import ExecutionProfileRepository
    from tests.test_professional_capture_service import _seed_product_profile

    database = tmp_path / "profile-only.sqlite3"
    conn = db.connect(database)
    profile_id = _seed_product_profile(conn)
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(
        capture_service, "require_profile_capture_available", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        capture_service, "load_professional_evidence_authority", lambda **_kwargs: object()
    )
    monkeypatch.setattr(capture_service, "capture_profile", lambda *_args, **_kwargs: profile_id)
    terminal = TerminalConfig(
        id="research_01", path="C:/MT5/Research-01/terminal64.exe",
        mode=Mode.RESEARCH, installed=True,
    )
    request = capture_service.ProfessionalCampaignRequest(
        campaign_id="20260822-eurusd-h1-profile-only-001",
        spec={}, limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z", validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z", oos_end_utc="2022-01-01T00:00:00Z",
        symbol="EURUSD", period="H1", real_tick_admission_policy="real-ticks-only",
    )

    prepared = capture_service.prepare_professional_profile(
        conn, terminal, request, {"model": 4, "symbol": "EURUSD"},
        _professional_configs(), launcher=SimpleNamespace(),
    )

    assert prepared.profile_id == profile_id
    assert prepared.real_tick_admission_policy == "real-ticks-only"
    assert prepared.real_tick_coverage
    assert ExecutionProfileRepository(conn).get_selectable(profile_id).id == profile_id
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0


def test_doctor_profile_only_cli_uses_explicit_preparation_option(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    declarations = tmp_path / "profile.json"
    declarations.write_text('{"model": 4}', encoding="utf-8")
    preparation = tmp_path / "preparation.json"
    preparation.write_text(
        json.dumps(
            {
                "campaign_id": "20260822-eurusd-h1-profile-only-001",
                "spec": {},
                "limits": _LIMITS,
                "train_start_utc": "2020-01-01T00:00:00Z",
                "train_end_utc": "2021-01-01T00:00:00Z",
                "validation_start_utc": "2021-01-01T00:00:00Z",
                "validation_end_utc": "2021-06-01T00:00:00Z",
                "oos_start_utc": "2021-06-01T00:00:00Z",
                "oos_end_utc": "2022-01-01T00:00:00Z",
                "symbol": "EURUSD",
                "period": "H1",
            }
        ),
        encoding="utf-8",
    )
    connection = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(doctor_main.db, "connect", lambda _path: connection)
    monkeypatch.setattr(
        doctor_main, "load_registry", lambda _path: SimpleNamespace(get=lambda _id: object())
    )
    monkeypatch.setattr(doctor_main, "resolve_pipeline_jobs_root", lambda _path: tmp_path)
    from rtb.walkforward.config import WalkForwardConfig

    monkeypatch.setattr(doctor_main, "load_pipeline_config_file", lambda _path: SimpleNamespace(
        walk_forward=WalkForwardConfig()))
    captured_requests: list[object] = []

    def prepare(*args, **_kwargs):
        captured_requests.append(args[2])
        return ProfessionalProfilePreparationResult(
            profile_id=7,
            real_tick_admission_policy="legacy-unspecified",
            real_tick_coverage=(),
            capture_operation_id="capture-1",
        )

    monkeypatch.setattr(doctor_main, "prepare_professional_profile", prepare)
    # No campaign is intentional at this boundary, so the general readiness
    # diagnosis remains blocked even though profile preparation succeeds.
    monkeypatch.setattr(
        doctor_main,
        "diagnose",
        lambda **_kwargs: {"ready": False, "blockers": ["no driver-ready campaign"]},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "rtb.doctor",
            "--capture",
            str(declarations),
            "--prepare-professional-profile",
            str(preparation),
            "--terminal-id",
            "research_01",
            "--json",
        ],
    )

    assert doctor_main.main() == 0
    assert captured_requests[0].campaign_id == "20260822-eurusd-h1-profile-only-001"
    assert json.loads(capsys.readouterr().out) == {
        "blockers": ["no driver-ready campaign"],
        "profile_id": 7,
        "profile_preparation": "completed",
        "real_tick_admission_policy": "legacy-unspecified",
        "real_tick_coverage": [],
        "ready": False,
    }


def test_doctor_accepts_pipeline_content_accepted_by_production_loader(tmp_path: Path) -> None:
    pipeline = tmp_path / "config" / "pipeline.json"
    pipeline.parent.mkdir()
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
