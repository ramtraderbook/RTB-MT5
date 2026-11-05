"""Contract tests for the one-session research workflow."""

import json
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

import rtb.mcp.research_workflow as research_workflow
import rtb.mcp.session as session_module
from rtb.api.routes.jobs import _intent_sha256
from rtb.campaign.states import (
    CANDIDATE_TERMINAL_STATES,
    CANDIDATE_TRANSITIONS,
    CandidateState,
    candidate_states_requiring_oos_confirmation,
)
from rtb.campaign_creation import require_past_only_oos
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.research_workflow import (
    ResearchWorkflowContext,
    build_research_workflow_tool_definitions,
)
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.session import (
    LiveResearchSessionRef,
    ResearchBindingValues,
    ResearchSessionInfrastructure,
    build_live_research_session,
    persist_then_publish,
)
from rtb.operator_jobs.projections import operator_job_progress_projection
from rtb.operator_jobs.supervisor import _validate
from rtb.orchestrator import __main__ as orchestrator_main
from rtb.orchestrator.driver import run_candidate_pipeline
from rtb.orchestrator.models import CandidateDriveInput, OutcomeKind, PipelineOutcome, RetryPolicy
from rtb.orchestrator.service import drive_candidate as service_drive_candidate
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.screening import ScreeningRepository


