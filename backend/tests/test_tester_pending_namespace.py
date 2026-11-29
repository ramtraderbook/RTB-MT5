"""Program-owned pending namespace at the fake tester boundary; no MT5 execution."""
import hashlib
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import backtest
from rtb.tester.errors import BacktestError
from rtb.tester.guard import ApprovedTarget

KEY = "InpRTBPendingNamespace"
LIMIT_KEY = "InpRTBRequireLimitCompletion"


@pytest.fixture
def run(tmp_path, monkeypatch):
    root = tmp_path / "Research-01"
    experts = root / "MQL5" / "Experts"
    experts.mkdir(parents=True)
    approved = ApprovedTarget(TerminalConfig(
        id="research_01", path=str(root / "terminal64.exe"),
        mode=Mode.RESEARCH, installed=True,
    ), research_prefix=str(tmp_path))
    expert = experts / "fake.ex5"
    expert.write_bytes(b"binary")
    captured = []

    def launch(_approved, *, args, **kwargs):
        ini = Path(args[0].removeprefix("/config:")).read_text(encoding="utf-16-le")
        fields = dict(line.split("=", 1) for line in ini.splitlines() if "=" in line)
        set_path = experts.parent / "Profiles" / "Tester" / fields["ExpertParameters"]
        text = set_path.read_text(encoding="utf-16")
        captured.append(dict(line.split("=", 1) for line in text.split("\n") if line))
        (experts.parent.parent / (fields["Report"] + ".htm")).write_bytes(b"report")

    monkeypatch.setattr(backtest.process, "launch", launch)

    def invoke(**changes):
        options = dict(symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                       to_date=date(2024, 2, 1), cwd=tmp_path / "job",
                       research_prefix=str(tmp_path))
        options.update(changes)
        backtest.run_backtest(approved, expert, **options)
        return captured[-1]

    return invoke, expert, captured


def test_profile_custody_is_provisioned_before_send_and_never_reissued(run, tmp_path, monkeypatch):
    from rtb.tester import pending_registry
    from tests.test_professional_evidence import _profile

    root = tmp_path / "common"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(pending_registry, "_observe_custody", lambda path, **_policy: None)
    profile = replace(_profile(), commondata_path=str(root))
    authority = pending_registry.PendingRegistryAuthority.from_profile(profile)
    invoke, _, captured = run
    first = invoke(pending_registry_authority=authority)
    assert LIMIT_KEY not in first
    assert first["InpRTBPendingCommonRoot"] == str(root)
    assert first["InpRTBPendingProfileSha256"] == profile.canonical_sha256()
    journal = root / "Files" / "RTBPending" / "v1" / first[KEY] / "journal"
    assert journal.read_bytes().startswith(b"RTB_PENDING_V1|")
    with pytest.raises(pending_registry.PendingRegistryRefusal):
        invoke(pending_registry_authority=authority)
    assert len(captured) == 1
    second = invoke(pending_registry_authority=authority, cwd=tmp_path / "newjob")
    assert second[KEY] != first[KEY]


@pytest.mark.parametrize("inputs", [{LIMIT_KEY: True}, {LIMIT_KEY: False}, {LIMIT_KEY: ""},
                                    [(LIMIT_KEY, True)]])
def test_caller_cannot_set_program_owned_limit_mode(run, tmp_path, inputs):
    invoke, _, captured = run
    message = "caller attempted to substitute program-owned LIMIT mode"
    with pytest.raises(BacktestError, match=message):
        invoke(inputs=inputs)
    assert not captured
    assert not (tmp_path / "job").exists()


def test_limit_completion_request_requires_captured_custody_before_dispatch(run, tmp_path):
    invoke, _, captured = run
    with pytest.raises(BacktestError, match="LIMIT completion requires captured pending custody"):
        invoke(require_limit_completion=True)
    assert not captured
    assert not (tmp_path / "job").exists()


@pytest.mark.parametrize("late_change", (False, True))
def test_limit_binary_pin_refuses_a_substituted_expert_before_issuance(
    run, tmp_path, monkeypatch, late_change,
):
    from hashlib import sha256

    from rtb.tester import pending_registry
    from tests.test_professional_evidence import _profile

    root = tmp_path / "common"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(pending_registry, "_observe_custody", lambda path, **_policy: None)
    authority = pending_registry.PendingRegistryAuthority.from_profile(
        replace(_profile(), commondata_path=str(root)),
    )
    invoke, expert, captured = run
    expected = sha256(expert.read_bytes()).hexdigest()
    if late_change:
        write_ini = backtest.write_tester_ini

        def substitute(*args, **kwargs):
            write_ini(*args, **kwargs)
            expert.write_bytes(b"different executable")

        monkeypatch.setattr(backtest, "write_tester_ini", substitute)
    else:
        expert.write_bytes(b"different executable")
    with pytest.raises(BacktestError, match="LIMIT.*binary"):
        invoke(require_limit_completion=True, pending_registry_authority=authority,
               expected_limit_ex5_sha256=expected)
    assert not captured
    assert not (tmp_path / "job" / "pending-registry-issued.json").exists()
    assert not (tmp_path / "job" / "report.htm").exists()
    if not late_change:
        assert not (tmp_path / "job").exists()


