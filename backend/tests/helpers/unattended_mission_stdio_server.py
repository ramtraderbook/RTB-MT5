"""Test-only stdio host for the connected unattended-mission MCP surface."""
# ruff: noqa: E501
from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import anyio

from rtb.flow.authoring import AuthoringWorkspace
from rtb.flow.verification import (
    VerificationDeps,
    VerificationWorkspace,
    read_workspace_kernel_version,
)
from rtb.mcp.__main__ import _serve
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.research_workflow import ResearchWorkflowContext
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.session import (
    LiveResearchSession,
    LiveResearchSessionRef,
    ResearchBindingValues,
    ResearchSessionInfrastructure,
)
from rtb.mcp.verification import VerificationContext
from rtb.operator_jobs import admission
from rtb.registry.loader import load_registry
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.strategy_library.preview import default_library_artifact_root

HELPER_MARKER = "unattended-mission-stdio"


class _NoExternalConnection:
    def ensure_connected(self) -> None:
        raise AssertionError("connected stdio flow must not use MT5 read tools")

    def disconnect(self) -> None:
        return None


def _unexpected_external_effect(*_args, **_kwargs):
    raise AssertionError("legacy mission stdio acceptance must not invoke verification boundaries")


def _legacy_server(database: Path, generation_root: Path) -> tuple[RtbMcpServer, object]:
    conn = db.connect(database, check_same_thread=False)
    generation_root.mkdir(parents=True, exist_ok=True)
    kernel_root = generation_root / "kernel"
    kernel_root.mkdir(exist_ok=True)
    binding = BoundCampaign(row_id=0, public_id="stdio-mission-bound")
    authoring = AuthoringContext(AuthoringWorkspace(conn, generation_root, kernel_root), lambda: datetime.now(UTC).isoformat(), binding)
    verification = VerificationContext(
        VerificationWorkspace(conn, generation_root, kernel_root),
        VerificationDeps(_unexpected_external_effect, _unexpected_external_effect, _unexpected_external_effect),
        lambda: datetime.now(UTC).isoformat(), lambda *_args: None, binding,
    )
    cfg = TerminalConfig(id="stdio-mission-research", path="C:/test-only/terminal64.exe", mode=Mode.RESEARCH, installed=False)
    return RtbMcpServer(cfg, _NoExternalConnection(), authoring_context=authoring, verification_context=verification), conn


def _compile(source: Path) -> Path:
    output = source.with_suffix(".ex5")
    output.write_bytes(b"connected-stdio-fake-ex5")
    return output


def _smoke(*_args, **_kwargs):
    from rtb.flow.deps import SmokeReport

    return lambda _ex5, _inputs: SmokeReport(passed=True, trades=3)


