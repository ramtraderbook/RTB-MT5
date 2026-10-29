"""Automatic durable retention with pending-intent protection (T4b1b).

User decision "vamos con B": the ONE publication service wires the existing
`DurableVersionAuthority`. A first publication is retained after its rows
commit; for an already exported version, a native smoke CLAIM or a publication
refresh that can lower qualification first records a signed intent naming the
exact prepared rows, persists those same rows, then retains. A durable load never
presents the old PASS while such an update is unretained.

Every origin, workspace, library root and signing key here is SYNTHETIC and lives
under pytest's temporary directory.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import rtb.strategy_library.authority as authority_module
import rtb.strategy_library.service as service_module
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.verification import SmokeEvidenceClaimError
from rtb.storage import db
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.strategy_library.authority import (
    DurableAuthorityError,
    DurableVersionAuthority,
    DurableVersionPendingError,
)
from rtb.strategy_library.service import StrategyLibraryPublicationService
from tests import test_strategy_library_publication as pub

_KEY = b"t4b1b-synthetic-evidence-authority-key-01"
_DESIGN = "design-lib-pub-01"
_CAMPAIGN = "camp_lib_pub"
_CANDIDATE = "cand-lib-pub-01"


def _root(tmp_path: Path) -> Path:
    return tmp_path / "library-artifacts"


def _durable(tmp_path: Path, signer=None) -> DurableVersionAuthority:
    return DurableVersionAuthority(_root(tmp_path), authority=signer or HmacEvidenceAuthority(_KEY))


def _service(conn: sqlite3.Connection, tmp_path: Path, signer=None):
    return StrategyLibraryPublicationService(
        conn=conn, artifacts=pub._artifacts(tmp_path), workspace_root=pub._workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT, durable_authority=_durable(tmp_path, signer))


@pytest.fixture
def durable_fixtures(monkeypatch: pytest.MonkeyPatch):
    """Make the shared publication fixtures compose the durable service."""
    monkeypatch.setattr(pub, "_service", lambda conn, tmp_path: _service(conn, tmp_path))


def _published(tmp_path: Path, *, with_smoke: bool):
    conn = db.connect(tmp_path / "origin.db")
    if with_smoke:
        service, result, _smoke = pub._published_with_native_smoke(conn, tmp_path)
    else:
        service, result = pub._published(conn, tmp_path)
    return conn, service, result


def _smoke(conn, tmp_path, service, *, passed=True, second=300, lose_observation=False,
           calls=None):
    sink = pub._service_sink(service, now_fn=pub._advancing_clock(start_second=second))
    seen: dict[str, object] = {}

    def recording(request):
        payload = sink(request)
        phase = "observation" if hasattr(request.evidence, "passed") else "claim"
        seen[phase] = payload
        if phase == "observation" and lose_observation:
            raise RuntimeError("synthetic: the observation acknowledgement was lost")
        return payload

    def smoke_fn(_ex5, _inputs):
        if calls is not None:
            calls.append(1)
        return SmokeReport(passed=passed, trades=5 if passed else 0)

    pub._native_smoke_run(conn, tmp_path, service=service, design_id=_DESIGN,
                          smoke_fn=smoke_fn, sink=recording)
    return seen


def _load(tmp_path: Path):
    return _durable(tmp_path).load


def _state(qualification, kind="smoke") -> str:
    return qualification.state_of(kind)


def _files(tmp_path: Path) -> list[str]:
    root = _root(tmp_path)
    return sorted(
        path.relative_to(root).as_posix()
        for directory in ("authority-objects", "authority-commits")
        if (root / directory).exists()
        for path in (root / directory).iterdir())


def _origin_rows(conn) -> dict[str, int]:
    return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("strategy_library_technical_evidence",
                          "strategy_library_native_smoke_receipts")}


def _refresh(service, now: str):
    return service.register_native_authorship(
        design_id=_DESIGN, campaign_id=_CAMPAIGN, candidate_id=_CANDIDATE, now_utc=now)


def _failing_commits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every durable COMMIT write fails (a full disk); intent creation still works."""
    real = authority_module._publish_commit

    def publish(store, name, data):
        if ".intent." not in name:
            raise OSError("synthetic: no space left on the durable store")
        return real(store, name, data)

    monkeypatch.setattr(authority_module, "_publish_commit", publish)


class _BrokenSigner:
    def sign(self, _data):
        raise OSError("synthetic signer outage")

    def verify(self, data, signature):
        return HmacEvidenceAuthority(_KEY).verify(data, signature)


