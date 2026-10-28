"""T2b: new Monte Carlo work requires a declared risk policy (S3/S6).

Every case goes through a public interface (HTTP, the mission coordinator,
the doctor capture service, drive admission or the driver) and asserts the
persisted effect, not an internal helper. Legacy campaigns are created by
simulating the pre-T2b creation path (the policy requirement patched out),
which is the only way such a campaign can exist today.
"""

from __future__ import annotations

import copy
import dataclasses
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


# ---------------------------------------------------------------------------
# T3c: new or never-started work also requires a declared, supported cost stress
# ---------------------------------------------------------------------------

from tests.cost_stress_fixtures import TEST_COST_STRESS, cost_stress  # noqa: E402
from tests.test_api_operator_workflow import _seed_ready_execution_profile  # noqa: E402

# Keys in canonical (sorted) order: capture persists field values from the
# profile's canonical JSON, and the seeded field rows must match it byte for byte.
_USDJPY_ROUTE_LEG = {"currency_base": "USD", "currency_profit": "JPY", "symbol": "USDJPY",
                     "trade_calc_mode": 0}
_PREPARED_TABLES = ("campaigns", "campaign_robustness_configs", "campaign_execution_profiles")


def _without_cost(body: dict) -> dict:
    body = copy.deepcopy(body)
    body["robustness_config"]["monte_carlo"].pop("cost_stress", None)
    return body


def _prepared(database: Path) -> tuple[int, ...]:
    return tuple(_count(database, table) for table in _PREPARED_TABLES)


def _profile(database: Path, facts: dict | None) -> int:
    return _seed_ready_execution_profile(database, native_cost_facts=facts)


class TestCostDeclarationAtCreation:
    def test_a_missing_cost_stress_is_refused_without_writes(self, tmp_path: Path) -> None:
        client, database, _ = _setup(tmp_path)
        before = _prepared(database)
        response = client.post(
            "/campaigns", json=_without_cost(_campaign_body("20260813-flow-nocost"))
        )
        assert response.status_code == 422, response.text
        assert "cost_stress" in response.text
        assert _prepared(database) == before

    def test_a_declared_cost_stress_is_frozen_in_the_pin(self, tmp_path: Path) -> None:
        _client, database, _ = _setup(tmp_path)
        conn = db.connect(database)
        try:
            campaign = CampaignRepository(conn).get("20260813-flow-one")
            pin = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        finally:
            conn.close()
        assert json.loads(pin.monte_carlo_json)["cost_stress"] == TEST_COST_STRESS

    @pytest.mark.parametrize(
        ("facts", "message"),
        [
            (None, "trade_calc_mode"),
            ({"trade_calc_mode": 32, "currency_profit": "USD"}, "calc mode"),
            ({"trade_calc_mode": 0, "currency_profit": "JPY"}, "currency"),
        ],
        ids=("absent-facts", "unsupported-conversion", "profit-currency"),
    )
    def test_an_incompatible_selected_profile_is_refused_without_writes(
        self, tmp_path: Path, facts: dict | None, message: str
    ) -> None:
        client, database, _ = _setup(tmp_path)
        profile_id = _profile(database, facts)
        before = _prepared(database)
        response = client.post("/campaigns", json=_campaign_body(
            "20260813-flow-facts", execution_profile_id=profile_id))
        assert response.status_code == 422, response.text
        assert message in response.text
        assert _prepared(database) == before

    def test_an_observed_conversion_route_admits_an_unequal_currency_profile(
        self, tmp_path: Path
    ) -> None:
        # FX4c: the admission opens only for a profile whose capture OBSERVED a
        # resolving route; the run then captures exact-close quotes itself.
        client, database, _ = _setup(tmp_path)
        profile_id = _profile(database, {
            "trade_calc_mode": 0, "currency_profit": "JPY",
            "currency_conversion_route": [_USDJPY_ROUTE_LEG],
        })
        response = client.post("/campaigns", json=_campaign_body(
            "20260813-flow-route", execution_profile_id=profile_id))
        assert response.status_code == 201, response.text

    def test_an_unequal_currency_profile_without_a_route_is_still_refused(
        self, tmp_path: Path
    ) -> None:
        client, database, _ = _setup(tmp_path)
        profile_id = _profile(database, {"trade_calc_mode": 0, "currency_profit": "JPY"})
        before = _prepared(database)
        response = client.post("/campaigns", json=_campaign_body(
            "20260813-flow-noroute", execution_profile_id=profile_id))
        assert response.status_code == 422, response.text
        assert "no currency conversion is evidenced" in response.text
        assert _prepared(database) == before

    def test_a_declared_account_currency_unlike_the_profile_is_refused(
        self, tmp_path: Path
    ) -> None:
        client, database, _ = _setup(tmp_path)
        # `_campaign_body` shares the module fixture dicts: copy before changing one.
        body = copy.deepcopy(_campaign_body("20260813-flow-eur"))
        body["robustness_config"]["monte_carlo"]["cost_stress"] = cost_stress(
            account_currency="EUR")
        before = _prepared(database)
        response = client.post("/campaigns", json=body)
        assert response.status_code == 422, response.text
        assert "currency" in response.text
        assert _prepared(database) == before

    @pytest.mark.parametrize(
        "changes",
        [{"valid_from": "2020-01-02"}, {"valid_to": "2020-12-31"}],
        ids=("starts-late", "ends-early"),
    )
    def test_an_uncovered_monte_carlo_period_is_refused(
        self, tmp_path: Path, changes: dict
    ) -> None:
        # The Monte Carlo window is 2020-01-01 .. 2021-01-01, min(train end, OOS start - 1
        # day), in UTC dates; under the
        # UTC fixture clock it is the same span of broker-server dates.
        client, database, _ = _setup(tmp_path)
        body = copy.deepcopy(_campaign_body("20260813-flow-period"))
        body["robustness_config"]["monte_carlo"]["cost_stress"] = cost_stress(**changes)
        before = _prepared(database)
        response = client.post("/campaigns", json=body)
        assert response.status_code == 422, response.text
        assert "valid" in response.text
        assert _prepared(database) == before


