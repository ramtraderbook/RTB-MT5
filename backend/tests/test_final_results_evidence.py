from __future__ import annotations

# ruff: noqa: E501
import json
import subprocess
import sys

from rtb.storage.final_results_report import _attempt_parameters


def test_attempt_parameters_only_expose_valid_canonical_requested_json() -> None:
    assert _attempt_parameters({"identity": {"parameters": {"period": 999}}})["available"] is False
    assert _attempt_parameters({"identity": {"requested_parameters_json": "not-json"}})["available"] is False
    assert _attempt_parameters({"identity": {"requested_parameters_json": "[1]"}})["available"] is False
    assert _attempt_parameters({
        "identity": {"requested_parameters_json": json.dumps({"period": 20})}
    }) == {
        "available": True,
        "values": {"period": 20},
        "source": "canonical_requested_parameters",
    }


def test_receipt_row_hash_and_canonical_identity_must_match() -> None:
    from rtb.storage.final_results_evidence import authenticate_receipt_row

    class Snapshot:
        canonical_sha256 = "a" * 64
        reservation_identity_json = (
            '{"requested_parameters_json":"{}","requested_window_from_utc":"a",'
            '"requested_window_to_utc":"b","requested_profile_sha256":"' + "b" * 64
            + '","requested_period":"H1","model":4}'
        )

    identity = {
        "candidate_id": "candidate-1", "campaign_id": "campaign-1",
        "code_sha256": "c" * 64, "design_sha256": "d" * 64,
        "campaign_profile_sha256": "e" * 64, "causal_authority_sha256": "f" * 64,
        "generation_attempt_id": "generation-1", "generation_seed_sha256": "1" * 64,
        "attestation_plan_sha256": "2" * 64, "terminal_id": "research-1",
        "terminal_build": 5000, "dataset_sha256": "3" * 64, "attempt_nonce": "nonce-1",
        "requested_parameters_json": "{}", "requested_window_from_utc": "a",
        "requested_window_to_utc": "b", "requested_profile_sha256": "b" * 64,
        "requested_period": "H1", "model": 4,
    }
    Snapshot.reservation_identity_json = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    assert authenticate_receipt_row(Snapshot(), "a" * 64, identity)["available"] is True
    assert authenticate_receipt_row(Snapshot(), "c" * 64, identity)["available"] is False
    for field, value in {
        "candidate_id": "candidate-2", "campaign_id": "campaign-2",
        "code_sha256": "0" * 64, "generation_attempt_id": "generation-2",
        "causal_authority_sha256": "4" * 64,
    }.items():
        assert authenticate_receipt_row(Snapshot(), "a" * 64, {**identity, field: value})["available"] is False


def test_storage_final_results_projection_does_not_import_tester() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import rtb.storage.final_results_report; "
                "assert not any(name == 'rtb.tester' or name.startswith('rtb.tester.') "
                "for name in sys.modules)"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_exact_persisted_bytes_require_matching_sha256() -> None:
    from rtb.storage.final_results_evidence import exact_sha256_matches

    assert exact_sha256_matches('{"a":1}', "015abd7f5cc57a2dd94b7590f04ad808"
        "4273905efb2b0f3f3f1b4a0f7f4f3f5f") is False
    import hashlib

    payload = '{"a":1}'
    assert exact_sha256_matches(payload, hashlib.sha256(payload.encode()).hexdigest()) is True
