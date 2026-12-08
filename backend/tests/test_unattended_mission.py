from __future__ import annotations
# ruff: noqa: E501, I001

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import sqlite3
import os
import subprocess
import sys
from dataclasses import replace
from threading import Barrier

import pytest

from rtb.mcp.research_workflow import (
    ResearchWorkflowContext,
    build_research_workflow_tool_definitions,
)
from rtb.storage.missions import MissionRepository
from rtb.storage.campaigns import CandidateRepository
from rtb.storage.evidence import ProfessionalAttemptRepository
from rtb.storage.operator_jobs import OperatorJobRepository

from rtb.api.models import CampaignCreateRequest
from rtb.doctor import professional_capture as capture_service
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.registry import Mode, TerminalConfig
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
from rtb.tester.receipt import ReservationIdentity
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
from rtb.storage.schema import mission_write_authority
from tests import test_api_operator_workflow as operator_workflow
from tests.test_api_operator_workflow import _campaign_body, _seed_ready_execution_profile
from tests.test_campaign_machine import _make_candidate
from tests.test_production_path_integration import _design


def _bundle(
    tmp_path, *, suffix: str = "001", database=None, profile_id: int | None = None,
    screening_opt_in: bool = False, oos_promotion_policy: str = "none",
) -> tuple[object, MissionBundle]:
    if database is None:
        database = tmp_path / f"mission-{suffix}.sqlite3"
        db.connect(database).close()
    if profile_id is None:
        profile_id = _seed_ready_execution_profile(database, symbol="EURUSD")
    body = CampaignCreateRequest.model_validate(
        _campaign_body(
            f"20260101-eurusd-h1-mission-{suffix}", execution_profile_id=profile_id,
            symbol="EURUSD", screening_opt_in=screening_opt_in,
            oos_promotion_policy=oos_promotion_policy,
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
        update={
            "market": _design(strategy_id=f"mission-market-{suffix}").market.model_copy(
                update={"symbol": "EURUSD", "timeframe": "H1"}
            ),
            # T4b: `test_production_path_integration._design()`'s one acceptance
            # example is `expect="opens long"` with `expected_long_signal=True`,
            # and this bundle's own request below declares
            # `directions=frozenset({Direction.LONG})`. The direction is named
            # LONG from THOSE declarations -- never inferred, and never a
            # universal default applied to every design.
            "declared_directions": (Direction.LONG,),
        }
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


def _direction_preview_process(database, tmp_path, *, digest=None):
    script = '''
import sys
sys.path[:0] = ["backend/src", "backend"]
from dataclasses import replace
from tests.test_unattended_mission import _bundle
from rtb.flow.models import Direction
from rtb.mission import MissionCoordinator, MissionAuthorization
from rtb.storage import db
from datetime import UTC, datetime
from pathlib import Path
_, bundle = _bundle(Path(sys.argv[2]), database=Path(sys.argv[1]), profile_id=1)
bundle = replace(bundle, strategy_request=bundle.strategy_request.model_copy(
    update={"directions": frozenset(Direction)}))
conn = db.connect(Path(sys.argv[1]))
coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
preview = coordinator.preview_bundle(bundle)
if sys.argv[3]:
    auth = MissionAuthorization(mission_digest=sys.argv[3], expires_at_utc="2099-01-01T00:00:00Z")
    coordinator.admit_bundle(bundle, preview, auth)
print(preview.digest)
conn.close()
'''
    return [subprocess.check_output(
        [sys.executable, "-c", script, str(database), str(tmp_path), digest or ""],
        env={**os.environ, "PYTHONHASHSEED": str(seed)}, text=True,
    ).strip() for seed in (1, 2, 3, 4)]


def test_two_direction_preview_is_stable_across_hash_seeds(tmp_path):
    database, _ = _bundle(tmp_path)
    assert len(set(_direction_preview_process(database, tmp_path))) == 1


@pytest.mark.parametrize("order", [("long", "short"), ("short", "long")])
def test_two_direction_legacy_replay_preserves_frozen_authority(tmp_path, monkeypatch, order):
    import rtb.mission as mission_module
    database, bundle = _bundle(tmp_path)
    bundle = replace(bundle, strategy_request=bundle.strategy_request.model_copy(
        update={"directions": frozenset(Direction)}))
    conn = db.connect(database)
    coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
    original_digest = mission_module._digest

    def legacy_digest(payload):
        payload = deepcopy(payload)
        payload["strategy_request"]["directions"] = list(order)
        return original_digest(payload)

    with monkeypatch.context() as patch:
        patch.setattr(mission_module, "_digest", legacy_digest)
        preview = coordinator.preview_bundle(bundle)
        auth = MissionAuthorization(mission_digest=preview.digest, expires_at_utc="2099-01-01T00:00:00Z")
        mission, campaign, request = coordinator.admit_bundle(bundle, preview, auth)
    before = conn.serialize()
    assert _direction_preview_process(database, tmp_path, digest=preview.digest) == [preview.digest] * 4
    assert conn.serialize() == before
    assert coordinator.admit_bundle(bundle, coordinator.preview_bundle(bundle), auth) == (mission, campaign, request)
    changed = replace(bundle, instruction=bundle.instruction + " changed")
    fresh = coordinator.preview_bundle(changed)
    assert fresh.digest != preview.digest
    with pytest.raises(ValueError, match="stale preview"):
        coordinator.admit_bundle(changed, fresh, auth)
    for update in ({"expires_at_utc": "2098-01-01T00:00:00Z"}, {"retry_budget": 1}):
        with pytest.raises(ValueError, match="different authority"):
            coordinator.admit_bundle(bundle, coordinator.preview_bundle(bundle), auth.model_copy(update=update))
    assert conn.serialize() == before
    conn.close()


def test_two_direction_digest_ambiguity_refuses(tmp_path, monkeypatch):
    database, bundle = _bundle(tmp_path)
    bundle = replace(bundle, strategy_request=bundle.strategy_request.model_copy(
        update={"directions": frozenset(Direction)}))
    conn = db.connect(database)
    coordinator = MissionCoordinator(conn)
    monkeypatch.setattr(coordinator._repo, "get_by_digest", lambda digest: object())
    with pytest.raises(ValueError, match="ambiguous"):
        coordinator.preview_bundle(bundle)
    conn.close()


def _admitted(
    tmp_path, *, suffix: str = "001", allow_final_oos: bool = True,
    screening_opt_in: bool = False, oos_promotion_policy: str = "none",
):
    database, bundle = _bundle(
        tmp_path, suffix=suffix, screening_opt_in=screening_opt_in,
        oos_promotion_policy=oos_promotion_policy,
    )
    conn = db.connect(database)
    now = datetime.now(UTC)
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


def _pending_pipeline_with_running_final_oos(
    coordinator, mission, *, final_oos: bool = True, candidate_state: str = "CANDIDATE_REJECTED"
):
    """Build exact native-drive facts without completing the pipeline action."""
    coordinator._create(mission.mission_id)
    _acknowledge(coordinator, mission.mission_id, MissionAction.AUTHOR_VERIFIED, "author")
    coordinator.advance(mission.mission_id, MissionAction.AUTHOR_VERIFIED, effect_id="author")
    pipeline_effect_id = "pipeline"
    coordinator.dispatch_effect(
        mission.mission_id, MissionAction.PIPELINE_ADMITTED.value, pipeline_effect_id, "c" * 64
    )
    campaign_id = coordinator._conn.execute(
        "SELECT campaign_id FROM unattended_mission_campaign_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate = _make_candidate(
        coordinator._conn, campaign_id, state=candidate_state, candidate_id="reconciliation"
    )
    job = OperatorJobRepository(coordinator._conn).create(
        kind="drive", candidate_public_id=candidate.candidate_id,
        campaign_public_id=coordinator._conn.execute(
            "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()[0],
        terminal_id="research_01", arguments=("fixture",), intent_sha256="d" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    OperatorJobRepository(coordinator._conn).mark_running(
        job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="C:/test/terminal64.exe", fingerprint="fixture",
    )
    repository = MissionRepository(coordinator._conn)
    if final_oos:
        repository.reserve_final_oos_drive(
            mission.mission_id, candidate_id=candidate.id, campaign_id=campaign_id,
            operator_job_id=job.id, effect_id="final-oos", intent_sha256="e" * 64,
            now=datetime(2026, 1, 1, tzinfo=UTC),
        )
    else:
        repository.bind_native_drive(
            mission.mission_id, candidate_id=candidate.id, campaign_id=campaign_id,
            operator_job_id=job.id,
        )
    return pipeline_effect_id, job


def test_profile_preparation_then_mission_authorization_creates_exactly_one_campaign(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Profile preparation is campaign-free; authorization is the sole campaign writer."""
    database = tmp_path / "prepared-profile-mission.sqlite3"
    db.connect(database).close()
    seeded_profile_id = _seed_ready_execution_profile(database, symbol="EURUSD")
    _, bundle = _bundle(tmp_path, suffix="prepared", database=database, profile_id=seeded_profile_id)
    request = capture_service.ProfessionalCampaignRequest(
        campaign_id=bundle.campaign.campaign_id,
        spec=bundle.campaign.spec,
        limits=bundle.campaign.limits,
        train_start_utc=bundle.campaign.train_start_utc,
        train_end_utc=bundle.campaign.train_end_utc,
        validation_start_utc=bundle.campaign.validation_start_utc,
        validation_end_utc=bundle.campaign.validation_end_utc,
        oos_start_utc=bundle.campaign.oos_start_utc,
        oos_end_utc=bundle.campaign.oos_end_utc,
        symbol="EURUSD",
        period="H1",
        real_tick_admission_policy="real-ticks-only",
    )
    conn = db.connect(database)
    try:
        monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
        monkeypatch.setattr(capture_service, "require_profile_capture_available", lambda *_a, **_k: None)
        monkeypatch.setattr(capture_service, "load_professional_evidence_authority", lambda **_k: object())
        monkeypatch.setattr(capture_service, "capture_profile", lambda *_a, **_k: seeded_profile_id)
        prepared = capture_service.prepare_professional_profile(
            conn,
            TerminalConfig(
                id="research_01",
                path="C:/MT5/Research-01/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=True,
            ),
            request,
            {"model": 4, "symbol": "EURUSD"},
            load_pipeline_configs(operator_workflow._PROFILE),
            launcher=object(),
        )
        assert prepared.profile_id == seeded_profile_id
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone() == (0,)

        coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
        preview = coordinator.preview_bundle(bundle)
        assert preview.state is MissionState.PREVIEWED
        mission, campaign, _ = coordinator.admit_bundle(
            bundle,
            preview,
            MissionAuthorization(
                mission_digest=preview.digest, expires_at_utc="2026-01-02T00:00:00+00:00"
            ),
        )
        assert mission.state is MissionState.AUTHORIZED
        assert campaign.id == 1
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone() == (1,)
    finally:
        conn.close()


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


def _undeclared_bundle(bundle: MissionBundle) -> MissionBundle:
    """`bundle` with the design's direction declaration removed (T4b).

    `declared_directions=None` means UNKNOWN and is model-valid, so a caller
    that never stated a direction can still reach this preview. Derived by
    `model_copy` so the missing declaration is the ONLY difference under test.
    """
    return MissionBundle(
        bundle.campaign,
        bundle.strategy_request,
        bundle.strategy_design.model_copy(update={"declared_directions": None}),
        bundle.instruction,
        bundle.assumptions,
        bundle.ambiguities,
        bundle.idempotency_key,
        bundle.mode,
    )


def test_preview_reports_an_undeclared_direction_as_a_conflict_and_cannot_authorize(
    tmp_path,
) -> None:
    """T4b: `DirectionDeclarationError` is a `FlowError`, not a `ValueError`.

    `preview_bundle` caught only `ValueError`, so the refusal escaped as an
    untyped exception instead of the persisted conflict list this preview exists
    to produce, and `admit_bundle` could never be reached with a refusal it could
    report. The refusal must be a `strategy_design` conflict, written nowhere,
    and admission must then refuse the conflicted preview without a partial write.
    """
    database, bundle = _bundle(tmp_path, suffix="undeclared")
    conn = db.connect(database)
    try:
        now = datetime.now(UTC)
        coordinator = MissionCoordinator(conn, now_fn=lambda: now)
        undeclared = _undeclared_bundle(bundle)

        preview = coordinator.preview_bundle(undeclared)

        assert preview.state is MissionState.NEEDS_DECISION
        assert {item.field for item in preview.conflicts} == {"strategy_design"}
        assert "declared_directions" in preview.conflicts[0].message
        for table in ("campaigns", "research_requests", "unattended_missions"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0

        with pytest.raises(ValueError, match="unresolved conflicts"):
            coordinator.admit_bundle(
                undeclared,
                preview,
                MissionAuthorization(
                    mission_digest=preview.digest,
                    expires_at_utc=(now + timedelta(days=1)).isoformat(),
                ),
            )

        for table in ("campaigns", "research_requests", "unattended_missions"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    finally:
        conn.close()


def test_corrected_direction_previews_cleanly_and_replays_the_same_authority(tmp_path) -> None:
    """T4b: the declaration is the AUTHOR's, so correcting it admits normally.

    The corrected preview carries no direction conflict, its digest is stable
    across repeated previews and differs from the refused one's, and admitting
    the same corrected bundle twice replays ONE mission/request identity.
    """
    database, bundle = _bundle(tmp_path, suffix="corrected")
    conn = db.connect(database)
    try:
        now = datetime.now(UTC)
        coordinator = MissionCoordinator(conn, now_fn=lambda: now)
        refused = coordinator.preview_bundle(_undeclared_bundle(bundle))

        corrected = coordinator.preview_bundle(bundle)
        repeated = coordinator.preview_bundle(bundle)

        assert corrected.state is MissionState.PREVIEWED
        assert corrected.conflicts == ()
        assert repeated.digest == corrected.digest
        assert corrected.digest != refused.digest

        authorization = MissionAuthorization(
            mission_digest=corrected.digest,
            expires_at_utc=(now + timedelta(days=1)).isoformat(),
        )
        first = coordinator.admit_bundle(bundle, corrected, authorization)
        replay = coordinator.admit_bundle(bundle, coordinator.preview_bundle(bundle), authorization)

        assert replay[0].mission_id == first[0].mission_id
        assert replay[0].state is MissionState.AUTHORIZED
        assert replay[2].request_id == first[2].request_id
        for table in ("campaigns", "research_requests", "unattended_missions"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 1
    finally:
        conn.close()


def test_preview_reports_the_direction_refusal_alongside_its_other_conflicts(tmp_path) -> None:
    """TRIANGULATE: mapping the refusal must not short-circuit the preview.

    A preview whose design is undeclared AND whose capital disagrees with the
    stored profile still reports BOTH conflicts. A patch that returned early on
    the flow refusal would silently drop every other admission check.
    """
    database, bundle = _bundle(tmp_path, suffix="undeclared-capital")
    conn = db.connect(database)
    try:
        coordinator = MissionCoordinator(conn, now_fn=lambda: datetime.now(UTC))
        changed = MissionBundle(
            bundle.campaign,
            bundle.strategy_request.model_copy(update={"reference_capital": 9_000.0}),
            bundle.strategy_design.model_copy(update={"declared_directions": None}),
            bundle.instruction,
            bundle.assumptions,
            bundle.ambiguities,
            bundle.idempotency_key,
            bundle.mode,
        )

        preview = coordinator.preview_bundle(changed)

        assert preview.state is MissionState.NEEDS_DECISION
        assert {item.field for item in preview.conflicts} == {
            "strategy_design",
            "strategy_request.reference_capital",
        }
        direction = next(
            item for item in preview.conflicts if item.field == "strategy_design"
        )
        assert "declared_directions" in direction.message
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone()[0] == 0
    finally:
        conn.close()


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

    # Native driver/candidate/OOS facts, not adapter-selected outcome strings,
    # are the only route beyond pipeline admission.
    assert MissionAutomaticCoordinator(coordinator, Adapter()).continue_mission(mission.mission_id).state is MissionState.NEEDS_DECISION


def test_revoke_and_progress_remain_available_for_admitted_mission(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    assert coordinator.progress(mission.mission_id) == mission
    assert coordinator.advance(mission.mission_id, MissionAction.REVOKE).state is MissionState.REVOKED


@pytest.mark.parametrize("candidate_state", ("CANDIDATE_REJECTED", "GENERATED"))
def test_mismatched_terminal_native_subjects_fail_closed_without_economic_or_fallback_verdict(
    tmp_path, candidate_state: str,
) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    _pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(
        coordinator, mission, candidate_state=candidate_state
    )
    OperatorJobRepository(coordinator._conn).finish(
        job.id, state="succeeded", exit_code=0, stdout="", stderr=""
    )
    coordinator._conn.execute(
        "UPDATE operator_jobs SET candidate_public_id='mismatched-subject' WHERE id=?", (job.id,)
    )

    result = coordinator.derive_native_outcome(mission.mission_id)

    assert result.state is MissionState.NEEDS_DECISION
    assert result.measured_outcome == "native_execution_binding_mismatch"


def test_native_exit_four_is_typed_insufficient_evidence_not_a_technical_failure(tmp_path) -> None:
    """The exact exit-4 document resolves to INSUFFICIENT_EVIDENCE, never technical.

    Boundary: `OperatorJobRepository.finish()` writes the durable terminal row a
    detached owner would write -- no process is spawned, no MT5 is touched, no
    SDK is initialised and no operational database is opened. Everything after
    that row -- `_native_pipeline_fact()`, `classify_native_inconclusive()` and
    the mission transition -- is the production projection.

    `BACKTESTED` is deliberate. The typed screening stop leaves the candidate
    there, and a `CANDIDATE_REJECTED` candidate would take the
    economic/technical evidence branch first, proving nothing about exit 4.
    """
    coordinator, mission = _admitted(tmp_path)
    _pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(
        coordinator, mission, candidate_state="BACKTESTED"
    )
    candidate_public_id, campaign_public_id = coordinator._conn.execute(
        "SELECT candidate_public_id,campaign_public_id FROM operator_jobs WHERE id=?",
        (job.id,),
    ).fetchone()
    failure = (
        "NoSelectablePointError('screening grid is not a sufficiently measured finite loss')"
    )
    OperatorJobRepository(coordinator._conn).finish(
        job.id, state="failed", exit_code=4,
        stdout=json.dumps({
            "kind": "INCONCLUSIVE", "exit_code": 4,
            "candidate_id": candidate_public_id, "campaign_id": campaign_public_id,
            "failure": failure,
        }), stderr="",
    )

    result = coordinator.derive_native_outcome(mission.mission_id)

    assert result.state is MissionState.INSUFFICIENT_EVIDENCE
    assert result.measured_outcome == failure
    # Not the technical bucket, and not an economic verdict on the candidate.
    assert result.state is not MissionState.NEEDS_DECISION
    assert result.state is not MissionState.REJECTED
    # Reconciliation is a projection: the same durable fact must not append a
    # second transition or a technical-execution-failure effect.
    assert coordinator.derive_native_outcome(mission.mission_id) == result
    assert coordinator._conn.execute(
        "SELECT count(*) FROM unattended_mission_effects "
        "WHERE mission_id=? AND kind='technical_execution_failure'",
        (mission.mission_id,),
    ).fetchone() == (0,)


def _in_sample_checkpoint_result(
    coordinator, mission, candidate_state: str = "BACKTESTED", **document_overrides: object
):
    """Write the durable terminal row a detached owner would write, then project it.

    Boundary: `OperatorJobRepository.finish()` only -- no process is spawned, no
    MT5 is touched, no SDK is initialised and no operational database is opened.
    Everything after that row is the production `derive_native_outcome()` path.
    """
    _pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(
        coordinator, mission, candidate_state=candidate_state
    )
    candidate_public_id, campaign_public_id = coordinator._conn.execute(
        "SELECT candidate_public_id,campaign_public_id FROM operator_jobs WHERE id=?", (job.id,)
    ).fetchone()
    document = {
        "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
        "candidate_id": candidate_public_id, "campaign_id": campaign_public_id,
        "retry_hint": "confirm-in-sample-checkpoint", "divergence_incident_id": None,
        "final_state": "BACKTESTED", "stopped_at": "BACKTESTED",
        **document_overrides,
    }
    OperatorJobRepository(coordinator._conn).finish(
        job.id, state="succeeded", exit_code=0, stdout=json.dumps(document), stderr=""
    )
    return coordinator.derive_native_outcome(mission.mission_id)


def test_native_in_sample_checkpoint_pause_is_needs_decision_not_insufficient_evidence(
    tmp_path,
) -> None:
    """RED (SC2): an exit-0 document with this hint matched NEITHER classifier, so
    it fell through to the generic `job_state == "succeeded"` branch and was
    reported as INSUFFICIENT_EVIDENCE -- i.e. an operator checkpoint was read as
    missing evidence.
    """
    coordinator, mission = _admitted(tmp_path)

    result = _in_sample_checkpoint_result(coordinator, mission)

    assert result.state is MissionState.NEEDS_DECISION
    assert result.measured_outcome == "native_in_sample_operator_decision_required"
    # Reconciliation is a projection: no second transition, and resume stays an
    # explicit operator invocation rather than an automatic dispatch.
    assert coordinator.derive_native_outcome(mission.mission_id) == result


@pytest.mark.parametrize(
    "document_overrides",
    (
        {"final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED"},
        {"retry_hint": "screening-continue"},
    ),
    ids=("stale-stage", "stale-hint"),
)
def test_native_in_sample_checkpoint_requires_its_own_document(
    tmp_path, document_overrides: dict[str, str]
) -> None:
    """A screening or stale-stage document bound to the same job is not this pause."""
    coordinator, mission = _admitted(tmp_path, screening_opt_in=True)

    result = _in_sample_checkpoint_result(coordinator, mission, **document_overrides)

    assert result.measured_outcome not in {
        "native_in_sample_operator_decision_required",
        "native_screening_operator_decision_required",
    }


@pytest.mark.parametrize("candidate_state", ("GENERATED", "COMPILED"))
def test_native_in_sample_checkpoint_requires_the_persisted_backtested_state(
    tmp_path, candidate_state: str
) -> None:
    """A well-formed document for a candidate that never reached IS grants nothing."""
    coordinator, mission = _admitted(tmp_path)

    result = _in_sample_checkpoint_result(coordinator, mission, candidate_state)

    assert result.measured_outcome != "native_in_sample_operator_decision_required"


def test_native_true_wfo_budget_pause_is_needs_decision(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    result = _in_sample_checkpoint_result(
        coordinator, mission, "OPTIMIZED", retry_hint="true-walk-forward-budget-unavailable",
        final_state="OPTIMIZED", stopped_at="OPTIMIZED",
    )
    assert (result.state, result.measured_outcome) == (
        MissionState.NEEDS_DECISION, "native_true_walk_forward_budget_required",
    )
    assert coordinator.derive_native_outcome(mission.mission_id) == result


@pytest.mark.parametrize("overrides", [
    {"candidate_id": "foreign"}, {"campaign_id": "foreign"}, {"exit_code": False},
    {"final_state": "BACKTESTED"}, {"stopped_at": "BACKTESTED"},
    {"divergence_incident_id": "foreign"}, {"retry_hint": "screening-continue"},
])
def test_native_true_wfo_budget_pause_refuses_foreign_documents(tmp_path, overrides) -> None:
    coordinator, mission = _admitted(tmp_path)
    document = {"retry_hint": "true-walk-forward-budget-unavailable",
                "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED"} | overrides
    result = _in_sample_checkpoint_result(coordinator, mission, "OPTIMIZED", **document)
    assert result.measured_outcome != "native_true_walk_forward_budget_required"


def test_native_screening_checkpoint_projection_is_unchanged(tmp_path) -> None:
    """Control: the existing screening acceptance and reason are untouched."""
    coordinator, mission = _admitted(tmp_path, screening_opt_in=True)

    result = _in_sample_checkpoint_result(
        coordinator, mission, "OPTIMIZED",
        retry_hint="screening-continue", final_state="OPTIMIZED", stopped_at="OPTIMIZED",
    )

    assert (result.state, result.measured_outcome) == (
        MissionState.NEEDS_DECISION,
        "native_screening_operator_decision_required",
    )


def test_rejected_candidate_without_exact_technical_attempt_remains_economic_rejection(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    _pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(coordinator, mission)
    OperatorJobRepository(coordinator._conn).finish(
        job.id, state="failed", exit_code=3, stdout="", stderr=""
    )

    result = coordinator.derive_native_outcome(mission.mission_id)

    assert result.state is MissionState.REJECTED
    assert result.measured_outcome == "native_economic_rejection"


def test_positive_inconclusive_candidate_is_insufficient_evidence_not_rejection(tmp_path) -> None:
    coordinator, mission = _admitted(
        tmp_path, allow_final_oos=True, oos_promotion_policy="professional"
    )
    _pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(
        coordinator, mission, candidate_state="CANDIDATE_POSITIVE_INCONCLUSIVE"
    )
    OperatorJobRepository(coordinator._conn).finish(
        job.id, state="failed", exit_code=3, stdout="", stderr=""
    )

    result = coordinator.derive_native_outcome(mission.mission_id)

    assert result.state is MissionState.INSUFFICIENT_EVIDENCE
    assert result.measured_outcome == "native_positive_inconclusive"
    # A projection: re-deriving makes no second transition.
    assert coordinator.derive_native_outcome(mission.mission_id) == result


@pytest.mark.parametrize(
    ("corrupt_outcome", "competing_same_timestamp"),
    (
        ('{"status":', False),
        ('{ "status":"execution_failed"}', False),
        (None, True),
    ),
    ids=("malformed", "noncanonical", "equal-latest"),
)
def test_ambiguous_professional_execution_evidence_needs_decision_without_recovery(
    tmp_path, corrupt_outcome: str | None, competing_same_timestamp: bool,
) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    _pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(coordinator, mission)
    candidate_id = coordinator._conn.execute(
        "SELECT candidate_id FROM unattended_mission_drive_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate_public_id = coordinator._conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_id,)
    ).fetchone()[0]
    committed_at = "2026-01-03T00:00:01Z"
    for ordinal in range(1, 3 if competing_same_timestamp else 2):
        attempt_id = ProfessionalAttemptRepository(coordinator._conn).reserve(
            candidate_id=candidate_id, stage="winner-revalidation", ordinal=ordinal,
            shortlist_position=ordinal, retry_ordinal=1,
            identity=ReservationIdentity(
                candidate_id=candidate_public_id, code_sha256="a" * 64,
                requested_profile_sha256="b" * 64, terminal_id="research_01", terminal_build=1,
                dataset_sha256="c" * 64, model=4, requested_period="H1",
                requested_parameters_json="{}", requested_window_from_utc="2026-01-01T00:00:00Z",
                requested_window_to_utc="2026-01-02T00:00:00Z", attempt_nonce=f"{ordinal:x}" * 32,
                campaign_id=coordinator._conn.execute(
                    "SELECT campaign_id FROM campaigns WHERE id=(SELECT campaign_id FROM candidates WHERE id=?)",
                    (candidate_id,),
                ).fetchone()[0],
                design_sha256="e" * 64, campaign_profile_sha256="f" * 64,
                causal_authority_sha256="0" * 64,
            ),
            dispatched_at_utc="2026-01-03T00:00:00Z",
        ).attempt_id
        ProfessionalAttemptRepository(coordinator._conn).claim_execution_durable(
            attempt_id, claim_token=f"{ordinal:x}" * 64,
            claimed_at_utc="2026-01-03T00:00:00Z", operator_job_id=job.id,
            owner_name=job.owner_name,
        )
        ProfessionalAttemptRepository(coordinator._conn).commit(
            attempt_id, outcome_json='{"status":"execution_failed"}', verdict="INCONCLUSIVE", receipt=None,
            committed_at_utc=committed_at, execution_claim_token=f"{ordinal:x}" * 64,
        )
    if corrupt_outcome is not None:
        for (trigger_name,) in coordinator._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='professional_stage_attempts'"
        ):
            coordinator._conn.execute(f'DROP TRIGGER "{trigger_name}"')
        coordinator._conn.execute(
            "UPDATE professional_stage_attempts SET outcome_json=? WHERE candidate_id=?",
            (corrupt_outcome, candidate_id),
        )
    OperatorJobRepository(coordinator._conn).finish(job.id, state="failed", exit_code=1, stdout="", stderr="")

    result = coordinator.derive_native_outcome(mission.mission_id)

    assert result.state is MissionState.NEEDS_DECISION
    assert result.measured_outcome == "native_execution_evidence_ambiguous"
    assert coordinator.derive_native_outcome(mission.mission_id) == result
    assert coordinator._conn.execute(
        "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind='technical_execution_failure'",
        (mission.mission_id,),
    ).fetchone() == (0,)


def test_reconcile_preserves_pending_pipeline_while_exact_final_oos_drive_is_running(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    pipeline_effect_id, _job = _pending_pipeline_with_running_final_oos(coordinator, mission)

    reconciled = coordinator.reconcile(mission.mission_id)

    assert reconciled.state is MissionState.ACTIVE
    assert reconciled.readiness == "authoring_verified"
    assert reconciled.pending_action == pipeline_effect_id
    assert coordinator._conn.execute(
        "SELECT state FROM unattended_mission_effects WHERE effect_id='final-oos'"
    ).fetchone() == ("DISPATCHED",)


def test_reconcile_preserves_terminal_native_evidence_until_pipeline_submission(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(coordinator, mission)
    OperatorJobRepository(coordinator._conn).finish(
        job.id, state="succeeded", exit_code=0, stdout="", stderr=""
    )

    reconciled = coordinator.reconcile(mission.mission_id)

    assert coordinator.native_pipeline_evidence_sha256(mission.mission_id)
    assert reconciled.state is MissionState.ACTIVE
    assert reconciled.readiness == "authoring_verified"
    assert reconciled.pending_action == pipeline_effect_id
    assert coordinator._conn.execute(
        "SELECT state FROM unattended_mission_effects WHERE effect_id='final-oos'"
    ).fetchone() == ("DISPATCHED",)


def test_reconcile_preserves_pending_pipeline_while_exact_pre_oos_drive_is_running(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    pipeline_effect_id, _job = _pending_pipeline_with_running_final_oos(
        coordinator, mission, final_oos=False
    )

    reconciled = coordinator.reconcile(mission.mission_id)

    assert reconciled.state is MissionState.ACTIVE
    assert reconciled.pending_action == pipeline_effect_id


def test_reconcile_preserves_terminal_pre_oos_native_evidence_until_pipeline_submission(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    pipeline_effect_id, job = _pending_pipeline_with_running_final_oos(
        coordinator, mission, final_oos=False
    )
    OperatorJobRepository(coordinator._conn).finish(
        job.id, state="succeeded", exit_code=0, stdout="", stderr=""
    )

    reconciled = coordinator.reconcile(mission.mission_id)

    assert coordinator.native_pipeline_evidence_sha256(mission.mission_id)
    assert reconciled.state is MissionState.ACTIVE
    assert reconciled.pending_action == pipeline_effect_id


def test_reconcile_marks_an_uncertain_coordinator_action_needs_decision(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path)
    active = coordinator._create(mission.mission_id)
    effect_id = "uncertain-author"
    coordinator.dispatch_effect(
        active.mission_id, MissionAction.AUTHOR_VERIFIED.value, effect_id, "a" * 64
    )
    MissionRepository(coordinator._conn).mark_effect_uncertain(active.mission_id, effect_id)

    reconciled = coordinator.reconcile(active.mission_id)

    assert reconciled.state is MissionState.NEEDS_DECISION
    assert reconciled.readiness == "ready_to_author"


def test_final_oos_reservation_requires_active_pipeline_readiness(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    with pytest.raises(ValueError, match="missing or invalid"):
        MissionRepository(coordinator._conn).reserve_final_oos_drive(
            mission.mission_id, candidate_id=1, campaign_id=1, operator_job_id="job",
            effect_id="effect", intent_sha256="a" * 64, now=datetime(2026, 1, 1, tzinfo=UTC),
        )
    coordinator._create(mission.mission_id)
    with pytest.raises(ValueError, match="missing or invalid"):
        MissionRepository(coordinator._conn).reserve_final_oos_drive(
            mission.mission_id, candidate_id=1, campaign_id=1, operator_job_id="job",
            effect_id="effect", intent_sha256="a" * 64, now=datetime(2026, 1, 1, tzinfo=UTC),
        )


def test_native_approved_candidate_with_exact_oos_binding_stays_active_until_job_succeeds(tmp_path) -> None:
    """An APPROVED candidate cannot turn a queued native drive into mission approval."""
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    coordinator._create(mission.mission_id)
    coordinator.dispatch_effect(mission.mission_id, "AUTHOR_VERIFIED", "author", "a" * 64)
    coordinator.acknowledge_effect(mission.mission_id, "author", "b" * 64)
    coordinator.advance(mission.mission_id, MissionAction.AUTHOR_VERIFIED, effect_id="author")
    coordinator.dispatch_effect(mission.mission_id, "PIPELINE_ADMITTED", "pipeline", "c" * 64)
    campaign_id = coordinator._conn.execute(
        "SELECT campaign_id FROM unattended_mission_campaign_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate = _make_candidate(
        coordinator._conn, campaign_id, state="APPROVED_FOR_DEMO", candidate_id="queued-approved"
    )
    job = OperatorJobRepository(coordinator._conn).create(
        kind="drive", candidate_public_id=candidate.candidate_id,
        campaign_public_id=coordinator._conn.execute(
            "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()[0],
        terminal_id="research_01", arguments=("fixture",), intent_sha256="d" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    oos_result_id = coordinator._conn.execute(
        "SELECT id FROM oos_results WHERE candidate_id=?", (candidate.id,)
    ).fetchone()[0]
    jobs = OperatorJobRepository(coordinator._conn)
    jobs.mark_running(
        job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="C:/test/terminal64.exe", fingerprint="fixture",
    )
    coordinator._conn.execute(
        "INSERT INTO operator_job_oos_bindings(operator_job_id,campaign_id,candidate_id,oos_result_id,bound_at_utc) "
        "VALUES(?,?,?,?,?)",
        (job.id, campaign_id, candidate.id, oos_result_id, "2026-01-01T00:00:00Z"),
    )
    MissionRepository(coordinator._conn).reserve_final_oos_drive(
        mission.mission_id, candidate_id=candidate.id, campaign_id=campaign_id,
        operator_job_id=job.id, effect_id="final-oos", intent_sha256="e" * 64,
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )

    assert coordinator.derive_native_outcome(mission.mission_id).state is MissionState.ACTIVE
    assert coordinator._conn.execute(
        "SELECT state FROM unattended_mission_effects WHERE effect_id='final-oos'"
    ).fetchone() == ("DISPATCHED",)

    jobs.finish(job.id, state="lost", exit_code=None, stdout="", stderr="")

    assert coordinator.derive_native_outcome(mission.mission_id).state is MissionState.NEEDS_DECISION
    assert coordinator._conn.execute(
        "SELECT state FROM unattended_mission_effects WHERE effect_id='final-oos'"
    ).fetchone() == ("DISPATCHED",)


@pytest.mark.parametrize(
    ("effect_mission", "kind", "state"),
    (
        ("bound", "PIPELINE_ADMITTED", "DISPATCHED"),
        ("foreign", "FINAL_OOS", "DISPATCHED"),
        ("bound", "FINAL_OOS", "ACKNOWLEDGED"),
    ),
    ids=("wrong-kind", "wrong-mission", "non-dispatched"),
)
def test_migration_078_refuses_an_authorized_binding_to_an_invalid_final_oos_effect(
    tmp_path, effect_mission: str, kind: str, state: str,
) -> None:
    """The v078 trigger validates the final-OOS effect's mission, kind, and state."""
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    campaign_id = coordinator._conn.execute(
        "SELECT campaign_id FROM unattended_mission_campaign_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate = CandidateRepository(coordinator._conn).create(
        campaign_id=campaign_id, candidate_id="v078-subject", params_json="{}", generation=0,
        parameter_count=0, complexity_score=0.0, created_at_utc="2026-01-01T00:00:00Z",
    )
    job = OperatorJobRepository(coordinator._conn).create(
        kind="drive", candidate_public_id=candidate.candidate_id,
        campaign_public_id=coordinator._conn.execute(
            "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()[0],
        terminal_id="research_01", arguments=("fixture",), intent_sha256="a" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    repository = MissionRepository(coordinator._conn)
    foreign_mission_id = repository.authorize(
        "c" * 64, "{}", "2099-01-01T00:00:00+00:00"
    ).mission_id
    effect_mission_id = mission.mission_id if effect_mission == "bound" else foreign_mission_id
    with mission_write_authority(coordinator._conn):
        coordinator._conn.execute(
            "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
            "VALUES(?,?,?,?,?)",
            (effect_mission_id, "invalid-final-oos", kind, "b" * 64, state),
        )
        with pytest.raises(sqlite3.IntegrityError, match="final OOS effect subject is invalid"):
            coordinator._conn.execute(
                "INSERT INTO unattended_mission_drive_bindings("
                "mission_id,candidate_id,operator_job_id,final_oos_effect_id) VALUES(?,?,?,?)",
                (mission.mission_id, candidate.id, job.id, "invalid-final-oos"),
            )


def test_post_screening_grant_is_actor_attributed_idempotent_and_authorizes_exact_candidate(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, suffix="post-grant", allow_final_oos=False)
    _pipeline_effect_id, predecessor = _pending_pipeline_with_running_final_oos(
        coordinator, mission, final_oos=False, candidate_state="OPTIMIZED"
    )
    campaign_id = coordinator._conn.execute(
        "SELECT campaign_id FROM unattended_mission_campaign_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate_id = coordinator._conn.execute(
        "SELECT candidate_id FROM unattended_mission_drive_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    with pytest.raises(ValueError, match="missing or invalid"):
        coordinator.grant_post_screening_final_oos(
            mission.mission_id, campaign_id=campaign_id, candidate_id=candidate_id,
            grant_id="no-screening-decision", actor="oos-operator",
        )
    candidate_public_id = coordinator._conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_id,)
    ).fetchone()[0]
    campaign_public_id = coordinator._conn.execute(
        "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
    ).fetchone()[0]
    OperatorJobRepository(coordinator._conn).finish(
        predecessor.id, state="succeeded", exit_code=0, stdout=json.dumps({
            "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
            "candidate_id": candidate_public_id, "campaign_id": campaign_public_id,
            "retry_hint": "screening-continue", "divergence_incident_id": None,
            "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
        }), stderr="",
    )
    assert coordinator.derive_native_outcome(mission.mission_id).state is MissionState.NEEDS_DECISION
    coordinator._conn.execute("DROP TRIGGER screening_decisions_owned_candidate")
    coordinator._conn.execute(
        "INSERT INTO screening_decisions(candidate_id,campaign_id,decision,actor,recorded_at_utc) "
        "VALUES(?,?,?,?,?)",
        (candidate_id, campaign_id, "continue", "screening-operator", "2026-01-02T00:00:00Z"),
    )
    MissionRepository(coordinator._conn).resume_screening_continuation(
        mission.mission_id, candidate_id=candidate_id, campaign_id=campaign_id
    )
    assert MissionCoordinator(coordinator._conn).progress(mission.mission_id).readiness == "authoring_verified"
    with pytest.raises(ValueError, match="missing or invalid"):
        coordinator.grant_post_screening_final_oos(
            mission.mission_id, campaign_id=campaign_id, candidate_id=candidate_id,
            grant_id="authoring-readiness-grant", actor="oos-operator",
        )
    coordinator.acknowledge_effect(mission.mission_id, "pipeline", "e" * 64)
    coordinator.advance(mission.mission_id, MissionAction.PIPELINE_ADMITTED, effect_id="pipeline")
    assert MissionCoordinator(coordinator._conn).progress(
        mission.mission_id
    ).readiness == "ready_for_pipeline_admission"

    with pytest.raises(ValueError, match="missing or invalid"):
        MissionRepository(coordinator._conn).grant_post_screening_final_oos(
            mission.mission_id, campaign_id=campaign_id, candidate_id=candidate_id,
            grant_id="expired-post-screening-grant", actor="oos-operator",
            now=datetime.now(UTC) + timedelta(days=2),
        )
    with pytest.raises(ValueError, match="missing or invalid"):
        coordinator.grant_post_screening_final_oos(
            mission.mission_id, campaign_id=campaign_id + 1, candidate_id=candidate_id,
            grant_id="mismatched-post-screening-grant", actor="oos-operator",
        )
    assert coordinator.grant_post_screening_final_oos(
        mission.mission_id, campaign_id=campaign_id, candidate_id=candidate_id,
        grant_id="post-screening-grant", actor="oos-operator",
    ) == "granted"
    assert coordinator.grant_post_screening_final_oos(
        mission.mission_id, campaign_id=campaign_id, candidate_id=candidate_id,
        grant_id="post-screening-grant", actor="oos-operator",
    ) == "replayed"
    with pytest.raises(ValueError, match="different authority"):
        coordinator.grant_post_screening_final_oos(
            mission.mission_id, campaign_id=campaign_id, candidate_id=candidate_id,
            grant_id="post-screening-grant", actor="different-operator",
        )
    assert json.loads(MissionRepository(coordinator._conn).get(mission.mission_id).authorization_json)[
        "allow_final_oos"
    ] is False

    continuation = OperatorJobRepository(coordinator._conn).create(
        kind="drive", candidate_public_id=candidate_public_id,
        campaign_public_id=coordinator._conn.execute(
            "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()[0],
        terminal_id="research_01", arguments=("fixture",), intent_sha256="f" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    MissionRepository(coordinator._conn).reserve_final_oos_continuation_drive(
        mission.mission_id, candidate_id=candidate_id, campaign_id=campaign_id,
        operator_job_id=continuation.id, effect_id="post-grant-final-oos", intent_sha256="f" * 64,
        now=datetime.now(UTC),
    )
    assert coordinator._conn.execute(
        "SELECT actor FROM unattended_mission_post_screening_final_oos_grants WHERE grant_id=?",
        ("post-screening-grant",),
    ).fetchone() == ("oos-operator",)
    assert predecessor.id != continuation.id


def test_technical_recovery_atomically_replays_one_mission_bound_successor(tmp_path) -> None:
    """The technical extension is a receipt-bound exception, never a limit rewrite."""
    coordinator, mission = _admitted(tmp_path, suffix="technical-recovery", screening_opt_in=True)
    _pipeline_effect_id, initial = _pending_pipeline_with_running_final_oos(
        coordinator, mission, final_oos=False, candidate_state="CANDIDATE_REJECTED"
    )
    candidate_id, campaign_id = coordinator._conn.execute(
        "SELECT d.candidate_id,b.campaign_id FROM unattended_mission_drive_bindings d "
        "JOIN unattended_mission_campaign_bindings b ON b.mission_id=d.mission_id "
        "WHERE d.mission_id=?", (mission.mission_id,)
    ).fetchone()
    candidate_public_id, campaign_public_id = coordinator._conn.execute(
        "SELECT c.candidate_id,p.campaign_id FROM candidates c JOIN campaigns p ON p.id=c.campaign_id "
        "WHERE c.id=?", (candidate_id,)
    ).fetchone()
    OperatorJobRepository(coordinator._conn).finish(
        initial.id, state="succeeded", exit_code=0, stderr="", stdout=json.dumps({
            "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
            "candidate_id": candidate_public_id, "campaign_id": campaign_public_id,
            "retry_hint": "screening-continue", "divergence_incident_id": None,
            "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
        }),
    )
    coordinator._conn.execute("DROP TRIGGER screening_decisions_owned_candidate")
    coordinator._conn.execute(
        "INSERT INTO screening_decisions(candidate_id,campaign_id,decision,actor,recorded_at_utc) "
        "VALUES(?,?, 'continue','operator','2026-01-02T00:00:00Z')", (candidate_id, campaign_id)
    )
    continuation = OperatorJobRepository(coordinator._conn).create(
        kind="drive", candidate_public_id=candidate_public_id, campaign_public_id=campaign_public_id,
        terminal_id="research_01", arguments=("fixture",), intent_sha256="a" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    MissionRepository(coordinator._conn).bind_native_continuation_drive(
        mission.mission_id, candidate_id=candidate_id, campaign_id=campaign_id,
        operator_job_id=continuation.id,
    )
    OperatorJobRepository(coordinator._conn).mark_running(
        continuation.id, pid=1, process_started_at_utc="2026-01-03T00:00:00Z",
        executable="C:/test/python.exe", fingerprint="technical-pre-dispatch",
    )
    # The real incident committed before a tester launch: its durable claim is
    # retained, but contains no receipt, Model4/OOS expenditure, or ambiguity.
    reservation = ReservationIdentity(
        candidate_id=candidate_public_id, code_sha256="a" * 64,
        requested_profile_sha256="b" * 64, terminal_id="research_01", terminal_build=1,
        dataset_sha256="c" * 64, model=4, requested_period="H1",
        requested_parameters_json="{}", requested_window_from_utc="2026-01-01T00:00:00Z",
        requested_window_to_utc="2026-01-02T00:00:00Z", attempt_nonce="d" * 32,
        campaign_id=campaign_public_id, design_sha256="e" * 64,
        campaign_profile_sha256="f" * 64, causal_authority_sha256="0" * 64,
    )
    attempt_id = ProfessionalAttemptRepository(coordinator._conn).reserve(
        candidate_id=candidate_id, stage="winner-revalidation", ordinal=1,
        shortlist_position=1, retry_ordinal=1, identity=reservation,
        dispatched_at_utc="2026-01-03T00:00:00Z",
    ).attempt_id
    ProfessionalAttemptRepository(coordinator._conn).claim_execution_durable(
        attempt_id, claim_token="c" * 64, claimed_at_utc="2026-01-03T00:00:00Z",
        operator_job_id=continuation.id, owner_name=continuation.owner_name,
    )
    ProfessionalAttemptRepository(coordinator._conn).commit(
        attempt_id,
        outcome_json=(
            '{"error":{"message":"mission execution authority is not active",'
            '"type":"ValueError"},"status":"execution_failed"}'
        ),
        verdict="INCONCLUSIVE",
        receipt=None,
        committed_at_utc="2026-01-03T00:00:01Z",
        execution_claim_token="c" * 64,
    )
    OperatorJobRepository(coordinator._conn).finish(
        continuation.id, state="failed", exit_code=1, stdout="", stderr=""
    )
    derived = coordinator.derive_native_outcome(mission.mission_id)
    assert derived.state is MissionState.NEEDS_DECISION
    assert derived.measured_outcome == "technical_execution_failure"
    # Reconciliation is a projection: the same durable failure must not append
    # a second transition or effect before its canonical recovery.
    before_replay = coordinator._conn.execute(
        "SELECT count(*) FROM unattended_mission_transitions WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    replayed = coordinator.derive_native_outcome(mission.mission_id)
    assert replayed == derived
    assert coordinator._conn.execute(
        "SELECT count(*) FROM unattended_mission_transitions WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone() == (before_replay,)
    authorization_before = MissionRepository(coordinator._conn).get(mission.mission_id).authorization_json
    expires = (datetime.now(UTC) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    first, recovery, created = coordinator.recover_technical_execution_failure(
        predecessor_job_id=continuation.id, actor="operator", idempotency_key="technical-recovery-1",
        authority_expires_at_utc=expires, owner_absent=True,
    )
    with pytest.raises(ValueError, match="technical recovery identity"):
        coordinator.recover_technical_execution_failure(
            predecessor_job_id=first.id, actor="operator", idempotency_key="technical-recovery-1",
            authority_expires_at_utc=expires, owner_absent=True,
        )
    replay, replay_recovery, replay_created = coordinator.recover_technical_execution_failure(
        predecessor_job_id=continuation.id, actor="operator", idempotency_key="technical-recovery-1",
        authority_expires_at_utc=expires, owner_absent=True,
    )

    assert created is True
    assert replay_created is False
    assert (replay.id, replay_recovery) == (first.id, recovery)
    assert MissionRepository(coordinator._conn).get(mission.mission_id).state is MissionState.ACTIVE
    assert MissionRepository(coordinator._conn).get(mission.mission_id).authorization_json == authorization_before
    assert coordinator._conn.execute(
        "SELECT count(*) FROM unattended_mission_technical_recovery_authorities"
    ).fetchone() == (1,)
    assert coordinator._conn.execute(
        "SELECT kind,logical_subject FROM unattended_mission_budget_reservations "
        "WHERE mission_id=? AND logical_subject=? ORDER BY kind", (mission.mission_id, first.id)
    ).fetchall() == [("DRIVE_ADMISSION", first.id), ("TRANSIENT_RETRY", first.id)]


def test_native_pipeline_fact_projects_exact_continuation_recovery_without_new_oos_effect(tmp_path) -> None:
    coordinator, mission = _admitted(
        tmp_path, suffix="continuation-recovery", screening_opt_in=True
    )
    _pipeline_effect_id, initial = _pending_pipeline_with_running_final_oos(
        coordinator, mission, final_oos=False, candidate_state="OPTIMIZED"
    )
    candidate_id, campaign_id = coordinator._conn.execute(
        "SELECT d.candidate_id,b.campaign_id FROM unattended_mission_drive_bindings d "
        "JOIN unattended_mission_campaign_bindings b ON b.mission_id=d.mission_id "
        "WHERE d.mission_id=?", (mission.mission_id,)
    ).fetchone()
    candidate_public_id, campaign_public_id = coordinator._conn.execute(
        "SELECT c.candidate_id,p.campaign_id FROM candidates c JOIN campaigns p ON p.id=c.campaign_id "
        "WHERE c.id=?", (candidate_id,)
    ).fetchone()
    OperatorJobRepository(coordinator._conn).finish(
        initial.id, state="succeeded", exit_code=0, stderr="", stdout=json.dumps({
            "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
            "candidate_id": candidate_public_id, "campaign_id": campaign_public_id,
            "retry_hint": "screening-continue", "divergence_incident_id": None,
            "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
        }),
    )
    coordinator._conn.execute("DROP TRIGGER screening_decisions_owned_candidate")
    coordinator._conn.execute(
        "INSERT INTO screening_decisions(candidate_id,campaign_id,decision,actor,recorded_at_utc) "
        "VALUES(?,?, 'continue','operator','2026-01-02T00:00:00Z')", (candidate_id, campaign_id)
    )
    continuation = OperatorJobRepository(coordinator._conn).create(
        kind="drive", candidate_public_id=candidate_public_id, campaign_public_id=campaign_public_id,
        terminal_id="research_01", arguments=("fixture",), intent_sha256="a" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    MissionRepository(coordinator._conn).bind_native_continuation_drive(
        mission.mission_id, candidate_id=candidate_id, campaign_id=campaign_id,
        operator_job_id=continuation.id,
    )
    refused = {
        "kind": "REFUSED", "exit_code": 5,
        "failure": "mission/job/candidate/campaign binding is not authenticated",
        "candidate_id": candidate_public_id, "campaign_id": campaign_public_id,
        "attempts": None, "oos_backtest_id": None, "final_state": None, "stopped_at": None,
    }
    OperatorJobRepository(coordinator._conn).finish(
        continuation.id, state="refused", exit_code=5, stdout=json.dumps(refused), stderr=""
    )

    successor, _recovery, created = OperatorJobRepository(coordinator._conn).recover_failed_drive(
        continuation.id, owner_absent=True
    )

    assert created is True
    coordinator._conn.execute(
        "INSERT INTO professional_stage_attempts("
        "attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,state,"
        "identity_json,dispatched_at_utc) VALUES(?,?,?,?,?,?, 'DISPATCHED',?,?)",
        ("a" * 64, candidate_id, "winner-revalidation", 1, 1, 1, "{}", "2026-01-03T00:00:00Z"),
    )
    OperatorJobRepository(coordinator._conn).mark_running(
        successor.id, pid=2, process_started_at_utc="2026-01-03T00:00:00Z",
        executable="C:/test/terminal64.exe", fingerprint="successor",
    )
    ProfessionalAttemptRepository(coordinator._conn).claim_execution_durable(
        "a" * 64, claim_token="b" * 64, claimed_at_utc="2026-01-03T00:00:00Z",
        operator_job_id=successor.id, owner_name=successor.owner_name,
    )
    assert MissionCoordinator(coordinator._conn)._native_pipeline_fact(mission.mission_id)[6] == successor.id
    assert coordinator._conn.execute(
        "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind='FINAL_OOS'",
        (mission.mission_id,),
    ).fetchone() == (0,)
    assert coordinator._conn.execute(
        "SELECT count(*) FROM professional_stage_attempts WHERE candidate_id=?", (candidate_id,)
    ).fetchone() == (1,)
    assert coordinator._conn.execute(
        "SELECT count(*) FROM operator_job_oos_bindings WHERE operator_job_id=?", (continuation.id,)
    ).fetchone() == (0,)


def test_mcp_active_nonpaused_mission_cannot_persist_screening_decision_or_grant(tmp_path) -> None:
    coordinator, mission = _admitted(
        tmp_path, suffix="mcp-nonpaused", allow_final_oos=False, screening_opt_in=True
    )
    _pipeline_effect_id, _predecessor = _pending_pipeline_with_running_final_oos(
        coordinator, mission, final_oos=False, candidate_state="OPTIMIZED"
    )
    candidate_id = coordinator._conn.execute(
        "SELECT candidate_id FROM unattended_mission_drive_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate_public_id = coordinator._conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_id,)
    ).fetchone()[0]
    definitions = {
        item.tool.name: item for item in build_research_workflow_tool_definitions(
            ResearchWorkflowContext(
                conn=coordinator._conn, now_fn=lambda: "2026-01-02T00:00:00Z"
            )
        )
    }
    decision = json.loads(definitions["record_screening_decision"].handler(None, {
        "candidate_id": candidate_public_id, "decision": "continue", "actor": "screening-operator",
    })[0].text)
    assert decision["ok"] is False
    assert coordinator._conn.execute(
        "SELECT count(*) FROM screening_decisions WHERE candidate_id=?", (candidate_id,)
    ).fetchone() == (0,)
    grant = json.loads(definitions["grant_post_screening_final_oos"].handler(None, {
        "mission_id": mission.mission_id, "candidate_id": candidate_public_id,
        "actor": "oos-operator", "idempotency_key": "mcp-nonpaused-grant",
    })[0].text)
    assert grant["ok"] is False
    assert coordinator._conn.execute(
        "SELECT count(*) FROM unattended_mission_post_screening_final_oos_grants"
    ).fetchone() == (0,)


def test_mcp_screening_continue_resumes_exact_native_pause_before_post_screening_grant(tmp_path) -> None:
    coordinator, mission = _admitted(
        tmp_path, suffix="mcp-post-grant", allow_final_oos=False, screening_opt_in=True
    )
    _pipeline_effect_id, predecessor = _pending_pipeline_with_running_final_oos(
        coordinator, mission, final_oos=False, candidate_state="OPTIMIZED"
    )
    coordinator.acknowledge_effect(mission.mission_id, "pipeline", "e" * 64)
    coordinator.advance(mission.mission_id, MissionAction.PIPELINE_ADMITTED, effect_id="pipeline")
    assert MissionCoordinator(coordinator._conn).progress(
        mission.mission_id
    ).readiness == "ready_for_pipeline_admission"
    campaign_id = coordinator._conn.execute(
        "SELECT campaign_id FROM unattended_mission_campaign_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate_id = coordinator._conn.execute(
        "SELECT candidate_id FROM unattended_mission_drive_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate_public_id = coordinator._conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_id,)
    ).fetchone()[0]
    coordinator._conn.execute("DROP TRIGGER screening_decisions_owned_candidate")
    OperatorJobRepository(coordinator._conn).finish(
        predecessor.id, state="succeeded", exit_code=0,
        stdout=json.dumps({
            "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
            "candidate_id": candidate_public_id,
            "campaign_id": coordinator._conn.execute(
                "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()[0],
            "retry_hint": "screening-continue", "divergence_incident_id": None,
            "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
        }), stderr="",
    )
    assert coordinator.derive_native_outcome(mission.mission_id).state is MissionState.NEEDS_DECISION

    definitions = {
        item.tool.name: item for item in build_research_workflow_tool_definitions(
            ResearchWorkflowContext(
                conn=coordinator._conn, now_fn=lambda: "2026-01-02T00:00:00Z"
            )
        )
    }
    decision = json.loads(definitions["record_screening_decision"].handler(None, {
        "candidate_id": candidate_public_id, "decision": "continue", "actor": "screening-operator",
    })[0].text)
    assert decision["ok"] is True, decision
    assert MissionCoordinator(coordinator._conn).progress(mission.mission_id).state is MissionState.ACTIVE

    grant = json.loads(definitions["grant_post_screening_final_oos"].handler(None, {
        "mission_id": mission.mission_id, "candidate_id": candidate_public_id,
        "actor": "oos-operator", "idempotency_key": "mcp-post-screening-grant",
    })[0].text)
    assert grant["ok"] is True and grant["outcome"] == "granted"
    assert coordinator._conn.execute(
        "SELECT mission_id,campaign_id,candidate_id,actor FROM "
        "unattended_mission_post_screening_final_oos_grants WHERE grant_id=?",
        ("mcp-post-screening-grant",),
    ).fetchone() == (mission.mission_id, campaign_id, candidate_id, "oos-operator")


def test_final_oos_reservation_serializes_without_duplicate_effect_or_binding(tmp_path) -> None:
    coordinator, mission = _admitted(tmp_path, allow_final_oos=True)
    coordinator._create(mission.mission_id)
    coordinator.dispatch_effect(
        mission.mission_id, MissionAction.AUTHOR_VERIFIED.value, "author", "a" * 64
    )
    coordinator.acknowledge_effect(mission.mission_id, "author", "b" * 64)
    coordinator.advance(mission.mission_id, MissionAction.AUTHOR_VERIFIED, effect_id="author")
    coordinator.dispatch_effect(
        mission.mission_id, MissionAction.PIPELINE_ADMITTED.value, "pipeline", "a" * 64
    )
    campaign_id = coordinator._conn.execute(
        "SELECT campaign_id FROM unattended_mission_campaign_bindings WHERE mission_id=?",
        (mission.mission_id,),
    ).fetchone()[0]
    candidate = CandidateRepository(coordinator._conn).create(
        campaign_id=campaign_id, candidate_id="mission-reservation", params_json="{}",
        generation=0, parameter_count=0, complexity_score=0.0,
        created_at_utc="2026-01-01T00:00:00Z",
    )
    job = OperatorJobRepository(coordinator._conn).create(
        kind="drive", candidate_public_id=candidate.candidate_id,
        campaign_public_id=coordinator._conn.execute(
            "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()[0],
        terminal_id="research_01", arguments=("fixture",), intent_sha256="a" * 64,
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    database = coordinator._conn.execute("PRAGMA database_list").fetchone()[2]
    coordinator._conn.close()
    barrier = Barrier(2)

    def reserve() -> None:
        conn = db.connect(database)
        try:
            barrier.wait(timeout=5)
            MissionRepository(conn).reserve_final_oos_drive(
                mission.mission_id, candidate_id=candidate.id, campaign_id=campaign_id,
                operator_job_id=job.id, effect_id=f"mission-final-oos-{job.id}",
                intent_sha256="a" * 64, now=datetime(2026, 1, 1, tzinfo=UTC),
            )
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _unused: reserve(), range(2)))
    verify = db.connect(database)
    try:
        assert verify.execute("SELECT count(*) FROM unattended_mission_effects WHERE kind='FINAL_OOS'").fetchone() == (1,)
        assert verify.execute("SELECT count(*) FROM unattended_mission_drive_bindings WHERE mission_id=?", (mission.mission_id,)).fetchone() == (1,)
    finally:
        verify.close()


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
    acknowledged = db.connect(database)
    try:
        MissionCoordinator(acknowledged, now_fn=lambda: now).acknowledge_effect(
            mission_id, "same-effect", "f" * 64
        )
    finally:
        acknowledged.close()

    def transition(coordinator, identifier):
        return MissionRepository(coordinator._conn).transition(
            identifier, MissionState.ACTIVE, "authoring_verified", None, "same-effect",
            expected_state="ACTIVE", expected_readiness="ready_to_author", expected_pending_action=None,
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
                expected_pending_action=None,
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
            "mode": "distribution-oat-v1", "criterion": {"version": "distribution-v1"},
        }
    else:
        # Sensitivity is a robustness perturbation, not an optimization axis:
        # a fixed production parameter may still be assessed around its value.
        config["optimization"] = {"axes": [], "promotion_shortlist_k": 2}
        config["sensitivity"] = {
            "perturbations": [{"name": "SignalPeriod", "step": 1, "n_steps": 2}],
            "mode": "distribution-oat-v1", "criterion": {"version": "distribution-v1"},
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
        declared_directions=(Direction.LONG,),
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


def test_mission_payload_omits_only_an_absent_risk_policy(tmp_path) -> None:
    """The frozen mission digest of a bundle without a policy must not change
    because the request model gained the optional field; a declared policy is
    part of the digest. Other null fields are kept exactly as before."""
    from rtb.api.models import MonteCarloConfigRequest
    from rtb.mission import _campaign_payload

    _, bundle = _bundle(tmp_path)
    robustness = bundle.campaign.robustness_config
    absent = MonteCarloConfigRequest.model_validate({
        key: value for key, value in robustness.monte_carlo.model_dump(exclude_unset=True).items()
        if key != "risk_policy"
    })
    bundle = replace(bundle, campaign=replace(bundle.campaign, robustness_config=(
        robustness.model_copy(update={"monte_carlo": absent})
    )))
    legacy = _campaign_payload(bundle.campaign)["robustness_config"]["monte_carlo"]
    assert "risk_policy" not in legacy
    # The shared fixture declares a TEST-ONLY cost stress (T3c), so only the
    # removed risk policy is absent here.
    assert legacy == {
        key: value
        for key, value in bundle.campaign.robustness_config.monte_carlo.model_dump(
            mode="json"
        ).items()
        if key != "risk_policy"
    }
    policy = {
        "version": 1, "max_drawdown_pct": 12.5, "drawdown_percentile": 80,
        "min_profit_p10_pct": 1.0, "ruin_enabled": False,
        "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
    }
    robustness = bundle.campaign.robustness_config.model_copy(update={
        "monte_carlo": MonteCarloConfigRequest(risk_policy=policy)})
    declared = replace(bundle.campaign, robustness_config=robustness)
    assert _campaign_payload(declared)["robustness_config"]["monte_carlo"]["risk_policy"] == policy


def test_an_authorized_legacy_mission_bundle_still_replays_after_t2b(tmp_path, monkeypatch) -> None:
    """A bundle authorized before T2b (no declared policy) keeps its idempotent
    replay: the new preview conflict applies only to digests never authorized."""
    from rtb.api.models import MonteCarloConfigRequest

    database, bundle = _bundle(tmp_path)
    robustness = bundle.campaign.robustness_config
    legacy_monte_carlo = MonteCarloConfigRequest.model_validate({
        key: value for key, value in robustness.monte_carlo.model_dump(exclude_unset=True).items()
        if key != "risk_policy"
    })
    legacy = replace(bundle, campaign=replace(
        bundle.campaign,
        robustness_config=robustness.model_copy(update={"monte_carlo": legacy_monte_carlo}),
    ))
    conn = db.connect(database)
    coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
    authorization = None
    with monkeypatch.context() as patch:
        # Reproduces the pre-T2b authorization of this exact legacy bundle.
        patch.setattr("rtb.campaign_creation.require_declared_risk_policy",
                      lambda *args, **kwargs: None, raising=False)
        patch.setattr("rtb.mission._risk_policy_conflict", lambda *args, **kwargs: None,
                      raising=False)
        preview = coordinator.preview_bundle(legacy)
        authorization = MissionAuthorization(
            mission_digest=preview.digest, expires_at_utc="2099-01-01T00:00:00Z")
        mission, campaign, request = coordinator.admit_bundle(legacy, preview, authorization)
    replay_preview = coordinator.preview_bundle(legacy)
    assert replay_preview.conflicts == ()
    assert replay_preview.digest == preview.digest
    replayed = coordinator.admit_bundle(legacy, replay_preview, authorization)
    assert replayed[0].mission_id == mission.mission_id
    assert replayed[1].id == campaign.id
    assert conn.execute("SELECT count(*) FROM campaigns").fetchone()[0] == 1
    conn.close()
