"""Real-process connected MCP acceptance coverage for unattended missions."""
# ruff: noqa: E501
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from rtb.doctor import professional_capture as capture_service
from rtb.flow.models import Direction, StrategyRequest
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.registry import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.missions import MissionRepository
from rtb.storage.operator_jobs import OperatorJobRepository
from tests.conftest import assert_binding_file_unchanged, snapshot_binding_file
from tests.helpers.unattended_mission_stdio_server import HELPER_MARKER
from tests.test_api_operator_workflow import _PROFILE, _campaign_body, _seed_ready_execution_profile
from tests.test_campaign_machine import _make_candidate
from tests.test_production_path_integration import _GOOD_SOURCE, _design

_TIMEOUT_SECONDS = 20.0


def _legacy_bundle(database: Path) -> dict[str, object]:
    profile_id = _seed_ready_execution_profile(database, symbol="EURUSD")
    campaign = _campaign_body("20260101-eurusd-h1-stdio-legacy-001", execution_profile_id=profile_id)
    design = _design(strategy_id="stdio-legacy-design").model_copy(
        update={"market": _design(strategy_id="stdio-legacy-market").market.model_copy(update={"symbol": "EURUSD", "timeframe": "H1"})}
    )
    request = StrategyRequest(symbol="EURUSD", timeframe="H1", directions=frozenset({Direction.LONG}), reference_capital=10_000.0, position_sizing=design.risk, execution=design.execution, logic="Enter a confirmed moving-average crossover.")
    return {"campaign": campaign, "strategy_request": request.model_dump(mode="json"), "strategy_design": design.model_dump(mode="json"), "instruction": "Trade a confirmed EURUSD H1 moving-average crossover with fixed cash risk.", "assumptions": [], "ambiguities": [], "idempotency_key": "stdio-legacy-request-001", "mode": "AUTOMATIC"}


