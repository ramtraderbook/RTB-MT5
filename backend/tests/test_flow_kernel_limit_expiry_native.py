"""Gated MT5 feasibility probe. No strategy, OOS window, database or broker order."""

from __future__ import annotations

import hashlib
import json
import ntpath
import os
import re
import shutil
import uuid
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURES = Path(__file__).parent / "fixtures/mql5"
_KERNEL = _ROOT / "backend/mql5/kernel"


def _private_probe_jobs(path: Path) -> Path:
    """Create only the test's new scratch directory with protected custody."""
    import pywintypes
    import win32api
    import win32file
    import win32security

    token = win32security.OpenProcessToken(
        win32api.GetCurrentProcess(), win32security.TOKEN_QUERY,
    )
    try:
        sid = win32security.ConvertSidToStringSid(
            win32security.GetTokenInformation(token, win32security.TokenUser)[0],
        )
    finally:
        token.Close()
    sddl = f"O:{sid}D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{sid})"
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    parse_descriptor = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor
    attributes.SECURITY_DESCRIPTOR = parse_descriptor(sddl, win32security.SDDL_REVISION_1)
    path = path.parent.resolve(strict=True) / path.name
    win32file.CreateDirectory(str(path), attributes)
    return path


def _run_probe(
    tmp_path, monkeypatch, *, name, period, model, event, substitutions=None,
    pending_authority=None, probe_inputs=None, symbol="EURUSD",
):
    if os.environ.get("RTB_LIMIT_EXPIRY_NATIVE_OPT_IN") != "1":
        pytest.skip("requires RTB_LIMIT_EXPIRY_NATIVE_OPT_IN=1 controlled tester authority")

    from rtb.flow import adapters
    from rtb.flow.diagnostics import parse_diagnostic_log
    from rtb.registry import load_registry
    from rtb.tester.backtest import run_backtest
    from rtb.tester.compile import compile_ea
    from rtb.tester.guard import approve
    from rtb.tester.pending_registry import PendingRegistryRefusal

    default_registry = _ROOT / "config/terminals.yaml"
    registry = Path(os.environ.get("RTB_LIMIT_EXPIRY_TEST_REGISTRY", default_registry))
    approved = approve(load_registry(registry), "research_01")
    staging = Path(approved.path).parent / "MQL5/Experts"
    project = tmp_path / f"limit-expiry-{period.lower()}-{uuid.uuid4().hex}"
    experts = project / "Experts"
    experts.mkdir(parents=True)
    shutil.copytree(_KERNEL, project / "Include/RTB")
    kernel = (_KERNEL / "StrategyContext.mqh").read_text(encoding="utf-8")
    version = re.search(r'#define RTB_KERNEL_VERSION "([^"]+)"', kernel)[1]
    expert = experts / f"{name}.mq5"
    source = (_FIXTURES / f"{name}.mq5.in").read_text(encoding="utf-8")
    for key, value in {"VERSION": version, **(substitutions or {})}.items():
        source = source.replace(f"@@{key}@@", value)
    assert "@@" not in source
    expert.write_text(source, encoding="utf-8")

    def isolated_compile(target, staged_source):
        return compile_ea(target, staged_source, cwd=tmp_path / "compile")

    jobs_root = tmp_path / "tester-jobs"
    if pending_authority is not None:
        jobs_root = _private_probe_jobs(jobs_root)

    def isolated_backtest(*args, **kwargs):
        kwargs["model"] = model
        if pending_authority is None:
            return run_backtest(*args, jobs_root=jobs_root, **kwargs)
        kwargs["pending_registry_authority"] = pending_authority
        kwargs["require_limit_completion"] = True
        kwargs["expected_limit_ex5_sha256"] = hashlib.sha256(args[1].read_bytes()).hexdigest()
        before = adapters._smoke_log_snapshot(approved)
        staged = args[1].relative_to(Path(approved.path).parent / "MQL5")
        marker = ntpath.normcase(ntpath.normpath(str(staged)))
        try:
            return run_backtest(*args, jobs_root=jobs_root, **kwargs)
        except PendingRegistryRefusal as exc:
            # Preserve attributable test diagnostic evidence even on the intended
            # no-report path; do not weaken or replace the failure.
            payloads, events, starts = [], [], 0
            try:
                for path, snapshot in (before or {}).items():
                    delta = adapters.diagnostic_log_text_for_this_run(path, snapshot)
                    if delta is not None:
                        selected, starts = adapters._select_agent_payloads(
                            delta, marker, starts, require_finish=True,
                        )
                        payloads.extend(selected)
                records = parse_diagnostic_log("\n".join(payloads), expected_kernel_version=version)
                for record in records:
                    if record.event in {"pending_predicate", "trade_bracket_blocked",
                                        "limit_lifecycle_probe", "pending_limit_arm_result"}:
                        events.append((record.event, dict(record.fields)))
            except (TypeError, ValueError) as diagnostic_error:
                name = type(diagnostic_error).__name__
                exc.add_note(f"native fixture diagnostics unavailable: {name}")
            else:
                exc.add_note(f"native fixture events: {events[:20]}")
            raise

    monkeypatch.setattr(adapters, "compile_ea", isolated_compile)
    monkeypatch.setattr(adapters, "run_backtest", isolated_backtest)
    binary = adapters.make_real_compile_fn(approved, staging)(expert)
    smoke = adapters.make_real_smoke_fn(
        approved, symbol=symbol, period=period, from_date=date(2021, 1, 8),
        to_date=date(2021, 1, 12), min_trades=1, deposit=10_000.0,
    )(binary, {"InpDiagnosticMode": True, **(probe_inputs or {})})
    assert smoke.trades == 0 and not smoke.passed
    assert smoke.diagnostics is not None
    document = json.loads(Path(smoke.diagnostics["artifact_path"]).read_text(encoding="utf-8"))
    records = parse_diagnostic_log(document["payload"], expected_kernel_version=version)
    probe = [dict(record.fields) for record in records if record.event == event]
    assert len(probe) == 1, probe
    assert not (staging / "rtb-generation" / project.name).exists()
    return probe[0]


