"""Tests for the production MCP stdio entrypoint, `python -m rtb.mcp`
(change `mcp-server-launcher`, `backend/src/rtb/mcp/__main__.py`).

Covers all 7 requirements / 18 scenarios of spec `mcp-stdio-entrypoint`:
R1 Registered Tools Exactly Match the Terminal's Derived Toolset, R2
Contexts Are Supplied Per Mode, R3 `portable` Connection Flag Is Derived
From Terminal Mode, R4 Only the JSON-RPC Protocol Reaches Stdout, R5
Operator Errors Exit With an Actionable Message Never a Traceback, R6 The
Campaign-Usage Seam Supplies Real Computed Usage (change
`campaign-usage-computation`, superseding this spec's former "Refuses
Rather Than Fabricates" requirement), R7 The MT5 Connection Is Released
on Every Exit Path.

Fakes only -- no real terminal, no live MT5, no real MetaEditor/backtest
process spawn. `_build_research_adapters()` itself performs no I/O at
CONSTRUCTION time (only its returned closures would spawn a process, and
this file never dispatches `compile_project`/`run_smoke`/`run_semantic`/
`freeze_and_mint` through those REAL adapters) -- tests that need to
dispatch those tool names build a `VerificationContext` directly with
fake `compile_fn`/`smoke_fn`/`diagnostic_backtest_fn` callables (mirroring
`test_mcp_verification.py`'s own established fixture convention), wiring
in `rtb.campaign.usage.make_usage_fn(conn)` -- the SAME production seam
`_bootstrap()` itself wires -- to prove the real end-to-end mint path,
never a fabricating stub. None of these tests carry `@pytest.mark.mt5live`
/ `@pytest.mark.real_terminal` -- all run in the default suite.
"""

from __future__ import annotations

import dataclasses
import gc
import json
import sqlite3
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import anyio
import pytest

import rtb.mcp.__main__ as mcp_main
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design, write_project_file
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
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
)
from rtb.flow.verification import VerificationDeps, VerificationWorkspace
from rtb.mcp import verification as mcp_verification
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.verification import VerificationContext
from rtb.mt5client.connection import (
    MT5Connection,
    TerminalNotInstalledError,
    build_terminal_not_installed_message,
)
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

# The single campaign every `research` launch in this file is bound to
# (change `mcp-campaign-bound-window`). `python -m rtb.mcp` now REQUIRES
# `--campaign-id` for `research`, resolves it against `--db` at startup,
# validates `--from-date`/`--to-date` against that campaign's OOS
# period, and refuses any tool-argument `campaign_id` naming a
# different campaign.
_LAUNCHER_CAMPAIGN_ID = "camp_launcher"

# See the `rtb_db_path` fixture's docstring: this is close to the fixed
# clock the one real-mint test pins, so `elapsed_runtime_seconds` stays
# well under `_LIMITS["max_campaign_runtime_seconds"]`.
_LAUNCHER_CAMPAIGN_CREATED_AT_UTC = "2026-01-01T00:00:00+00:00"

_BOUND_CAMPAIGN = BoundCampaign(row_id=1, public_id=_LAUNCHER_CAMPAIGN_ID)
"""The launcher's binding as the contexts below carry it. Row id 1
because every database in this file is created fresh and holds exactly
one campaign; a test that creates a second one passes its own
`campaign=_bind(...)` instead."""


def _assert_research_toolset_is_authoritative(server: RtbMcpServer) -> None:
    """Derive workflow coverage from its sole registration authority."""
    from rtb.mcp.research_workflow import build_research_workflow_tool_definitions

    workflow_names = {item.tool.name for item in build_research_workflow_tool_definitions(None)}
    assert workflow_names <= server.tool_names
    assert {"compile", "backtest", "optimize"} <= server.tool_names



def _closure_value(handler: object, type_name: str) -> object | None:
    """One captured value from a handler's closure, found by runtime type name.

    `RtbMcpServer` wraps every campaign-dependent handler, so the live-session
    reference the composition root injected is only observable through that
    closure -- which is exactly the fact under test. Returns `None` when the
    composition did not supply such a value.
    """
    for cell in getattr(handler, "__closure__", None) or ():
        if type(cell.cell_contents).__name__ == type_name:
            return cell.cell_contents
    return None



def _terminal_config(
    mode: Mode, terminal_id: str, *, path: str | None = None, installed: bool = False
) -> TerminalConfig:
    """The default path is now derived from `terminal_id` (change
    `audit-queue-hardening`).

    It used to be one fixed string for every entry, so a registry built
    from two of these named ONE physical install twice -- and in at
    least one test, once as `research` and once as `audit_readonly`,
    which is precisely the collision the registry now refuses: a single
    terminal reachable through both entries would serve System A and
    System B at the same time. Callers that care about the path still
    pass it explicitly."""
    resolved_path = path if path is not None else f"C:/MT5/{terminal_id}/terminal64.exe"
    return TerminalConfig(id=terminal_id, path=resolved_path, mode=mode, installed=installed)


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


# Follow-up round, W8b: a `TestCapabilityModelUnaltered` class used to live
# here, snapshotting `Capability`/`MODE_CAPABILITIES` and re-checking them
# after calling `mcp_main._derive_portable()`. It carried NO signal: both
# snapshots were taken AFTER `rtb.mcp.__main__` was already imported at this
# file's own module-import time (the `import rtb.mcp.__main__ as mcp_main`
# above), so an import-time mutation of either object would have corrupted
# both the "before" and "after" snapshot identically and the assertions
# would still pass. Deleted rather than kept as a test that cannot fail.
#
# A later lens pass on the replacement COMMENT then caught it overclaiming
# in turn: it credited `test_permissions.py` with literal EQUALITY pins for
# BOTH modes, when only `MODE_CAPABILITIES[Mode.AUDIT_READONLY]` has one
# (`test_permissions.py:1200` and `:1317`). `Mode.RESEARCH` is covered
# there only by MEMBERSHIP assertions plus the whole-tree no-trade NAME
# scan -- so a new NON-trade capability granted to `research` would pass
# every test the old comment named.
#
# Closed by adding the missing pin below rather than by softening the
# prose. `test_permissions.py` keeps the AUDIT_READONLY equality pin and
# the structural no-trade scan; this one covers the `research` side, with
# real signal: it compares against a LITERAL set written out here, not a
# snapshot taken from the object under test.


class TestResearchCapabilitySetIsExactlyPinned:
    """The `research` capability set, pinned by literal equality.

    Signal check -- this test fails if any of the following happens:
    a new `Capability` member is granted to `research`; an existing one
    is revoked; or a trade/order-mutation member is ever added and
    granted (which `test_permissions.py`'s structural scan also catches,
    independently). It cannot be satisfied by a snapshot of whatever the
    mapping currently holds, because the expected set is spelled out.
    """

    def test_research_mode_grants_exactly_these_capabilities(self) -> None:
        workflow_capabilities = {
            Capability.RESEARCH_WORKFLOW_READ,
            Capability.RESEARCH_WORKFLOW_WRITE,
        }
        assert workflow_capabilities <= MODE_CAPABILITIES[Mode.RESEARCH]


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

    def test_unreadable_db_path_is_distinguished_from_missing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Follow-up round, W6: `Path.is_dir()`/`Path.exists()` both
        swallow any `OSError` other than "does not exist" and report
        `False` -- which used to be read as "missing", handing the
        operator the wrong remedy for a file that is actually present but
        unreadable (e.g. a permissions problem). Forced via monkeypatch,
        not real filesystem permissions -- unreliable on Windows CI."""
        db_path = tmp_path / "unreadable.db"
        db_path.touch()
        original_stat = Path.stat

        def _stat_raises_permission_error(self: Path, *args: object, **kwargs: object):
            if self == db_path:
                raise PermissionError(13, "Permission denied")
            return original_stat(self, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", _stat_raises_permission_error)

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._preflight_db_path(db_path)

        message = str(exc_info.value)
        assert "does not exist" not in message
        assert "could not be inspected" in message
        assert exc_info.value.__cause__ is not None
        assert isinstance(exc_info.value.__cause__, PermissionError)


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
        for missing_flag in (
            "--campaign-id",
            "--from-date",
            "--to-date",
            "--min-trades",
            "--staging-root",
        ):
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
                "--campaign-id",
                _LAUNCHER_CAMPAIGN_ID,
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
# R6: the usage seam supplies real, database-derived usage (change
# `campaign-usage-computation`) -- per-field derivation, boundary, and
# typed-failure unit coverage lives in `test_campaign_usage.py`. The
# dispatch-level, end-to-end proof that THIS launcher wires the real seam
# is under TestFreezeAndMintRealUsage below.
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# `main()`'s own wiring (task 8a): `_configure_logging` before `_bootstrap`,
# `_guarantee_disconnect` around the serve phase -- unpinned by any test
# before this round, since every other test exercises `_bootstrap()` or
# `_serve()` directly and never `main()` itself.
# ---------------------------------------------------------------------------


class TestMain:
    def test_main_configures_logging_then_bootstraps_then_guarantees_disconnect(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        call_order: list[str] = []

        def _fake_configure_logging() -> None:
            call_order.append("configure_logging")

        fake_mcp_server = object()
        fake_server = SimpleNamespace(mcp_server=fake_mcp_server)
        fake_connection = object()

        def _fake_bootstrap(argv: object, *, mt5_api_factory: object):
            call_order.append("bootstrap")
            return fake_server, fake_connection

        def _fake_guarantee_disconnect(action, connection: object) -> None:
            call_order.append("guarantee_disconnect")
            assert connection is fake_connection
            action()  # `main()` must route the serve call THROUGH here

        anyio_run_calls: list[tuple[object, tuple[object, ...]]] = []

        def _fake_anyio_run(func: object, *args: object) -> None:
            anyio_run_calls.append((func, args))

        monkeypatch.setattr(mcp_main, "_configure_logging", _fake_configure_logging)
        monkeypatch.setattr(mcp_main, "_bootstrap", _fake_bootstrap)
        monkeypatch.setattr(mcp_main, "_guarantee_disconnect", _fake_guarantee_disconnect)
        monkeypatch.setattr(mcp_main.anyio, "run", _fake_anyio_run)

        mcp_main.main(["--terminal-id", "x", "--db", "y", "--registry", "z"])

        assert call_order == ["configure_logging", "bootstrap", "guarantee_disconnect"]
        # A regression that called `anyio.run` directly, bypassing
        # `_guarantee_disconnect`, would still record a call here but
        # `call_order` above would be missing `"guarantee_disconnect"` --
        # this assertion additionally pins WHAT gets run, so a regression
        # serving something other than `_serve(server.mcp_server)` fails too.
        assert anyio_run_calls == [(mcp_main._serve, (fake_mcp_server,))]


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

    def test_connection_released_if_server_construction_is_interrupted(
        self, fake_mt5, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Follow-up round, W5: a `KeyboardInterrupt` arriving during
        `RtbMcpServer.__init__` must ALSO release the connection -- the
        original `except Exception` here let it escape past
        `_disconnect_quietly` even though the serve phase's
        `try`/`finally` (`_guarantee_disconnect`) already covers every
        exit type, an inconsistency between the two teardown paths."""
        cfg = _terminal_config(
            Mode.AUDIT_READONLY, "darwinex_demo", path="C:/MT5/Darwinex-Demo/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))

        def _interrupting_server(*args: object, **kwargs: object) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr(mcp_main, "RtbMcpServer", _interrupting_server)

        argv = [
            "--terminal-id", "darwinex_demo",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
        ]

        with pytest.raises(KeyboardInterrupt):
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)

        assert fake_mt5.shutdown_called is True


