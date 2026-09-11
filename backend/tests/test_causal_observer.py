from __future__ import annotations

import dataclasses
import sqlite3
import threading
from pathlib import Path

import pytest

from rtb.causality import (
    CausalDependency,
    CausalityEvidenceRepository,
    CausalityPreconditionError,
    CausalityResult,
    CausalityVerdict,
    CausalObservation,
    CausalRunIdentity,
    StrategyCausalityMetadata,
)
from rtb.orchestrator.professional import ProfessionalEvidenceCoordinator
from rtb.storage.evidence import HmacEvidenceAuthority


def _database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE causal_validation_results("
        "id INTEGER PRIMARY KEY,candidate_id INTEGER UNIQUE,verdict TEXT,"
        "evidence_json TEXT,evidence_sha256 TEXT,recorded_at_utc TEXT);"
        "CREATE TABLE campaigns(id INTEGER PRIMARY KEY,campaign_id TEXT);"
        "CREATE TABLE candidates(id INTEGER PRIMARY KEY,campaign_id INTEGER,candidate_id TEXT);"
        "CREATE TABLE tester_execution_profiles(id INTEGER PRIMARY KEY,profile_sha256 TEXT);"
        "CREATE TABLE campaign_execution_profiles(campaign_id INTEGER,profile_id INTEGER);"
        "CREATE TABLE candidate_causal_authorities(candidate_id INTEGER,"
        "runtime_profile_sha256 TEXT);"
        "INSERT INTO campaigns VALUES (7,'campaign-7'),(8,'campaign-8');"
        "INSERT INTO candidates VALUES (9,7,'candidate-9'),(10,8,'candidate-10');"
        "INSERT INTO tester_execution_profiles VALUES (1,'" + "1" * 64 + "');"
        "INSERT INTO campaign_execution_profiles VALUES (7,1);"
    )
    return conn


def _identity(**changes: object) -> CausalRunIdentity:
    values: dict[str, object] = {
        "campaign_id": "campaign-7",
        "campaign_profile_sha256": "0" * 64,
        "profile_sha256": "1" * 64,
        "candidate_id": "candidate-9",
        "design_sha256": "7" * 64,
        "code_sha256": "2" * 64,
        "causal_authority_sha256": "8" * 64,
        "attempt_id": "3" * 64,
        "reservation_sha256": "4" * 64,
        "receipt_sha256": "5" * 64,
        "attempt_outcome_sha256": "9" * 64,
        "report_sha256": "a" * 64,
        "diagnostic_run_sha256": "6" * 64,
        "terminal_id": "research_01",
        "terminal_build": 6000,
        "dataset_sha256": "b" * 64,
        "model": 4,
        "parameters_json": '{"period":20}',
        "period": "H1",
        "window_from_utc": "2026-01-01T00:00:00Z",
        "window_to_utc": "2026-01-02T00:00:00Z",
    }
    values.update(changes)
    return CausalRunIdentity(**values)


def _manifest() -> tuple[CausalDependency, ...]:
    return (CausalDependency("trend", "H4", 50),)


def _metadata() -> StrategyCausalityMetadata:
    return StrategyCausalityMetadata(
        required_warmup_bars=50,
        available_warmup_bars=100,
        observations=(
            CausalObservation(
                "trend", "H4", "2026-01-01T08:00:00Z",
                "2026-01-01T12:00:00Z", "2026-01-01T12:00:00Z",
                "2026-01-01T12:00:00Z", 100,
            ),
        ),
    )


def _coordinator(
    conn: sqlite3.Connection,
) -> tuple[ProfessionalEvidenceCoordinator, CausalityEvidenceRepository]:
    authority = HmacEvidenceAuthority(b"causal-authority-key" + b"-" * 32)
    repository = CausalityEvidenceRepository(conn, authority)
    return ProfessionalEvidenceCoordinator(repository, authority), repository