def test_limit_deadline_guard_refuses_after_issuance_but_before_launch(run, tmp_path, monkeypatch):
    from rtb.tester import pending_registry
    from tests.test_professional_evidence import _profile

    root = tmp_path / "common"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(pending_registry, "_observe_custody", lambda path, **_policy: None)
    authority = pending_registry.PendingRegistryAuthority.from_profile(
        replace(_profile(), commondata_path=str(root)),
    )
    invoke, expert, captured = run
    checked = []

    def no_time_remaining():
        assert (tmp_path / "job" / "pending-registry-issued.json").is_file()
        checked.append(True)
        raise ValueError("validation expired before launch")

    with pytest.raises(ValueError, match="validation expired"):
        invoke(require_limit_completion=True, pending_registry_authority=authority,
               expected_limit_ex5_sha256=hashlib.sha256(expert.read_bytes()).hexdigest(),
               before_limit_launch=no_time_remaining)
    assert checked == [True] and not captured
    assert not (tmp_path / "job" / "report.htm").exists()


def test_limit_refuses_byte_identical_journal_replacement_before_dispatch(
    run, tmp_path, monkeypatch,
):
    from rtb.tester import pending_registry
    from tests.test_professional_evidence import _profile

    root = tmp_path / "common"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(pending_registry, "_observe_custody", lambda path, **_policy: None)
    profile = replace(_profile(), commondata_path=str(root))
    authority = pending_registry.PendingRegistryAuthority.from_profile(profile)
    exclusive = pending_registry._exclusive

    def replace_journal(path, payload):
        identity = exclusive(path, payload)
        if path.name == "journal":
            replacement = path.with_name("replacement")
            replacement.write_bytes(payload)
            replacement.replace(path)
        return identity

    monkeypatch.setattr(pending_registry, "_exclusive", replace_journal)
    invoke, _, captured = run
    with pytest.raises(BacktestError, match="LIMIT completion proof custody changed"):
        invoke(require_limit_completion=True, pending_registry_authority=authority)
    assert not captured
    assert not (tmp_path / "job" / "report.htm").exists()


@pytest.mark.parametrize("fault", [None, "missing", "foreign", "duplicate", "journal-changed"])
def test_required_limit_completion_is_proven_before_returning_a_report(
    run, tmp_path, monkeypatch, fault,
):
    from rtb.tester import pending_registry
    from tests.test_professional_evidence import _profile

    root = tmp_path / "common"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(pending_registry, "_observe_custody", lambda path, **_policy: None)
    profile = replace(_profile(), commondata_path=str(root))
    authority = pending_registry.PendingRegistryAuthority.from_profile(profile)
    invoke, expert, captured = run
    options = dict(require_limit_completion=True, pending_registry_authority=authority,
                   expected_limit_ex5_sha256=hashlib.sha256(expert.read_bytes()).hexdigest())
    launch = backtest.process.launch

    def launch_with_completion(*args, **kwargs):
        launch(*args, **kwargs)
        assert captured[-1][LIMIT_KEY] == "true"
        namespace = captured[-1][KEY]
        path = root / "Files" / "RTBPending" / "v1" / namespace
        journal = path / "journal"
        proof_digest = hashlib.sha256(journal.read_bytes()).hexdigest()
        proof_namespace = "f" * 64 if fault == "foreign" else namespace
        proof = (f"RTB_LIMIT_COMPLETE_V1|{proof_namespace}|{profile.canonical_sha256()}|"
                 f"{proof_digest}\r\n").encode("ascii")
        if fault != "missing":
            (path / "limit-completion").write_bytes(proof * (2 if fault == "duplicate" else 1))
        if fault == "journal-changed":
            with journal.open("ab") as stream:
                stream.write(b"unexpected\r\n")

    monkeypatch.setattr(backtest.process, "launch", launch_with_completion)
    try:
        if fault is None:
            invoke(**options)
        else:
            with pytest.raises(BacktestError, match="LIMIT completion proof"):
                invoke(**options)
    finally:
        assert len(captured) == 1
        report = tmp_path / "job" / "report.htm"
        assert report.is_file() is (fault is None)


def test_stable_namespace_and_unmodified_encoded_inputs(run):
    invoke, _, _ = run
    inputs = {"Enabled": True, "Amount": Decimal("1.230"), "Text": "a=b", "None": None}
    first = invoke(inputs=inputs)
    assert re.fullmatch("[0-9a-f]{64}", first[KEY])
    assert first == invoke(inputs=dict(reversed(list(inputs.items()))))
    assert first == invoke(inputs=list(inputs.items()))
    assert first | {KEY: "ignored"} == {
        "Enabled": "true", "Amount": "1.230", "Text": "a=b", "None": "None", KEY: "ignored"
    }
    assert inputs["Enabled"] is True and inputs["Amount"] == Decimal("1.230")
    assert not any(key.startswith("InpAttestation") for key in first)


