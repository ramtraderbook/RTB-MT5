"""Install the RTB-MT5 per-user Windows logon task."""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from xml.etree import ElementTree

REPO_ROOT = Path(__file__).resolve().parent.parent
TASK_NAME = "RTB-MT5"
PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
DEV_SCRIPT = REPO_ROOT / "scripts" / "dev.py"
TaskAction = tuple[str, str]

# /HRESULT makes schtasks expose stable Windows status instead of requiring
# locale-dependent stderr parsing. These are ERROR_FILE_NOT_FOUND and
# SCHED_E_UNKNOWN_OBJECT, the documented absence results for a named task.
TASK_NOT_FOUND_HRESULTS = {0x80070002, 0x8004130F}


class TaskQueryError(RuntimeError):
    """The scheduler could not determine whether a named task exists."""


class TaskDefinitionError(RuntimeError):
    """A present task definition could not be proven to match the contract."""


class RollbackError(RuntimeError):
    """Registration and the mandatory cleanup both failed."""

    def __init__(self, original: Exception, cleanup: Exception) -> None:
        self.original = original
        self.cleanup = cleanup
        super().__init__(f"{original}; rollback cleanup failed: {cleanup}")


@dataclass(frozen=True)
class UserIdentity:
    account: str
    sid: str


class Scheduler(Protocol):
    def exists(self, name: str) -> bool: ...
    def action(self, name: str) -> TaskAction | None: ...
    def register_logon(self, name: str, command: tuple[str, ...]) -> None: ...
    def remove(self, name: str) -> None: ...


