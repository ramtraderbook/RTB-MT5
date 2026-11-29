"""Durable cache observes changes without exposing stale qualification."""

import time

import pytest

import rtb.strategy_library.authority as authority_module
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.strategy_library.authority import DurableAuthorityError, DurableVersionPendingError
from tests import test_strategy_library_authority as a
from tests import test_strategy_library_authority_pending as pending


def test_repeated_load_skips_signed_record_reads(tmp_path, monkeypatch):
    _conn, _service, version = a._committed(tmp_path)
    reads = []
    original = authority_module._open_envelope

    def counted(*args, **kwargs):
        reads.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(authority_module, "_open_envelope", counted)
    first = a._authority(tmp_path).load(version)
    assert reads
    reads.clear()
    assert a._authority(tmp_path).load(version) == first
    assert not reads


def test_new_commit_updates_qualification(tmp_path):
    conn, service, version = a._committed(tmp_path)
    assert a._state(a._authority(tmp_path).load(version)) == "passed"
    a._smoke(conn, tmp_path, service, passed=False)
    a._retain(tmp_path, conn, version)
    view = a._authority(tmp_path).load(version)
    assert view.sequence == 2 and a._state(view) == "failed"


def test_pending_intent_invalidates_pass(tmp_path):
    _conn, _service, version = a._committed(tmp_path)
    assert a._state(a._authority(tmp_path).load(version)) == "passed"
    pending._begin(tmp_path, version, "new", [pending._claim_row("new-run")])
    for _ in range(2):
        with pytest.raises(DurableVersionPendingError):
            a._authority(tmp_path).load(version)
    assert len(a._authority(tmp_path).load(version, allow_pending=True).pending_intents) == 1


def test_pending_inspection_is_never_cached(tmp_path, monkeypatch):
    _conn, _service, version = a._committed(tmp_path)
    pending._begin(tmp_path, version, "new", [pending._claim_row("new-run")])
    original = authority_module._open_envelope
    reads = []

    def counted(*args, **kwargs):
        reads.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(authority_module, "_open_envelope", counted)
    assert a._authority(tmp_path).load(version, allow_pending=True).pending_intents
    reads.clear()
    assert a._authority(tmp_path).load(version, allow_pending=True).pending_intents
    assert reads


def test_tampered_record_invalidates_pass(tmp_path):
    _conn, _service, version = a._committed(tmp_path)
    a._authority(tmp_path).load(version)
    target = a._head_file(tmp_path)
    target.write_bytes(target.read_bytes() + b"x")
    with pytest.raises(DurableAuthorityError):
        a._authority(tmp_path).load(version)


def test_failed_load_is_not_cached(tmp_path):
    _conn, _service, version = a._committed(tmp_path)
    target = a._head_file(tmp_path)
    original = target.read_bytes()
    target.write_bytes(original + b"x")
    with pytest.raises(DurableAuthorityError):
        a._authority(tmp_path).load(version)
    target.write_bytes(original)
    assert a._state(a._authority(tmp_path).load(version)) == "passed"


def test_new_head_invalidates(tmp_path):
    _conn, _service, version = a._committed(tmp_path)
    a._authority(tmp_path).load(version)
    head = a._head_file(tmp_path)
    extra = head.with_name(f"{version}.head.00000002.json")
    extra.write_bytes(head.read_bytes())
    with pytest.raises(DurableAuthorityError):
        a._authority(tmp_path).load(version)


def test_changed_signer_does_not_reuse(tmp_path):
    _conn, _service, version = a._committed(tmp_path)
    a._authority(tmp_path).load(version)
    with pytest.raises(DurableAuthorityError):
        a._authority(tmp_path, HmacEvidenceAuthority(b"x" * 40)).load(version)


def test_changed_during_load_is_not_cached(tmp_path, monkeypatch):
    _conn, _service, version = a._committed(tmp_path)
    original = authority_module._decode
    target = a._head_file(tmp_path)
    content = target.read_bytes()
    calls = []

    def change(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(1)
        if len(calls) == 1:
            target.write_bytes(content + b"x")
        return result

    monkeypatch.setattr(authority_module, "_decode", change)
    a._authority(tmp_path).load(version)
    with pytest.raises(DurableAuthorityError):
        a._authority(tmp_path).load(version)


def test_cached_result_is_defensively_copied(tmp_path):
    _conn, _service, version = a._committed(tmp_path)
    first = a._authority(tmp_path).load(version)
    original = dict(first.provenance_document)
    first.provenance_document.clear()
    assert a._authority(tmp_path).load(version).provenance_document == original


def test_synthetic_cold_and_warm_timing(tmp_path):
    _conn, _service, version = a._committed(tmp_path)
    started = time.perf_counter()
    first = a._authority(tmp_path).load(version)
    cold = time.perf_counter() - started
    started = time.perf_counter()
    second = a._authority(tmp_path).load(version)
    warm = time.perf_counter() - started
    assert first == second
    print(f"synthetic single version: cold={cold:.6f}s warm={warm:.6f}s")


def test_head_read_permission_revocation_refuses_warm_pass(tmp_path):
    win32security = pytest.importorskip("win32security")
    import ntsecuritycon
    import win32api
    import win32con

    conn, _, version = a._committed(tmp_path)
    loader = a._authority(tmp_path)
    target = a._head_file(tmp_path)
    flags = win32security.DACL_SECURITY_INFORMATION

    def set_dacl(dacl):
        win32security.SetNamedSecurityInfo(
            str(target), win32security.SE_FILE_OBJECT, flags, None, None, dacl, None
        )

    try:
        assert a._state(loader.load(version)) == "passed"
        old = win32security.GetNamedSecurityInfo(
            str(target), win32security.SE_FILE_OBJECT, flags
        ).GetSecurityDescriptorDacl()
        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(), win32con.TOKEN_QUERY
        )
        sid, _ = win32security.GetTokenInformation(token, win32security.TokenUser)
        denied = win32security.ACL()
        denied.AddAccessDeniedAce(
            win32security.ACL_REVISION_DS, ntsecuritycon.FILE_READ_DATA, sid
        )
        denied.AddAccessAllowedAce(
            win32security.ACL_REVISION_DS, ntsecuritycon.FILE_ALL_ACCESS, sid
        )
        set_dacl(denied)
        try:
            target.stat()
            with pytest.raises(PermissionError):
                target.read_bytes()
            with pytest.raises(DurableAuthorityError, match="head record 1 cannot be read"):
                loader.load(version)
        finally:
            set_dacl(old)
    finally:
        conn.close()
