"""Tests for the MCP server skeleton (PR5, Phase 5, task 5.2).

Covers spec `mt5-readonly-client` requirement "MCP Server Skeleton
Exposes Only Read Tools" and spec `terminal-permissions` requirement
"Trade Mutation Capability Is Structurally Absent, Not Flag-Disabled"
for the MCP layer specifically: a server built for an `audit_readonly`
terminal registers no trade tool, a `research` terminal registers its
declaration-only analysis-capability tools but still cannot place a live
trade, and the dispatch mechanism itself has no generic passthrough to
`connection.api` that a crafted tool name could reach.
"""

from __future__ import annotations
# ruff: noqa: E501, I001

import asyncio
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from mcp import types as mcp_types

from rtb.campaign.limits import CampaignUsage
from rtb.flow.authoring import AuthoringWorkspace
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.verification import VerificationDeps, VerificationWorkspace
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.research_workflow import (
    ResearchWorkflowContext,
    build_research_workflow_tool_definitions,
)
from rtb.mcp.server import (
    _CAPABILITY_TOOL_DEFINITIONS,
    InvalidArgumentsError,
    RtbMcpServer,
    ToolNotFoundError,
)
from rtb.mcp.sqlite_errors import is_expected_sqlite_error
from rtb.mcp.strategy_library import StrategyLibraryContext
from rtb.mcp.verification import VerificationContext
from rtb.mt5client.connection import MT5Connection, TerminalConnectFailedError
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.oos_metrics import OOSPromotionPolicy
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.oos_promotion import OOSPromotionPolicyRepository
from rtb.storage.strategy_library import StrategyLibraryArtifactStore
from rtb.strategy_library import StrategyLibraryPublicationService
from tests.conftest import FakeMT5
from tests.test_api_operator_workflow import _campaign_body, _seed_ready_execution_profile

_MCP_PACKAGE_DIR = Path(__file__).resolve().parents[2] / "backend" / "src" / "rtb" / "mcp"


def _sdk_call_handler(server: RtbMcpServer):
    return server.mcp_server.request_handlers[mcp_types.CallToolRequest]


def _sdk_call_request(name: str, arguments: dict[str, object] | None = None):
    return mcp_types.CallToolRequest(
        params=mcp_types.CallToolRequestParams(name=name, arguments=arguments)
    )


def test_sdk_list_tools_discovers_no_manual_mission_advance(fake_mt5) -> None:
    """The in-process MCP SDK discovery route needs no service transport."""
    import asyncio

    server = RtbMcpServer(_terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"), _connected(fake_mt5))
    handler = server.mcp_server.request_handlers[mcp_types.ListToolsRequest]
    response = asyncio.run(handler(mcp_types.ListToolsRequest(params=None)))
    names = {tool.name for tool in response.root.tools}

    assert "advance_unattended_mission" not in names
    assert "create_unattended_mission" not in names

# Structural generic-dispatch tripwire patterns (Phase 1 final integration
# risk review, item 3 — `rtb-mt5/phase2-tester-safety-constraint`). The
# original scan only matched the literal `getattr(..., .api)` spelling,
# which is evadable by aliasing (`api = conn.api; getattr(api, name)`),
# `operator.attrgetter`, or `.__getattribute__(name)`. This list flags
# every spelling of "look up an attribute by a name computed at runtime"
# that this codebase never has a legitimate reason to use in the `mcp`
# package: the builtin `getattr(` call in ANY form (not just the `.api`
# spelling), `operator.attrgetter` (with or without an immediate call),
# `attrgetter(` on its own (covers `from operator import attrgetter`),
# and `.__getattribute__(` (the dunder bypass around `__getattr__`).
#
# IMPORTANT — soundness note: this scan is a SECONDARY source tripwire,
# not a soundness proof. It is a regex over source text; a sufficiently
# obfuscated dynamic-dispatch construction (e.g. built from string
# concatenation, `eval`, or reflection through a third module) could
# still evade it. The PRIMARY runtime enforcement is
# `ReadOnlyMT5Proxy`'s allowlist (`mt5client/connection.py`), which makes
# trade methods structurally unreachable through `connection.api`
# regardless of how a caller's code tries to reach them — this scan only
# raises the bar against straightforward generic-dispatch code being
# written in the `mcp` package in the first place.
_FORBIDDEN_DISPATCH_PATTERNS = [
    re.compile(r"getattr\([^)]*\.api\b"),  # original, narrower spelling
    re.compile(r"getattr\("),  # any bare getattr(...) call at all
    re.compile(r"operator\.attrgetter"),
    re.compile(r"\battrgetter\("),
    re.compile(r"\.__getattribute__\("),
    # ADDED AFTER THE LIST WAS SHOWN TO BE STEPPABLE. A fix for the
    # second pattern replaced the banned builtin with `vars(args)` --
    # the same class of construct (look an attribute up by a name held
    # in a variable) in a spelling this list did not carry. The build
    # went green and the hazard did not move. Two blind reviewers raised
    # it independently, so the spellings they enumerated are named here.
    #
    # EXTENDING IT DOES NOT MAKE IT A SOUNDNESS PROOF, and the note in
    # the test below still governs: this is a text scan over a package
    # whose real enforcement is `ReadOnlyMT5Proxy`'s allowlist.
    #
    # SYNONYMS THAT SURVIVE, named rather than implied, because a first
    # version of this comment said the cheap ones were gone: argparse's
    # own kwargs accessor is a drop-in for the spelling banned just
    # above and matches none of these patterns, and `inspect.getmembers`
    # is a second. The extension raises the price of the next step; it
    # does not remove it. Nor does it reach one directory up, where
    # `rtb.research_binding.merge_into` runs the same construct on the
    # same namespace this package hands it.
    re.compile(r"\bvars\("),
    re.compile(r"\.__dict__\b"),
    re.compile(r"getattr_static"),
    re.compile(r"\bmethodcaller\("),
    # `getattr` referenced WITHOUT its call parens: aliasing it
    # (`_g = getattr`) or handing it to `map`/`partial` steps past every
    # pattern above, each of which requires the paren.
    re.compile(r"\bgetattr\b(?!\()"),
]


def _scan_mcp_package_py_files(directory: Path) -> list[Path]:
    """Return every `.py` file under the `rtb.mcp` package.

    Vacuous-pass guard, matching the same pattern used by
    `test_permissions.py`'s structural source scan: raises
    `AssertionError` if `directory` is missing/not a directory, or
    contains zero `.py` files. A scan over zero files vacuously passes
    and proves nothing."""
    assert directory.is_dir(), (
        f"{directory} must exist and be a directory; the structural "
        "source scan cannot prove anything if its target directory is "
        "missing."
    )
    scanned_files = list(directory.rglob("*.py"))
    assert scanned_files, (
        f"Structural source scan found zero .py files under {directory} "
        "— a scan over zero files vacuously passes and proves nothing; "
        "this must fail instead of silently green-lighting an empty scan."
    )
    return scanned_files


_TRADE_LIKE_TOOL_NAMES = [
    "place_order",
    "order_send",
    "close_position",
    "modify_position",
    "buy",
    "sell",
]


def _connected(fake_mt5) -> MT5Connection:
    conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None, installed=True))
    conn.connect()
    return conn