def test_research_workflow_and_admission_import_without_fastapi() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import rtb.mcp.research_workflow; "
            "import rtb.operator_jobs.admission; "
            "assert 'fastapi' not in sys.modules",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_progress_projection_uses_only_persisted_select_data() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE operator_jobs (
            id TEXT PRIMARY KEY, kind TEXT, state TEXT, campaign_public_id TEXT,
            candidate_public_id TEXT, created_at_utc TEXT, finished_at_utc TEXT,
            exit_code INTEGER
        );
        CREATE TABLE operator_job_progress (
            job_id TEXT, sequence INTEGER, phase TEXT, completed_units INTEGER,
            total_units INTEGER, unit TEXT, recorded_at_utc TEXT
        );
        INSERT INTO operator_jobs VALUES
          ('job-1', 'drive', 'running', 'campaign-1', 'candidate-1', 'now', NULL, NULL);
        INSERT INTO operator_job_progress VALUES
          ('job-1', 1, 'model1', 2, 4, 'runs', 'then');
        """
    )
    writes: list[int] = []

    def authorizer(action: int, *_args: object) -> int:
        writes.append(action)
        return sqlite3.SQLITE_DENY if action in {
            sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
            sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA,
        } else sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    assert operator_job_progress_projection(conn, "job-1") == {
        "job_id": "job-1", "kind": "drive", "state": "running",
        "campaign_public_id": "campaign-1", "candidate_public_id": "candidate-1",
        "created_at_utc": "now", "finished_at_utc": None, "exit_code": None,
        "phase": "model1", "completed_units": 2, "total_units": 4,
        "unit": "runs", "recorded_at_utc": "then",
            "outcome": {
                "execution": "active", "research": "unknown", "stage": None,
                "reason": "oos_binding_unavailable_legacy_schema", "evaluation_identity": None,
            },
    }
    assert not set(writes) & {
        sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
        sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA,
    }


def test_research_workflow_exposes_only_drive_and_select_only_progress() -> None:
    names = {item.tool.name for item in build_research_workflow_tool_definitions(None)}
    assert {"drive_candidate", "get_operator_job_progress"} <= names


def test_research_workflow_exposes_persisted_screening_review_and_human_decision_tools() -> None:
    definitions = {
        item.tool.name: item.tool for item in build_research_workflow_tool_definitions(None)
    }

    assert {
        "get_screening_review", "record_screening_decision", "grant_post_screening_final_oos",
    } <= definitions.keys()
    grant = definitions["grant_post_screening_final_oos"]
    assert grant.inputSchema["required"] == [
        "mission_id", "candidate_id", "actor", "idempotency_key",
    ]
    assert "immutable original mission authority" in grant.description
    decision = definitions["record_screening_decision"]
    assert decision.inputSchema["required"] == ["candidate_id", "decision", "actor"]
    assert "HUMAN operator" in decision.description
    assert "never be invented, inferred, or substituted" in decision.description


def test_screening_review_is_an_additive_persisted_projection_and_decision_is_write_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate = SimpleNamespace(id=7, campaign_id=3, candidate_id="candidate-7")
    campaign = SimpleNamespace(id=3)
    document = {"candidate_id": "candidate-7", "screening_review": {"report_links": []}}
    decision = SimpleNamespace(decision="continue", actor="human-operator", recorded_at_utc="now")
    existing: list[object] = []
    calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        research_workflow,
        "CandidateRepository",
        lambda _conn: SimpleNamespace(get=lambda _candidate_id: candidate),
    )
    monkeypatch.setattr(
        research_workflow,
        "CampaignRepository",
        lambda _conn: SimpleNamespace(get_by_row_id=lambda _campaign_id: campaign),
    )
    monkeypatch.setattr(
        research_workflow,
        "screening_review_document",
        lambda _conn, actual_candidate, actual_campaign, base_url: (
            document
            if (actual_candidate is candidate and actual_campaign is campaign and base_url == "http://127.0.0.1:8010")
            else pytest.fail("review did not use persisted candidate/campaign authority")
        ),
    )

    class Repository:
        def __init__(self, _conn: object) -> None:
            pass

        def get(self, _candidate_id: int) -> object | None:
            return existing[0] if existing else None

        def record(self, **kwargs: object) -> object:
            calls.append(kwargs)
            existing.append(decision)
            return decision

    class Coordinator:
        def __init__(self, _conn: object) -> None:
            pass

        def record_screening_decision(self, **kwargs: object) -> object:
            if existing:
                raise ValueError("screening decision is immutable")
            calls.append(kwargs)
            existing.append(decision)
            return decision

    monkeypatch.setattr(research_workflow, "MissionCoordinator", Coordinator)
    context = ResearchWorkflowContext(conn=object(), now_fn=lambda: "now")  # type: ignore[arg-type]
    definitions = {
        item.tool.name: item for item in build_research_workflow_tool_definitions(context)
    }

    for invalid in (
        {"candidate_id": "candidate-7", "decision": "continue", "actor": ""},
        {"candidate_id": "candidate-7", "decision": "continue"},
        {"candidate_id": "candidate-7", "decision": "invent", "actor": "human-operator"},
    ):
        rejected = _payload(definitions["record_screening_decision"].handler(None, invalid))
        assert rejected["ok"] is False
        assert calls == []

    review = _payload(
        definitions["get_screening_review"].handler(None, {"candidate_id": "candidate-7"})
    )
    assert review == {
        "candidate_id": "candidate-7",
        "screening_review": {"report_links": []},
        "report_index_url": "http://127.0.0.1:8010/reports/index.html",
        "ok": True,
    }
    # The MCP-only URL must not mutate the shared CLI document or its report links.
    assert document == {
        "candidate_id": "candidate-7", "screening_review": {"report_links": []},
    }
    recorded = _payload(definitions["record_screening_decision"].handler(None, {
        "candidate_id": "candidate-7", "decision": "continue", "actor": "human-operator",
    }))
    assert recorded["ok"] is True
    assert calls == [{
        "candidate_id": 7, "campaign_id": 3, "decision": "continue",
        "actor": "human-operator", "recorded_at_utc": "now",
    }]
    for later in (
        {"candidate_id": "candidate-7", "decision": "continue", "actor": "human-operator"},
        {"candidate_id": "candidate-7", "decision": "reject", "actor": "other-human"},
    ):
        repeated = _payload(definitions["record_screening_decision"].handler(None, later))
        assert repeated["ok"] is False
        assert "immutable" in repeated["message"]
    assert calls == [{
        "candidate_id": 7, "campaign_id": 3, "decision": "continue",
        "actor": "human-operator", "recorded_at_utc": "now",
    }]
    drive = next(item.tool for item in build_research_workflow_tool_definitions(None)
                 if item.tool.name == "drive_candidate")
    assert drive.inputSchema["required"] == ["candidate_id", "terminal_id", "profile", "oos_spend_confirmed"]  # noqa: E501
    assert "HUMAN operator" in drive.description
    assert "never be inferred" in drive.description


def test_screening_repository_refuses_opt_out_and_cross_campaign_decisions() -> None:
    """Repository authority rejects invalid decisions before any audit row is inserted."""
    conn = db.connect(":memory:")
    limits = {
        "max_candidates": 10,
        "max_generations": 10,
        "max_optimization_passes": 10,
        "max_campaign_runtime_seconds": 10_000,
        "max_parameter_count": 100,
        "max_strategy_complexity_score": 100.0,
    }

    def create_campaign(campaign_id: str, *, screening_opt_in: bool):
        return CampaignRepository(conn).create(
            campaign_id=campaign_id,
            spec_json="{}",
            limits=limits,
            train_start_utc="2024-01-01T00:00:00Z",
            train_end_utc="2024-02-01T00:00:00Z",
            validation_start_utc="2024-02-01T00:00:00Z",
            validation_end_utc="2024-03-01T00:00:00Z",
            oos_start_utc="2024-03-01T00:00:00Z",
            oos_end_utc="2024-04-01T00:00:00Z",
            created_at_utc="2024-01-01T00:00:00Z",
            screening_opt_in=screening_opt_in,
            execution_fidelity=ExecutionFidelityPolicy(),
        )

    opted_out = create_campaign("opted-out", screening_opt_in=False)
    opted_in = create_campaign("opted-in", screening_opt_in=True)
    opted_out_candidate = CandidateRepository(conn).create(
        campaign_id=opted_out.id,
        candidate_id="opted-out-candidate",
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2024-01-02T00:00:00Z",
    )
    repository = ScreeningRepository(conn)

    with pytest.raises(ValueError, match="did not opt into"):
        repository.record(
            candidate_id=opted_out_candidate.id,
            campaign_id=opted_out.id,
            decision="continue",
            actor="human-operator",
            recorded_at_utc="2024-01-03T00:00:00Z",
        )
    with pytest.raises(ValueError, match="does not belong"):
        repository.record(
            candidate_id=opted_out_candidate.id,
            campaign_id=opted_in.id,
            decision="continue",
            actor="human-operator",
            recorded_at_utc="2024-01-03T00:00:00Z",
        )

    assert conn.execute("SELECT COUNT(*) FROM screening_decisions").fetchone()[0] == 0
    conn.close()


def test_live_session_reference_publishes_only_complete_frozen_binding_values() -> None:
    first = ResearchBindingValues(
        campaign_id="campaign-a",
        symbol="EURUSD",
        period="M15",
        from_date="2024-01-01",
        to_date="2024-01-31",
        min_trades=30,
        staging_root="C:/staging-a",
    )
    second = ResearchBindingValues(
        campaign_id="campaign-b",
        symbol="GBPUSD",
        period="H1",
        from_date="2024-02-01",
        to_date="2024-02-29",
        min_trades=40,
        staging_root="C:/staging-b",
    )
    reference = LiveResearchSessionRef(first)  # type: ignore[arg-type]

    assert reference.current() is first
    reference.publish(second)  # type: ignore[arg-type]
    assert reference.current() is second
    with pytest.raises(AttributeError):
        second.symbol = "mixed"  # type: ignore[misc]


def test_persist_then_publish_leaves_old_reference_until_binding_is_written(tmp_path: Path) -> None:
    old = ResearchBindingValues(
        "campaign-a", "EURUSD", "M15", "2024-01-01", "2024-01-31", 30, "C:/a"
    )
    candidate = ResearchBindingValues(
        "campaign-b", "GBPUSD", "H1", "2024-02-01", "2024-02-29", 40, "C:/b"
    )
    reference = LiveResearchSessionRef(old)
    binding_path = tmp_path / "active-research.json"

    persist_then_publish(reference, binding_path, candidate)

    assert reference.current() is candidate
    assert json.loads(binding_path.read_text(encoding="utf-8"))["campaign_id"] == "campaign-b"


def test_bind_campaign_persists_before_publishing_the_complete_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_values = ResearchBindingValues(
        "campaign-a", "EURUSD", "M15", "2024-01-01", "2024-01-31", 30, "C:/a"
    )
    new_values = ResearchBindingValues(
        "campaign-b", "GBPUSD", "H1", "2024-02-01", "2024-02-28", 40, "C:/b"
    )
    old = SimpleNamespace(values=old_values, binding=SimpleNamespace(public_id="campaign-a"))
    candidate = SimpleNamespace(values=new_values, binding=SimpleNamespace(public_id="campaign-b"))
    reference = LiveResearchSessionRef(old)
    binding_path = tmp_path / "active-research.json"
    requested = SimpleNamespace(campaign_id="campaign-b")

    monkeypatch.setattr(research_workflow, "CampaignRepository", lambda _conn: SimpleNamespace(get=lambda _id: requested))  # noqa: E501
    monkeypatch.setattr(
        research_workflow, "build_live_research_session",
        lambda _infrastructure, campaign, *, min_trades, staging_root: (
            candidate
            if (campaign is requested and min_trades == 30 and staging_root == "C:/a")
            else pytest.fail("bind did not preserve current minimum-trade/staging values")
        ),
    )
    context = ResearchWorkflowContext(
        conn=object(),  # type: ignore[arg-type]
        now_fn=lambda: "2026-08-14T00:00:00Z",
        live_session=reference,
        session_infrastructure=object(),  # type: ignore[arg-type]
        binding_path=binding_path,
    )

    definition = next(
        item for item in build_research_workflow_tool_definitions(context) if item.tool.name == "bind_campaign"  # noqa: E501
    )
    payload = json.loads(definition.handler(None, {"campaign_id": "campaign-b"})[0].text)

    assert payload["ok"] is True
    assert payload["campaign_id"] == "campaign-b"
    assert json.loads(binding_path.read_text(encoding="utf-8"))["campaign_id"] == "campaign-b"
    assert reference.current() is candidate


@pytest.mark.parametrize("fault", ["database is locked", "disk I/O error", "no such table"])
@pytest.mark.parametrize("rebind", [False, True])
def test_pending_projection_fault_prevents_initial_and_rebind_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str, rebind: bool,
) -> None:
    campaign = SimpleNamespace(
        id=42, campaign_id="campaign-b", spec_json="{}",
        train_start_utc="2024-01-01T00:00:00Z", train_end_utc="2024-01-31T00:00:00Z",
        oos_start_utc="2024-02-01T00:00:00Z",
    )
    monkeypatch.setattr(session_module, "binding_for_campaign", lambda **kwargs: {
        "campaign_id": "campaign-b", "symbol": "EURUSD", "period": "H1",
        "from_date": "2024-01-01", "to_date": "2024-01-31",
        "min_trades": 1, "staging_root": "C:/synthetic",
    })
    class UncertainProfiles:
        def __init__(self, conn):
            pass
        def project_for_campaign(self, campaign_id):
            raise sqlite3.OperationalError(fault)
    monkeypatch.setattr(session_module, "ExecutionProfileRepository", UncertainProfiles)
    events = []
    monkeypatch.setattr(
        session_module, "_authoring_deposit_for_campaign",
        lambda *_args: events.append("deposit") or None,
    )
    def adapter(*args, **kwargs):
        events.append("adapter")
        return lambda *_args: None
    conn = sqlite3.connect(":memory:")
    infrastructure = ResearchSessionInfrastructure(
        conn=conn, approved=object(), binding_path=tmp_path / "binding.json",
        workspace_root=tmp_path, kernel_root=tmp_path, report_base_url="",
        reports_enabled=False, now_fn=lambda: "now", compile_factory=adapter,
        smoke_factory=adapter, diagnostic_factory=adapter,
    )
    previous = SimpleNamespace(
        binding=SimpleNamespace(public_id="campaign-a"),
        values=ResearchBindingValues(
            "campaign-a", "EURUSD", "H1", "2024-01-01", "2024-01-31", 1, "C:/synthetic",
        ),
    )
    reference = LiveResearchSessionRef(previous) if rebind else None
    if rebind:
        infrastructure.binding_path.write_text(
            json.dumps(previous.values.as_file_values()), encoding="utf-8",
        )
        prior_binding = infrastructure.binding_path.read_bytes()
        monkeypatch.setattr(
            research_workflow, "CampaignRepository",
            lambda _conn: SimpleNamespace(get=lambda _id: campaign),
        )
        context = ResearchWorkflowContext(
            conn=conn, now_fn=lambda: "now", live_session=reference,
            session_infrastructure=infrastructure, binding_path=infrastructure.binding_path,
        )
        definition = next(item for item in build_research_workflow_tool_definitions(context)
                          if item.tool.name == "bind_campaign")
    try:
        with pytest.raises(sqlite3.OperationalError):
            if rebind:
                definition.handler(None, {"campaign_id": "campaign-b"})
            else:
                build_live_research_session(
                    infrastructure, campaign, min_trades=1, staging_root="C:/synthetic",
                )
        assert events == []
        if reference is not None:
            assert reference.current() is previous
            assert infrastructure.binding_path.read_bytes() == prior_binding
        else:
            assert not infrastructure.binding_path.exists()
    finally:
        conn.close()


@pytest.mark.parametrize("profile_present", [False, True])
def test_pending_projection_proves_legitimate_absence(monkeypatch, profile_present):
    from tests.test_professional_evidence import _profile

    class Profiles:
        def __init__(self, conn):
            pass
        def project_for_campaign(self, campaign_id):
            return SimpleNamespace(profile_id=1 if profile_present else None)
        def runtime_projection(self, profile_id):
            assert profile_present and profile_id == 1
            return SimpleNamespace(runtime_profile=_profile())
    monkeypatch.setattr(session_module, "ExecutionProfileRepository", Profiles)
    assert session_module._authoring_pending_authority_for_campaign(
        object(), SimpleNamespace(id=42),
    ) is None


def test_live_session_factory_constructs_every_campaign_coupled_carrier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = sqlite3.connect(":memory:")
    # This carrier-wiring fixture has no native profile tables. Explicitly model
    # nonpending authority; missing tables are not production legacy evidence.
    monkeypatch.setattr(
        session_module, "_authoring_pending_authority_for_campaign", lambda *_args: None,
    )
    campaign = SimpleNamespace(
        id=42,
        campaign_id="campaign-b",
        spec_json="{}",
        train_start_utc="2024-02-01T00:00:00Z",
        train_end_utc="2024-02-29T00:00:00Z",
        oos_start_utc="2024-03-01T00:00:00Z",
    )
    calls: dict[str, object] = {}

    # The factory must receive the canonical campaign-derived binding, not CLI values.
    monkeypatch.setattr(
        session_module,
        "binding_for_campaign",
        lambda **kwargs: {
            "campaign_id": "campaign-b", "symbol": "GBPUSD", "period": "H1",
            "from_date": "2024-02-01", "to_date": "2024-02-28",
            "min_trades": kwargs["min_trades"], "staging_root": kwargs["staging_root"],
        },
    )

    def compile_factory(approved: object, staging_root: str):
        calls["compile"] = (approved, staging_root)
        return lambda *_args, **_kwargs: None

    def smoke_factory(*args: object, **kwargs: object):
        calls["smoke"] = (args, kwargs)
        return lambda *_args, **_kwargs: None

    def diagnostic_factory(*args: object, **kwargs: object):
        calls["diagnostic"] = (args, kwargs)
        return lambda *_args, **_kwargs: None

    approved = object()
    infrastructure = ResearchSessionInfrastructure(
        conn=conn,
        approved=approved,  # type: ignore[arg-type]
        binding_path=tmp_path / "active.json",
        workspace_root=tmp_path / "workspace",
        kernel_root=tmp_path / "kernel",
        report_base_url="http://127.0.0.1:8010",
        reports_enabled=False,
        now_fn=lambda: "2026-08-14T00:00:00Z",
        compile_factory=compile_factory,
        smoke_factory=smoke_factory,
        diagnostic_factory=diagnostic_factory,
    )

    live = build_live_research_session(
        infrastructure, campaign, min_trades=37, staging_root="C:/staging-b"
    )

    assert live.binding.public_id == "campaign-b"
    assert (live.values.symbol, live.values.period) == ("GBPUSD", "H1")
    assert (live.values.from_date, live.values.to_date) == ("2024-02-01", "2024-02-28")
    assert live.values.min_trades == 37
    assert live.values.staging_root == "C:/staging-b"
    assert live.authoring_context.campaign is live.binding
    assert live.request_context.campaign is live.binding
    assert live.verification_context.campaign is live.binding
    assert live.verification_deps.compile_fn is live.compile_fn
    assert live.verification_deps.smoke_fn is live.smoke_fn
    assert live.verification_deps.diagnostic_backtest_fn is live.diagnostic_fn
    assert calls["compile"] == (approved, "C:/staging-b")
    assert calls["smoke"][1]["symbol"] == "GBPUSD"  # type: ignore[index]
    assert calls["smoke"][1]["to_date"].isoformat() == "2024-02-28"  # type: ignore[index]
    assert calls["diagnostic"][1]["report_identity"] is None  # type: ignore[index]
    assert live.report_sink is None
    assert live.run_identity is None


def test_live_session_rebind_rebuilds_adapters_with_new_profile_deposit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Offline seam: rebinding changes the deposit passed to both adapters."""
    conn = sqlite3.connect(":memory:")
    campaigns = [
        SimpleNamespace(
            id=1, campaign_id="campaign-a", spec_json="{}",
            train_start_utc="2024-01-01T00:00:00Z", train_end_utc="2024-01-31T00:00:00Z",
            oos_start_utc="2024-02-01T00:00:00Z",
        ),
        SimpleNamespace(
            id=2, campaign_id="campaign-b", spec_json="{}",
            train_start_utc="2024-03-01T00:00:00Z", train_end_utc="2024-03-31T00:00:00Z",
            oos_start_utc="2024-04-01T00:00:00Z",
        ),
    ]
    monkeypatch.setattr(session_module, "binding_for_campaign", lambda **kwargs: {
        "campaign_id": kwargs["campaign_id"], "symbol": "EURUSD", "period": "H1",
        "from_date": "2024-01-01", "to_date": "2024-01-31",
        "min_trades": kwargs["min_trades"], "staging_root": kwargs["staging_root"],
    })
    monkeypatch.setattr(
        session_module, "_authoring_deposit_for_campaign",
        lambda _conn, campaign: {1: 10_000.0, 2: 25_000.0}[campaign.id],
    )
    from dataclasses import replace

    from rtb.tester import pending_registry
    from tests.test_professional_evidence import _profile

    monkeypatch.setattr(pending_registry, "_observe_custody", lambda path, **_policy: None)
    authorities = {}
    for campaign in campaigns:
        root = tmp_path / f"common-{campaign.id}"
        (root / "Files").mkdir(parents=True)
        authorities[campaign.id] = pending_registry.PendingRegistryAuthority.from_profile(
            replace(_profile(), commondata_path=str(root))
        )
    monkeypatch.setattr(
        session_module, "_authoring_pending_authority_for_campaign",
        lambda _conn, campaign: authorities[campaign.id],
    )
    deposits: list[float] = []
    observed_authorities = []
    def compile_factory(*_args: object):
        return lambda *_args: None
    def adapter_factory(*_args: object, **kwargs: object):
        deposits.append(float(kwargs["deposit"]))
        observed_authorities.append(kwargs["pending_registry_authority"])
        return lambda *_args: None
    infrastructure = ResearchSessionInfrastructure(
        conn=conn,
        approved=object(),
        binding_path=tmp_path / "binding.json",
        workspace_root=tmp_path,
        kernel_root=tmp_path,
        report_base_url="",
        reports_enabled=False,
        now_fn=lambda: "now",
        compile_factory=compile_factory,
        smoke_factory=adapter_factory,
        diagnostic_factory=adapter_factory,
    )
    first = build_live_research_session(
        infrastructure, campaigns[0], min_trades=1, staging_root="C:/a"
    )
    reference = LiveResearchSessionRef(first)
    second = build_live_research_session(
        infrastructure, campaigns[1], min_trades=1, staging_root="C:/a"
    )
    reference.publish(second)
    assert reference.current().binding.public_id == "campaign-b"
    assert deposits == [10_000.0, 10_000.0, 25_000.0, 25_000.0]
    assert observed_authorities == [authorities[1], authorities[1], authorities[2], authorities[2]]