def _local_name(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _one_child(
    parent: ElementTree.Element, name: str, error: str
) -> ElementTree.Element:
    matches = [child for child in parent if _local_name(child) == name]
    if len(matches) != 1:
        raise TaskDefinitionError(error)
    return matches[0]


def _same_user(actual: str | None, expected: UserIdentity) -> bool:
    if not actual:
        return False
    actual_folded = actual.strip().casefold()
    return actual_folded in {expected.account.casefold(), expected.sid.casefold()}


class WindowsTaskScheduler:
    def _run(self, arguments: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["schtasks.exe", *arguments], capture_output=True, text=True, check=False
        )

    def _identity(self) -> UserIdentity:
        completed = subprocess.run(
            ["whoami.exe", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("could not resolve the current Windows user")
        rows = list(csv.reader(io.StringIO(completed.stdout)))
        if len(rows) != 1 or len(rows[0]) != 2 or not all(rows[0]):
            raise RuntimeError("current Windows user identity is malformed")
        return UserIdentity(account=rows[0][0], sid=rows[0][1])

    @staticmethod
    def _status(returncode: int) -> int:
        return returncode & 0xFFFFFFFF

    def _query(self, name: str, *, xml: bool) -> str | None:
        arguments = ["/Query", "/TN", name, "/HRESULT"]
        if xml:
            arguments.append("/XML")
        completed = self._run(arguments)
        if completed.returncode == 0:
            return completed.stdout
        status = self._status(completed.returncode)
        if status in TASK_NOT_FOUND_HRESULTS:
            return None
        detail = completed.stderr.strip() or completed.stdout.strip()
        suffix = f": {detail}" if detail else ""
        raise TaskQueryError(f"scheduled task query failed (0x{status:08X}){suffix}")

    def action(self, name: str) -> TaskAction | None:
        document = self._query(name, xml=True)
        if document is None:
            return None
        try:
            root = ElementTree.fromstring(document)
        except ElementTree.ParseError as error:
            raise TaskDefinitionError("scheduled task XML is invalid") from error
        if _local_name(root) != "Task":
            raise TaskDefinitionError("scheduled task XML has an invalid root")

        settings = [child for child in root if _local_name(child) == "Settings"]
        if len(settings) != 1:
            raise TaskDefinitionError(
                "scheduled task must contain exactly one settings collection"
            )
        enabled = [
            child.text for child in settings[0] if _local_name(child) == "Enabled"
        ]
        if len(enabled) != 1 or enabled[0] != "true":
            raise TaskDefinitionError("scheduled task is not unambiguously enabled")

        triggers = [child for child in root if _local_name(child) == "Triggers"]
        if len(triggers) != 1 or len(triggers[0]) != 1:
            raise TaskDefinitionError(
                "scheduled task must contain exactly one logon trigger"
            )
        trigger = triggers[0][0]
        if _local_name(trigger) != "LogonTrigger":
            raise TaskDefinitionError("scheduled task trigger is not ONLOGON")
        trigger_fields = [_local_name(child) for child in trigger]
        if any(field not in {"UserId", "Enabled"} for field in trigger_fields):
            raise TaskDefinitionError("scheduled task logon trigger is malformed")
        trigger_user = _one_child(
            trigger, "UserId", "scheduled task logon trigger has no unique user"
        ).text
        enabled = [child.text for child in trigger if _local_name(child) == "Enabled"]
        if len(enabled) > 1 or (enabled and enabled[0] != "true"):
            raise TaskDefinitionError("scheduled task logon trigger is not enabled")
        identity = self._identity()
        if not _same_user(trigger_user, identity):
            raise TaskDefinitionError("scheduled task logon trigger has the wrong user")

        principals = [child for child in root if _local_name(child) == "Principals"]
        if len(principals) != 1 or len(principals[0]) != 1:
            raise TaskDefinitionError("scheduled task must contain exactly one principal")
        principal = principals[0][0]
        if _local_name(principal) != "Principal":
            raise TaskDefinitionError("scheduled task principal is malformed")
        principal_fields = {_local_name(child) for child in principal}
        if principal_fields != {"UserId", "LogonType", "RunLevel"}:
            raise TaskDefinitionError("scheduled task principal is malformed")
        principal_user = _one_child(
            principal, "UserId", "scheduled task principal has no unique user"
        ).text
        logon_type = _one_child(
            principal, "LogonType", "scheduled task principal has no logon type"
        ).text
        run_level = _one_child(
            principal, "RunLevel", "scheduled task principal has no run level"
        ).text
        if not _same_user(principal_user, identity):
            raise TaskDefinitionError("scheduled task principal has the wrong user")
        if logon_type != "InteractiveToken":
            raise TaskDefinitionError("scheduled task is not interactive-only")
        if run_level != "LeastPrivilege":
            raise TaskDefinitionError("scheduled task is not limited privilege")

        actions = [child for child in root if _local_name(child) == "Actions"]
        if len(actions) != 1 or len(actions[0]) != 1:
            raise TaskDefinitionError("scheduled task must contain exactly one action")
        executable = actions[0][0]
        if _local_name(executable) != "Exec":
            raise TaskDefinitionError("scheduled task action is not executable")
        fields = list(executable)
        commands = [item for item in fields if _local_name(item) == "Command"]
        arguments_nodes = [
            item for item in fields if _local_name(item) == "Arguments"
        ]
        if (
            len(commands) != 1
            or len(arguments_nodes) > 1
            or len(fields) != len(commands) + len(arguments_nodes)
        ):
            raise TaskDefinitionError("scheduled task executable action is malformed")
        command = commands[0].text
        arguments = arguments_nodes[0].text if arguments_nodes else ""
        if not command:
            raise TaskDefinitionError("scheduled task executable action has no command")
        return command, arguments

    def exists(self, name: str) -> bool:
        return self._query(name, xml=False) is not None

    def register_logon(self, name: str, command: tuple[str, ...]) -> None:
        task_command = " ".join(f'"{part}"' for part in command)
        completed = self._run([
            "/Create", "/F", "/SC", "ONLOGON", "/TN", name,
            "/TR", task_command, "/RU", self._identity().account,
            "/IT", "/RL", "LIMITED",
            "/HRESULT",
        ])
        if completed.returncode != 0:
            detail = completed.stderr.strip() or completed.stdout.strip()
            raise RuntimeError(detail or "scheduled task creation failed")

    def remove(self, name: str) -> None:
        completed = self._run(["/Delete", "/F", "/TN", name, "/HRESULT"])
        if completed.returncode == 0:
            return
        status = self._status(completed.returncode)
        if status in TASK_NOT_FOUND_HRESULTS:
            return
        detail = completed.stderr.strip() or completed.stdout.strip()
        suffix = f": {detail}" if detail else ""
        raise RuntimeError(f"scheduled task deletion failed (0x{status:08X}){suffix}")


def task_command() -> tuple[str, ...]:
    # dev.py owns repository-anchored process identity. --ensure-running uses
    # that exact inventory and never takes the destructive restart path.
    return str(PYTHON), str(DEV_SCRIPT), "--ensure-running"


def task_action() -> TaskAction:
    command = task_command()
    return command[0], " ".join(f'"{part}"' for part in command[1:])


def _raise_after_rollback(scheduler: Scheduler, original: Exception) -> None:
    try:
        scheduler.remove(TASK_NAME)
    except Exception as cleanup:
        raise RollbackError(original, cleanup) from original
    raise original


def install(scheduler: Scheduler) -> None:
    expected = task_action()
    try:
        current = scheduler.action(TASK_NAME)
    except TaskQueryError:
        raise
    except Exception:
        current = None
    if current == expected:
        return
    try:
        scheduler.register_logon(TASK_NAME, task_command())
    except Exception as error:
        _raise_after_rollback(scheduler, error)
    try:
        observed = scheduler.action(TASK_NAME)
    except Exception as error:
        _raise_after_rollback(scheduler, error)
    if observed != expected:
        error = RuntimeError(
            "scheduled task registration did not publish the safe task contract"
        )
        _raise_after_rollback(scheduler, error)


def remove(scheduler: Scheduler) -> None:
    if scheduler.exists(TASK_NAME):
        scheduler.remove(TASK_NAME)


def main(argv: list[str] | None = None, *, scheduler: Scheduler | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts/install_autostart.py")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true")
    group.add_argument("--remove", action="store_true")
    args = parser.parse_args(argv)
    if sys.platform != "win32" and scheduler is None:
        print("autostart installation is Windows-only", file=sys.stderr)
        return 2
    selected = scheduler or WindowsTaskScheduler()
    try:
        if args.status:
            action = selected.action(TASK_NAME)
            status = (
                "not registered" if action is None
                else "registered" if action == task_action()
                else "registered with an unsafe or stale action"
            )
            print(f"{TASK_NAME} autostart: {status}")
            return 0
        if args.remove:
            remove(selected)
            print(f"{TASK_NAME} autostart removed")
            return 0
        install(selected)
        print(f"{TASK_NAME} autostart registered for user logon")
        return 0
    except Exception as error:
        print(f"autostart operation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
