from __future__ import annotations

import multiprocessing
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import rtb.orchestrator.autonomous as autonomous
from rtb.flow.deps import GenerationLimits
from rtb.flow.generation import (
    DEFAULT_KERNEL_ROOT,
    GenerationOutcomeKind,
    GenerationResult,
    GenerationStage,
)
from rtb.flow.models import (
    AcceptanceExample,
    Direction,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.orchestrator.errors import HandoffConflictError, InputBindingError
from rtb.orchestrator.handoff import claim_handoff, handoff_claim_path
from rtb.orchestrator.models import (
    AutonomousDeps,
    AutonomousOutcomeKind,
    AutonomousRequest,
    CandidateDriveInput,
    OutcomeKind,
    PipelineOutcome,
    RetryPolicy,
)
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.errors import GuardRefusal
from rtb.tester.guard import ApprovedTarget


def _crash_while_holding_claim(database: str, ready: multiprocessing.Event) -> None:
    conn = sqlite3.connect(database)
    with claim_handoff(conn, design_id="design-crash", owner="child"):
        ready.set()
        os._exit(0)


def _file_connection(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "rtb.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE marker (id INTEGER PRIMARY KEY)")
    conn.commit()
    return conn


def test_claim_path_is_hash_named_and_contained(tmp_path: Path) -> None:
    conn = _file_connection(tmp_path)
    claim = handoff_claim_path(conn, "../../design-visible-name")

    assert claim.parent == (tmp_path / ".rtb-handoff").resolve()
    assert claim.name.endswith(".claim")
    assert "design-visible-name" not in claim.name
    assert len(claim.stem) == 64


def test_second_owner_is_refused_while_first_holds_claim(tmp_path: Path) -> None:
    conn = _file_connection(tmp_path)
    other = sqlite3.connect(tmp_path / "rtb.sqlite3")

    with claim_handoff(conn, design_id="design-race", owner="first"):
        with pytest.raises(HandoffConflictError, match="another autonomous invocation"):
            with claim_handoff(other, design_id="design-race", owner="second"):
                pytest.fail("contending owner entered the protected handoff")


def test_os_releases_claim_when_owner_process_crashes(tmp_path: Path) -> None:
    database = tmp_path / "rtb.sqlite3"
    sqlite3.connect(database).close()
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    process = context.Process(
        target=_crash_while_holding_claim, args=(str(database), ready)
    )
    process.start()
    assert ready.wait(timeout=10)
    process.join(timeout=10)
    assert process.exitcode == 0

    conn = sqlite3.connect(database)
    with claim_handoff(conn, design_id="design-crash", owner="parent"):
        pass


class _FakeDesignRepository:
    record: SimpleNamespace | None = None

    def __init__(self, _conn: sqlite3.Connection) -> None:
        pass

    def get(self, _design_id: str) -> SimpleNamespace | None:
        return self.record


def _request(tmp_path: Path) -> AutonomousRequest:
    drive = CandidateDriveInput(
        approved=object(),
        campaign=SimpleNamespace(id=1, campaign_id="campaign-autonomous"),
        candidate=None,
        design_id="design-autonomous",
        strategy_id="strategy-autonomous",
        workspace_root=tmp_path / "workspace",
        symbol="EURUSD",
        period="M15",
        configs=object(),  # type: ignore[arg-type]
        deps=object(),  # type: ignore[arg-type]
        now_fn=lambda: "2026-08-11T00:00:00Z",
        tick_pin_terminal_dir=tmp_path / "terminal",
        retry_policy=RetryPolicy(max_attempts=1),
        oos_spend_confirmed=True,
    )
    return AutonomousRequest(
        design=_runtime_design(),
        design_id="design-autonomous",
        campaign_id=1,
        campaign_public_id="campaign-autonomous",
        candidate_id="candidate-autonomous",
        generation_limits=object(),
        workspace_root=tmp_path / "workspace",
        kernel_root=tmp_path / "kernel",
        usage_fn=lambda *_args: object(),
        drive_input=drive,
    )


def _deps() -> AutonomousDeps:
    return AutonomousDeps(
        generation=object(),
        verification=object(),
        now_fn=lambda: "2026-08-11T00:00:00Z",
        claim_owner="pytest",
    )


_LIMITS = {
    "max_candidates": 10,
    "max_generations": 10,
    "max_optimization_passes": 10,
    "max_campaign_runtime_seconds": 10_000,
    "max_parameter_count": 10,
    "max_strategy_complexity_score": 10.0,
}


def _runtime_design() -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="strategy-autonomous",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # This isolated plumbing fixture explicitly supports both entry sides;
        # fake generation/drive dependencies do not interpret the signal.
        declared_directions=(Direction.LONG, Direction.SHORT),
        behavior="A deterministic long-or-short autonomous-service fixture.",
        signals=SignalSpec(
            entry_description="long or short fixture entry", exit_description="fixture exit"
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1
        ),
        required_capabilities=(),
        parameters=(),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="fixture",
                given="long or short fixture signal",
                expect="long or short fixture entry",
            ),
        ),
    )