def _seed_native_pipeline_fact(database: Path, mission_id: str, case: str) -> None:
    """Create only the native facts the public stdio projection may consume."""
    conn = db.connect(database)
    try:
        campaign_id = conn.execute(
            "SELECT campaign_id FROM unattended_mission_campaign_bindings WHERE mission_id=?",
            (mission_id,),
        ).fetchone()[0]
        candidate_state = "APPROVED_FOR_DEMO" if case == "approved" else (
            "CANDIDATE_REJECTED" if case == "economic" else "GENERATED"
        )
        candidate = _make_candidate(
            conn, campaign_id, state=candidate_state, candidate_id=f"stdio-native-{case}"
        )
        job = OperatorJobRepository(conn).create(
            kind="drive", candidate_public_id=candidate.candidate_id,
            campaign_public_id=conn.execute(
                "SELECT campaign_id FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()[0],
            terminal_id="research_01", arguments=("fixture",), intent_sha256="d" * 64,
            deadline_at_utc="2099-01-01T00:00:00Z",
        )
        MissionRepository(conn).reserve_final_oos_drive(
            mission_id, candidate_id=candidate.id, campaign_id=campaign_id,
            operator_job_id=job.id, effect_id=f"stdio-final-oos-{case}",
            intent_sha256="e" * 64, now=datetime(2026, 1, 1, tzinfo=UTC),
        )
        if case == "approved":
            OperatorJobRepository(conn).mark_running(
                job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
                executable="C:/test/terminal64.exe", fingerprint="fixture",
            )
            oos_result_id = conn.execute(
                "SELECT id FROM oos_results WHERE candidate_id=?", (candidate.id,)
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO operator_job_oos_bindings(operator_job_id,campaign_id,candidate_id,oos_result_id,bound_at_utc) VALUES(?,?,?,?,?)",
                (job.id, campaign_id, candidate.id, oos_result_id, "2026-01-01T00:00:00Z"),
            )
        if case == "inconclusive":
            from types import SimpleNamespace

            from rtb.operator_jobs import supervisor
            from rtb.orchestrator.bootstrap import outcome_to_document
            from rtb.orchestrator.models import OutcomeKind, PipelineOutcome

            document, expected_exit = outcome_to_document(
                PipelineOutcome(
                    kind=OutcomeKind.INCONCLUSIVE, final_state="OPTIMIZED",
                    failure="insufficient_real_tick_history", attempts=1,
                ),
                candidate_id=candidate.candidate_id,
                campaign_id=job.campaign_public_id,
                strategy=None,
                max_attempts=1,
            )
            child = subprocess.run(
                [
                    sys.executable, "-c",
                    f"import sys;sys.stdout.write({json.dumps(json.dumps(document, sort_keys=True))});sys.exit({expected_exit})",
                ],
                capture_output=True, text=True, check=False,
            )
            supervisor._finish_communicated(
                OperatorJobRepository(conn), job.id,
                (sys.executable, "-m", "rtb.orchestrator"),
                SimpleNamespace(termination_forces_lost=False),
                exit_code=child.returncode, stdout=child.stdout, stderr=child.stderr,
            )
        else:
            OperatorJobRepository(conn).finish(
                job.id, state="failed" if case == "technical" else "succeeded",
                exit_code=1 if case == "technical" else 0, stdout="", stderr="",
            )
        conn.commit()
    finally:
        conn.close()


async def _legacy_client(
    database: Path,
    generation_root: Path,
    *,
    resume_id: str | None = None,
    native_case: str | None = None,
    observe_native_only: bool = False,
) -> dict[str, object]:
    helper = Path(__file__).parent / "helpers" / "unattended_mission_stdio_server.py"
    stderr = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
    checkout = Path(__file__).resolve().parents[2]
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(helper), "--db", str(database), "--generation-root", str(generation_root)],
        cwd=checkout,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join((
                str(checkout / "backend" / "src"), str(checkout / "backend"),
            )),
        },
    )
    try:
        async with stdio_client(params, errlog=stderr) as (read, write):
            async with ClientSession(read, write) as session, asyncio.timeout(_TIMEOUT_SECONDS):
                await session.initialize()
                if resume_id is not None:
                    return _payload(await session.call_tool("get_unattended_mission_progress", {"mission_id": resume_id}))
                bundle = _legacy_bundle(database)
                preview = _payload(await session.call_tool("preview_unattended_mission", {"bundle": bundle}))
                assert preview["state"] == "PREVIEWED"
                admitted = _payload(await session.call_tool("authorize_unattended_mission", {"bundle": bundle, "authorization": {"mission_digest": preview["digest"], "expires_at_utc": (datetime.now(UTC) + timedelta(days=1)).isoformat(), "allow_final_oos": native_case is not None}}))
                mission_id = admitted["mission"]["mission_id"]
                pending = _payload(await session.call_tool("pull_unattended_mission_action", {"mission_id": mission_id}))["pending"]
                pending.update({"result_sha256": "a" * 64, "result_kind": "accepted", "evidence_sha256": "b" * 64, "evidence_kind": "authoring"})
                advanced = _payload(await session.call_tool("submit_unattended_mission_result", pending))
                if native_case is None:
                    return {"mission_id": mission_id, "advanced": advanced}
                pipeline = _payload(await session.call_tool("pull_unattended_mission_action", {"mission_id": mission_id}))["pending"]
                assert pipeline["action"] == "PIPELINE_ADMITTED"
                _seed_native_pipeline_fact(database, mission_id, native_case)
                progress = _payload(await session.call_tool(
                    "get_unattended_mission_progress", {"mission_id": mission_id}
                ))
                evidence = progress["native_pipeline_evidence_sha256"]
                if observe_native_only:
                    pulled = _payload(await session.call_tool(
                        "pull_unattended_mission_action", {"mission_id": mission_id}
                    ))
                    return {"progress": progress, "pulled": pulled}
                pipeline.update({"result_sha256": "c" * 64, "result_kind": "accepted", "evidence_sha256": evidence, "evidence_kind": "native_pipeline_evidence"})
                terminal = _payload(await session.call_tool("submit_unattended_mission_result", pipeline))
                return {**terminal, "mission_id": mission_id}
    finally:
        stderr.close()


