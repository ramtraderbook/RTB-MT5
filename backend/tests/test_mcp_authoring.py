"""Tests for the `rtb.mcp.authoring` adapter + the `rtb.mcp.server`
`authoring_context` seam (change `rtb-flow-generation-front`, Slice
4b-i-b) -- registration, fail-closed injection, dispatch routing to the
pure `rtb.flow.authoring` functions, typed-error-to-TextContent mapping,
and the MT5-connection-untouched proof for the four authoring handlers.

Mirrors `test_mcp_server.py`'s own fixture style (`fake_mt5`,
`_connected()`, `_CallCountingMT5Spy`) -- duplicated locally rather than
cross-imported, matching this codebase's established small-per-module-
fixture convention (`_terminal_config` is likewise duplicated across
`test_permissions.py`/`test_mcp_server.py`)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

import pytest

import rtb.mcp.authoring as mcp_authoring_module
from rtb.campaign.limits import CampaignUsage
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.verification import VerificationDeps, VerificationWorkspace
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.research_workflow import build_research_workflow_tool_definitions
from rtb.mcp.server import AuthoringContextMissingError, RtbMcpServer
from rtb.mcp.verification import VerificationContext
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.errors import StorageError, StrategyDesignStateError, TransactionLockError

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_KNOWN_RESEARCH_TOOL_NAMES = frozenset(
    {
        "read_account",
        "read_history",
        "read_market",
        "compile",
        "backtest",
        "optimize",
        "register_strategy_design",
        "list_project_files",
        "read_project_file",
        "write_project_file",
        "check_prior_attempts",
        "submit_research_request",
        "get_research_request",
        "list_research_requests",
        "advance_research_request",
        "get_unattended_mission_progress",
        "preview_unattended_mission",
        "authorize_unattended_mission",
        "pull_unattended_mission_action",
        "submit_unattended_mission_result",
        "reconcile_unattended_mission",
        "compile_project",
        "run_static_checks",
        "run_smoke",
        "run_semantic",
        "freeze_and_mint",
        "grant_post_mint_validation",
    }
)


def _connected(fake_mt5) -> MT5Connection:
    conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None, installed=True))
    conn.connect()
    return conn


class _CallCountingMT5Spy:
    """Wraps a `FakeMT5` double and counts every call actually made
    through it -- duplicated from `test_mcp_server.py`'s own fixture of
    the same name/shape (used there to prove the declaration-only
    handlers never touch the underlying MT5 double; used here to prove
    the same of the four authoring handlers)."""

    def __init__(self, target: object) -> None:
        self._target = target
        self.call_count = 0

    def __getattr__(self, name: str) -> object:
        attr = getattr(self._target, name)
        if not callable(attr):
            return attr

        def _counted(*args: object, **kwargs: object) -> object:
            self.call_count += 1
            return attr(*args, **kwargs)

        return _counted


def _terminal_config(mode: Mode, terminal_id: str) -> TerminalConfig:
    return TerminalConfig(
        id=terminal_id, path="C:/MT5/x/terminal64.exe", mode=mode, installed=False
    )


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "camp_mcp_authoring",
    limits: dict[str, float] | None = None,
):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS if limits is None else limits,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


# The campaign every context in this module is BOUND to (change
# `mcp-campaign-bound-window`): `register_strategy_design` now refuses a
# `campaign_id` argument that does not name it. Two literals rather than
# a value threaded from `_make_campaign()`, because every test here that
# relies on this default creates the BOUND campaign FIRST through that
# helper -- so its row id is always 1 and its public id is always this
# default's, even for a test that goes on to create a SECOND campaign
# afterward (see `TestDesignKeyedToolsRefuseAnotherCampaignsDesign.
# _two_campaigns` below, which does exactly that while still relying on
# this default). A test only needs its own `campaign=` when the campaign
# it wants BOUND is not the first one this helper creates -- e.g. it
# overrides `campaign_id` on that first call, or it wants a later-created
# campaign to be the bound one.
_BOUND_CAMPAIGN = BoundCampaign(row_id=1, public_id="camp_mcp_authoring")


def _authoring_context(
    conn: sqlite3.Connection, tmp_path: Path, *, campaign: BoundCampaign = _BOUND_CAMPAIGN
) -> AuthoringContext:
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    return AuthoringContext(
        workspace=workspace, now_fn=lambda: "2020-02-01T00:00:00Z", campaign=campaign
    )


def _unused_verify_fn(*args: object, **kwargs: object) -> object:
    raise NotImplementedError("not exercised by these authoring-focused tests")


def _verification_context(
    conn: sqlite3.Connection, tmp_path: Path, *, campaign: BoundCampaign = _BOUND_CAMPAIGN
) -> VerificationContext:
    """A minimal, unused-unless-invoked `VerificationContext` -- change
    `rtb-flow-generation-front`, Slice 4b-ii: every `research`-mode
    `RtbMcpServer` construction in this file now ALSO requires one, since
    `Capability.VERIFY_STRATEGY`/`Capability.MINT_CANDIDATE` are granted
    to `research` unconditionally and `RtbMcpServer.__init__` fails
    closed without it. None of the tests below actually dispatch a
    verify/mint tool."""
    workspace = VerificationWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    deps = VerificationDeps(
        compile_fn=_unused_verify_fn,
        smoke_fn=_unused_verify_fn,
        diagnostic_backtest_fn=_unused_verify_fn,
    )
    return VerificationContext(
        workspace=workspace,
        deps=deps,
        now_fn=lambda: "2020-02-01T00:00:00Z",
        campaign=campaign,
        usage_fn=lambda campaign, design, inputs: CampaignUsage(
            candidate_count=1,
            generation=inputs.generation,
            optimization_passes=0,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=inputs.complexity_score,
        ),
    )


def _design_payload(strategy_id: str = "mcp-authoring-design-01") -> dict[str, object]:
    """A plain JSON-shaped dict -- exactly what an MCP client sends as
    the `design` tool argument, mirroring the realistic `dict`-args
    dispatch path rather than a pre-constructed `StrategyDesign`."""
    return {
        "schema_version": 1,
        "strategy_id": strategy_id,
        "market": {"symbol": "EURUSD", "timeframe": "M15"},
        # T4b: the new-registration direction gate refuses an undeclared
        # design, so this payload declares the direction it already states.
        # LONG is named from this fixture's OWN text -- the behavior is a
        # long RSI entry and its acceptance example expects "opens long" --
        # never as a universal default for every design.
        "declared_directions": ["LONG"],
        "behavior": "Buys on RSI oversold cross.",
        "signals": {"entry_description": "RSI(14) < 30", "exit_description": "RSI(14) > 70"},
        # B3 (cross-agent Judgment Day round 1, design.md § "B3",
        # tasks.md 2.2): a `fixed_cash_risk` design must declare at
        # least one of `min_lot`/`max_lot` -- UPDATED here (this payload
        # used to declare neither) so this module's tests keep
        # constructing a genuinely VALID design.
        "risk": {"mode": "fixed_cash_risk", "risk_per_trade": 100.0, "max_lot": 1.0},
        "execution": {"evaluate_on": "closed_bar", "max_positions": 1},
        "required_capabilities": [],
        "parameters": [
            {
                "name": "FastPeriod",
                "type": "int",
                "default": 10,
                "minimum": 2,
                "maximum": 50,
                "step": 1,
                "optimizable": True,
            }
        ],
        "assumptions": ["spread < 2 pips"],
        "acceptance_examples": [
            {"example_id": "ex1", "given": "RSI drops below 30", "expect": "opens long"}
        ],
    }


def _result_payload(result: list) -> dict[str, object]:
    combined_text = " ".join(item.text for item in result)
    return json.loads(combined_text)


def _research_server(
    fake_mt5, conn: sqlite3.Connection, tmp_path: Path, *, terminal_id: str
) -> RtbMcpServer:
    return RtbMcpServer(
        _terminal_config(Mode.RESEARCH, terminal_id),
        _connected(fake_mt5),
        authoring_context=_authoring_context(conn, tmp_path),
        verification_context=_verification_context(conn, tmp_path),
    )


@pytest.mark.parametrize("index_failure", (False, True, "production"))
def test_source_write_indexes_or_reports_truthful_partial_failure(
    fake_mt5, tmp_path, index_failure
):
    from dataclasses import replace

    from rtb.strategy_library.catalogue import project_catalogue
    from rtb.strategy_library.origins import register_origin_workspace

    durable = db.connect(tmp_path / "index.db")
    try:
        campaign = _make_campaign(durable)
        base = _authoring_context(durable, tmp_path)
        artifacts = tmp_path / "strategy-library"
        calls = []
        if index_failure == "production":
            from rtb.mcp.session import (
                ResearchBindingValues,
                ResearchSessionInfrastructure,
                build_live_research_session,
            )

            infrastructure = ResearchSessionInfrastructure(
                conn=durable, approved=object(), binding_path=tmp_path / "binding.json",
                workspace_root=base.workspace.workspace_root, kernel_root=DEFAULT_KERNEL_ROOT,
                library_artifact_root=artifacts, report_base_url="", reports_enabled=False,
                now_fn=base.now_fn, compile_factory=lambda *_args: _unused_verify_fn,
                smoke_factory=lambda *_args, **_kwargs: _unused_verify_fn,
                diagnostic_factory=lambda *_args, **_kwargs: _unused_verify_fn,
            )
            base = build_live_research_session(
                infrastructure, campaign, min_trades=1, staging_root=str(tmp_path / "stage"),
                startup_values=ResearchBindingValues(
                    campaign.campaign_id, "EURUSD", "H1", "2020-01-01", "2020-12-31",
                    1, str(tmp_path / "stage"),
                ),
            ).authoring_context
            assert not artifacts.exists()
        production_index = base.after_source_write

        def index_source():
            calls.append(True)
            if index_failure is True:
                raise RuntimeError("DO_NOT_EXPOSE_INDEX_DETAILS")
            if index_failure == "production":
                assert production_index is not None
                return production_index()
            register_origin_workspace(
                conn=durable, artifact_root=artifacts, workspace_root=base.workspace.workspace_root
            )

        ctx = replace(base, after_source_write=index_source)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "source_index"), _connected(fake_mt5),
            authoring_context=ctx, verification_context=_verification_context(durable, tmp_path),
        )
        design_id = "20261030-source-index-001"
        registered = _result_payload(server.dispatch("register_strategy_design", {
            "design": _design_payload("index-strategy"), "design_id": design_id,
            "campaign_id": campaign.id,
        }))
        assert registered["status"] == "DRAFTED"
        changes = durable.total_changes
        refused = _result_payload(server.dispatch("write_project_file", {
            "design_id": design_id, "relpath": "../refused.mq5", "content": "// no",
        }))
        assert refused["ok"] is False
        assert calls == []
        assert not artifacts.exists()
        assert durable.total_changes == changes
        empty = _result_payload(server.dispatch("write_project_file", {
            "design_id": design_id, "relpath": "empty.mq5", "content": "",
        }))
        assert empty == {"ok": True, "relpath": "empty.mq5", "bytes_written": 0}
        assert calls == []
        assert not artifacts.exists()
        assert durable.total_changes == changes
        source = "// authored without compilation\n"
        written = _result_payload(server.dispatch("write_project_file", {
            "design_id": design_id, "relpath": "different-name.mq5", "content": source,
        }))
        assert calls == [True]
        assert durable.total_changes == changes
        readback = _result_payload(server.dispatch("read_project_file", {
            "design_id": design_id, "relpath": "Experts/different-name.mq5",
        }))
        assert readback["content"] == source
        assert "DO_NOT_EXPOSE_INDEX_DETAILS" not in json.dumps(written)
        if index_failure is True:
            assert written == {
                "ok": False, "status": "error", "error": "CatalogueIndexUnavailable",
                "message": "Source was written, but catalogue indexing failed; "
                           "inspect the catalogue before retrying.",
                "source_written": True, "catalogue_visibility": "unavailable",
                "relpath": "different-name.mq5", "bytes_written": len(source.encode()),
            }
            assert not artifacts.exists()
        else:
            assert written == {"ok": True, "relpath": "different-name.mq5",
                               "bytes_written": len(source.encode())}
            (group,) = project_catalogue(
                durable, artifact_root=artifacts, kernel_root=DEFAULT_KERNEL_ROOT
            ).to_document()["strategies"]
            assert group["library_strategy_id"] == f"strategy-{design_id}"
            assert group["authorship"] == "authored_draft"
            assert group["versions"] == []
            assert group["workspace_directory"] == str(
                (base.workspace.workspace_root / design_id).resolve()
            )
            from fastapi.testclient import TestClient

            from rtb.api.app import create_app
            from rtb.api.deps import ApiSettings
            from rtb.reporting.pipeline_summary import render_ea_reference

            app = create_app(ApiSettings(
                db_path=tmp_path / "index.db", registry_path=tmp_path / "terminals.yaml",
                generation_root=base.workspace.workspace_root,
            ))
            with TestClient(app, base_url="http://127.0.0.1") as client:
                response = client.get("/strategy-library?include_sources=true")
            assert response.status_code == 200, response.text
            assert response.json() == {
                "partial": False, "strategies": [group], "unavailable_origins": [],
            }
            assert "authored without compilation" not in response.text
            assert durable.total_changes == changes
            assert render_ea_reference(
                {"events": [{"event": "response", "stage": "write",
                             "tool": "write_project_file", "payload": written}]},
                design_id=design_id, source_relpath="different-name.mq5",
                source_bytes=len(source.encode()),
            ) == (f"EA reference: authored {design_id} "
                  "(source written; publication not recorded)\nEA catalogue: /strategies")
    finally:
        durable.close()


@pytest.mark.parametrize("raw", [b"a\r\nb\r\n", b"a\nb\n", b"a\rb\r"])
def test_read_snapshot_dispatch(fake_mt5, conn, tmp_path, monkeypatch, raw):
    campaign = _make_campaign(conn)
    server = _research_server(fake_mt5, conn, tmp_path, terminal_id="snapshot")
    design_id = "20260804-snapshot-01"
    registered = _result_payload(server.dispatch("register_strategy_design", {
        "design": _design_payload(design_id), "design_id": design_id,
        "campaign_id": campaign.id,
    }))
    assert registered["status"] == "DRAFTED"
    target = tmp_path / "generation" / design_id / "Experts" / "old.mq5"
    written = _result_payload(server.dispatch("write_project_file", {
        "design_id": design_id, "relpath": "old.mq5", "content": raw.decode(),
    }))
    assert written["bytes_written"] == len(raw)
    assert target.read_bytes() == raw
    original = Path.read_bytes
    reads = []

    def counted(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", counted)
    args = {"design_id": design_id, "relpath": "Experts/old.mq5"}
    proof = _result_payload(server.dispatch("read_project_file", {
        **args, "include_sha256": True,
    }))
    assert proof == {"ok": True, "relpath": args["relpath"], "content": "a\nb\n",
                     "source_sha256": hashlib.sha256(raw).hexdigest()}
    assert reads == [target]
    ordinary = _result_payload(server.dispatch("read_project_file", args))
    assert ordinary == {"ok": True, "relpath": args["relpath"], "content": "a\nb\n"}
    for flag in (1, "true", None):
        assert not _result_payload(server.dispatch("read_project_file", {
            **args, "include_sha256": flag,
        }))["ok"]
    assert not _result_payload(server.dispatch("read_project_file", {
        **args, "relpath": "../outside", "include_sha256": True,
    }))["ok"]


class TestResearchServerRegistersAuthoringTools:
    def test_research_server_with_authoring_context_registers_the_expected_tool_set(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_01")
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)

        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=ctx, verification_context=vctx
        )

        workflow_tool_names = frozenset(
            definition.tool.name for definition in build_research_workflow_tool_definitions(None)
        )
        assert server.tool_names == _KNOWN_RESEARCH_TOOL_NAMES | workflow_tool_names


class TestFailClosedWithoutAuthoringContext:
    def test_research_server_without_authoring_context_raises_at_construction(
        self, fake_mt5
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_02")

        with pytest.raises(AuthoringContextMissingError, match="research_authoring_02"):
            RtbMcpServer(cfg, _connected(fake_mt5))


class TestAuditReadonlyNeverRegistersAuthoringTools:
    def test_audit_readonly_server_without_authoring_context_has_no_authoring_tool(
        self, fake_mt5
    ) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")

        server = RtbMcpServer(cfg, _connected(fake_mt5))

        assert server.tool_names == {"read_account", "read_history", "read_market"}
        assert "register_strategy_design" not in server.tool_names

    def test_audit_readonly_server_with_authoring_context_still_has_no_authoring_tool(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A supplied `authoring_context` for a mode that does not grant
        `AUTHOR_STRATEGY` is simply unused -- no authoring tool
        registered (design-slice4b-i.md § "The context-injection seam")."""
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_real")
        ctx = _authoring_context(conn, tmp_path)

        server = RtbMcpServer(cfg, _connected(fake_mt5), authoring_context=ctx)

        assert server.tool_names == {"read_account", "read_history", "read_market"}
        for authoring_tool_name in (
            "register_strategy_design",
            "list_project_files",
            "read_project_file",
            "write_project_file",
            "check_prior_attempts",
        ):
            assert authoring_tool_name not in server.tool_names


