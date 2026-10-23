"""T2b: new Monte Carlo work requires a declared risk policy (S3/S6).

Every case goes through a public interface (HTTP, the mission coordinator,
the doctor capture service, drive admission or the driver) and asserts the
persisted effect, not an internal helper. Legacy campaigns are created by
simulating the pre-T2b creation path (the policy requirement patched out),
which is the only way such a campaign can exist today.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateRepository,
)
from rtb.storage.operator_jobs import OperatorJobRepository
from tests.test_api_operator_workflow import (
    _PROFILE,
    _authorize_existing_campaign_mission,
    _campaign_body,
    _setup,
)

# TEST-ONLY operational values; never program defaults.
TEST_POLICY = _PROFILE["monte_carlo"]["risk_policy"]
_LEGACY_CAMPAIGN = "20260813-flow-legacy"
_LEGACY_CANDIDATE = "cand-legacy"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _count(database: Path, table: str) -> int:
    conn = db.connect(database)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def _without_policy(body: dict) -> dict:
    body = copy.deepcopy(body)
    body["robustness_config"]["monte_carlo"].pop("risk_policy", None)
    return body


def _legacy_campaign(client, database: Path, tmp_path: Path, monkeypatch) -> str:
    """A campaign created exactly as before T2b: no policy in its pin."""
    with monkeypatch.context() as patch:
        patch.setattr("rtb.campaign_creation.require_declared_risk_policy",
                      lambda *args, **kwargs: None, raising=False)
        body = _without_policy(_campaign_body(_LEGACY_CAMPAIGN))
        response = client.post("/campaigns", json=body)
    assert response.status_code == 201, response.text
    conn = db.connect(database)
    try:
        campaign = CampaignRepository(conn).get(_LEGACY_CAMPAIGN)
        CandidateRepository(conn).create(
            campaign_id=campaign.id, candidate_id=_LEGACY_CANDIDATE,
            params_json=json.dumps({"period": 14}), generation=1, parameter_count=1,
            complexity_score=1.0, created_at_utc="2026-08-13T00:00:00Z",
        )
        conn.commit()
        row_id = campaign.id
    finally:
        conn.close()
    legacy_profile = {**_PROFILE, "monte_carlo": {
        key: value for key, value in _PROFILE["monte_carlo"].items() if key != "risk_policy"
    }}
    (tmp_path / "config" / "legacy.json").write_text(json.dumps(legacy_profile), "utf-8")
    return row_id


def _drive(client, candidate: str, profile: str, **extra):
    return client.post(f"/candidates/{candidate}/drive", json={
        "terminal_id": "research_01", "profile": profile, "oos_spend_confirmed": True, **extra,
    })


class TestNewCampaignCreation:
    def test_missing_policy_is_refused_without_writes(self, tmp_path: Path) -> None:
        client, database, _ = _setup(tmp_path)
        before = (_count(database, "campaigns"),
                  _count(database, "campaign_robustness_configs"))
        response = client.post(
            "/campaigns", json=_without_policy(_campaign_body("20260813-flow-missing"))
        )
        assert response.status_code == 422
        assert "risk_policy" in response.text
        assert (_count(database, "campaigns"),
                _count(database, "campaign_robustness_configs")) == before

    def test_a_valid_policy_is_frozen_in_the_pin(self, tmp_path: Path) -> None:
        _client, database, _ = _setup(tmp_path)
        conn = db.connect(database)
        try:
            campaign = CampaignRepository(conn).get("20260813-flow-one")
            pin = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        finally:
            conn.close()
        assert json.loads(pin.monte_carlo_json)["risk_policy"] == TEST_POLICY


class TestLegacyDriveAdmission:
    def test_never_started_legacy_campaign_is_refused_before_any_write(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        _legacy_campaign(client, database, tmp_path, monkeypatch)
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        before = _digest(database)
        response = _drive(client, _LEGACY_CANDIDATE, "config/legacy.json")
        assert response.status_code == 422, response.text
        assert "risk policy" in response.text
        assert launch.call_count == 0
        assert _digest(database) == before

    def test_evaluation_history_keeps_the_legacy_drive(self, tmp_path: Path, monkeypatch) -> None:
        client, database, _ = _setup(tmp_path)
        row_id = _legacy_campaign(client, database, tmp_path, monkeypatch)
        conn = db.connect(database)
        try:
            candidate = CandidateRepository(conn).get(_LEGACY_CANDIDATE)
            # Recorded evaluation history: a driver step already left GENERATED.
            conn.execute(
                "INSERT INTO transition_log (campaign_id, candidate_id, from_state, to_state, "
                "reason, occurred_at_utc) VALUES (?, ?, 'GENERATED', 'COMPILED', 'compile:ok', "
                "'2026-08-13T00:00:01Z')", (row_id, candidate.id),
            )
            conn.commit()
        finally:
            conn.close()
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        assert _drive(client, _LEGACY_CANDIDATE, "config/legacy.json").status_code == 202
        assert launch.call_count == 1

    @pytest.mark.parametrize("finished", (False, True), ids=("queued", "finished"))
    def test_an_existing_drive_job_keeps_the_legacy_drive(
        self, tmp_path: Path, monkeypatch, finished: bool
    ) -> None:
        client, database, _ = _setup(tmp_path)
        _legacy_campaign(client, database, tmp_path, monkeypatch)
        conn = db.connect(database)
        try:
            repository = OperatorJobRepository(conn)
            job = repository.create(
                kind="drive", candidate_public_id=_LEGACY_CANDIDATE,
                campaign_public_id=_LEGACY_CAMPAIGN, terminal_id="research_02", arguments=(),
                deadline_at_utc="2099-01-01T00:00:00Z",
            )
            if finished:
                repository.finish(job.id, state="failed", exit_code=1, stdout="", stderr="")
            conn.commit()
        finally:
            conn.close()
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        response = _drive(client, _LEGACY_CANDIDATE, "config/legacy.json")
        assert "risk policy" not in response.text
        if finished:
            # A finished drive is evaluation history: a new legacy drive is admitted.
            assert response.status_code == 202, response.text
            assert launch.call_count == 1
        else:
            # The queued job is already-authorized execution and is preserved; the
            # existing one-active-drive rule (not the policy rule) answers.
            assert response.status_code == 409, response.text
            assert launch.call_count == 0

    def test_an_authorized_mission_keeps_the_legacy_drive(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        row_id = _legacy_campaign(client, database, tmp_path, monkeypatch)
        conn = db.connect(database)
        try:
            mission_id = _authorize_existing_campaign_mission(conn, row_id)
            conn.commit()
        finally:
            conn.close()
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        response = _drive(client, _LEGACY_CANDIDATE, "config/legacy.json", mission_id=mission_id)
        assert "risk policy" not in response.text
        assert response.status_code == 202, response.text
        assert launch.call_count == 1

    def test_a_policy_campaign_drives_normally(self, tmp_path: Path, monkeypatch) -> None:
        client, _database, _ = _setup(tmp_path)
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        assert _drive(client, "cand-one", "config/pipeline.json").status_code == 202
        assert launch.call_count == 1


class TestCorruptPinnedPolicy:
    def test_a_null_pinned_policy_is_refused_not_read_as_legacy(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        _legacy_campaign(client, database, tmp_path, monkeypatch)
        conn = db.connect(database)
        try:
            campaign = CampaignRepository(conn).create(
                campaign_id="20260813-flow-corrupt", spec_json="{}",
                limits=json.loads(CampaignRepository(conn).get(_LEGACY_CAMPAIGN).limits_json),
                train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2021-01-01T00:00:00Z",
                validation_start_utc="2021-01-01T00:00:00Z",
                validation_end_utc="2021-06-01T00:00:00Z",
                oos_start_utc="2021-06-01T00:00:00Z", oos_end_utc="2022-01-01T00:00:00Z",
                created_at_utc="2026-08-13T00:00:00Z",
            )
            pinned = json.loads(CampaignRobustnessConfigRepository(conn).get(
                CampaignRepository(conn).get(_LEGACY_CAMPAIGN).id).monte_carlo_json)
            CampaignRobustnessConfigRepository(conn).put_once(
                campaign.id, walk_forward_json="{}", sensitivity_json="{}",
                monte_carlo_json=json.dumps({**pinned, "risk_policy": None}, sort_keys=True),
                optimization_json="{}", recorded_at_utc="2026-08-13T00:00:00Z",
            )
            conn.commit()
            from rtb.policy_admission import RiskPolicyAdmissionError, require_drivable_campaign

            with pytest.raises(RiskPolicyAdmissionError):
                require_drivable_campaign(conn, campaign_row_id=campaign.id,
                                          campaign_public_id=campaign.campaign_id)
        finally:
            conn.close()


def test_a_missing_mission_policy_is_a_preview_conflict_and_writes_nothing(tmp_path) -> None:
    from datetime import UTC, datetime

    from rtb.mission import MissionAuthorization, MissionCoordinator
    from tests.test_unattended_mission import _bundle

    database, bundle = _bundle(tmp_path)
    conn = db.connect(database)
    try:
        coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
        robustness = bundle.campaign.robustness_config
        monte_carlo = robustness.monte_carlo.model_copy(update={"risk_policy": None})
        legacy = bundle.__class__(**{
            **{field: getattr(bundle, field) for field in bundle.__dataclass_fields__},
            "campaign": bundle.campaign.__class__(**{
                **{f: getattr(bundle.campaign, f) for f in bundle.campaign.__dataclass_fields__},
                "robustness_config": robustness.model_copy(update={"monte_carlo": monte_carlo}),
            }),
        })
        preview = coordinator.preview_bundle(legacy)
        assert any(conflict.field == "robustness_config.monte_carlo.risk_policy"
                   for conflict in preview.conflicts)
        with pytest.raises(ValueError):
            coordinator.admit_bundle(legacy, preview, MissionAuthorization(
                mission_digest=preview.digest, expires_at_utc="2099-01-01T00:00:00Z"))
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM unattended_missions").fetchone()[0] == 0
    finally:
        conn.close()


def test_doctor_capture_refuses_before_terminal_preparation(monkeypatch) -> None:
    from rtb.doctor import professional_capture as service
    from rtb.orchestrator.bootstrap import load_pipeline_configs
    from rtb.registry import Mode, TerminalConfig
    from tests.test_professional_capture_service import _ROBUSTNESS_CONFIG, _request

    conn = db.connect(":memory:")
    calls: list[object] = []
    monkeypatch.setattr(service, "prepare_professional_profile",
                        lambda *args, **kwargs: calls.append(args))
    legacy = copy.deepcopy(_ROBUSTNESS_CONFIG)
    legacy["monte_carlo"].pop("risk_policy", None)
    configs = load_pipeline_configs({**legacy, "smoke": {"window_days": 30}})
    terminal = TerminalConfig(id="research_01", path="C:/MT5/Research-01/terminal64.exe",
                              mode=Mode.RESEARCH, installed=True)
    with pytest.raises(ValueError, match="risk_policy"):
        service.capture_professional_campaign(
            conn, terminal, _request(symbol="EURUSD"), {"symbol": "EURUSD"}, configs,
            launcher=object(),
        )
    assert calls == []
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)
