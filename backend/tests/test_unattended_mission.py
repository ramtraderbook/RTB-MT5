from __future__ import annotations
# ruff: noqa: E501, I001

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import sqlite3
from threading import Barrier

import pytest

from rtb.storage.missions import MissionRepository

from rtb.api.models import CampaignCreateRequest
from rtb.campaign_creation import CampaignCreationRequest
from rtb.flow.models import (
    AcceptanceExample,
    Direction,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
    StrategyRequest,
)
from rtb.storage.campaigns import ExecutionProfileRepository
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.tickdata import parse_evaluation_dataset_manifest
from rtb.mission import (
    MissionAction,
    MissionActionResult,
    MissionAuthorization,
    MissionAutomaticCoordinator,
    MissionBundle,
    MissionCoordinator,
    MissionPendingAction,
    MissionState,
)
from rtb.mission.catalog import StrategyCapability, register_extension, resolve_capability
from rtb.requests.models import ResearchExecutionMode
from rtb.storage import db
from tests import test_api_operator_workflow as operator_workflow
from tests.test_api_operator_workflow import _campaign_body, _seed_ready_execution_profile
from tests.test_production_path_integration import _design


def _bundle(tmp_path, *, suffix: str = "001") -> tuple[object, MissionBundle]:
    database = tmp_path / f"mission-{suffix}.sqlite3"
    db.connect(database).close()
    profile_id = _seed_ready_execution_profile(database, symbol="EURUSD")
    body = CampaignCreateRequest.model_validate(
        _campaign_body(
            f"20260101-eurusd-h1-mission-{suffix}", execution_profile_id=profile_id, symbol="EURUSD"
        )
    )
    campaign = CampaignCreationRequest(
        campaign_id=body.campaign_id, spec=body.spec, limits=body.limits,
        train_start_utc=body.train_start_utc, train_end_utc=body.train_end_utc,
        validation_start_utc=body.validation_start_utc, validation_end_utc=body.validation_end_utc,
        oos_start_utc=body.oos_start_utc, oos_end_utc=body.oos_end_utc,
        robustness_config=body.robustness_config, execution_profile_id=profile_id,
        screening_opt_in=body.screening_opt_in,
        real_tick_admission_policy=body.real_tick_admission_policy,
        oos_promotion_policy=body.oos_promotion_policy, execution_fidelity=body.execution_fidelity,
        symbol=body.symbol, timeframe=body.timeframe,
    )
    design = _design(strategy_id=f"mission-plan-{suffix}").model_copy(
        update={"market": _design(strategy_id=f"mission-market-{suffix}").market.model_copy(
            update={"symbol": "EURUSD", "timeframe": "H1"}
        )}
    )
    request = StrategyRequest(
        symbol="EURUSD", timeframe="H1", directions=frozenset({Direction.LONG}),
        reference_capital=10_000.0, position_sizing=design.risk, execution=design.execution,
        logic="Enter a confirmed moving-average crossover.",
    )
    return database, MissionBundle(
        campaign, request, design, "Trade a confirmed crossover.", (), (),
        f"mission-request-{suffix}", ResearchExecutionMode.AUTOMATIC,
    )


def _admitted(tmp_path, *, suffix: str = "001", allow_final_oos: bool = True):
    database, bundle = _bundle(tmp_path, suffix=suffix)
    conn = db.connect(database)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    coordinator = MissionCoordinator(conn, now_fn=lambda: now)
    preview = coordinator.preview_bundle(bundle)
    mission, _, _ = coordinator.admit_bundle(
        bundle, preview,
        MissionAuthorization(
            mission_digest=preview.digest, expires_at_utc=(now + timedelta(days=1)).isoformat(),
            allow_final_oos=allow_final_oos,
        ),
    )
    return coordinator, mission


def _acknowledge(coordinator, mission_id: str, action: MissionAction, effect_id: str) -> None:
    coordinator.dispatch_effect(mission_id, action.value, effect_id, "a" * 64)
    coordinator.acknowledge_effect(mission_id, effect_id, "b" * 64)