def _drifted_static(monkeypatch: pytest.MonkeyPatch) -> None:
    """The static checker now refutes the retained bytes (checker drift)."""

    class Refuted:
        passed = False
        findings = ()

    monkeypatch.setattr(service_module, "run_static_checks", lambda *_a, **_k: Refuted())


# --------------------------------------------------------------------------
# the default stays untouched
# --------------------------------------------------------------------------


def test_without_an_authority_nothing_durable_is_written_or_reported(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "origin.db")
    _service_, result, smoke = pub._published_with_native_smoke(conn, tmp_path)
    payload = result.to_payload()
    assert "durable_authority" not in payload and "durable_authority_code" not in payload
    assert "durable_authority" not in smoke
    assert _files(tmp_path) == []


# --------------------------------------------------------------------------
# first publication and later native smoke phases
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("durable_fixtures")
class TestAutomaticRetention:
    def test_a_first_publication_is_retained_and_reads_like_the_origin(
        self, tmp_path: Path
    ) -> None:
        _conn, service, result = _published(tmp_path, with_smoke=True)
        payload = result.to_payload()
        assert payload["durable_authority"] == "retained"
        assert "durable_authority_code" not in payload
        view = _load(tmp_path)(result.version_id)
        assert view.qualification == service.qualification_for_version(result.version_id)
        assert _state(view.qualification) == "passed"

    @pytest.mark.parametrize("passed", [True, False])
    def test_a_later_native_smoke_is_retained_as_the_latest_reading(
        self, tmp_path: Path, passed: bool
    ) -> None:
        conn, service, result = _published(tmp_path, with_smoke=True)
        seen = _smoke(conn, tmp_path, service, passed=passed)
        assert seen["claim"]["status"] == "recorded"
        assert seen["claim"]["durable_authority"] == "retained"
        assert seen["observation"]["durable_authority"] == "retained"
        view = _load(tmp_path)(result.version_id)
        assert view.qualification == service.qualification_for_version(result.version_id)
        assert _state(view.qualification) == ("passed" if passed else "failed")

    def test_a_claim_whose_result_never_arrived_reads_unqualified_durably(
        self, tmp_path: Path
    ) -> None:
        conn, service, result = _published(tmp_path, with_smoke=True)
        version = result.version_id
        sink = pub._service_sink(service, now_fn=pub._advancing_clock(start_second=300))

        def claim_only(request):
            if hasattr(request.evidence, "passed"):
                raise RuntimeError("synthetic: the observation never reached storage")
            return sink(request)

        pub._native_smoke_run(conn, tmp_path, service=service, design_id=_DESIGN,
                              sink=claim_only)
        view = _load(tmp_path)(version)
        assert view.qualification == service.qualification_for_version(version)
        assert _state(view.qualification) == "unavailable"

    def test_a_replayed_publication_writes_nothing_durable(self, tmp_path: Path) -> None:
        _conn, service, result = _published(tmp_path, with_smoke=True)
        before = _files(tmp_path)

        replay = _refresh(service, pub._NOW)

        assert replay.to_payload()["durable_authority"] == "retained"
        assert _files(tmp_path) == before

    def test_a_pre_mint_smoke_reports_exactly_what_it_did_before(self, tmp_path: Path) -> None:
        conn = db.connect(tmp_path / "origin.db")
        _service_, _result, smoke = pub._published_with_native_smoke(conn, tmp_path)
        assert "durable_authority" not in smoke  # no version existed when it ran