def test_unattended_mission_mcp_stdio_process_restarts_without_duplicate_effect(tmp_path: Path) -> None:
    database = tmp_path / "legacy.sqlite3"
    db.connect(database).close()
    first = asyncio.run(_legacy_client(database, tmp_path / "generation"))
    mission_id = first["mission_id"]
    assert isinstance(mission_id, str)
    assert first["advanced"]["readiness"] == "authoring_verified"
    conn = sqlite3.connect(database)
    try:
        before = conn.execute("SELECT count(*) FROM unattended_mission_effects").fetchone()[0]
    finally:
        conn.close()
    resumed = asyncio.run(_legacy_client(database, tmp_path / "generation", resume_id=mission_id))
    assert resumed["readiness"] == "authoring_verified"
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT count(*) FROM unattended_mission_effects").fetchone()[0] == before
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("case", "expected"),
    (("economic", "REJECTED"), ("insufficient", "INSUFFICIENT_EVIDENCE"),
     ("technical", "NEEDS_DECISION"), ("approved", "APPROVED")),
)
def test_public_stdio_pipeline_evidence_selects_terminal_outcome_without_oos(
    tmp_path: Path, case: str, expected: str
) -> None:
    database = tmp_path / f"native-{case}.sqlite3"
    db.connect(database).close()
    terminal = asyncio.run(_legacy_client(
        database, tmp_path / "generation", native_case=case
    ))
    assert terminal["state"] == expected


def test_public_stdio_terminal_native_evidence_does_not_consume_pending_pipeline_action(
    tmp_path: Path,
) -> None:
    database = tmp_path / "native-observe.sqlite3"
    db.connect(database).close()

    observed = asyncio.run(_legacy_client(
        database, tmp_path / "generation", native_case="economic", observe_native_only=True
    ))

    progress = observed["progress"]
    pulled = observed["pulled"]
    assert progress["state"] == "ACTIVE"
    assert progress["readiness"] == "authoring_verified"
    assert isinstance(progress["native_pipeline_evidence_sha256"], str)
    assert pulled["pending"]["action"] == "PIPELINE_ADMITTED"


def test_research_workflow_context_exposes_injectable_production_launch_seam() -> None:
    from rtb.mcp.research_workflow import ResearchWorkflowContext

    assert "launch_fn" in {field.name for field in dataclasses.fields(ResearchWorkflowContext)}


def _payload(result) -> dict[str, object]:
    assert len(result.content) == 1 and result.content[0].type == "text"
    try:
        value = json.loads(result.content[0].text)
    except json.JSONDecodeError as exc:
        raise AssertionError(repr(result.content[0])) from exc
    assert isinstance(value, dict)
    return value