@pytest.mark.real_terminal
@pytest.mark.parametrize("model", (1, 4), ids=("model1", "model4"))
@pytest.mark.parametrize(("period", "seconds"), (("M15", 900), ("H1", 3600)))
def test_tester_can_arm_native_limit_expiry_in_the_fourth_observed_bar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, period: str, seconds: int, model: int,
) -> None:
    observed = _run_probe(tmp_path, monkeypatch, name="tester_limit_expiry_probe",
                          period=period, model=model, event="limit_expiry_probe")
    assert observed["phase"] == "4", observed
    assert observed["eligible"] == "4", observed
    assert int(observed["deadline"]) - int(observed["placed"]) > 5 * seconds, observed
    assert int(observed["observed"]) >= int(observed["deadline"]), observed
    print(f"{period} with tester Model={model} requested, across a weekend: {observed}")


@pytest.mark.real_terminal
def test_kernel_limit_seal_wire_matches_python_sha256_and_refuses_when_unarmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope, profile = "a" * 64, "b" * 64
    wire = f"RTB_PENDING_V1|{scope}|{profile}\r\n".encode("ascii")
    observed = _run_probe(
        tmp_path, monkeypatch, name="tester_limit_seal_probe", period="M15", model=1,
        event="limit_seal_probe", substitutions={"SCOPE": scope, "PROFILE": profile,
                                                "DIGEST": hashlib.sha256(wire).hexdigest()},
    )
    assert observed == {
        "wire": "1", "invalid": "1", "refused": "1", "publish": "1", "kinds": "1",
    }


def _native_pending_authority(symbol="EURUSD"):
    if os.environ.get("RTB_LIMIT_EXPIRY_NATIVE_OPT_IN") != "1":
        pytest.skip("requires RTB_LIMIT_EXPIRY_NATIVE_OPT_IN=1 controlled tester authority")
    env_key = ("RTB_LIMIT_CAPTURED_PROFILE_READBACK" if symbol == "EURUSD"
               else "RTB_LIMIT_XTIUSD_PROFILE_READBACK")
    path = os.environ.get(env_key)
    if not path:
        pytest.skip("requires captured pending-root profile readback")
    from rtb.tester.pending_registry import PendingRegistryAuthority
    from rtb.tester.profile import TesterExecutionProfile

    readback = json.loads(Path(path).read_text(encoding="utf-8"))
    profile = TesterExecutionProfile.from_json(json.dumps(readback["runtime_profile"]))
    assert profile.terminal_id == "research_01" and profile.symbol == symbol
    authority = PendingRegistryAuthority.from_profile(profile)
    assert authority is not None
    return authority


