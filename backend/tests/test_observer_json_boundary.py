"""The observer's double rendering parses exactly and adjacent values still refuse.

odd/tasks/attestation-double-roundtrip.md S3/S4: every token StringFormat("%.17g")
can emit must parse back through the real journal reader, match its exact
authority, and the next representable double must be refused without touching
the journal.
"""

from __future__ import annotations

import hashlib
import json
import math

import pytest

from rtb.tester.attestation import IndependentRunObserver, TickAttestationError
from rtb.tester.receipt import EffectiveRunInputs


@pytest.mark.parametrize(
    "token",
    [
        "1e-10",
        "-3.0000000001",
        "-0",
        "50",
        "1e+20",
        "0.00012345678901234567",
        "4.9406564584124654e-324",
        "1.7976931348623157e+308",
    ],
)
def test_observer_json_roundtrip_and_adjacent_refusal(tmp_path, token):
    value = float(token)
    common = dict(
        attempt_id="probe",
        reservation_sha256="a" * 64,
        domain="rtb.tester.attestation",
        schema_version=2,
    )
    start = dict(common, event="START", actual=dict(inputs=dict(X="TOKEN"), period=16385))
    end = dict(common, event="END", count=0, digest="b" * 64, observations=[])
    path = tmp_path / "journal.log"
    path.write_text(
        "RTB_ATTEST|"
        + json.dumps(start).replace('"TOKEN"', token)
        + chr(10)
        + "RTB_ATTEST|"
        + json.dumps(end),
        encoding="utf-8",
    )
    before = hashlib.sha256(path.read_bytes()).digest()
    observer = IndependentRunObserver(path, None, "EURUSD", -1, "a" * 64, "probe", 4, ())
    parsed, _ = observer.observed_payloads()
    adjacent = math.nextafter(value, 0.0 if value else 1.0)
    for expected, reject in [(value, False), (adjacent, True)]:
        observer.expected_inputs = EffectiveRunInputs(
            "H1",
            json.dumps(dict(X=expected)),
            "2025-01-01T00:00:00Z",
            "2025-01-02T00:00:00Z",
        )
        if reject:
            with pytest.raises(TickAttestationError) as error:
                observer._verify_actual(parsed)
            assert str(error.value) == "observed parameters or period differ from authority"
        else:
            observer._verify_actual(parsed)
        assert hashlib.sha256(path.read_bytes()).digest() == before