def _prepare_profile(database: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Use the supported profile-only composition root; capture is its fake boundary."""
    body = _campaign_body("20260101-eurusd-h1-stdio-profile-001")
    request = capture_service.ProfessionalCampaignRequest(
        campaign_id=body["campaign_id"], spec=body["spec"], limits=body["limits"],
        train_start_utc=body["train_start_utc"], train_end_utc=body["train_end_utc"],
        validation_start_utc=body["validation_start_utc"], validation_end_utc=body["validation_end_utc"],
        oos_start_utc=body["oos_start_utc"], oos_end_utc=body["oos_end_utc"],
        symbol="EURUSD", period="H1", real_tick_admission_policy="real-ticks-only",
    )
    captured: list[int] = []

    def fake_capture(*_args, **_kwargs) -> int:
        # This is the only external capture boundary: it supplies an already-observed
        # complete profile shape to the supported preparation authority.
        profile_id = _seed_ready_execution_profile(database, symbol="EURUSD")
        captured.append(profile_id)
        return profile_id

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(capture_service, "require_profile_capture_available", lambda *_a, **_k: None)
    monkeypatch.setattr(capture_service, "load_professional_evidence_authority", lambda **_k: object())
    monkeypatch.setattr(capture_service, "capture_profile", fake_capture)
    conn = db.connect(database)
    try:
        prepared = capture_service.prepare_professional_profile(
            conn,
            TerminalConfig(id="research_01", path="C:/MT5/Research-01/terminal64.exe", mode=Mode.RESEARCH, installed=True),
            request, {"model": 4, "symbol": "EURUSD"}, load_pipeline_configs(_PROFILE), launcher=object(),
        )
        assert captured == [prepared.profile_id]
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone() == (0,)
        return prepared.profile_id
    finally:
        conn.close()


def _bundle(profile_id: int, *, model1_dispatches: int = 3) -> dict[str, object]:
    design = _design(strategy_id="stdio-mission-design").model_copy(
        update={"market": _design(strategy_id="stdio-market").market.model_copy(update={"symbol": "EURUSD", "timeframe": "H1"})}
    )
    campaign = _campaign_body("20260101-eurusd-h1-stdio-mission-001", execution_profile_id=profile_id)
    campaign["robustness_config"]["optimization"] = {"axes": [{"name": "FastPeriod", "step": 1, "n_steps": 1}], "promotion_shortlist_k": 2}
    campaign["robustness_config"]["sensitivity"] = {"perturbations": [{"name": "FastPeriod", "step": 1, "n_steps": 1}]}
    return {
        "campaign": campaign,
        "strategy_request": {
            "symbol": "EURUSD", "timeframe": "H1", "directions": ["long"],
            "reference_capital": 10000.0, "position_sizing": design.risk.model_dump(mode="json"),
            "execution": design.execution.model_dump(mode="json"), "logic": "Use the typed design.",
        },
        "strategy_design": design.model_dump(mode="json"), "instruction": "Build the supplied design.",
        "assumptions": [], "ambiguities": [], "idempotency_key": "stdio-mission-001", "mode": "AUTOMATIC",
    }


def test_production_stdio_mission_authorizes_once_then_binds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real MCP process; professional capture is the only simulated external boundary."""
    database = tmp_path / "production-unbound.sqlite3"
    db.connect(database).close()
    profile_id = _prepare_profile(database, monkeypatch)
    bundle = _bundle(profile_id)
    registry = tmp_path / "terminals.yaml"
    registry.write_text(
        "terminals:\n  - id: research_01\n    path: C:/MT5/Research-01/terminal64.exe\n    mode: research\n",
        encoding="utf-8",
    )
    checkout = Path(__file__).resolve().parents[2]
    local_binding = tmp_path / "active-research.json"
    global_binding = checkout / "config" / "active-research.json"
    global_before = snapshot_binding_file(global_binding)
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m", "rtb.mcp", "--terminal-id", "research_01", "--db", str(database),
            "--registry", str(registry), "--no-active-binding", "--active-binding",
            str(local_binding), "--workspace-root", str(tmp_path / "generation"),
        ],
        cwd=checkout,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join((
                str(checkout / "backend" / "src"), str(checkout / "backend"),
            )),
        },
    )

    async def exercise() -> tuple[dict[str, object], dict[str, object], str]:
        stderr = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        try:
            async with stdio_client(parameters, errlog=stderr) as (read, write):
                async with ClientSession(read, write) as session, asyncio.timeout(_TIMEOUT_SECONDS):
                    await session.initialize()
                    before_bind = _payload(await session.call_tool(
                        "register_strategy_design", {
                            "design": {}, "design_id": "unbound", "campaign_id": 1,
                        }
                    ))
                    invalid = _payload(await session.call_tool(
                        "authorize_unattended_mission", {"bundle": bundle, "authorization": {}}
                    ))
                    preview = _payload(await session.call_tool(
                        "preview_unattended_mission", {"bundle": bundle}
                    ))
                    authorization = {
                        "mission_digest": preview["digest"],
                        "expires_at_utc": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                        "allow_final_oos": False,
                    }
                    first = _payload(await session.call_tool("authorize_unattended_mission", {
                        "bundle": bundle, "authorization": authorization,
                    }))
                    replay = _payload(await session.call_tool("authorize_unattended_mission", {
                        "bundle": bundle, "authorization": authorization,
                    }))
                    missing_bind_values = _payload(await session.call_tool("bind_campaign", {
                        "campaign_id": first["campaign_id"],
                    }))
                    bound = _payload(await session.call_tool("bind_campaign", {
                        "campaign_id": first["campaign_id"], "min_trades": 1,
                        "staging_root": "C:/MT5/Research-01/staging",
                    }))
                    post_bind = _payload(await session.call_tool(
                        "register_strategy_design", {
                            "design": {}, "design_id": "bound", "campaign_id": 1,
                        }
                    ))
                    mismatch = _payload(await session.call_tool(
                        "register_strategy_design", {
                            "design": bundle["strategy_design"],
                            "design_id": "20260101-eurusd-h1-stdio-mismatch-001",
                            "campaign_id": 999,
                        }
                    ))
                    outcome = {
                        "before_bind": before_bind, "invalid": invalid, "first": first,
                        "replay": replay, "missing_bind_values": missing_bind_values, "bound": bound,
                        "mismatch": mismatch,
                    }
            stderr.seek(0)
            return outcome, post_bind, stderr.read()
        finally:
            stderr.close()

    outcome, post_bind, stderr = asyncio.run(exercise())
    assert outcome["before_bind"]["error"] == "CampaignBindingError"
    assert outcome["invalid"]["status"] == "error"
    assert outcome["first"]["campaign_id"] == outcome["replay"]["campaign_id"]
    assert outcome["first"]["mission"]["mission_id"] == outcome["replay"]["mission"]["mission_id"]
    assert outcome["missing_bind_values"]["status"] == "error"
    assert "unbound session requires min_trades" in outcome["missing_bind_values"]["message"]
    assert outcome["bound"]["campaign_id"] == outcome["first"]["campaign_id"]
    assert json.loads(local_binding.read_text(encoding="utf-8"))["campaign_id"] == outcome["first"]["campaign_id"]
    assert_binding_file_unchanged(global_binding, global_before)
    assert post_bind["error"] != "CampaignBindingError"
    assert outcome["mismatch"]["error"] == "CampaignBindingError"
    assert str(checkout / "backend" / "src" / "rtb" / "mcp" / "__main__.py") in stderr
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM operator_jobs").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM unattended_mission_budget_reservations").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM unattended_mission_effects").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM strategy_designs").fetchone() == (0,)
    finally:
        conn.close()