def _runtime_request(tmp_path: Path, campaign: object) -> AutonomousRequest:
    drive = CandidateDriveInput(
        approved=object(),  # type: ignore[arg-type]
        campaign=campaign,  # type: ignore[arg-type]
        candidate=None,
        design_id="design-autonomous-runtime",
        strategy_id="strategy-autonomous",
        workspace_root=tmp_path / "workspace",
        symbol="EURUSD",
        period="M15",
        configs=object(),  # type: ignore[arg-type]
        deps=object(),  # type: ignore[arg-type]
        now_fn=lambda: "2026-08-11T00:00:00Z",
        tick_pin_terminal_dir=tmp_path / "terminal",
        retry_policy=RetryPolicy(max_attempts=1),
        oos_spend_confirmed=True,
    )
    return AutonomousRequest(
        design=_runtime_design(),
        design_id="design-autonomous-runtime",
        campaign_id=campaign.id,  # type: ignore[attr-defined]
        campaign_public_id=campaign.campaign_id,  # type: ignore[attr-defined]
        candidate_id="candidate-autonomous-runtime",
        generation_limits=GenerationLimits(
            max_code_attempts=1,
            max_compile_repairs=0,
            max_static_repairs=0,
            max_smoke_repairs=0,
            max_semantic_repairs=0,
        ),
        workspace_root=tmp_path / "workspace",
        kernel_root=DEFAULT_KERNEL_ROOT,
        usage_fn=lambda *_args: object(),
        drive_input=drive,
    )