def test_bundle_admission_is_atomic_and_profile_bound(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    assert mission.state is MissionState.AUTHORIZED
    assert coordinator._conn.execute("SELECT count(*) FROM campaigns").fetchone()[0] == 1
    assert coordinator._conn.execute("SELECT count(*) FROM research_requests").fetchone()[0] == 1
    assert coordinator.preview_bundle(_bundle(tmp_path, suffix="002")[1]).state is MissionState.PREVIEWED


def test_bundle_preview_refuses_capital_that_disagrees_with_stored_profile(tmp_path) -> None:
    database, bundle = _bundle(tmp_path)
    changed = MissionBundle(
        bundle.campaign,
        bundle.strategy_request.model_copy(update={"reference_capital": 9_000.0}),
        bundle.strategy_design, bundle.instruction, bundle.assumptions, bundle.ambiguities,
        bundle.idempotency_key, bundle.mode,
    )
    preview = MissionCoordinator(db.connect(database)).preview_bundle(changed)
    assert preview.state is MissionState.NEEDS_DECISION
    assert {item.field for item in preview.conflicts} == {"strategy_request.reference_capital"}


@pytest.mark.parametrize(
    "action", (MissionAction.AUTHOR_VERIFIED, MissionAction.PIPELINE_ADMITTED,
               MissionAction.FINAL_OOS, MissionAction.APPROVE, MissionAction.REJECT,
               MissionAction.INSUFFICIENT_EVIDENCE),
)
def test_manual_advance_requires_acknowledged_bound_effect(tmp_path, action) -> None:
    coordinator, mission = _admitted(tmp_path)
    active = coordinator._create(mission.mission_id)
    with pytest.raises(ValueError, match="acknowledged bound evidence"):
        coordinator.advance(active.mission_id, action)


@pytest.mark.parametrize(
    ("statement", "params"),
    (
        (
            "INSERT INTO unattended_missions(mission_id,digest,state,readiness,authorization_json,expires_at_utc) VALUES(?,?,?,?,?,?)",
            ("forged-mission", "b" * 64, "AUTHORIZED", "ready_to_author", "{}", "2099-01-01T00:00:00+00:00"),
        ),
        (
            "INSERT INTO unattended_mission_transitions(mission_id,ordinal,from_state,to_state,readiness,recorded_at_utc) VALUES(?,?,?,?,?,?)",
            ("{mission_id}", 1, "AUTHORIZED", "ACTIVE", "ready_to_author", "2026-01-01T00:00:00+00:00"),
        ),
        (
            "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) VALUES(?,?,?,?,?)",
            ("{mission_id}", "forged-effect", "AUTHOR_VERIFIED", "a" * 64, "DISPATCHED"),
        ),
        (
            "UPDATE unattended_mission_effects SET state='UNCERTAIN' WHERE mission_id=? AND effect_id=?",
            ("{mission_id}", "sanctioned-effect"),
        ),
    ),
)
def test_raw_mission_writes_require_repository_authority(tmp_path, statement, params) -> None:
    coordinator, mission = _admitted(tmp_path)
    coordinator._create(mission.mission_id)
    coordinator.dispatch_effect(mission.mission_id, "AUTHOR_VERIFIED", "sanctioned-effect", "a" * 64)
    with pytest.raises(Exception, match="mission write authority"):
        coordinator._conn.execute(statement, tuple(
            mission.mission_id if value == "{mission_id}" else value for value in params
        ))
    assert MissionRepository(coordinator._conn).dispatch_effect(
        mission.mission_id, "AUTHOR_VERIFIED", "sanctioned-after-denial", "b" * 64
    ) == "DISPATCHED"


def test_direct_mission_transition_and_effect_writes_require_repository_authority(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    with pytest.raises(Exception, match="mission write authority"):
        coordinator._conn.execute(
            "INSERT INTO unattended_mission_transitions("
            "mission_id,ordinal,from_state,to_state,readiness,recorded_at_utc"
            ") VALUES(?,?,?,?,?,?)",
            (mission.mission_id, 1, "AUTHORIZED", "ACTIVE", "ready_to_author", "2026-01-01T00:00:00+00:00"),
        )
    with pytest.raises(Exception, match="mission write authority"):
        coordinator._conn.execute(
            "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
            "VALUES(?,?,?,?,?)",
            (mission.mission_id, "forged-effect", "AUTHOR_VERIFIED", "a" * 64, "DISPATCHED"),
        )

    active = coordinator._create(mission.mission_id)
    coordinator.dispatch_effect(active.mission_id, "AUTHOR_VERIFIED", "sanctioned-effect", "a" * 64)
    with pytest.raises(Exception, match="mission write authority"):
        coordinator._conn.execute(
            "UPDATE unattended_mission_effects SET state='UNCERTAIN' WHERE effect_id='sanctioned-effect'"
        )


def test_mission_write_authority_restores_denial_after_repository_exception_and_on_raw_connection(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    repository = MissionRepository(coordinator._conn)
    repository.dispatch_effect(mission.mission_id, "AUTHOR_VERIFIED", "failed-ack", "a" * 64)
    with pytest.raises(Exception, match="effect transition is invalid"):
        repository.acknowledge_effect(mission.mission_id, "failed-ack", "not-a-digest")
    with pytest.raises(Exception, match="mission write authority"):
        coordinator._conn.execute(
            "INSERT INTO unattended_mission_transitions("
            "mission_id,ordinal,from_state,to_state,readiness,recorded_at_utc"
            ") VALUES(?,?,?,?,?,?)",
            (mission.mission_id, 1, "AUTHORIZED", "ACTIVE", "ready_to_author", "2026-01-01T00:00:00+00:00"),
        )

    raw = sqlite3.connect(coordinator._conn.execute("PRAGMA database_list").fetchone()[2])
    try:
        with pytest.raises(Exception, match="no such function: rtb_mission_write_authorized"):
            raw.execute(
                "INSERT INTO unattended_mission_transitions("
                "mission_id,ordinal,from_state,to_state,readiness,recorded_at_utc"
                ") VALUES(?,?,?,?,?,?)",
                (mission.mission_id, 1, "AUTHORIZED", "ACTIVE", "ready_to_author", "2026-01-01T00:00:00+00:00"),
            )
    finally:
        raw.close()


def test_direct_projection_update_and_malformed_effect_are_refused(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    active = coordinator._create(mission.mission_id)
    with pytest.raises(Exception, match="unattended mission is immutable"):
        coordinator._conn.execute("UPDATE unattended_missions SET state='APPROVED' WHERE mission_id=?", (active.mission_id,))
    coordinator.dispatch_effect(active.mission_id, "AUTHOR_VERIFIED", "bad-effect", "a" * 64)
    with pytest.raises(Exception, match="mission write authority"):
        coordinator._conn.execute(
            "UPDATE unattended_mission_effects SET state='ACKNOWLEDGED', result_sha256=?, result_kind='typo' WHERE effect_id='bad-effect'",
            ("A" * 64,),
        )


def test_pull_automatic_coordinator_starts_from_admitted_mission(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)

    class Adapter:
        def execute(self, pending: MissionPendingAction) -> MissionActionResult:
            return MissionActionResult.accepted(
                pending, result_sha256="a" * 64, evidence_sha256="b" * 64,
                evidence_kind={
                    MissionAction.AUTHOR_VERIFIED: "authoring",
                    MissionAction.PIPELINE_ADMITTED: "pipeline_admission",
                    MissionAction.FINAL_OOS: "final_oos", MissionAction.APPROVE: "approval",
                }[pending.action],
            )

    assert MissionAutomaticCoordinator(coordinator, Adapter()).continue_mission(mission.mission_id).state is MissionState.APPROVED


def test_revoke_and_progress_remain_available_for_admitted_mission(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    assert coordinator.progress(mission.mission_id) == mission
    assert coordinator.advance(mission.mission_id, MissionAction.REVOKE).state is MissionState.REVOKED


def test_identical_mission_operations_serialize_across_connections(tmp_path) -> None:
    database, bundle = _bundle(tmp_path)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    preview_conn = db.connect(database)
    try:
        preview = MissionCoordinator(preview_conn, now_fn=lambda: now).preview_bundle(bundle)
    finally:
        preview_conn.close()
    authorization = MissionAuthorization(
        mission_digest=preview.digest,
        expires_at_utc=(now + timedelta(days=1)).isoformat(),
        allow_final_oos=True,
        retry_budget=1,
    )
    barrier = Barrier(2)

    def admit() -> str:
        conn = db.connect(database, check_same_thread=False)
        try:
            coordinator = MissionCoordinator(conn, now_fn=lambda: now)
            barrier.wait(timeout=5)
            return coordinator.admit_bundle(bundle, preview, authorization)[0].mission_id
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        mission_ids = [future.result(timeout=10) for future in (pool.submit(admit), pool.submit(admit))]
    assert mission_ids[0] == mission_ids[1]

    verify = db.connect(database)
    try:
        assert verify.execute("SELECT count(*) FROM unattended_missions").fetchone() == (1,)
        assert verify.execute("SELECT count(*) FROM campaigns").fetchone() == (1,)
        assert verify.execute("SELECT count(*) FROM research_requests").fetchone() == (1,)
        mission_id = mission_ids[0]
        MissionCoordinator(verify, now_fn=lambda: now)._create(mission_id)
    finally:
        verify.close()

    def race(operation):
        gate = Barrier(2)

        def invoke():
            conn = db.connect(database, check_same_thread=False)
            try:
                gate.wait(timeout=5)
                return operation(MissionCoordinator(conn, now_fn=lambda: now), mission_id)
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return [future.result(timeout=10) for future in (pool.submit(invoke), pool.submit(invoke))]

    assert race(lambda coordinator, identifier: coordinator.dispatch_effect(
        identifier, "AUTHOR_VERIFIED", "same-effect", "c" * 64
    )) == ["DISPATCHED", "DISPATCHED"]

    def transition(coordinator, identifier):
        return MissionRepository(coordinator._conn).transition(
            identifier, MissionState.ACTIVE, "authoring_verified", None, "same-effect",
            expected_state="ACTIVE", expected_readiness="ready_to_author", expected_pending_action="same-effect",
        )

    assert {item.readiness for item in race(transition)} == {"authoring_verified"}
    assert {item.readiness for item in race(lambda coordinator, identifier: coordinator.recover(
        identifier, "recovery-a", "d" * 64
    ))} == {"authoring_verified"}
    outcomes = race(lambda coordinator, identifier: coordinator.recover(identifier, "recovery-b", "e" * 64))
    assert {item.state for item in outcomes} == {MissionState.NEEDS_DECISION}
    conflict = db.connect(database)
    try:
        with pytest.raises(ValueError, match="stale mission transition conflict"):
            MissionRepository(conflict).transition(
                mission_id, MissionState.NEEDS_DECISION, "authoring_verified", None, "conflict",
                expected_state="ACTIVE", expected_readiness="authoring_verified",
                expected_pending_action="recovery-a",
            )
    finally:
        conflict.close()

    verify = db.connect(database)
    try:
        assert verify.execute("SELECT count(*) FROM unattended_mission_effects WHERE effect_id='same-effect'").fetchone() == (1,)
        assert verify.execute("SELECT count(*) FROM unattended_mission_transitions WHERE mission_id=?", (mission_id,)).fetchone() == (3,)
        assert verify.execute("SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind='recovery'", (mission_id,)).fetchone() == (1,)
    finally:
        verify.close()


def test_capability_extension_kind_is_closed_and_signal_requires_evidence() -> None:
    with pytest.raises(ValueError, match="kind is unsupported"):
        register_extension(StrategyCapability("typo", "extension.handler", ("static",), "execution_typo"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="static.*semantic"):
        register_extension(StrategyCapability("signal", "extension.handler", ("static",), "signal"))
    assert resolve_capability("closed_bar_signal").required_evidence == ("static", "semantic")


@dataclass(frozen=True, slots=True)
class _SyntheticMissionCase:
    case_id: str
    symbol: str
    digits: int
    point: float
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    optimizable: bool
    sizing_mode: PositionSizingMode
    indicator: str
    logic: str
    entry: str
    exit: str


_SYNTHETIC_MISSION_CASES = (
    _SyntheticMissionCase(
        "eurusd-optimizable-fixed-lot-crossover", "EURUSD", 5, 0.00001, 100_000.0,
        0.01, 100.0, 0.01, True, PositionSizingMode.FIXED_LOT, "fast_ma",
        "Enter a moving-average crossover after the closed bar confirms direction.",
        "Fast moving average crosses above slow moving average.",
        "Close when the fast moving average crosses below the slow moving average.",
    ),
    _SyntheticMissionCase(
        "xauusd-fixed-cash-risk-rsi-meanreversion", "XAUUSD", 2, 0.01, 100.0,
        0.01, 50.0, 0.01, False, PositionSizingMode.FIXED_CASH_RISK, "rsi_value",
        "Enter a mean-reversion trade only after RSI confirms an oversold close.",
        "RSI closes below the oversold threshold.",
        "Close when RSI closes back above the recovery threshold.",
    ),
    _SyntheticMissionCase(
        "usoil-optimizable-fixed-lot-breakout", "USOIL", 3, 0.001, 1_000.0,
        0.1, 200.0, 0.1, True, PositionSizingMode.FIXED_LOT, "atr_points",
        "Enter a channel breakout only when ATR confirms sufficient range expansion.",
        "Price closes above the channel high with ATR above its threshold.",
        "Close on a close below the channel midpoint.",
    ),
)


def _case_robustness_config(case: _SyntheticMissionCase) -> dict[str, object]:
    """Keep campaign search axes coherent with the declared parameter plan."""
    config = deepcopy(operator_workflow._PROFILE)
    config.pop("smoke")
    if case.optimizable:
        config["optimization"] = {
            "axes": [{"name": "SignalPeriod", "step": 1, "n_steps": 3}],
            "promotion_shortlist_k": 2,
        }
        config["sensitivity"] = {
            "perturbations": [{"name": "SignalPeriod", "step": 1, "n_steps": 2}],
        }
    else:
        # Sensitivity is a robustness perturbation, not an optimization axis:
        # a fixed production parameter may still be assessed around its value.
        config["optimization"] = {"axes": [], "promotion_shortlist_k": 2}
        config["sensitivity"] = {
            "perturbations": [{"name": "SignalPeriod", "step": 1, "n_steps": 2}],
        }
    return config


def _seed_case_execution_profile(
    database, case: _SyntheticMissionCase, monkeypatch: pytest.MonkeyPatch
) -> int:
    """Persist a new selectable profile with the case's own contract and dataset hash."""
    original = operator_workflow._professional_profile_values

    def values(*, body, robustness_config):
        profile = original(body=body, robustness_config=robustness_config)
        profile.update({
            "symbol_digits": case.digits,
            "point": case.point,
            "contract_size": case.contract_size,
            "volume_min": case.volume_min,
            "volume_max": case.volume_max,
            "volume_step": case.volume_step,
        })
        return profile

    monkeypatch.setattr(operator_workflow, "_professional_profile_values", values)
    return operator_workflow._seed_ready_execution_profile(database, symbol=case.symbol)


def _matrix_bundle(
    tmp_path, *, case_id: str, monkeypatch: pytest.MonkeyPatch
) -> tuple[object, MissionBundle, _SyntheticMissionCase]:
    case = next(item for item in _SYNTHETIC_MISSION_CASES if item.case_id == case_id)
    database = tmp_path / f"mission-matrix-{case.case_id}.sqlite3"
    db.connect(database).close()
    profile_id = _seed_case_execution_profile(database, case, monkeypatch)
    body = _campaign_body(
        f"20260101-{case.symbol.lower()}-h1-mission-{case.case_id[-3:]}",
        execution_profile_id=profile_id,
        symbol=case.symbol,
    )
    body["robustness_config"] = _case_robustness_config(case)
    request_body = CampaignCreateRequest.model_validate(body)
    campaign = CampaignCreationRequest(
        campaign_id=request_body.campaign_id,
        spec=request_body.spec,
        limits=request_body.limits,
        train_start_utc=request_body.train_start_utc,
        train_end_utc=request_body.train_end_utc,
        validation_start_utc=request_body.validation_start_utc,
        validation_end_utc=request_body.validation_end_utc,
        oos_start_utc=request_body.oos_start_utc,
        oos_end_utc=request_body.oos_end_utc,
        robustness_config=request_body.robustness_config,
        execution_profile_id=profile_id,
        screening_opt_in=request_body.screening_opt_in,
        real_tick_admission_policy=request_body.real_tick_admission_policy,
        oos_promotion_policy=request_body.oos_promotion_policy,
        execution_fidelity=request_body.execution_fidelity,
        symbol=case.symbol,
        timeframe="H1",
    )
    sizing = (
        PositionSizing(mode=case.sizing_mode, fixed_lot=case.volume_min)
        if case.sizing_mode is PositionSizingMode.FIXED_LOT
        else PositionSizing(
            mode=case.sizing_mode, risk_per_trade=100.0,
            min_lot=case.volume_min, max_lot=case.volume_max,
        )
    )
    parameter = ParameterDefinition(
        name="SignalPeriod", type=ParameterType.INT, default=14,
        minimum=7 if case.optimizable else 14,
        maximum=21 if case.optimizable else 14, step=1, optimizable=case.optimizable,
    )
    execution = ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1)
    design = StrategyDesign(
        schema_version=1, strategy_id=f"mission-{case.case_id}",
        market=MarketSpec(symbol=case.symbol, timeframe="H1"), behavior=case.logic,
        signals=SignalSpec(entry_description=case.entry, exit_description=case.exit),
        risk=sizing, execution=execution, required_capabilities=(), parameters=(parameter,),
        assumptions=(),
        acceptance_examples=(AcceptanceExample(
            example_id="entry-shape", given=case.entry, expect="opens long",
            conditions={case.indicator: 14.0}, expected_long_signal=True,
        ),),
    )
    strategy_request = StrategyRequest(
        symbol=case.symbol, timeframe="H1", directions=frozenset({Direction.LONG}),
        reference_capital=10_000.0, position_sizing=sizing, execution=execution, logic=case.logic,
    )
    return database, MissionBundle(
        campaign, strategy_request, design, case.logic, (), (),
        f"mission-matrix-request-{case.case_id}", ResearchExecutionMode.AUTOMATIC,
    ), case


@pytest.mark.parametrize("case", _SYNTHETIC_MISSION_CASES, ids=lambda case: case.case_id)
def test_synthetic_unattended_mission_bundle_acceptance_matrix(tmp_path, monkeypatch, case) -> None:
    """Proves typed contract composability only—not broker availability, compilation,
    generated MQL5 behavior, profitability, robustness, Model4, or OOS."""
    database, bundle, case = _matrix_bundle(tmp_path, case_id=case.case_id, monkeypatch=monkeypatch)
    conn = db.connect(database)
    try:
        profile = ExecutionProfileRepository(conn).get_selectable(
            bundle.campaign.execution_profile_id, symbol=case.symbol, period="H1"
        )
        stored = json.loads(profile.profile_json)
        assert {
            name: stored[name]["value"]
            for name in (
                "symbol_digits", "point", "contract_size", "volume_min", "volume_max", "volume_step"
            )
        } == {
            "symbol_digits": case.digits,
            "point": case.point,
            "contract_size": case.contract_size,
            "volume_min": case.volume_min,
            "volume_max": case.volume_max,
            "volume_step": case.volume_step,
        }
        dataset_snapshot_json = stored["dataset_snapshot_json"]["value"]
        manifest = parse_evaluation_dataset_manifest(dataset_snapshot_json)
        assert manifest.symbol_contract_sha256 == symbol_contract_sha256(
            name=case.symbol, digits=case.digits, point=case.point,
            trade_contract_size=case.contract_size, volume_min=case.volume_min,
            volume_max=case.volume_max, volume_step=case.volume_step,
            trade_stops_level=0, trade_freeze_level=0,
        )
        assert stored["dataset_sha256"]["value"] == hashlib.sha256(
            dataset_snapshot_json.encode()
        ).hexdigest()

        coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
        preview = coordinator.preview_bundle(bundle)
        assert preview.state is MissionState.PREVIEWED
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM research_requests").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM unattended_missions").fetchone()[0] == 0

        mission, campaign, _ = coordinator.admit_bundle(
            bundle, preview,
            MissionAuthorization(
                mission_digest=preview.digest, expires_at_utc="2026-01-02T00:00:00+00:00"
            ),
        )
        assert mission.state is MissionState.AUTHORIZED
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM research_requests").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM unattended_missions").fetchone()[0] == 1
        binding = conn.execute(
            "SELECT profile_id FROM campaign_execution_profiles WHERE campaign_id=?", (campaign.id,)
        ).fetchone()
        assert binding == (profile.id,)
        assert bundle.strategy_request.reference_capital == stored["deposit"]["value"]
    finally:
        conn.close()