def test_only_coordinator_authenticated_exact_evidence_projects_pass() -> None:
    conn = _database()
    coordinator, repository = _coordinator(conn)
    saved = coordinator.append_causality(
        candidate_id=9,
        identity=_identity(),
        expected_identity=_identity(),
        manifest=_manifest(),
        metadata=_metadata(),
        recorded_at_utc="2026-01-02T00:00:00Z",
    )

    assert saved.verdict == "PASS"
    repository.require_pass(
        candidate_id=9,
        candidate_key="candidate-9",
        expected_identity=_identity(),
        expected_manifest=_manifest(),
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [("campaign_id", "other"), ("candidate_id", "other"),
     ("campaign_profile_sha256", "f" * 64), ("profile_sha256", "f" * 64),
     ("design_sha256", "f" * 64), ("code_sha256", "f" * 64),
     ("causal_authority_sha256", "f" * 64), ("attempt_id", "f" * 64),
     ("reservation_sha256", "f" * 64), ("receipt_sha256", "f" * 64),
     ("attempt_outcome_sha256", "f" * 64), ("report_sha256", "f" * 64),
     ("diagnostic_run_sha256", "f" * 64), ("terminal_id", "other"),
     ("terminal_build", 6001), ("dataset_sha256", "f" * 64), ("model", 1),
     ("parameters_json", '{"period":21}'), ("period", "M15"),
     ("window_from_utc", "2025-12-31T00:00:00Z"),
     ("window_to_utc", "2026-01-03T00:00:00Z")],
)
def test_every_v2_identity_axis_refuses_cross_run_substitution(field: str, value: object) -> None:
    conn = _database()
    coordinator, repository = _coordinator(conn)
    coordinator.append_causality(
        candidate_id=9, identity=_identity(), expected_identity=_identity(),
        manifest=_manifest(), metadata=_metadata(), recorded_at_utc="now",
    )
    with pytest.raises(CausalityPreconditionError):
        repository.require_pass(
            candidate_id=9, candidate_key="candidate-9",
            expected_identity=dataclasses.replace(_identity(), **{field: value}),
            expected_manifest=_manifest(),
        )


def test_arbitrary_pass_and_direct_sql_read_are_not_authoritative() -> None:
    conn = _database()
    coordinator, repository = _coordinator(conn)
    envelope = coordinator.envelope(
        identity=_identity(),
        expected_identity=_identity(),
        manifest=_manifest(),
        metadata=_metadata(),
    )
    forged = dataclasses.replace(
        envelope,
        result=CausalityResult(CausalityVerdict.PASS, ()),
        metadata=dataclasses.replace(_metadata(), observations=()),
    )
    forged = dataclasses.replace(forged, signature=coordinator.sign(forged))
    with pytest.raises(ValueError, match="deterministic validation"):
        repository.append(candidate_id=9, envelope=forged, recorded_at_utc="now")

    conn.execute(
        "INSERT INTO causal_validation_results VALUES (1,9,'PASS','{}',?, 'now')",
        ("0" * 64,),
    )
    with pytest.raises(CausalityPreconditionError, match="authenticated"):
        repository.require_pass(
            candidate_id=9,
            candidate_key="candidate-9",
            expected_identity=_identity(),
            expected_manifest=_manifest(),
        )


def test_append_rejects_signed_identity_stored_under_another_candidate() -> None:
    conn = _database()
    coordinator, repository = _coordinator(conn)
    envelope = coordinator.envelope(
        identity=_identity(),
        expected_identity=_identity(),
        manifest=_manifest(),
        metadata=_metadata(),
    )

    with pytest.raises(ValueError, match="persisted identity mismatch"):
        repository.append(candidate_id=10, envelope=envelope, recorded_at_utc="now")

    assert conn.execute("SELECT count(*) FROM causal_validation_results").fetchone() == (0,)


def test_replay_for_different_identity_and_absent_authority_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    conn = _database()
    coordinator, repository = _coordinator(conn)
    coordinator.append_causality(
        candidate_id=9, identity=_identity(), expected_identity=_identity(),
        manifest=_manifest(), metadata=_metadata(), recorded_at_utc="now",
    )
    with pytest.raises(CausalityPreconditionError, match="authenticated"):
        repository.require_pass(
            candidate_id=9,
            candidate_key="candidate-9",
            expected_identity=_identity(receipt_sha256="a" * 64),
            expected_manifest=_manifest(),
        )
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with pytest.raises(CausalityPreconditionError, match="authority"):
        CausalityEvidenceRepository(conn).require_pass(
            candidate_id=9,
            candidate_key="candidate-9",
            expected_identity=_identity(),
            expected_manifest=_manifest(),
        )