def _runtime_database(path: Path) -> tuple[sqlite3.Connection, object]:
    conn = db.connect(path)
    campaign = CampaignRepository(conn).create(
        campaign_id="campaign-autonomous-runtime",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    return conn, campaign


def _generated_result(tmp_path: Path) -> GenerationResult:
    project = tmp_path / "workspace" / "design-autonomous-runtime"
    project.mkdir(parents=True, exist_ok=True)
    return GenerationResult(
        kind=GenerationOutcomeKind.GENERATED,
        project_dir=project,
        attempts=1,
        repairs={},
        ex5_path=project / "Experts" / "strategy-autonomous.ex5",
        failed_stage=None,
        feedback_history=(),
    )


def _mint_runtime_candidate(workspace: object, *_args: object, **_kwargs: object) -> dict:
    conn = workspace.conn  # type: ignore[attr-defined]
    candidate = CandidateRepository(conn).create(
        campaign_id=1,
        candidate_id="candidate-autonomous-runtime",
        params_json="{}",
        generation=1,
        parameter_count=0,
        complexity_score=0.0,
        created_at_utc="2026-08-11T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,))
    conn.commit()
    StrategyDesignRepository(conn).finalize_generated(
        design_id="design-autonomous-runtime",
        candidate_id=candidate.id,
        code_sha256="a" * 64,
        finalized_at_utc="2026-08-11T00:00:00Z",
    )
    return {"status": "minted"}


def test_generation_exhaustion_is_persisted_without_mint_or_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = _file_connection(tmp_path)
    _FakeDesignRepository.record = None
    calls: list[str] = []

    def register(*_args: object, **_kwargs: object) -> None:
        calls.append("register")
        _FakeDesignRepository.record = SimpleNamespace(
            status="DRAFTED", design_json="{}", candidate_id=None, campaign_id=1
        )

    result = GenerationResult(
        kind=GenerationOutcomeKind.GENERATION_FAILED,
        project_dir=tmp_path,
        attempts=2,
        repairs={},
        ex5_path=None,
        failed_stage=GenerationStage.STATIC,
        feedback_history=(),
    )

    monkeypatch.setattr(autonomous, "StrategyDesignRepository", _FakeDesignRepository)
    monkeypatch.setattr(autonomous, "register_strategy_design", register)
    monkeypatch.setattr(
        autonomous.StrategyDesign,
        "model_validate_json",
        lambda _payload: object(),
    )
    monkeypatch.setattr(autonomous, "run_generation_loop", lambda *_a, **_k: result)

    def persist_failure(*_args: object, **_kwargs: object) -> SimpleNamespace:
        calls.append("failure")
        return SimpleNamespace(status="GENERATION_FAILED")

    monkeypatch.setattr(autonomous, "record_generation_failure", persist_failure)
    monkeypatch.setattr(
        autonomous, "freeze_and_mint", lambda *_a, **_k: pytest.fail("mint called")
    )
    monkeypatch.setattr(
        autonomous, "drive_candidate", lambda *_a, **_k: pytest.fail("driver called")
    )

    outcome = autonomous.run_autonomous_design_pipeline(conn, _request(tmp_path), _deps())

    assert outcome.kind is AutonomousOutcomeKind.GENERATION_FAILED
    assert outcome.generation_attempts == 2
    assert calls == ["register", "failure"]


def test_generated_resume_skips_generation_and_mint_and_dispatches_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = _file_connection(tmp_path)
    design = _runtime_design()
    request = replace(_request(tmp_path), design=design)
    request = replace(
        request,
        drive_input=replace(
            request.drive_input,
            strategy_id=design.strategy_id,
            symbol=design.market.symbol,
            period=design.market.timeframe,
        ),
    )
    record = SimpleNamespace(
        status="GENERATED", design_json=design.model_dump_json(), candidate_id=7,
        campaign_id=1,
    )
    candidate = SimpleNamespace(
        candidate_id="candidate-autonomous", state="GENERATED", code_sha256="a" * 64,
        campaign_id=1,
    )
    _FakeDesignRepository.record = record
    calls: list[str] = []

    monkeypatch.setattr(autonomous, "StrategyDesignRepository", _FakeDesignRepository)
    monkeypatch.setattr(autonomous, "_fresh_candidate", lambda *_a: candidate)
    monkeypatch.setattr(
        autonomous, "run_generation_loop", lambda *_a, **_k: pytest.fail("generation called")
    )
    monkeypatch.setattr(
        autonomous, "freeze_and_mint", lambda *_a, **_k: pytest.fail("mint called")
    )

    def drive(_conn: sqlite3.Connection, drive_input: CandidateDriveInput):
        calls.append(drive_input.candidate.candidate_id)
        return (
            PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO"),
            object(),
        )

    monkeypatch.setattr(autonomous, "drive_candidate", drive)

    outcome = autonomous.run_autonomous_design_pipeline(conn, request, _deps())

    assert outcome.kind is AutonomousOutcomeKind.APPROVED
    assert calls == ["candidate-autonomous"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("design_id", "foreign-design"),
        ("strategy_id", "foreign-strategy"),
        ("workspace_root", Path("foreign-workspace")),
        ("symbol", "USDJPY"),
        ("period", "H1"),
        ("campaign", SimpleNamespace(id=2, campaign_id="foreign-campaign")),
    ],
)
def test_mismatched_drive_identity_is_refused_before_registration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: object,
) -> None:
    conn = _file_connection(tmp_path)
    _FakeDesignRepository.record = None
    request = _request(tmp_path)
    request = replace(request, drive_input=replace(request.drive_input, **{field: value}))
    monkeypatch.setattr(autonomous, "StrategyDesignRepository", _FakeDesignRepository)
    monkeypatch.setattr(
        autonomous,
        "register_strategy_design",
        lambda *_a, **_k: pytest.fail("mismatched input mutated registration"),
    )

    with pytest.raises(InputBindingError, match=field):
        autonomous.run_autonomous_design_pipeline(conn, request, _deps())