# --------------------------------------------------------------------------
# E1: a smoke CLAIM on an exported version
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("durable_fixtures")
class TestPendingClaim:
    def test_a_failed_retain_after_the_claim_never_exposes_the_old_pass(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, result = _published(tmp_path, with_smoke=True)
        _failing_commits(monkeypatch)

        seen = _smoke(conn, tmp_path, service, passed=False)

        assert seen["claim"]["status"] == "recorded"  # the intent made it conservative
        assert seen["claim"]["durable_authority"] == "pending"
        assert seen["claim"]["durable_authority_code"] == "durable_update_pending"
        with pytest.raises(DurableVersionPendingError):
            _load(tmp_path)(result.version_id)

    def test_the_next_ordinary_call_recovers_the_pending_claim(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, result = _published(tmp_path, with_smoke=True)
        with monkeypatch.context() as faults:
            _failing_commits(faults)
            _smoke(conn, tmp_path, service, passed=False)

        retry = _refresh(service, pub._NOW)  # the normal publication retry path

        assert retry.to_payload()["durable_authority"] == "retained"
        view = _load(tmp_path)(result.version_id)
        assert view.qualification == service.qualification_for_version(result.version_id)
        assert _state(view.qualification) == "failed"

    def test_no_intent_means_no_claim_and_no_dispatch(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, _service_, result = _published(tmp_path, with_smoke=True)
        broken = _service(conn, tmp_path, _BrokenSigner())
        before_rows, before_files = _origin_rows(conn), _files(tmp_path)
        calls: list[int] = []

        with pytest.raises(SmokeEvidenceClaimError):
            _smoke(conn, tmp_path, broken, calls=calls)

        assert calls == []  # the run was not dispatched
        assert _origin_rows(conn) == before_rows and _files(tmp_path) == before_files
        assert _state(_load(tmp_path)(result.version_id).qualification) == "passed"

    def test_a_claim_whose_origin_write_never_happened_is_replayed_by_the_next_run(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, result = _published(tmp_path, with_smoke=True)
        before = _origin_rows(conn)["strategy_library_native_smoke_receipts"]
        with monkeypatch.context() as faults:
            real = service._publication.register_prepared_native_smoke_row

            def interrupted(row):
                raise OSError("synthetic interruption before the origin claim commit")

            faults.setattr(service._publication, "register_prepared_native_smoke_row",
                           interrupted)
            with pytest.raises(SmokeEvidenceClaimError):
                _smoke(conn, tmp_path, service)
            faults.setattr(service._publication, "register_prepared_native_smoke_row", real)
        assert _origin_rows(conn)["strategy_library_native_smoke_receipts"] == before
        with pytest.raises(DurableVersionPendingError):
            _load(tmp_path)(result.version_id)

        _smoke(conn, tmp_path, service, passed=True, second=600)

        # The stranded claim was replayed exactly from its signed intent, then the
        # new run's claim and observation followed: two claims and one observation.
        assert _origin_rows(conn)["strategy_library_native_smoke_receipts"] == before + 3
        view = _load(tmp_path)(result.version_id)
        assert view.qualification == service.qualification_for_version(result.version_id)
        assert _state(view.qualification) == "passed"


# --------------------------------------------------------------------------
# E2: a publication refresh that can lower qualification
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("durable_fixtures")
class TestPendingRefresh:
    def test_a_static_downgrade_is_retained(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _conn, service, result = _published(tmp_path, with_smoke=True)
        _drifted_static(monkeypatch)

        refreshed = _refresh(service, "2026-10-01T00:00:00Z")

        assert refreshed.to_payload()["durable_authority"] == "retained"
        view = _load(tmp_path)(result.version_id)
        assert _state(view.qualification, "static") == "failed"
        assert view.qualification == service.qualification_for_version(result.version_id)

    def test_a_downgrade_whose_retain_failed_keeps_reuse_blocked_until_retried(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _conn, service, result = _published(tmp_path, with_smoke=True)
        _drifted_static(monkeypatch)
        with monkeypatch.context() as faults:
            _failing_commits(faults)
            refreshed = _refresh(service, "2026-10-01T00:00:00Z")
        assert refreshed.to_payload()["durable_authority"] == "pending"
        with pytest.raises(DurableVersionPendingError):
            _load(tmp_path)(result.version_id)

        _refresh(service, "2026-10-02T00:00:00Z")

        view = _load(tmp_path)(result.version_id)
        assert _state(view.qualification, "static") == "failed"

    def test_no_intent_means_no_refresh_write(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, _service_, result = _published(tmp_path, with_smoke=True)
        _drifted_static(monkeypatch)
        before_rows, before_files = _origin_rows(conn), _files(tmp_path)

        with pytest.raises(DurableAuthorityError):
            _refresh(_service(conn, tmp_path, _BrokenSigner()), "2026-10-01T00:00:00Z")

        assert _origin_rows(conn) == before_rows and _files(tmp_path) == before_files
        assert _state(_load(tmp_path)(result.version_id).qualification, "static") == "passed"

    def test_a_refresh_whose_origin_write_never_happened_is_replayed_by_the_next_call(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, result = _published(tmp_path, with_smoke=True)
        _drifted_static(monkeypatch)
        before = _origin_rows(conn)["strategy_library_technical_evidence"]
        with monkeypatch.context() as faults:
            def interrupted(row):
                raise OSError("synthetic interruption before the refresh commit")

            faults.setattr(service._publication, "register_prepared_technical_evidence",
                           interrupted)
            with pytest.raises(OSError):
                _refresh(service, "2026-10-01T00:00:00Z")
        assert _origin_rows(conn)["strategy_library_technical_evidence"] == before
        with pytest.raises(DurableVersionPendingError):
            _load(tmp_path)(result.version_id)

        _refresh(service, "2026-10-02T00:00:00Z")

        view = _load(tmp_path)(result.version_id)
        assert view.pending_intents == ()
        assert view.qualification == service.qualification_for_version(result.version_id)


# --------------------------------------------------------------------------
# caller transactions
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("durable_fixtures")
class TestCallerTransactions:
    def test_an_open_transaction_defers_and_exports_nothing_uncommitted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, result = _published(tmp_path, with_smoke=True)
        _drifted_static(monkeypatch)
        before = _files(tmp_path)
        conn.execute("BEGIN")

        refreshed = _refresh(service, "2026-10-01T00:00:00Z")

        payload = refreshed.to_payload()
        assert payload["durable_authority"] == "pending"
        assert payload["durable_authority_code"] == "durable_retention_deferred"
        assert conn.in_transaction  # neither committed nor rolled back by the hook
        new = [name for name in _files(tmp_path) if name not in before]
        assert all(".intent." in name for name in new)  # only the hold, no export
        with pytest.raises(DurableVersionPendingError):
            _load(tmp_path)(result.version_id)
        conn.execute("ROLLBACK")


# --------------------------------------------------------------------------
# independent-verifier regression (T4b1b B1): the first-export race
# --------------------------------------------------------------------------


@pytest.mark.parametrize("operation", ["claim", "refresh"])
def test_a_concurrent_first_export_cannot_leave_an_old_pass_after_an_unretained_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """Another session exports the version (PASS) right after this one found it unexported.

    The qualification-lowering write must still be held, so a failed retain
    afterwards never leaves that concurrent export's PASS reusable.
    """
    conn = db.connect(tmp_path / "origin.db")
    _service_, result, _smoke = pub._published_with_native_smoke(conn, tmp_path)  # no export
    service = _service(conn, tmp_path)
    other_conn = db.connect(tmp_path / "origin.db")
    reader = _durable(tmp_path)
    original = service._exported
    exported: list[str] = []

    def unavailable(*_args, **_kwargs):
        raise OSError("synthetic durable-store outage after the concurrent first export")

    def interleaved(version_id):
        answer = original(version_id)
        if not exported:
            assert answer is False
            reader.retain(other_conn, version_id=version_id,
                          workspace_root=pub._workspace_root(tmp_path),
                          kernel_root=DEFAULT_KERNEL_ROOT)
            exported.append(version_id)
            monkeypatch.setattr(service.durable_authority, "retain", unavailable)
        return answer

    monkeypatch.setattr(service, "_exported", interleaved)
    try:
        if operation == "claim":
            pub._native_smoke_run(
                conn, tmp_path, service=service, design_id=_DESIGN,
                smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
                now_fn=pub._advancing_clock(start_second=800))
            kind = "smoke"
        else:
            _drifted_static(monkeypatch)
            _refresh(service, "2026-10-01T00:00:00Z")
            kind = "static"
        assert exported == [result.version_id]
        assert service.qualification_for_version(result.version_id).state_of(kind) == "failed"
        with pytest.raises(DurableVersionPendingError):
            reader.load(result.version_id)  # never the concurrent export's PASS
    finally:
        other_conn.close()
        conn.close()


@pytest.mark.usefixtures("durable_fixtures")
def test_an_unexported_version_that_cannot_be_exported_refuses_the_lowering_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no durable state and retention unavailable, nothing may lower it unheld."""
    conn = db.connect(tmp_path / "origin.db")
    with monkeypatch.context() as faults:
        _failing_commits(faults)  # the first publication cannot be exported
        _service_, result, _pre_mint = pub._published_with_native_smoke(conn, tmp_path)
    assert result.to_payload()["durable_authority"] == "unavailable"  # mint preserved
    service = _service(conn, tmp_path)
    _failing_commits(monkeypatch)
    _drifted_static(monkeypatch)
    before = _origin_rows(conn)

    with pytest.raises(DurableAuthorityError):
        _refresh(service, "2026-10-01T00:00:00Z")
    calls: list[int] = []
    with pytest.raises(SmokeEvidenceClaimError):
        _smoke(conn, tmp_path, service, calls=calls)

    assert calls == [] and _origin_rows(conn) == before
