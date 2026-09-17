"""Fail-closed parsing coverage for the read-only PowerShell process inventory."""

from __future__ import annotations

import subprocess
from collections.abc import Callable

import pytest

import rtb.process_inventory as inventory

InventoryFunction = Callable[[], tuple[inventory.ProcessInfo, ...]]


@pytest.fixture(params=[inventory.list_terminal_processes, inventory.list_processes])
def list_inventory(request: pytest.FixtureRequest) -> InventoryFunction:
    return request.param


def _completed(*, stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(("powershell",), returncode, stdout=stdout, stderr="failed")


@pytest.mark.parametrize(
    "stdout",
    (
        '{"ProcessId": 1\x01}',
        '"not an inventory"',
        "[1]",
        '[{"ProcessId": -1}]',
        '[{"ProcessId": "not-a-pid"}]',
    ),
)
def test_list_inventories_refuse_unverifiable_json(
    monkeypatch: pytest.MonkeyPatch, list_inventory: InventoryFunction, stdout: str
) -> None:
    monkeypatch.setattr(
        inventory.subprocess, "run", lambda *args, **kwargs: _completed(stdout=stdout)
    )

    with pytest.raises(inventory.ProcessInventoryError):
        list_inventory()


def test_complete_inventory_accepts_system_idle_but_terminal_inventory_refuses_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        inventory.subprocess,
        "run",
        lambda *args, **kwargs: _completed(stdout='[{"ProcessId": 0, "ParentProcessId": 0}]'),
    )

    assert inventory.list_processes() == (inventory.ProcessInfo(0, "", ""),)
    with pytest.raises(inventory.ProcessInventoryError):
        inventory.list_terminal_processes()


def test_list_inventories_refuse_nonzero_power_shell_exit(
    monkeypatch: pytest.MonkeyPatch, list_inventory: InventoryFunction
) -> None:
    monkeypatch.setattr(
        inventory.subprocess, "run", lambda *args, **kwargs: _completed(returncode=1)
    )

    with pytest.raises(inventory.ProcessInventoryError):
        list_inventory()


@pytest.mark.parametrize(
    "error", (subprocess.TimeoutExpired(("powershell",), 15), OSError("denied"))
)
def test_list_inventories_refuse_unavailable_power_shell(
    monkeypatch: pytest.MonkeyPatch, list_inventory: InventoryFunction, error: BaseException
) -> None:
    def raise_error(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise error

    monkeypatch.setattr(inventory.subprocess, "run", raise_error)

    with pytest.raises(inventory.ProcessInventoryError):
        list_inventory()


def test_list_inventories_accept_a_verifiable_row(
    monkeypatch: pytest.MonkeyPatch, list_inventory: InventoryFunction
) -> None:
    monkeypatch.setattr(
        inventory.subprocess,
        "run",
        lambda *args, **kwargs: _completed(
            stdout=(
                '[{"ProcessId": 42, "ParentProcessId": 1, '
                '"ExecutablePath": "C:/MT5/terminal64.exe", "CommandLine": "terminal64"}]'
            )
        ),
    )

    assert list_inventory() == (
        inventory.ProcessInfo(42, "C:/MT5/terminal64.exe", "terminal64", parent_pid=1),
    )