def test_contention_returns_typed_conflict_without_running_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = _file_connection(tmp_path)
    _FakeDesignRepository.record = None

    @contextmanager
    def conflict(*_args: object, **_kwargs: object):
        raise HandoffConflictError("owned")
        yield

    monkeypatch.setattr(autonomous, "claim_handoff", conflict)
    monkeypatch.setattr(autonomous, "StrategyDesignRepository", _FakeDesignRepository)
    monkeypatch.setattr(
        autonomous, "register_strategy_design", lambda *_a, **_k: pytest.fail("registered")
    )

    outcome = autonomous.run_autonomous_design_pipeline(conn, _request(tmp_path), _deps())

    assert outcome.kind is AutonomousOutcomeKind.CONFLICT
    assert outcome.final_state == "ABSENT"


def test_fresh_absent_design_runs_registration_generation_mint_and_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn, campaign = _runtime_database(tmp_path / "runtime.sqlite3")
    request = _runtime_request(tmp_path, campaign)
    calls: list[str] = []

    def generate(*_args: object, **kwargs: object) -> GenerationResult:
        assert kwargs["workspace_id"] == request.design_id
        calls.append("generate")
        return _generated_result(tmp_path)

    monkeypatch.setattr(autonomous, "run_generation_loop", generate)
    monkeypatch.setattr(
        autonomous,
        "verify_compile",
        lambda *_args, **_kwargs: calls.append("verify") or {"status": "ok", "ok": True},
    )

    def mint(*args: object, **kwargs: object) -> dict:
        calls.append("mint")
        return _mint_runtime_candidate(*args, **kwargs)

    monkeypatch.setattr(autonomous, "freeze_and_mint", mint)

    def drive(_conn: sqlite3.Connection, drive_input: CandidateDriveInput):
        calls.append("drive")
        assert drive_input.candidate.candidate_id == request.candidate_id
        return (
            PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO"),
            object(),
        )

    monkeypatch.setattr(autonomous, "drive_candidate", drive)

    outcome = autonomous.run_autonomous_design_pipeline(conn, request, _deps())

    record = StrategyDesignRepository(conn).get(request.design_id)
    assert outcome.kind is AutonomousOutcomeKind.APPROVED
    assert outcome.final_state == "APPROVED_FOR_DEMO"
    assert record is not None and record.status == "GENERATED"
    assert CandidateRepository(conn).count_candidates_for_campaign(campaign.id) == 1
    assert calls == ["generate", "verify", "mint", "drive"]


def test_infrastructure_and_audit_boundaries_refuse_before_mint_or_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn, campaign = _runtime_database(tmp_path / "failure.sqlite3")
    request = _runtime_request(tmp_path, campaign)
    effects: list[str] = []

    monkeypatch.setattr(
        autonomous,
        "run_generation_loop",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("generator offline")),
    )
    monkeypatch.setattr(
        autonomous,
        "freeze_and_mint",
        lambda *_args, **_kwargs: effects.append("mint"),
    )
    monkeypatch.setattr(
        autonomous,
        "drive_candidate",
        lambda *_args, **_kwargs: effects.append("drive"),
    )

    with pytest.raises(RuntimeError, match="generator offline"):
        autonomous.run_autonomous_design_pipeline(conn, request, _deps())

    record = StrategyDesignRepository(conn).get(request.design_id)
    assert record is not None and record.status == "DRAFTED"
    assert CandidateRepository(conn).count_candidates_for_campaign(campaign.id) == 0
    assert effects == []

    audit = TerminalConfig(
        id="audit", path="C:/MT5/Audit/terminal64.exe", mode=Mode.AUDIT_READONLY,
        installed=False,
    )
    with pytest.raises(GuardRefusal, match="audit_readonly"):
        ApprovedTarget(audit, research_prefix="C:/MT5/Research-")
    assert CandidateRepository(conn).count_candidates_for_campaign(campaign.id) == 0


