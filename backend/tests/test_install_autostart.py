from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _module():
    path = Path(__file__).parents[2] / "scripts" / "install_autostart.py"
    spec = importlib.util.spec_from_file_location("rtb_install_autostart", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeScheduler:
    def __init__(
        self,
        *,
        fail_registration: bool = False,
        fail_verification: bool = False,
        fail_removal: bool = False,
        fail_query: bool = False,
    ) -> None:
        self.tasks: dict[str, tuple[str, str]] = {}
        self.registrations = 0
        self.removals = 0
        self.fail_registration = fail_registration
        self.fail_verification = fail_verification
        self.fail_removal = fail_removal
        self.fail_query = fail_query

    def exists(self, name: str) -> bool:
        if self.fail_query:
            raise RuntimeError("scheduler query failed")
        return name in self.tasks

    def action(self, name: str) -> tuple[str, str] | None:
        if self.fail_query:
            raise RuntimeError("scheduler query failed")
        if self.fail_verification and self.registrations:
            raise RuntimeError("scheduler definition could not be verified")
        return self.tasks.get(name)

    def register_logon(self, name: str, command: tuple[str, ...]) -> None:
        self.registrations += 1
        if self.fail_registration:
            self.tasks[name] = ("partial.exe", "--unsafe")
            raise RuntimeError("scheduler refused registration")
        self.tasks[name] = (command[0], " ".join(f'"{part}"' for part in command[1:]))

    def remove(self, name: str) -> None:
        self.removals += 1
        if self.fail_removal:
            raise RuntimeError("scheduler refused deletion")
        self.tasks.pop(name, None)


def _safe_xml(
    module, *, settings="<Enabled>true</Enabled>", trigger=None,
    principal=None, actions=None,
) -> str:
    command, arguments = module.task_action()
    user = r"DOMAIN\alice"
    trigger = trigger or (
        f"<LogonTrigger><UserId>{user}</UserId></LogonTrigger>"
    )
    principal = principal or (
        f"<Principal><UserId>{user}</UserId>"
        "<LogonType>InteractiveToken</LogonType>"
        "<RunLevel>LeastPrivilege</RunLevel></Principal>"
    )
    actions = actions or (
        f"<Exec><Command>{command}</Command>"
        f"<Arguments>{arguments}</Arguments></Exec>"
    )
    return (
        '<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
        f"<Settings>{settings}</Settings>"
        f"<Triggers>{trigger}</Triggers>"
        f"<Principals>{principal}</Principals>"
        f"<Actions>{actions}</Actions></Task>"
    )


def _adapter(module, monkeypatch, results):
    scheduler = module.WindowsTaskScheduler()
    calls: list[list[str]] = []
    iterator = iter(results)

    def run(arguments):
        calls.append(arguments)
        return next(iterator)

    monkeypatch.setattr(scheduler, "_run", run)
    monkeypatch.setattr(
        scheduler,
        "_identity",
        lambda: module.UserIdentity(r"DOMAIN\alice", "S-1-5-21-1000"),
    )
    return scheduler, calls


def _result(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_install_is_idempotent_and_targets_safe_dev_mode() -> None:
    module = _module()
    scheduler = FakeScheduler()

    assert module.main([], scheduler=scheduler) == 0
    assert module.main([], scheduler=scheduler) == 0

    assert scheduler.registrations == 1
    assert scheduler.tasks[module.TASK_NAME] == module.task_action()


def test_correct_existing_action_is_left_unchanged() -> None:
    module = _module()
    scheduler = FakeScheduler()
    scheduler.tasks[module.TASK_NAME] = module.task_action()

    assert module.main([], scheduler=scheduler) == 0

    assert scheduler.registrations == 0


def test_stale_restart_action_is_replaced_with_exact_safe_action() -> None:
    module = _module()
    scheduler = FakeScheduler()
    scheduler.tasks[module.TASK_NAME] = (str(module.PYTHON), f'"{module.DEV_SCRIPT}"')

    assert module.main([], scheduler=scheduler) == 0

    assert scheduler.registrations == 1
    assert scheduler.tasks[module.TASK_NAME] == module.task_action()


def test_status_and_remove_report_actual_registration(capsys) -> None:
    module = _module()
    scheduler = FakeScheduler()

    assert module.main(["--status"], scheduler=scheduler) == 0
    assert "not registered" in capsys.readouterr().out
    assert module.main([], scheduler=scheduler) == 0
    assert module.main(["--status"], scheduler=scheduler) == 0
    assert "registered" in capsys.readouterr().out
    assert module.main(["--remove"], scheduler=scheduler) == 0
    assert scheduler.tasks == {}


def test_remove_is_idempotent_when_task_is_absent() -> None:
    module = _module()
    scheduler = FakeScheduler()

    assert module.main(["--remove"], scheduler=scheduler) == 0
    assert scheduler.removals == 0


def test_remove_failure_is_nonzero_and_never_claims_success(capsys) -> None:
    module = _module()
    scheduler = FakeScheduler(fail_removal=True)
    scheduler.tasks[module.TASK_NAME] = ("unsafe.exe", "--restart")

    assert module.main(["--remove"], scheduler=scheduler) == 1

    captured = capsys.readouterr()
    assert "removed" not in captured.out
    assert "scheduler refused deletion" in captured.err
    assert module.TASK_NAME in scheduler.tasks


@pytest.mark.parametrize("operation", [[], ["--status"], ["--remove"]])
def test_query_error_is_not_reported_as_absence_or_success(
    operation, capsys, monkeypatch
) -> None:
    module = _module()
    scheduler, _ = _adapter(
        module,
        monkeypatch,
        [_result(returncode=-2147024891, stderr="access denied")],
    )

    assert module.main(operation, scheduler=scheduler) == 1

    captured = capsys.readouterr()
    assert "not registered" not in captured.out
    assert "removed" not in captured.out
    assert "0x80070005" in captured.err


@pytest.mark.parametrize("returncode", [-2147024894, -2147216625])
def test_known_hresult_not_found_is_typed_absence(returncode, monkeypatch) -> None:
    module = _module()
    scheduler, calls = _adapter(module, monkeypatch, [_result(returncode=returncode)])

    assert scheduler.exists(module.TASK_NAME) is False
    assert "/HRESULT" in calls[0]


def test_safe_full_xml_is_accepted(monkeypatch) -> None:
    module = _module()
    xml = _safe_xml(module)
    scheduler, _ = _adapter(module, monkeypatch, [_result(stdout=xml)])

    assert scheduler.action(module.TASK_NAME) == module.task_action()


def test_safe_full_xml_accepts_scheduler_normalized_current_user_sid(
    monkeypatch,
) -> None:
    module = _module()
    xml = _safe_xml(module).replace(r"DOMAIN\alice", "S-1-5-21-1000")
    scheduler, _ = _adapter(module, monkeypatch, [_result(stdout=xml)])

    assert scheduler.action(module.TASK_NAME) == module.task_action()


@pytest.mark.parametrize(
    "settings_xml",
    [
        "<Enabled>false</Enabled>",
        "<AllowStartOnDemand>true</AllowStartOnDemand>",
        "<Enabled>true</Enabled><Enabled>true</Enabled>",
        "<Enabled />",
    ],
)
def test_disabled_missing_duplicate_or_malformed_task_enabled_fails_closed(
    settings_xml, monkeypatch
) -> None:
    module = _module()
    scheduler, _ = _adapter(
        module,
        monkeypatch,
        [_result(stdout=_safe_xml(module, settings=settings_xml))],
    )

    with pytest.raises(module.TaskDefinitionError, match="unambiguously enabled"):
        scheduler.action(module.TASK_NAME)


@pytest.mark.parametrize("settings_count", [0, 2])
def test_missing_or_duplicate_settings_collection_fails_closed(
    settings_count, monkeypatch
) -> None:
    module = _module()
    xml = _safe_xml(module)
    settings = "<Settings><Enabled>true</Enabled></Settings>"
    xml = xml.replace(settings, settings * settings_count)
    scheduler, _ = _adapter(module, monkeypatch, [_result(stdout=xml)])

    with pytest.raises(module.TaskDefinitionError, match="exactly one settings"):
        scheduler.action(module.TASK_NAME)


def test_disabled_existing_task_is_replaced_with_enabled_contract(monkeypatch) -> None:
    module = _module()
    disabled = _safe_xml(module, settings="<Enabled>false</Enabled>")
    safe = _safe_xml(module)
    scheduler, calls = _adapter(
        module,
        monkeypatch,
        [_result(stdout=disabled), _result(), _result(stdout=safe)],
    )

    assert module.main([], scheduler=scheduler) == 0
    assert any("/Create" in call for call in calls)


@pytest.mark.parametrize(
    ("trigger", "principal", "actions"),
    [
        ("<CalendarTrigger />", None, None),
        (
            r"<LogonTrigger><UserId>DOMAIN\alice</UserId></LogonTrigger>"
            r"<LogonTrigger><UserId>DOMAIN\alice</UserId></LogonTrigger>",
            None,
            None,
        ),
        (r"<LogonTrigger><UserId>DOMAIN\mallory</UserId></LogonTrigger>", None, None),
        (
            None,
            r"<Principal><UserId>DOMAIN\mallory</UserId>"
            "<LogonType>InteractiveToken</LogonType>"
            "<RunLevel>LeastPrivilege</RunLevel></Principal>",
            None,
        ),
        (
            None,
            r"<Principal><UserId>DOMAIN\alice</UserId>"
            "<LogonType>Password</LogonType>"
            "<RunLevel>LeastPrivilege</RunLevel></Principal>",
            None,
        ),
        (
            None,
            r"<Principal><UserId>DOMAIN\alice</UserId>"
            "<LogonType>InteractiveToken</LogonType>"
            "<RunLevel>HighestAvailable</RunLevel></Principal>",
            None,
        ),
        (
            None,
            None,
            "<Exec><Command>safe.exe</Command></Exec>"
            "<Exec><Command>unsafe.exe</Command></Exec>",
        ),
    ],
)
def test_unsafe_contract_structure_is_rejected(
    trigger, principal, actions, monkeypatch
) -> None:
    module = _module()
    scheduler, _ = _adapter(
        module,
        monkeypatch,
        [_result(stdout=_safe_xml(module, trigger=trigger, principal=principal, actions=actions))],
    )

    with pytest.raises(module.TaskDefinitionError):
        scheduler.action(module.TASK_NAME)


@pytest.mark.parametrize("xml", ["<Task><Actions>", "<Unexpected />"])
def test_malformed_or_unknown_definition_fails_closed(xml, monkeypatch) -> None:
    module = _module()
    scheduler, _ = _adapter(module, monkeypatch, [_result(stdout=xml)])

    with pytest.raises(module.TaskDefinitionError):
        scheduler.action(module.TASK_NAME)


def test_creation_explicitly_requests_full_safe_contract(monkeypatch) -> None:
    module = _module()
    scheduler, calls = _adapter(module, monkeypatch, [_result()])

    scheduler.register_logon(module.TASK_NAME, module.task_command())

    arguments = calls[0]
    assert arguments[arguments.index("/SC") + 1] == "ONLOGON"
    assert arguments[arguments.index("/RU") + 1] == r"DOMAIN\alice"
    assert arguments[arguments.index("/RL") + 1] == "LIMITED"
    assert "/IT" in arguments
    assert "/HRESULT" in arguments


def test_unsafe_existing_definition_is_replaced_and_verified(monkeypatch) -> None:
    module = _module()
    unsafe = _safe_xml(module, trigger="<CalendarTrigger />")
    safe = _safe_xml(module)
    scheduler, calls = _adapter(
        module,
        monkeypatch,
        [_result(stdout=unsafe), _result(), _result(stdout=safe)],
    )

    assert module.main([], scheduler=scheduler) == 0
    assert any("/Create" in call for call in calls)


def test_registration_failure_removes_partial_publication() -> None:
    module = _module()
    scheduler = FakeScheduler(fail_registration=True)

    assert module.main([], scheduler=scheduler) == 1
    assert scheduler.tasks == {}
    assert scheduler.removals == 1


def test_post_registration_verification_failure_removes_task() -> None:
    module = _module()
    scheduler = FakeScheduler(fail_verification=True)

    assert module.main([], scheduler=scheduler) == 1
    assert scheduler.tasks == {}
    assert scheduler.removals == 1


@pytest.mark.parametrize("fail_registration", [True, False])
def test_cleanup_failure_reports_original_and_cleanup_errors(
    fail_registration, capsys
) -> None:
    module = _module()
    scheduler = FakeScheduler(
        fail_registration=fail_registration,
        fail_verification=not fail_registration,
        fail_removal=True,
    )

    assert module.main([], scheduler=scheduler) == 1

    error = capsys.readouterr().err
    expected_original = (
        "scheduler refused registration"
        if fail_registration
        else "scheduler definition could not be verified"
    )
    assert expected_original in error
    assert "rollback cleanup failed: scheduler refused deletion" in error
    assert module.TASK_NAME in scheduler.tasks


def test_product_adapter_create_failure_attempts_name_cleanup(monkeypatch) -> None:
    module = _module()
    scheduler, calls = _adapter(
        module,
        monkeypatch,
        [
            _result(returncode=-2147024894),
            _result(returncode=1, stderr="create failed after publication"),
            _result(),
        ],
    )

    assert module.main([], scheduler=scheduler) == 1
    assert any("/Delete" in call for call in calls)


def test_product_adapter_cleanup_failure_preserves_both_errors(
    capsys, monkeypatch
) -> None:
    module = _module()
    scheduler, _ = _adapter(
        module,
        monkeypatch,
        [
            _result(returncode=-2147024894),
            _result(returncode=1, stderr="create failed"),
            _result(returncode=-2147024891, stderr="delete denied"),
        ],
    )

    assert module.main([], scheduler=scheduler) == 1
    error = capsys.readouterr().err
    assert "create failed" in error
    assert "rollback cleanup failed" in error
    assert "delete denied" in error


def test_status_rejects_unsafe_definition_without_claiming_absence(
    capsys, monkeypatch
) -> None:
    module = _module()
    unsafe = _safe_xml(module, trigger="<CalendarTrigger />")
    scheduler, _ = _adapter(module, monkeypatch, [_result(stdout=unsafe)])

    assert module.main(["--status"], scheduler=scheduler) == 1
    captured = capsys.readouterr()
    assert "not registered" not in captured.out
    assert "trigger is not ONLOGON" in captured.err


def test_remove_does_not_read_definition_xml(monkeypatch) -> None:
    module = _module()
    scheduler, calls = _adapter(module, monkeypatch, [_result(stdout="present"), _result()])

    assert module.main(["--remove"], scheduler=scheduler) == 0
    assert all("/XML" not in call for call in calls)
    assert any("/Delete" in call for call in calls)