def _risk_only_legacy(client, database: Path, tmp_path: Path, monkeypatch) -> int:
    """A campaign created as T2b allowed it: risk policy, no cost stress."""
    with monkeypatch.context() as patch:
        patch.setattr("rtb.campaign_creation.require_declared_risk_policy",
                      lambda *args, **kwargs: None, raising=False)
        patch.setattr("rtb.campaign_creation._require_cost_compatible_selection",
                      lambda *args, **kwargs: None)
        response = client.post(
            "/campaigns", json=_without_cost(_campaign_body(_LEGACY_CAMPAIGN)))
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
    risk_only = copy.deepcopy(_PROFILE)
    risk_only["monte_carlo"].pop("cost_stress")
    (tmp_path / "config" / "risk-only.json").write_text(json.dumps(risk_only), "utf-8")
    return row_id


class TestRiskOnlyLegacyDrive:
    def test_a_never_started_risk_only_pin_is_refused_before_any_write(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        _risk_only_legacy(client, database, tmp_path, monkeypatch)
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        before = _digest(database)
        jobs = _count(database, "operator_jobs")
        response = _drive(client, _LEGACY_CANDIDATE, "config/risk-only.json")
        assert response.status_code == 422, response.text
        assert "cost_stress" in response.text
        assert launch.call_count == 0
        assert _count(database, "operator_jobs") == jobs
        assert _digest(database) == before
        # Reading the refused campaign is unchanged and writes nothing.
        assert client.get(f"/campaigns/{_LEGACY_CAMPAIGN}").status_code == 200
        assert _digest(database) == before

    def test_evaluation_history_keeps_the_risk_only_drive(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        row_id = _risk_only_legacy(client, database, tmp_path, monkeypatch)
        conn = db.connect(database)
        try:
            candidate = CandidateRepository(conn).get(_LEGACY_CANDIDATE)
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
        assert _drive(client, _LEGACY_CANDIDATE, "config/risk-only.json").status_code == 202
        assert launch.call_count == 1

    def test_an_authorized_mission_keeps_the_risk_only_drive(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        row_id = _risk_only_legacy(client, database, tmp_path, monkeypatch)
        conn = db.connect(database)
        try:
            mission_id = _authorize_existing_campaign_mission(conn, row_id)
            conn.commit()
        finally:
            conn.close()
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        response = _drive(client, _LEGACY_CANDIDATE, "config/risk-only.json",
                          mission_id=mission_id)
        assert "cost_stress" not in response.text
        assert response.status_code == 202, response.text
        assert launch.call_count == 1


def _mission_preview(tmp_path: Path, *, facts: dict | None, without_cost: bool):
    from datetime import UTC, datetime

    from rtb.api.models import MonteCarloConfigRequest
    from rtb.mission import MissionCoordinator
    from tests.test_unattended_mission import _bundle

    database = tmp_path / "mission-cost.sqlite3"
    db.connect(database).close()
    profile_id = _profile(database, facts)
    _, bundle = _bundle(tmp_path, database=database, profile_id=profile_id)
    if without_cost:
        robustness = bundle.campaign.robustness_config
        monte_carlo = MonteCarloConfigRequest.model_validate({
            key: value for key, value in robustness.monte_carlo.model_dump(
                exclude_unset=True).items() if key != "cost_stress"
        })
        bundle = dataclasses.replace(bundle, campaign=dataclasses.replace(
            bundle.campaign,
            robustness_config=robustness.model_copy(update={"monte_carlo": monte_carlo}),
        ))
    conn = db.connect(database)
    coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
    return conn, coordinator, bundle, coordinator.preview_bundle(bundle)


@pytest.mark.parametrize(
    ("facts", "without_cost"),
    [({"trade_calc_mode": 0, "currency_profit": "USD"}, True), (None, False)],
    ids=("missing-declaration", "absent-profile-facts"),
)
def test_a_mission_without_usable_costs_is_a_preview_conflict_and_writes_nothing(
    tmp_path, facts, without_cost
) -> None:
    from rtb.mission import MissionAuthorization

    conn, coordinator, bundle, preview = _mission_preview(
        tmp_path, facts=facts, without_cost=without_cost)
    try:
        assert any(conflict.field == "robustness_config.monte_carlo.cost_stress"
                   for conflict in preview.conflicts), preview
        with pytest.raises(ValueError):
            coordinator.admit_bundle(bundle, preview, MissionAuthorization(
                mission_digest=preview.digest, expires_at_utc="2099-01-01T00:00:00Z"))
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM unattended_missions").fetchone()[0] == 0
    finally:
        conn.close()


def test_a_mission_with_supported_costs_previews_without_cost_conflicts(tmp_path) -> None:
    conn, _coordinator, _bundle, preview = _mission_preview(
        tmp_path, facts={"trade_calc_mode": 0, "currency_profit": "USD"}, without_cost=False)
    try:
        assert not [c for c in preview.conflicts if "cost_stress" in c.field], preview
    finally:
        conn.close()


def _capture_inputs():
    from rtb.orchestrator.bootstrap import load_pipeline_configs
    from rtb.registry import Mode, TerminalConfig
    from tests.test_professional_capture_service import _ROBUSTNESS_CONFIG

    terminal = TerminalConfig(id="research_01", path="C:/MT5/Research-01/terminal64.exe",
                              mode=Mode.RESEARCH, installed=True)
    return terminal, _ROBUSTNESS_CONFIG, load_pipeline_configs


def test_doctor_capture_refuses_a_missing_cost_stress_before_terminal_preparation(
    monkeypatch,
) -> None:
    from rtb.doctor import professional_capture as service
    from tests.test_professional_capture_service import _request

    terminal, robustness, load = _capture_inputs()
    conn = db.connect(":memory:")
    calls: list[object] = []
    monkeypatch.setattr(service, "prepare_professional_profile",
                        lambda *args, **kwargs: calls.append(args))
    risk_only = copy.deepcopy(robustness)
    risk_only["monte_carlo"].pop("cost_stress", None)
    configs = load({**risk_only, "smoke": {"window_days": 30}})
    with pytest.raises(ValueError, match="cost_stress"):
        service.capture_professional_campaign(
            conn, terminal, _request(symbol="EURUSD"), {"symbol": "EURUSD"}, configs,
            launcher=object(),
        )
    assert calls == []
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)


def test_doctor_capture_refuses_an_incompatible_prepared_profile_before_campaign_writes(
    tmp_path, monkeypatch
) -> None:
    from rtb.doctor import professional_capture as service
    from tests.test_professional_capture_service import _request

    terminal, robustness, load = _capture_inputs()
    database = tmp_path / "capture.sqlite3"
    db.connect(database).close()
    profile_id = _profile(database, None)
    monkeypatch.setattr(
        service, "prepare_professional_profile",
        lambda *args, **kwargs: service.ProfessionalProfilePreparationResult(
            profile_id, "real-ticks-only", None, "capture-op"),
    )
    conn = db.connect(database)
    try:
        profiles = conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone()
        with pytest.raises(ValueError, match="trade_calc_mode"):
            service.capture_professional_campaign(
                conn, terminal, _request(symbol="EURUSD"), {"symbol": "EURUSD"},
                load({**robustness, "smoke": {"window_days": 30}}), launcher=object(),
            )
        # The prepared profile stays usable; no campaign was written.
        assert conn.execute(
            "SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == profiles
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)
        assert conn.execute(
            "SELECT COUNT(*) FROM campaign_robustness_configs").fetchone() == (0,)
    finally:
        conn.close()


def test_profile_only_preparation_needs_no_cost_declaration(monkeypatch) -> None:
    """Collecting the missing profile data never requires a RUN declaration."""
    from rtb.doctor import professional_capture as service
    from tests.test_professional_capture_service import _request

    terminal, robustness, load = _capture_inputs()
    bare = copy.deepcopy(robustness)
    bare["monte_carlo"].pop("cost_stress", None)
    bare["monte_carlo"].pop("risk_policy", None)

    class Reached(Exception):
        pass

    def reached(*args, **kwargs):
        raise Reached

    monkeypatch.setattr(service, "require_profile_capture_available", reached)
    with pytest.raises(Reached):
        service.prepare_professional_profile(
            db.connect(":memory:"), terminal, _request(symbol="EURUSD"),
            {"model": 4, "symbol": "EURUSD"}, load({**bare, "smoke": {"window_days": 30}}),
            launcher=object(),
        )


# ---------------------------------------------------------------------------
# T3c correction: a present but malformed risk policy is refused even when the
# pin has no cost stress and execution already started or was authorized.
# ---------------------------------------------------------------------------


def _logical_digest(database: Path) -> str:
    """Content hash through SQLite itself: sees committed WAL pages, all tables."""
    conn = db.connect(database)
    try:
        return hashlib.sha256("\n".join(conn.iterdump()).encode()).hexdigest()
    finally:
        conn.close()


def _corrupt_policy_campaign(client, database: Path, tmp_path: Path, monkeypatch,
                             corrupt_policy: object) -> int:
    """A risk-only legacy campaign whose pinned risk_policy is present but invalid."""
    original = CampaignRepository.create

    def create(self, *args, **kwargs):
        config = kwargs["robustness_config"]
        pinned = json.loads(config.monte_carlo_json)
        pinned["risk_policy"] = corrupt_policy
        kwargs["robustness_config"] = dataclasses.replace(
            config, monte_carlo_json=json.dumps(pinned, sort_keys=True, separators=(",", ":")))
        return original(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(CampaignRepository, "create", create)
        return _risk_only_legacy(client, database, tmp_path, patch)


def _record_history(database: Path, row_id: int, history: str) -> None:
    conn = db.connect(database)
    try:
        if history == "evaluation":
            candidate = CandidateRepository(conn).get(_LEGACY_CANDIDATE)
            conn.execute(
                "INSERT INTO transition_log (campaign_id, candidate_id, from_state, to_state, "
                "reason, occurred_at_utc) VALUES (?, ?, 'GENERATED', 'COMPILED', "
                "'compile:ok', '2026-08-13T00:00:01Z')", (row_id, candidate.id),
            )
        else:
            OperatorJobRepository(conn).create(
                kind="drive", candidate_public_id=_LEGACY_CANDIDATE,
                campaign_public_id=_LEGACY_CAMPAIGN, terminal_id="research_02", arguments=(),
                deadline_at_utc="2099-01-01T00:00:00Z",
            )
        conn.commit()
    finally:
        conn.close()


_CORRUPT_POLICIES = (None, {**TEST_POLICY, "version": 2})


class TestPresentMalformedPolicyWithoutCostStress:
    @pytest.mark.parametrize("corrupt", _CORRUPT_POLICIES, ids=("null", "unknown-version"))
    @pytest.mark.parametrize("history", ("evaluation", "queued-drive"))
    def test_the_helper_refuses_instead_of_reading_legacy(
        self, tmp_path: Path, monkeypatch, corrupt, history: str
    ) -> None:
        from rtb.policy_admission import RiskPolicyAdmissionError, require_drivable_campaign

        client, database, _ = _setup(tmp_path)
        row_id = _corrupt_policy_campaign(client, database, tmp_path, monkeypatch, corrupt)
        _record_history(database, row_id, history)
        before = _logical_digest(database)
        conn = db.connect(database)
        try:
            with pytest.raises(RiskPolicyAdmissionError, match="risk_policy"):
                require_drivable_campaign(conn, campaign_row_id=row_id,
                                          campaign_public_id=_LEGACY_CAMPAIGN)
        finally:
            conn.close()
        assert _logical_digest(database) == before

    @pytest.mark.parametrize("corrupt", _CORRUPT_POLICIES, ids=("null", "unknown-version"))
    def test_a_started_drive_is_refused_with_the_corruption_diagnostic(
        self, tmp_path: Path, monkeypatch, corrupt
    ) -> None:
        client, database, _ = _setup(tmp_path)
        row_id = _corrupt_policy_campaign(client, database, tmp_path, monkeypatch, corrupt)
        _record_history(database, row_id, "evaluation")
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        before = _logical_digest(database)
        response = _drive(client, _LEGACY_CANDIDATE, "config/risk-only.json")
        assert response.status_code == 422, response.text
        assert "risk_policy" in response.json()["detail"]
        assert "profile does not match" not in response.text
        assert launch.call_count == 0
        assert _logical_digest(database) == before

    def test_a_valid_risk_only_pin_with_history_still_drives(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        row_id = _risk_only_legacy(client, database, tmp_path, monkeypatch)
        _record_history(database, row_id, "evaluation")
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        response = _drive(client, _LEGACY_CANDIDATE, "config/risk-only.json")
        assert response.status_code == 202, response.text
        assert launch.call_count == 1

    def test_a_valid_risk_only_pin_without_history_is_still_refused_unchanged(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        client, database, _ = _setup(tmp_path)
        _risk_only_legacy(client, database, tmp_path, monkeypatch)
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
        before = _logical_digest(database)
        response = _drive(client, _LEGACY_CANDIDATE, "config/risk-only.json")
        assert response.status_code == 422, response.text
        assert "cost_stress" in response.json()["detail"]
        assert launch.call_count == 0
        assert _logical_digest(database) == before