def _server_parameters(database: Path, root: Path, *, diagnostic_record: Path | None = None) -> StdioServerParameters:
    registry = root / "terminals.yaml"
    registry.write_text("terminals:\n  - id: research_01\n    path: C:/MT5/Research-01/terminal64.exe\n    mode: research\n", encoding="utf-8")
    profile_root = root / "config"
    profile_root.mkdir(exist_ok=True)
    profile = json.loads(json.dumps(_PROFILE))
    profile["optimization"]["axes"] = [{"name": "FastPeriod", "step": 1, "n_steps": 1}]
    profile["sensitivity"]["perturbations"] = [{"name": "FastPeriod", "step": 1, "n_steps": 1}]
    (profile_root / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
    helper = Path(__file__).parent / "helpers" / "unattended_mission_stdio_server.py"
    checkout = Path(__file__).resolve().parents[2]
    return StdioServerParameters(
        command=sys.executable,
        args=[str(helper), "--db", str(database), "--generation-root", str(root / "generation"),
              "--registry", str(registry), "--profile-root", str(profile_root), "--launch-record", str(root / "launch.txt")]
        + ([] if diagnostic_record is None else ["--diagnostic-record", str(diagnostic_record)]),
        cwd=checkout,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join((
                str(checkout / "backend" / "src"), str(checkout / "backend"),
            )),
        },
    )