class TestDispatchRoutesToFlowAuthoring:
    def test_register_then_write_then_read_round_trip_through_dispatch(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_03")
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=ctx, verification_context=vctx
        )

        register_result = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("20260804-mcp-roundtrip-01"),
                    "design_id": "20260804-mcp-roundtrip-01",
                    "campaign_id": campaign.id,
                },
            )
        )
        assert register_result["status"] == "DRAFTED"

        write_result = _result_payload(
            server.dispatch(
                "write_project_file",
                {
                    "design_id": "20260804-mcp-roundtrip-01",
                    "relpath": "MyEA.mq5",
                    "content": "// entry/exit logic",
                },
            )
        )
        assert write_result["relpath"] == "MyEA.mq5"

        list_result = _result_payload(
            server.dispatch("list_project_files", {"design_id": "20260804-mcp-roundtrip-01"})
        )
        assert "Experts/MyEA.mq5" in list_result["files"]

        read_result = _result_payload(
            server.dispatch(
                "read_project_file",
                {"design_id": "20260804-mcp-roundtrip-01", "relpath": "Experts/MyEA.mq5"},
            )
        )
        assert read_result["content"] == "// entry/exit logic"

        # `ok` (change `outcome-and-payload-ergonomics`) on REAL
        # dispatched payloads, not on a hand-built dict. This is the
        # exact consumer trap the discriminator closes: a caller testing
        # `status == "ok"` reads the FIRST payload below -- a successful
        # registration whose status is the DOMAIN STATE "DRAFTED" -- as a
        # failure, and finds no `status` at all on the other three.
        assert register_result["status"] == "DRAFTED"
        assert register_result["ok"] is True
        assert "status" not in write_result
        assert write_result["ok"] is True
        assert "status" not in list_result
        assert list_result["ok"] is True
        assert "status" not in read_result
        assert read_result["ok"] is True

    def test_traversal_relpath_yields_mapped_error_result_not_a_raw_exception(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_04")
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=ctx, verification_context=vctx
        )

        server.dispatch(
            "register_strategy_design",
            {
                "design": _design_payload("20260804-mcp-traversal-01"),
                "design_id": "20260804-mcp-traversal-01",
                "campaign_id": campaign.id,
            },
        )

        result = server.dispatch(
            "write_project_file",
            {
                "design_id": "20260804-mcp-traversal-01",
                "relpath": "../../evil.txt",
                "content": "// tampered",
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "WorkspacePathError"

        assert not (tmp_path / "evil.txt").exists()
        assert not (tmp_path / "generation" / "evil.txt").exists()

    def test_register_with_sensitive_capability_yields_mapped_capability_policy_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_05")
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=ctx, verification_context=vctx
        )

        design_payload = _design_payload("20260804-mcp-sensitive-01")
        design_payload["required_capabilities"] = [
            {"name": "WebRequest", "tier": "sensitive", "rationale": "20260804-x"}
        ]

        result = server.dispatch(
            "register_strategy_design",
            {
                "design": design_payload,
                "design_id": "20260804-mcp-sensitive-01",
                "campaign_id": campaign.id,
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "CapabilityPolicyError"


class TestNoRawExceptionCrossesTheBoundary:
    def test_write_project_file_missing_relpath_key_yields_structured_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_07")
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=ctx, verification_context=vctx
        )

        server.dispatch(
            "register_strategy_design",
            {
                "design": _design_payload("20260804-mcp-missing-key-01"),
                "design_id": "20260804-mcp-missing-key-01",
                "campaign_id": campaign.id,
            },
        )

        result = server.dispatch(
            "write_project_file",
            {"design_id": "20260804-mcp-missing-key-01", "content": "// entry/exit logic"},
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "MissingArgumentError"

    def test_junctioned_workspace_root_yields_structured_error_not_a_crash(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Round 3, cross-agent Judgment Day, parent-verification
        follow-up (design.md § D4 correction): `scaffold_project()`'s new
        C3 guard raises `ProjectLayoutError` -- not `WorkspacePathError`
        -- through `register_strategy_design`'s own delegated call. The
        MCP boundary catches the broad `FlowError` ancestor both share,
        so this maps to a structured error result exactly like every
        other refusal, never a raw crash, regardless of which specific
        `FlowError` subtype fired."""
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        real_target = tmp_path / "outside-workspace-root"
        real_target.mkdir()
        workspace_root = tmp_path / "generation"
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(workspace_root), str(real_target)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")

        workspace = AuthoringWorkspace(
            conn=conn, workspace_root=workspace_root, kernel_root=DEFAULT_KERNEL_ROOT
        )
        ctx = AuthoringContext(
            workspace=workspace,
            now_fn=lambda: "2020-02-01T00:00:00Z",
            campaign=_BOUND_CAMPAIGN,
        )
        vctx = _verification_context(conn, tmp_path)
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_junction_01")
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=ctx, verification_context=vctx
        )
        campaign = _make_campaign(conn)

        result = server.dispatch(
            "register_strategy_design",
            {
                "design": _design_payload("20260804-mcp-junction-01"),
                "design_id": "20260804-mcp-junction-01",
                "campaign_id": campaign.id,
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "ProjectLayoutError"
        assert not (real_target / "20260804-mcp-junction-01").exists()

    def test_database_error_is_sanitized_at_the_mcp_boundary(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "research_authoring_database_error"),
            _connected(fake_mt5),
            authoring_context=ctx,
            verification_context=vctx,
        )

        def raise_database_error(*args: object, **kwargs: object) -> object:
            raise sqlite3.DatabaseError("internal database detail")

        monkeypatch.setattr(mcp_authoring_module, "list_project_files", raise_database_error)
        payload = _result_payload(server.dispatch("list_project_files",
            {"design_id": "20260804-any"}))
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": "DatabaseError",
            "message": "database operation failed",
        }

    def test_write_project_file_lone_surrogate_content_yields_structured_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_08")
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=ctx, verification_context=vctx
        )

        server.dispatch(
            "register_strategy_design",
            {
                "design": _design_payload("20260804-mcp-surrogate-01"),
                "design_id": "20260804-mcp-surrogate-01",
                "campaign_id": campaign.id,
            },
        )

        result = server.dispatch(
            "write_project_file",
            {
                "design_id": "20260804-mcp-surrogate-01",
                "relpath": "MyEA.mq5",
                "content": "\ud800",
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"


class TestAuthoringBoundaryFailureNormalization:
    @pytest.mark.parametrize(
        ("function_name", "tool_name", "arguments"),
        [
            (
                "register_strategy_design",
                "register_strategy_design",
                # `campaign_id` must now name the bound campaign
                # (`_BOUND_CAMPAIGN.row_id`); it used to be an arbitrary
                # "y". This case is about NORMALIZING a failure raised by
                # the delegated call, so it has to get past the binding
                # check first -- otherwise it would silently start
                # testing the binding refusal instead.
                {"design": {}, "design_id": "20260804-x", "campaign_id": 1},
            ),
            ("list_project_files", "list_project_files", {"design_id": "20260804-x"}),
            ("read_project_file", "read_project_file", {"design_id": "20260804-x",
                "relpath": "20260804-x"}),
            (
                "write_project_file",
                "write_project_file",
                {"design_id": "20260804-x", "relpath": "20260804-x", "content": "20260804-x"},
            ),
            # The fifth authoring handler. Its own `except (OSError,
            # UnicodeError, ValueError, TypeError, AttributeError)` clause
            # (mcp/authoring.py) always existed, so the CODE was already
            # compliant -- this row closes a coverage gap, not a defect. The
            # verification twin has covered all five since it was written.
            ("check_prior_attempts", "check_prior_attempts", {"design": {}}),
        ],
    )
    @pytest.mark.parametrize("error_type", [TypeError, AttributeError])
    def test_malformed_direct_dispatch_failures_are_structured_for_every_handler(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        function_name: str,
        tool_name: str,
        arguments: dict[str, object],
        error_type: type[Exception],
    ) -> None:
        def raise_malformed(*args: object, **kwargs: object) -> object:
            raise error_type("malformed nested value")

        monkeypatch.setattr(mcp_authoring_module, function_name, raise_malformed)
        payload = _result_payload(
            _research_server(fake_mt5, conn, tmp_path, terminal_id="authoring-malformed").dispatch(
                tool_name, arguments
            )
        )
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": error_type.__name__,
            "message": "malformed nested value",
        }

    @pytest.mark.parametrize(
        "error", [TransactionLockError("locked"), StorageError("storage failed")]
    )
    def test_storage_errors_are_structured_without_partial_result(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        error: StorageError,
    ) -> None:
        def raise_storage(*args: object, **kwargs: object) -> object:
            raise error

        monkeypatch.setattr(mcp_authoring_module, "list_project_files", raise_storage)
        payload = _result_payload(
            _research_server(fake_mt5, conn, tmp_path, terminal_id="authoring-storage").dispatch(
                "list_project_files", {"design_id": "20260804-x"}
            )
        )
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": type(error).__name__,
            "message": str(error),
        }

    def test_register_strategy_design_storage_error_is_not_missing_argument(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def raise_reload_loss(*args: object, **kwargs: object) -> object:
            raise StrategyDesignStateError("post-commit reload lost draft row")

        monkeypatch.setattr(mcp_authoring_module, "register_strategy_design", raise_reload_loss)
        payload = _result_payload(
            _research_server(
                fake_mt5, conn, tmp_path, terminal_id="authoring-reload-loss"
            ).dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("20260804-authoring-reload-loss"),
                    "design_id": "20260804-authoring-reload-loss",
                    "campaign_id": 1,
                },
            )
        )
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": "StrategyDesignStateError",
            "message": "post-commit reload lost draft row",
        }

    @pytest.mark.parametrize("error", [AssertionError("assertion"), RuntimeError("runtime")])
    def test_unlisted_programmer_failures_propagate(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        error: Exception,
    ) -> None:
        def raise_unlisted(*args: object, **kwargs: object) -> object:
            raise error

        monkeypatch.setattr(mcp_authoring_module, "read_project_file", raise_unlisted)
        with pytest.raises(type(error), match=str(error)):
            _research_server(fake_mt5, conn, tmp_path, terminal_id="authoring-unlisted").dispatch(
                "read_project_file", {"design_id": "20260804-x", "relpath": "20260804-x"}
            )


class TestCheckPriorAttemptsTool:
    """`check_prior_attempts` -- the 5th `AUTHOR_STRATEGY` tool (change
    `rtb-flow-generation-front`, Slice 5)."""

    def test_build_authoring_tool_definitions_returns_five_defs(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        ctx = _authoring_context(conn, tmp_path)
        from rtb.mcp.authoring import build_authoring_tool_definitions

        defs = build_authoring_tool_definitions(ctx)

        assert len(defs) == 5
        assert {d.tool.name for d in defs} == {
            "register_strategy_design",
            "list_project_files",
            "read_project_file",
            "write_project_file",
            "check_prior_attempts",
        }

    def test_prior_sources_cli_default_and_override(self, tmp_path):
        from rtb.mcp.__main__ import _build_parser

        parser = _build_parser()
        base = ["--terminal-id", "research", "--db", "unused.db", "--registry", "unused.yaml"]
        # Defaults are resolved only for research bootstrap, after mode validation.
        assert parser.parse_args(base).prior_sources is None
        override = tmp_path / "sources.json"
        assert parser.parse_args(base + ["--prior-sources", str(override)]).prior_sources == str(
            override
        )
        assert parser.parse_args(base).operational_db is None
        assert parser.parse_args(base + ["--operational-db", str(override)]).operational_db == str(
            override
        )

    def test_check_prior_attempts_description_names_independent_policies(self, conn, tmp_path):
        from rtb.mcp.authoring import build_authoring_tool_definitions

        definitions = build_authoring_tool_definitions(_authoring_context(conn, tmp_path))
        description = next(item.tool.description for item in definitions
                           if item.tool.name == "check_prior_attempts")
        assert "prior_family_policy" in description
        assert "prior_family_unverified_policy" in description
        assert "does not allow the other" in description

    def test_check_prior_attempts_includes_cross_source(self, fake_mt5, conn, tmp_path):
        _make_campaign(conn)
        ctx = _authoring_context(conn, tmp_path)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "check-cross-source"),
            _connected(fake_mt5),
            authoring_context=ctx,
            verification_context=_verification_context(conn, tmp_path),
            prior_sources_path=tmp_path / "absent.json",
            prior_sources_repo_root=tmp_path,
        )
        result = _result_payload(server.dispatch(
            "check_prior_attempts", {"design": _design_payload("check-cross-source")}
        ))
        assert result["cross_source"] == {"configured": False}

    def test_check_prior_attempts_uses_server_operational_path(self, fake_mt5, conn, tmp_path):
        from rtb.storage import db

        _make_campaign(conn)
        operational_path = tmp_path / "operational.db"
        operational = db.connect(operational_path)
        operational.close()
        registry = tmp_path / "sources.json"
        registry.write_text(json.dumps({
            "schema_version": 2,
            "sources": [{"id": "api", "label": "Operational", "database": "api"}],
            "discovery_roots": [],
        }), encoding="utf-8")
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "check-operational"), _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=_verification_context(conn, tmp_path),
            prior_sources_path=registry, prior_sources_repo_root=tmp_path,
            operational_db_path=operational_path,
        )
        result = _result_payload(server.dispatch(
            "check_prior_attempts", {"design": _design_payload("check-operational")}
        ))
        assert result["cross_source"]["sources_checked"] == 1
        assert not result["cross_source"]["unverified_sources"]

    @pytest.mark.parametrize("raw", [b'{"schema_version": [], "sources": []}', b"\xff"])
    def test_bad_prior_registry_is_reported_as_unverified(self, fake_mt5, conn, tmp_path, raw):
        _make_campaign(conn)
        registry = tmp_path / "sources.json"
        registry.write_bytes(raw)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "check-malformed-source"),
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=_verification_context(conn, tmp_path),
            prior_sources_path=registry,
            prior_sources_repo_root=tmp_path,
        )
        result = _result_payload(server.dispatch(
            "check_prior_attempts", {"design": _design_payload("check-malformed-source")}
        ))
        assert result["ok"] is True
        cross = result["cross_source"]
        assert cross["configured"] is True
        assert cross["sources_checked"] == 0
        assert cross["total_measured_count"] == 0
        assert cross["matches"] == []
        assert len(cross["unverified_sources"]) == 1
        assert cross["unverified_sources"][0]["path"] == str(registry.resolve())
        assert cross["unverified_sources"][0]["reason"]
        assert registry.read_bytes() == raw

    def test_check_prior_attempts_previews_bound_campaign_complexity_before_mint(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(
            conn,
            limits=dict(_LIMITS, max_strategy_complexity_score=2.0),
        )
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="check-complexity")

        payload = _result_payload(
            server.dispatch(
                "check_prior_attempts", {"design": _design_payload("check-complexity-design")}
            )
        )

        assert payload["pre_mint_structural_complexity"] == {
            "status": "available",
            "calculated": 2.0,
            "maximum": 2.0,
            "relation": "equal",
            "explanation": "Calculated from the same structural formula enforced at mint.",
        }
        assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 0
        assert campaign.id == 1


    def test_check_prior_attempts_no_match_returns_empty_list(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="check-no-match")

        result = server.dispatch(
            "check_prior_attempts", {"design": _design_payload("check-no-match-design")}
        )

        payload = _result_payload(result)
        assert re.fullmatch(r"[0-9a-f]{64}", payload["fingerprint"])
        assert payload["prior_attempts"] == []


    @pytest.mark.parametrize(
        ("maximum", "relation"),
        ((3.0, "below"), (2.0, "equal"), (1.0, "above")),
    )
    def test_check_prior_attempts_previews_all_complexity_boundaries_without_mutation(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, maximum: float, relation: str
    ) -> None:
        _make_campaign(conn, limits=dict(_LIMITS, max_strategy_complexity_score=maximum))
        spy = _CallCountingMT5Spy(fake_mt5)
        ctx = _authoring_context(conn, tmp_path)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, f"check-complexity-{relation}"),
            _connected(spy),
            authoring_context=ctx,
            verification_context=_verification_context(conn, tmp_path),
        )
        calls_before = spy.call_count
        changes_before = conn.total_changes

        first = _result_payload(server.dispatch(
            "check_prior_attempts", {"design": _design_payload(f"check-{relation}-design")}
        ))
        second = _result_payload(server.dispatch(
            "check_prior_attempts", {"design": _design_payload(f"check-{relation}-design")}
        ))

        preview = first["pre_mint_structural_complexity"]
        assert preview["calculated"] == 2.0
        assert preview["maximum"] == maximum
        assert preview["relation"] == relation
        assert first == second
        assert conn.total_changes == changes_before
        assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 0
        assert spy.call_count == calls_before

    def test_check_prior_attempts_reports_unknown_for_incompatible_bound_campaign(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        incompatible = BoundCampaign(row_id=campaign.id + 1, public_id=campaign.campaign_id)
        ctx = _authoring_context(conn, tmp_path, campaign=incompatible)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "check-incompatible-binding"),
            _connected(fake_mt5),
            authoring_context=ctx,
            verification_context=_verification_context(conn, tmp_path, campaign=incompatible),
        )
        changes_before = conn.total_changes

        payload = _result_payload(server.dispatch(
            "check_prior_attempts", {"design": _design_payload("check-incompatible-design")}
        ))

        assert payload["pre_mint_structural_complexity"] == {
            "status": "unknown",
            "reason": "The MCP-bound campaign identity is incompatible with its persisted limits.",
        }
        assert conn.total_changes == changes_before
        assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 0


    def test_check_prior_attempts_surfaces_a_prior_registration_and_never_raises(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="check-match")

        server.dispatch(
            "register_strategy_design",
            {
                "design": _design_payload("20260804-check-match-first"),
                "design_id": "20260804-check-match-first",
                "campaign_id": campaign.id,
            },
        )

        result = server.dispatch(
            "check_prior_attempts",
            # A different design_id/strategy_id but IDENTICAL structural
            # fields -- same fingerprint, matches the first registration.
            {"design": _design_payload("20260804-check-match-first")},
        )

        payload = _result_payload(result)
        assert len(payload["prior_attempts"]) == 1
        assert payload["prior_attempts"][0]["design_id"] == "20260804-check-match-first"
        assert payload["prior_attempts"][0]["generation_outcome"] == "DRAFTED"
        # Advisory only -- no error/exception shape, registration is untouched.
        assert "status" not in payload or payload.get("status") != "error"

    def test_check_prior_attempts_never_writes_a_new_row(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="check-no-write")

        before = conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0]
        server.dispatch(
            "check_prior_attempts", {"design": _design_payload("check-no-write-design")}
        )
        after = conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0]

        assert before == after == 0

    def test_check_prior_attempts_missing_design_key_yields_structured_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="check-missing")

        result = server.dispatch("check_prior_attempts", {})

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "MissingArgumentError"

    def test_check_prior_attempts_shape_invalid_design_yields_structured_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="check-shape-invalid")

        result = server.dispatch("check_prior_attempts", {"design": {}})

        payload = _result_payload(result)
        assert payload["status"] == "error"

    def test_check_prior_attempts_shape_only_accepts_policy_invalid_design(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Shape-only validation (design-slice5.md § 6.2, decision D7):
        a `sensitive`-tier capability fails `validate_strategy_design()`'s
        semantic policy but is still a SHAPE-valid `StrategyDesign`, so
        `check_prior_attempts` must accept it (never raise) -- this is
        exactly when anti-repetition is most useful (before the design
        is made policy-clean)."""
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="check-shape-only")
        design_payload = _design_payload("check-shape-only-design")
        design_payload["required_capabilities"] = [
            {"name": "WebRequest", "tier": "sensitive", "rationale": "20260804-x"}
        ]

        result = server.dispatch("check_prior_attempts", {"design": design_payload})

        payload = _result_payload(result)
        assert re.fullmatch(r"[0-9a-f]{64}", payload["fingerprint"])
        assert payload["prior_attempts"] == []


class TestAuthoringHandlersNeverTouchMT5Connection:
    def test_authoring_dispatch_makes_zero_calls_on_the_underlying_mt5_double(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        cfg = _terminal_config(Mode.RESEARCH, "research_authoring_06")
        ctx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        spy = _CallCountingMT5Spy(fake_mt5)
        server = RtbMcpServer(
            cfg, _connected(spy), authoring_context=ctx, verification_context=vctx
        )

        calls_after_connect = spy.call_count

        server.dispatch(
            "register_strategy_design",
            {
                "design": _design_payload("20260804-mcp-spy-01"),
                "design_id": "20260804-mcp-spy-01",
                "campaign_id": campaign.id,
            },
        )
        server.dispatch(
            "write_project_file",
            {"design_id": "20260804-mcp-spy-01", "relpath": "MyEA.mq5",
                "content": "// entry/exit logic"},
        )
        server.dispatch("list_project_files", {"design_id": "20260804-mcp-spy-01"})
        server.dispatch(
            "read_project_file", {"design_id": "20260804-mcp-spy-01", "relpath": "Experts/MyEA.mq5"}
        )
        server.dispatch("check_prior_attempts", {"design": _design_payload("20260804-mcp-spy-01")})

        assert spy.call_count == calls_after_connect


class TestRegisterStrategyDesignCampaignBinding:
    """Change `mcp-campaign-bound-window`: `register_strategy_design`
    refuses a `campaign_id` that does not name the campaign the server
    was launched with. The end-to-end wiring is pinned in
    `test_mcp_launcher.py`; these cover the ARGUMENT SHAPES that only the
    adapter sees."""

    def test_wrong_campaign_row_id_is_refused_before_anything_is_written(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-wrong-id")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("20260804-binding-wrong-id"),
                    "design_id": "20260804-binding-wrong-id",
                    # A row id that is not the bound one. Refused even
                    # though no campaign row carries it -- the check is
                    # agreement with the launcher, not existence.
                    "campaign_id": _BOUND_CAMPAIGN.row_id + 1,
                },
            )
        )

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"
        assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0
        assert not (tmp_path / "generation" / "20260804-binding-wrong-id").exists()

    def test_boolean_campaign_id_is_refused_rather_than_treated_as_one(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`True == 1` in Python, so a caller sending `true` would
        otherwise bind silently to row id 1 -- which IS the bound row id
        here, making this the case a naive `!=` comparison would let
        through."""
        _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-bool")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("20260804-binding-bool"),
                    "design_id": "20260804-binding-bool",
                    "campaign_id": True,
                },
            )
        )

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"
        assert "bool" in payload["message"]
        assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0

    def test_stringified_row_id_is_refused_not_coerced(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The tool's schema declares `integer`. Coercing "1" to 1 would
        mean this check quietly accepting a shape the schema does not
        allow, so it refuses instead."""
        _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-str")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("20260804-binding-str"),
                    "design_id": "20260804-binding-str",
                    "campaign_id": str(_BOUND_CAMPAIGN.row_id),
                },
            )
        )

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"
        assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0

    def test_absent_campaign_id_is_still_a_missing_argument_not_a_binding_refusal(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The binding check reads `arguments["campaign_id"]`, so an
        ABSENT argument must keep landing on the pre-existing
        missing-argument path rather than being relabelled."""
        _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-absent")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {"design": _design_payload("20260804-binding-absent"),
                    "design_id": "20260804-binding-absent"},
            )
        )

        assert payload["error"] == "MissingArgumentError"
        assert "campaign_id" in payload["message"]

    @pytest.mark.parametrize("omitted", ["design", "design_id"])
    def test_a_missing_argument_is_reported_even_when_the_campaign_is_also_wrong(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, omitted: str
    ) -> None:
        """A call that is BOTH missing a required argument AND naming the
        wrong campaign must report the MISSING ARGUMENT -- the more basic
        of the two problems, and the one the caller has to fix first.

        Why this needed pinning. Before the binding check existed, every
        required argument was read inside the delegated
        `register_strategy_design(...)` call's own kwargs, so Python's
        left-to-right argument evaluation reported the first missing one.
        The binding check has to run BEFORE that call (it guards a
        workspace scaffold and a write-once row), and reading
        `arguments["campaign_id"]` there moved that ONE key ahead of the
        others -- so this combination started answering
        `CampaignBindingError` and hiding the omission. Both answers are
        honest about a malformed call, which is why this was a
        diagnostic-quality regression rather than a correctness defect,
        and why nothing else would have caught it.

        Parametrized over both remaining required arguments so the fix
        cannot be a special case for whichever one happened to be tested."""
        _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-both-wrong")

        arguments: dict[str, object] = {
            "design": _design_payload("20260804-binding-both-wrong"),
            "design_id": "20260804-binding-both-wrong",
            "campaign_id": _BOUND_CAMPAIGN.row_id + 1,
        }
        del arguments[omitted]

        payload = _result_payload(server.dispatch("register_strategy_design", arguments))

        assert payload["error"] == "MissingArgumentError"
        assert omitted in payload["message"]
        assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    """Every file under `root`, path -> bytes. Used to prove a refused
    tool call left the workspace BYTE-IDENTICAL, rather than only
    checking the one file the call named -- a refusal that wrote
    somewhere else would pass the narrower assertion."""
    if not root.is_dir():
        return {}
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _register_directly(
    conn: sqlite3.Connection, tmp_path: Path, *, design_id: str, campaign_row_id: int
) -> None:
    """Register a design through the PURE `rtb.flow.authoring` function,
    bypassing the MCP tool.

    Deliberately not `server.dispatch("register_strategy_design", ...)`:
    that tool already refuses a `campaign_id` argument naming an unbound
    campaign, so the very state these tests need -- a design registered
    under ANOTHER campaign, reachable by `design_id` from this server --
    cannot be produced through it. That is the point. The state is
    reachable in reality (a second, B-bound server registered it, or the
    same database is served by more than one launcher over time), and
    the whole question is what the design-keyed tools do when they meet
    it."""
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    register_strategy_design(
        workspace,
        design=_design_payload(design_id),
        design_id=design_id,
        campaign_id=campaign_row_id,
        created_at_utc="2020-02-01T00:00:00Z",
    )


class TestDesignKeyedToolsRefuseAnotherCampaignsDesign:
    """Change `mcp-bind-iteration-tools`: `list_project_files`/
    `read_project_file`/`write_project_file` take no `campaign_id`
    argument, so they resolve the DESIGN's own stored campaign
    server-side and refuse when it is not the bound one.

    This closes the residual `rtb.mcp.__main__`'s Decision 9 disclosed:
    the launcher validates its evidence window against the BOUND
    campaign's out-of-sample period only, so reaching a design that
    belongs to a DIFFERENT campaign runs the iteration loop over a
    window nothing has checked against THAT campaign's OOS.

    Every test here creates TWO campaigns, so row id 1 is the bound one
    and row id 2 is not -- the module-level `_BOUND_CAMPAIGN` comment's
    "a test that ever creates a second campaign" caveat is exactly this
    class, and it stays valid only because the bound campaign is still
    created FIRST."""

    def _two_campaigns(self, conn: sqlite3.Connection) -> int:
        """The bound campaign first (row id 1, matching
        `_BOUND_CAMPAIGN`), then a second one. Returns the SECOND
        campaign's row id, asserted to differ from the bound one so a
        future change to id allocation cannot make these tests pass
        vacuously by binding both names to the same row."""
        _make_campaign(conn)
        other = _make_campaign(conn, campaign_id="camp_other")
        assert other.id != _BOUND_CAMPAIGN.row_id
        return other.id

    def test_list_project_files_refuses_a_design_registered_under_another_campaign(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        other_id = self._two_campaigns(conn)
        _register_directly(conn, tmp_path, design_id="20260804-other-camp-list",
            campaign_row_id=other_id)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="bind-list")

        payload = _result_payload(
            server.dispatch("list_project_files", {"design_id": "20260804-other-camp-list"})
        )

        assert payload["ok"] is False
        assert payload["error"] == "CampaignBindingError"
        assert "20260804-other-camp-list" in payload["message"]
        assert _BOUND_CAMPAIGN.public_id in payload["message"]

    def test_read_project_file_refuses_a_design_registered_under_another_campaign(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        other_id = self._two_campaigns(conn)
        _register_directly(conn, tmp_path, design_id="20260804-other-camp-read",
            campaign_row_id=other_id)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="bind-read")

        payload = _result_payload(
            server.dispatch(
                "read_project_file",
                {"design_id": "20260804-other-camp-read", "relpath": "params.json"},
            )
        )

        assert payload["ok"] is False
        assert payload["error"] == "CampaignBindingError"

    def test_write_project_file_refuses_before_the_workspace_is_touched(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The refusal must precede the SIDE EFFECT, not merely accompany
        it: `write_project_file` is the one write-capable tool in the
        iteration loop, so a check that ran after the write would leave
        authored source inside another campaign's design workspace.

        Proven by comparing the WHOLE workspace tree byte-for-byte rather
        than only the file the call named -- a refusal that still wrote
        somewhere else would slip past the narrower assertion."""
        other_id = self._two_campaigns(conn)
        _register_directly(conn, tmp_path, design_id="20260804-other-camp-write",
            campaign_row_id=other_id)
        design_root = tmp_path / "generation" / "20260804-other-camp-write"
        before = _snapshot_tree(design_root)
        assert before, "the design workspace must be scaffolded for this test to mean anything"
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="bind-write")

        payload = _result_payload(
            server.dispatch(
                "write_project_file",
                {
                    "design_id": "20260804-other-camp-write",
                    "relpath": "other-camp-write.mq5",
                    "content": "// injected by an A-bound server into a B design\n",
                },
            )
        )

        assert payload["ok"] is False
        assert payload["error"] == "CampaignBindingError"
        assert _snapshot_tree(design_root) == before

    @pytest.mark.parametrize(
        ("tool", "arguments"),
        [
            ("list_project_files", {}),
            ("read_project_file", {"relpath": "params.json"}),
            ("write_project_file", {"relpath": "bound-ok.mq5", "content": "// authored\n"}),
        ],
    )
    def test_a_design_under_the_bound_campaign_is_unaffected(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        tool: str,
        arguments: dict[str, object],
    ) -> None:
        """OVER-STRICTNESS WOULD BE THE REGRESSION HERE: a refusal that
        also fired on the legitimate, correctly-bound design would take
        the whole authoring loop offline. Parametrized over all three
        tools so a fix cannot be right for only whichever one happened
        to be tested."""
        self._two_campaigns(conn)
        _register_directly(
            conn, tmp_path, design_id="20260804-bound-ok", campaign_row_id=_BOUND_CAMPAIGN.row_id
        )
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id=f"bound-ok-{tool}")

        payload = _result_payload(server.dispatch(tool, {"design_id": "20260804-bound-ok",
            **arguments}))

        assert payload["ok"] is True, payload

    @pytest.mark.parametrize(
        ("tool", "arguments", "expected_error"),
        [
            ("list_project_files", {}, "ProjectFileNotFoundError"),
            ("read_project_file", {"relpath": "params.json"}, "ProjectFileNotFoundError"),
            (
                "write_project_file",
                {"relpath": "nope.mq5", "content": "// x\n"},
                "WorkspacePathError",
            ),
        ],
    )
    def test_a_design_that_does_not_exist_still_reports_its_own_not_found_error(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        tool: str,
        arguments: dict[str, object],
        expected_error: str,
    ) -> None:
        """A `design_id` with no `strategy_designs` row has no stored
        campaign to disagree with, so the new check must fall THROUGH and
        leave each tool's own not-found refusal exactly as it was.
        Relabelling it a binding failure would report a campaign
        disagreement that does not exist and hide the real problem --
        the same masking defect the missing-argument ordering fix already
        had to close once."""
        self._two_campaigns(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id=f"absent-{tool}")

        payload = _result_payload(
            server.dispatch(tool, {"design_id": "20260804-never-registered", **arguments})
        )

        assert payload["error"] == expected_error

    def test_a_missing_argument_is_reported_even_when_the_design_is_another_campaigns(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Same ordering guarantee the `campaign_id`-argument check
        already owes: presence of every required key is established
        BEFORE the binding refusal, so a call that is both malformed and
        cross-campaign reports the more basic problem."""
        other_id = self._two_campaigns(conn)
        _register_directly(conn, tmp_path, design_id="20260804-other-camp-both",
            campaign_row_id=other_id)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="bind-both")

        payload = _result_payload(
            server.dispatch("read_project_file", {"design_id": "20260804-other-camp-both"})
        )

        assert payload["error"] == "MissingArgumentError"
        assert "relpath" in payload["message"]


class TestTheDesignIdMustSortChronologically:
    """`design_id` NAMES the generation workspace directory, so its shape
    decides whether `backend/var/generation/` lists in any useful order.

    It used to take any lowercase slug, and the result was a folder
    listing where `meanrev-z-h1-001` (1 Aug) sat above
    `rtb-sma-cross-h1-001` (28 Jul): alphabetical order carries no time.
    `register_strategy_design` is the production authoring path under
    Model A, so it is where the rule is applied -- `rtb.flow.authoring`
    stays permissive exactly as `CampaignRepository.create()` does, and
    for the same reason.
    """

    def test_an_undated_design_id_is_refused(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="id-shape-01")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("rsi2-connors-d1-004"),
                    "design_id": "rsi2-connors-d1-004",
                    "campaign_id": campaign.id,
                },
            )
        )

        assert payload["ok"] is False
        assert payload["error"] == "InvalidIdentifierError"
        assert "design_id" in payload["message"]

    def test_nothing_is_scaffolded_when_the_id_is_refused(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # The refusal is ordered BEFORE the delegated call precisely
        # because that call scaffolds a workspace on disk and drafts a
        # write-once row. A directory left behind for a name the gate
        # rejected is an orphan nothing will ever clean up.
        campaign = _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="id-shape-02")

        server.dispatch(
            "register_strategy_design",
            {
                "design": _design_payload("rsi2-connors-d1-005"),
                "design_id": "rsi2-connors-d1-005",
                "campaign_id": campaign.id,
            },
        )

        assert not list(tmp_path.rglob("rsi2-connors-d1-005"))
        rows = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?",
            ("rsi2-connors-d1-005",),
        ).fetchone()
        assert rows[0] == 0

    def test_a_dated_design_id_is_admitted(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # The other side, so the refusal above is not merely a blanket
        # rejection of everything.
        campaign = _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="id-shape-03")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("20260804-rsi2-connors-d1-006"),
                    "design_id": "20260804-rsi2-connors-d1-006",
                    "campaign_id": campaign.id,
                },
            )
        )

        assert payload["status"] == "DRAFTED"

    def test_the_shape_is_refused_before_the_campaign_binding_is_consulted(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # ORDERING, and it is about the diagnostic rather than about
        # safety. Both refusals are correct here -- the id is malformed
        # AND the campaign row id is wrong -- but "no such design in this
        # campaign" would send the reader hunting a binding problem that
        # is not the one they have.
        _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="id-shape-04")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": _design_payload("rsi2-connors-d1-007"),
                    "design_id": "rsi2-connors-d1-007",
                    "campaign_id": 999_999,
                },
            )
        )

        assert payload["error"] == "InvalidIdentifierError"

    def test_a_missing_argument_still_outranks_the_shape_check(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # The ordering guarantee this handler already owed: presence of
        # every required key is established FIRST, so a call that is both
        # incomplete and badly named reports the more basic problem. The
        # shape check slots in after that, never in front of it.
        _make_campaign(conn)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="id-shape-05")

        payload = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {"design": _design_payload("undated"), "design_id": "undated"},
            )
        )

        assert payload["error"] == "MissingArgumentError"
        assert "campaign_id" in payload["message"]