class _CallCountingMT5Spy:
    """Wraps a `FakeMT5` double and counts every call actually made
    through it, regardless of which allowlisted method name is used.

    Used to prove a declaration-only handler (`compile`/`backtest`/
    `optimize`) makes ZERO calls on the underlying MT5 double — not just
    that its response text happens to say "not implemented". Forwarded
    through `MT5Connection` -> `ReadOnlyMT5Proxy` like any other injected
    API object, so this spy sees exactly the calls that actually reach
    the wrapped fake.
    """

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


# The campaign binding every `research` context now carries (change
# `mcp-campaign-bound-window`). Purely nominal HERE: no test in this
# module creates a `campaigns` row or dispatches
# `register_strategy_design`/`freeze_and_mint`, the only two tools that
# read it -- these fixtures exist solely so `RtbMcpServer.__init__`
# fails-closed checks are satisfied. The binding's real enforcement is
# pinned in `test_mcp_authoring.py` and `test_mcp_verification.py`,
# against contexts built from a campaign that actually exists.
_BOUND_CAMPAIGN = BoundCampaign(row_id=1, public_id="camp_mcp_server")


@pytest.fixture
def authoring_context(tmp_path: Path) -> AuthoringContext:
    """A minimal, unused-unless-invoked `AuthoringContext` -- change
    `rtb-flow-generation-front`, Slice 4b-i-b: every `research`-mode
    `RtbMcpServer` construction in this file now requires one, since
    `Capability.AUTHOR_STRATEGY` is granted to `research` unconditionally
    and `RtbMcpServer.__init__` fails closed without it. None of the
    PRE-EXISTING tests below actually dispatch an authoring tool, so a
    fresh in-memory connection + a `tmp_path` workspace root is enough."""
    conn = db.connect(":memory:")
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    return AuthoringContext(
        workspace=workspace, now_fn=lambda: "2020-01-01T00:00:00Z", campaign=_BOUND_CAMPAIGN
    )


def _unused_verify_fn(*args: object, **kwargs: object) -> object:
    raise NotImplementedError("not exercised by these pre-existing tests")


