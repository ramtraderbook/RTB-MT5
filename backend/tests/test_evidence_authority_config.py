from __future__ import annotations

import pytest

from rtb.storage.evidence import (
    ProfessionalEvidenceAuthorityConfigurationError,
    load_professional_evidence_authority,
)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "is not configured"),
        ("", "must be hexadecimal"),
        ("ab" * 31, "at least 256 bits"),
        ("a" * 65, "even number"),
        (("ab" * 31) + "zz", "must be hexadecimal"),
        (("ab" * 16) + " " + ("ab" * 16), "must be hexadecimal"),
        ("AB" * 32, "lowercase"),
    ],
)
def test_required_professional_authority_rejects_noncanonical_configuration(
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
    message: str,
) -> None:
    if value is None:
        monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    else:
        monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", value)

    with pytest.raises(ProfessionalEvidenceAuthorityConfigurationError, match=message):
        load_professional_evidence_authority(required=True)


def test_professional_authority_accepts_canonical_keys_of_at_least_256_bits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 33)

    authority = load_professional_evidence_authority(required=True)

    assert authority is not None
    payload = b"professional evidence"
    assert authority.verify(payload, authority.sign(payload))


def test_optional_professional_authority_remains_absent_when_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)

    assert load_professional_evidence_authority(required=False) is None
