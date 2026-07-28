"""Tests for the production MCP stdio entrypoint, `python -m rtb.mcp`
(change `mcp-server-launcher`, `backend/src/rtb/mcp/__main__.py`).

Covers all 7 requirements / 18 scenarios of spec `mcp-stdio-entrypoint`:
R1 Registered Tools Exactly Match the Terminal's Derived Toolset, R2
Contexts Are Supplied Per Mode, R3 `portable` Connection Flag Is Derived
From Terminal Mode, R4 Only the JSON-RPC Protocol Reaches Stdout, R5
Operator Errors Exit With an Actionable Message Never a Traceback, R6 The
Campaign-Usage Seam Refuses Rather Than Fabricates, R7 The MT5 Connection
Is Released on Every Exit Path.

Fakes only -- no real terminal, no live MT5, no real MetaEditor/backtest
process spawn. `_build_research_adapters()` itself performs no I/O at
CONSTRUCTION time (only its returned closures would spawn a process, and
this file never dispatches `compile_project`/`run_smoke`/`run_semantic`/
`freeze_and_mint` through those REAL adapters) -- tests that need to
dispatch those tool names build a `VerificationContext` directly with
fake `compile_fn`/`smoke_fn`/`diagnostic_backtest_fn` callables (mirroring
`test_mcp_verification.py`'s own established fixture convention), wiring
in this module's REAL `_usage_fn` to prove ITS behavior specifically.
None of these tests carry `@pytest.mark.mt5live` / `@pytest.mark.
real_terminal` -- all run in the default suite.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import anyio
import pytest

import rtb.mcp.__main__ as mcp_main
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design, write_project_file
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.models import (
    AcceptanceExample,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.flow.verification import VerificationDeps, VerificationWorkspace
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.verification import VerificationContext
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.permissions.capabilities import MODE_CAPABILITIES, Capability
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository
from tests.conftest import read_kernel_version

_KERNEL_VERSION = read_kernel_version()
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"
_GOOD_SOURCE = (_FIXTURES_DIR / "good.mq5").read_text(encoding="utf-8")

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_FULL_RESEARCH_TOOL_NAMES = frozenset(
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
        "compile_project",
        "run_static_checks",
        "run_smoke",
        "run_semantic",
        "freeze_and_mint",
    }
)


def _terminal_config(
    mode: Mode, terminal_id: str, *, path: str = "C:/MT5/x/terminal64.exe", installed: bool = False
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=installed)


def _registry(*configs: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(configs))


def _connected(fake_mt5) -> MT5Connection:
    conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None, installed=True))
    conn.connect()
    return conn


# ---------------------------------------------------------------------------
# R3: portable is derived from mode, never hardcoded (task 2.7)
# ---------------------------------------------------------------------------


class TestDerivePortable:
    def test_research_connects_portable(self) -> None:
        assert mcp_main._derive_portable(Mode.RESEARCH) is True

    def test_audit_readonly_connects_non_portable(self) -> None:
        assert mcp_main._derive_portable(Mode.AUDIT_READONLY) is False


# ---------------------------------------------------------------------------
# R1: no Capability/MODE_CAPABILITIES drift from importing/using this module
# (task 2.5)
# ---------------------------------------------------------------------------


class TestCapabilityModelUnaltered:
    def test_capability_and_mode_capabilities_are_byte_identical_after_use(self) -> None:
        capability_before = tuple(Capability)
        mode_capabilities_before = {
            mode: frozenset(caps) for mode, caps in MODE_CAPABILITIES.items()
        }

        # Exercise the module (already imported above) via its pure helper.
        mcp_main._derive_portable(Mode.RESEARCH)

        assert tuple(Capability) == capability_before
        assert {mode: frozenset(caps) for mode, caps in MODE_CAPABILITIES.items()} == (
            mode_capabilities_before
        )


# ---------------------------------------------------------------------------
# R5: unknown --terminal-id (task 2.1)
# ---------------------------------------------------------------------------


class TestResolveTerminalOrExit:
    def test_unknown_terminal_id_lists_known_ids_no_keyerror(self) -> None:
        registry = _registry(
            _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"),
            _terminal_config(Mode.RESEARCH, "research_01"),
        )

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._resolve_terminal_or_exit(registry, "does_not_exist")

        message = str(exc_info.value)
        assert "does_not_exist" in message
        assert "darwinex_demo" in message
        assert "research_01" in message
        assert exc_info.value.__cause__ is not None
        assert isinstance(exc_info.value.__cause__, KeyError)

    def test_known_terminal_id_resolves(self) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        registry = _registry(cfg)

        resolved = mcp_main._resolve_terminal_or_exit(registry, "darwinex_demo")

        assert resolved is cfg


# ---------------------------------------------------------------------------
# R5: invalid --db path -- missing / 0-byte / foreign, no file created
# (task 2.2)
# ---------------------------------------------------------------------------


class TestPreflightDbPath:
    def test_missing_db_path_refuses_and_creates_nothing(self, tmp_path: Path) -> None:
        db_path = tmp_path / "does-not-exist.db"

        with pytest.raises(SystemExit, match="does not exist"):
            mcp_main._preflight_db_path(db_path)

        assert not db_path.exists()

    def test_directory_at_db_path_refuses(self, tmp_path: Path) -> None:
        db_dir = tmp_path / "a-directory"
        db_dir.mkdir()

        with pytest.raises(SystemExit, match="is a directory"):
            mcp_main._preflight_db_path(db_dir)

    def test_zero_byte_db_path_refuses(self, tmp_path: Path) -> None:
        db_path = tmp_path / "empty.db"
        db_path.touch()

        with pytest.raises(SystemExit, match="0-byte"):
            mcp_main._preflight_db_path(db_path)

    def test_foreign_database_with_tables_at_version_zero_refuses(self, tmp_path: Path) -> None:
        db_path = tmp_path / "foreign.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE invoices (id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        size_before = db_path.stat().st_size

        with pytest.raises(SystemExit, match="invoices"):
            mcp_main._preflight_db_path(db_path)

        # Preflight is read-only -- the file must be byte-for-byte untouched.
        assert db_path.stat().st_size == size_before

    def test_a_real_rtb_database_passes_preflight(self, tmp_path: Path) -> None:
        db_path = tmp_path / "rtb.db"
        conn = db.connect(db_path)
        conn.close()

        mcp_main._preflight_db_path(db_path)  # must not raise


# ---------------------------------------------------------------------------
# R5: unloadable --registry (task 2.3)
# ---------------------------------------------------------------------------


class TestLoadRegistryOrExit:
    def test_missing_registry_file_refuses(self, tmp_path: Path) -> None:
        registry_path = tmp_path / "does-not-exist.yaml"

        with pytest.raises(SystemExit, match="--registry"):
            mcp_main._load_registry_or_exit(str(registry_path))

    def test_malformed_yaml_refuses(self, tmp_path: Path) -> None:
        registry_path = tmp_path / "bad.yaml"
        registry_path.write_text("terminals: [this is not: valid: yaml: at all", encoding="utf-8")

        with pytest.raises(SystemExit, match="--registry"):
            mcp_main._load_registry_or_exit(str(registry_path))

    def test_schema_violation_refuses(self, tmp_path: Path) -> None:
        registry_path = tmp_path / "bad_schema.yaml"
        registry_path.write_text(
            "terminals:\n  - id: x\n    path: C:/y\n    mode: not_a_real_mode\n",
            encoding="utf-8",
        )

        with pytest.raises(SystemExit, match="--registry"):
            mcp_main._load_registry_or_exit(str(registry_path))


# ---------------------------------------------------------------------------
# R5: research terminal refused by the launch guard (task 5.4, partial)
# ---------------------------------------------------------------------------


class TestApproveOrExit:
    def test_audit_mode_terminal_is_refused(self) -> None:
        registry = _registry(_terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"))

        with pytest.raises(SystemExit, match="darwinex_demo"):
            mcp_main._approve_or_exit(registry, "darwinex_demo")

    def test_out_of_prefix_research_terminal_is_refused(self) -> None:
        registry = _registry(
            _terminal_config(
                Mode.RESEARCH, "rogue_research", path="C:/NotResearch/terminal64.exe"
            )
        )

        with pytest.raises(SystemExit, match="rogue_research"):
            mcp_main._approve_or_exit(registry, "rogue_research")

    def test_in_prefix_research_terminal_is_approved(self) -> None:
        registry = _registry(
            _terminal_config(
                Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe"
            )
        )

        approved = mcp_main._approve_or_exit(registry, "research_01")

        assert approved.terminal_id == "research_01"


# ---------------------------------------------------------------------------
# R5: cross-flag validation, both directions (tasks 2.11, 5.5)
# ---------------------------------------------------------------------------


class TestValidateCrossFlags:
    def test_audit_invocation_with_research_only_flag_is_refused(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        parser, args = mcp_main._parse_args(
            [
                "--terminal-id",
                "darwinex_demo",
                "--db",
                "X",
                "--registry",
                "Y",
                "--symbol",
                "EURUSD",
            ]
        )

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._validate_cross_flags(parser, args, Mode.AUDIT_READONLY)

        assert exc_info.value.code == 2
        assert "--symbol" in capsys.readouterr().err

    def test_audit_invocation_with_optional_workspace_root_flag_is_also_refused(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        parser, args = mcp_main._parse_args(
            [
                "--terminal-id",
                "darwinex_demo",
                "--db",
                "X",
                "--registry",
                "Y",
                "--workspace-root",
                "C:/wherever",
            ]
        )

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._validate_cross_flags(parser, args, Mode.AUDIT_READONLY)

        assert exc_info.value.code == 2
        assert "--workspace-root" in capsys.readouterr().err

    def test_audit_invocation_with_no_research_flags_passes(self) -> None:
        parser, args = mcp_main._parse_args(
            ["--terminal-id", "darwinex_demo", "--db", "X", "--registry", "Y"]
        )

        mcp_main._validate_cross_flags(parser, args, Mode.AUDIT_READONLY)  # must not raise

    def test_research_invocation_missing_required_flags_names_exactly_the_missing_ones(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        parser, args = mcp_main._parse_args(
            [
                "--terminal-id",
                "research_01",
                "--db",
                "X",
                "--registry",
                "Y",
                "--symbol",
                "EURUSD",
                "--period",
                "M15",
            ]
        )

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._validate_cross_flags(parser, args, Mode.RESEARCH)

        message = capsys.readouterr().err
        assert exc_info.value.code == 2
        for missing_flag in ("--from-date", "--to-date", "--min-trades", "--staging-root"):
            assert missing_flag in message
        # already-supplied flags must NOT be reported as missing
        assert "--symbol" not in message.split("requires:")[-1]

    def test_research_invocation_with_all_required_flags_passes(self) -> None:
        parser, args = mcp_main._parse_args(
            [
                "--terminal-id",
                "research_01",
                "--db",
                "X",
                "--registry",
                "Y",
                "--symbol",
                "EURUSD",
                "--period",
                "M15",
                "--from-date",
                "2024-01-01",
                "--to-date",
                "2024-01-02",
                "--min-trades",
                "1",
                "--staging-root",
                "C:/MT5/Research-01/staging",
            ]
        )

        mcp_main._validate_cross_flags(parser, args, Mode.RESEARCH)  # must not raise


# ---------------------------------------------------------------------------
# R4: logging is configured stderr-only (task 2.8)
# ---------------------------------------------------------------------------


class TestConfigureLogging:
    def test_root_handler_targets_stderr(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import logging
        import sys

        root = logging.getLogger()
        original_handlers = list(root.handlers)
        original_level = root.level
        for handler in original_handlers:
            root.removeHandler(handler)
        try:
            mcp_main._configure_logging()
            assert len(root.handlers) >= 1
            for handler in root.handlers:
                assert getattr(handler, "stream", None) is sys.stderr
        finally:
            for handler in list(root.handlers):
                root.removeHandler(handler)
            for handler in original_handlers:
                root.addHandler(handler)
            root.setLevel(original_level)


# ---------------------------------------------------------------------------
# R6: the usage seam refuses, never fabricates (unit-level; the
# dispatch-level proof is under TestFreezeAndMintUsageRefusal below)
# ---------------------------------------------------------------------------


class TestUsageFn:
    def test_usage_fn_always_raises_campaign_usage_unavailable_error(self) -> None:
        with pytest.raises(
            mcp_main.CampaignUsageUnavailableError, match="never been built|never built"
        ):
            mcp_main._usage_fn(campaign=object(), design=object())  # type: ignore[arg-type]

    def test_campaign_usage_unavailable_error_is_a_campaign_error(self) -> None:
        from rtb.campaign.errors import CampaignError

        assert issubclass(mcp_main.CampaignUsageUnavailableError, CampaignError)


# ---------------------------------------------------------------------------
# R7: connection.disconnect() runs on every exit path (task 2.10)
# ---------------------------------------------------------------------------


class _TrackingConnection:
    """A minimal stand-in exposing only `.disconnect()`, so
    `_guarantee_disconnect`/`_disconnect_quietly` can be exercised without
    a real `MT5Connection`."""

    def __init__(self, *, raise_on_disconnect: bool = False) -> None:
        self.disconnect_calls = 0
        self._raise_on_disconnect = raise_on_disconnect

    def disconnect(self) -> None:
        self.disconnect_calls += 1
        if self._raise_on_disconnect:
            raise RuntimeError("disconnect failed")


class TestGuaranteeDisconnect:
    def test_disconnect_called_on_normal_return(self) -> None:
        connection = _TrackingConnection()

        mcp_main._guarantee_disconnect(lambda: None, connection)  # type: ignore[arg-type]

        assert connection.disconnect_calls == 1

    def test_disconnect_called_and_original_exception_propagates(self) -> None:
        connection = _TrackingConnection()

        def _raise() -> None:
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            mcp_main._guarantee_disconnect(_raise, connection)  # type: ignore[arg-type]

        assert connection.disconnect_calls == 1

    def test_teardown_failure_never_masks_the_original_exception(self) -> None:
        connection = _TrackingConnection(raise_on_disconnect=True)

        def _raise() -> None:
            raise RuntimeError("original failure")

        with pytest.raises(RuntimeError, match="original failure"):
            mcp_main._guarantee_disconnect(_raise, connection)  # type: ignore[arg-type]

        assert connection.disconnect_calls == 1

    def test_teardown_failure_alone_does_not_raise_on_normal_return(self) -> None:
        connection = _TrackingConnection(raise_on_disconnect=True)

        mcp_main._guarantee_disconnect(lambda: None, connection)  # type: ignore[arg-type]

        assert connection.disconnect_calls == 1

    def test_interrupt_still_disconnects_and_propagates(self) -> None:
        connection = _TrackingConnection()

        def _interrupt() -> None:
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            mcp_main._guarantee_disconnect(_interrupt, connection)  # type: ignore[arg-type]

        assert connection.disconnect_calls == 1


class TestBootstrapDisconnectsOnConstructionFailure:
    def test_connection_released_if_server_construction_raises(
        self, fake_mt5, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`_guarantee_disconnect` in `main()` only wraps the SERVE phase --
        `RtbMcpServer.__init__` raising must still release the MT5
        connection, not propagate with a live connection left behind."""
        cfg = _terminal_config(
            Mode.AUDIT_READONLY, "darwinex_demo", path="C:/MT5/Darwinex-Demo/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))

        def _raising_server(*args: object, **kwargs: object) -> None:
            raise RuntimeError("simulated RtbMcpServer construction failure")

        monkeypatch.setattr(mcp_main, "RtbMcpServer", _raising_server)

        argv = [
            "--terminal-id", "darwinex_demo",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
        ]

        with pytest.raises(RuntimeError, match="simulated RtbMcpServer construction failure"):
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)

        assert fake_mt5.shutdown_called is True