def _strategy_library_context(tmp_path: Path) -> StrategyLibraryContext:
    """A real library authority: the server's registration seam, nothing faked."""
    conn = db.connect(":memory:")
    return StrategyLibraryContext(
        conn=conn,
        service=StrategyLibraryPublicationService(
            conn=conn,
            artifacts=StrategyLibraryArtifactStore(tmp_path / "library-artifacts"),
            workspace_root=tmp_path / "generation",
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        now_fn=lambda: "2020-01-01T00:00:00Z",
        campaign=_BOUND_CAMPAIGN,
    )


@pytest.fixture
def verification_context(tmp_path: Path) -> VerificationContext:
    """A minimal, unused-unless-invoked `VerificationContext` -- change
    `rtb-flow-generation-front`, Slice 4b-ii: every `research`-mode
    `RtbMcpServer` construction in this file now ALSO requires one, since
    `Capability.VERIFY_STRATEGY`/`Capability.MINT_CANDIDATE` are granted
    to `research` unconditionally and `RtbMcpServer.__init__` fails
    closed without it. None of the PRE-EXISTING tests below actually
    dispatch a verify/mint tool."""
    conn = db.connect(":memory:")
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
        now_fn=lambda: "2020-01-01T00:00:00Z",
        campaign=_BOUND_CAMPAIGN,
        usage_fn=lambda campaign, design, inputs: CampaignUsage(
            candidate_count=1,
            generation=inputs.generation,
            optimization_passes=0,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=inputs.complexity_score,
        ),
    )


class TestAuditReadonlyServerRegistersOnlyReadTools:
    """Spec scenario: Tool registry contains only read tools / No trade
    tool reachable on demo|real."""

    def test_registered_tool_names_are_exactly_the_three_read_tools(self, fake_mt5) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        server = RtbMcpServer(cfg, _connected(fake_mt5))

        assert server.tool_names == {"read_account", "read_history", "read_market"}

    @pytest.mark.parametrize("trade_name", _TRADE_LIKE_TOOL_NAMES)
    def test_trade_like_tool_call_fails_as_tool_not_found(self, fake_mt5, trade_name) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_real")
        server = RtbMcpServer(cfg, _connected(fake_mt5))

        with pytest.raises(ToolNotFoundError, match=re.escape(trade_name)):
            server.dispatch(trade_name, {})

    def test_no_analysis_capability_tool_registered_for_audit_readonly(self, fake_mt5) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        server = RtbMcpServer(cfg, _connected(fake_mt5))

        assert "compile" not in server.tool_names
        assert "backtest" not in server.tool_names
        assert "optimize" not in server.tool_names


class TestNoGenericDispatchEntryPoint:
    """The registered tool names must be a subset of the read-capability
    handler names, and there must be no code path where an arbitrary
    method name reaches `connection.api` (no `getattr(..., name)`-style
    passthrough anywhere in the server module)."""

    def test_registered_tool_names_are_subset_of_known_capability_tool_names(
        self, fake_mt5, authoring_context, verification_context
    ) -> None:
        known_tool_names = {
            "grant_post_mint_validation",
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
            "compile_project",
            "run_static_checks",
            "run_smoke",
            "run_semantic",
            "freeze_and_mint",
            "list_selectable_execution_profiles",
            "create_campaign",
            "bind_campaign",
            "preview_unattended_mission",
            "authorize_unattended_mission",
            "reconcile_unattended_mission",
            "get_unattended_mission_progress",
            "pull_unattended_mission_action",
            "submit_unattended_mission_result",
        }
        known_tool_names.update(
            item.tool.name for item in build_research_workflow_tool_definitions(None)
        )
        for mode, terminal_id in (
            (Mode.RESEARCH, "research_01"),
            (Mode.AUDIT_READONLY, "darwinex_demo"),
        ):
            cfg = _terminal_config(mode, terminal_id)
            server = RtbMcpServer(
                cfg,
                _connected(fake_mt5),
                authoring_context=authoring_context,
                verification_context=verification_context,
            )
            assert server.tool_names.issubset(known_tool_names)

    def test_server_module_source_has_no_generic_attribute_passthrough(self) -> None:
        """Phase 1 final integration risk review, item 3
        (`rtb-mt5/phase2-tester-safety-constraint`): the original scan
        only matched the literal `getattr(..., .api)` spelling, which is
        evadable by aliasing (`api = conn.api; getattr(api, name)`),
        `operator.attrgetter`, or `.__getattribute__(name)`. This test
        now scans EVERY `.py` file in the `rtb.mcp` package (not just
        `server.py`) against the broader `_FORBIDDEN_DISPATCH_PATTERNS`
        list.

        THE SPELLINGS ARE NOT ENUMERATED HERE, on purpose. This
        paragraph listed four of them, a later round grew the list to
        ten and corrected the count in one place while leaving this one
        saying four, and a reader who trusted either wrote code the scan
        rejected for a reason no prose named. `_FORBIDDEN_DISPATCH_PATTERNS`
        is the definition; it is twenty lines up and each entry carries
        its own comment. A prose copy of a list is a second definition
        that nothing keeps honest.

        SOUNDNESS NOTE: `ReadOnlyMT5Proxy`'s runtime allowlist
        (`mt5client/connection.py`) is the PRIMARY enforcement — it makes
        trade methods structurally unreachable through `connection.api`
        no matter how a caller's code tries to reach them. This source
        scan is a SECONDARY tripwire on top of that, not a soundness
        proof by itself: it operates on source text and can in principle
        be evaded by a sufficiently obfuscated construction (e.g. built
        from string concatenation or `eval`). Its job is to make the
        straightforward, common forms of generic dispatch fail the build
        immediately if ever introduced into this package.
        """
        scanned_files = _scan_mcp_package_py_files(_MCP_PACKAGE_DIR)

        offending: list[str] = []
        for py_file in scanned_files:
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_DISPATCH_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")

        assert not offending, (
            "the rtb.mcp package must never resolve an attribute by a name "
            "held in a variable. The pattern that matched is printed beside "
            "each offending file, which is the whole diagnosis: this message "
            "deliberately does NOT restate the pattern list, because two "
            "rounds of restating it produced two different undercounts of "
            "the same list. Every "
            "tool must dispatch through an explicit, hand-written handler; "
            "read a parsed CLI flag through `_parsed_flag_values()` "
            "instead.\n" + "\n".join(offending)
        )