def test_bind_failure_before_persistence_keeps_old_live_and_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_values = ResearchBindingValues(
        "campaign-a", "EURUSD", "M15", "2024-01-01", "2024-01-31", 30, "C:/a"
    )
    old = SimpleNamespace(values=old_values, binding=SimpleNamespace(public_id="campaign-a"))
    reference = LiveResearchSessionRef(old)
    binding_path = tmp_path / "active-research.json"
    binding_path.write_text(json.dumps(old_values.as_file_values()), encoding="utf-8")
    monkeypatch.setattr(
        research_workflow,
        "CampaignRepository",
        lambda _conn: SimpleNamespace(get=lambda _id: object()),
    )

    def fail_construction(*_args: object, **_kwargs: object) -> object:
        raise ValueError("invalid B")

    monkeypatch.setattr(research_workflow, "build_live_research_session", fail_construction)
    context = ResearchWorkflowContext(
        conn=object(),  # type: ignore[arg-type]
        now_fn=lambda: "now",
        live_session=reference,
        session_infrastructure=object(),  # type: ignore[arg-type]
        binding_path=binding_path,
    )
    definition = next(
        item
        for item in build_research_workflow_tool_definitions(context)
        if item.tool.name == "bind_campaign"
    )

    payload = json.loads(definition.handler(None, {"campaign_id": "campaign-b"})[0].text)

    assert payload["ok"] is False
    assert reference.current() is old
    assert json.loads(binding_path.read_text(encoding="utf-8"))["campaign_id"] == "campaign-a"


