"""Shared pytest fixtures for `rtb` tests.

`FakeMT5` is a dependency-injected double for the `MetaTrader5` module,
letting every `mt5client` test run without a real, running MT5 terminal
(design's "MT5 testability" decision). It deliberately implements only
the read-only subset of the real module's API surface consumed by
`rtb.mt5client` — it has no `order_send`, `order_check`, `order_calc_*`,
`Buy`, or `Sell` method, mirroring the production client's structural
absence of trade capability.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

# --- the per-user evidence signer never resolves into a real profile (T1c) ---
#
# `rtb.storage.evidence` keeps its protected local signer under
# `%LOCALAPPDATA%\RTB-MT5`, and an optional load still READS an existing one even
# when the external test key below is configured. So before collection every
# pytest run points `LOCALAPPDATA` at a session root it owns in the OS temp
# directory: module-level code, every test and every subprocess that spreads
# `os.environ` resolve the signer path there. A test that sets `LOCALAPPDATA`
# itself (monkeypatch) still wins for its own duration.
#
# The root is created with `tempfile.mkdtemp` (unique, owner-only) and carries
# an ownership marker with a random token. At the end the caller's environment
# is restored, and the root is removed ONLY when it is still a real directory
# directly inside the temp directory it was created in (recorded at creation,
# so a test that moves the temp directory cannot strand it), with this prefix,
# not a symlink or
# junction, and holding this session's exact token -- never an inherited or
# parent root (a nested pytest creates and removes its own).

_SIGNER_ROOT_PREFIX = "rtb-pytest-signer-"
_SIGNER_ROOT_MARKER = ".rtb-pytest-signer-owner"
_SIGNER_ISOLATION = pytest.StashKey[tuple[str | None, Path, str, Path, tuple[int, int]]]()


def _create_owned_session_root() -> tuple[Path, str]:
    """A new owner-only root inside the OS temp directory, and its ownership token."""
    root = Path(tempfile.mkdtemp(prefix=_SIGNER_ROOT_PREFIX))
    token = secrets.token_hex(16)
    (root / _SIGNER_ROOT_MARKER).write_text(token, encoding="ascii")
    (root / "localappdata").mkdir()
    return root, token


def _is_link_like(path: Path) -> bool:
    isjunction = getattr(os.path, "isjunction", lambda _path: False)
    return os.path.islink(path) or isjunction(path)


def _directory_identity(path: Path) -> tuple[int, int]:
    info = os.stat(path)
    return info.st_dev, info.st_ino


def _remove_owned_session_root(
    root: Path,
    *,
    token: str,
    parent: Path | None = None,
    identity: tuple[int, int] | None = None,
) -> bool:
    """Remove `root` only if this session created it; `False` (nothing removed) otherwise.

    `parent` is the real directory the root was created in, recorded (already
    resolved) at creation and used exactly as recorded: a test that later moves
    `tempfile.tempdir` or `TMP`/`TEMP`/`TMPDIR` cannot strand the root, and a
    parent replaced by a symlink or junction afterwards is refused, never
    followed. `identity` is the root's `(st_dev, st_ino)` recorded at creation.
    """
    root = Path(root)
    if _is_link_like(root) or not root.is_dir():
        return False
    if parent is None:
        expected = Path(os.path.realpath(tempfile.gettempdir()))
    else:
        expected = Path(parent)
        if _is_link_like(expected):
            return False
    real = Path(os.path.realpath(root))
    if real.parent != expected or not real.name.startswith(_SIGNER_ROOT_PREFIX):
        return False
    if identity is not None and _directory_identity(real) != identity:
        return False
    marker = real / _SIGNER_ROOT_MARKER
    if _is_link_like(marker) or not marker.is_file():
        return False
    if marker.read_text(encoding="ascii") != token:
        return False
    shutil.rmtree(real)
    return True


def pytest_configure(config: pytest.Config) -> None:
    previous = os.environ.get("LOCALAPPDATA")
    root, token = _create_owned_session_root()
    real = Path(os.path.realpath(root))
    # The creation-time temp authority, resolved ONCE now and never again.
    config.stash[_SIGNER_ISOLATION] = (
        previous, root, token, real.parent, _directory_identity(real))
    os.environ["LOCALAPPDATA"] = str(root / "localappdata")


def pytest_unconfigure(config: pytest.Config) -> None:
    state = config.stash.get(_SIGNER_ISOLATION, None)
    if state is None:
        return
    previous, root, token, parent, identity = state
    if previous is None:
        os.environ.pop("LOCALAPPDATA", None)
    else:
        os.environ["LOCALAPPDATA"] = previous
    _remove_owned_session_root(root, token=token, parent=parent, identity=identity)

# Deliberately a local copy of the same shape `rtb.flow.verification.
# _KERNEL_VERSION_PATTERN` uses, following this codebase's established
# per-module local-pattern convention (see that module's own note on
# `_DESIGN_ID_PATTERN`). Tests must not import production internals to
# assert on production behaviour -- if the two ever disagree about what
# a version declaration looks like, that disagreement is itself the bug
# these tests should surface rather than hide.
_KERNEL_VERSION_PATTERN = re.compile(r'#define\s+RTB_KERNEL_VERSION\s+"([^"]+)"')
_KERNEL_CONTEXT_PATH = (
    Path(__file__).resolve().parents[1] / "mql5" / "kernel" / "StrategyContext.mqh"
)


@dataclass(frozen=True)
class BindingFileSnapshot:
    """The exact binding-file state that test teardown must preserve."""

    exists: bool
    contents: bytes | None
    metadata: tuple[int, int, int, int, int, int] | None


def snapshot_binding_file(path: Path) -> BindingFileSnapshot:
    """Capture presence, bytes, and overwrite-relevant metadata without mutating `path`."""
    try:
        metadata = os.stat(path)
        contents = path.read_bytes()
    except FileNotFoundError:
        return BindingFileSnapshot(False, None, None)
    return BindingFileSnapshot(
        True,
        contents,
        (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_mode,
            metadata.st_size,
            metadata.st_mtime_ns,
            metadata.st_ctime_ns,
        ),
    )


def assert_binding_file_unchanged(path: Path, expected: BindingFileSnapshot) -> None:
    """Fail when a test creates, removes, rewrites, or replaces a binding file."""
    actual = snapshot_binding_file(path)
    assert actual == expected, (
        f"research binding changed during test: {path}\n"
        f"expected={expected!r}\nactual={actual!r}"
    )


PROGRAM_LIBRARY_ROOT = Path(__file__).resolve().parents[1] / "var" / "strategy-library"
"""The real program strategy library, `rtb.mcp.session.DEFAULT_STRATEGY_LIBRARY_ROOT`.