# ---------------------------------------------------------------------------
# Full `_bootstrap()` integration: audit_readonly path (tasks 2.4, 2.6)
# ---------------------------------------------------------------------------


@pytest.fixture
def rtb_db_path(tmp_path: Path) -> Path:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    conn.close()
    return path


def _patch_registry(monkeypatch: pytest.MonkeyPatch, registry: TerminalRegistry) -> None:
    monkeypatch.setattr(mcp_main, "_load_registry_or_exit", lambda path: registry)


class TestBootstrapAuditReadonly:
    def test_audit_readonly_server_registers_exactly_the_three_read_tools(
        self, fake_mt5, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.AUDIT_READONLY, "darwinex_demo", path="C:/MT5/Darwinex-Demo/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = [
            "--terminal-id", "darwinex_demo",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
        ]

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)

        try:
            assert server.tool_names == {"read_account", "read_history", "read_market"}
            for forbidden in ("compile", "backtest", "optimize", "freeze_and_mint"):
                assert forbidden not in server.tool_names
        finally:
            connection.disconnect()

    def test_audit_readonly_construction_supplies_no_context_and_succeeds(
        self, fake_mt5, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.AUDIT_READONLY, "darwinex_real", path="C:/MT5/Darwinex-Real/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = [
            "--terminal-id", "darwinex_real",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
        ]

        # No AuthoringContextMissingError/VerificationContextMissingError
        # raised -- construction succeeds because audit_readonly's
        # granted capabilities require neither context.
        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        connection.disconnect()
        assert server.tool_names == {"read_account", "read_history", "read_market"}

    def test_audit_readonly_connection_is_non_portable_end_to_end(
        self, fake_mt5, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Mirrors `test_research_connection_is_portable_end_to_end` for the
        other direction -- without it, a regression hardcoding
        `portable = True` would pass the whole suite."""
        cfg = _terminal_config(
            Mode.AUDIT_READONLY, "darwinex_demo", path="C:/MT5/Darwinex-Demo/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = [
            "--terminal-id", "darwinex_demo",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
        ]

        _server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        connection.disconnect()

        assert fake_mt5.initialize_calls, "initialize() was never called"
        _args, kwargs = fake_mt5.initialize_calls[-1]
        assert kwargs["portable"] is False

    def test_audit_invocation_with_research_only_flag_refuses_before_any_connection(
        self,
        rtb_db_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        cfg = _terminal_config(
            Mode.AUDIT_READONLY, "darwinex_demo", path="C:/MT5/Darwinex-Demo/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))
        connect_calls: list[object] = []

        def _spy_factory() -> object:
            connect_calls.append(object())
            raise AssertionError("MT5 API factory must never be called")

        argv = [
            "--terminal-id", "darwinex_demo",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
            "--symbol", "EURUSD",
        ]

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._bootstrap(argv, mt5_api_factory=_spy_factory)

        assert exc_info.value.code == 2
        assert "--symbol" in capsys.readouterr().err
        assert connect_calls == []


# ---------------------------------------------------------------------------
# Full `_bootstrap()` integration: research path (tasks 5.1, 5.2, 5.3)
# ---------------------------------------------------------------------------


def _research_argv(
    *, db_path: Path, workspace_root: Path, staging_root: str = "C:/MT5/Research-01/staging"
) -> list[str]:
    return [
        "--terminal-id", "research_01",
        "--db", str(db_path),
        "--registry", "unused.yaml",
        "--symbol", "EURUSD",
        "--period", "M15",
        "--from-date", "2024-01-01",
        "--to-date", "2024-01-02",
        "--min-trades", "1",
        "--staging-root", staging_root,
        "--workspace-root", str(workspace_root),
    ]


class TestBootstrapResearch:
    def test_research_server_registers_full_generation_surface(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)

        try:
            assert server.tool_names == _FULL_RESEARCH_TOOL_NAMES
            # Declaration-only tools remain registered and inert.
            for declared in ("compile", "backtest", "optimize"):
                assert declared in server.tool_names
        finally:
            connection.disconnect()

    def test_research_server_construction_receives_both_contexts(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        # Construction itself is the proof: RtbMcpServer.__init__ raises
        # AuthoringContextMissingError/VerificationContextMissingError if
        # either context is absent while AUTHOR_STRATEGY/VERIFY_STRATEGY/
        # MINT_CANDIDATE are granted (unconditionally, for research).
        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        connection.disconnect()
        assert "register_strategy_design" in server.tool_names
        assert "freeze_and_mint" in server.tool_names

    def test_research_connection_is_portable_end_to_end(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        _server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        connection.disconnect()

        assert fake_mt5.initialize_calls, "initialize() was never called"
        _args, kwargs = fake_mt5.initialize_calls[-1]
        assert kwargs["portable"] is True

    def test_workspace_root_is_created_with_parents(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        workspace_root = tmp_path / "nested" / "generation"
        assert not workspace_root.exists()
        argv = _research_argv(db_path=rtb_db_path, workspace_root=workspace_root)

        _server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        connection.disconnect()

        assert workspace_root.is_dir()

    def test_bootstrap_wires_usage_fn_through_to_freeze_and_mint(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Pins `_bootstrap`'s `usage_fn=_usage_fn` wiring end-to-end,
        through `_bootstrap` itself rather than a hand-built
        `VerificationContext` -- a regression swapping `_usage_fn` for a
        fabricating stub would silently vacate `enforce_campaign_limits`
        while passing every other test. Adapters are monkeypatched to
        fakes only so this never spawns a real MetaEditor/backtest."""
        monkeypatch.setattr(mcp_main, "make_real_compile_fn", lambda *a, **k: _default_compile_fn)
        monkeypatch.setattr(
            mcp_main,
            "make_real_smoke_fn",
            lambda *a, **k: (lambda ex5_path: SmokeReport(passed=True, trades=5)),
        )
        monkeypatch.setattr(
            mcp_main,
            "make_real_diagnostic_fn",
            lambda *a, **k: (lambda ex5_path: _verifying_diagnostic_log()),
        )
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")
        design_id = "design-launcher-bootstrap-usage-01"
        setup_conn = db.connect(rtb_db_path)
        campaign = _register_and_author(
            setup_conn,
            tmp_path,
            design=_structured_design(strategy_id="launcher-bootstrap-usage-01"),
            design_id=design_id,
        )
        setup_conn.close()

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            assert _result_payload(
                server.dispatch("compile_project", {"design_id": design_id})
            )["ok"] is True
            mint_result = _result_payload(
                server.dispatch(
                    "freeze_and_mint",
                    {
                        "design_id": design_id,
                        "campaign_id": campaign.campaign_id,
                        "candidate_id": "candidate-launcher-bootstrap-usage-01",
                        "generation": 0,
                        "complexity_score": 1.0,
                    },
                )
            )
        finally:
            connection.disconnect()

        assert mint_result["status"] == "error"
        assert mint_result["error"] == "CampaignUsageUnavailableError"

    def test_research_terminal_refused_by_guard_attempts_no_connection_or_mkdir(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.RESEARCH, "rogue_research", path="C:/NotResearch/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        workspace_root = tmp_path / "should-never-exist"
        argv = [
            "--terminal-id", "rogue_research",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
            "--symbol", "EURUSD",
            "--period", "M15",
            "--from-date", "2024-01-01",
            "--to-date", "2024-01-02",
            "--min-trades", "1",
            "--staging-root", "C:/NotResearch/staging",
            "--workspace-root", str(workspace_root),
        ]

        def _spy_factory() -> object:
            raise AssertionError("MT5 API factory must never be called")

        with pytest.raises(SystemExit, match="rogue_research"):
            mcp_main._bootstrap(argv, mt5_api_factory=_spy_factory)

        assert not workspace_root.exists()

    def test_missing_kernel_root_refuses_before_workspace_creation(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        workspace_root = tmp_path / "generation"
        missing_kernel_root = tmp_path / "no-such-kernel"
        argv = [
            "--terminal-id", "research_01",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
            "--symbol", "EURUSD",
            "--period", "M15",
            "--from-date", "2024-01-01",
            "--to-date", "2024-01-02",
            "--min-trades", "1",
            "--staging-root", "C:/MT5/Research-01/staging",
            "--workspace-root", str(workspace_root),
            "--kernel-root", str(missing_kernel_root),
        ]

        with pytest.raises(SystemExit, match="kernel-root"):
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: (_ for _ in ()).throw(AssertionError))

        assert not workspace_root.exists()


# ---------------------------------------------------------------------------
# R6/R2 dispatch-level: the usage seam refuses honestly, and every other
# authoring/verify tool stays fully operational (tasks 5.6, 5.7)
# ---------------------------------------------------------------------------


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_launcher") -> Campaign:
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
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


def _authoring_context(conn: sqlite3.Connection, tmp_path: Path) -> AuthoringContext:
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    return AuthoringContext(workspace=workspace, now_fn=lambda: "2020-02-01T00:00:00Z")


def _default_compile_fn(mq5_path: Path) -> Path:
    ex5_path = mq5_path.with_suffix(".ex5")
    ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
    return ex5_path


def _launcher_verification_context(
    conn: sqlite3.Connection, tmp_path: Path, *, diagnostic_fn=None
) -> VerificationContext:
    """Builds a REAL `VerificationContext` wired with THIS module's REAL
    `_usage_fn` -- proving the launcher's own usage-seam wiring -- while
    keeping compile/smoke/diagnostic as plain fakes (mirrors
    `test_mcp_verification.py`'s own `_verification_context()` fixture),
    so dispatching `compile_project`/`run_smoke`/`run_semantic` here never
    spawns a real process."""
    workspace = VerificationWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    deps = VerificationDeps(
        compile_fn=_default_compile_fn,
        smoke_fn=lambda ex5_path: SmokeReport(passed=True, trades=5),
        diagnostic_backtest_fn=diagnostic_fn or (lambda ex5_path: _default_diagnostic_log()),
    )
    return VerificationContext(
        workspace=workspace,
        deps=deps,
        now_fn=lambda: "2020-02-02T00:00:00Z",
        usage_fn=mcp_main._usage_fn,
    )


def _default_diagnostic_log() -> str:
    return (
        f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=none;"
        "own_count=0;max_positions=1;lot=0.00;end=1"
    )


def _verifying_diagnostic_log() -> str:
    """Two SIGNAL_EVAL records on two distinct bars, both matching
    `_structured_design()`'s condition and reporting `signal=long` ->
    `SemanticOutcome.VERIFIED` clearing the evidence floor (change
    `rtb-flow-earned-ceiling-and-evidence-floor`)."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


def _parameter(name: str = "FastPeriod") -> ParameterDefinition:
    return ParameterDefinition(
        name=name,
        type=ParameterType.INT,
        default=10,
        minimum=2,
        maximum=50,
        step=1,
        optimizable=True,
    )


def _structured_design(*, strategy_id: str) -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Moving-average crossover fixture used only by launcher tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(_parameter(),),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-structured",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
        ),
    )


def _register_and_author(
    conn: sqlite3.Connection, tmp_path: Path, *, design: StrategyDesign, design_id: str
) -> Campaign:
    campaign = _make_campaign(conn)
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    register_strategy_design(
        workspace,
        design=design,
        design_id=design_id,
        campaign_id=campaign.id,
        created_at_utc="2020-02-01T00:00:00Z",
    )
    write_project_file(
        workspace, design_id=design_id, relpath=f"{design.strategy_id}.mq5", content=_GOOD_SOURCE
    )
    return campaign


def _result_payload(result: list) -> dict[str, object]:
    combined_text = " ".join(item.text for item in result)
    return json.loads(combined_text)


class TestFreezeAndMintUsageRefusal:
    def test_freeze_and_mint_refuses_honestly_naming_the_missing_seam(
        self, fake_mt5, tmp_path: Path
    ) -> None:
        conn = db.connect(":memory:")
        design = _structured_design(strategy_id="launcher-freeze-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-launcher-freeze-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_freeze_01")
        actx = _authoring_context(conn, tmp_path)
        vctx = _launcher_verification_context(
            conn, tmp_path, diagnostic_fn=lambda ex5_path: _verifying_diagnostic_log()
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch("compile_project", {"design_id": "design-launcher-freeze-01"})
        )
        assert compile_result["ok"] is True

        candidates_before = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        mint_result = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "design-launcher-freeze-01",
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "candidate-launcher-freeze-01",
                    "generation": 0,
                    "complexity_score": 1.0,
                },
            )
        )

        assert mint_result["status"] == "error"
        assert mint_result["error"] == "CampaignUsageUnavailableError"
        message = mint_result["message"]
        assert "never built" in message or "never been built" in message

        candidates_after = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert candidates_after == candidates_before  # no candidate row was written

    def test_authoring_and_verify_tools_are_unaffected_by_the_usage_refusal(
        self, fake_mt5, tmp_path: Path
    ) -> None:
        conn = db.connect(":memory:")
        design = _structured_design(strategy_id="launcher-unaffected-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-launcher-unaffected-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_unaffected_01")
        actx = _authoring_context(conn, tmp_path)
        vctx = _launcher_verification_context(
            conn, tmp_path, diagnostic_fn=lambda ex5_path: _verifying_diagnostic_log()
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        # `register_strategy_design`/`write_project_file` were already
        # exercised above via `_register_and_author`'s direct setup calls,
        # not `server.dispatch`; only `list_project_files` is dispatched.
        list_result = _result_payload(
            server.dispatch("list_project_files", {"design_id": "design-launcher-unaffected-01"})
        )
        assert "status" not in list_result or list_result.get("status") != "error"

        read_result = _result_payload(
            server.dispatch(
                "read_project_file",
                {
                    "design_id": "design-launcher-unaffected-01",
                    "relpath": f"Experts/{design.strategy_id}.mq5",
                },
            )
        )
        assert "status" not in read_result or read_result.get("status") != "error"

        prior_result = _result_payload(
            server.dispatch(
                "check_prior_attempts",
                {"design": design.model_dump(mode="json")},
            )
        )
        assert "status" not in prior_result or prior_result.get("status") != "error"

        # The 4 verify tools.
        static_result = _result_payload(
            server.dispatch("run_static_checks", {"design_id": "design-launcher-unaffected-01"})
        )
        assert static_result["passed"] is True

        compile_result = _result_payload(
            server.dispatch("compile_project", {"design_id": "design-launcher-unaffected-01"})
        )
        assert compile_result["ok"] is True

        smoke_result = _result_payload(
            server.dispatch("run_smoke", {"design_id": "design-launcher-unaffected-01"})
        )
        assert smoke_result["passed"] is True

        semantic_result = _result_payload(
            server.dispatch("run_semantic", {"design_id": "design-launcher-unaffected-01"})
        )
        assert semantic_result["outcome"] == "VERIFIED"


# ---------------------------------------------------------------------------
# R4: a full session emits no stray stdout bytes (task 2.9)
# ---------------------------------------------------------------------------


class TestFullStdioSessionStdoutPurity:
    def test_full_audit_mode_session_emits_no_stray_stdout_bytes(
        self, fake_mt5, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
        server = RtbMcpServer(cfg, _connected(fake_mt5))
        mcp_main._configure_logging()

        initialize_request = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "0.0"},
                },
            }
        )
        initialized_notification = json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        list_tools_request = json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )
        stdin_text = "\n".join(
            (initialize_request, initialized_notification, list_tools_request)
        ) + "\n"

        import io

        fake_stdin = anyio.wrap_file(io.StringIO(stdin_text))
        fake_stdout_buffer = io.StringIO()
        fake_stdout = anyio.wrap_file(fake_stdout_buffer)

        async def _run_one_round_trip() -> None:
            with anyio.move_on_after(5):
                await mcp_main._serve(server.mcp_server, fake_stdin, fake_stdout)

        anyio.run(_run_one_round_trip)

        captured = capsys.readouterr()
        assert captured.out == ""  # the REAL process stdout must stay byte-empty

        # Everything written must parse as JSON-RPC, AND the tools/list
        # reply (id=2) must actually be among them -- else a hung/broken
        # handshake (silently swallowed by `move_on_after(5)`) would leave
        # the buffer empty and this test would pass vacuously.
        replies_by_id: dict[object, dict] = {}
        for line in fake_stdout_buffer.getvalue().splitlines():
            if not line.strip():
                continue
            payload = json.loads(line)
            assert "jsonrpc" in payload
            if "id" in payload:
                replies_by_id[payload["id"]] = payload

        assert 2 in replies_by_id, "the tools/list reply (id=2) was never produced"
        assert "result" in replies_by_id[2]