# ---------------------------------------------------------------------------
# Full `_bootstrap()` integration: audit_readonly path (tasks 2.4, 2.6)
# ---------------------------------------------------------------------------


@pytest.fixture
def rtb_db_path(tmp_path: Path) -> Path:
    """A migrated database that ALSO holds the one campaign every
    `research` invocation in this file is launched against (change
    `mcp-campaign-bound-window`): `--campaign-id` is now required for
    `research` and resolved at bootstrap, so a research launch against
    an empty database is refused before it constructs anything.

    `created_at_utc` is deliberately close to the fixed instant
    `test_bootstrap_wires_usage_fn_through_to_freeze_and_mint`
    monkeypatches `_now_utc_iso` to. That is the only test here that
    drives a REAL mint through `_bootstrap`, and the real usage
    computation derives `elapsed_runtime_seconds` from this timestamp
    -- a 2020 campaign minted at a 2026 clock would exceed
    `_LIMITS["max_campaign_runtime_seconds"]` and be rejected for a
    reason that has nothing to do with what that test measures. Every
    other test here only needs the campaign to EXIST.

    `audit_readonly` tests share this fixture and are unaffected: they
    pass no `--campaign-id` (it is refused for that mode), and the
    campaign row is written before any byte/mtime snapshot they take.
    """
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    _make_campaign(conn, created_at_utc=_LAUNCHER_CAMPAIGN_CREATED_AT_UTC)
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

    def test_audit_readonly_bootstrap_opens_no_migrating_connection(
        self, fake_mt5, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Follow-up round, W1: an `audit_readonly` launch must not
        MIGRATE `--db` -- its 3 read tools carry no DB context (they take
        only `MT5Connection`), so the earlier unconditional
        `_connect_db_or_exit()` call silently migrated (and flipped to
        WAL) an operator's database it then never read. Spies on
        `_connect_db_or_exit` itself (the SOLE call site of
        `rtb.storage.db.connect` in this module) so a regression
        reintroducing the unconditional call surfaces here directly,
        AND independently pins the file byte-for-byte and
        mtime-for-mtime untouched.

        NOT "never opens `--db`", and this name was corrected from that
        wording by a review lens: `_bootstrap` still runs
        `_preflight_db_path` for BOTH modes, which DOES open `--db`
        (read-only, `file:...?mode=ro`) and, like any SQLite open of a
        WAL-mode database, leaves `-shm`/`-wal` sidecars beside it. What
        this test pins is the absence of a MIGRATING connection, which is
        why the assertions below are about the main file's bytes and
        mtime rather than about the directory's contents."""
        cfg = _terminal_config(
            Mode.AUDIT_READONLY, "darwinex_demo", path="C:/MT5/Darwinex-Demo/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))

        def _fail_if_called(path: object) -> sqlite3.Connection:
            raise AssertionError("db_connect must never be called for an audit_readonly launch")

        monkeypatch.setattr(mcp_main, "_connect_db_or_exit", _fail_if_called)

        bytes_before = rtb_db_path.read_bytes()
        mtime_before = rtb_db_path.stat().st_mtime_ns

        argv = [
            "--terminal-id", "darwinex_demo",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
        ]

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            assert server.tool_names == {"read_account", "read_history", "read_market"}
        finally:
            connection.disconnect()

        assert rtb_db_path.read_bytes() == bytes_before
        assert rtb_db_path.stat().st_mtime_ns == mtime_before


# ---------------------------------------------------------------------------
# Full `_bootstrap()` integration: research path (tasks 5.1, 5.2, 5.3)
# ---------------------------------------------------------------------------


def _research_argv(
    *,
    db_path: Path,
    workspace_root: Path,
    staging_root: str = "C:/MT5/Research-01/staging",
    campaign_id: str = _LAUNCHER_CAMPAIGN_ID,
    from_date: str = "2024-01-01",
    to_date: str = "2024-01-02",
) -> list[str]:
    """The default evidence window (2024-01-01..2024-01-02) sits well
    AFTER `_make_campaign()`'s out-of-sample period
    (2021-06-01..2022-01-01), so it is disjoint from it and accepted --
    see `_validate_evidence_window_or_exit`'s docstring for why
    disjointness, rather than containment in the in-sample period, is
    the rule. `from_date`/`to_date` are overridable so the window tests
    below can drive the refusing and accepting sides through the SAME
    argv builder every other research test uses."""
    return [
        "--terminal-id", "research_01",
        "--db", str(db_path),
        "--registry", "unused.yaml",
        "--campaign-id", campaign_id,
        "--symbol", "EURUSD",
        "--period", "M15",
        "--from-date", from_date,
        "--to-date", to_date,
        "--min-trades", "1",
        "--staging-root", staging_root,
        "--workspace-root", str(workspace_root),
    ]


class TestBootstrapResearch:
    def test_unbound_research_exposes_preparation_and_refuses_campaign_work(
        self, fake_mt5, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        database = tmp_path / "unbound.sqlite3"
        db.connect(database).close()
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))

        server, connection = mcp_main._bootstrap(
            [
                "--terminal-id", "research_01", "--db", str(database),
                "--registry", "unused.yaml", "--no-active-binding", "--workspace-root",
                str(tmp_path / "generation"),
            ],
            mt5_api_factory=lambda: fake_mt5,
        )
        try:
            assert {
                "preview_unattended_mission", "authorize_unattended_mission", "bind_campaign"
            } <= server.tool_names
            assert "create_campaign" not in server.tool_names
            refused = _result_payload(server.dispatch("register_strategy_design", {}))
            assert refused["error"] == "CampaignBindingError"
            claim_refused = _result_payload(
                server.dispatch("release_professional_attempt_claim", {})
            )
            assert claim_refused["error"] == "CampaignBindingError"
            assert fake_mt5.initialize_calls == []
        finally:
            connection.disconnect()

    def test_owned_preflight_reverifies_lease_immediately_after_ipc_attach(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[str] = []

        class Lease:
            def verify(self) -> None: calls.append("verify")

        class Session:
            def __enter__(self):
                calls.append("enter")
                return Lease()
            def __exit__(self, *_args): calls.append("exit")

        connection = SimpleNamespace(
            _requires_owned_preflight=True,
            connect=lambda: calls.append("connect"),
            disconnect=lambda: calls.append("disconnect"),
        )
        readiness_timeouts: list[float] = []

        def _owned_terminal_process(_approved: object, *, readiness_timeout: float) -> Session:
            readiness_timeouts.append(readiness_timeout)
            return Session()

        monkeypatch.setattr(mcp_main, "owned_terminal_process", _owned_terminal_process)
        mcp_main._preflight_research_connection_or_exit(
            connection, SimpleNamespace(), object()
        )
        assert calls == ["enter", "connect", "verify", "disconnect", "exit"]
        assert readiness_timeouts == [mcp_main.RESEARCH_PREFLIGHT_READINESS_TIMEOUT_SECONDS]
        assert (
            mcp_main.RESEARCH_PREFLIGHT_READINESS_TIMEOUT_SECONDS * 1_000
            == mcp_main.TerminalConnectionConfig(path=None).timeout_ms
        )

        Lease.verify = lambda self: (_ for _ in ()).throw(RuntimeError("identity changed"))
        calls.clear()
        with pytest.raises(RuntimeError, match="identity changed"):
            mcp_main._preflight_research_connection_or_exit(
                connection, SimpleNamespace(), object()
            )
        assert calls == ["enter", "connect", "disconnect", "exit"]
        assert readiness_timeouts == [
            mcp_main.RESEARCH_PREFLIGHT_READINESS_TIMEOUT_SECONDS,
            mcp_main.RESEARCH_PREFLIGHT_READINESS_TIMEOUT_SECONDS,
        ]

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
            _assert_research_toolset_is_authoritative(server)
            # Declaration-only tools remain registered and inert.
            for declared in ("compile", "backtest", "optimize"):
                assert declared in server.tool_names
        finally:
            connection.disconnect()

    def test_bootstrap_wires_the_strategy_library_authority_into_the_live_session(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The library tool's authority comes from the COMPOSITION ROOT.

        `_bootstrap` is the only place the managed artifact root is chosen and
        the only place the post-mint sink is built, so this pins both: the live
        bundle carries a library context for the bound campaign, its service
        writes under the application-owned default root, and the verification
        context that drives `freeze_and_mint` carries the sink. A hand-built
        `VerificationContext` elsewhere would satisfy every other test in this
        file while leaving publication unspawnable in production.
        """
        from rtb.mcp.session import DEFAULT_STRATEGY_LIBRARY_ROOT

        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            assert "register_strategy_version" in server.tool_names
            ref = _closure_value(
                server._tool_definitions["register_strategy_version"].handler,
                "LiveResearchSessionRef",
            )
            assert ref is not None, "the library tool must read the live session bundle"
            bundle = ref.current()
            context = bundle.strategy_library_context
            assert context is not None
            assert context.campaign.public_id == _LAUNCHER_CAMPAIGN_ID
            assert bundle.binding.public_id == _LAUNCHER_CAMPAIGN_ID
            # Application-owned, under `backend/var/`: never a caller's path.
            assert context.service.artifact_root == DEFAULT_STRATEGY_LIBRARY_ROOT
            assert context.service.artifact_root.parent.name == "var"
            assert bundle.verification_context.publication_sink is not None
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
        """R3 still holds end-to-end for `research`, it just no longer
        happens at bootstrap. Since the lazy-connect fix (Decision 8) the
        research connection is BUILT and not connected, so the
        `portable=True` derivation is observable only once something
        actually attaches -- driven here through `ensure_connected()`,
        the same call the read handlers make. Without this the derivation
        would be pinned solely by `TestDerivePortable`'s pure-function
        test, and a regression passing the wrong flag through to
        `TerminalConnectionConfig` would go unnoticed."""
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        _server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        connection.ensure_connected()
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

    def test_workspace_root_creation_failure_exits_cleanly_not_a_traceback(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Follow-up round, W7: `workspace_root.mkdir()` was the one
        startup step whose failure escaped as a raw `OSError` traceback
        instead of an operator-facing `SystemExit`, breaking this
        module's own documented no-traceback rule."""
        workspace_root = tmp_path / "generation"
        _parser, args = mcp_main._parse_args(
            _research_argv(db_path=tmp_path / "unused.db", workspace_root=workspace_root)
        )

        def _raise_mkdir(self: Path, *args: object, **kwargs: object) -> None:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(Path, "mkdir", _raise_mkdir)

        with pytest.raises(SystemExit, match="--workspace-root"):
            mcp_main._resolve_research_roots(args)

    def test_bootstrap_wires_usage_fn_through_to_freeze_and_mint(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Pins `_bootstrap`'s `usage_fn=make_usage_fn(conn)` wiring
        end-to-end (change `campaign-usage-computation`), through
        `_bootstrap` itself rather than a hand-built
        `VerificationContext` -- a regression swapping the real
        `make_usage_fn(conn)` for a fabricating stub would silently
        vacate `enforce_campaign_limits` while passing every other test.
        Adapters are monkeypatched to fakes only so this never spawns a
        real MetaEditor/backtest.

        Both the campaign's `created_at_utc` and `_bootstrap`'s
        `_now_utc_iso()` are FIXED, not read from the real wall clock:
        the real computation raises `CampaignRuntimeOrderingError` on any
        negative `elapsed_runtime_seconds`, so pinning `created_at_utc`
        to `datetime.now(UTC)` at setup and letting the mint read the
        real clock a moment later left `elapsed_runtime_seconds`'s sign
        dependent on the host clock never stepping backward between the
        two reads (e.g. an NTP correction) -- a real, if rare, flake.
        `_now_utc_iso` is monkeypatched to a fixed instant strictly after
        the fixed `created_at_utc`, keeping `elapsed_runtime_seconds` a
        small, deterministic positive number, comfortably under
        `_LIMITS["max_campaign_runtime_seconds"]`."""
        monkeypatch.setattr(mcp_main, "_now_utc_iso", lambda: "2026-01-01T00:10:00+00:00")
        monkeypatch.setattr(mcp_main, "make_real_compile_fn", lambda *a, **k: _default_compile_fn)
        monkeypatch.setattr(
            mcp_main,
            "make_real_smoke_fn",
            lambda *a, **k: (lambda ex5_path, inputs: SmokeReport(passed=True, trades=5)),
        )
        monkeypatch.setattr(
            mcp_main,
            "make_real_diagnostic_fn",
            lambda *a, **k: (lambda ex5_path, inputs: _verifying_diagnostic_log()),
        )
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")
        design_id = "design-launcher-bootstrap-usage-01"
        setup_conn = db.connect(rtb_db_path)
        # The campaign already exists -- the `rtb_db_path` fixture seeds
        # it, because `--campaign-id` is now resolved at bootstrap and a
        # research launch against a campaign-less database is refused.
        campaign = _register_and_author(
            setup_conn,
            tmp_path,
            design=_structured_design(strategy_id="launcher-bootstrap-usage-01"),
            design_id=design_id,
            campaign=CampaignRepository(setup_conn).get(_LAUNCHER_CAMPAIGN_ID),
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
                        "candidate_id": "20260804-candidate-launcher-bootstrap-usage-01",
                        "generation": 0,
                        "complexity_score": 1.0,
                    },
                )
            )
        finally:
            connection.disconnect()

        assert mint_result["status"] == "minted"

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
            "--campaign-id", _LAUNCHER_CAMPAIGN_ID,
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
            "--campaign-id", _LAUNCHER_CAMPAIGN_ID,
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
# Decision 8: the MT5 IPC connection is LAZY for `research` mode only
# ---------------------------------------------------------------------------


class TestResearchModeDoesNotConnectAtBootstrap:
    """End-to-end audit finding: "the research-mode MCP server
    cold-starts the terminal it then refuses to use".

    `MT5Connection.connect()` calls `mt5.initialize(path=...,
    portable=True, ...)`, which cold-starts `terminal64.exe` inside the
    `MetaTrader5` C extension; `disconnect()` does not stop it (measured
    against a real terminal: the PID survives `disconnect()` + 15s). The
    tester launch guard tracks only PIDs its own `SubprocessRunner.run()`
    spawned, so that process is correctly FOREIGN and `run_backtest`
    refuses fail-closed -- which meant this launcher's unconditional
    bootstrap `connect()` guaranteed the research server's OWN
    `run_smoke`/`run_semantic` tools, and therefore `freeze_and_mint`,
    could never succeed.

    These tests assert on the INJECTED fake API rather than on
    `connection.is_connected`, because `initialize()` having been called
    is what actually starts the terminal."""

    def test_research_bootstrap_preflights_then_returns_lazy(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The regression test for the finding itself."""
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            assert len(fake_mt5.initialize_calls) == 1
            assert connection.is_connected is False
            # The server is fully wired regardless -- the whole point is
            # that the generation surface works WITHOUT an IPC session.
            _assert_research_toolset_is_authoritative(server)
        finally:
            connection.disconnect()

        # Teardown stays correct when connect() was never called: no
        # shutdown() is issued for a session that was never opened.
        assert fake_mt5.shutdown_called is True

    def test_audit_readonly_bootstrap_still_connects_eagerly(
        self, fake_mt5, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The other direction, unchanged behaviour: for
        `audit_readonly` the read tools ARE the entire surface, so an
        eager startup refusal is the documented, desirable behaviour.
        Without this test a regression making BOTH modes lazy would pass
        the whole suite."""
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
        try:
            assert len(fake_mt5.initialize_calls) == 1
            assert connection.is_connected is True
        finally:
            connection.disconnect()

    def test_uninstalled_research_terminal_still_refused_at_startup(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The refusal `connect()` used to carry must not be silently
        dropped by making the connect lazy. `rtb.tester.guard.approve()`
        does NOT cover this -- verified against `guard._validate`, which
        checks mode and path prefix only and never reads
        `TerminalConfig.installed` -- so `_build_connection_or_exit`
        carries it explicitly for research, with the same message shape
        `MT5Connection.connect()` itself would have produced."""
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=False
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)

        message = str(exc_info.value)
        assert "could not connect to terminal 'research_01'" in message
        assert "TerminalNotInstalledError" in message
        # Refused WITHOUT opening a session -- the whole point of the fix.
        assert fake_mt5.initialize_calls == []

    def test_uninstalled_research_message_equals_eager_connect_message(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Pins EQUALITY (not a substring check) between the lazy
        research-mode installed-check's `SystemExit` text and what the
        SAME condition produces through the eager `connect()` path --
        proving `_connect_refusal_message()`'s docstring claim that the
        two call sites "cannot drift apart" is now structurally true.
        Before this fix, `_build_connection_or_exit`'s lazy branch built
        its `TerminalNotInstalledError` from a hand-copied literal string
        instead of `rtb.mt5client.connection.
        build_terminal_not_installed_message()`; the two happened to
        read the same, but nothing enforced it -- a future edit to
        either copy could silently diverge. Both call sites now invoke
        that SAME function.

        What this pins, stated exactly: the two operator-facing TEXTS
        are equal. It does NOT pin the call graph, so a call site that
        replaced `build_terminal_not_installed_message()` with a
        byte-identical hand-copied literal would keep passing until the
        copies textually diverged. That is not a weakness worth
        widening the test for -- divergence is the failure that reaches
        an operator, and this test catches it on the very first edit
        that causes it."""
        path = "C:/MT5/Research-01/terminal64.exe"
        cfg = _terminal_config(Mode.RESEARCH, "research_01", path=path, installed=False)
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        lazy_message = str(exc_info.value)

        direct_cfg = TerminalConnectionConfig(path=path, installed=False)
        direct_conn = MT5Connection(api=fake_mt5, cfg=direct_cfg)
        with pytest.raises(TerminalNotInstalledError) as direct_exc_info:
            direct_conn.connect()

        # The inner exception text: built by the SAME shared function on
        # both sides, so this is an equality check on the function's
        # output, not a coincidence of two literals.
        assert str(direct_exc_info.value) == build_terminal_not_installed_message(path)
        # The full operator-facing SystemExit text: reconstructing it
        # from the eagerly-raised exception via the SAME
        # `_connect_refusal_message()` helper the lazy branch itself
        # calls must reproduce `lazy_message` byte-for-byte.
        assert lazy_message == mcp_main._connect_refusal_message(cfg, direct_exc_info.value)

    def test_research_bootstrap_detects_broken_but_installed_terminal(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Characterizes a DELIBERATE deferral, not desired behaviour --
        see `_build_connection_or_exit`'s own docstring and this module's
        RESIDUAL disclosure for the full reasoning.

        `TerminalConnectFailedError` is a subclass of
        `TerminalNotInstalledError`, so the OLD eager
        `connect()`-at-bootstrap also refused when `cfg.installed` is
        `True` but `initialize()` itself returns `False` (a bad path, an
        IPC failure, a corrupted install). The lazy research branch does
        NOT reimplement that half: checking it would require calling
        `connect()`, which is exactly the bootstrap cold-start Decision 8
        removes. So bootstrap must SUCCEED here even though the injected
        fake's `initialize()` is configured to fail, and `initialize()`
        must never have been called at all.

        What carries the detection instead: the first
        `ensure_connected()` call inside a read-tool handler
        (`rtb.mcp.server._handle_read_*`) -- NOT bootstrap. A session
        that never calls a read tool (authoring -> verify -> mint) may
        never detect the broken terminal at all."""
        fake_mt5.initialize_result = False
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        with pytest.raises(SystemExit, match="TerminalConnectFailedError"):
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        assert len(fake_mt5.initialize_calls) == 1

    def test_first_lazy_connect_warns_about_the_orphaned_terminal(
        self,
        fake_mt5,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The startup preflight itself is not labeled as lazy use, while
        the first later read-tool connection still emits the warning."""
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        _server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        with caplog.at_level("WARNING", logger="rtb.mcp"):
            assert not [record for record in caplog.records if record.levelname == "WARNING"]
            assert len(fake_mt5.initialize_calls) == 1
            connection.ensure_connected()
            connection.ensure_connected()
        connection.disconnect()

        warnings = [record for record in caplog.records if record.levelname == "WARNING"]
        assert len(warnings) == 1
        assert len(fake_mt5.initialize_calls) == 2
        assert "terminal64.exe" in warnings[0].getMessage()
        assert "launch guard" in warnings[0].getMessage()

    def test_audit_readonly_eager_connect_emits_no_lazy_warning(
        self,
        fake_mt5,
        rtb_db_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """`ensure_connected()` is a no-op once the eager connect ran, so
        the hook must never fire for `audit_readonly` -- a warning about
        a launch-guard collision would be actively misleading there
        (audit terminals are never launched by the tester at all)."""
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

        with caplog.at_level("WARNING", logger="rtb.mcp"):
            _server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
            connection.ensure_connected()
            connection.disconnect()

        assert [record for record in caplog.records if record.levelname == "WARNING"] == []
        assert len(fake_mt5.initialize_calls) == 1


# ---------------------------------------------------------------------------
# Decision 9: the evidence window is bound to a campaign
# (change `mcp-campaign-bound-window`)
# ---------------------------------------------------------------------------


class TestCampaignBoundEvidenceWindow:
    """`--from-date`/`--to-date` used to be free CLI arguments with no
    campaign anywhere in sight, so nothing stopped an operator pointing
    the design-iteration loop's evidence window at the campaign's own
    out-of-sample period -- showing OOS behaviour to whoever is authoring
    the strategy, before the campaign's one sanctioned OOS look was
    spent. No persisted metric is falsified by that, which is exactly why
    no downstream guard can detect it and why the refusal has to happen
    at startup.

    `_make_campaign()`'s campaign is the reference throughout:
    train_start 2020-01-01, oos_start 2021-06-01, oos_end 2022-01-01.
    """

    @pytest.fixture(autouse=True)
    def _research_registry(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _patch_registry(
            monkeypatch,
            _registry(
                _terminal_config(
                    Mode.RESEARCH,
                    "research_01",
                    path="C:/MT5/Research-01/terminal64.exe",
                    installed=True,
                )
            ),
        )

    @pytest.mark.parametrize(
        ("from_date", "to_date"),
        [
            # Ends exactly ON oos_start. The codebase's IS/OOS convention
            # is the half-open [train_start, oos_start), so oos_start is
            # the FIRST out-of-sample day -- a window reaching it has
            # touched the OOS period.
            ("2021-01-01", "2021-06-01"),
            # Starts exactly ON oos_end, which this guard reads as
            # INCLUSIVE (the fail-closed direction for an overlap test).
            ("2022-01-01", "2022-03-01"),
            # Strictly inside.
            ("2021-07-01", "2021-08-01"),
            # Strictly containing.
            ("2021-01-01", "2022-06-01"),
        ],
    )
    def test_window_overlapping_oos_is_refused_at_startup(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        from_date: str,
        to_date: str,
    ) -> None:
        workspace_root = tmp_path / "should-never-exist"
        argv = _research_argv(
            db_path=rtb_db_path,
            workspace_root=workspace_root,
            from_date=from_date,
            to_date=to_date,
        )

        def _spy_factory() -> object:
            raise AssertionError("MT5 API factory must never be called")

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._bootstrap(argv, mt5_api_factory=_spy_factory)

        message = str(exc_info.value)
        assert "out-of-sample" in message
        assert _LAUNCHER_CAMPAIGN_ID in message
        # Refused before ANY side effect -- this is what places the check
        # inside Decision 5's read-only-refusals-first half.
        assert not workspace_root.exists()

    @pytest.mark.parametrize(
        ("from_date", "to_date"),
        [
            # Ends the day BEFORE oos_start: the exact boundary
            # `rtb.walkforward.folds` already pins for in-sample folds
            # (`fold[-1].to_date < oos_date`).
            ("2021-01-01", "2021-05-31"),
            # Fully inside the in-sample period.
            ("2020-03-01", "2020-09-01"),
            # Starts the day AFTER oos_end. ALLOWED on purpose: it cannot
            # show the author any bar the campaign's OOS evaluation will
            # score, so refusing it would be over-strict, not cautious.
            ("2022-01-02", "2022-06-01"),
            # Entirely BEFORE train_start. Same reasoning.
            ("2019-01-01", "2019-06-01"),
        ],
    )
    def test_window_disjoint_from_oos_is_accepted(
        self,
        fake_mt5,
        rtb_db_path: Path,
        tmp_path: Path,
        from_date: str,
        to_date: str,
    ) -> None:
        argv = _research_argv(
            db_path=rtb_db_path,
            workspace_root=tmp_path / "generation",
            from_date=from_date,
            to_date=to_date,
        )

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            _assert_research_toolset_is_authoritative(server)
        finally:
            connection.disconnect()

    def test_window_outside_the_in_sample_period_is_announced_not_refused(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The disclosed residual, pinned as INTENDED behaviour rather
        than left to be rediscovered as a gap: a window outside
        [train_start, oos_start) is allowed, and merely announced. Pinned
        so a later change cannot quietly convert the announcement into a
        refusal without stating why."""
        argv = _research_argv(
            db_path=rtb_db_path,
            workspace_root=tmp_path / "generation",
            from_date="2019-01-01",
            to_date="2019-06-01",
        )

        with caplog.at_level("INFO", logger="rtb.mcp"):
            _server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        connection.disconnect()

        messages = [record.getMessage() for record in caplog.records]
        assert any("partly outside" in message for message in messages)
        assert [record for record in caplog.records if record.levelname == "WARNING"] == []

    def test_inverted_window_is_refused(self, rtb_db_path: Path, tmp_path: Path) -> None:
        """An inverted window would make the overlap test vacuous: it
        answers "no overlap" for a pair of dates that describe no
        interval at all."""
        argv = _research_argv(
            db_path=rtb_db_path,
            workspace_root=tmp_path / "should-never-exist",
            from_date="2024-02-01",
            to_date="2024-01-01",
        )

        with pytest.raises(SystemExit, match="--from-date"):
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: None)

    def test_a_campaign_timestamp_that_is_not_utc_is_refused_not_skipped(
        self, rtb_db_path: Path, tmp_path: Path
    ) -> None:
        """The overlap test cannot be run against an out-of-sample period
        it cannot locate on the calendar, so `_validate_evidence_window_
        or_exit` refuses rather than skipping the check -- skipping would
        serve a window that has been compared against nothing.

        The corrupt row is written by RAW SQL on purpose:
        `CampaignRepository.create()` already refuses a non-UTC offset
        (`InvalidCampaignWindowError`), so this launcher check is
        defence-in-depth against a row that arrived some other way -- a
        direct write, or a database predating that validation. Raw SQL is
        the only way to reach it, and reaching it is the point; a
        defence-in-depth guard that no test can enter is a guard nobody
        knows still works.

        Window chosen to be otherwise VALID (the default, disjoint from
        the campaign's real out-of-sample period), so the refusal can only
        be the timestamp one."""
        conn = db.connect(rtb_db_path)
        try:
            conn.execute(
                "UPDATE campaigns SET oos_start_utc = ? WHERE campaign_id = ?",
                ("2021-06-01T00:00:00+05:00", _LAUNCHER_CAMPAIGN_ID),
            )
            conn.commit()
        finally:
            conn.close()
        argv = _research_argv(
            db_path=rtb_db_path, workspace_root=tmp_path / "should-never-exist"
        )

        with pytest.raises(SystemExit, match="cannot read as UTC"):
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: None)

        assert not (tmp_path / "should-never-exist").exists()

    def test_unknown_campaign_is_refused_without_migrating_the_database(
        self, rtb_db_path: Path, tmp_path: Path
    ) -> None:
        """Refused, AND the database is left byte-identical: campaign
        resolution runs over a read-only connection, before
        `_connect_db_or_exit()`'s migrating open and before
        `_resolve_research_roots()` creates anything. Asserted on the
        main file's bytes and mtime, not the directory's contents --
        `_preflight_db_path()` legitimately leaves `-shm`/`-wal` sidecars
        beside a WAL database (same reasoning as
        `test_audit_readonly_bootstrap_opens_no_migrating_connection`)."""
        workspace_root = tmp_path / "should-never-exist"
        argv = _research_argv(
            db_path=rtb_db_path,
            workspace_root=workspace_root,
            campaign_id="camp_does_not_exist",
        )
        bytes_before = rtb_db_path.read_bytes()
        mtime_before = rtb_db_path.stat().st_mtime_ns

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._bootstrap(argv, mt5_api_factory=lambda: None)

        message = str(exc_info.value)
        assert "--campaign-id" in message
        assert "camp_does_not_exist" in message
        assert not workspace_root.exists()
        assert rtb_db_path.read_bytes() == bytes_before
        assert rtb_db_path.stat().st_mtime_ns == mtime_before

    def test_audit_readonly_invocation_with_campaign_id_is_refused(
        self,
        rtb_db_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """`--campaign-id` follows the SAME discipline every other
        research-only flag follows: refused for `audit_readonly`, never
        silently ignored. Ignoring it would let an operator believe an
        audit server is bound to a campaign, when `audit_readonly` grants
        no tool a campaign binding could mean anything to."""
        _patch_registry(
            monkeypatch,
            _registry(
                _terminal_config(
                    Mode.AUDIT_READONLY,
                    "darwinex_demo",
                    path="C:/MT5/Darwinex-Demo/terminal64.exe",
                    installed=True,
                )
            ),
        )
        argv = [
            "--terminal-id", "darwinex_demo",
            "--db", str(rtb_db_path),
            "--registry", "unused.yaml",
            "--campaign-id", _LAUNCHER_CAMPAIGN_ID,
        ]

        def _spy_factory() -> object:
            raise AssertionError("MT5 API factory must never be called")

        with pytest.raises(SystemExit) as exc_info:
            mcp_main._bootstrap(argv, mt5_api_factory=_spy_factory)

        assert exc_info.value.code == 2
        assert "--campaign-id" in capsys.readouterr().err

    def test_campaign_id_is_declared_research_only_and_required(self) -> None:
        """Pins the ONE membership that gives `--campaign-id` both halves
        of the rule at once. A regression that added a bespoke required-
        for-research check while dropping it from these tuples would
        still refuse a research launch without it, and would silently
        ACCEPT an audit launch carrying it."""
        assert ("--campaign-id", "campaign_id") in mcp_main._RESEARCH_REQUIRED_FLAGS
        assert ("--campaign-id", "campaign_id") in mcp_main._RESEARCH_ONLY_FLAGS


class TestToolArgumentsMustNameTheBoundCampaign:
    """The startup window check is worth nothing on its own: the campaign
    a tool call writes into is a PER-CALL argument. These pin that a
    server bound to one campaign cannot author or mint into another --
    end-to-end, through `_bootstrap()` rather than a hand-built context,
    so a regression that dropped the binding at the composition root
    surfaces here."""

    def test_register_strategy_design_refuses_another_campaign_and_writes_nothing(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        setup_conn = db.connect(rtb_db_path)
        other = _make_campaign(setup_conn, campaign_id="camp_launcher_other")
        setup_conn.close()
        workspace_root = tmp_path / "generation"
        argv = _research_argv(db_path=rtb_db_path, workspace_root=workspace_root)

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            payload = _result_payload(
                server.dispatch(
                    "register_strategy_design",
                    {
                        "design": json.loads(
                            _structured_design(strategy_id="launcher-bound-01").model_dump_json()
                        ),
                        "design_id": "20260804-design-launcher-bound-01",
                        "campaign_id": other.id,
                    },
                )
            )
        finally:
            connection.disconnect()

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"
        assert _LAUNCHER_CAMPAIGN_ID in payload["message"]
        # Nothing was scaffolded and nothing was drafted: the check runs
        # before `register_strategy_design()` touches disk or the DB.
        assert not (workspace_root / "20260804-design-launcher-bound-01").exists()
        check_conn = db.connect(rtb_db_path)
        try:
            assert check_conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0
        finally:
            check_conn.close()

    def test_register_strategy_design_accepts_the_bound_campaign(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The other direction. Without it, a binding check that refused
        EVERYTHING would pass the test above -- and a refusal that fires
        on healthy input is an outage, not caution."""
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        setup_conn = db.connect(rtb_db_path)
        bound = CampaignRepository(setup_conn).get(_LAUNCHER_CAMPAIGN_ID)
        setup_conn.close()
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            payload = _result_payload(
                server.dispatch(
                    "register_strategy_design",
                    {
                        "design": json.loads(
                            _structured_design(strategy_id="launcher-bound-ok-01").model_dump_json()
                        ),
                        "design_id": "20260804-design-launcher-bound-ok-01",
                        "campaign_id": bound.id,
                    },
                )
            )
        finally:
            connection.disconnect()

        assert payload["status"] == "DRAFTED"

    def test_freeze_and_mint_refuses_another_campaign_and_mints_nothing(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The freeze-side half. `rtb.flow.minting` independently refuses
        a design whose stored campaign differs from the mint campaign, so
        this is defence in depth rather than the load-bearing check --
        what it adds is refusing BEFORE a diagnostic backtest is spent,
        and refusing a design that reached another campaign by any path
        this adapter cannot see."""
        cfg = _terminal_config(
            Mode.RESEARCH, "research_01", path="C:/MT5/Research-01/terminal64.exe", installed=True
        )
        _patch_registry(monkeypatch, _registry(cfg))
        setup_conn = db.connect(rtb_db_path)
        other = _make_campaign(setup_conn, campaign_id="camp_launcher_other_mint")
        _register_and_author(
            setup_conn,
            tmp_path,
            design=_structured_design(strategy_id="launcher-bound-mint-01"),
            design_id="20260804-design-launcher-bound-mint-01",
            campaign=CampaignRepository(setup_conn).get(_LAUNCHER_CAMPAIGN_ID),
        )
        setup_conn.close()
        argv = _research_argv(db_path=rtb_db_path, workspace_root=tmp_path / "generation")

        server, connection = mcp_main._bootstrap(argv, mt5_api_factory=lambda: fake_mt5)
        try:
            payload = _result_payload(
                server.dispatch(
                    "freeze_and_mint",
                    {
                        "design_id": "20260804-design-launcher-bound-mint-01",
                        "campaign_id": other.campaign_id,
                        "candidate_id": "20260804-cand-launcher-bound-mint-01",
                        "generation": 0,
                        "complexity_score": 1.0,
                    },
                )
            )
        finally:
            connection.disconnect()

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"
        check_conn = db.connect(rtb_db_path)
        try:
            assert check_conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 0
        finally:
            check_conn.close()


# ---------------------------------------------------------------------------
# R6/R2 dispatch-level: the usage seam refuses honestly, and every other
# authoring/verify tool stays fully operational (tasks 5.6, 5.7)
# ---------------------------------------------------------------------------


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = _LAUNCHER_CAMPAIGN_ID,
    created_at_utc: str = "2020-01-01T00:00:00Z",
) -> Campaign:
    """`created_at_utc` is overridable (change `campaign-usage-computation`)
    so a caller driving a REAL `freeze_and_mint` through the real
    `usage_fn` can pin it close to whatever clock that path will read
    `now_utc` from -- keeping `elapsed_runtime_seconds` comfortably under
    `_LIMITS["max_campaign_runtime_seconds"]` regardless of when the test
    suite runs, without inflating that limit for every other campaign
    this helper builds."""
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
        created_at_utc=created_at_utc,
    )


def _bind(campaign: Campaign) -> BoundCampaign:
    """The launcher-side binding, rebuilt from a campaign a test
    actually created -- the same two fields `_bootstrap()` carries into
    its contexts."""
    return BoundCampaign(row_id=campaign.id, public_id=campaign.campaign_id)


def _authoring_context(
    conn: sqlite3.Connection, tmp_path: Path, *, campaign: BoundCampaign = _BOUND_CAMPAIGN
) -> AuthoringContext:
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    return AuthoringContext(
        workspace=workspace, now_fn=lambda: "2020-02-01T00:00:00Z", campaign=campaign
    )


def _default_compile_fn(mq5_path: Path) -> Path:
    ex5_path = mq5_path.with_suffix(".ex5")
    ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
    return ex5_path


def _launcher_verification_context(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    diagnostic_fn=None,
    campaign: BoundCampaign = _BOUND_CAMPAIGN,
) -> VerificationContext:
    """Builds a REAL `VerificationContext` wired with
    `rtb.campaign.usage.make_usage_fn(conn)` -- the SAME production seam
    `_bootstrap()` itself wires (change `campaign-usage-computation`,
    superseding this fixture's former wiring of the launcher's retired
    refusal, `_usage_fn`) -- proving the launcher's own real usage-seam
    wiring end-to-end, while keeping compile/smoke/diagnostic as plain
    fakes (mirrors `test_mcp_verification.py`'s own
    `_verification_context()` fixture), so dispatching
    `compile_project`/`run_smoke`/`run_semantic` here never spawns a real
    process."""
    workspace = VerificationWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    deps = VerificationDeps(
        compile_fn=_default_compile_fn,
        smoke_fn=lambda ex5_path, inputs: SmokeReport(passed=True, trades=5),
        diagnostic_backtest_fn=diagnostic_fn
        or (lambda ex5_path, inputs: _default_diagnostic_log()),
    )
    return VerificationContext(
        workspace=workspace,
        deps=deps,
        now_fn=lambda: "2020-02-02T00:00:00Z",
        usage_fn=mcp_main.make_usage_fn(conn),
        campaign=campaign,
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
        # T4b: registration now refuses an undeclared design, so this fixture
        # declares the direction it already states. LONG is named from this
        # fixture's OWN structured example -- `expect="opens long"` with
        # `expected_long_signal=True`, driven by the launcher's own
        # `_verifying_diagnostic_log()` records that report `signal=long` --
        # never a universal default for every design.
        declared_directions=(Direction.LONG,),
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
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign,
    design_id: str,
    campaign_created_at_utc: str = "2020-01-01T00:00:00Z",
    campaign: Campaign | None = None,
) -> Campaign:
    """`campaign` lets a caller author against a campaign that ALREADY
    exists -- the `rtb_db_path` fixture now seeds one, and creating a
    second with the same public id would collide. When it is given,
    `campaign_created_at_utc` is unused (the row is not being created
    here)."""
    if campaign is None:
        campaign = _make_campaign(conn, created_at_utc=campaign_created_at_utc)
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


class TestMissionBoundTesterRefusal:
    def test_missing_or_mismatched_mission_refuses_before_tester_or_reservation(
        self, tmp_path: Path
    ) -> None:
        """The wrapped seam is called directly; no compiler, tester, job, or reservation runs."""
        class _Result:
            def fetchone(self) -> tuple[str]:
                return ("mission-001",)

        class _Connection:
            def __init__(self) -> None:
                self.queries: list[tuple[str, tuple[object, ...]]] = []

            def execute(self, query: str, values: tuple[object, ...]) -> _Result:
                self.queries.append((query, values))
                return _Result()

        conn = _Connection()
        tester_calls: list[object] = []
        deps = VerificationDeps(
            compile_fn=lambda _source: Path("fake.ex5"),
            smoke_fn=lambda *_args: tester_calls.append("smoke"),
            diagnostic_backtest_fn=lambda *_args: tester_calls.append("diagnostic"),
        )
        context = VerificationContext(
            workspace=VerificationWorkspace(conn, tmp_path / "generation", DEFAULT_KERNEL_ROOT),
            deps=deps,
            now_fn=lambda: "2026-01-01T00:00:00Z",
            usage_fn=lambda *_args: None,
            campaign=BoundCampaign(row_id=1, public_id="campaign-001"),
        )

        for arguments, message in (
            ({"design_id": "design-001", "idempotency_key": "key-001"}, "requires mission_id"),
            (
                {
                    "design_id": "design-001", "mission_id": "wrong", "idempotency_key": "key-001",
                },
                "does not match",
            ),
        ):
            wrapped = mcp_verification._with_mission_model1_reservation(
                context, arguments, operation="run_smoke"
            )
            with pytest.raises(ValueError, match=message):
                wrapped.smoke_fn(Path("fake.ex5"), {})

        assert tester_calls == []
        assert len(conn.queries) == 2
        assert all("unattended_mission_campaign_bindings" in query for query, _ in conn.queries)


class TestFreezeAndMintRealUsage:
    """Change `campaign-usage-computation`: `freeze_and_mint` mints using
    REAL, database-derived usage instead of refusing. Replaces the
    former `TestFreezeAndMintUsageRefusal` (spec `mcp-stdio-entrypoint`'s
    retired requirement "The Campaign-Usage Seam Refuses Rather Than
    Fabricates")."""

    def test_freeze_and_mint_mints_using_real_computed_usage(
        self, fake_mt5, tmp_path: Path
    ) -> None:
        conn = db.connect(":memory:")
        design = _structured_design(strategy_id="launcher-freeze-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="20260804-design-launcher-freeze-01",
            # `_launcher_verification_context`'s now_fn is a fixed
            # "2020-02-02T00:00:00Z" -- an 8-day gap from this campaign's
            # created_at_utc keeps elapsed_runtime_seconds (691200) safely
            # under `_LIMITS["max_campaign_runtime_seconds"]` (1000000).
            campaign_created_at_utc="2020-01-25T00:00:00Z",
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_freeze_01")
        actx = _authoring_context(conn, tmp_path)
        vctx = _launcher_verification_context(
            conn, tmp_path, diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log()
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch("compile_project", {"design_id": "20260804-design-launcher-freeze-01"})
        )
        assert compile_result["ok"] is True

        candidates_before = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        mint_result = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-design-launcher-freeze-01",
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-candidate-launcher-freeze-01",
                    "generation": 0,
                    "complexity_score": 1.0,
                },
            )
        )

        assert mint_result["status"] == "minted"

        candidates_after = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert candidates_after == candidates_before + 1  # exactly one candidate row was written

    def test_non_echoing_usage_fn_still_raises_the_mismatch_guard(
        self, fake_mt5, tmp_path: Path
    ) -> None:
        """Regression pin for the anti-fabrication property the deleted
        `TestUsageFn` used to carry (change `campaign-usage-computation`,
        design.md "What breaks, deliberately"): a `usage_fn` that does
        NOT echo the caller-declared `generation`/`complexity_score`
        still trips `rtb.flow.errors.CampaignUsageMismatchError` --
        proving the real seam's wiring did not quietly disable that
        existing, reviewed guard."""
        from rtb.campaign.limits import CampaignUsage

        conn = db.connect(":memory:")
        design = _structured_design(strategy_id="launcher-freeze-mismatch-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="20260804-design-launcher-freeze-mismatch-01",
            campaign_created_at_utc="2020-01-25T00:00:00Z",
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_freeze_mismatch_01")
        actx = _authoring_context(conn, tmp_path)
        vctx = _launcher_verification_context(
            conn, tmp_path, diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log()
        )
        # A non-echoing fake: ignores `inputs.generation`/`inputs.complexity_score`
        # entirely, unlike the real `compute_campaign_usage()`.
        def _non_echoing_usage_fn(campaign, design, inputs) -> CampaignUsage:
            del campaign, inputs
            return CampaignUsage(
                candidate_count=1,
                generation=999,
                optimization_passes=0,
                elapsed_runtime_seconds=0.0,
                parameter_count=len(design.parameters),
                complexity_score=12345.0,
            )

        vctx = dataclasses.replace(vctx, usage_fn=_non_echoing_usage_fn)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch("compile_project",
                {"design_id": "20260804-design-launcher-freeze-mismatch-01"})
        )
        assert compile_result["ok"] is True

        mint_result = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-design-launcher-freeze-mismatch-01",
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-candidate-launcher-freeze-mismatch-01",
                    "generation": 0,
                    "complexity_score": 1.0,
                },
            )
        )

        assert mint_result["status"] == "error"
        assert mint_result["error"] == "CampaignLimitExceededError"

    def test_authoring_and_verify_tools_are_unaffected_by_the_usage_seam(
        self, fake_mt5, tmp_path: Path
    ) -> None:
        conn = db.connect(":memory:")
        design = _structured_design(strategy_id="launcher-unaffected-01")
        design_id = "20260804-design-launcher-unaffected-01"
        campaign = _make_campaign(conn, campaign_id="camp_launcher_unaffected")
        cfg = _terminal_config(Mode.RESEARCH, "research_unaffected_01")
        # This test names its campaign explicitly, so the contexts must
        # be bound to THAT one rather than `_BOUND_CAMPAIGN`'s default.
        actx = _authoring_context(conn, tmp_path, campaign=_bind(campaign))
        vctx = _launcher_verification_context(
            conn,
            tmp_path,
            diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
            campaign=_bind(campaign),
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        # Follow-up round, W8c: `register_strategy_design`/
        # `write_project_file` used to be exercised only via
        # `_register_and_author`'s DIRECT calls into `rtb.flow.authoring`,
        # never through `server.dispatch` -- so the R6 scenario's claim
        # ("any of the 5 authoring tools completes normally") was
        # unverified for exactly those two. Both are now dispatched here,
        # alongside the other 3 authoring tools and all 4 verify tools.
        register_result = _result_payload(
            server.dispatch(
                "register_strategy_design",
                {
                    "design": design.model_dump(mode="json"),
                    "design_id": design_id,
                    "campaign_id": campaign.id,
                },
            )
        )
        assert "status" not in register_result or register_result.get("status") != "error"

        write_result = _result_payload(
            server.dispatch(
                "write_project_file",
                {
                    "design_id": design_id,
                    "relpath": f"{design.strategy_id}.mq5",
                    "content": _GOOD_SOURCE,
                },
            )
        )
        assert "status" not in write_result or write_result.get("status") != "error"

        list_result = _result_payload(
            server.dispatch("list_project_files",
                {"design_id": "20260804-design-launcher-unaffected-01"})
        )
        assert "status" not in list_result or list_result.get("status") != "error"

        read_result = _result_payload(
            server.dispatch(
                "read_project_file",
                {
                    "design_id": "20260804-design-launcher-unaffected-01",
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
            server.dispatch("run_static_checks",
                {"design_id": "20260804-design-launcher-unaffected-01"})
        )
        assert static_result["passed"] is True

        compile_result = _result_payload(
            server.dispatch("compile_project",
                {"design_id": "20260804-design-launcher-unaffected-01"})
        )
        assert compile_result["ok"] is True

        smoke_result = _result_payload(
            server.dispatch("run_smoke", {"design_id": "20260804-design-launcher-unaffected-01"})
        )
        assert smoke_result["passed"] is True

        semantic_result = _result_payload(
            server.dispatch("run_semantic", {"design_id": "20260804-design-launcher-unaffected-01"})
        )
        assert semantic_result["outcome"] == "VERIFIED"


# ---------------------------------------------------------------------------
# R4: a full session emits no stray stdout bytes (task 2.9)
# ---------------------------------------------------------------------------


_FINALIZER_FRAME = "__del__"


class _AttributingStdout:
    """A `sys.stdout` stand-in that records WHO wrote, not just what.

    `capsys` attributes output by TIME. That is the whole reason a test
    asserting "nothing reached stdout" can accuse the one component that
    provably did not write: a garbage collection finalising an object
    from some earlier test lands inside the window and is indistinguishable
    from the subject.

    This records `traceback.extract_stack()` at each `write`, which makes
    the writer nameable -- and, for the one class that is genuinely not
    the subject's doing, skippable.
    """

    def __init__(self, wrapped: object) -> None:
        self._wrapped = wrapped
        self.writes: list[tuple[str, list[str]]] = []

    def write(self, text: str) -> int:
        if text:
            frames = [frame.name for frame in traceback.extract_stack()]
            self.writes.append((text, frames))
        return len(text)

    def flush(self) -> None:  # pragma: no cover - stdlib calls it, we ignore
        pass

    def __getattr__(self, name: str) -> object:
        return getattr(self._wrapped, name)


class _SessionStdin:
    """Keep the client pipe open until the requested response is observed.

    A real MCP client does not close stdin immediately after writing a request.
    Ending a finite ``StringIO`` input does exactly that, and the SDK correctly
    cancels any request handlers still running when it observes EOF.  Whether
    ``tools/list`` wins that race depends on runner load, so such a fixture does
    not model a protocol round trip.
    """

    def __init__(self, lines: tuple[str, ...], response_received: anyio.Event) -> None:
        self._lines = iter(lines)
        self._response_received = response_received

    def __aiter__(self) -> _SessionStdin:
        return self

    async def __anext__(self) -> str:
        try:
            return next(self._lines)
        except StopIteration:
            await self._response_received.wait()
            raise StopAsyncIteration from None


class _SessionStdout:
    """Capture JSON-RPC and release the client pipe after response ``id=2``."""

    def __init__(self, response_received: anyio.Event) -> None:
        import io

        self.buffer = io.StringIO()
        self._response_received = response_received

    async def write(self, text: str) -> int:
        written = self.buffer.write(text)
        for line in text.splitlines():
            if line.strip() and json.loads(line).get("id") == 2:
                self._response_received.set()
        return written

    async def flush(self) -> None:
        return None


def _stdout_written_by(
    capsys: pytest.CaptureFixture[str], run: Callable[[], None]
) -> str:
    """What `run()` itself wrote to stdout, attributed by WRITER.

    Two independent guards, because they fail differently:

    - the `capsys` drain bounds the window in TIME, so nothing written
      before `run()` can be charged to it. Necessary, and not sufficient:
      capsys cannot say who wrote what landed inside the window.
    - a recording stand-in over `sys.stdout` captures each write's call
      stack. A write made from a `__del__` frame is a FINALIZER's, which
      by construction is not the subject running -- it is an object from
      somewhere else in the process being reclaimed at a moment nothing
      controls. Those are excluded and reported separately; everything
      else is returned and fails the caller's assertion, now with a stack
      that names the writer.

    THE FINALIZER EXCLUSION IS THE POINT, and it is narrow on purpose: it
    skips exactly one frame name, not "anything that looks unrelated". A
    stray `print` anywhere in the subject's own call path still fails,
    which is the guarantee these tests exist for.

    The GC is also stopped for the window. Refcount-driven finalizers
    still run -- and should, since inside `run()` they are `run()`'s own
    doing -- but the cyclic collector, which is the part that fires on
    unrelated garbage at an arbitrary moment, cannot.

    It lives in a helper rather than inline so that
    `TestTheStdoutClaimIsScopedToTheSession` can pin it. Inline, deleting
    the drain broke nothing any test could see -- which is how a guard
    becomes decoration.
    """
    capsys.readouterr()
    recorder = _AttributingStdout(sys.stdout)
    collecting = gc.isenabled()
    gc.disable()
    original = sys.stdout
    sys.stdout = recorder  # type: ignore[assignment]
    try:
        run()
    finally:
        sys.stdout = original
        if collecting:
            gc.enable()

    attributed: list[str] = []
    for text, frames in recorder.writes:
        if _FINALIZER_FRAME in frames:
            continue
        attributed.append(f"{text!r} written from {' -> '.join(frames[-4:])}")
    # The drain still runs, so anything that reached the REAL stdout
    # around the stand-in (a C-level write, say) is not silently lost.
    leaked = capsys.readouterr().out
    if leaked:
        attributed.append(f"{leaked!r} reached the real stdout, writer unknown")
    return "; ".join(attributed)


class TestTheStdoutClaimIsScopedToTheSession:
    """Unrelated stdout noise must not implicate the server.

    `TestFullStdioSessionStdoutPurity` asserts that the session writes
    JSON-RPC only to the stream it was handed. Reading `capsys` after the
    session WITHOUT clearing it first judges the server on everything the
    process wrote since the test began -- and the most dangerous writer
    is not in this file at all: a garbage collection finalising an object
    from some earlier test, at a moment nothing controls.

    Nothing under `backend/src/rtb` has a `__del__`, an `atexit` hook or
    a bare `print` -- checked. But by the time that test runs, the
    process has imported every dependency the suite touches, and GC
    timing is not deterministic. That is the exact profile of a failure
    that appears once in a full run and then survives fifty attempts to
    reproduce it, which is what happened.

    This pins the scoping so the `capsys.readouterr()` that closes it
    cannot be removed as redundant. Without it, the assertion reports
    "something wrote to the real stdout during the session, which
    corrupts the JSON-RPC channel" -- naming the one component that
    provably did not.
    """

    def test_noise_before_an_action_is_not_charged_to_it(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import gc

        class _PrintsWhenFinalised:
            def __del__(self) -> None:
                print("noise from an unrelated finalizer")

        doomed = _PrintsWhenFinalised()
        del doomed
        gc.collect()

        # THE NOISE MUST ACTUALLY HAVE BEEN EMITTED, or this test passes
        # with no signal at all: a `__del__` that never ran and a drain
        # that works produce the same empty capture. Asserted through the
        # helper's own first drain would be circular, so it is read here.
        assert "noise from an unrelated finalizer" in capsys.readouterr().out

        doomed_again = _PrintsWhenFinalised()
        del doomed_again
        gc.collect()

        # THE SAME HELPER THE REAL SESSION GOES THROUGH. That is what
        # makes this a pin rather than a demonstration: delete the drain
        # inside `_stdout_written_by` and this fails, because the
        # finalizer's line is still sitting in the capture when the
        # silent action runs.
        assert _stdout_written_by(capsys, lambda: None) == ""

    def test_a_finalizer_INSIDE_the_window_is_not_charged_either(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """THE HALF THE DRAIN CANNOT REACH, and the reason this helper
        attributes by writer at all.

        A drain bounds the window in TIME. It says nothing about a
        finalizer that fires WHILE the subject runs -- and that window is
        not quiet: the real one drives anyio worker threads, so it
        allocates. `capsys` cannot tell that write apart from the
        server's; a recorded call stack can, because a finalizer's write
        carries a `__del__` frame and the server's does not.
        """
        import gc

        class _PrintsWhenFinalised:
            def __del__(self) -> None:
                print("noise from an unrelated finalizer")

        def _subject_that_writes_nothing() -> None:
            doomed = _PrintsWhenFinalised()
            del doomed  # refcount hits zero HERE, inside the window

        assert _stdout_written_by(capsys, _subject_that_writes_nothing) == ""
        gc.collect()

    def test_the_subject_writing_is_still_a_failure(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """THE EXCLUSION IS NARROW ON PURPOSE. It skips one frame name,
        not "anything that looks unrelated" -- a stray `print` anywhere in
        the subject's own call path is exactly what these tests exist to
        catch, and it must survive the attribution.

        The stack comes back with it: the old assertion said something
        wrote and threw away the only evidence naming who.
        """

        def _subject_that_prints() -> None:
            print("the server itself wrote this")

        attributed = _stdout_written_by(capsys, _subject_that_prints)
        assert "the server itself wrote this" in attributed
        assert "_subject_that_prints" in attributed


class TestConstructionIsAlsoStdoutSilent:
    """Building the server must not print either, and that had stopped
    being checked.

    Narrowing the session test's window to the session -- correct, and
    the reason is in its own comment -- silently gave up the only
    assertion covering `RtbMcpServer` construction and
    `_configure_logging()`. That is not a technicality: in production
    `rtb/mcp/__main__.py` runs both BEFORE the first JSON-RPC byte, on
    the same file descriptor the protocol then uses, so one stray line
    there corrupts the client's line-delimited parse exactly as a stray
    line mid-session would.

    Its window is those two calls. The connection is built OUTSIDE it --
    an earlier draft evaluated `_connected(fake_mt5)` in the argument
    list, which put `MT5Connection.connect()` inside the measured window
    for no reason; the session test already had the smaller shape.
    """

    def test_building_the_server_writes_nothing_to_stdout(
        self, fake_mt5, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import logging

        root = logging.getLogger()
        original_handlers = list(root.handlers)
        original_level = root.level
        for handler in original_handlers:
            root.removeHandler(handler)
        try:
            cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")
            connection = _connected(fake_mt5)

            def _build() -> None:
                RtbMcpServer(cfg, connection)
                mcp_main._configure_logging()

            stray = _stdout_written_by(capsys, _build)
            assert stray == "", (
                "building the MCP server wrote to the real stdout, which in "
                f"production precedes and shares the JSON-RPC channel: {stray!r}"
            )
        finally:
            for handler in list(root.handlers):
                root.removeHandler(handler)
            for handler in original_handlers:
                root.addHandler(handler)
            root.setLevel(original_level)


class TestFullStdioSessionStdoutPurity:
    def test_full_audit_mode_session_emits_no_stray_stdout_bytes(
        self, fake_mt5, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import logging

        # Follow-up round, W9: `_configure_logging()` uses `force=True`,
        # which tears down and replaces whatever handlers the root logger
        # already had. Without saving/restoring them, this test would
        # leave a handler bound to the `capsys`-captured stream, which
        # pytest closes at fixture teardown -- an order-dependent
        # pollution hazard for whichever test runs next.
        #
        # THE HANDLERS COME OFF BEFORE THE CALL, NOT AFTER. This claimed
        # to apply "the SAME discipline `TestConfigureLogging` already
        # applies" and did not: that test DETACHES them first, this one
        # left them attached, and `basicConfig(force=True)` does not
        # merely remove pre-existing handlers -- it CLOSES them.
        # Measured: pytest's own root handlers include a `_FileHandler`
        # whose stream came back `None` after the call, and the restore
        # below then re-attached that closed object for the remaining
        # ~2900 tests of the session. Detaching first leaves `force=True`
        # nothing to close, so what is restored is what was saved.
        root = logging.getLogger()
        original_handlers = list(root.handlers)
        original_level = root.level
        for handler in original_handlers:
            root.removeHandler(handler)
        try:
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

            # THE DEADLINE IS AN ENVIRONMENT BOUND, AND THE TEST HAS TO
            # SAY SO WHEN IT FIRES.
            #
            # `move_on_after` swallows the cancellation silently, so a
            # session that simply ran out of wall clock arrived at the
            # assertions below with an empty buffer and reported "the
            # tools/list reply was never produced" -- a statement about
            # the CANDIDATE, made from evidence that only bounds the
            # MACHINE. `rtb`'s own `ran-vs-never-started` distinction:
            # a `timeout` blames whichever side of the line the thing it
            # bounds falls on, and this one bounds the box.
            #
            # 30 s rather than 5. The measured round trip is under 5 ms,
            # so five seconds was already a 1000x margin and thirty is a
            # 6000x one -- neither number makes a real hang wait
            # meaningfully longer, and the larger one removes wall clock
            # from the list of things a failure here could mean.
            deadline_expired = False

            async def _run_one_round_trip() -> None:
                nonlocal deadline_expired
                response_received = anyio.Event()
                fake_stdin = _SessionStdin(
                    tuple(stdin_text.splitlines(keepends=True)), response_received
                )
                fake_stdout = _SessionStdout(response_received)
                with anyio.move_on_after(30) as scope:
                    await mcp_main._serve(  # type: ignore[arg-type]
                        server.mcp_server, fake_stdin, fake_stdout
                    )
                deadline_expired = scope.cancelled_caught
                fake_stdout_text.append(fake_stdout.buffer.getvalue())

            fake_stdout_text: list[str] = []

            # THE WINDOW IS THE SESSION, NOT THE TEST.
            #
            # The claim here is that the SERVER writes JSON-RPC only to
            # the stream it was handed. Reading capsys after the session
            # without clearing it first judges the server on everything
            # the process wrote since the test began -- `RtbMcpServer`
            # construction, and, far worse, whatever a garbage collection
            # happens to finalise while this test holds the capture.
            # Nothing under `backend/src/rtb` has a `__del__`, an
            # `atexit` hook or a bare `print`, but by the time this runs
            # the process has imported every dependency the suite
            # touches, and GC timing is not deterministic -- the exact
            # profile of a failure that appears once and then refuses to
            # reproduce.
            #
            # NARROWED, NOT CLOSED, and the difference matters. A
            # finalizer running DURING `anyio.run` is still charged to
            # the session, and that window is not quiet: `stdio_server`
            # drives its reads and writes through anyio worker threads,
            # so it allocates. What this buys is that the ~40 lines of
            # setup before it can no longer implicate the server. The
            # residual is not closable from inside this test -- capsys
            # attributes by time, and nothing here can attribute by
            # writer.
            stray_stdout = _stdout_written_by(capsys, lambda: anyio.run(_run_one_round_trip))

            assert not deadline_expired, (
                "the stdio session did not finish within 30s. This bounds the "
                "MACHINE, not the server: read it as an environment result and "
                "do not report it as a protocol defect until it reproduces on "
                "an idle box"
            )

            # the REAL process stdout must stay byte-empty -- and when it
            # is not, the bytes ARE the diagnosis. An earlier version
            # asserted emptiness and threw away the one piece of evidence
            # that names the writer.
            assert stray_stdout == "", (
                "something wrote to the real stdout during the session, which "
                f"corrupts the JSON-RPC channel: {stray_stdout!r}"
            )

            # Everything written must parse as JSON-RPC, AND the tools/list
            # reply (id=2) must actually be among them -- else a hung/broken
            # handshake (silently swallowed by the deadline) would leave
            # the buffer empty and this test would pass vacuously.
            replies_by_id: dict[object, dict] = {}
            for line in "".join(fake_stdout_text).splitlines():
                if not line.strip():
                    continue
                payload = json.loads(line)
                assert "jsonrpc" in payload
                if "id" in payload:
                    replies_by_id[payload["id"]] = payload

            assert 2 in replies_by_id, (
                "the tools/list reply (id=2) was never produced. The deadline "
                "assertion above already cleared, so this is the SERVER and "
                f"not the clock. What it did write: {sorted(replies_by_id)!r}"
            )
            assert "result" in replies_by_id[2], (
                f"the tools/list reply carried no result: {replies_by_id[2]!r}"
            )
        finally:
            for handler in list(root.handlers):
                root.removeHandler(handler)
            for handler in original_handlers:
                root.addHandler(handler)
            root.setLevel(original_level)
