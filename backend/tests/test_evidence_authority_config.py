from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from rtb.storage import evidence
from rtb.storage.evidence import (
    HmacEvidenceAuthority,
    ProfessionalEvidenceAuthorityConfigurationError,
    load_professional_evidence_authority,
)


@pytest.fixture
def local_authority_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(evidence, "_protect_local_authority", lambda key: key)
    monkeypatch.setattr(evidence, "_unprotect_local_authority", lambda key: key)
    return tmp_path / "RTB-MT5" / "professional-evidence-authority-v1.json"


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("", "must be hexadecimal"),
        ("ab" * 31, "at least 256 bits"),
        ("a" * 65, "even number"),
        (("ab" * 31) + "zz", "must be hexadecimal"),
        (("ab" * 16) + " " + ("ab" * 16), "must be hexadecimal"),
        ("AB" * 32, "lowercase"),
    ],
)
def test_configured_external_authority_rejects_noncanonical_values(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    message: str,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", value)

    with pytest.raises(ProfessionalEvidenceAuthorityConfigurationError, match=message):
        load_professional_evidence_authority(required=True)


def test_required_authority_creates_dpapi_protected_local_store(
    local_authority_store: Path,
) -> None:
    authority = load_professional_evidence_authority(required=True)

    assert authority is not None
    assert local_authority_store.is_file()
    assert '"version":1' in local_authority_store.read_text(encoding="utf-8")
    payload = b"professional evidence"
    assert authority.verify(payload, authority.sign(payload))


def test_local_authority_reloads_the_same_signer(local_authority_store: Path) -> None:
    first = load_professional_evidence_authority(required=True)
    assert first is not None
    signature = first.sign(b"preserved evidence")

    second = load_professional_evidence_authority(required=True)

    assert second is not None
    assert second.verify(b"preserved evidence", signature)


def test_existing_corrupt_local_authority_fails_closed(
    local_authority_store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local_authority_store.parent.mkdir(parents=True)
    local_authority_store.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)

    with pytest.raises(
        ProfessionalEvidenceAuthorityConfigurationError, match="corrupt or unreadable"
    ):
        load_professional_evidence_authority(required=True)


def test_external_authority_is_the_primary_signer(
    local_authority_store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = load_professional_evidence_authority(required=True)
    assert local is not None
    local_signature = local.sign(b"history")
    external_key = bytes.fromhex("cd" * 32)
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", external_key.hex())

    authority = load_professional_evidence_authority(required=True)

    assert authority is not None
    payload = b"new evidence"
    assert authority.sign(payload) == HmacEvidenceAuthority(external_key).sign(payload)
    assert authority.verify(b"history", local_signature)


def test_mixed_authority_verifies_external_and_local_history(
    local_authority_store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = load_professional_evidence_authority(required=True)
    assert local is not None
    local_signature = local.sign(b"local history")
    external_key = bytes.fromhex("ef" * 32)
    external = HmacEvidenceAuthority(external_key)
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", external_key.hex())

    mixed = load_professional_evidence_authority(required=True)

    assert mixed is not None
    assert mixed.verify(b"local history", local_signature)
    assert mixed.verify(b"external history", external.sign(b"external history"))


def test_concurrent_first_creation_converges_on_one_authority(
    local_authority_store: Path,
) -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        authorities = list(
            pool.map(lambda _: load_professional_evidence_authority(required=True), range(8))
        )

    payload = b"one durable authority"
    signatures = {authority.sign(payload) for authority in authorities if authority is not None}
    assert len(signatures) == 1
    assert local_authority_store.is_file()


def test_optional_authority_does_not_create_local_state(
    local_authority_store: Path,
) -> None:
    assert load_professional_evidence_authority(required=False) is None
    assert not local_authority_store.exists()


def test_optional_authority_loads_existing_local_state(
    local_authority_store: Path,
) -> None:
    required = load_professional_evidence_authority(required=True)
    assert required is not None
    signature = required.sign(b"existing local evidence")

    optional = load_professional_evidence_authority(required=False)

    assert optional is not None
    assert optional.verify(b"existing local evidence", signature)


def test_external_authority_does_not_create_local_state(
    local_authority_store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 33)

    authority = load_professional_evidence_authority(required=True)

    assert authority is not None
    assert not local_authority_store.exists()