@pytest.mark.real_terminal
@pytest.mark.parametrize(
    ("period", "model", "buy", "seal"),
    (("M15", 1, True, True), ("M15", 1, False, True), ("M15", 1, True, False),
     ("H1", 4, True, True), ("H1", 4, False, True)),
    ids=("m15-buy", "m15-sell", "m15-no-seal", "h1-buy", "h1-sell"),
)
def test_native_limit_lifecycle_with_provisioned_report_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, period: str, model: int,
    buy: bool, seal: bool,
) -> None:
    from rtb.tester.pending_registry import PendingRegistryRefusal

    authority = _native_pending_authority()
    kwargs = dict(name="tester_limit_lifecycle_probe", period=period, model=model,
                  event="limit_lifecycle_probe", pending_authority=authority,
                  probe_inputs={"InpProbeBuy": buy, "InpProbeSeal": seal})
    if seal:
        observed = _run_probe(tmp_path, monkeypatch, **kwargs)
        assert observed == {"phase": "3", "buy": "1" if buy else "0"}
    else:
        with pytest.raises(PendingRegistryRefusal) as caught:
            _run_probe(tmp_path, monkeypatch, **kwargs)
        assert str(caught.value) == "LIMIT completion proof missing or unreadable"
        jobs = tmp_path / "tester-jobs"
        assert not list(jobs.glob("*/report.htm"))
        issued, = jobs.glob("*/pending-registry-issued.json")
        binding = json.loads(issued.read_text(encoding="ascii"))
        namespace = binding["namespace"]
        assert re.fullmatch("[0-9a-f]{64}", namespace)
        assert binding["profile_sha256"] == authority.profile_sha256
        directory = authority.root / "Files" / "RTBPending" / "v1" / namespace
        genesis, *lines = (directory / "journal").read_text(encoding="ascii").splitlines()
        assert genesis == f"RTB_PENDING_V1|{namespace}|{authority.profile_sha256}"
        rows = [line.split("|") for line in lines]
        assert [row[1] for row in rows] == [
            "CTX", "RESERVE", "BIND", "LIVE", "ARM_RESERVE", "ARM_ACK", "EXPIRED",
        ]
        assert rows[-2][4] == rows[-1][4] and int(rows[-1][4]) > 0
        assert not (directory / "limit-completion").exists()


@pytest.mark.real_terminal
@pytest.mark.parametrize(
    ("hour", "terminal", "armed"), ((22, "CANCELED", False), (17, "EXPIRED", True)),
)
def test_xtiusd_limit_finalization(tmp_path, monkeypatch, hour, terminal, armed):
    """Same fixed window: late GTC canceled by MT5, earlier GTC armed and expired."""
    authority = _native_pending_authority("XTIUSD")
    observed = _run_probe(
        tmp_path, monkeypatch, name="tester_limit_final_cancel_probe", period="H1", model=1,
        symbol="XTIUSD", event="limit_lifecycle_probe", pending_authority=authority,
        probe_inputs={"InpPlaceHour": hour},
    )
    assert observed == {"live_refused": "1", "final": "1", "checked": f"TRADE_PENDING_{terminal}"}
    issued, = (tmp_path / "tester-jobs").glob("*/pending-registry-issued.json")
    binding = json.loads(issued.read_text(encoding="ascii"))
    ns = binding["namespace"]
    assert re.fullmatch("[a-f0-9]{64}", ns)
    assert binding["profile_sha256"] == authority.profile_sha256
    directory = authority.root / "Files" / "RTBPending" / "v1" / ns
    journal = (directory / "journal").read_bytes()
    rows = [line.split("|") for line in journal.decode("ascii").splitlines()[1:]]
    arming = ["ARM_RESERVE", "ARM_ACK"] if armed else []
    kinds = ["CTX", "RESERVE", "BIND", "LIVE", *arming, terminal]
    assert [r[1] for r in rows] == kinds
    assert all(r[4] == rows[2][4] for r in rows[2:]) and int(rows[-1][4]) > 0
    digest = hashlib.sha256(journal).hexdigest()
    assert (directory / "limit-completion").read_text(encoding="ascii").splitlines() == [
        f"RTB_LIMIT_COMPLETE_V1|{ns}|{authority.profile_sha256}|{digest}",
    ]
    assert (issued.parent / "report.htm").is_file()
