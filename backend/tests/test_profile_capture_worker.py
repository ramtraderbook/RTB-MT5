from __future__ import annotations

import base64
import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from rtb.registry import Mode, TerminalConfig
from rtb.storage import db
from rtb.tester import profile_probe
from rtb.tester.profile_probe import (
    CaptureBlocked,
    _manifest_child,
    _parse_manifest_worker_output,
    capture_evaluation_manifest_owned,
)
from rtb.tester.tickdata import (
    CoverageChunk,
    CoverageWindow,
    DatasetWindow,
    EvaluationDatasetManifestV3,
    RealTickCoverage,
    canonical_evaluation_manifest_json,
)


def _deadline(seconds: float) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _operation(conn, deadline: str, budget_us: int = 1_000_000) -> str:
    operation_id = "worker-operation"
    conn.execute(
        "INSERT INTO terminal_profile_operations VALUES (?,?,?,?,?,?,?)",
        (
            operation_id,
            "research_01",
            "active",
            "owner",
            datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            None,
            None,
        ),
    )
    conn.execute(
        "INSERT INTO terminal_profile_capture_authorities VALUES (?,?,?)",
        (operation_id, budget_us, deadline),
    )
    return operation_id


def _manifest() -> str:
    start, end = "2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"
    return canonical_evaluation_manifest_json(
        EvaluationDatasetManifestV3(
            3,
            "research_01",
            5370,
            4,
            "eurusd",
            "a" * 64,
            "H1",
            (DatasetWindow(start, end, 17, "b" * 64),),
            RealTickCoverage(
                1,
                (
                    CoverageWindow(
                        start,
                        end,
                        1,
                        1,
                        (),
                        (CoverageChunk(start, end, 1, 1, 17, "b" * 64),),
                    ),
                ),
            ),
        )
    )


