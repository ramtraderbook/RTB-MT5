from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

import rtb.mcp.__main__ as mcp_main
from rtb.flow.errors import GenerationConfigError
from rtb.storage import db
from rtb.storage.evidence import ProfessionalAttemptRepository
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.storage.schema import apply_migrations
from rtb.tester.receipt import ReservationIdentity


@pytest.mark.parametrize("flag", ["--prior-sources", "--operational-db"])
def test_empty_prior_path_is_rejected(flag, capsys):
    with pytest.raises(SystemExit) as exc:
        mcp_main.main(["--terminal-id", "research_01", "--db", "unused",
                       "--registry", "unused", flag, ""])
    assert exc.value.code == 2
    assert flag in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--prior-sources", "--operational-db"])
def test_audit_launch_refuses_prior_lookup_flags(tmp_path, capsys, flag):
    database = tmp_path / "audit.db"
    db.connect(database).close()
    registry = tmp_path / "terminals.yaml"
    registry.write_text(
        "terminals:\n  - id: audit_01\n    path: C:/MT5/terminal64.exe\n"
        "    mode: audit_readonly\n", encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exc:
        mcp_main.main(["--terminal-id", "audit_01", "--db", str(database),
                       "--registry", str(registry), flag, str(tmp_path / "unused")])
    assert exc.value.code == 2
    assert flag in capsys.readouterr().err


def _reservation() -> ReservationIdentity:
    return ReservationIdentity(
        candidate_id="cand-1",
        campaign_id="camp-1",
        design_sha256="d" * 64,
        code_sha256="c" * 64,
        campaign_profile_sha256="b" * 64,
        requested_profile_sha256="e" * 64,
        causal_authority_sha256="a" * 64,
        terminal_id="research_01",
        terminal_build=6000,
        dataset_sha256="f" * 64,
        model=4,
        requested_period="H1",
        requested_parameters_json="{}",
        requested_window_from_utc="2026-08-14T00:00:00Z",
        requested_window_to_utc="2026-08-15T00:00:00Z",
    )


def _drive_arguments(path: Path) -> tuple[str, ...]:
    return (
        sys.executable,
        "-m",
        "rtb.orchestrator",
        "--candidate-id",
        "cand-1",
        "--db",
        str(path.resolve()),
        "--registry",
        str((path.parent / "terminals.yaml").resolve()),
        "--terminal-id",
        "research_01",
        "--config",
        str((path.parent / "pipeline.json").resolve()),
        "--symbol",
        "EURUSD",
        "--period",
        "H1",
        "--tick-pin-terminal-dir",
        str(path.parent.resolve()),
        "--oos-spend-confirmed",
        "true",
    )


def test_real_module_cold_start_exposes_unbound_mission_tools(tmp_path: Path) -> None:
    """Production stdio regression; MT5/compiler/tester boundaries are not reached."""
    database = tmp_path / "cold-start.sqlite3"
    db.connect(database).close()
    registry = tmp_path / "terminals.yaml"
    registry.write_text(
        "terminals:\n"
        "  - id: research_01\n"
        "    path: C:/MT5/Research-01/terminal64.exe\n"
        "    mode: research\n",
        encoding="utf-8",
    )
    checkout = Path(__file__).resolve().parents[2]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((
        str(checkout / "backend" / "src"), str(checkout / "backend"),
    ))}

    binding_path = tmp_path / "active-research.json"
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m", "rtb.mcp", "--terminal-id", "research_01", "--db", str(database),
            "--registry", str(registry), "--no-active-binding", "--active-binding",
            str(binding_path), "--workspace-root", str(tmp_path / "generation"),
        ],
        cwd=checkout,
        env=env,
    )

    async def exercise() -> set[str]:
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stderr:
            async with stdio_client(parameters, errlog=stderr) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return {tool.name for tool in (await session.list_tools()).tools}

    tools = asyncio.run(exercise())

    assert {"preview_unattended_mission", "authorize_unattended_mission", "bind_campaign"} <= tools
    assert {
        "register_strategy_design", "compile_project", "run_smoke", "freeze_and_mint",
        "drive_candidate",
    } <= tools
    assert database.exists()
    assert not binding_path.exists()
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT count(*) FROM campaigns").fetchone() == (0,)
    finally:
        conn.close()


def _research_argv(db_path: Path, registry_path: Path, workspace_root: Path) -> list[str]:
    return [
        "--terminal-id", "research_01",
        "--db", str(db_path),
        "--registry", str(registry_path),
        "--no-active-binding",
        "--campaign-id", "camp-1",
        "--symbol", "EURUSD",
        "--period", "H1",
        "--from-date", "2024-04-02",
        "--to-date", "2024-04-03",
        "--min-trades", "1",
        "--staging-root", "C:/MT5/Research-01/staging",
        "--workspace-root", str(workspace_root),
    ]