class TestResearchServerRegistersLibraryRegistrationAbility:
    """The library surface is CAPABILITY-bound, never ambient.

    All five library tools -- the two WRITERS (`register_strategy_version` and
    the confined `materialize_strategy_version`, work unit T4b) plus the three
    READ-ONLY projections (`list_strategy_versions`, `get_strategy_version`,
    `preview_strategy_reuse`, work unit T3) -- ride the EXISTING
    `AUTHOR_STRATEGY` grant, so they appear exactly when a research server has a
    library authority and never for `audit_readonly` (which is not granted that
    capability, and therefore cannot represent them at all). With no authority
    they are simply ABSENT -- a stated, visible state rather than a silently
    inert handler. The read tools were deliberately NOT given a separate
    capability or an `audit_readonly` reach: System B's read-only audit mode
    does not acquire a research catalog by inference.
    """

    _LIBRARY_TOOL_NAMES = frozenset(
        {
            "register_strategy_version",
            "materialize_strategy_version",
            "list_strategy_versions",
            "get_strategy_version",
            "preview_strategy_reuse",
        }
    )

    def test_a_supplied_library_context_adds_exactly_the_library_tools(
        self, fake_mt5, authoring_context, verification_context, tmp_path: Path
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_library_seam_01")
        without = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=authoring_context,
            verification_context=verification_context,
        )
        with_library = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=authoring_context,
            verification_context=verification_context,
            strategy_library_context=_strategy_library_context(tmp_path),
        )

        assert not (self._LIBRARY_TOOL_NAMES & without.tool_names)
        assert with_library.tool_names == without.tool_names | self._LIBRARY_TOOL_NAMES

    def test_an_audit_readonly_server_never_registers_a_library_tool(
        self, fake_mt5, tmp_path: Path
    ) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_library_seam")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            strategy_library_context=_strategy_library_context(tmp_path),
        )

        assert server.tool_names == {"read_account", "read_history", "read_market"}
        for name in sorted(self._LIBRARY_TOOL_NAMES):
            with pytest.raises(ToolNotFoundError):
                server.dispatch(name, {})


