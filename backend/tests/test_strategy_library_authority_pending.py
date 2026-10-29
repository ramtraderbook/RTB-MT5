"""Signed pending intents on the durable library authority (T4b1a).

User decision "vamos con B": before an origin write that may lower an exported
version's qualification -- a native smoke CLAIM, or a publication refresh -- a
signed durable intent is recorded. While it is unresolved, `load()` fails closed
instead of presenting the superseded PASS. Only a retained snapshot containing
the exact origin rows the intent names resolves it.

Every origin, workspace, key and library root here is SYNTHETIC and lives under
pytest's temporary directory; nothing real is read, created or deleted.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import rtb.strategy_library.authority as authority_module
from rtb.flow.deps import SmokeReport
from rtb.storage.evidence import HmacEvidenceAuthority, _CompositeEvidenceAuthority
from rtb.strategy_library.authority import (
    DurableAuthorityError,
    DurableVersionPendingError,
    RequiredOriginRow,
)
from rtb.strategy_library.service import SmokeEvidenceClaim
from tests import test_strategy_library_authority as a
from tests import test_strategy_library_publication as pub

_DESIGN = "design-lib-pub-01"


def _claim_row(run_identity: str) -> RequiredOriginRow:
    return RequiredOriginRow(
        table="native_smoke_receipts", match={"run_identity": run_identity, "phase": "claimed"}
    )


def _begin(tmp_path: Path, version_id: str, key: str, required, *, signer=None,
           purpose: str = "native_smoke_claim"):
    return a._authority(tmp_path, signer).begin_intent(
        version_id=version_id, intent_key=key, purpose=purpose, required=tuple(required))


def _run_with_intent(conn, tmp_path, service, version_id, *, passed: bool = True,
                     lose_observation: bool = False, second: int = 300, key: str = "claim"):
    """A native smoke run whose CLAIM is preceded by its signed durable intent."""
    sink = pub._service_sink(service, now_fn=pub._advancing_clock(start_second=second))
    captured: dict[str, str] = {}

    def ordered(request):
        if isinstance(request.evidence, SmokeEvidenceClaim):
            _begin(tmp_path, version_id, f"{key}-{request.run_identity}",
                   [_claim_row(request.run_identity)])
            captured["run_identity"] = request.run_identity
        elif lose_observation:
            raise RuntimeError("synthetic: the observation never reached storage")
        return sink(request)

    def smoke_fn(_ex5, _inputs):
        return SmokeReport(passed=passed, trades=5 if passed else 0)

    pub._native_smoke_run(conn, tmp_path, service=service, design_id=_DESIGN,
                          smoke_fn=smoke_fn, sink=ordered)
    return captured["run_identity"]


def _intent_files(tmp_path: Path) -> list[Path]:
    return sorted((a._library_root(tmp_path) / "authority-commits").glob("*.intent.*.json"))


# --------------------------------------------------------------------------
# a pending CLAIM never exposes the superseded PASS
# --------------------------------------------------------------------------


class TestPendingClaim:
    def test_a_claim_without_its_retain_fails_closed_instead_of_the_old_pass(
        self, tmp_path: Path
    ) -> None:
        conn, service, version_id = a._committed(tmp_path)  # durable PASS
        _run_with_intent(conn, tmp_path, service, version_id, lose_observation=True)
        assert a._state(service.qualification_for_version(version_id)) != "passed"

        with pytest.raises(DurableVersionPendingError):
            a._authority(tmp_path).load(version_id)
        inspected = a._authority(tmp_path).load(version_id, allow_pending=True)
        assert len(inspected.pending_intents) == 1
        assert inspected.pending_intents[0].purpose == "native_smoke_claim"

    def test_retaining_the_claim_resolves_it_and_reads_exactly_like_the_origin(
        self, tmp_path: Path
    ) -> None:
        conn, service, version_id = a._committed(tmp_path)
        _run_with_intent(conn, tmp_path, service, version_id, lose_observation=True)

        a._retain(tmp_path, conn, version_id)

        view = a._authority(tmp_path).load(version_id)
        assert view.pending_intents == ()
        # Same rows, same readers: the unsettled claim reads `unavailable` in both.
        assert view.qualification == service.qualification_for_version(version_id)
        assert a._state(view) == "unavailable" and view.qualification.qualified is False

    def test_a_retained_observation_pass_is_the_latest_qualification(
        self, tmp_path: Path
    ) -> None:
        conn, service, version_id = a._committed(tmp_path)
        _run_with_intent(conn, tmp_path, service, version_id, passed=True)

        a._retain(tmp_path, conn, version_id)

        view = a._authority(tmp_path).load(version_id)
        assert view.qualification == service.qualification_for_version(version_id)
        assert a._state(view) == "passed"

    def test_a_retained_observation_fail_stays_unqualified(self, tmp_path: Path) -> None:
        conn, service, version_id = a._committed(tmp_path)
        _run_with_intent(conn, tmp_path, service, version_id, passed=False)

        a._retain(tmp_path, conn, version_id)

        view = a._authority(tmp_path).load(version_id)
        assert view.qualification == service.qualification_for_version(version_id)
        assert a._state(view) == "failed" and view.qualification.qualified is False


# --------------------------------------------------------------------------
# only the exact evidenced origin update resolves an intent
# --------------------------------------------------------------------------


class TestExactResolution:
    def test_a_retain_without_the_named_rows_does_not_resolve(self, tmp_path: Path) -> None:
        conn, _service, version_id = a._committed(tmp_path)
        _begin(tmp_path, version_id, "claim-r1", [_claim_row("run-never-written")])
        before = a._stored(tmp_path)

        assert a._retain(tmp_path, conn, version_id).created is False  # nothing new in origin

        assert a._stored(tmp_path) == before
        with pytest.raises(DurableVersionPendingError):
            a._authority(tmp_path).load(version_id)

    def test_another_runs_rows_cannot_resolve_an_unrelated_intent(self, tmp_path: Path) -> None:
        conn, service, version_id = a._committed(tmp_path)
        _begin(tmp_path, version_id, "claim-lost", [_claim_row("run-lost")])
        _run_with_intent(conn, tmp_path, service, version_id, passed=True, key="other")

        a._retain(tmp_path, conn, version_id)

        inspected = a._authority(tmp_path).load(version_id, allow_pending=True)
        assert [i.intent_key for i in inspected.pending_intents] == ["claim-lost"]
        with pytest.raises(DurableVersionPendingError):
            a._authority(tmp_path).load(version_id)

    def test_concurrent_intents_resolve_independently(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, version_id = a._committed(tmp_path)
        first = _run_with_intent(conn, tmp_path, service, version_id, passed=True, key="one")
        second = _run_with_intent(conn, tmp_path, service, version_id, passed=False,
                                  second=500, key="two")
        stale = authority_module._origin_rows(conn, version_id)
        claims = stale["native_smoke_receipts"]
        columns = authority_module._columns(authority_module._SMOKE_RECEIPT_COLUMNS)
        index = columns.index("run_identity")
        # A retain that captured rows only up to the first run's observation.
        cut = max(i for i, row in enumerate(claims) if row[index] == first) + 1
        partial = dict(stale, native_smoke_receipts=claims[:cut])
        with monkeypatch.context() as patched:
            patched.setattr(authority_module, "_origin_rows", lambda *_a, **_k: partial)
            a._retain(tmp_path, conn, version_id)
        pending = a._authority(tmp_path).load(version_id, allow_pending=True).pending_intents
        assert [i.intent_key for i in pending] == [f"two-{second}"]

        a._retain(tmp_path, conn, version_id)

        view = a._authority(tmp_path).load(version_id)
        assert a._state(view) == "failed"

    def test_a_stale_exporter_cannot_resolve_an_intent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, version_id = a._committed(tmp_path)
        stale = authority_module._origin_rows(conn, version_id)
        _run_with_intent(conn, tmp_path, service, version_id, lose_observation=True)
        before = a._stored(tmp_path)
        monkeypatch.setattr(authority_module, "_origin_rows", lambda *_a, **_k: stale)

        assert a._retain(tmp_path, conn, version_id).created is False

        assert a._stored(tmp_path) == before
        with pytest.raises(DurableVersionPendingError):
            a._authority(tmp_path).load(version_id)

    def test_a_row_already_committed_before_the_intent_cannot_resolve_it(
        self, tmp_path: Path
    ) -> None:
        conn, _service, version_id = a._committed(tmp_path)
        first_claim = conn.execute(
            "SELECT run_identity FROM strategy_library_native_smoke_receipts "
            "WHERE phase = 'claimed' ORDER BY id LIMIT 1").fetchone()[0]
        _begin(tmp_path, version_id, "old-claim", [_claim_row(first_claim)])

        a._retain(tmp_path, conn, version_id)

        with pytest.raises(DurableVersionPendingError):
            a._authority(tmp_path).load(version_id)


# --------------------------------------------------------------------------
# a publication refresh of an existing version (E2-B)
# --------------------------------------------------------------------------


class TestPendingRefresh:
    def test_a_refresh_is_pending_until_its_rows_are_retained(self, tmp_path: Path) -> None:
        conn, service, version_id = a._committed(tmp_path)
        stamp = "2026-10-01T00:00:00Z"
        _begin(tmp_path, version_id, "refresh-1", [RequiredOriginRow(
            table="technical_evidence",
            match={"version_id": version_id, "check_kind": "static", "recorded_at_utc": stamp},
        )], purpose="publication_refresh")
        service.register_native_authorship(
            design_id=_DESIGN, campaign_id="camp_lib_pub", candidate_id="cand-lib-pub-01",
            now_utc=stamp)
        with pytest.raises(DurableVersionPendingError):
            a._authority(tmp_path).load(version_id)

        a._retain(tmp_path, conn, version_id)

        view = a._authority(tmp_path).load(version_id)
        assert view.qualification == service.qualification_for_version(version_id)


# --------------------------------------------------------------------------
# authenticated intents: refusals leave every byte unchanged
# --------------------------------------------------------------------------


class TestAuthenticatedIntents:
    def _one(self, tmp_path: Path) -> tuple[str, Path]:
        _conn, _service, version_id = a._committed(tmp_path)
        _begin(tmp_path, version_id, "claim-x", [_claim_row("run-x")])
        (intent,) = _intent_files(tmp_path)
        return version_id, intent

    def test_a_tampered_intent_refuses(self, tmp_path: Path) -> None:
        version_id, intent = self._one(tmp_path)
        data = intent.read_bytes()
        intent.write_bytes(data.replace(b"run-x", b"run-y", 1))
        before = a._stored(tmp_path)
        with pytest.raises(DurableAuthorityError) as caught:
            a._authority(tmp_path).load(version_id, allow_pending=True)
        assert not isinstance(caught.value, DurableVersionPendingError)
        assert a._stored(tmp_path) == before

    @pytest.mark.parametrize("change", ["version_id", "foreign_signer", "renamed", "base"])
    def test_a_forged_or_rebound_intent_refuses(self, tmp_path: Path, change: str) -> None:
        version_id, intent = self._one(tmp_path)
        payload = json.loads(intent.read_bytes())["payload"]
        signer = a._signer()
        target = intent
        if change == "version_id":
            payload["version_id"] = "v-other"
        elif change == "foreign_signer":
            signer = HmacEvidenceAuthority(b"f" * 40)
        elif change == "base":
            payload["base_commit_sha256"] = "0" * 64
        data = authority_module._envelope(payload, signer)
        if change == "renamed":
            target = intent.with_name(f"{version_id}.intent.{'1' * 64}.json")
            intent.rename(target)
        else:
            intent.write_bytes(data)
        before = a._stored(tmp_path)
        with pytest.raises(DurableAuthorityError) as caught:
            a._authority(tmp_path).load(version_id, allow_pending=True)
        assert not isinstance(caught.value, DurableVersionPendingError)
        assert a._stored(tmp_path) == before

    def test_an_identical_intent_is_a_replay_even_after_a_signer_rotation(
        self, tmp_path: Path
    ) -> None:
        version_id, intent = self._one(tmp_path)
        before = a._stored(tmp_path)
        assert _begin(tmp_path, version_id, "claim-x", [_claim_row("run-x")]).created is False
        new = HmacEvidenceAuthority(b"n" * 32)
        rotating = _CompositeEvidenceAuthority(new, (new, a._signer()))
        assert _begin(tmp_path, version_id, "claim-x", [_claim_row("run-x")],
                      signer=rotating).created is False
        assert a._stored(tmp_path) == before

    def test_an_intent_survives_restart_until_its_rows_exist(self, tmp_path: Path) -> None:
        version_id, _intent = self._one(tmp_path)
        for _attempt in range(2):  # fresh authority objects: nothing lives in memory
            with pytest.raises(DurableVersionPendingError):
                a._authority(tmp_path).load(version_id)


class TestBeginRefusals:
    @pytest.mark.parametrize("bad", ["purpose", "empty", "table", "column", "id", "value"])
    def test_a_malformed_intent_is_refused_before_any_write(
        self, tmp_path: Path, bad: str
    ) -> None:
        _conn, _service, version_id = a._committed(tmp_path)
        before = a._stored(tmp_path)
        purpose = "relabel" if bad == "purpose" else "native_smoke_claim"
        required = {
            "empty": [],
            "table": [RequiredOriginRow(table="campaigns", match={"id": 1})],
            "column": [RequiredOriginRow(table="native_smoke_receipts",
                                         match={"no_such_column": "x"})],
            "id": [RequiredOriginRow(table="native_smoke_receipts", match={"id": 7})],
            "value": [RequiredOriginRow(table="native_smoke_receipts",
                                        match={"run_identity": 1.5})],
        }.get(bad, [_claim_row("run-z")])
        with pytest.raises(DurableAuthorityError):
            _begin(tmp_path, version_id, "k", required, purpose=purpose)
        assert a._stored(tmp_path) == before

    def test_a_version_without_durable_state_cannot_take_an_intent(self, tmp_path: Path) -> None:
        _conn, _service, version_id = a._origin(tmp_path, with_smoke=True)
        with pytest.raises(DurableAuthorityError):
            _begin(tmp_path, version_id, "k", [_claim_row("run-z")])
        assert a._stored(tmp_path) == {}

    def test_a_missing_signer_refuses_before_any_write(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _conn, _service, version_id = a._committed(tmp_path)
        before = a._stored(tmp_path)
        monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                            lambda **_kwargs: None)
        with pytest.raises(DurableAuthorityError):
            authority_module.DurableVersionAuthority(a._library_root(tmp_path)).begin_intent(
                version_id=version_id, intent_key="k", purpose="native_smoke_claim",
                required=(_claim_row("run-z"),))
        assert a._stored(tmp_path) == before

    def test_a_failing_signer_is_wrapped_and_writes_nothing(self, tmp_path: Path) -> None:
        _conn, _service, version_id = a._committed(tmp_path)
        before = a._stored(tmp_path)

        class Broken:
            def sign(self, _data):
                raise OSError("synthetic signer outage")

            def verify(self, data, signature):
                return a._signer().verify(data, signature)

        with pytest.raises(DurableAuthorityError) as caught:
            _begin(tmp_path, version_id, "k", [_claim_row("run-z")], signer=Broken())
        assert isinstance(caught.value.__cause__, OSError)
        assert a._stored(tmp_path) == before


def test_a_version_without_intents_loads_as_before(tmp_path: Path) -> None:
    conn, service, version_id = a._committed(tmp_path)
    view = a._authority(tmp_path).load(version_id)
    assert view.pending_intents == ()
    assert view.qualification == service.qualification_for_version(version_id)


def test_an_interrupted_begin_leaves_no_intent_and_the_old_state_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn, service, version_id = a._committed(tmp_path)
    before = a._stored(tmp_path)

    def interrupted(*_args, **_kwargs):
        raise OSError("synthetic interruption while publishing the intent")

    monkeypatch.setattr(authority_module, "_publish_commit", interrupted)
    with pytest.raises(DurableAuthorityError) as caught:
        _begin(tmp_path, version_id, "claim-i", [_claim_row("run-i")])

    assert isinstance(caught.value.__cause__, OSError)
    assert a._stored(tmp_path) == before and _intent_files(tmp_path) == []
    # No intent was established, so the caller must not proceed to the origin write.
    assert a._authority(tmp_path).load(version_id).qualification == (
        service.qualification_for_version(version_id))


# --------------------------------------------------------------------------
# independent-verifier regressions (T4b1a B1-B3)
# --------------------------------------------------------------------------


def _tree(root: Path) -> dict[str, str]:
    # SQLite SHM lock bytes change on any read; data and WAL stay covered.
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file() and not path.name.endswith("-shm")
    }


def test_replaying_a_begin_after_a_newer_commit_writes_nothing(tmp_path: Path) -> None:
    conn, service, version_id = a._committed(tmp_path)
    run = _run_with_intent(conn, tmp_path, service, version_id, key="once")
    a._retain(tmp_path, conn, version_id)
    before = _tree(tmp_path)

    replay = _begin(tmp_path, version_id, f"once-{run}", [_claim_row(run)])

    assert replay.created is False and replay.base_sequence == 1
    assert _tree(tmp_path) == before
    assert a._authority(tmp_path).load(version_id).pending_intents == ()


def test_the_same_key_with_other_rows_is_refused_without_writing(tmp_path: Path) -> None:
    _conn, _service, version_id = a._committed(tmp_path)
    _begin(tmp_path, version_id, "claim-k", [_claim_row("run-k")])
    before = _tree(tmp_path)

    with pytest.raises(DurableAuthorityError):
        _begin(tmp_path, version_id, "claim-k", [_claim_row("run-other")])

    assert _tree(tmp_path) == before


def test_a_corrupt_existing_intent_refuses_before_a_new_intent_is_written(
    tmp_path: Path
) -> None:
    _conn, _service, version_id = a._committed(tmp_path)
    _begin(tmp_path, version_id, "first", [_claim_row("first-run")])
    (intent,) = _intent_files(tmp_path)
    intent.write_bytes(intent.read_bytes().replace(b"first-run", b"other-run"))
    before = _tree(tmp_path)

    with pytest.raises(DurableAuthorityError):
        _begin(tmp_path, version_id, "second", [_claim_row("second-run")])

    assert _tree(tmp_path) == before


def test_a_begin_tolerates_a_concurrent_newer_commit_and_intent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn, service, version_id = a._committed(tmp_path)
    real = authority_module._publish_commit

    def interleave(store, name, data):
        if json.loads(data)["payload"].get("intent_key") == "older":
            with monkeypatch.context() as local:
                local.setattr(authority_module, "_publish_commit", real)
                a._smoke(conn, tmp_path, service, passed=False)
                a._retain(tmp_path, conn, version_id)
                _begin(tmp_path, version_id, "newer", [_claim_row("newer-run")])
        return real(store, name, data)

    monkeypatch.setattr(authority_module, "_publish_commit", interleave)

    older = _begin(tmp_path, version_id, "older", [_claim_row("older-run")])

    assert older.created and older.base_sequence == 1
    view = a._authority(tmp_path).load(version_id, allow_pending=True)
    assert {i.intent_key for i in view.pending_intents} == {"older", "newer"}


def test_a_cleanup_failure_after_the_intent_exists_reports_it_honestly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exclusive link succeeded, then the private temporary could not be removed.

    The intent is complete and authenticated, so the refusal must not claim that
    none exists (it is write-once and is never removed); the caller must not
    proceed in this call, and the same key again is the replay that confirms it.
    """
    import rtb.storage.strategy_library as storage

    _conn, _service, version_id = a._committed(tmp_path)
    real_unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path.parent.name == "authority-commits" and path.name.startswith("."):
            raise PermissionError("synthetic Windows temporary-file sharing violation")
        return real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", locked)
        patch.setattr(storage, "_CLEANUP_BACKOFF_SECONDS", 0)
        with pytest.raises(DurableAuthorityError) as caught:
            _begin(tmp_path, version_id, "cleanup", [_claim_row("run")])

    message = str(caught.value)
    assert "no intent was established" not in message
    assert "was established" in message and "same intent key" in message
    assert len(_intent_files(tmp_path)) == 1
    replay = _begin(tmp_path, version_id, "cleanup", [_claim_row("run")])
    assert replay.created is False and replay.intent_key == "cleanup"
    with pytest.raises(DurableVersionPendingError):
        a._authority(tmp_path).load(version_id)