def test_workspace_artifacts_without_committed_mint_rerun_authoritative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn, campaign = _runtime_database(tmp_path / "restart.sqlite3")
    request = _runtime_request(tmp_path, campaign)
    calls: list[str] = []
    generated = _generated_result(tmp_path)
    artifact = generated.project_dir / "Experts" / "strategy-autonomous.ex5"
    artifact.parent.mkdir(parents=True, exist_ok=True)

    def generate(*_args: object, **_kwargs: object) -> GenerationResult:
        calls.append("generate")
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(b"workspace-only")
        return generated

    monkeypatch.setattr(autonomous, "run_generation_loop", generate)
    monkeypatch.setattr(
        autonomous,
        "verify_compile",
        lambda *_args, **_kwargs: {"status": "ok", "ok": True},
    )
    monkeypatch.setattr(
        autonomous,
        "freeze_and_mint",
        lambda *_args, **_kwargs: calls.append("mint-refused") or {"status": "refused"},
    )
    monkeypatch.setattr(
        autonomous,
        "drive_candidate",
        lambda *_args, **_kwargs: pytest.fail("workspace artifacts were dispatched"),
    )

    first = autonomous.run_autonomous_design_pipeline(conn, request, _deps())

    record = StrategyDesignRepository(conn).get(request.design_id)
    assert first.kind is AutonomousOutcomeKind.INCONCLUSIVE
    assert record is not None and record.status == "DRAFTED"
    assert artifact.is_file()
    assert CandidateRepository(conn).count_candidates_for_campaign(campaign.id) == 0

    monkeypatch.setattr(autonomous, "freeze_and_mint", _mint_runtime_candidate)
    monkeypatch.setattr(
        autonomous,
        "drive_candidate",
        lambda *_args, **_kwargs: (
            PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO"),
            object(),
        ),
    )
    second = autonomous.run_autonomous_design_pipeline(conn, request, _deps())

    assert second.kind is AutonomousOutcomeKind.APPROVED
    assert calls == ["generate", "mint-refused", "generate"]
    assert CandidateRepository(conn).count_candidates_for_campaign(campaign.id) == 1


def test_divergent_candidate_ids_for_one_design_mint_and_dispatch_exactly_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "race.sqlite3"
    setup_conn, campaign = _runtime_database(database)
    request = _runtime_request(tmp_path, campaign)
    setup_conn.close()
    generation_entered = threading.Event()
    release_generation = threading.Event()
    dispatches: list[str] = []

    def generate(*_args: object, **_kwargs: object) -> GenerationResult:
        generation_entered.set()
        assert release_generation.wait(timeout=10)
        return _generated_result(tmp_path)

    monkeypatch.setattr(autonomous, "run_generation_loop", generate)
    monkeypatch.setattr(
        autonomous, "verify_compile", lambda *_a, **_k: {"status": "ok", "ok": True}
    )
    monkeypatch.setattr(autonomous, "freeze_and_mint", _mint_runtime_candidate)

    def drive(_conn: sqlite3.Connection, drive_input: CandidateDriveInput):
        dispatches.append(drive_input.candidate.candidate_id)
        return (
            PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO"),
            object(),
        )

    monkeypatch.setattr(autonomous, "drive_candidate", drive)

    def run(owner: str, owned_request: AutonomousRequest):
        conn = db.connect(database)
        try:
            return autonomous.run_autonomous_design_pipeline(
                conn,
                owned_request,
                AutonomousDeps(
                    generation=object(),  # type: ignore[arg-type]
                    verification=object(),  # type: ignore[arg-type]
                    now_fn=lambda: "2026-08-11T00:00:00Z",
                    claim_owner=owner,
                ),
            )
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner = pool.submit(run, "winner", request)
        assert generation_entered.wait(timeout=10)
        loser = pool.submit(
            run, "loser", replace(request, candidate_id="different-proposed-candidate")
        )
        loser_outcome = loser.result(timeout=10)
        release_generation.set()
        winner_outcome = winner.result(timeout=10)

    check = db.connect(database)
    assert winner_outcome.kind is AutonomousOutcomeKind.APPROVED
    assert loser_outcome.kind is AutonomousOutcomeKind.CONFLICT
    assert CandidateRepository(check).count_candidates_for_campaign(campaign.id) == 1
    assert dispatches == [request.candidate_id]