@pytest.mark.parametrize(
    ("campaign_id", "candidate_id", "candidate_key", "identity"),
    [
        (8, 9, "candidate-9", _identity()),
        (7, 9, "candidate-9", _identity(campaign_id="campaign-8")),
        (7, 9, "candidate-10", _identity(candidate_id="candidate-10")),
        (7, 9, "candidate-9", _identity(profile_sha256="a" * 64)),
    ],
)
def test_shared_precondition_uses_persisted_candidate_authority(
    campaign_id: int,
    candidate_id: int,
    candidate_key: str,
    identity: CausalRunIdentity,
) -> None:
    from rtb.causality.precondition import require_oos_causality_precondition

    conn = _database()
    authority = HmacEvidenceAuthority(b"causal-authority-key" + b"-" * 32)
    with pytest.raises(CausalityPreconditionError):
        require_oos_causality_precondition(
            conn,
            campaign_id=campaign_id,
            candidate_id=candidate_id,
            candidate_key=candidate_key,
            expected_identity=identity,
            expected_manifest=_manifest(),
            authority=authority,
        )


def test_shared_precondition_refuses_signed_manual_evidence_and_accepts_only_real_legacy() -> None:
    from rtb.causality.precondition import require_oos_causality_precondition

    conn = _database()
    coordinator, _ = _coordinator(conn)
    coordinator.append_causality(
        candidate_id=9,
        identity=_identity(),
        expected_identity=_identity(),
        manifest=_manifest(),
        metadata=_metadata(),
        recorded_at_utc="now",
    )
    with pytest.raises(CausalityPreconditionError, match="authority or runtime profile"):
        require_oos_causality_precondition(
            conn,
            campaign_id=7,
            candidate_id=9,
            candidate_key="candidate-9",
            expected_identity=_identity(),
            expected_manifest=_manifest(),
            authority=HmacEvidenceAuthority(b"causal-authority-key" + b"-" * 32),
        )
    require_oos_causality_precondition(
        conn,
        campaign_id=8,
        candidate_id=10,
        candidate_key="candidate-10",
    )


def test_concurrent_identical_replay_returns_same_row(tmp_path: Path) -> None:
    path = str(tmp_path / "causal.sqlite")
    setup = sqlite3.connect(path, isolation_level=None)
    setup.execute("PRAGMA journal_mode=WAL")
    setup.execute(
        "CREATE TABLE causal_validation_results("
        "id INTEGER PRIMARY KEY,candidate_id INTEGER UNIQUE,verdict TEXT,"
        "evidence_json TEXT,evidence_sha256 TEXT,recorded_at_utc TEXT)"
    )
    setup.executescript(
        "CREATE TABLE campaigns(id INTEGER PRIMARY KEY,campaign_id TEXT);"
        "CREATE TABLE candidates(id INTEGER PRIMARY KEY,campaign_id INTEGER,candidate_id TEXT);"
        "CREATE TABLE tester_execution_profiles(id INTEGER PRIMARY KEY,profile_sha256 TEXT);"
        "CREATE TABLE campaign_execution_profiles(campaign_id INTEGER,profile_id INTEGER);"
        "CREATE TABLE candidate_causal_authorities(candidate_id INTEGER,"
        "runtime_profile_sha256 TEXT);"
        "INSERT INTO campaigns VALUES (7,'campaign-7');"
        "INSERT INTO candidates VALUES (9,7,'candidate-9');"
        "INSERT INTO tester_execution_profiles VALUES (1,'" + "1" * 64 + "');"
        "INSERT INTO campaign_execution_profiles VALUES (7,1);"
    )
    setup.close()
    authority = HmacEvidenceAuthority(b"causal-authority-key" + b"-" * 32)
    barrier = threading.Barrier(2)
    read_barrier = threading.Barrier(2)
    results: list[int] = []
    failures: list[BaseException] = []

    def append() -> None:
        conn = sqlite3.connect(path, isolation_level=None)
        conn.execute("PRAGMA busy_timeout=5000")

        def synchronize_replay_read(statement: str) -> None:
            if "WHERE candidate_id=" in statement:
                try:
                    read_barrier.wait(timeout=0.5)
                except threading.BrokenBarrierError:
                    pass

        conn.set_trace_callback(synchronize_replay_read)
        coordinator = ProfessionalEvidenceCoordinator(
            CausalityEvidenceRepository(conn, authority),
            authority,
        )
        try:
            barrier.wait()
            results.append(
                coordinator.append_causality(
                    candidate_id=9,
                    identity=_identity(),
                    expected_identity=_identity(),
                    manifest=_manifest(),
                    metadata=_metadata(),
                    recorded_at_utc="now",
                ).id
            )
        except BaseException as exc:
            failures.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=append) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert failures == []
    assert len(results) == 2 and results[0] == results[1]
    verify = sqlite3.connect(path)
    assert verify.execute("SELECT count(*) FROM causal_validation_results").fetchone() == (1,)
    verify.close()