Spelled from this file rather than imported so the guard below does not load
`rtb.mcp` for every test; `test_library_test_isolation.py` pins that the two
paths agree."""


def snapshot_library_root(root: Path) -> dict[str, tuple[int, int]]:
    """Every file under `root` as `relative path -> (size, mtime_ns)`; empty if absent."""
    if not root.is_dir():
        return {}
    return {
        path.relative_to(root).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def read_kernel_version() -> str:
    """The audited kernel's own `RTB_KERNEL_VERSION`.

    Tests that fake a diagnostic-mode backtest log must stamp their fake
    `RTB|<version>|...` lines with the version the REAL kernel declares:
    `parse_diagnostic_log()` rejects any mismatch by design, so a
    hard-coded literal rots into a wall of unrelated failures the moment
    the kernel is versioned. Deriving it keeps the pin honest without
    writing the number down twice."""
    match = _KERNEL_VERSION_PATTERN.search(_KERNEL_CONTEXT_PATH.read_text(encoding="utf-8"))
    assert match is not None, "kernel StrategyContext.mqh declares no RTB_KERNEL_VERSION"
    return match.group(1)


@dataclass
class _RawAccount:
    login: int = 12345
    balance: float = 10_000.0
    equity: float = 10_050.0
    margin: float = 100.0
    margin_free: float = 9_950.0
    currency: str = "USD"
    leverage: int = 100
    margin_mode: int = 0
    trade_mode: int = 0


@dataclass
class _RawDeal:
    ticket: int
    order: int
    time: float
    symbol: str
    type: int
    volume: float
    price: float
    profit: float
    entry: int = 0
    commission: float = 0.0
    swap: float = 0.0
    fee: float = 0.0
    position_id: int = 0


@dataclass
class _RawOrder:
    ticket: int
    time_setup: float
    symbol: str
    type: int
    volume_initial: float
    price_open: float
    state: int


@dataclass
class _RawSymbol:
    name: str
    bid: float = 1.1
    ask: float = 1.1002
    point: float = 0.0001
    digits: int = 5
    trade_mode: int = 4


@dataclass
class _RawTick:
    time: float = 1_700_000_000.0
    bid: float = 1.1
    ask: float = 1.1002
    last: float = 0.0
    volume: float = 0.0


@dataclass
class _RawPosition:
    ticket: int
    symbol: str
    type: int
    volume: float
    price_open: float
    price_current: float
    profit: float


class FakeMT5:
    """In-memory double for the `MetaTrader5` module's read-only surface.

    Configure `initialize_result=False` to simulate `initialize()`
    failure for fail-closed testing.
    """

    def __init__(self, *, initialize_result: bool = True) -> None:
        self.initialize_result = initialize_result
        self.initialize_calls: list[tuple[Any, ...]] = []
        self.history_deals_get_calls: list[tuple[Any, ...]] = []
        self.shutdown_called = False
        self._account = _RawAccount()
        self._deals: list[_RawDeal] = [
            _RawDeal(
                ticket=1,
                order=1,
                time=1_700_000_000.0,
                symbol="EURUSD",
                type=0,
                volume=0.1,
                price=1.1,
                profit=5.0,
                entry=0,
                commission=-0.5,
                swap=-0.1,
                fee=0.0,
                position_id=1,
            )
        ]
        self._orders: list[_RawOrder] = [
            _RawOrder(
                ticket=2,
                time_setup=1_700_000_100.0,
                symbol="EURUSD",
                type=0,
                volume_initial=0.1,
                price_open=1.1,
                state=1,
            )
        ]
        self._symbols: list[_RawSymbol] = [_RawSymbol(name="EURUSD"), _RawSymbol(name="GBPUSD")]
        self._positions: list[_RawPosition] = [
            _RawPosition(
                ticket=3,
                symbol="EURUSD",
                type=0,
                volume=0.1,
                price_open=1.1,
                price_current=1.101,
                profit=1.0,
            )
        ]

    def initialize(self, *args: Any, **kwargs: Any) -> bool:
        self.initialize_calls.append((args, kwargs))
        return self.initialize_result

    def shutdown(self) -> None:
        self.shutdown_called = True

    def last_error(self) -> tuple[int, str]:
        return (0, "no error") if self.initialize_result else (1, "IPC initialize failed")

    def account_info(self) -> _RawAccount | None:
        return self._account

    def terminal_info(self) -> object | None:
        return object()

    def history_deals_get(self, *args: Any, **kwargs: Any) -> list[_RawDeal]:
        self.history_deals_get_calls.append((args, kwargs))
        return list(self._deals)

    def history_orders_get(self, *args: Any, **kwargs: Any) -> list[_RawOrder]:
        return list(self._orders)

    def symbols_get(self, *args: Any, **kwargs: Any) -> list[_RawSymbol]:
        return list(self._symbols)

    def symbol_info(self, symbol: str) -> _RawSymbol | None:
        return next((s for s in self._symbols if s.name == symbol), None)

    def symbol_info_tick(self, symbol: str) -> _RawTick | None:
        return _RawTick()

    def copy_rates_from_pos(self, *args: Any, **kwargs: Any) -> list[Any]:
        return []

    def positions_get(self, *args: Any, **kwargs: Any) -> list[_RawPosition]:
        return list(self._positions)

    def orders_get(self, *args: Any, **kwargs: Any) -> list[_RawOrder]:
        return list(self._orders)


@pytest.fixture
def fake_mt5() -> FakeMT5:
    """A fresh `FakeMT5` double with `initialize_result=True` and sample
    account/history/market/position data."""
    return FakeMT5()


@pytest.fixture(autouse=True)
def _deterministic_professional_evidence_authority() -> object:
    """Keep authenticated test-only professional evidence out of operator state."""
    key = "RTB_PROFESSIONAL_EVIDENCE_KEY"
    absent = object()
    previous = os.environ.get(key, absent)
    os.environ[key] = "ab" * 32
    try:
        yield
    finally:
        if previous is absent:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


@pytest.fixture(autouse=True)
def _machine_wide_research_binding_untouched() -> object:
    """Compare the real binding only after test patches and temporary cleanup finish."""
    path = Path(__file__).resolve().parents[2] / "config" / "active-research.json"
    before = snapshot_binding_file(path)
    yield
    assert_binding_file_unchanged(path, before)


@pytest.fixture
def monkeypatch(
    _program_library_root_untouched: object,
    _machine_wide_research_binding_untouched: object,
    tmp_path: Path,
) -> object:
    """Use the standard patch lifetime, inside temporary cleanup and integrity guards.

    Dependencies unwind in reverse: this fixture restores its own patches before
    tmp_path cleanup and before either protected-state comparison. It never undoes
    a different fixture's MonkeyPatch instance.
    """
    with pytest.MonkeyPatch.context() as patch:
        yield patch


@pytest.fixture(autouse=True)
def _no_machine_wide_research_binding(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Keep `config/active-research.json` out of every test.

    `python -m rtb.mcp` fills omitted research flags from that file at
    process start, which is the whole point of it -- but it means a test
    driving `main()`/`_bootstrap()` reads whatever campaign THIS MACHINE
    happens to be researching. Eight tests began failing the moment the
    file existed, with the audit_readonly mode rule correctly refusing
    flags a test never passed.

    Same lesson `CLAUDE.md` records for the API's port default: a test
    that drives a composition root must not pass or fail on machine
    state. The insulation lives here rather than in the launcher,
    because production WANTS the file; only the suite must not see it.

    A test that means to exercise the binding passes an explicit path or
    calls `rtb.research_binding` directly, neither of which this
    touches.
    """
    nowhere = tmp_path / "active-research.json"

    # The API resolves the same path for `GET /research/binding` and for
    # the activation `POST /campaigns` performs. Left on its default, a
    # test would READ this machine's active campaign and, worse, a test
    # that creates a campaign would OVERWRITE it -- a suite that changes
    # what the operator is researching is worse than one that merely
    # fails. A fixture wanting the real behaviour passes an explicit
    # `research_binding_path`, which this does not touch.
    from rtb.api import deps as api_deps

    monkeypatch.setattr(api_deps, "default_binding_path", lambda _root: nowhere)

    try:
        from rtb.mcp import __main__ as mcp_main
    except ImportError:  # pragma: no cover - the optional `mcp` package
        mcp_main = None
    if mcp_main is not None:
        monkeypatch.setattr(mcp_main, "default_binding_path", lambda _root: nowhere)

    yield


@pytest.fixture(autouse=True)
def _program_library_root_untouched() -> object:
    """Fail any test that writes into the real program strategy library.

    That root is durable evidence: every origin descriptor and source blob
    under it is read by later RUNs. A test that let `library_artifact_root`
    default to it registered pytest temp databases as catalogue origins,
    which then dangle once pytest removes the temp directory. This guard only
    DETECTS such a write; it reroutes nothing, so a test that means to
    exercise the library still passes its own explicit root and is checked
    by its own assertions.
    """
    before = snapshot_library_root(PROGRAM_LIBRARY_ROOT)
    yield
    after = snapshot_library_root(PROGRAM_LIBRARY_ROOT)
    if after != before:
        changed = sorted(
            name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
        )
        pytest.fail(
            f"test wrote into the real program strategy library {PROGRAM_LIBRARY_ROOT}: "
            f"{changed}; pass an explicit isolated library_artifact_root",
            pytrace=False,
        )