def _diagnostic(record: Path | None = None, *_args, **_kwargs):
    # The repository fixture design uses this condition and needs two bars.
    def run(ex5, _inputs):
        version = read_workspace_kernel_version(Path(ex5).parent.parent)
        if record is not None:
            count = int(record.read_text(encoding="utf-8")) if record.exists() else 0
            record.write_text(str(count + 1), encoding="utf-8")
        return "\n".join((
            f"RTB|{version}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{version}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        ))
    return run


def _now_utc_iso() -> str:
    # Match the production clock accepted by persisted smoke evidence.
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _initial_live(conn, generation_root: Path, kernel_root: Path, diagnostic_record: Path | None = None) -> LiveResearchSession:
    binding = BoundCampaign(row_id=0, public_id="stdio-unbound")
    workspace = AuthoringWorkspace(conn, generation_root, kernel_root)
    verification_workspace = VerificationWorkspace(conn, generation_root, kernel_root)
    values = ResearchBindingValues("stdio-unbound", "EURUSD", "H1", "2024-01-01", "2024-01-02", 1, "C:/stdio")
    deps = VerificationDeps(compile_fn=_compile, smoke_fn=_smoke(), diagnostic_backtest_fn=_diagnostic(diagnostic_record))
    return LiveResearchSession(
        binding=binding, values=values,
        authoring_context=AuthoringContext(workspace=workspace, now_fn=_now_utc_iso, campaign=binding),
        request_context=None,  # type: ignore[arg-type]
        verification_context=VerificationContext(workspace=verification_workspace, deps=deps, now_fn=_now_utc_iso, usage_fn=lambda *_args: None, campaign=binding),
        compile_fn=_compile, smoke_fn=deps.smoke_fn, diagnostic_fn=deps.diagnostic_backtest_fn,
        verification_deps=deps, report_sink=None, run_identity=None,
    )


def _recording_launch(database: Path, record: Path):
    def launch(_db_path: Path, _job_id: str, _arguments: tuple[str, ...]) -> None:
        conn = db.connect(database, check_same_thread=False)
        try:
            job = conn.execute(
                "SELECT candidate_public_id FROM operator_jobs WHERE id=?", (_job_id,)
            ).fetchone()
            assert job is not None
            mission = conn.execute(
                "SELECT mission_id, final_oos_effect_id FROM unattended_mission_drive_bindings WHERE operator_job_id=?", (_job_id,)
            ).fetchone()
            final_oos = conn.execute(
                "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND effect_id=? AND kind='FINAL_OOS' AND state='DISPATCHED'", mission
            ).fetchone() if mission is not None else None
            assert mission is not None and final_oos is not None, "launch occurred before durable mission/OOS facts"
            record.write_text(f"{_job_id}:{job[0]}", encoding="utf-8")
            OperatorJobRepository(conn).finish(_job_id, state="succeeded", exit_code=0, stdout="", stderr="")
            conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE candidate_id=?", (job[0],))
            conn.commit()
        finally:
            conn.close()
    return launch


def _server(database: Path, generation_root: Path, registry_path: Path, profile_root: Path, launch_record: Path, diagnostic_record: Path | None = None) -> tuple[RtbMcpServer, object]:
    # This subprocess uses a fake launcher and must not inspect real terminals.
    admission.list_terminal_processes = lambda: ()
    conn = db.connect(database, check_same_thread=False)
    generation_root.mkdir(parents=True, exist_ok=True)
    kernel_root = Path(__file__).resolve().parents[3] / "backend" / "mql5" / "kernel"
    infrastructure = ResearchSessionInfrastructure(
        conn=conn, approved=object(), binding_path=generation_root / "active-research.json",
        workspace_root=generation_root, kernel_root=kernel_root, report_base_url="", reports_enabled=False,
        now_fn=_now_utc_iso,
        # The production sibling rule, under this test's own generation root:
        # never the real program library, which outlives every test.
        library_artifact_root=default_library_artifact_root(generation_root),
        compile_factory=lambda *_args, **_kwargs: _compile,
        smoke_factory=_smoke, diagnostic_factory=lambda *_args, **_kwargs: _diagnostic(diagnostic_record),
    )
    live = LiveResearchSessionRef(_initial_live(conn, generation_root, kernel_root, diagnostic_record))
    cfg = TerminalConfig(id="research_01", path="C:/test-only/terminal64.exe", mode=Mode.RESEARCH, installed=False)
    workflow = ResearchWorkflowContext(
        conn=conn, now_fn=_now_utc_iso, live_session=live,
        session_infrastructure=infrastructure, binding_path=infrastructure.binding_path,
        registry=load_registry(registry_path), db_path=database, registry_path=registry_path,
        pipeline_profile_root=profile_root, launch_fn=_recording_launch(database, launch_record),
    )
    return RtbMcpServer(cfg, _NoExternalConnection(), authoring_context=live.current().authoring_context,
                        verification_context=live.current().verification_context,
                        research_workflow_context=workflow, live_session=live), conn


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--generation-root", type=Path, required=True)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--profile-root", type=Path)
    parser.add_argument("--launch-record", type=Path)
    parser.add_argument("--diagnostic-record", type=Path)
    args = parser.parse_args()
    if args.registry is None or args.profile_root is None or args.launch_record is None:
        server, conn = _legacy_server(args.db, args.generation_root)
    else:
        server, conn = _server(args.db, args.generation_root, args.registry, args.profile_root, args.launch_record, args.diagnostic_record)
    try:
        anyio.run(_serve, server.mcp_server)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