class TestResearchServerRegistersDeclarationOnlyToolsButNoTrade:
    """Spec scenario: research mode also cannot place live trades — the
    analysis-capability tools (compile/backtest/optimize) register as
    declaration-only members, not wired to any execution, and no trade
    tool is ever reachable.

    "Declaration-only" is the settled architecture, not pending wiring:
    the engines are reached through `rtb.orchestrator.driver` and the
    operator-facing half through the `VERIFY_STRATEGY` tools. See
    `_declaration_only_handler` in `rtb.mcp.server`."""

    def test_research_server_registers_read_and_declaration_only_tools(
        self, fake_mt5, authoring_context, verification_context
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_01")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=authoring_context,
            verification_context=verification_context,
        )

        expected = {
            "grant_post_mint_validation",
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
            "compile_project",
            "run_static_checks",
            "run_smoke",
            "run_semantic",
            "freeze_and_mint",
            "list_selectable_execution_profiles",
            "create_campaign",
            "bind_campaign",
            "preview_unattended_mission",
            "authorize_unattended_mission",
            "reconcile_unattended_mission",
            "get_unattended_mission_progress",
            "pull_unattended_mission_action",
            "submit_unattended_mission_result",
        }
        expected.update(
            item.tool.name for item in build_research_workflow_tool_definitions(None)
        )
        assert server.tool_names == expected

    def test_declaration_only_tools_return_not_implemented_and_do_not_execute(
        self, fake_mt5, authoring_context, verification_context
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_02")
        spy = _CallCountingMT5Spy(fake_mt5)
        server = RtbMcpServer(
            cfg,
            _connected(spy),
            authoring_context=authoring_context,
            verification_context=verification_context,
        )

        # `_connected()` already called `initialize()` once during
        # `connect()` — capture that baseline so the per-tool assertion
        # below proves each declaration-only handler makes ZERO *further*
        # calls on the underlying fake (any method, not just
        # initialize/shutdown), making the "do_not_execute" half of this
        # test's name real instead of only checking response text.
        calls_after_connect = spy.call_count

        for tool_name in ("compile", "backtest", "optimize"):
            result = server.dispatch(tool_name, {})
            combined_text = " ".join(item.text for item in result)
            assert "not implemented" in combined_text.lower()
            assert spy.call_count == calls_after_connect

    @pytest.mark.parametrize("trade_name", _TRADE_LIKE_TOOL_NAMES)
    def test_research_server_still_cannot_place_a_live_trade(
        self, fake_mt5, authoring_context, verification_context, trade_name
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_01")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=authoring_context,
            verification_context=verification_context,
        )

        with pytest.raises(ToolNotFoundError):
            server.dispatch(trade_name, {})


class TestLiveConnectSkippedByDefault:
    """Task 5.7: an optional live-connect test against a REAL, running MT5
    terminal. Marked `@pytest.mark.mt5live` and skipped by default via
    `pyproject.toml`'s `addopts = "-m 'not mt5live'"` (design's Testing
    Strategy, "Live connect optional") — this suite never requires a
    real terminal to pass. Only exercised when run explicitly with
    `pytest -m mt5live` on a machine with MetaTrader5 installed and an
    installed `audit_readonly` terminal in `config/terminals.yaml`."""

    @pytest.mark.mt5live
    def test_real_terminal_connect_and_read_account_via_mcp_server(self) -> None:
        """Read `read_account` through a real MCP server bound to a real
        `audit_readonly` terminal -- the System B read-only surface.

        Terminal selection is MODE-SCOPED, not merely "first installed"
        (which is what this test did until the RTB-Flow generation front
        landed): a `research` terminal is granted `AUTHOR_STRATEGY`, and
        `RtbMcpServer.__init__` then fails closed with
        `AuthoringContextMissingError` unless an `authoring_context` is
        supplied. That refusal is CORRECT product behaviour -- a server
        that silently dropped its authoring tools would be worse -- so
        the fix belongs here, in the selection, not there. Picking
        `audit_readonly` also matches what this test actually asserts:
        a read-only account read needs no authoring surface at all."""
        import MetaTrader5 as mt5

        from rtb.registry.loader import load_registry

        registry_path = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
        registry = load_registry(registry_path)
        cfg = next(
            (c for c in registry if c.installed and c.mode.value == "audit_readonly"),
            None,
        )
        if cfg is None:
            pytest.skip(
                "No installed audit_readonly terminal found in config/terminals.yaml "
                "on this machine; this live test reads an account through the System B "
                "read-only surface and never through a research terminal."
            )

        conn = MT5Connection(
            api=mt5, cfg=TerminalConnectionConfig(path=cfg.path, installed=cfg.installed)
        )
        conn.connect()
        try:
            server = RtbMcpServer(cfg, conn)
            result = server.dispatch("read_account", {})
            assert result
        finally:
            conn.disconnect()


class TestReadToolsCallConcreteReadHandlers:
    """Sanity: the registered read tools are genuinely wired to the
    read-only client, not stubs — proves task 5.1's "each Capability maps
    to a specific, explicitly-written handler that calls a concrete read
    method on the read-only client"."""

    def test_read_account_tool_returns_account_snapshot(self, fake_mt5) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        server = RtbMcpServer(cfg, _connected(fake_mt5))

        result = server.dispatch("read_account", {})

        combined_text = " ".join(item.text for item in result)
        assert "12345" in combined_text  # fake_mt5's account login

    def test_read_market_tool_returns_symbol_snapshot(self, fake_mt5) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        server = RtbMcpServer(cfg, _connected(fake_mt5))

        result = server.dispatch("read_market", {})

        combined_text = " ".join(item.text for item in result)
        assert "EURUSD" in combined_text

    def test_read_history_tool_with_empty_arguments_uses_safe_defaults(self, fake_mt5) -> None:
        """A1 regression: dispatching `read_history` with EMPTY arguments
        must exercise the datetime-default path (`date_from`/`date_to`
        both omitted) without raising. `datetime.fromtimestamp(0)` used to
        raise `OSError` on Windows hosts in UTC-negative timezones; the
        fixed `datetime(1970, 1, 1)` default cannot. The call must return
        the fake's deals and orders."""
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        server = RtbMcpServer(cfg, _connected(fake_mt5))

        result = server.dispatch("read_history", {})

        combined_text = " ".join(item.text for item in result)
        assert "deals" in combined_text
        assert "orders" in combined_text
        # the fake's sample deal (ticket 1, EURUSD) and order (ticket 2)
        assert "EURUSD" in combined_text


class TestReadHandlersEnsureConnected:
    """End-to-end audit finding, server half ("the research-mode MCP
    server cold-starts the terminal it then refuses to use"): since the
    launcher stopped connecting at bootstrap for `research` mode, the
    read handlers can no longer assume a live IPC session. Each one
    calls `connection.ensure_connected()` first, which keeps the read
    tools working IDENTICALLY in both modes -- a no-op under
    `audit_readonly`'s still-eager connect, the actual attach under
    `research`.

    Everything below builds a DELIBERATELY UNCONNECTED `MT5Connection`
    (not the `_connected()` helper the rest of this file uses), because
    an already-connected one cannot distinguish "the handler attached"
    from "the fixture attached"."""

    def _unconnected(self, fake_mt5) -> MT5Connection:
        return MT5Connection(
            api=fake_mt5, cfg=TerminalConnectionConfig(path=None, installed=True)
        )

    @pytest.mark.parametrize("tool_name", ["read_account", "read_history", "read_market"])
    def test_read_tool_attaches_on_first_use(self, fake_mt5, tool_name: str) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        connection = self._unconnected(fake_mt5)
        server = RtbMcpServer(cfg, connection)
        assert fake_mt5.initialize_calls == []

        result = server.dispatch(tool_name, {})

        assert result
        assert len(fake_mt5.initialize_calls) == 1
        assert connection.is_connected is True

    def test_repeated_dispatch_initializes_exactly_once(self, fake_mt5) -> None:
        """`ensure_connected()` is idempotent, so a second read tool call
        must not open a second session -- otherwise every read tool call
        would cost an `mt5.initialize()`."""
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        connection = self._unconnected(fake_mt5)
        server = RtbMcpServer(cfg, connection)

        server.dispatch("read_account", {})
        server.dispatch("read_market", {})
        server.dispatch("read_account", {})

        assert len(fake_mt5.initialize_calls) == 1

    def test_failing_initialize_still_fails_closed_through_the_handler(self) -> None:
        """`ensure_connected()` adds no error handling of its own, so
        `connect()`'s fail-closed contract is preserved verbatim: a
        handler on a terminal whose `initialize()` returns `False` raises
        `TerminalConnectFailedError`, it never proceeds to read."""
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        refusing = FakeMT5(initialize_result=False)
        server = RtbMcpServer(cfg, self._unconnected(refusing))

        with pytest.raises(TerminalConnectFailedError):
            server.dispatch("read_account", {})


class TestCapabilityToolDefinitionsAreImmutable:
    """D4: the module-level `_CAPABILITY_TOOL_DEFINITIONS` registry is
    wrapped in `types.MappingProxyType` (mirroring `MODE_CAPABILITIES`),
    so no code can mutate the tool registry in place at runtime."""

    def test_item_assignment_raises_type_error(self) -> None:
        with pytest.raises(TypeError):
            _CAPABILITY_TOOL_DEFINITIONS["injected"] = None  # type: ignore[index]


class TestDirectDispatchArguments:
    def test_non_mapping_arguments_return_error_without_handler_and_unknown_tool_wins(
        self, fake_mt5
    ) -> None:
        server = RtbMcpServer(
            _terminal_config(Mode.AUDIT_READONLY, "args-guard"), _connected(fake_mt5)
        )
        result = server.dispatch("read_account", ["not-a-mapping"])
        assert '"error": "InvalidArgumentsError"' in result[0].text
        with pytest.raises(ToolNotFoundError):
            server.dispatch("missing-tool", ["not-a-mapping"])

    def test_emitted_error_name_is_coupled_to_the_class_not_a_literal(
        self, fake_mt5
    ) -> None:
        """`InvalidArgumentsError` is deliberately never raised (see its
        docstring): dispatch RETURNS this condition as data, per spec
        `rtb-mcp`, requirement "Direct Dispatch Rejects Malformed
        Argument Containers". The class is not decoration, though -- it
        is the single source of truth for the payload's `error` field.

        Be precise about what this pins, because it is easy to overstate,
        and narrower than it first looks in TWO ways.

        It does NOT independently detect a rename: rename the class and
        both sides of this assertion move together. What actually catches
        a rename is the pair -- the sibling test above asserts the
        human-readable literal `"InvalidArgumentsError"` against the real
        wire payload, and this file's import of the symbol fails outright
        if the class is gone.

        It does NOT pin PROVENANCE either. Revert `dispatch` to the
        duplicated literal and this test still passes, because that
        literal equals `__name__` -- it survives the very mutation that
        would undo the change. The derivation lives in `dispatch`'s own
        line and is held by review, not by an executable check.

        What it does pin is worth having on its own: the wire name and
        the exported class name are EQUAL, so the two can never disagree
        without a test going red."""
        server = RtbMcpServer(
            _terminal_config(Mode.AUDIT_READONLY, "args-name-coupling"), _connected(fake_mt5)
        )
        payload = json.loads(server.dispatch("read_account", ["not-a-mapping"])[0].text)
        assert payload["error"] == InvalidArgumentsError.__name__
        assert payload["status"] == "error"

    def test_invalid_arguments_error_is_never_raised_by_dispatch(self, fake_mt5) -> None:
        """The asymmetry with `ToolNotFoundError` is specified, not
        accidental. A client cannot catch this type; guard against a
        future refactor quietly turning the returned result into a
        raise, which would break every direct caller."""
        server = RtbMcpServer(
            _terminal_config(Mode.AUDIT_READONLY, "args-never-raised"), _connected(fake_mt5)
        )
        for container in (["not-a-mapping"], "string", 42, object()):
            result = server.dispatch("read_account", container)
            assert json.loads(result[0].text)["error"] == InvalidArgumentsError.__name__


class TestDirectDispatchMappingRegression:
    def test_none_and_custom_mapping_are_accepted(self, fake_mt5) -> None:
        from collections import UserDict

        server = RtbMcpServer(
            _terminal_config(Mode.AUDIT_READONLY, "mapping-guard"), _connected(fake_mt5)
        )
        assert "login" in server.dispatch("read_account", None)[0].text
        assert "login" in server.dispatch("read_account", UserDict())[0].text


class TestSdkDispatchConcurrencyAndParity:
    def _server(self, fake_mt5, terminal_id: str = "darwinex_demo") -> RtbMcpServer:
        return RtbMcpServer(
            _terminal_config(Mode.AUDIT_READONLY, terminal_id),
            _connected(fake_mt5),
        )

    def _replace_handler(self, server: RtbMcpServer, name: str, handler: object) -> None:
        server._tool_definitions[name] = server._tool_definitions[name]._replace(
            handler=handler
        )

    def test_blocking_sdk_dispatch_does_not_stall_the_event_loop(
        self, fake_mt5
    ) -> None:
        server = self._server(fake_mt5)
        dispatch_finished = threading.Event()

        def _blocking_dispatch(name: str, arguments: object):
            time.sleep(0.1)
            dispatch_finished.set()
            return [mcp_types.TextContent(type="text", text="done")]

        self._replace_handler(server, "read_account", _blocking_dispatch)

        async def _scenario() -> bool:
            call = asyncio.create_task(
                _sdk_call_handler(server)(_sdk_call_request("read_account", {}))
            )
            await asyncio.sleep(0.01)
            tick_ran_while_dispatch_blocked = not dispatch_finished.is_set()
            await call
            return tick_ran_while_dispatch_blocked

        assert asyncio.run(_scenario()) is True

    def test_sdk_dispatches_are_serialized_within_one_server(
        self, fake_mt5
    ) -> None:
        server = self._server(fake_mt5)
        guard = threading.Lock()
        active = 0
        maximum_active = 0

        def _observed_dispatch(name: str, arguments: object):
            nonlocal active, maximum_active
            with guard:
                active += 1
                maximum_active = max(maximum_active, active)
            time.sleep(0.05)
            with guard:
                active -= 1
            return [mcp_types.TextContent(type="text", text=name)]

        self._replace_handler(server, "read_account", _observed_dispatch)
        self._replace_handler(server, "read_market", _observed_dispatch)

        async def _scenario() -> None:
            handler = _sdk_call_handler(server)
            await asyncio.gather(
                handler(_sdk_call_request("read_account", {})),
                handler(_sdk_call_request("read_market", {})),
            )

        asyncio.run(_scenario())
        assert maximum_active == 1

    def test_serialization_is_per_server_not_global(
        self, fake_mt5
    ) -> None:
        other_mt5 = FakeMT5()
        first = self._server(fake_mt5, "audit_one")
        second = self._server(other_mt5, "audit_two")
        guard = threading.Lock()
        active = 0
        maximum_active = 0

        def _observed_dispatch(name: str, arguments: object):
            nonlocal active, maximum_active
            with guard:
                active += 1
                maximum_active = max(maximum_active, active)
            time.sleep(0.1)
            with guard:
                active -= 1
            return [mcp_types.TextContent(type="text", text=name)]

        self._replace_handler(first, "read_account", _observed_dispatch)
        self._replace_handler(second, "read_account", _observed_dispatch)

        async def _scenario() -> None:
            await asyncio.gather(
                _sdk_call_handler(first)(_sdk_call_request("read_account", {})),
                _sdk_call_handler(second)(_sdk_call_request("read_account", {})),
            )

        asyncio.run(_scenario())
        assert maximum_active == 2

    def test_sdk_worker_serializes_access_to_a_server_owned_sqlite_connection(
        self, fake_mt5
    ) -> None:
        server = self._server(fake_mt5)
        conn = db.connect(":memory:", check_same_thread=False)
        conn.execute("CREATE TABLE sdk_probe (value INTEGER NOT NULL)")
        definition = server._tool_definitions["read_account"]

        def _sqlite_handler(connection: object, arguments: dict[str, object]):
            conn.execute("INSERT INTO sdk_probe(value) VALUES (1)")
            count = conn.execute("SELECT COUNT(*) FROM sdk_probe").fetchone()[0]
            time.sleep(0.02)
            return [mcp_types.TextContent(type="text", text=str(count))]

        server._tool_definitions["read_account"] = definition._replace(
            handler=_sqlite_handler
        )

        async def _scenario() -> list[str]:
            handler = _sdk_call_handler(server)
            results = await asyncio.gather(
                handler(_sdk_call_request("read_account", {})),
                handler(_sdk_call_request("read_account", {})),
            )
            return [result.root.content[0].text for result in results]

        try:
            assert sorted(asyncio.run(_scenario())) == ["1", "2"]
            assert conn.execute("SELECT COUNT(*) FROM sdk_probe").fetchone()[0] == 2
        finally:
            conn.close()

    def test_sdk_envelope_matches_direct_dispatch_bytes(self, fake_mt5) -> None:
        server = self._server(fake_mt5)
        direct = server.dispatch("read_account", {})
        sdk_result = asyncio.run(
            _sdk_call_handler(server)(_sdk_call_request("read_account", {}))
        ).root

        assert [item.model_dump_json() for item in sdk_result.content] == [
            item.model_dump_json() for item in direct
        ]
        assert sdk_result.isError is False

    def test_direct_exception_and_sdk_error_envelope_keep_their_existing_contract(
        self, fake_mt5
    ) -> None:
        server = self._server(fake_mt5)
        message = "tool not found: 'missing-tool'"

        with pytest.raises(ToolNotFoundError, match=re.escape(message)):
            server.dispatch("missing-tool", {})

        sdk_result = asyncio.run(
            _sdk_call_handler(server)(_sdk_call_request("missing-tool", {}))
        ).root
        assert sdk_result.isError is True
        assert [item.text for item in sdk_result.content] == [message]


class TestResearchCampaignCreationDispatch:
    def test_create_campaign_contract_defaults_to_closed_funnel_fidelity(self) -> None:
        definition = next(
            item.tool
            for item in build_research_workflow_tool_definitions(None)
            if item.tool.name == "create_campaign"
        )

        assert "when execution_fidelity is omitted" in definition.description
        assert (
            "explicit null, malformed data, or a conflicting policy is refused"
            in definition.description
        )
        assert "false forbids it" not in definition.description
        assert "execution_fidelity" not in definition.inputSchema["required"]

    def _server(
        self, database: Path, fake_mt5, authoring_context, verification_context
    ) -> tuple[RtbMcpServer, sqlite3.Connection, int]:
        execution_profile_id = _seed_ready_execution_profile(database)
        conn = db.connect(database)
        context = ResearchWorkflowContext(conn=conn, now_fn=lambda: "2026-08-31T00:00:00Z")
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "research_01"),
            _connected(fake_mt5),
            authoring_context=authoring_context,
            verification_context=verification_context,
            research_workflow_context=context,
        )
        return server, conn, execution_profile_id

    def test_create_campaign_refuses_an_omitted_oos_promotion_policy(
        self, tmp_path: Path, fake_mt5, authoring_context, verification_context
    ) -> None:
        server, conn, execution_profile_id = self._server(
            tmp_path / "research-workflow.db",
            fake_mt5,
            authoring_context,
            verification_context,
        )
        try:
            body = _campaign_body(
                "20260831-eurusd-h1-mcp-policy-omitted-001",
                execution_profile_id=execution_profile_id,
            )
            body.pop("oos_promotion_policy")

            payload = json.loads(server.dispatch("create_campaign", body)[0].text)

            assert payload["ok"] is False
            assert payload["error"] == "ValidationError"
            assert "oos_promotion_policy" in payload["message"]
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
        finally:
            conn.close()

    @pytest.mark.parametrize("policy_name", ("none", "professional"))
    def test_create_campaign_persists_an_explicit_oos_promotion_policy(
        self,
        tmp_path: Path,
        fake_mt5,
        authoring_context,
        verification_context,
        policy_name: str,
    ) -> None:
        server, conn, execution_profile_id = self._server(
            tmp_path / f"research-workflow-{policy_name}.db",
            fake_mt5,
            authoring_context,
            verification_context,
        )
        try:
            body = _campaign_body(
                f"20260831-eurusd-h1-mcp-policy-{policy_name}-001",
                execution_profile_id=execution_profile_id,
            )
            body["oos_promotion_policy"] = policy_name

            payload = json.loads(server.dispatch("create_campaign", body)[0].text)

            assert payload["ok"] is True
            campaign = CampaignRepository(conn).get(body["campaign_id"])
            pin = OOSPromotionPolicyRepository(conn).get(campaign.id)
            assert pin is not None
            expected = (
                '{"name":"none","version":1}'
                if policy_name == "none"
                # A NEW campaign pins the current professional version (v4).
                else OOSPromotionPolicy.current_professional().canonical_json()
            )
            assert pin.policy_json == expected
        finally:
            conn.close()


class TestSqliteEnvelopeRegression:
    def test_busy_is_allowlisted_and_unknown_operational_error_is_loud(self) -> None:
        busy = sqlite3.OperationalError("busy")
        busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
        malformed = sqlite3.OperationalError("near SQL: syntax error")
        malformed.sqlite_errorcode = sqlite3.SQLITE_ERROR
        assert is_expected_sqlite_error(busy)
        assert not is_expected_sqlite_error(malformed)