def test_bind_persistence_failure_keeps_old_live_and_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_values = ResearchBindingValues(
        "campaign-a", "EURUSD", "M15", "2024-01-01", "2024-01-31", 30, "C:/a"
    )
    new_values = ResearchBindingValues(
        "campaign-b", "GBPUSD", "H1", "2024-02-01", "2024-02-28", 30, "C:/a"
    )
    old = SimpleNamespace(values=old_values, binding=SimpleNamespace(public_id="campaign-a"))
    candidate = SimpleNamespace(values=new_values, binding=SimpleNamespace(public_id="campaign-b"))
    reference = LiveResearchSessionRef(old)
    binding_path = tmp_path / "active-research.json"
    binding_path.write_text(json.dumps(old_values.as_file_values()), encoding="utf-8")
    monkeypatch.setattr(
        research_workflow,
        "CampaignRepository",
        lambda _conn: SimpleNamespace(get=lambda _id: object()),
    )
    monkeypatch.setattr(
        research_workflow, "build_live_research_session", lambda *_args, **_kwargs: candidate
    )

    def fail_persistence(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(research_workflow, "write_binding", fail_persistence)
    context = ResearchWorkflowContext(
        conn=object(),  # type: ignore[arg-type]
        now_fn=lambda: "now",
        live_session=reference,
        session_infrastructure=object(),  # type: ignore[arg-type]
        binding_path=binding_path,
    )
    definition = next(
        item
        for item in build_research_workflow_tool_definitions(context)
        if item.tool.name == "bind_campaign"
    )

    payload = json.loads(definition.handler(None, {"campaign_id": "campaign-b"})[0].text)

    assert payload["ok"] is False
    assert reference.current() is old
    assert json.loads(binding_path.read_text(encoding="utf-8"))["campaign_id"] == "campaign-a"


def test_research_campaign_schema_requires_the_raw_screening_choice_without_a_default() -> None:
    workflow_definitions = build_research_workflow_tool_definitions(None)
    definitions = {item.tool.name: item.tool for item in workflow_definitions}

    schema = definitions["create_campaign"].inputSchema
    assert {"execution_profile_id", "screening_opt_in"} <= set(schema["required"])
    assert "default" not in schema["properties"]["screening_opt_in"]
    assert "new campaign" in definitions["create_campaign"].description


def test_mcp_creation_refuses_an_omitted_screening_choice_before_model_defaults() -> None:
    definition = next(
        item for item in build_research_workflow_tool_definitions(None)
        if item.tool.name == "create_campaign"
    )
    payload = json.loads(definition.handler(None, {}).pop().text)

    assert payload["ok"] is False
    assert "explicitly present" in payload["message"]


def test_past_only_oos_compares_exact_utc_instants_with_an_injected_clock() -> None:
    def now() -> str:
        return "2026-08-14T12:00:00Z"

    require_past_only_oos("2026-08-14T11:59:59Z", now_fn=now)
    require_past_only_oos("2026-08-14T12:00:00Z", now_fn=now)
    with pytest.raises(ValueError, match="past-only"):
        require_past_only_oos("2026-08-14T12:00:01Z", now_fn=now)


def test_pre_oos_confirmation_states_are_derived_from_the_transition_graph() -> None:
    """Reachability describes possible OOS work, not consent to start prework."""
    expected = {
        state
        for state in CandidateState
        if state not in CANDIDATE_TERMINAL_STATES
        and state is not CandidateState.OUT_OF_SAMPLE_PASSED
        and _can_reach_oos(state)
    }

    assert candidate_states_requiring_oos_confirmation() == frozenset(expected)
    assert CandidateState.OPTIMIZED in expected
    assert CandidateState.OUT_OF_SAMPLE_PASSED not in expected


def test_terminal_and_post_oos_states_do_not_require_pre_oos_confirmation() -> None:
    classified = candidate_states_requiring_oos_confirmation()

    assert not (classified & CANDIDATE_TERMINAL_STATES)
    assert CandidateState.OUT_OF_SAMPLE_PASSED not in classified
    assert CandidateState.MONTE_CARLO_PASSED not in classified


def test_drive_argv_requires_one_canonical_oos_confirmation_pair() -> None:
    true_arguments = _drive_arguments("true")
    false_arguments = _drive_arguments("false")

    _validate(true_arguments)
    _validate(false_arguments)
    assert _intent_sha256("drive", true_arguments) != _intent_sha256("drive", false_arguments)
    with pytest.raises(ValueError, match="canonical true or false"):
        _validate(_drive_arguments("TRUE"))


def test_cli_parser_and_candidate_input_require_explicit_oos_confirmation() -> None:
    parsed = orchestrator_main._parse_args([*_cli_arguments(), "--oos-spend-confirmed", "false"])

    assert parsed.oos_spend_confirmed is False
    with pytest.raises(SystemExit):
        orchestrator_main._parse_args(_cli_arguments())
    with pytest.raises(TypeError):
        CandidateDriveInput(**_drive_input_kwargs())


def test_service_forwards_the_same_confirmation_to_the_driver() -> None:
    captured: dict[str, object] = {}
    drive = CandidateDriveInput(
        **{
            **_drive_input_kwargs(),
            "campaign": SimpleNamespace(campaign_id="campaign-one"),
            "candidate": SimpleNamespace(candidate_id="candidate-one"),
            "oos_spend_confirmed": False,
        }
    )

    outcome, _strategy = service_drive_candidate(
        None,  # type: ignore[arg-type]
        drive,
        compose_artifacts_fn=lambda _drive: object(),  # type: ignore[return-value]
        compose_usage_fn=lambda _drive: object(),
        stage_fn=lambda _stack, _drive, artifacts: artifacts,
        resolve_identity_fn=lambda _drive: object(),
        run_pipeline_fn=lambda _conn, **kwargs: (
            captured.update(kwargs)
            or PipelineOutcome(kind=OutcomeKind.INCONCLUSIVE, final_state="OPTIMIZED")
        ),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert captured["oos_spend_confirmed"] is False


def test_driver_honors_divergence_pause_without_pre_oos_confirmation(monkeypatch) -> None:
    monkeypatch.setattr(
        "rtb.orchestrator.driver.DivergenceDecisionRepository",
        lambda _: SimpleNamespace(pending_for_candidate=lambda _: SimpleNamespace(id=7)),
    )
    pre_oos_entry_states = (
        candidate_states_requiring_oos_confirmation() & orchestrator_main.driver._ENTRY_STATES
    )
    for state in pre_oos_entry_states:
        candidate = SimpleNamespace(
            id=1, state=state.value, candidate_id=f"candidate-{state.value}"
        )
        outcome = run_candidate_pipeline(
            None,  # type: ignore[arg-type]
            approved=object(),
            campaign=SimpleNamespace(screening_opt_in=False),
            candidate=candidate,  # type: ignore[arg-type]
            strategy=object(),
            artifacts=object(),
            configs=SimpleNamespace(execution_fidelity=None, stop_after_in_sample=False),
            usage=object(),
            now_fn=lambda: "2026-08-14T00:00:00Z",
            tick_pin_terminal_dir=Path("C:/tick-pin"),
            oos_spend_confirmed=False,
        )
        assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
        assert outcome.divergence_incident_id == 7
        assert outcome.final_state == state.value


def test_real_server_rebind_resolves_b_for_verification_and_refuses_stale_a(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, live_session_conn: sqlite3.Connection
) -> None:
    """A real server holds its fixed table while every bound handler resolves B."""
    observed: list[tuple[str, str]] = []
    live_a = _live_session("campaign-a", 1, "EURUSD", "2024-01-31", live_session_conn)
    live_b = _live_session("campaign-b", 2, "GBPUSD", "2024-02-28", live_session_conn)
    ref = LiveResearchSessionRef(live_a)
    binding_path = tmp_path / "active.json"
    binding_path.write_text(json.dumps(live_a.values.as_file_values()), encoding="utf-8")

    monkeypatch.setattr(
        research_workflow, "CampaignRepository", lambda _conn: SimpleNamespace(get=lambda _id: object())  # noqa: E501
    )
    monkeypatch.setattr(
        research_workflow, "build_live_research_session", lambda *_args, **_kwargs: live_b
    )
    monkeypatch.setattr(
        research_workflow, "write_binding",
        lambda path, values: path.write_text(json.dumps(values), encoding="utf-8"),
    )
    monkeypatch.setattr("rtb.mcp.verification.require_bound_design", lambda _conn, campaign, _design: observed.append(("guard", campaign.public_id)))  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.verify_smoke", lambda _workspace, deps, *, design_id, evidence_sink=None, diagnostic=False: observed.append(("smoke", deps.tag)) or {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.verify_semantic", lambda _workspace, deps, *, design_id: observed.append(("diagnostic", deps.tag)) or {"status": "ok"})  # noqa: E501
    monkeypatch.setattr(
        "rtb.mcp.verification._reserve_mission_model1_dispatch",
        lambda *_args, **_kwargs: None,
    )

    server = _real_rebind_server(ref, binding_path)
    names_before = server.tool_names
    assert _payload(server.dispatch("bind_campaign", {"campaign_id": "campaign-b"}))["ok"] is True
    assert server.tool_names == names_before
    assert _payload(server.dispatch("run_smoke", {"design_id": "design-b"}))["ok"] is True
    assert _payload(server.dispatch("run_semantic", {"design_id": "design-b"}))["ok"] is True
    assert observed == [
        ("guard", "campaign-b"), ("smoke", "campaign-b"),
        ("guard", "campaign-b"), ("diagnostic", "campaign-b"),
    ]

    monkeypatch.setattr(
        "rtb.mcp.verification.require_bound_design",
        lambda _conn, _campaign, _design: (_ for _ in ()).throw(ValueError("stale campaign-a design")),  # noqa: E501
    )
    stale = _payload(server.dispatch("run_smoke", {"design_id": "design-a"}))
    assert stale["ok"] is False
    assert "stale campaign-a" in stale["message"]


def test_real_server_rebind_routes_every_design_keyed_handler_through_b(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, live_session_conn: sqlite3.Connection
) -> None:
    """The stable table delegates each design operation to the current complete bundle."""
    live_a = _live_session("campaign-a", 1, "EURUSD", "2024-01-31", live_session_conn)
    live_b = _live_session("campaign-b", 2, "GBPUSD", "2024-02-28", live_session_conn)
    ref = LiveResearchSessionRef(live_a)
    binding_path = tmp_path / "active.json"
    binding_path.write_text(json.dumps(live_a.values.as_file_values()), encoding="utf-8")
    observed: list[str] = []
    monkeypatch.setattr(research_workflow, "CampaignRepository", lambda _conn: SimpleNamespace(get=lambda _id: object()))  # noqa: E501
    monkeypatch.setattr(research_workflow, "build_live_research_session", lambda *_args, **_kwargs: live_b)  # noqa: E501
    monkeypatch.setattr(research_workflow, "write_binding", lambda path, values: path.write_text(json.dumps(values), encoding="utf-8"))  # noqa: E501
    monkeypatch.setattr("rtb.mcp.authoring.require_bound_design", lambda _conn, campaign, _design: observed.append(campaign.public_id))  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.require_bound_design", lambda _conn, campaign, _design: observed.append(campaign.public_id))  # noqa: E501
    monkeypatch.setattr("rtb.mcp.authoring.register_strategy_design", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.authoring.list_project_files", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.authoring.read_project_file", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.authoring.write_project_file", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.verify_compile", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.verify_static", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.verify_smoke", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.verify_semantic", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.freeze_and_mint", lambda *_args, **_kwargs: {"status": "ok"})  # noqa: E501
    monkeypatch.setattr(
        "rtb.mcp.verification._reserve_mission_model1_dispatch",
        lambda *_args, **_kwargs: None,
    )
    server = _real_rebind_server(ref, binding_path)
    assert _payload(server.dispatch("bind_campaign", {"campaign_id": "campaign-b"}))["ok"] is True

    design_id = "20260814-design-b"
    operations = {
        "register_strategy_design": {"design": {}, "design_id": design_id, "campaign_id": 2},
        "list_project_files": {"design_id": design_id},
        "read_project_file": {"design_id": design_id, "relpath": "Experts/b.mq5"},
        "write_project_file": {"design_id": design_id, "relpath": "b.mq5", "content": ""},
        "compile_project": {"design_id": design_id},
        "run_static_checks": {"design_id": design_id},
        "run_smoke": {"design_id": design_id},
        "run_semantic": {"design_id": design_id},
        "freeze_and_mint": {"design_id": design_id, "campaign_id": "campaign-b", "candidate_id": "20260814-candidate-b"},  # noqa: E501
    }
    for name, arguments in operations.items():
        payload = _payload(server.dispatch(name, arguments))
        assert payload["ok"] is True, (name, payload)

    # register checks its explicit campaign binding; every other design operation
    # proves its stored design ownership against the current B context.
    assert observed == ["campaign-b"] * (len(operations) - 1)


def test_real_server_rebind_serializes_dispatch_and_keeps_prior_attempts_cross_campaign(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, live_session_conn: sqlite3.Connection
) -> None:
    """The dispatch lock makes a concurrent call observe a whole B bundle only."""
    live_a = _live_session("campaign-a", 1, "EURUSD", "2024-01-31", live_session_conn)
    live_b = _live_session("campaign-b", 2, "GBPUSD", "2024-02-28", live_session_conn)
    ref = LiveResearchSessionRef(live_a)
    binding_path = tmp_path / "active.json"
    binding_path.write_text(json.dumps(live_a.values.as_file_values()), encoding="utf-8")
    entered, release, observed = threading.Event(), threading.Event(), []
    monkeypatch.setattr(research_workflow, "CampaignRepository", lambda _conn: SimpleNamespace(get=lambda _id: object()))  # noqa: E501

    def build(*_args: object, **_kwargs: object) -> object:
        entered.set()
        assert release.wait(timeout=2)
        return live_b

    monkeypatch.setattr(research_workflow, "build_live_research_session", build)
    monkeypatch.setattr(research_workflow, "write_binding", lambda path, values: path.write_text(json.dumps(values), encoding="utf-8"))  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.require_bound_design", lambda _conn, campaign, _design: observed.append(campaign.public_id))  # noqa: E501
    monkeypatch.setattr("rtb.mcp.verification.verify_smoke", lambda _workspace, deps, *, design_id, evidence_sink=None, diagnostic=False: {"status": "ok", "identity": deps.tag})  # noqa: E501
    monkeypatch.setattr(
        "rtb.mcp.authoring.CampaignRepository",
        lambda _conn: SimpleNamespace(get=lambda _id: SimpleNamespace(id=2)),
    )
    monkeypatch.setattr("rtb.mcp.authoring.check_prior_attempts", lambda _workspace, *, design, campaign: {"prior_attempts": ["campaign-a"], "pre_mint_structural_complexity": {"status": "unknown", "reason": "test"}})  # noqa: E501
    monkeypatch.setattr(
        "rtb.mcp.verification._reserve_mission_model1_dispatch",
        lambda *_args, **_kwargs: None,
    )
    server = _real_rebind_server(ref, binding_path)

    bind_thread = threading.Thread(target=lambda: server.dispatch("bind_campaign", {"campaign_id": "campaign-b"}))  # noqa: E501
    smoke_result: list[dict[str, object]] = []
    bind_thread.start()
    assert entered.wait(timeout=2)
    smoke_thread = threading.Thread(target=lambda: smoke_result.append(_payload(server.dispatch("run_smoke", {"design_id": "design-b"}))))  # noqa: E501
    smoke_thread.start()
    release.set()
    bind_thread.join(timeout=2)
    smoke_thread.join(timeout=2)

    assert not bind_thread.is_alive() and not smoke_thread.is_alive()
    assert observed == ["campaign-b"]
    assert smoke_result == [{"status": "ok", "identity": "campaign-b", "ok": True}]
    assert _payload(server.dispatch("check_prior_attempts", {"design": {}}))["prior_attempts"] == ["campaign-a"]  # noqa: E501


def _real_rebind_server(ref: LiveResearchSessionRef[object], binding_path: Path) -> RtbMcpServer:
    current = ref.current()
    workflow = ResearchWorkflowContext(
        conn=object(),  # type: ignore[arg-type]
        now_fn=lambda: "2026-08-14T00:00:00Z",
        live_session=ref,  # type: ignore[arg-type]
        session_infrastructure=object(),  # type: ignore[arg-type]
        binding_path=binding_path,
    )
    return RtbMcpServer(
        TerminalConfig(
            id="research-bind", path="C:/MT5/research/terminal64.exe", mode=Mode.RESEARCH,
            installed=False,
        ),
        object(),  # type: ignore[arg-type]
        authoring_context=current.authoring_context,
        verification_context=current.verification_context,
        research_workflow_context=workflow,
        live_session=ref,  # type: ignore[arg-type]
    )


@dataclass(frozen=True)
class _RoutingVerificationDeps:
    """Minimal replace-compatible verification dependencies for rebind routing."""

    tag: str
    compile_fn: object = None
    smoke_fn: object = None
    diagnostic_backtest_fn: object = None


@pytest.fixture
def live_session_conn() -> Iterator[sqlite3.Connection]:
    """One REAL session database for the rebind-routing doubles.

    Those doubles model a live session a host assembled, and the design-keyed
    verify tools now run a real SQL read against `workspace.conn` before they
    delegate (the pending-library-reuse guard). An `object()` stand-in cannot
    answer that read at all, so this fixture supplies exactly what production
    supplies: a connection migrated to the latest schema, closed on teardown.
    In-memory, so it can never name or reach `research.db`.

    `check_same_thread=False` for the same reason the MCP composition root uses
    it: one routing case dispatches from a worker thread (the server owns the
    required lock), and a thread-affine connection would refuse there rather
    than exercise the guard.
    """
    conn = db.connect(":memory:", check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


def _live_session(
    campaign_id: str, row_id: int, symbol: str, to_date: str, conn: sqlite3.Connection
) -> object:
    binding = BoundCampaign(row_id=row_id, public_id=campaign_id)
    values = ResearchBindingValues(campaign_id, symbol, "H1", "2024-02-01", to_date, 30, "C:/staging")  # noqa: E501
    deps = _RoutingVerificationDeps(tag=campaign_id)
    workspace = SimpleNamespace(conn=conn, workspace_root=Path("."), kernel_root=Path("."))
    return SimpleNamespace(
        binding=binding,
        values=values,
        authoring_context=SimpleNamespace(workspace=workspace, now_fn=lambda: "now", campaign=binding, after_source_write=None),  # noqa: E501
        request_context=SimpleNamespace(conn=conn, now_fn=lambda: "now", campaign=binding),
        verification_context=SimpleNamespace(workspace=workspace, deps=deps, now_fn=lambda: "now", usage_fn=lambda *_args: None, campaign=binding),  # noqa: E501
    )


def _payload(result: list[object]) -> dict[str, object]:
    return json.loads(result[0].text)  # type: ignore[union-attr]


def _drive_arguments(confirmation: str) -> tuple[str, ...]:
    return (
        str(Path(sys.executable).resolve()), "-m", "rtb.orchestrator",
        "--candidate-id", "candidate-one", "--db", "C:/tmp/research.db",
        "--registry", "C:/tmp/terminals.yaml", "--terminal-id", "research_01",
        "--config", "C:/tmp/pipeline.json", "--profile-sha256", "a" * 64,
        "--symbol", "EURUSD", "--period", "H4", "--tick-pin-terminal-dir", "C:/tmp/terminal",
        "--oos-spend-confirmed", confirmation,
    )


def _cli_arguments() -> list[str]:
    return [
        "--candidate-id", "candidate-one", "--db", "C:/tmp/research.db",
        "--registry", "C:/tmp/terminals.yaml", "--terminal-id", "research_01",
        "--config", "C:/tmp/pipeline.json", "--profile-sha256", "a" * 64,
        "--symbol", "EURUSD", "--period", "H4", "--tick-pin-terminal-dir", "C:/tmp/terminal",
    ]


def _drive_input_kwargs() -> dict[str, object]:
    return {
        "approved": object(), "campaign": object(), "candidate": None,
        "design_id": "design-one", "strategy_id": "strategy-one", "workspace_root": Path("C:/work"),
        "symbol": "EURUSD", "period": "H4", "configs": object(), "deps": object(),
        "now_fn": lambda: "2026-08-14T00:00:00Z", "tick_pin_terminal_dir": Path("C:/tick-pin"),
        "retry_policy": RetryPolicy(max_attempts=1),
    }


def _can_reach_oos(start: CandidateState) -> bool:
    pending = [start]
    seen: set[CandidateState] = set()
    while pending:
        state = pending.pop()
        if state in seen:
            continue
        if state is CandidateState.OUT_OF_SAMPLE_PASSED:
            return True
        seen.add(state)
        pending.extend(CANDIDATE_TRANSITIONS[state])
    return False


def test_mcp_progress_is_select_only_does_not_reconcile_and_has_default_index_url() -> None:
    """The MCP adapter must not touch owner recovery or reports-root files."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE operator_jobs (id TEXT PRIMARY KEY, kind TEXT, state TEXT,
          campaign_public_id TEXT, candidate_public_id TEXT, created_at_utc TEXT,
          finished_at_utc TEXT, exit_code INTEGER);
        CREATE TABLE operator_job_progress (job_id TEXT, sequence INTEGER, phase TEXT,
          completed_units INTEGER, total_units INTEGER, unit TEXT, recorded_at_utc TEXT);
        INSERT INTO operator_jobs VALUES
          ('missing-owner', 'drive', 'running', 'c', 'd', 'now', NULL, NULL);
        """
    )
    actions: list[int] = []

    def authorizer(action: int, *_args: object) -> int:
        actions.append(action)
        return sqlite3.SQLITE_DENY if action in {
            sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
            sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA,
        } else sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    definition = next(
        item for item in build_research_workflow_tool_definitions(
            ResearchWorkflowContext(conn=conn, now_fn=lambda: "now")
        ) if item.tool.name == "get_operator_job_progress"
    )
    payload = _payload(definition.handler(None, {"job_id": "missing-owner"}))

    assert payload["ok"] is True
    assert payload["state"] == "running"
    assert payload["report_index_url"] == "http://127.0.0.1:8010/reports/index.html"
    assert not set(actions) & {
        sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
        sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA,
    }


def test_mcp_drive_uses_session_workspace_root_when_omitted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """MCP drives retain the server's isolated generation workspace by default."""
    configured_root = tmp_path / "isolated-generation"
    admitted: list[object] = []
    job = SimpleNamespace(
        id="one-job", state="queued", candidate_public_id="candidate-1",
    )

    def admit(*args: object, **kwargs: object) -> object:
        admitted.append(args[2])
        return job

    monkeypatch.setattr(research_workflow, "admit_candidate_drive", admit)
    infrastructure = ResearchSessionInfrastructure(
        conn=object(),  # type: ignore[arg-type]
        approved=object(),  # type: ignore[arg-type]
        binding_path=tmp_path / "active.json",
        workspace_root=configured_root,
        kernel_root=tmp_path / "kernel",
        report_base_url="",
        reports_enabled=False,
        now_fn=lambda: "now",
        compile_factory=lambda *_args: None,
        smoke_factory=lambda *_args, **_kwargs: None,
        diagnostic_factory=lambda *_args, **_kwargs: None,
    )
    context = ResearchWorkflowContext(
        conn=object(),  # type: ignore[arg-type]
        now_fn=lambda: "now",
        session_infrastructure=infrastructure,
        registry=object(),  # type: ignore[arg-type]
        db_path=tmp_path / "research.db",
        registry_path=tmp_path / "terminals.yaml",
        pipeline_profile_root=tmp_path,
    )
    definition = next(
        item for item in build_research_workflow_tool_definitions(context)
        if item.tool.name == "drive_candidate"
    )

    payload = _payload(definition.handler(None, {
        "candidate_id": "candidate-1", "terminal_id": "research", "profile": "profile.json",
        "oos_spend_confirmed": True,
    }))

    assert payload["job_id"] == "one-job"
    assert admitted[0].workspace_root == str(configured_root)  # type: ignore[union-attr]


@pytest.mark.parametrize("explicit_root", [False, True])
def test_http_and_mcp_drives_converge_on_the_same_durable_admission(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, explicit_root: bool,
) -> None:
    """Both adapters delegate rather than constructing a process command themselves."""
    from rtb.api.routes import jobs as jobs_route

    calls: list[object] = []
    job = SimpleNamespace(
        id="one-job", kind="drive", state="queued", candidate_public_id="candidate-1",
        campaign_public_id="campaign-1", terminal_id="research", pid=None, exit_code=None,
        stdout=None, stderr=None, error=None, result_path=None, action="drive",
        request_public_id=None, idempotency_key=None, deadline_at_utc=None, heartbeat_at_utc=None,
    )

    def admit(*args: object, **kwargs: object) -> object:
        calls.append((args, kwargs))
        return job

    monkeypatch.setattr(jobs_route, "admit_candidate_drive", admit)
    monkeypatch.setattr(research_workflow, "admit_candidate_drive", admit)
    settings = SimpleNamespace(
        db_path=tmp_path / "db.sqlite", registry_path=tmp_path / "terminals.yaml",
        pipeline_profile_root=tmp_path,
    )
    root_arguments = {"workspace_root": str(tmp_path)} if explicit_root else {}
    request = jobs_route.DriveRequest(
        terminal_id="research", profile="profile.json", oos_spend_confirmed=True,
        **root_arguments
    )
    http = jobs_route.drive_candidate(
        "candidate-1", request, conn=object(), registry=object(), settings=settings
    )
    context = ResearchWorkflowContext(
        conn=object(), now_fn=lambda: "now", registry=object(), db_path=settings.db_path,
        registry_path=settings.registry_path, pipeline_profile_root=tmp_path,
    )
    definition = next(
        item for item in build_research_workflow_tool_definitions(context)
        if item.tool.name == "drive_candidate"
    )
    mcp = _payload(definition.handler(None, {
        "candidate_id": "candidate-1", "terminal_id": "research", "profile": "profile.json",
        "oos_spend_confirmed": True, **root_arguments,
    }))

    assert http["job_id"] == mcp["job_id"] == "one-job"
    assert len(calls) == 2
    assert all(call[0][2].oos_spend_confirmed is True for call in calls)  # type: ignore[index]

    assert all(call[0][2].workspace_root == root_arguments.get("workspace_root") for call in calls)
    assert definition.tool.inputSchema["properties"]["workspace_root"] == {"type": "string"}