@pytest.mark.parametrize("changes", [
    {"cwd": "other-job"}, {"period": "M15"}, {"symbol": "XAUUSD"}, {"model": 4},
    {"from_date": date(2023, 1, 1)}, {"to_date": date(2024, 3, 1)},
    {"inputs": {"X": 1}}, {"deposit": 20000}, {"leverage": 200}, {"currency": "EUR"},
])
def test_configuration_isolation(run, tmp_path, changes):
    invoke, _, _ = run
    first = invoke()[KEY]
    if "cwd" in changes:
        changes = {"cwd": tmp_path / changes["cwd"]}
    assert invoke(**changes)[KEY] != first


def test_binary_isolation_and_empty_inputs(run):
    invoke, expert, _ = run
    first = invoke(inputs={})
    assert set(first) == {KEY}
    assert invoke(inputs=None) == first
    expert.write_bytes(b"changed")
    assert invoke()[KEY] != first[KEY]


@pytest.mark.parametrize("value", ["", "a" * 64, "operator"])
def test_reserved_substitution_precedes_any_artifact(run, tmp_path, value):
    invoke, _, captured = run
    with pytest.raises(BacktestError, match="namespace"):
        invoke(inputs={KEY: value})
    assert not (tmp_path / "job").exists()
    assert not captured


@pytest.mark.parametrize(("inputs", "message"), [({KEY: ""}, "namespace"),
                                                ([(LIMIT_KEY, True)], "LIMIT mode")])
def test_attested_substitution_precedes_probes_and_private_binary(tmp_path, inputs, message):
    def forbidden(*args):
        pytest.fail("reserved tester input reached a probe")

    with pytest.raises(BacktestError, match=message):
        backtest.execute_attested_backtest(
            object(), tmp_path / "missing.ex5", profile=None, period="H1",
            from_date=date(2024, 1, 1), to_date=date(2024, 2, 1),
            dataset_probe=forbidden, reservation_identity=None, inputs=inputs,
        )


def test_equal_namespace_is_still_refused(run):
    invoke, _, captured = run
    namespace = invoke()[KEY]
    with pytest.raises(BacktestError, match="namespace"):
        invoke(inputs={KEY: namespace})
    assert len(captured) == 1


def test_attestation_runtime_inputs_are_preserved(run):
    invoke, _, _ = run
    inputs = {"InpAttestationAttemptId": "attempt", "InpAttestationReservationSha256": "a" * 64,
              "InpAttestationWindowStartMsc": 123, "InpAttestationWindowEndMsc": 456}
    result = invoke(inputs=inputs)
    expected = {key: str(value) for key, value in inputs.items()}
    assert {key: result[key] for key in inputs} == expected
    assert inputs["InpAttestationWindowStartMsc"] == 123


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_unicode_separators_remain_exact_input_values(run, separator):
    invoke, _, _ = run
    value = f"a{separator}b"
    first = invoke(inputs={"Text": value, "Other": True})
    assert first["Text"] == value
    assert first == invoke(inputs={"Other": True, "Text": value})
    alternate = "\u2029" if separator == "\u2028" else "\u2028"
    assert first[KEY] != invoke(inputs={"Text": f"a{alternate}b", "Other": True})[KEY]


@pytest.mark.parametrize("separator", ["\x0b", "\x0c", "\r", "\n"])
def test_existing_control_character_refusal_is_preserved(run, separator):
    invoke, _, captured = run
    with pytest.raises(BacktestError, match="control character"):
        invoke(inputs={"Text": f"a{separator}b"})
    assert not captured


@pytest.mark.parametrize("route", [
    backtest.run_backtest, backtest.execute_attested_backtest,
    backtest.execute_attested_diagnostic_backtest, backtest.run_attested_backtest,
])
@pytest.mark.parametrize("value", ["", "a" * 64, "operator"])
@pytest.mark.parametrize("key", [KEY, "InpRTBPendingCommonRoot", "InpRTBPendingProfileSha256"])
def test_all_public_routes_reject_before_probes_or_mutation(
    route, value, key, tmp_path, monkeypatch,
):
    def forbidden(*args, **kwargs):
        pytest.fail("reserved namespace reached a probe, mutation or dispatch")

    monkeypatch.setattr(Path, "mkdir", forbidden)
    monkeypatch.setattr(backtest.shutil, "copyfile", forbidden)
    monkeypatch.setattr(backtest.process, "launch", forbidden)
    options = dict(period="H1", from_date=date(2024, 1, 1), to_date=date(2024, 2, 1),
                   inputs={key: value})
    if route is backtest.run_backtest:
        options["symbol"] = "EURUSD"
    else:
        options.update(profile=None, reservation_identity=None, dataset_probe=forbidden,
                       effective_probe=forbidden, effective_inputs_probe=forbidden,
                       tester_runner=forbidden)
        if route is backtest.execute_attested_diagnostic_backtest:
            options["log_probe"] = forbidden
    with pytest.raises(BacktestError, match="namespace"):
        route(object(), tmp_path / "missing.ex5", **options)


def test_kernel_declares_optional_namespace():
    context = Path("backend/mql5/kernel/StrategyContext.mqh").read_text()
    assert 'input string InpRTBPendingNamespace = "";' in context
