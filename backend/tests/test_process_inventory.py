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


def test_list_inventories_retry_transient_thread_start_failure(
    monkeypatch: pytest.MonkeyPatch, list_inventory: InventoryFunction
) -> None:
    calls = 0
    sleeps: list[float] = []

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        if calls == 1:
            return subprocess.CompletedProcess(
                ("powershell",), 1, stdout="", stderr="Thread failed to start.\n"
            )
        return _completed(
            stdout=(
                '[{"ProcessId": 42, "ParentProcessId": 1, '
                '"ExecutablePath": "C:/MT5/terminal64.exe", "CommandLine": "terminal64"}]'
            )
        )

    monkeypatch.setattr(inventory.subprocess, "run", fake_run)
    monkeypatch.setattr(inventory.time, "sleep", sleeps.append)

    assert list_inventory() == (
        inventory.ProcessInfo(42, "C:/MT5/terminal64.exe", "terminal64", parent_pid=1),
    )
    assert calls == 2
    assert len(sleeps) == 1 and sleeps[0] > 0


def test_list_inventories_fail_closed_after_exhausting_thread_start_retries(
    monkeypatch: pytest.MonkeyPatch, list_inventory: InventoryFunction
) -> None:
    calls = 0
    sleeps: list[float] = []

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        return subprocess.CompletedProcess(
            ("powershell",), 1, stdout="", stderr="Thread failed to start."
        )

    monkeypatch.setattr(inventory.subprocess, "run", fake_run)
    monkeypatch.setattr(inventory.time, "sleep", sleeps.append)

    with pytest.raises(inventory.ProcessInventoryError):
        list_inventory()
    assert calls == 3
    assert len(sleeps) == 2


def test_list_inventories_do_not_retry_other_nonzero_exits(
    monkeypatch: pytest.MonkeyPatch, list_inventory: InventoryFunction
) -> None:
    calls = 0

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        return subprocess.CompletedProcess(
            ("powershell",), 1, stdout="", stderr="Access is denied."
        )

    monkeypatch.setattr(inventory.subprocess, "run", fake_run)
    monkeypatch.setattr(inventory.time, "sleep", lambda _: pytest.fail("unexpected retry"))

    with pytest.raises(inventory.ProcessInventoryError):
        list_inventory()
    assert calls == 1


def test_list_process_names_and_process_info_retry_transient_thread_start_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name_calls = 0
    info_calls = 0
    sleeps: list[float] = []

    def fake_names(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal name_calls
        name_calls += 1
        if name_calls == 1:
            return subprocess.CompletedProcess(
                ("powershell",), 1, stdout="", stderr="Thread failed to start."
            )
        return _completed(stdout='[{"ProcessId": 42, "Name": "terminal64.exe"}]')

    monkeypatch.setattr(inventory.subprocess, "run", fake_names)
    monkeypatch.setattr(inventory.time, "sleep", sleeps.append)
    assert inventory.list_process_names() == {42: "terminal64.exe"}
    assert name_calls == 2

    def fake_info(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal info_calls
        info_calls += 1
        if info_calls == 1:
            return subprocess.CompletedProcess(
                ("powershell",), 1, stdout="", stderr="Thread failed to start."
            )
        return _completed(
            stdout=(
                '{"ProcessId": 42, "ParentProcessId": 1, '
                '"ExecutablePath": "C:/MT5/terminal64.exe", "CommandLine": "terminal64"}'
            )
        )

    monkeypatch.setattr(inventory.subprocess, "run", fake_info)
    assert inventory.process_info(42) == inventory.ProcessInfo(
        42, "C:/MT5/terminal64.exe", "terminal64", parent_pid=1
    )
    assert info_calls == 2
    assert len(sleeps) == 2
