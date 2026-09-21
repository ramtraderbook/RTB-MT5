"""Storage-safe evidence classifications for final-results projections."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from rtb.oos_metrics import raw_backtest_metrics_json
from rtb.storage.evidence import (
    ProfessionalEvidenceAuthorityConfigurationError,
    load_professional_evidence_authority,
)

_FINAL_OOS_BINDING_FIELDS = (
    "attempt_id",
    "backtest_id",
    "campaign_id",
    "candidate_id",
    "metrics_sha256",
    "oos_result_id",
    "outcome_sha256",
    "receipt_sha256",
    "report_sha256",
    "run_hash",
)

_CANONICAL_REQUESTED = frozenset({
    "requested_parameters_json",
    "requested_window_from_utc",
    "requested_window_to_utc",
    "requested_profile_sha256",
    "requested_period",
})


def authenticate_final_oos_binding(binding: object) -> dict[str, object]:
    """Verify the exact append-binding material without creating local authority state."""
    if not isinstance(binding, dict):
        return provenance("recorded_only", "final OOS binding is unavailable")
    try:
        values = {field: binding[field] for field in _FINAL_OOS_BINDING_FIELDS}
        signature = binding["authority_sha256"]
        if not isinstance(signature, str):
            raise ValueError("binding signature is unavailable")
        authority = load_professional_evidence_authority(required=False)
        if authority is None:
            return provenance(
                "recorded_only", "final OOS binding authority is unavailable for verification"
            )
        canonical = json.dumps(values, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if not authority.verify(canonical.encode(), signature):
            return provenance("recorded_only", "final OOS binding authority does not verify")
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        ProfessionalEvidenceAuthorityConfigurationError,
    ):
        return provenance(
            "recorded_only", "final OOS binding authority is unavailable for verification"
        )
    return provenance("authenticated")


def exact_sha256_matches(value: object, digest: object) -> bool:
    """Compare a stored digest to the exact UTF-8 bytes persisted in SQLite."""
    return isinstance(value, str) and isinstance(digest, str) and (
        hashlib.sha256(value.encode()).hexdigest() == digest
    )


def canonical_raw_metrics(value: object) -> str | None:
    """Return validated raw OOS metrics without importing campaign or tester."""
    if not isinstance(value, str):
        return None
    try:
        return raw_backtest_metrics_json(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def receipt_authentication(reservation: object) -> dict[str, object]:
    """Classify canonical reservation identity without accepting retired aliases."""
    if not isinstance(reservation, dict) or not _CANONICAL_REQUESTED <= set(reservation):
        return {
            "available": False,
            "status": "unavailable",
            "limitation": "canonical requested receipt identity is unavailable",
        }
    return {"available": True, "status": "authenticated", "limitation": None}


def authenticate_receipt_row(
    snapshot: object, receipt_sha256: object, attempt_identity: object
) -> dict[str, object]:
    """Authenticate only a receipt row whose digest and canonical identity agree."""
    canonical_sha256 = snapshot.canonical_sha256
    if not isinstance(receipt_sha256, str) or canonical_sha256 != receipt_sha256:
        return provenance("unavailable", "persisted receipt hash differs from canonical receipt")
    try:
        reservation = json.loads(snapshot.reservation_identity_json)
    except (TypeError, ValueError, json.JSONDecodeError):
        return provenance("unavailable", "canonical receipt reservation is unavailable")
    if (
        not receipt_authentication(reservation)["available"]
        or not isinstance(attempt_identity, dict)
    ):
        return provenance("unavailable", "canonical requested receipt identity is unavailable")
    # The canonical reservation is the complete persisted attempt identity.
    # Compare every field represented by this receipt schema: requested inputs
    # alone omit lineage, code, terminal, dataset, generation, and causality.
    if any(attempt_identity.get(field) != value for field, value in reservation.items()):
        return provenance("unavailable", "attempt identity differs from receipt reservation")
    if reservation.get("model") != 4:
        return provenance("unavailable", "receipt reservation is not Model4")
    return provenance("authenticated")


def provenance(status: str, limitation: str | None = None) -> dict[str, object]:
    return {"available": status == "authenticated", "status": status, "limitation": limitation}


def final_balance(run: dict[str, Any]) -> dict[str, object]:
    samples = run.get("balance", {}).get("samples", [])
    if samples:
        return {"available": True, "value": samples[-1]["balance"], "source": "realized_balance"}
    return {"available": False, "value": None, "source": "unavailable"}
