"""Test-only stdio host for the production unattended-mission MCP surface.

It deliberately constructs the production ``RtbMcpServer`` and serves it through
production ``rtb.mcp.__main__._serve``. The connection and verification seams are
inert fakes because this acceptance harness exercises mission persistence only;
no MT5 module, process inventory, compiler, or tester is imported or invoked.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import anyio

from rtb.flow.authoring import AuthoringWorkspace
from rtb.flow.verification import VerificationDeps, VerificationWorkspace
from rtb.mcp.__main__ import _serve
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.verification import VerificationContext
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db

HELPER_MARKER = "unattended-mission-stdio"


class _NoExternalConnection:
    """The mission tools never reach terminal reads; fail loudly if that changes."""

    def ensure_connected(self) -> None:
        raise AssertionError("mission stdio acceptance test must not connect to MT5")

    def disconnect(self) -> None:
        return None


def _unexpected_external_effect(*_args, **_kwargs):
    raise AssertionError("mission stdio acceptance test must not invoke verify boundaries")


def _server(database: Path, generation_root: Path) -> tuple[RtbMcpServer, object]:
    # Match the production MCP composition root: SDK tool dispatch runs in
    # a worker thread and RtbMcpServer serializes this shared connection.
    conn = db.connect(database, check_same_thread=False)
    generation_root.mkdir(parents=True, exist_ok=True)
    kernel_root = generation_root / "kernel"
    kernel_root.mkdir(exist_ok=True)
    binding = BoundCampaign(row_id=0, public_id="stdio-mission-bound")
    authoring = AuthoringContext(
        workspace=AuthoringWorkspace(conn, generation_root, kernel_root),
        now_fn=lambda: datetime.now(UTC).isoformat(),
        campaign=binding,
    )
    verification = VerificationContext(
        workspace=VerificationWorkspace(conn, generation_root, kernel_root),
        deps=VerificationDeps(
            compile_fn=_unexpected_external_effect,
            smoke_fn=_unexpected_external_effect,
            diagnostic_backtest_fn=_unexpected_external_effect,
        ),
        now_fn=lambda: datetime.now(UTC).isoformat(),
        usage_fn=_unexpected_external_effect,
        campaign=binding,
    )
    return (
        RtbMcpServer(
            TerminalConfig(
                id="stdio-mission-research",
                path="C:/test-only/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=False,
            ),
            _NoExternalConnection(),
            authoring_context=authoring,
            verification_context=verification,
        ),
        conn,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--generation-root", type=Path, required=True)
    args = parser.parse_args()
    server, conn = _server(args.db, args.generation_root)
    try:
        anyio.run(_serve, server.mcp_server)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