async def _connected_happy_path(database: Path, root: Path, profile_id: int) -> tuple[str, str, str, dict[str, object]]:
    stderr = (root / "stderr.txt").open("w+", encoding="utf-8")
    try:
        async with stdio_client(_server_parameters(database, root), errlog=stderr) as (read, write):
            async with ClientSession(read, write) as session, asyncio.timeout(_TIMEOUT_SECONDS):
                await session.initialize()
                assert {"bind_campaign", "drive_candidate", "freeze_and_mint", "preview_unattended_mission"} <= {item.name for item in (await session.list_tools()).tools}
                bundle = _bundle(profile_id)
                authorization = {
                    "mission_digest": None,
                    "expires_at_utc": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                    "allow_final_oos": True,
                    "execution_budget": {
                        "model1_dispatches": 3,
                        "drive_admissions": 1,
                        "model4_revalidation_dispatches": 1,
                        "final_oos_dispatches": 1,
                        "global_transient_retries": 1,
                        "wall_clock_seconds": 3600,
                    },
                }
                preview = _payload(await session.call_tool("preview_unattended_mission", {"bundle": bundle}))
                assert preview["state"] == "PREVIEWED"
                authorization["mission_digest"] = preview["digest"]
                admitted = _payload(await session.call_tool("authorize_unattended_mission", {"bundle": bundle, "authorization": authorization}))
                mission_id, campaign_id, request_id = admitted["mission"]["mission_id"], admitted["campaign_id"], admitted["request_id"]
                assert isinstance(mission_id, str) and isinstance(campaign_id, str) and isinstance(request_id, str)
                assert _payload(await session.call_tool("bind_campaign", {"campaign_id": campaign_id}))["ok"] is True
                design = bundle["strategy_design"]
                assert isinstance(design, dict)
                design_id, candidate_id = "20260101-eurusd-h1-stdio-design-001", "20260101-eurusd-h1-stdio-candidate-001"
                advanced_request = _payload(await session.call_tool("advance_research_request", {"campaign_id": 1, "request_id": request_id, "design": design, "idempotency_key": "advance-001"}))
                assert advanced_request["ok"] is True, advanced_request
                register = _payload(await session.call_tool("register_strategy_design", {"design": design, "design_id": design_id, "campaign_id": 1, "request_id": request_id}))
                assert register["ok"] is True, register
                for tool, arguments in (
                    ("write_project_file", {"design_id": design_id, "relpath": "stdio-mission-design.mq5", "content": "// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE}),
                    ("compile_project", {"design_id": design_id}),
                    ("run_static_checks", {"design_id": design_id}),
                ):
                    response = _payload(await session.call_tool(tool, arguments))
                    assert response["ok"] is True, (tool, response)
                author = _payload(await session.call_tool("pull_unattended_mission_action", {"mission_id": mission_id}))["pending"]
                assert author["action"] == "AUTHOR_VERIFIED"
                for tool, arguments in (
                    ("run_smoke", {"design_id": design_id, "mission_id": mission_id, "idempotency_key": "smoke-001"}),
                    ("run_semantic", {"design_id": design_id, "mission_id": mission_id, "idempotency_key": "semantic-001"}),
                    ("freeze_and_mint", {"design_id": design_id, "campaign_id": campaign_id, "candidate_id": candidate_id, "generation": 0, "complexity_score": 1.0, "mission_id": mission_id, "idempotency_key": "mint-001"}),
                ):
                    response = _payload(await session.call_tool(tool, arguments))
                    assert response["ok"] is True, (tool, response)
                author.update({"result_sha256": "a" * 64, "result_kind": "accepted", "evidence_sha256": "b" * 64, "evidence_kind": "authoring"})
                assert _payload(await session.call_tool("submit_unattended_mission_result", author))["readiness"] == "authoring_verified"
                pipeline = _payload(await session.call_tool("pull_unattended_mission_action", {"mission_id": mission_id}))["pending"]
                assert pipeline["action"] == "PIPELINE_ADMITTED"
                drive = _payload(await session.call_tool("drive_candidate", {"candidate_id": candidate_id, "terminal_id": "research_01", "profile": "profile.json", "oos_spend_confirmed": True, "mission_id": mission_id, "idempotency_key": "drive-001"}))
                assert drive["ok"] is True, drive
                drive_job_id = drive["job_id"]
                assert isinstance(drive_job_id, str)
                progress = _payload(await session.call_tool(
                    "get_unattended_mission_progress", {"mission_id": mission_id}
                ))
                evidence = progress["native_pipeline_evidence_sha256"]
                pipeline.update({"result_sha256": "c" * 64, "result_kind": "accepted", "evidence_sha256": evidence, "evidence_kind": "native_pipeline_evidence"})
                terminal = _payload(await session.call_tool("submit_unattended_mission_result", pipeline))
                return mission_id, candidate_id, drive_job_id, terminal
    finally:
        stderr.close()


def test_connected_stdio_mission_authoring_mint_drive_and_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = tmp_path / "mission.sqlite3"
    db.connect(database).close()
    profile_id = _prepare_profile(database, monkeypatch)
    mission_id, candidate_id, drive_job_id, terminal = asyncio.run(
        _connected_happy_path(database, tmp_path, profile_id)
    )
    assert terminal["state"] == "REJECTED"
    assert HELPER_MARKER == "unattended-mission-stdio"
    launch_job_id, launch_candidate_id = (tmp_path / "launch.txt").read_text(
        encoding="utf-8"
    ).split(":", maxsplit=1)
    assert launch_job_id == drive_job_id
    assert launch_candidate_id == candidate_id
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone() == (1,)
        assert conn.execute("SELECT state FROM candidates WHERE candidate_id=?", (candidate_id,)).fetchone() == ("CANDIDATE_REJECTED",)
        before = conn.execute("SELECT count(*) FROM unattended_mission_effects").fetchone()[0]
        reservations = conn.execute("SELECT kind, count(*) FROM unattended_mission_budget_reservations GROUP BY kind ORDER BY kind").fetchall()
        assert reservations == [("DRIVE_ADMISSION", 1), ("MODEL1", 3)]
    finally:
        conn.close()
    # A fresh process observes the terminal projection and cannot replay any effect.
    async def restart() -> dict[str, object]:
        stderr = (tmp_path / "restart.stderr").open("w+", encoding="utf-8")
        try:
            async with stdio_client(_server_parameters(database, tmp_path), errlog=stderr) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return _payload(await session.call_tool("get_unattended_mission_progress", {"mission_id": mission_id}))
        finally:
            stderr.close()
    assert asyncio.run(restart())["state"] == "REJECTED"
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT count(*) FROM unattended_mission_effects").fetchone()[0] == before
        assert conn.execute("SELECT kind, count(*) FROM unattended_mission_budget_reservations GROUP BY kind ORDER BY kind").fetchall() == reservations
    finally:
        conn.close()


def test_public_stdio_native_inconclusive_is_terminal_insufficient_evidence_without_replay(
    tmp_path: Path,
) -> None:
    database = tmp_path / "native-inconclusive.sqlite3"
    db.connect(database).close()
    terminal = asyncio.run(_legacy_client(database, tmp_path / "generation", native_case="inconclusive"))

    conn = sqlite3.connect(database)
    try:
        state, exit_code, stdout, campaign_id, candidate_id = conn.execute(
            "SELECT state,exit_code,stdout,campaign_public_id,candidate_public_id FROM operator_jobs"
        ).fetchone()
        document = json.loads(stdout)
        assert (state, exit_code) == ("failed", 4)
        assert (document["kind"], document["exit_code"]) == ("INCONCLUSIVE", 4)
        assert (document["candidate_id"], document["campaign_id"]) == (candidate_id, campaign_id)
        assert document["failure"] == "insufficient_real_tick_history"
        before = tuple(conn.execute(query).fetchone()[0] for query in (
            "SELECT count(*) FROM operator_jobs",
            "SELECT count(*) FROM unattended_mission_budget_reservations",
            "SELECT count(*) FROM oos_results",
            "SELECT count(*) FROM unattended_mission_effects",
        ))
    finally:
        conn.close()

    mission_id = terminal["mission_id"]
    assert isinstance(mission_id, str)
    first = asyncio.run(_legacy_client(database, tmp_path / "generation", resume_id=mission_id))
    replay = asyncio.run(_legacy_client(database, tmp_path / "generation", resume_id=mission_id))
    assert terminal["state"] == first["state"] == replay["state"] == "INSUFFICIENT_EVIDENCE"
    assert terminal["measured_outcome"] == first["measured_outcome"] == replay["measured_outcome"] == "insufficient_real_tick_history"
    assert terminal["native_pipeline_evidence_sha256"] == first["native_pipeline_evidence_sha256"] == replay["native_pipeline_evidence_sha256"]

    conn = sqlite3.connect(database)
    try:
        after = tuple(conn.execute(query).fetchone()[0] for query in (
            "SELECT count(*) FROM operator_jobs",
            "SELECT count(*) FROM unattended_mission_budget_reservations",
            "SELECT count(*) FROM oos_results",
            "SELECT count(*) FROM unattended_mission_effects",
        ))
    finally:
        conn.close()
    assert after == before


def test_connected_stdio_model1_budget_exhaustion_stops_before_mint_diagnostic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "model1-exhaustion.sqlite3"
    diagnostic_record = tmp_path / "diagnostics.txt"
    db.connect(database).close()
    profile_id = _prepare_profile(database, monkeypatch)

    async def exercise() -> dict[str, object]:
        stderr = (tmp_path / "exhaustion.stderr").open("w+", encoding="utf-8")
        try:
            async with stdio_client(_server_parameters(database, tmp_path, diagnostic_record=diagnostic_record), errlog=stderr) as (read, write):
                async with ClientSession(read, write) as session, asyncio.timeout(_TIMEOUT_SECONDS):
                    await session.initialize()
                    bundle = _bundle(profile_id)
                    preview = _payload(await session.call_tool("preview_unattended_mission", {"bundle": bundle}))
                    admitted = _payload(await session.call_tool("authorize_unattended_mission", {"bundle": bundle, "authorization": {"mission_digest": preview["digest"], "expires_at_utc": (datetime.now(UTC) + timedelta(days=1)).isoformat(), "allow_final_oos": True, "execution_budget": {"model1_dispatches": 2, "drive_admissions": 1, "model4_revalidation_dispatches": 1, "final_oos_dispatches": 1, "global_transient_retries": 1, "wall_clock_seconds": 3600}}}))
                    mission_id, campaign_id, request_id = admitted["mission"]["mission_id"], admitted["campaign_id"], admitted["request_id"]
                    assert _payload(await session.call_tool("bind_campaign", {"campaign_id": campaign_id}))["ok"] is True
                    design = bundle["strategy_design"]
                    assert isinstance(design, dict)
                    design_id = "20260101-eurusd-h1-stdio-exhaustion-design-001"
                    assert _payload(await session.call_tool("advance_research_request", {"campaign_id": 1, "request_id": request_id, "design": design, "idempotency_key": "advance-exhaustion"}))["ok"] is True
                    assert _payload(await session.call_tool("register_strategy_design", {"design": design, "design_id": design_id, "campaign_id": 1, "request_id": request_id}))["ok"] is True
                    for tool, arguments in (("write_project_file", {"design_id": design_id, "relpath": "stdio-mission-design.mq5", "content": "// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE}), ("compile_project", {"design_id": design_id}), ("run_static_checks", {"design_id": design_id})):
                        response = _payload(await session.call_tool(tool, arguments))
                        assert response["ok"] is True, (tool, response)
                    author = _payload(await session.call_tool("pull_unattended_mission_action", {"mission_id": mission_id}))["pending"]
                    assert author["action"] == "AUTHOR_VERIFIED"
                    for tool, key in (("run_smoke", "smoke-exhaustion"), ("run_semantic", "semantic-exhaustion")):
                        response = _payload(await session.call_tool(tool, {"design_id": design_id, "mission_id": mission_id, "idempotency_key": key}))
                        assert response["ok"] is True, (tool, response)
                    return _payload(await session.call_tool("freeze_and_mint", {"design_id": design_id, "campaign_id": campaign_id, "candidate_id": "20260101-eurusd-h1-stdio-exhaustion-candidate-001", "generation": 0, "complexity_score": 1.0, "mission_id": mission_id, "idempotency_key": "mint-exhaustion"}))
        finally:
            stderr.close()

    exhausted = asyncio.run(exercise())
    assert exhausted["status"] == "error"
    assert diagnostic_record.read_text(encoding="utf-8") == "1"
    assert not (tmp_path / "launch.txt").exists()
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT count(*) FROM candidates").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM unattended_mission_budget_reservations WHERE kind='MODEL1'").fetchone() == (2,)
    finally:
        conn.close()