def test_profile_bound_authoring_capital_comes_from_the_persisted_selected_profile(
    monkeypatch
) -> None:
    campaign = type("Campaign", (), {"id": 41})()
    captured: dict[str, object] = {}

    class _Profiles:
        def __init__(self, conn) -> None:
            captured["conn"] = conn

        def project_for_campaign(self, campaign_id: int):
            captured["campaign_id"] = campaign_id
            return type("Projection", (), {"profile_id": 17})()

        def runtime_projection(self, profile_id: int):
            captured["profile_id"] = profile_id
            return type(
                "RuntimeProjection",
                (),
                {
                    "runtime_profile": type(
                        "Profile", (), {"deposit": 25_000.0}
                    )()
                },
            )()

    monkeypatch.setattr(mcp_main, "ExecutionProfileRepository", _Profiles)

    assert mcp_main._authoring_deposit_for_campaign_or_exit(object(), campaign) == 25_000.0
    assert captured == {"conn": captured["conn"], "campaign_id": 41, "profile_id": 17}


def test_profile_bound_adapter_factories_bind_both_deposits_and_reject_overrides(
    monkeypatch
) -> None:
    def _smoke_factory(*_args, **kwargs):
        return kwargs

    def _diagnostic_factory(*_args, **kwargs):
        return kwargs

    monkeypatch.setattr(mcp_main, "make_real_smoke_fn", _smoke_factory)
    monkeypatch.setattr(mcp_main, "make_real_diagnostic_fn", _diagnostic_factory)
    assert mcp_main._authoring_adapter_factories(None) == (
        _smoke_factory,
        _diagnostic_factory,
    )
    smoke_factory, diagnostic_factory = mcp_main._authoring_adapter_factories(25_000.0)

    assert smoke_factory() == {"deposit": 25_000.0}
    assert diagnostic_factory() == {"deposit": 25_000.0}
    with pytest.raises(GenerationConfigError, match="deposit"):
        smoke_factory(deposit=10_000.0)


def test_now_utc_iso_is_canonical_utc() -> None:
    timestamp = mcp_main._now_utc_iso()

    assert timestamp.endswith("Z")
    assert datetime.fromisoformat(timestamp.replace("Z", "+00:00")).tzinfo is UTC


def test_now_utc_iso_preserves_microseconds(monkeypatch) -> None:
    instant = datetime(2026, 8, 14, 12, 34, 56, 123456, tzinfo=UTC)

    class FixedDatetime:
        @staticmethod
        def now(tz):
            assert tz is UTC
            return instant

    monkeypatch.setattr(mcp_main, "datetime", FixedDatetime)

    assert mcp_main._now_utc_iso() == "2026-08-14T12:34:56.123456Z"


def test_bootstrap_release_professional_attempt_claim_uses_canonical_timestamp(
    tmp_path: Path, fake_mt5, monkeypatch
) -> None:
    db_path = tmp_path / "release.db"
    conn = db.connect(db_path)
    apply_migrations(conn)
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'camp-1','{}','{\"max_candidates\":10}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01',"
        "'2024-03-01','2024-04-01','ACTIVE','2024-01-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{}',1,0,1,1.0,'2024-01-01T00:00:00Z')"
    )
    attempts = ProfessionalAttemptRepository(conn)
    jobs = OperatorJobRepository(conn)
    started_at = "2026-09-02T14:31:32.198288Z"
    dispatched_at = claimed_at = "2026-09-02T14:31:33Z"
    finished_at = "2026-09-02T15:01:19.526067Z"
    job = jobs.create(
        kind="drive",
        candidate_public_id="cand-1",
        campaign_public_id="camp-1",
        terminal_id="research_01",
        arguments=_drive_arguments(db_path),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    jobs.mark_running(
        job.id,
        pid=41,
        process_started_at_utc=started_at,
        executable=sys.executable,
        fingerprint="f" * 64,
    )
    attempt = attempts.reserve_durable(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_reservation(),
        dispatched_at_utc=dispatched_at,
    )
    attempts._conn.execute(
        "UPDATE professional_stage_attempts SET execution_claim_token=?,"
        "execution_claimed_at_utc=? WHERE attempt_id=?",
        ("c" * 64, claimed_at, attempt.attempt_id),
    )
    conn.commit()
    monkeypatch.setattr("rtb.storage.operator_jobs._now", lambda: finished_at)
    jobs.finish(
        job.id,
        state="lost",
        exit_code=1,
        stdout="",
        stderr="",
        error="persisted owner is absent; kill-on-close ended its tree",
    )
    registry_path = tmp_path / "terminals.yaml"
    registry_path.write_text(
        "terminals:\n"
        "  - id: research_01\n"
        "    path: C:/MT5/Research-01/terminal64.exe\n"
        "    mode: research\n"
        "    installed: true\n",
        encoding="utf-8",
    )

    server, connection = mcp_main._bootstrap(
        _research_argv(db_path, registry_path, tmp_path / "workspace"),
        mt5_api_factory=lambda: fake_mt5,
    )
    try:
        payload = json.loads(server.dispatch("release_professional_attempt_claim", {
            "attempt_id": attempt.attempt_id,
            "operator_job_id": job.id,
            "actor": "operator@example.test",
            "idempotency_key": "release-1",
        })[0].text)
    finally:
        connection.disconnect()

    assert payload["status"] == "released", payload["message"]
    released_at = payload["released_at_utc"]
    assert released_at.endswith("Z")
    parsed_release = datetime.fromisoformat(released_at)
    assert parsed_release.tzinfo is UTC
    assert parsed_release > datetime.fromisoformat(finished_at)
    fractional_seconds = released_at.removesuffix("Z").partition(".")[2]
    assert len(fractional_seconds) == 6
    assert fractional_seconds.isdigit()