def _output(*, manifest: str | None = None, progress: bool = True) -> str:
    manifest = _manifest() if manifest is None else manifest
    lines = []
    if progress:
        lines.append(
            json.dumps(
                {
                    "kind": "progress",
                    "window_start_utc": "2024-01-01T00:00:00Z",
                    "window_end_utc": "2024-01-02T00:00:00Z",
                    "chunk_index": 0,
                    "observed_count": 17,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
    lines.append(
        json.dumps(
            {"kind": "result", "manifest": manifest},
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    return "\n".join(lines)


class Worker:
    def __init__(
        self,
        output: str,
        *,
        delay: float = 0.0,
        exit_code: int = 0,
        honor_termination: bool = True,
    ) -> None:
        self.output = output
        self.delay = delay
        self.exit_code = exit_code
        self.honor_termination = honor_termination
        self.ownership_verified = True
        self.termination_requested = threading.Event()
        self.closed = False

    def resume(self) -> None:
        pass

    def request_termination(self) -> None:
        self.termination_requested.set()

    def communicate_tree(self, **_kwargs) -> tuple[int, str, str]:
        if self.honor_termination:
            self.termination_requested.wait(self.delay)
            if self.termination_requested.is_set():
                return 143, self.output, ""
        else:
            time.sleep(self.delay)
        return self.exit_code, self.output, ""

    def close(self) -> None:
        self.closed = True


class Launcher:
    def __init__(self, worker: Worker) -> None:
        self.worker = worker
        self.argv: tuple[str, ...] = ()
        self.owner = ""
        self.unrelated_pid_unchanged = 99123

    def start(self, owner, argv, **_kwargs):
        self.owner = owner
        self.argv = argv
        return self.worker


class LiveWorker(Worker):
    def __init__(self, output: str, persisted: threading.Event) -> None:
        super().__init__(output)
        self.persisted = persisted
        self.live_output = ""
        self.persisted_before_completion = False

    def stdout_snapshot(self) -> str:
        return self.live_output

    def communicate_tree(self, **_kwargs) -> tuple[int, str, str]:
        self.live_output = self.output.splitlines()[0] + "\n"
        self.persisted_before_completion = self.persisted.wait(2.0)
        return self.exit_code, self.output, ""


def _run(symbol: str, worker: Worker, *, budget: float = 0.2):
    conn = db.connect(":memory:")
    operation_id = _operation(conn, _deadline(budget), int(budget * 1_000_000))
    launcher = Launcher(worker)
    result = capture_evaluation_manifest_owned(
        conn,
        operation_id,
        conn.execute("SELECT deadline_at_utc FROM terminal_profile_capture_authorities").fetchone()[
            0
        ],
        TerminalConfig(
            id="research_01",
            path="C:/terminal64.exe",
            mode=Mode.RESEARCH,
            installed=True,
        ),
        symbol=symbol,
        period="H1",
        windows=(("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"),),
        launcher=launcher,
    )
    return conn, launcher, result


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
@pytest.mark.parametrize("delay", [0.0, 0.03, 0.08])
def test_owned_worker_accepts_complete_success_within_absolute_budget(
    symbol: str, delay: float
) -> None:
    conn, launcher, result = _run(symbol, Worker(_output(), delay=delay), budget=0.15)

    assert result == _manifest()
    assert launcher.worker.closed
    request = json.loads(base64.urlsafe_b64decode(launcher.argv[-1]).decode())
    assert request["symbol"] == symbol
    assert conn.execute(
        "SELECT window_start_utc,window_end_utc,chunk_index,observed_count "
        "FROM terminal_profile_capture_progress"
    ).fetchone() == ("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z", 0, 17)


def test_progress_does_not_renew_deadline_and_no_progress_is_valid() -> None:
    conn, _, result = _run("EURUSD", Worker(_output(progress=False)))
    deadline = conn.execute(
        "SELECT deadline_at_utc FROM terminal_profile_capture_authorities"
    ).fetchone()[0]

    assert result == _manifest()
    assert conn.execute("SELECT COUNT(*) FROM terminal_profile_capture_progress").fetchone() == (0,)
    assert (
        conn.execute("SELECT deadline_at_utc FROM terminal_profile_capture_authorities").fetchone()[
            0
        ]
        == deadline
    )


def test_worker_progress_is_committed_before_worker_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persisted = threading.Event()
    worker = LiveWorker(_output(), persisted)
    original = profile_probe._persist_worker_progress

    def observe_persistence(conn, operation_id: str, output: str) -> None:
        original(conn, operation_id, output)
        if conn.execute(
            "SELECT COUNT(*) FROM terminal_profile_capture_progress WHERE operation_id=?",
            (operation_id,),
        ).fetchone()[0]:
            persisted.set()

    monkeypatch.setattr(profile_probe, "_persist_worker_progress", observe_persistence)

    conn, _launcher, result = _run("GBPJPY", worker, budget=3.0)

    assert result == _manifest()
    assert worker.persisted_before_completion
    assert conn.execute("SELECT COUNT(*) FROM terminal_profile_capture_progress").fetchone() == (
        1,
    )


def test_worker_refuses_a_deadline_not_read_back_from_operation_authority() -> None:
    conn = db.connect(":memory:")
    operation_id = _operation(conn, _deadline(1.0))
    launcher = Launcher(Worker(_output()))

    with pytest.raises(CaptureBlocked, match="deadline authority"):
        capture_evaluation_manifest_owned(
            conn,
            operation_id,
            _deadline(2.0),
            TerminalConfig(
                id="research_01",
                path="C:/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=True,
            ),
            symbol="EURUSD",
            period="H1",
            windows=(("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"),),
            launcher=launcher,
        )

    assert launcher.argv == ()


@pytest.mark.parametrize("honor_termination", [True, False])
def test_owned_worker_rejects_blocked_or_late_result_without_touching_unrelated_pid(
    honor_termination: bool,
) -> None:
    worker = Worker(_output(), delay=0.05, honor_termination=honor_termination)
    with pytest.raises(CaptureBlocked, match="timed out"):
        _run("GBPJPY", worker, budget=0.01)

    assert worker.termination_requested.is_set()
    assert worker.closed


def test_timeout_persists_only_complete_bounded_progress_without_renewal() -> None:
    conn = db.connect(":memory:")
    deadline = _deadline(0.01)
    operation_id = _operation(conn, deadline, 10_000)
    worker = Worker(_output(), delay=0.05)

    with pytest.raises(CaptureBlocked, match="progress_records=1"):
        capture_evaluation_manifest_owned(
            conn,
            operation_id,
            deadline,
            TerminalConfig(
                id="research_01",
                path="C:/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=True,
            ),
            symbol="EURUSD",
            period="H1",
            windows=(("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"),),
            launcher=Launcher(worker),
        )

    observed = conn.execute(
        "SELECT observed_count FROM terminal_profile_capture_progress"
    ).fetchone()
    assert observed == (17,)
    assert conn.execute(
        "SELECT deadline_at_utc FROM terminal_profile_capture_authorities"
    ).fetchone() == (deadline,)


@pytest.mark.parametrize(
    "output,match",
    [
        ('{"kind":"progress"}', "malformed"),
        (
            '{"kind":"progress","window_start_utc":"a","window_end_utc":"b",'
            '"chunk_index":0,"observed_count":1}',
            "incomplete",
        ),
        ('{"kind":"result","manifest":"{ \\"ok\\": true }"}', "not canonical"),
        ("not-json", "malformed"),
    ],
)
def test_worker_output_fails_closed_when_malformed_or_incomplete(output: str, match: str) -> None:
    with pytest.raises(CaptureBlocked, match=match):
        _parse_manifest_worker_output(output)


def test_parser_accepts_exact_diagnostics_without_changing_manifest_or_progress() -> None:
    diagnostic = json.dumps(
        {"kind": "diagnostic", "observed_count": 500_000, "phase": "identity"},
        sort_keys=True,
        separators=(",", ":"),
    )

    manifest, records = _parse_manifest_worker_output(
        "\n".join((diagnostic, _output()))
    )

    assert manifest == _manifest()
    assert records == _parse_manifest_worker_output(_output())[1]


@pytest.mark.parametrize(
    "diagnostic",
    [
        '{"kind":"diagnostic","phase":"unknown","observed_count":0}',
        '{"kind":"diagnostic","phase":"identity","observed_count":"0"}',
        '{"kind":"diagnostic","phase":"identity","observed_count":0,"extra":true}',
    ],
)
def test_parser_refuses_malformed_or_unknown_diagnostic(diagnostic: str) -> None:
    with pytest.raises(CaptureBlocked, match="malformed"):
        _parse_manifest_worker_output("\n".join((diagnostic, _output())))


def test_timeout_reports_latest_persisted_progress_separately_from_stale_phase_diagnostic() -> None:
    conn = db.connect(":memory:")
    operation_id = _operation(conn, _deadline(1.0))
    conn.executemany(
        "INSERT INTO terminal_profile_capture_progress VALUES (?,?,?,?,?,?,?)",
        (
            (
                operation_id,
                4,
                "2024-01-05T00:00:00Z",
                "2024-01-06T00:00:00Z",
                2,
                400,
                "2024-01-05T01:00:00Z",
            ),
            (
                operation_id,
                5,
                "2024-01-06T00:00:00Z",
                "2024-01-07T00:00:00Z",
                6,
                5_922_999,
                "2024-01-06T01:00:00Z",
            ),
        ),
    )
    stale = json.dumps(
        {"kind": "diagnostic", "phase": "coverage", "observed_count": 0},
        sort_keys=True,
        separators=(",", ":"),
    )

    diagnostic = profile_probe._timeout_diagnostic(conn, operation_id, worker_output=stale)

    assert "phase=coverage, phase_observed_count=0" in diagnostic
    assert (
        "latest_progress=(ordinal=5, window_start_utc=2024-01-06T00:00:00Z, "
        "window_end_utc=2024-01-07T00:00:00Z, chunk_index=6, "
        "observed_count=5922999, recorded_at_utc=2024-01-06T01:00:00Z)"
    ) in diagnostic


def test_timeout_reports_last_valid_diagnostic_and_persists_late_coverage() -> None:
    diagnostic = json.dumps(
        {"kind": "diagnostic", "observed_count": 500_000, "phase": "identity"},
        sort_keys=True,
        separators=(",", ":"),
    )
    conn = db.connect(":memory:")
    deadline = _deadline(0.01)
    operation_id = _operation(conn, deadline, 10_000)
    worker = Worker("\n".join((diagnostic, _output())), delay=0.05)

    with pytest.raises(CaptureBlocked, match=r"phase=identity, phase_observed_count=500000"):
        capture_evaluation_manifest_owned(
            conn,
            operation_id,
            deadline,
            TerminalConfig(
                id="research_01",
                path="C:/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=True,
            ),
            symbol="EURUSD",
            period="H1",
            windows=(("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"),),
            launcher=Launcher(worker),
        )

    assert conn.execute(
        "SELECT observed_count FROM terminal_profile_capture_progress"
    ).fetchone() == (17,)
    assert worker.closed


def test_child_emits_bounded_progress_and_canonical_result(monkeypatch, capsys) -> None:
    def capture(_terminal, **kwargs):
        kwargs["diagnostic"]("initialize", 0)
        kwargs["diagnostic"]("identity", 500_000)
        kwargs["diagnostic"]("coverage", 0)
        kwargs["progress"]("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z", 2, 31)
        return _manifest()

    monkeypatch.setattr("rtb.tester.profile_probe.capture_evaluation_manifest", capture)
    request = base64.urlsafe_b64encode(
        json.dumps(
            {
                "terminal_id": "research_01",
                "terminal_path": "C:/terminal64.exe",
                "symbol": "EURUSD",
                "period": "H1",
                "windows": [["2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"]],
            }
        ).encode()
    ).decode()

    assert _manifest_child(request) == 0
    output = capsys.readouterr().out
    manifest, records = _parse_manifest_worker_output(output)
    assert manifest == _manifest()
    assert records[0]["chunk_index"] == 2
    assert records[0]["observed_count"] == 31
    frames = [json.loads(line) for line in output.splitlines()]
    assert [frame for frame in frames if frame["kind"] == "diagnostic"] == [
        {"kind": "diagnostic", "observed_count": 0, "phase": "initialize"},
        {"kind": "diagnostic", "observed_count": 500_000, "phase": "identity"},
        {"kind": "diagnostic", "observed_count": 0, "phase": "coverage"},
    ]
